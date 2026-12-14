"""Reading Cursor's result and credits, and what gets posted to GitHub."""
import http.client
import json
import os
import subprocess
import sys
import time

import pytest

import cursor_review as cr

DIFF = """diff --git a/src/a.ts b/src/a.ts
--- a/src/a.ts
+++ b/src/a.ts
@@ -10,3 +10,4 @@ fn
 keep
-old
+new1
+new2
 tail
diff --git a/gone.txt b/gone.txt
--- a/gone.txt
+++ /dev/null
@@ -1 +0,0 @@
-x
"""


def comment(severity="SHOULD-FIX", title="Title", path="src/a.ts", line=11, body="Body."):
    return {"severity": severity, "title": title, "path": path, "line": line, "body": body, "source": "code"}


def test_commentable_lines():
    assert cr.commentable_lines(DIFF) == {"src/a.ts": {10, 11, 12, 13}}


@pytest.mark.parametrize("given, level", [
    ("MUST-FIX", "MUST-FIX"), ("[should-fix]", "SHOULD-FIX"), ("nit", "NITPICK"), ("QA", "QUESTION"),
    ("question", "QUESTION"), ("suggestion", "CONSIDER"), ("whatever", "CONSIDER"), (None, "CONSIDER"),
])
def test_severity(given, level):
    assert cr.severity(given) == level


def test_comment_text():
    assert cr.comment_text(comment()) == "**[SHOULD-FIX]** (Technical correctness) Title\n\nBody."
    assert cr.comment_text(comment(title="")) == "**[SHOULD-FIX]** (Technical correctness)\n\nBody."
    assert cr.comment_text(comment(), location=True) == \
        "**[SHOULD-FIX]** (Technical correctness) Title\n\n`src/a.ts:11`\n\nBody."


def test_comment_text_names_every_check_that_found_it():
    both = dict(comment(), sources=["code", "conventions"])
    assert cr.comment_text(both).startswith("**[SHOULD-FIX]** (Technical correctness, Repo conventions) Title")
    for unknown in ("", "main", "verify", "made-up"):  # no domain rather than a wrong one
        assert cr.comment_text(dict(comment(), source=unknown)) == "**[SHOULD-FIX]** Title\n\nBody."


def test_already_on_pr_matches_comments_posted_before_domains():
    old = {"author": "me", "path": "src/a.ts", "line": 11, "body": "**[SHOULD-FIX]** Title\n\nBody."}
    assert cr.already_on_pr(comment(), [old])


def test_read_result_validates_and_orders_by_level(tmp_path):
    (tmp_path / "result.json").write_text(json.dumps({"summary": "S", "comments": [
        {"severity": "nit", "title": "a", "path": "x.ts", "line": 2, "body": "n"},
        {"severity": "MUST-FIX", "title": "b", "path": "x.ts", "line": "3", "body": "m"},  # line isn't a number
        {"severity": "QUESTION", "path": "", "line": 5, "body": "q"},  # no path: a general comment
        {"severity": "MUST-FIX", "body": "  "},  # empty: dropped
        "not a comment",
    ]}))
    result = cr.read_result(str(tmp_path))
    assert result["summary"] == "S"
    assert [(c["severity"], c["path"], c["line"]) for c in result["comments"]] == [
        ("MUST-FIX", "x.ts", None), ("QUESTION", None, None), ("NITPICK", "x.ts", 2)]


def test_edits_are_kept_in_the_result(tmp_path):
    (tmp_path / "result.json").write_text(json.dumps({"summary": "S", "comments": [comment(body="Cursor's.")]}))
    result = cr.read_result(str(tmp_path))
    assert not result["summary_edited"] and not result["comments"][0]["edited"]
    result["comments"][0].update(severity="NITPICK", title="Mine", body="My words.", edited=True)
    result.update(summary="My summary.", summary_edited=True)
    cr.save_result(str(tmp_path), result)
    again = cr.read_result(str(tmp_path))
    assert again == result
    assert cr.comment_text(again["comments"][0]) == "**[NITPICK]** (Technical correctness) Mine\n\nMy words."


def test_every_subagent_that_found_a_comment_is_kept(tmp_path):
    (tmp_path / "result.json").write_text(json.dumps({"summary": "S", "comments": [
        dict(comment(title="merged"), sources=["tests", "code", "tests", 3, " "]),  # its own source first, once
        dict(comment(title="older")),  # before sources: its source alone
        dict(comment(title="none"), source=""),
    ]}))
    assert [c["sources"] for c in cr.read_result(str(tmp_path))["comments"]] == [["code", "tests"], ["code"], []]


