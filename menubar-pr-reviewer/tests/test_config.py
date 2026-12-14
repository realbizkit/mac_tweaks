"""The config file, and the command line that edits it."""
import json

import pytest

import pr_reviewer as m


def test_defaults_for_missing_and_bad_values(config_path):
    config_path.write_text(json.dumps({"repos": [], "monthly_budget_usd": -5, "poll_minutes": "often",
                                       "automation": {"wait_minutes": True, "review": "yes", "approve": True}}))
    config = m.load_config()
    assert "monthly_budget_usd" not in config
    assert config["poll_minutes"] == 15
    assert config["automation"] == {"wait_minutes": 30, "review": False, "push": False, "approve": True,
                                    "explain": False, "recheck": False}
    assert config["allow"] == [] and config["block"] == []


def test_review_model(config_path):
    config_path.write_text(json.dumps({"repos": [], "cursor_model": "gpt-6.1-sol"}))
    assert m.load_config()["cursor_model"] == "gpt-6.1-sol"
    for bad in ("", " ", 5, None):
        config_path.write_text(json.dumps({"repos": [], "cursor_model": bad}))
        assert "cursor_model" not in m.load_config()  # Cursor's default


def test_settings_from_the_copilot_days_are_preserved_without_changing_the_default(config_path):
    config_path.write_text(json.dumps({
        "repos": [], "monthly_budget": 250, "copilot_max_ai_credits": 50, "copilot_model": "claude-sonnet-5.5",
        "copilot_effort": "max", "copilot_context": "default", "explain_effort": "low", "explain_context": "default",
        "explain_model": "old-explainer",
        "copilot_agents_off": ["prr-simplicity"], "copilot_agent_colors": {"prr-code": "#112233"}}))
    config = m.load_config()
    assert m.harness.selected(config) == "cursor"
    assert config["monthly_budget"] == 250 and config["copilot_max_ai_credits"] == 50
    assert m.harness.setup(config, "copilot") == {
        "harness": "copilot", "review": {"model": "claude-sonnet-5.5", "effort": "max", "context": "default"},
        "explain": {"model": "old-explainer", "effort": "low", "context": "default"}}
    assert "monthly_budget_usd" not in config and "cursor_model" not in config and "explain_model" not in config
    assert config["cursor_agents_off"] == ["prr-simplicity"]  # the checks and their colours carry over
    assert config["cursor_agent_colors"] == {"prr-code": "#112233"}


def test_cli_selects_the_budget_and_stats_without_switching_settings(config_path, capsys):
    config_path.write_text(json.dumps({"harness": "cursor", "monthly_budget_usd": 10}))
    assert cli(capsys, "budget", "30", "--harness", "copilot") == "30.0 AIC a month, 0.0 AIC used"
    assert cli(capsys, "budget") == "$10.00 a month, $0.00 used"
    assert "0.0 AIC" in cli(capsys, "stats", "--harness", "copilot")
    assert m.load_config()["harness"] == "cursor"


def test_the_account_email_is_kept_only_when_it_is_one(config_path):
    config_path.write_text(json.dumps({"repos": [], "cursor_email": "me@acme.com"}))
    assert m.load_config()["cursor_email"] == "me@acme.com"
    config_path.write_text(json.dumps({"repos": [], "cursor_email": "me"}))
    assert "cursor_email" not in m.load_config()


def test_a_broken_config_is_an_error(config_path):
    config_path.write_text(json.dumps({"repos": [{"owner": "a"}]}))
    with pytest.raises(ValueError):
        m.load_config()
    config_path.write_text(json.dumps({"repos": [{"owner": "a", "repo": "b", "admins": "alice"}]}))
    with pytest.raises(ValueError, match="admins"):
        m.load_config()


@pytest.mark.parametrize("text, repo", [
    ("owner/repo", "owner/repo"),
    ("https://github.com/owner/repo", "owner/repo"),
    ("https://github.com/owner/repo.git", "owner/repo"),
    ("https://github.com/owner/repo/pull/12/files", "owner/repo"),
    ("not a repo", None),
])
def test_parse_repo(text, repo):
    parsed = m.parse_repo(text)
    assert (m.repo_key(parsed) if parsed else None) == repo


def test_parse_logins():
    assert m.parse_logins("alice, @Bob,  carol alice") == ["alice", "Bob", "carol"]


def cli(capsys, *args):
    m.cli(list(args))
    return capsys.readouterr().out.strip()


def test_cli(config_path, capsys):
    assert cli(capsys, "add", "https://github.com/acme/web/pull/3") == "Tracking acme/web"
    assert cli(capsys, "add", "acme/web") == "Already tracking acme/web"
    assert cli(capsys, "allow", "alice", "@Bob,carol") == "alice, Bob, carol"
    assert cli(capsys, "allow", "--remove", "bob") == "alice, carol"
    assert cli(capsys, "block", "renovate[bot]") == "renovate[bot]"  # both lists can have logins
    assert cli(capsys, "filter") == "none"  # editing a list doesn't put it in use
    assert cli(capsys, "filter", "block") == "block"
    assert cli(capsys, "allow", "--remove", "alice", "carol") == "(everyone)"
    assert cli(capsys, "budget", "250") == "$250.00 a month, $0.00 used"
    assert cli(capsys, "budget", "--off") == "No limit, $0.00 used this month"
    assert cli(capsys, "list").splitlines() == ["acme/web", "filter: block", "allow: (everyone)",
                                                     "block: renovate[bot]"]
    assert cli(capsys, "admins", "Acme/Web", "alice", "@Bob") == "alice, Bob"
    assert cli(capsys, "admins", "acme/web", "bob") == "alice, Bob"
    assert cli(capsys, "list").splitlines()[0] == "acme/web  admins: alice, Bob"
    assert cli(capsys, "admins", "acme/web", "--remove", "alice", "bob") == "(none)"
    assert "admins" not in m.load_config()["repos"][0]
    with pytest.raises(SystemExit, match="Not tracked"):
        m.cli(["admins", "nope/x", "alice"])
    with pytest.raises(SystemExit):
        m.cli(["remove", "nope/x"])
    with pytest.raises(SystemExit):
        m.cli(["budget", "-5"])
    assert cli(capsys, "remove", "acme/web") == "Removed acme/web"


def test_subagents_that_are_off(config_path):
    config_path.write_text(json.dumps({"repos": []}))
    assert m.review_agents(m.load_config()) == m.cursor_review.SUBAGENTS  # all on by default
    config_path.write_text(json.dumps({"repos": [], "cursor_agents_off": ["prr-docs", "prr-gone", 5]}))
    config = m.load_config()
    assert config["cursor_agents_off"] == ["prr-docs"]
    assert "prr-docs" not in m.review_agents(config)
    for bad in ("prr-docs", m.cursor_review.SUBAGENTS):  # not a list; every one off
        config_path.write_text(json.dumps({"repos": [], "cursor_agents_off": bad}))
        assert m.load_config()["cursor_agents_off"] == []
