"""Jira tickets: Cursor reads the ones a PR names with my Atlassian MCP server, and a ticket it couldn't open is
flagged in red, with what I can do about it."""
import json
import os

import pr_reviewer as m
from conftest import NOW, key, load, make_pr

cr = m.cursor_review
ATLASSIAN = {"mcpServers": {"jira": {"type": "http", "url": "https://mcp.atlassian.com/v1/mcp/authv2"},
                            "other": {"type": "http", "url": "https://example.com/mcp"}}}


def tool_line(server, outcome):
    """A tool call of an MCP server in Cursor's log, with what came of it."""
    return json.dumps({"type": "tool_call", "subtype": "completed", "tool_call": {"mcpToolCall": {
        "args": {"providerIdentifier": server, "toolName": "getJiraIssue"}, "result": outcome}}}) + "\n"


NEEDS_AUTH = {"error": "The MCP server needs authentication: sign in again."}
CONNECTED = {"success": {"content": "ABC-1: the ticket"}}


def write_config(config=ATLASSIAN):
    with open(cr.MCP_CONFIG, "w") as f:
        json.dump(config, f)


def test_the_atlassian_server_is_found_by_its_url():
    assert cr.atlassian_server() is None  # no config
    write_config()
    assert cr.atlassian_server() == "jira"
    write_config({"mcpServers": {"x": {"url": "https://evil.example/atlassian.com/"}}})
    assert cr.atlassian_server() is None


def test_reviews_may_read_tickets_but_not_write_to_jira(tmp_path, monkeypatch):
    configs = []
    monkeypatch.setattr(cr, "find_cli", lambda: "cursor-agent")
    monkeypatch.setattr(cr.subprocess, "run", lambda cmd, **kw: configs.append(("run", cmd)))
    monkeypatch.setattr(cr.subprocess, "Popen",
                        lambda cmd, env=None, **kw: configs.append(("popen", env["CURSOR_CONFIG_DIR"])))

    def permissions(chat):
        with open(os.path.join(cr.RUN_CONFIG_ROOT, chat, "cli-config.json")) as f:
            return json.load(f)["permissions"]

    cr.start("acme/web#1", str(tmp_path), "c1", "main")
    assert not any("Jira" in rule for rule in permissions("c1")["allow"] + permissions("c1")["deny"])  # no server
    assert [kind for kind, _ in configs] == ["popen"]  # and no MCP server to approve
    write_config()
    cr.start("acme/web#1", str(tmp_path), "c2", "main")
    assert "Mcp(jira:getJiraIssue)" in permissions("c2")["allow"]
    assert {f"Mcp(jira:{t})" for t in ("createJiraIssue", "addCommentToJiraIssue", "updateConfluencePage")} \
        <= set(permissions("c2")["deny"])
    assert ("run", ["cursor-agent", "mcp", "enable", "jira"]) in configs  # approved for the folder: only this one


def test_tickets_are_read_from_the_result(tmp_path):
    (tmp_path / "result.json").write_text(json.dumps({"summary": "S", "comments": [], "tickets": [
        {"key": "SBEUJE-5121", "read": False, "reason": "asked to sign in"},
        {"key": "ABC-1", "read": True},
        {"key": "not a key", "read": False},
        "ABC-2",
    ]}))
    result = cr.read_result(str(tmp_path))
    assert result["tickets"] == [{"key": "SBEUJE-5121", "read": False, "skipped": False, "reason": "asked to sign in",
                                  "via": None},
                                 {"key": "ABC-1", "read": True, "skipped": False, "reason": "", "via": None}]
    assert [t["key"] for t in cr.unread_tickets(result)] == ["SBEUJE-5121"]


def test_a_ticket_left_unopened_on_purpose_isnt_a_failure(tmp_path):
    (tmp_path / "result.json").write_text(json.dumps({"summary": "S", "comments": [], "tickets": [
        {"key": "ABC-100", "read": False, "skipped": True, "reason": "Named as parent context only."},
        {"key": "ABC-1", "read": True, "skipped": True},  # read after all: not skipped
        {"key": "ABC-2", "read": False, "reason": "asked to sign in"},
    ]}))
    result = cr.read_result(str(tmp_path))
    assert [t["key"] for t in cr.skipped_tickets(result)] == ["ABC-100"]
    assert [t["key"] for t in cr.unread_tickets(result)] == ["ABC-2"]
    assert cr.note_access(str(tmp_path), result)  # no Atlassian server: only the one it tried says so
    assert result["tickets"][0]["reason"] == "Named as parent context only."