def test_read_result_keeps_the_verification(tmp_path):
    (tmp_path / "result.json").write_text(json.dumps({"summary": "S", "comments": [
        dict(comment(title="ok"), verification={"verdict": "confirmed", "note": "Traced it."}),
        dict(comment(title="odd"), verification={"verdict": "maybe"}),  # not a verdict: not signed off
        comment(title="none"),
    ], "rejected": [{"title": "Wrong", "source": "code", "reason": "Validated upstream."}, "junk", {}]}))
    result = cr.read_result(str(tmp_path))
    assert [c["verification"] for c in result["comments"]] == [{"verdict": "confirmed", "note": "Traced it."},
                                                                 None, None]
    assert result["rejected"] == [{"title": "Wrong", "source": "code", "sources": ["code"],
                                   "reason": "Validated upstream."}]

    assert cr.signed_off(result) == 2  # what verification didn't sign off is held back
    assert [c["title"] for c in result["comments"]] == ["ok"]
    assert [r["title"] for r in result["rejected"]] == ["Wrong", "odd", "none"]
    assert result["rejected"][1]["reason"].startswith("Verification didn't sign it off")
    cr.save_result(str(tmp_path), result)
    assert cr.read_result(str(tmp_path)) == result


NEW_SESSION = cr.new_session  # the real one: conftest stubs it for the other tests


def stream(*events):
    return "".join(json.dumps(e) + "\n" for e in events)


def said(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def test_read_result_explains_a_missing_result(tmp_path):
    (tmp_path / "cursor.log").write_text(stream(said("The sandbox blocked me.")))
    with pytest.raises(RuntimeError, match="The sandbox blocked me"):
        cr.read_result(str(tmp_path))


def test_a_missing_result_shows_why_the_run_stopped(tmp_path):
    events = [said("Waiting for the four reviewers to finish."),
              {"type": "result", "subtype": "error", "is_error": True, "result": "The model provider is unavailable."}]
    (tmp_path / "cursor.log").write_text(stream(*events))
    with pytest.raises(RuntimeError) as e:
        cr.read_result(str(tmp_path))
    assert str(e.value).startswith("Cursor stopped before writing a result: The model provider is unavailable.")
    (tmp_path / "cursor.log").write_text(stream(*events[:1]))
    with pytest.raises(RuntimeError, match="It said: Waiting for the four reviewers"):
        cr.read_result(str(tmp_path))


def test_a_missing_result_shows_the_error_cursor_printed_before_its_stream_started(tmp_path):
    (tmp_path / "cursor.log").write_text("\x1b[31mNot logged in. Run `cursor-agent login`.\x1b[0m\n")
    with pytest.raises(RuntimeError) as e:
        cr.read_result(str(tmp_path))
    assert str(e.value).startswith("Cursor stopped before writing a result: Not logged in. Run `cursor-agent login`.")


def test_the_final_message_is_the_results_and_the_model_the_one_it_ran_on(tmp_path):
    (tmp_path / "cursor.log").write_text(stream(
        {"type": "system", "subtype": "init", "model": "Claude Opus 5"}, said("Let me look."), said("The answer."),
        {"type": "result", "subtype": "success", "is_error": False, "result": "The answer."}))
    assert cr.final_message(str(tmp_path)) == ("The answer.", "Claude Opus 5")
    (tmp_path / "cursor.log").write_text(stream(said("Only this.")))  # killed before its result
    assert cr.final_message(str(tmp_path)) == ("Only this.", None)
    (tmp_path / "cursor.log").write_text("")
    assert cr.final_message(str(tmp_path)) is None


def test_duplicates_are_recognised():
    existing = [{"author": "bob", "path": "src/a.ts", "line": 11, "body": "This  should handle the NULL case."}]
    assert cr.already_on_pr(comment(body="this should handle the null case", title=""), existing)
    assert not cr.already_on_pr(comment(path="src/b.ts", body="This should handle the NULL case."), existing)
    assert not cr.already_on_pr(comment(path=None, body="Missing tests for retries."), existing)
    posted = [{"author": "me", "path": "src/a.ts", "line": 11, "body": cr.comment_text(comment())}]
    assert cr.already_on_pr(comment(), posted)  # an earlier push of the same comment


def test_summary_on_the_pr():
    existing = [{"author": "me", "path": None, "line": None, "body": "Looks good overall.\n\n---\n\nmore"}]
    assert cr.summary_on_pr("Looks  good overall.", existing)
    assert not cr.summary_on_pr("Something else entirely.", existing)


def test_push_puts_comments_on_their_lines_and_the_rest_in_the_text(tmp_path, monkeypatch):
    (tmp_path / "context").mkdir()
    (tmp_path / "context" / "diff.patch").write_text(DIFF)
    sent = []
    monkeypatch.setattr(cr, "api", lambda method, path, token, body=None, accept=None: sent.append((path, body)))
    cr.push("acme/web#7", str(tmp_path), "sha", [comment(line=11), comment(line=99), comment(path=None)], "t",
            summary="The summary.")
    path, review = sent[0]
    assert path == "/repos/acme/web/pulls/7/reviews"
    assert review["commit_id"] == "sha" and review["event"] == "COMMENT"
    assert [(c["path"], c["line"]) for c in review["comments"]] == [("src/a.ts", 11)]
    parts = review["body"].split("\n\n---\n\n")
    assert parts[0] == "The summary." and "`src/a.ts:99`" in parts[1] and len(parts) == 3


def test_approve_at_a_commit_or_the_latest(monkeypatch):
    sent = []
    monkeypatch.setattr(cr, "api", lambda method, path, token, body=None, accept=None: sent.append(body))
    cr.approve("acme/web#7", "sha", "t")
    cr.approve("acme/web#7", None, "t")
    assert sent == [{"event": "APPROVE", "commit_id": "sha"}, {"event": "APPROVE"}]


def test_a_runs_tokens_come_from_its_result_else_from_its_model_calls(tmp_path):
    usage = {"inputTokens": 100, "outputTokens": 20, "cacheReadTokens": 3000, "cacheWriteTokens": 40}
    (tmp_path / "cursor.log").write_text(stream({"type": "usage", "subtype": "model_call", "usage": usage},
                                                {"type": "result", "subtype": "success", "usage": usage}))
    assert cr.run_tokens(str(tmp_path)) == 3160
    (tmp_path / "cursor.log").write_text(stream({"type": "usage", "subtype": "model_call", "usage": usage},
                                                {"type": "usage", "subtype": "model_call", "usage": usage}))
    assert cr.run_tokens(str(tmp_path)) == 6320  # killed before its result
    assert cr.run_tokens(str(tmp_path / "missing")) == 0


def test_a_run_that_ended_is_pending_until_the_usage_events_show_its_cost(tmp_path):
    (tmp_path / "cursor.log").write_text(stream(
        {"type": "result", "subtype": "success", "usage": {"inputTokens": 10, "outputTokens": 5}}))
    cr.usage.start("chat1")
    done = cr.credits(str(tmp_path), "chat1")
    assert done == {"total": 0.0, "agents": [], "tokens": 15, "models": [], "pending": True}
    assert cr.credits_so_far("chat1") is None
    cr.usage._update("chat1", lambda e: e.update(cents=250.0, models={"composer-2.5": 250.0}, settled=True))
    done = cr.credits(str(tmp_path), "chat1")  # asked again, e.g. by a window opening
    assert done["total"] == 2.5 and done["models"] == [("composer-2.5", 2.5)] and not done["pending"]
    assert cr.credits_so_far("chat1") == 2.5 and cr.credits_so_far("unknown") is None


def test_the_transcript_has_what_cursor_said_and_the_tools_it_called(tmp_path):
    (tmp_path / "cursor.log").write_text(stream(
        {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "Review it."}]}},
        said("Reading the diff."),
        {"type": "tool_call", "subtype": "started", "tool_call": {"shellToolCall": {"args": {"command": "git diff"}}}},
        {"type": "tool_call", "subtype": "completed", "tool_call": {"shellToolCall": {"args": {"command": "git diff"}}}},
        {"type": "result", "subtype": "success", "result": "Done."}))
    cr.write_transcript(str(tmp_path))
    text = (tmp_path / "session.md").read_text()
    assert "## Prompt\n\nReview it." in text and "## Cursor\n\nReading the diff." in text
    assert text.count("- shell: git diff") == 1  # when it started, not again when it ended


