import json
import os
import sys
import threading
import time

import pytest

import copilot_review
import harness
import history
import pr_reviewer as m
import settings_view
import stats_view
from conftest import key, load, make_pr
from test_explain import COMMENT, FakeProc, released, review  # noqa: F401


def test_switch_during_preparation_keeps_the_review_and_automatic_setup(app, monkeypatch):
    load(app, make_pr(1))
    pending, launches = [], []
    monkeypatch.setattr(threading, "Thread",
                        lambda target, args=(), daemon=None: type("Job", (), {
                            "start": lambda _: pending.append(lambda: target(*args))})())
    monkeypatch.setattr(m.cursor_review, "prepare", lambda *_: {"base": "main", "head": "abc"})

    def launch(pr, folder, ident, base, **options):
        launches.append((ident, options))
        return FakeProc()

    monkeypatch.setattr(m.cursor_review, "start", launch)
    app.config.update(cursor_model="cursor-reviewer", explain_model="cursor-explainer")
    app._start_review(key(1))
    assert app.set_harness("copilot") is None
    pending.pop(0)()

    job = app.state["reviews"][key(1)]
    assert launches[0][0] == job["chat"] == "chat-1"
    assert launches[0][1]["model"] == "cursor-reviewer"
    assert job["harness"] == "cursor"
    assert app._comment_setup(job, "0", True)["explain"]["model"] == "cursor-explainer"


def test_copilot_review_finishes_with_its_own_metrics_after_switching(app, monkeypatch):
    load(app, make_pr(1))
    monkeypatch.setattr(m.cursor_review, "prepare", lambda *_: {"base": "main", "head": "abc"})
    proc = FakeProc()
    launches = []

    def launch(pr, folder, ident, base, **options):
        launches.append(options)
        m.write_json(os.path.join(folder, "result.json"), {"summary": "Reviewed", "comments": []})
        m.write_json(os.path.join(folder, "usage.json"), {"totalNanoAiu": 4_000_000_000})
        return proc

    monkeypatch.setattr(copilot_review, "start", launch)
    app.config.update(harness="copilot", copilot_model="copilot-reviewer", copilot_effort="high",
                      copilot_max_ai_credits=45)
    app._start_review(key(1))
    assert launches[0]["model"] == "copilot-reviewer" and launches[0]["max_ai_credits"] == 45
    assert app.set_harness("cursor") is None
    proc.code = 0
    app._check_reviews()
    job = app.state["reviews"][key(1)]
    assert job["status"] == "done" and m.run_cost_label(job) == "4.0 AIC"
    [event] = history.load(m.history_path())
    assert event["harness"] == "copilot" and event["credits"] == 4 and event["effort"] == "high"
    assert app._month_spent("copilot") == 4 and app._month_spent("cursor") == 0


def test_manual_handoff_keeps_the_comment_chain_across_restart(app, review, monkeypatch):  # noqa: F811
    job = app.state["reviews"][key(1)]
    app.config.update(explain_model="cursor-explainer", copilot_explain_model="copilot-explainer")
    job.update(harness="cursor", setup=harness.setup(app.config, "cursor"))
    assert app.set_harness("copilot") is None
    original = dict(COMMENT, id=1)
    assert app.explain(key(1), "s", original, automatic=True) is None
    assert review[-1]["model"] == "cursor-explainer"
    assert app.explain(key(1), "s", COMMENT) is None
    entry = job["explains"]["0"]
    assert review[-1]["provider"] == "copilot" and review[-1]["model"] == "copilot-explainer"
    assert app.set_harness("cursor") is None
    markers = []
    monkeypatch.setattr(m.cursor_review, "started_as", lambda pid, marker: markers.append(marker) or True)
    restarted = m.PRReviewerApp()
    saved = restarted.state["reviews"][key(1)]
    assert entry["chat"] in markers and "chat-1" in markers
    assert restarted._comment_setup(saved, "0", True)["explain"]["model"] == "copilot-explainer"
    assert restarted._comment_setup(saved, "1", True)["explain"]["model"] == "cursor-explainer"


