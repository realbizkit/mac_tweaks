"""Checks with nothing to look at in a change aren't run."""
import cursor_review as cr
import pr_reviewer as m
import routing
from conftest import finish_review, key, load, make_pr

ALL = list(cr.SUBAGENTS)


def entries(*kinds):
    return [{"path": f"f{i}", "kind": kind} for i, kind in enumerate(kinds)]


def kept(*kinds):
    return routing.route(ALL, entries(*kinds))[0]


def test_a_change_to_code_runs_every_check():
    assert kept("source", "docs") == ALL
    assert kept("test") == ALL and kept("source") == ALL


def test_a_change_with_no_source_or_test_files_skips_the_test_check_only():
    agents, skipped = routing.route(ALL, entries("config", "docs"))
    assert "prr-tests" not in agents and {"prr-code", "prr-simplicity", "prr-conventions"} <= set(agents)
    assert skipped == [{"check": "tests", "reason": "No source or test files changed."}]


def test_a_change_to_docs_lock_files_and_assets_only_runs_what_applies_to_anything():
    agents, skipped = routing.route(ALL, entries("docs", "lock-or-generated", "asset"))
    assert agents == ["prr-acceptance", "prr-docs", "prr-followup", "prr-verify"]
    assert [s["check"] for s in skipped] == ["code", "tests", "simplicity", "conventions"]
    assert all("only docs" in s["reason"] or "No source or test" in s["reason"] for s in skipped)


def test_nothing_is_left_out_when_nothing_is_known():
    assert routing.route(ALL, []) == (ALL, [])


def test_a_check_that_is_off_stays_off():
    agents, skipped = routing.route(["prr-docs", "prr-verify"], entries("docs"))
    assert agents == ["prr-docs", "prr-verify"] and skipped == []


def start(app, monkeypatch, manifest, **config):
    started, metas = [], []
    monkeypatch.setattr(m.cursor_review, "prepare", lambda *a: {"base": "main", "head": "h", "manifest": manifest})
    monkeypatch.setattr(m.cursor_review, "start", lambda *a, **kw: started.append(kw) or None)
    monkeypatch.setattr(app, "_review_started", lambda key, session, proc, meta: metas.append(meta))
    app.config.update(config)
    load(app, make_pr(1))
    app._start_review(key(1))
    return started[0], metas[0]


def test_a_review_starts_without_the_checks_its_change_has_nothing_for(app, monkeypatch):
    options, meta = start(app, monkeypatch, entries("docs"))
    assert options["agents"] == ["prr-acceptance", "prr-docs", "prr-verify"]
    assert [r["check"] for r in meta["routing"]] == ["code", "tests", "simplicity", "conventions"]
    assert app.state["reviews"][key(1)]["verified"]  # the verification stays on


def test_routing_can_be_switched_off(app, monkeypatch):
    options, meta = start(app, monkeypatch, entries("docs"), route_checks=False)
    assert options["agents"] == [a for a in ALL if a != "prr-followup"] and meta["routing"] == []


def test_the_default_is_on(config_path):
    assert m.load_config()["route_checks"] is True
    config_path.write_text('{"repos": [], "route_checks": false}')
    assert m.load_config()["route_checks"] is False


def test_the_checks_left_out_are_in_the_result_and_not_taken_from_cursor(app, monkeypatch):
    skipped = [{"check": "tests", "reason": "No source or test files changed."}]
    job, result = finish_review(app, monkeypatch, {
        "summary": "S", "comments": [], "routing": [{"check": "code", "reason": "Cursor says so."}]}, routing=skipped)
    assert result["routing"] == skipped
    rows = cr.coverage_rows(result, {"tests": "Test coverage"})
    assert rows == [("Test coverage", "not run", ["No source or test files changed."])]


def test_a_review_without_routing_has_none(app, monkeypatch):
    job, result = finish_review(app, monkeypatch, {"summary": "S", "comments": [],
                                                   "routing": [{"check": "code", "reason": "Cursor says so."}]})
    assert result["routing"] == []