def test_models_are_read_from_cursor_agents_list():
    listing = ("\x1b[2mAvailable models\x1b[0m\n\nauto - Auto\n\x1b[32mcomposer-2.5\x1b[0m - Composer 2.5 (current, default)\n"
               "claude-opus-5 - Claude Opus 5\n\nTip: use --model <id> to switch.\n")
    assert cr.parse_models(listing) == ["auto", "composer-2.5", "claude-opus-5"]
    assert cr.parse_models("No models available for this account.") == []


def test_model_list_uses_the_saved_login_and_leaves_out_auto(tmp_path, monkeypatch):
    cli = tmp_path / "cursor-agent"
    cli.write_text("""#!/bin/sh
if [ "$1" != "models" ] || [ "${CURSOR_API_KEY+x}${CURSOR_AUTH_TOKEN+x}${GROK_BUILD_API_KEY+x}${CURSOR_CONFIG_DIR+x}" ]; then
    exit 2
fi
echo 'auto - Auto'
echo 'claude-opus-5 - Claude Opus 5'
""")
    cli.chmod(0o755)
    monkeypatch.setattr(cr, "find_cli", lambda: str(cli))
    for key in ("CURSOR_API_KEY", "CURSOR_AUTH_TOKEN", "GROK_BUILD_API_KEY", "CURSOR_CONFIG_DIR"):
        monkeypatch.setenv(key, "from-shell")
    assert cr.models() == ["claude-opus-5"]
    cli.write_text("#!/bin/sh\necho 'Error: Authentication required.' >&2\nexit 1\n")
    with pytest.raises(RuntimeError, match="Sign in with `cursor-agent login`"):
        cr.models()
    cli.write_text("#!/bin/sh\necho 'No models available for this account.'\n")
    with pytest.raises(RuntimeError, match="no model list"):
        cr.models()