def test_copilot_launch_is_isolated_and_only_exposes_jira_reads(tmp_path, monkeypatch):
    home = tmp_path / "copilot-home"
    workdir = tmp_path / "review"
    workdir.mkdir()
    cli = tmp_path / "copilot"
    cli.touch()
    mcp = tmp_path / "my-mcp.json"
    mcp.write_text(json.dumps({"mcpServers": {
        "Atlassian Rovo MCP Server": {"type": "http", "url": "https://mcp.atlassian.com/v1/mcp",
                                      "tools": ["getJiraIssue", "editJiraIssue"]},
        "github": {"type": "http", "url": "https://example.test/mcp"},
    }}))
    monkeypatch.setattr(copilot_review, "APP_HOME", str(home))
    monkeypatch.setattr(copilot_review, "COPILOT_SETTINGS", str(tmp_path / "user-settings.json"))
    monkeypatch.setattr(copilot_review, "MCP_CONFIG", str(mcp))
    monkeypatch.setattr(copilot_review, "find_copilot", lambda: str(cli))
    monkeypatch.setattr(copilot_review, "_check_version", lambda *_: None)
    monkeypatch.setenv("COPILOT_ALLOW_ALL", "true")
    monkeypatch.setenv("GH_TOKEN", "fixture-not-a-real-token")
    called = []
    monkeypatch.setattr(copilot_review.subprocess, "Popen", lambda cmd, **kw: called.append((cmd, kw)))

    copilot_review.start(key(1), str(workdir), copilot_review.new_session(), "main", model="auto", effort="high",
                         context="long_context", max_ai_credits=45, agents=["prr-code"])
    [(cmd, options)] = called
    assert "--sandbox" in cmd and "--disallow-temp-dir" in cmd and "--disable-builtin-mcps" in cmd
    assert cmd[cmd.index("--max-ai-credits") + 1] == "45"
    assert "--allow-tool=atlassian(getJiraIssue)" in cmd and "--deny-tool=atlassian(editJiraIssue)" in cmd
    assert "--allow-tool=atlassian(getAccessibleAtlassianResources)" not in cmd
    assert options["env"]["COPILOT_HOME"] == str(home)
    assert "COPILOT_ALLOW_ALL" not in options["env"] and "GH_TOKEN" not in options["env"]
    policy = json.loads((home / "settings.json").read_text())["sandbox"]
    assert policy["userPolicy"]["network"] == {
        "allowOutbound": True, "allowLocalNetwork": False,
        "allowedHosts": ["mcp.atlassian.com", "auth.atlassian.com"]}
    assert not policy["allowBypass"] and "--deny-tool=url" in cmd
    assert ["github-mcp-server", "githubiq"] == [cmd[i + 1] for i, arg in enumerate(cmd)
                                                 if arg == "--disable-mcp-server"]
    assert json.loads((home / "mcp-config.json").read_text())["mcpServers"] == {
        "atlassian": {"type": "http", "url": "https://mcp.atlassian.com/v1/mcp", "tools": ["getJiraIssue"]}}

    (workdir / "copilot.log").write_text(json.dumps({
        "type": "session.mcp_server_status_changed", "data": {"serverName": "atlassian", "status": "needs-auth"},
    }) + "\n")
    result = {"tickets": [{"key": "FAKE-123", "read": False, "reason": ""}]}
    assert copilot_review.note_access(workdir, result)
    assert result["tickets"][0]["reason"] == copilot_review.SIGN_IN

    mcp.write_text(json.dumps({"mcpServers": {
        "Lookalike": {"url": "https://mcp.atlassian.com.example.test/mcp"},
        "Writes only": {"url": "https://mcp.atlassian.com/v1/mcp", "tools": ["editJiraIssue"]},
    }}))
    copilot_review.start(key(1), str(workdir), copilot_review.new_session(), "main", agents=["prr-code"])
    assert json.loads((home / "mcp-config.json").read_text()) == {"mcpServers": {}}
    assert json.loads((home / "settings.json").read_text())["sandbox"]["userPolicy"]["network"] == {
        "allowOutbound": False, "allowLocalNetwork": False}


def test_copilot_review_shows_the_startup_error_without_a_session(tmp_path):
    (tmp_path / "copilot.log").write_text(
        "\x1b[31mInvalid --allow-tool value. Error: Invalid rule format: "
        "Atlassian Rovo MCP Server(getJiraIssue)\x1b[0m\n")
    with pytest.raises(RuntimeError, match="Copilot stopped before writing a result: Invalid --allow-tool value"):
        m.read_review(tmp_path, {"harness": "copilot"})


def test_copilot_usage_checkpoint_and_final_metrics(tmp_path, monkeypatch):
    home = tmp_path / "copilot"
    monkeypatch.setattr(copilot_review, "APP_HOME", str(home))
    monkeypatch.setattr(copilot_review, "SESSION_STATE", str(tmp_path / "old-sessions"))
    ident = copilot_review.new_session()
    log = home / "session-state" / ident / "events.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"type": "session.usage_checkpoint", "data": {"totalNanoAiu": 2_500_000_000}}) + "\n")
    assert copilot_review.credits_so_far(ident) == 2.5
    assert copilot_review.credits(tmp_path, ident)["total"] == 2.5
    with log.open("a") as f:
        f.write(json.dumps({"type": "session.shutdown", "data": {
            "totalNanoAiu": 3_000_000_000, "agentMetrics": {"main": {
                "totalNanoAiu": 3_000_000_000, "modelMetrics": {
                    "fixture-model": {"totalNanoAiu": 3_000_000_000, "usage": {"inputTokens": 80, "outputTokens": 20}}
                },
            }},
        }}) + "\n")
    assert copilot_review.credits(tmp_path, ident) == {
        "total": 3, "agents": [("Orchestrator", 3)], "models": [("fixture-model", 3)], "tokens": 100}