def test_a_review_that_only_skipped_a_ticket_shows_nothing_in_red(app, monkeypatch):
    load(app, make_pr(1, ready_h=5))
    app.state["reviews"][key(1)] = {"status": "running", "session": "s", "started": NOW, "pid": 1}
    workdir = m.review_dir(key(1))
    os.makedirs(workdir)
    with open(os.path.join(workdir, "result.json"), "w") as f:
        json.dump({"summary": "S", "comments": [], "tickets": [
            {"key": "ABC-100", "read": False, "skipped": True, "reason": "Parent context only."}]}, f)
    monkeypatch.setattr(cr, "alive", lambda pid: False)
    monkeypatch.setattr(cr, "credits", lambda workdir, chat: {"total": 1.0, "agents": []})
    app._check_reviews()
    job = app.state["reviews"][key(1)]
    assert job["status"] == "done" and job["unread_tickets"] == []
    assert all(rgb != m.RED for _, rgb in app._review_detail(job, app.info["acme/web"]["prs"][0], NOW))


def test_an_older_result_has_no_tickets(tmp_path):
    (tmp_path / "result.json").write_text(json.dumps({"summary": "S", "comments": []}))
    assert cr.read_result(str(tmp_path))["tickets"] == []


def unread(reason="couldn't open it"):
    return {"tickets": [{"key": "ABC-1", "read": False, "reason": reason}, {"key": "ABC-2", "read": True,
                                                                             "reason": ""}]}


def test_a_ticket_left_unread_for_a_sign_in_says_so(tmp_path):
    write_config()
    (tmp_path / "cursor.log").write_text(tool_line("other", CONNECTED) + tool_line("jira", NEEDS_AUTH))
    result = unread()
    assert cr.note_access(str(tmp_path), result)
    assert result["tickets"][0]["reason"] == cr.SIGN_IN
    assert result["tickets"][1]["reason"] == ""  # it was read


def test_cursors_reason_stays_when_atlassian_answered(tmp_path):
    write_config()
    (tmp_path / "cursor.log").write_text(tool_line("jira", CONNECTED))
    result = unread("Ticket not found.")
    assert not cr.note_access(str(tmp_path), result)
    assert result["tickets"][0]["reason"] == "Ticket not found."


def test_a_ticket_left_unread_without_an_atlassian_server_says_so(tmp_path):
    result = unread()
    assert cr.note_access(str(tmp_path), result)
    assert "no Atlassian MCP server" in result["tickets"][0]["reason"]


def test_a_finished_review_shows_the_tickets_it_couldnt_open_in_red(app, monkeypatch, notes):
    write_config()
    load(app, make_pr(1, ready_h=5))
    app.state["reviews"][key(1)] = {"status": "running", "session": "s", "started": NOW, "pid": 1}
    workdir = m.review_dir(key(1))
    os.makedirs(workdir)
    with open(os.path.join(workdir, "result.json"), "w") as f:
        json.dump({"summary": "S", "comments": [], **unread()}, f)
    with open(os.path.join(workdir, "cursor.log"), "w") as f:
        f.write(tool_line("jira", NEEDS_AUTH))
    monkeypatch.setattr(cr, "alive", lambda pid: False)
    monkeypatch.setattr(cr, "credits", lambda workdir, chat: {"total": 1.0, "agents": []})
    app._check_reviews()
    job = app.state["reviews"][key(1)]
    assert job["status"] == "done" and job["unread_tickets"] == ["ABC-1"]
    assert cr.read_result(workdir)["tickets"][0]["reason"] == cr.SIGN_IN  # kept for the window
    assert (" · ⚠︎ couldn't open ABC-1", m.RED) in app._review_detail(job, app.info["acme/web"]["prs"][0], NOW)


def test_a_review_that_read_its_tickets_shows_nothing_in_red(app):
    job = {"status": "done", "comments": 0, "credits": {"total": 1.0}, "unread_tickets": [], "head": "h",
           "started": NOW}
    assert all(rgb != m.RED for _, rgb in app._review_detail(job, make_pr(1), NOW))