def test_default_model_is_the_one_in_cursors_config(tmp_path, monkeypatch):
    config = tmp_path / "cli-config.json"
    monkeypatch.setattr(cr, "CLI_CONFIG", str(config))
    assert cr.default_model() is None  # no config
    config.write_text('{"model": {"modelId": "composer-2.5", "displayName": "Composer"}}')
    assert cr.default_model() == "composer-2.5"
    config.write_text('{"model": "claude-opus-5"}')
    assert cr.default_model() == "claude-opus-5"
    config.write_text("// not JSON")
    assert cr.default_model() is None


def test_a_new_session_is_the_chat_cursor_creates(tmp_path, monkeypatch):
    monkeypatch.setattr(cr, "new_session", NEW_SESSION)  # conftest stubs it
    cli = tmp_path / "cursor-agent"
    cli.write_text("#!/bin/sh\necho 'created 0a1b2c3d-1111-2222-3333-444455556666'\n")
    cli.chmod(0o755)
    monkeypatch.setattr(cr, "find_cli", lambda: str(cli))
    assert cr.new_session() == "0a1b2c3d-1111-2222-3333-444455556666"
    cli.write_text("#!/bin/sh\necho 'Not logged in' >&2\nexit 1\n")
    with pytest.raises(RuntimeError, match="(?s)start a chat: Not logged in.*cursor-agent login"):
        cr.new_session()


def test_chat_id_is_used_without_waiting_for_the_allocator_to_exit(tmp_path, monkeypatch):
    chat_id = "0a1b2c3d-1111-2222-3333-444455556666"
    cli = tmp_path / "cursor-agent"
    cli.write_text('#!/bin/sh\nprintf "%s" "$$" > "$0.pid"\n'
                   '/bin/dd if=/dev/zero bs=1024 count=128 1>&2 2>/dev/null\n'
                   f'echo "{chat_id}"\nexec /bin/sleep 5\n')
    cli.chmod(0o755)
    monkeypatch.setattr(cr, "find_cli", lambda: str(cli))
    monkeypatch.setattr(cr, "CHAT_START_TIMEOUT", 3)
    before = time.monotonic()
    assert NEW_SESSION() == chat_id
    assert time.monotonic() - before < 3
    with pytest.raises(ProcessLookupError):
        os.kill(int(cli.with_suffix(".pid").read_text()), 0)


def test_chat_timeout_ignores_ids_in_diagnostics_and_reports_the_error(tmp_path, monkeypatch):
    cli = tmp_path / "cursor-agent"
    cli.write_text("#!/bin/sh\necho 'Connecting to Cursor' >&2\n"
                   "echo '0a1b2c3d-1111-2222-3333-444455556666' >&2\n"
                   "echo 'Request 0a1b2c3d-1111-2222-3333-444455556666 pending'\nexec /bin/sleep 5\n")
    cli.chmod(0o755)
    monkeypatch.setattr(cr, "find_cli", lambda: str(cli))
    monkeypatch.setattr(cr, "CHAT_START_TIMEOUT", 1)
    with pytest.raises(RuntimeError, match=r"timed out waiting for a chat ID \(1s\): Connecting to Cursor"):
        NEW_SESSION()


def test_the_email_is_the_first_address_in_about(tmp_path, monkeypatch):
    cli = tmp_path / "cursor-agent"
    cli.write_text('#!/bin/sh\necho \'{"version": "1", "account": {"email": "me@acme.com"}}\'\n')
    cli.chmod(0o755)
    monkeypatch.setattr(cr, "find_cli", lambda: str(cli))
    assert cr.email() == "me@acme.com"


def test_start_passes_the_model_and_continues_the_chat(tmp_path, monkeypatch):
    runs = []
    monkeypatch.setattr(cr, "find_cli", lambda: "cursor-agent")
    monkeypatch.setattr(cr.subprocess, "run", lambda *a, **kw: None)  # mcp enable
    monkeypatch.setattr(cr.subprocess, "Popen", lambda cmd, **kw: runs.append(cmd))
    cr.start("acme/web#1", str(tmp_path), "chat-1", "main", model="claude-opus-5[effort=high]")
    cr.start("acme/web#1", str(tmp_path), "chat-2", "main")
    flags = [[a for a in cmd if a == "--model"] for cmd in runs]
    assert flags == [["--model"], []]
    cmd = runs[0]
    assert cmd[cmd.index("--model") + 1] == "claude-opus-5[effort=high]"
    assert cmd[cmd.index("--resume") + 1] == "chat-1" and cmd[cmd.index("--output-format") + 1] == "stream-json"
    assert cmd[-1].startswith("You are reviewing the GitHub pull request acme/web#1")  # the prompt is last
    assert cr.usage.entry("chat-1")["end"] is None  # the ledger knows it began


PR = {"title": "Add a cache", "html_url": "https://github.com/acme/web/pull/7", "user": {"login": "Alice"},
      "base": {"ref": "main"}, "head": {"sha": "abc"}, "body": "Caches things."}


