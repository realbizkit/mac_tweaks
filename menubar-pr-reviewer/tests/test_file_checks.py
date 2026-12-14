"""File-list checks from a repo's profile: rules the app checks from the changed files, with no model."""
import json

import pytest

import cursor_review as cr
import file_checks as fc
import pr_reviewer as m
from conftest import finish_review, key, load, make_pr
from test_config import cli

WIDGET = {"when": ["widgets/*/index.ts"], "status": "added", "require": ["app/wiring.ts", "app/package.json"],
          "message": "A new widget has to be wired into the app.", "title": "Widget not wired"}


def entry(path, status="modified"):
    return {"path": path, "status": status, "kind": "source", "additions": 1, "deletions": 0}


def test_the_severities_are_the_reviews():
    assert fc.SEVERITIES == tuple(cr.SEVERITIES)


def test_a_rule_is_validated_and_filled_in():
    [rule] = fc.validate([WIDGET], "a/b")
    assert rule["severity"] == "SHOULD-FIX" and rule["status"] == "added" and rule["title"] == "Widget not wired"
    assert fc.validate([{"when": ["a"], "require": ["b"], "message": "m"}], "a/b")[0]["title"] == \
        "Related files weren't changed"
    assert fc.validate(None, "a/b") == []


@pytest.mark.parametrize("rule", [
    "not an object", {"when": ["a"], "require": ["b"]}, {"when": [], "require": ["b"], "message": "m"},
    {"when": ["a"], "require": "b", "message": "m"}, {"when": ["a"], "require": ["b"], "message": "m", "status": "x"},
    {"when": ["a"], "require": ["b"], "message": "m", "severity": "HUGE"},
    {"when": ["a"], "require": ["b"], "message": "m", "surprise": 1},
])
def test_a_bad_rule_is_refused(rule):
    with pytest.raises(ValueError, match="profile.checks"):
        fc.validate([rule], "a/b")


def test_a_rule_fires_when_what_it_needs_wasnt_changed():
    hits = fc.evaluate([WIDGET], [entry("widgets/cart/index.ts", "added"), entry("widgets/cart/a.ts", "added")])
    assert [(h["title"], h["path"], h["triggers"]) for h in hits] == [
        ("Widget not wired", "widgets/cart/index.ts", ["widgets/cart/index.ts"])]


def test_a_rule_is_quiet_when_what_it_needs_changed_or_nothing_triggers_it():
    assert fc.evaluate([WIDGET], [entry("widgets/cart/index.ts", "added"), entry("app/wiring.ts")]) == []
    assert fc.evaluate([WIDGET], [entry("widgets/cart/index.ts", "modified")]) == []  # not added
    assert fc.evaluate([WIDGET], [entry("other.ts", "added")]) == []


def test_status_filters():
    removed = dict(WIDGET, status="removed")
    assert fc.evaluate([removed], [entry("widgets/x/index.ts", "deleted")])
    assert not fc.evaluate([removed], [entry("widgets/x/index.ts", "added")])
    anything = dict(WIDGET, status="any")
    assert fc.evaluate([anything], [entry("widgets/x/index.ts", "renamed")])


def test_the_comment_names_the_files_and_what_was_missing():
    [hit] = fc.evaluate([WIDGET], [entry(f"widgets/w{n}/index.ts", "added") for n in range(7)])
    comment = fc.comment_for(hit, 4)
    assert comment["id"] == 4 and comment["source"] == "manifest" and comment["line"] is None
    assert comment["path"] == "widgets/w0/index.ts" and comment["severity"] == "SHOULD-FIX"
    assert "`widgets/w0/index.ts`" in comment["body"] and "and 2 more" in comment["body"]
    assert "`app/wiring.ts`, `app/package.json`" in comment["body"]
    assert comment["verification"]["verdict"] == "confirmed"


def test_hits_go_in_after_the_comments_there_are_in_level_order():
    result = {"comments": [{"id": 0, "severity": "CONSIDER"}, {"id": 1, "severity": "NITPICK"}]}
    [hit] = fc.evaluate([dict(WIDGET, severity="MUST-FIX")], [entry("widgets/x/index.ts", "added")])
    assert fc.add(result, [hit]) is True
    assert [(c["id"], c["severity"]) for c in result["comments"]] == [(2, "MUST-FIX"), (0, "CONSIDER"), (1, "NITPICK")]
    assert fc.add(result, []) is False


def test_the_profile_holds_the_rules(config_path, capsys):
    cli(capsys, "add", "acme/web")
    out = cli(capsys, "profile", "acme/web", "--check", "widgets/*/index.ts,widgets/*/main.ts", "app/{wiring,package}.ts",
              "Wire it in.", "--status", "added", "--severity", "MUST-FIX", "--title", "Not wired")
    assert out == "check: widgets/*/index.ts, widgets/*/main.ts (added) needs app/{wiring,package}.ts: Wire it in."
    [rule] = m.load_config()["repos"][0]["profile"]["checks"]
    assert rule["severity"] == "MUST-FIX" and rule["title"] == "Not wired" and rule["require"] == ["app/{wiring,package}.ts"]
    cli(capsys, "profile", "acme/web", "--check", "widgets/*/index.ts,widgets/*/main.ts", "app/{wiring,package}.ts",
        "Again.", "--status", "added")
    assert len(m.load_config()["repos"][0]["profile"]["checks"]) == 1  # the same rule isn't added twice
    assert cli(capsys, "profile", "acme/web", "--check", "widgets/*/index.ts,widgets/*/main.ts",
               "app/{wiring,package}.ts", "x", "--status", "added", "--remove") == "(empty)"


def test_a_bad_rule_in_the_config_is_an_error(config_path):
    config_path.write_text(json.dumps({"repos": [{"owner": "a", "repo": "b", "profile": {"checks": [{"when": []}]}}]}))
    with pytest.raises(ValueError, match="profile.checks"):
        m.load_config()


def test_a_review_of_a_pr_that_breaks_a_rule_gets_its_comment(app, monkeypatch):
    app.config["repos"][0]["profile"] = {"checks": [WIDGET]}
    started = []
    monkeypatch.setattr(m.cursor_review, "prepare", lambda *a: {
        "base": "main", "head": "h", "manifest": [entry("widgets/cart/index.ts", "added")]})
    monkeypatch.setattr(m.cursor_review, "start", lambda *a, **kw: None)
    monkeypatch.setattr(app, "_review_started", lambda key, session, proc, meta: started.append(meta))
    load(app, make_pr(1))
    app._start_review(key(1))
    assert [h["title"] for h in started[0]["file_checks"]] == ["Widget not wired"]


def test_the_comment_survives_verification_and_isnt_taken_from_cursor(app, monkeypatch):
    [hit] = fc.evaluate([WIDGET], [entry("widgets/cart/index.ts", "added")])
    faked = {"severity": "MUST-FIX", "title": "Fake", "path": "a", "line": 1, "body": "b", "source": "manifest",
             "verification": {"verdict": "confirmed", "note": "x"}}
    job, result = finish_review(app, monkeypatch, {"summary": "S", "comments": [faked]}, verified=True,
                                file_checks=[hit])
    assert [c["title"] for c in result["comments"]] == ["Widget not wired"]
    assert job["comments"] == 1 and result["rejected"] == []
    assert cr.sources(result["comments"][0]) == ["manifest"]