def test_budgets_and_mixed_review_totals_are_independent(app):
    app.config.update(harness="cursor", monthly_budget_usd=5, monthly_budget=10)
    history.append(m.history_path(), {"event": "review", "key": key(1), "credits": 9, "harness": "copilot"})
    history.append(m.history_path(), {"event": "review", "key": key(1), "credits": 3, "harness": "cursor"})
    history.append(m.history_path(), {"event": "explain", "key": key(1), "credits": 2, "harness": "copilot"})
    assert not app._over_budget() and app._over_budget("copilot")
    job = {"harness": "copilot", "credits": {"total": 9}, "spent": {"explain": [1, 2]}}
    m.usage._update("cursor-chat", lambda entry: entry.update(cents=300))
    app._add_spent(job, "explain", {"chat": "cursor-chat", "harness": "cursor"}, {"total": 0})
    assert m.cost_label(None, app.spending(job)) == "11.0 AIC + $3.00"


def test_legacy_copilot_active_review_and_followup_reconnect_to_the_original_pids(app, monkeypatch):
    job = {"status": "running", "session": "old-main", "pid": 1234, "effort": "medium",
           "explains": {"0": {"status": "running", "session": "old-explain", "pid": 4321}}}
    app.state["reviews"][key(1)] = job
    app._save_state()
    markers = []
    monkeypatch.setattr(m.cursor_review, "started_as", lambda pid, marker: markers.append((pid, marker)) or True)
    monkeypatch.setattr(m.explainer, "adopt_checkout", lambda *_: None)
    restarted = m.PRReviewerApp()
    assert markers == [(1234, "old-main"), (4321, "old-explain")]
    assert restarted.state["reviews"][key(1)]["explains"]["0"]["harness"] == "copilot"


def test_stale_model_response_does_not_replace_selected_harness(app, monkeypatch):
    app.config["harness"] = "copilot"
    app.settings_window = object()
    updates = []
    monkeypatch.setattr(app, "_update_settings", lambda *_: updates.append(harness.selected(app.config)))
    app._got_models("cursor", ["cursor-model"], None)
    assert not updates
    app._got_models("copilot", [], "CLI missing")
    assert updates == ["copilot"] and app.models["copilot"] == ([], "CLI missing")


def test_copilot_catalog_falls_back_if_acp_stalls_mid_reply(tmp_path, monkeypatch):
    cli = tmp_path / "copilot"
    cli.write_text(f"#!{sys.executable}\n" + """\
import sys
import time

if '--acp' not in sys.argv:
    print('  `model`: model id\\n    - "fallback-model"')
else:
    sys.stdin.readline()
    print('{"jsonrpc": "2.0", "id": 1,', end="", flush=True)
    time.sleep(5)
""")
    cli.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    local_bin = tmp_path / ".local" / "bin"
    local_bin.mkdir(parents=True)
    cli.rename(local_bin / "copilot")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(copilot_review, "APP_HOME", str(tmp_path / "profile"))
    monkeypatch.setattr(copilot_review, "COPILOT_SETTINGS", str(tmp_path / "settings.json"))
    assert copilot_review.find_copilot() == str(local_bin / "copilot")
    available = copilot_review.available_models
    monkeypatch.setattr(copilot_review, "available_models", lambda: available(timeout=0.5))
    started = time.monotonic()
    assert copilot_review.models() == ["fallback-model"]
    assert time.monotonic() - started < 4  # the fallback runs before the stalled child exits


def test_settings_and_statistics_use_real_popup_controls(app, monkeypatch):
    monkeypatch.setattr(app, "_fetch_models", lambda _: None)
    app.settings_window = settings_view.SettingsWindow(app)
    app._update_settings({})
    window = app.settings_window
    assert window.harness_popup.titleOfSelectedItem() == "Cursor"
    assert window.copilot_controls["copilot_effort"][1].isHidden()
    window.harness_popup.selectItemWithTitle_("Copilot")
    window._pick_harness()
    assert window.harness_popup.titleOfSelectedItem() == "Copilot"
    assert not window.copilot_controls["copilot_effort"][1].isHidden()
    assert window.fields["budget"]["unit"].stringValue() == "AIC"
    stats = stats_view.StatsWindow(harness.selected(app.config))
    stats.update([], budgets={"copilot": 20, "cursor": 5}, spending={"copilot": 1, "cursor": 2})
    stats.provider_popup.selectItemWithTitle_("Cursor")
    stats._pick_provider()
    assert stats.provider == "cursor" and harness.selected(app.config) == "copilot"