def test_pr_context_marks_an_admin_author_and_lists_the_admins():
    text = cr.pr_markdown("acme/web#7", PR, [], ["alice", "bob"])
    assert "acme/web#7 by Alice (admin): " in text
    assert "Repo admins (tech lead and architects): alice, bob\n" in text
    assert "by Alice (admin)" not in cr.pr_markdown("acme/web#7", PR, [], ["bob"])
    plain = cr.pr_markdown("acme/web#7", PR, [])
    assert "(admin)" not in plain and "Repo admins" not in plain


def test_existing_comments_mark_the_admins_and_their_approvals(monkeypatch):
    pages = {
        "/repos/acme/web/pulls/7/comments": [{"user": {"login": "bob"}, "path": "src/a.ts", "line": 3, "body": "Ok."}],
        "/repos/acme/web/issues/7/comments": [],
        "/repos/acme/web/pulls/7/reviews": [
            {"user": {"login": "Bob"}, "state": "APPROVED", "body": ""},
            {"user": {"login": "carol"}, "state": "COMMENTED", "body": ""},
            {"user": {"login": "carol"}, "state": "COMMENTED", "body": "Nice."},
        ],
    }
    monkeypatch.setattr(cr, "api_all", lambda path, token: pages[path])
    existing = cr.existing_comments("acme/web#7", "t", threads=[])
    assert [(c["author"], c.get("approved", False)) for c in existing] == [
        ("bob", False), ("Bob", True), ("carol", False)]
    text = cr.comments_markdown(existing, ["bob"])
    assert "- bob (admin) on src/a.ts:3:\n\nOk.\n\n" in text
    assert "- Bob (admin) approved the PR\n\n" in text
    assert "- carol:\n\nNice.\n\n" in text
    assert cr.comments_markdown([]) == "(no comments yet)\n"


def test_reviews_of_the_same_repo_can_prepare_at_once(tmp_path, monkeypatch):
    def run(*args, cwd=tmp_path):
        return cr.subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    def commit(message):
        run("commit", "--quiet", "--allow-empty", "-m", message, cwd=work)
        run("push", "--quiet", "--force", "origin", "HEAD:refs/heads/master", cwd=work)

    upstream, work, clone = tmp_path / "upstream.git", tmp_path / "work", tmp_path / "clones" / "acme" / "web"
    run("init", "--quiet", "--bare", str(upstream))
    run("init", "--quiet", str(work))
    run("config", "user.name", "T", cwd=work)
    run("config", "user.email", "t@example.com", cwd=work)
    run("remote", "add", "origin", str(upstream), cwd=work)
    commit("base")
    numbers = range(1, 9)
    for number in numbers:
        run("push", "--quiet", "origin", f"HEAD:refs/pull/{number}/head", cwd=work)
    head = run("rev-parse", "HEAD", cwd=work)
    run("clone", "--quiet", "--no-checkout", str(upstream), str(clone))
    commit("master moved on")  # each review's fetch now updates origin/master in the shared clone

    def api(method, path, token, body=None, accept=None):
        if method == "POST":
            return {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {"nodes": []}}}}}
        return "diff" if accept else {"base": {"ref": "master"}, "head": {"sha": head}}

    monkeypatch.setattr(cr, "api", api)
    monkeypatch.setattr(cr, "existing_comments", lambda key, token, threads=None: [])
    monkeypatch.setattr(cr, "pr_markdown", lambda key, pr, issues, admins: "")
    errors = []

    def review(number):
        try:
            cr.prepare(f"acme/web#{number}", str(tmp_path / f"review{number}"), str(tmp_path / "clones"), None)
        except Exception as e:
            errors.append(str(e))

    threads = [cr.threading.Thread(target=review, args=(number,)) for number in numbers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []


def test_review_text_under_an_ascii_locale(tmp_path):
    # A Finder-launched bundle can default to ASCII. Use a fresh interpreter to set that default.
    script = r"""
import codecs
import json
import locale
import sys
from pathlib import Path
import cursor_review as cr

assert codecs.lookup(locale.getpreferredencoding(False)).name == "ascii"
workdir = Path(sys.argv[1])
key = "acme/web#7"
body = "R\u00e9sum\u00e9 \u2014 \u2705"
pr = {"title": "Small fix", "html_url": "https://github.com/acme/web/pull/7",
      "base": {"ref": "main"}, "head": {"ref": "fix", "sha": "abc"}, "body": body}
diff = "+++ b/a.txt\n@@ -0,0 +1 @@\n+" + body + "\n"
issues = {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {"nodes": []}}}}}
cr.api = lambda method, *args, accept=None: issues if method == "POST" else diff if accept else pr
cr.pr_threads = lambda *args: ("me", [])
cr.existing_comments = lambda *args: []

class CheckoutReached(Exception):
    pass

def no_remote_git(*args, **kwargs):
    raise CheckoutReached

cr.git = no_remote_git
try:
    cr.prepare(key, str(workdir), str(workdir / "clones"), "stub-token")
except CheckoutReached:
    pass  # Context is written before the first Git operation.
else:
    raise AssertionError("prepare did not reach checkout")

context = (workdir / "context" / "pr-text.md").read_text(encoding="utf-8")
assert "Head branch: fix" in context and body in context
assert "Base branch: main" in (workdir / "context" / "pr.md").read_text(encoding="utf-8")
assert cr.code_excerpts(str(workdir), None, None, [{"path": "a.txt", "line": 1}]) == {
    ("a.txt", 1): [("+", 1, body)]}
assert key in cr.review_prompt(key, "origin/main")
(workdir / "result.json").write_text(json.dumps({"summary": body, "comments": []}, ensure_ascii=False),
                                     encoding="utf-8")
assert cr.read_result(str(workdir))["summary"] == body
events = [{"type": "user", "message": {"content": body}}, {"type": "result", "result": body}]
(workdir / cr.LOG).write_text("".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events),
                              encoding="utf-8")
assert cr.final_message(str(workdir)) == (body, None)
cr.write_transcript(str(workdir))
assert body in (workdir / cr.TRANSCRIPT).read_text(encoding="utf-8")
"""
    out = subprocess.run([sys.executable, "-X", "utf8=0", "-c", script, str(tmp_path)],
                         cwd=cr.TOOL_DIR, env=dict(os.environ, LC_ALL="C", PYTHONCOERCECLOCALE="0"),
                         capture_output=True, encoding="utf-8", timeout=30)
    assert out.returncode == 0, out.stderr


def test_prepare_checks_out_the_head_while_the_pull_ref_lags_behind(tmp_path, monkeypatch):
    def run(*args, cwd=tmp_path):
        return cr.subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    upstream, work, fork = tmp_path / "upstream.git", tmp_path / "work", tmp_path / "fork"
    run("init", "--quiet", "--bare", str(upstream))
    run("init", "--quiet", str(work))
    run("config", "user.name", "T", cwd=work)
    run("config", "user.email", "t@example.com", cwd=work)
    run("remote", "add", "origin", str(upstream), cwd=work)
    run("commit", "--quiet", "--allow-empty", "-m", "base", cwd=work)
    run("push", "--quiet", "origin", "HEAD:refs/heads/master", cwd=work)
    run("commit", "--quiet", "--allow-empty", "-m", "first push", cwd=work)
    run("push", "--quiet", "origin", "HEAD:refs/heads/feature", "HEAD:refs/pull/1/head", "HEAD:refs/pull/2/head",
        cwd=work)
    clones = tmp_path / "clones"
    run("clone", "--quiet", "--no-checkout", str(upstream), str(clones / "acme" / "web"))
    run("commit", "--quiet", "--allow-empty", "-m", "second push", cwd=work)
    run("push", "--quiet", "origin", "HEAD:refs/heads/feature", cwd=work)  # GitHub hasn't moved the pull refs yet
    head = run("rev-parse", "HEAD", cwd=work)
    run("clone", "--quiet", str(work), str(fork))
    run("commit", "--quiet", "--allow-empty", "-m", "fork push", cwd=fork)  # on a fork's branch only
    fork_head = run("rev-parse", "HEAD", cwd=fork)
    heads = {"1": head, "2": fork_head}

    def api(method, path, token, body=None, accept=None):
        if method == "POST":
            return {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {"nodes": []}}}}}
        return "diff" if accept else {"base": {"ref": "master"}, "head": {"sha": heads[path.rsplit("/", 1)[1]]}}

    monkeypatch.setattr(cr, "api", api)
    monkeypatch.setattr(cr, "existing_comments", lambda key, token, threads=None: [])
    monkeypatch.setattr(cr, "pr_markdown", lambda key, pr, issues, admins: "")
    assert cr.prepare("acme/web#1", str(tmp_path / "review1"), str(clones), None)["head"] == head
    assert run("rev-parse", "HEAD", cwd=tmp_path / "review1" / "checkout") == head
    with pytest.raises(RuntimeError, match="GitHub hasn't updated"):
        cr.prepare("acme/web#2", str(tmp_path / "review2"), str(clones), None)


def test_the_checkout_has_no_symlinks(tmp_path, monkeypatch):
    def run(*args, cwd=tmp_path):
        return cr.subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    upstream, work = tmp_path / "upstream.git", tmp_path / "work"
    run("init", "--quiet", "--bare", str(upstream))
    run("init", "--quiet", str(work))
    run("config", "user.name", "T", cwd=work)
    run("config", "user.email", "t@example.com", cwd=work)
    run("remote", "add", "origin", str(upstream), cwd=work)
    (work / "link").symlink_to(tmp_path / "secret")  # a PR can add a link to anywhere
    run("add", "link", cwd=work)
    run("commit", "--quiet", "-m", "link", cwd=work)
    run("push", "--quiet", "origin", "HEAD:refs/heads/master", "HEAD:refs/pull/1/head", cwd=work)
    head = run("rev-parse", "HEAD", cwd=work)
    clones = tmp_path / "clones"
    run("clone", "--quiet", "--no-checkout", str(upstream), str(clones / "acme" / "web"))

    def api(method, path, token, body=None, accept=None):
        if method == "POST":
            return {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {"nodes": []}}}}}
        return "diff" if accept else {"base": {"ref": "master"}, "head": {"sha": head}}

    monkeypatch.setattr(cr, "api", api)
    monkeypatch.setattr(cr, "existing_comments", lambda key, token, threads=None: [])
    monkeypatch.setattr(cr, "pr_markdown", lambda key, pr, issues, admins: "")
    cr.prepare("acme/web#1", str(tmp_path / "review1"), str(clones), None)
    link = tmp_path / "review1" / "checkout" / "link"
    assert not link.is_symlink() and link.read_text() == str(tmp_path / "secret")  # its target, as text


def test_the_prompt_leaves_out_the_subagents_that_are_off():
    full = cr.review_prompt("acme/web#1", "origin/main")
    assert all(f"- `{agent}`:" in full for agent in cr.SUBAGENTS)
    assert "{{" not in full and "acme/web#1" in full
    assert "<!--" not in full  # the markers of the verification step
    prompt = cr.review_prompt("acme/web#1", "origin/main", ["prr-code", "prr-docs", "prr-verify"])
    assert "- `prr-code`:" in prompt and "- `prr-docs`:" in prompt
    assert "- `prr-acceptance`:" not in prompt and "- `prr-conventions`:" not in prompt
    assert "- `MUST-FIX`:" in prompt  # other lists stay whole
    followed = cr.review_prompt("acme/web#1", "origin/main", ["prr-code", "prr-docs", "prr-followup", "prr-verify"])
    assert len(full.splitlines()) - len(followed.splitlines()) == len(cr.CHECKERS) - 2
    assert "prr-followup" in followed and "previous-comments.md" in followed and '"followups"' in followed
    assert "prr-followup" not in prompt and "previous-comments" not in prompt and "followups" not in prompt
    assert "`verification`" in prompt or '"verification"' in prompt

    unverified = cr.review_prompt("acme/web#1", "origin/main", ["prr-code"])
    assert "prr-verify" not in unverified and "verification" not in unverified and "<!--" not in unverified
    assert "rejected" not in unverified  # the whole step is gone, and nothing refers to it
    assert "4. Write `result.json`" in unverified


def test_each_subagent_has_its_instructions_and_a_label_for_its_comments():
    import pr_reviewer
    for agent in cr.SUBAGENTS:
        with open(cr.os.path.join(cr.AGENTS_DIR, f"{agent}.md")) as f:
            text = f.read()
        assert f"\nname: {agent}\n" in text and "\nmodel: inherit\n" in text
    assert {f"prr-{source}" for source in pr_reviewer.ReviewWindow.SOURCES} == set(cr.FINDERS)
    assert {f"prr-{source}" for source in pr_reviewer.agent_colors({})} == set(cr.FINDERS)
    assert set(pr_reviewer.ReviewWindow.FOLLOWUPS) == set(cr.FOLLOWUP_VERDICTS) - {"no-request"} | {None}
    assert set(pr_reviewer.ReviewWindow.VERDICTS) == set(cr.VERDICTS) | {cr.CORRECTED_BY_CLAUDE}
    full = cr.review_prompt("acme/web#1", "origin/main")
    assert all(f"`{source}`" in full for source in pr_reviewer.ReviewWindow.SOURCES)


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.body


def flaky_github(monkeypatch, *failures):
    """urlopen raises these, one per request, then answers {}; returns the requests' methods."""
    sent, failures = [], list(failures)

    def urlopen(req, timeout):
        sent.append(req.get_method())
        if failures:
            raise failures.pop(0)
        return FakeResponse(b"{}")

    monkeypatch.setattr(cr.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(cr.time, "sleep", lambda seconds: None)
    return sent


def http_error(code):
    return cr.urllib.error.HTTPError("https://api.github.com", code, "error", {}, None)


def test_a_dropped_connection_is_retried(monkeypatch):
    sent = flaky_github(monkeypatch, http.client.RemoteDisconnected("Remote end closed connection without response"),
                        TimeoutError("The read operation timed out"))
    assert cr.api("GET", "/repos/acme/web/pulls/1", "token") == {}
    assert sent == ["GET"] * 3


def test_a_graphql_query_is_retried_on_a_bad_gateway(monkeypatch):
    sent = flaky_github(monkeypatch, http_error(502))
    assert cr.api("POST", "/graphql", "token", {"query": "{ viewer { login } }"}) == {}
    assert len(sent) == 2


def test_retries_give_up_after_a_few_tries(monkeypatch):
    sent = flaky_github(monkeypatch, *[cr.urllib.error.URLError("handshake timed out")] * 5)
    with pytest.raises(cr.urllib.error.URLError):
        cr.api("GET", "/repos/acme/web/pulls/1", "token")
    assert len(sent) == len(cr.RETRY_DELAYS) + 1


def test_a_github_error_is_not_retried(monkeypatch):
    sent = flaky_github(monkeypatch, http_error(404))
    with pytest.raises(cr.urllib.error.HTTPError):
        cr.api("GET", "/repos/acme/web/pulls/1", "token")
    assert len(sent) == 1


def test_a_review_is_not_posted_again_when_its_response_is_lost(monkeypatch):
    sent = flaky_github(monkeypatch, http.client.RemoteDisconnected("Remote end closed connection without response"))
    with pytest.raises(http.client.RemoteDisconnected):
        cr.api("POST", "/repos/acme/web/pulls/1/reviews", "token", {"event": "COMMENT"})
    assert sent == ["POST"]


def test_diff_excerpt_shows_the_hunk_around_the_line():
    assert cr.diff_excerpt(DIFF, "src/a.ts", 11) == [
        (" ", 10, "keep"), ("-", None, "old"), ("+", 11, "new1"), ("+", 12, "new2"), (" ", 13, "tail")]
    assert cr.diff_excerpt(DIFF, "src/a.ts", 12, before=1, after=0) == [("+", 11, "new1"), ("+", 12, "new2")]
    assert cr.diff_excerpt(DIFF, "src/a.ts", 20) is None  # not in the diff
    assert cr.diff_excerpt(DIFF, "other.ts", 11) is None


def test_diff_excerpt_reads_deleted_lines_that_look_like_headers():
    """A deleted SQL comment "-- x" is "--- x" in the diff, and an added "++ y" is "+++ y": still rows of the hunk."""
    diff = ("diff --git a/q.sql b/q.sql\n--- a/q.sql\n+++ b/q.sql\n@@ -1,2 +1,2 @@\n"
            "--- x\n+++ y\n\\ No newline at end of file\n mid\n")
    assert cr.diff_excerpt(diff, "q.sql", 1) == [("-", None, "-- x"), ("+", 1, "++ y"), (" ", 2, "mid")]
    assert cr.diff_excerpt(diff, "y", 1) is None


def test_code_excerpts_reads_lines_outside_the_diff_from_the_clone(tmp_path):
    clone = tmp_path / "clone"
    clone.mkdir()
    (clone / "src").mkdir()
    (clone / "src" / "a.ts").write_text("".join(f"line {n}\n" for n in range(1, 31)))
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q"], cwd=clone, check=True)
    subprocess.run(["git", "add", "."], cwd=clone, check=True)
    subprocess.run(git + ["commit", "-qm", "c"], cwd=clone, check=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=clone, capture_output=True, text=True).stdout.strip()
    workdir = tmp_path / "review"
    (workdir / "context").mkdir(parents=True)
    (workdir / "context" / "diff.patch").write_text(DIFF)
    code = cr.code_excerpts(str(workdir), str(clone), head, [
        comment(line=11), comment(line=25), comment(path="nope.ts", line=3), comment(line=None), comment(path=None)])
    assert code[("src/a.ts", 11)][2] == ("+", 11, "new1")  # from the diff
    assert code[("src/a.ts", 25)] == [(" ", n, f"line {n}") for n in range(21, 29)]  # from the file at head
    assert set(code) == {("src/a.ts", 11), ("src/a.ts", 25)}


FAKE_CURSOR = """\
#!/bin/sh
if [ "$1" = "mcp" ]; then exit 0; fi
echo '{"type":"system","subtype":"init","model":"Composer 2.5","session_id":"chat-9"}'
echo '{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"Reading the diff."}]}}'
echo '{"type":"tool_call","subtype":"started","tool_call":{"shellToolCall":{"args":{"command":"git diff"}}}}'
echo '{"summary": "Fine.", "comments": []}' > result.json
echo '{"type":"result","subtype":"success","is_error":false,"result":"Done.","usage":{"inputTokens":10,"outputTokens":5,"cacheReadTokens":100,"cacheWriteTokens":0}}'
"""


def test_a_run_of_a_stand_in_cursor_from_launch_to_its_cost(tmp_path, monkeypatch):
    """Everything but Cursor itself: the process the app starts, its log, its result, its tokens and its cost."""
    cli = tmp_path / "cursor-agent"
    cli.write_text(FAKE_CURSOR)
    cli.chmod(0o755)
    monkeypatch.setattr(cr, "find_cli", lambda: str(cli))
    workdir = tmp_path / "review"
    workdir.mkdir()
    proc = cr.start("acme/web#1", str(workdir), "chat-9", "origin/main")
    assert proc.wait(timeout=30) == 0
    assert cr.read_result(str(workdir))["summary"] == "Fine."
    assert cr.final_message(str(workdir)) == ("Done.", "Composer 2.5")
    assert cr.usage.pending() == []  # it hasn't been told it ended yet
    done = cr.credits(str(workdir), "chat-9")
    assert done["tokens"] == 115 and done["pending"] and cr.usage.pending() == ["chat-9"]
    assert "- shell: git diff" in (workdir / "session.md").read_text()
    cr.usage.sync("key", "me@acme.com", fetch=lambda *a: [
        {"conversationId": "chat-9", "chargedCents": 42.0, "model": "composer-2.5",
         "timestamp": str(int(time.time() * 1000))}])
    assert cr.credits(str(workdir), "chat-9")["total"] == 0.42
