"""The Settings window's changes: each is saved to the config, or explains what's wrong with the input."""
import pytest

import pr_reviewer as m
from conftest import NOW, key, load, make_pr


@pytest.mark.parametrize("text, minimum, minutes", [
    ("15", 1, 15), (" 2.5 ", 1, 2.5), ("0", 0, 0), ("0", 1, None), ("", 1, None), ("soon", 1, None),
    ("nan", 0, None), ("inf", 1, None), ("-3", 0, None),
])
def test_parse_minutes(text, minimum, minutes):
    if minutes is None:
        with pytest.raises(ValueError):
            m.parse_minutes(text, minimum)
    else:
        assert m.parse_minutes(text, minimum) == minutes
        assert type(m.parse_minutes(text, minimum)) is type(minutes)


@pytest.mark.parametrize("text, budget", [("500", 500), ("12.5", 12.5), ("  ", None), ("", None)])
def test_parse_budget(text, budget):
    assert m.parse_budget(text) == budget


@pytest.mark.parametrize("text", ["0", "-1", "lots", "inf"])
def test_parse_budget_rejects(text):
    with pytest.raises(ValueError):
        m.parse_budget(text)


def test_track_and_remove_repos(app):
    assert app.track_repo("https://github.com/acme/api/pulls") is None
    assert [m.repo_key(r) for r in m.load_config()["repos"]] == ["acme/web", "acme/api"]
    assert app.track_repo("Acme/API") == "Already tracking acme/api"
    assert app.track_repo("not a repo").startswith("Not a repo")

    load(app, make_pr(1))
    app.state["reviews"][key(1)] = {"status": "failed", "error": "x"}
    app.remove_repo("acme/web")
    assert [m.repo_key(r) for r in m.load_config()["repos"]] == ["acme/api"]
    assert app.state["reviews"] == {} and "acme/web" not in app.state["known"]


def test_numbers_are_saved_or_explained(app):
    assert app.set_poll("5") is None and app.set_wait("0") is None and app.set_budget("250") is None
    config = m.load_config()
    assert (config["poll_minutes"], config["automation"]["wait_minutes"], config["monthly_budget_usd"]) == (5, 0, 250)

    assert app.set_poll("0") and app.set_wait("-1") and app.set_budget("-5")
    assert m.load_config() == config  # nothing saved
    assert app.set_budget("") is None
    assert "monthly_budget_usd" not in m.load_config()


def test_author_lists(app):
    app.set_authors("block", "@renovate[bot], dependabot")
    assert m.load_config()["block"] == ["renovate[bot]", "dependabot"]


def test_both_lists_keep_their_logins_and_the_filter_picks_one(app):
    assert app.set_authors("allow", "alice") is None and app.set_authors("block", "renovate") is None
    assert m.load_config()["author_filter"] == "none"  # editing a list doesn't put it in use
    app.set_author_filter("block")
    config = m.load_config()
    assert config["author_filter"] == "block"
    assert config["allow"] == ["alice"] and config["block"] == ["renovate"]


def test_automation_switches(app, monkeypatch):
    app.set_automation("review", True)
    automation = m.load_config()["automation"]
    assert automation["review"] and automation["since"] >= NOW  # not the backlog

    answers = iter([0, 1])  # cancel, then turn on
    monkeypatch.setattr(m.rumps, "alert", lambda *a, **kw: next(answers))
    app.set_automation("approve", True)
    assert not m.load_config()["automation"]["approve"]
    app.set_automation("approve", True)
    assert m.load_config()["automation"]["approve"]
    app.set_automation("approve", False)  # no question to turn it off
    assert not m.load_config()["automation"]["approve"]


def test_budget_share_is_colored(app):
    app.month_spent = 10.0
    assert app._spending_summary() == [("Today $10.00 · this week $10.00 · this month $10.00", None)]
    app.config["monthly_budget_usd"] = 100
    assert ("10%", m.GREEN) in app._spending_summary()
    app.month_spent = 85.0
    assert ("85%", m.AMBER) in app._spending_summary()
    app.month_spent = 100.0
    assert app._spending_summary()[0] == ("⚠︎ Over budget", m.RED)


def test_repo_admins(app):
    assert app.set_admins("Acme/Web", "@Alice, bob") is None
    config = m.load_config()
    assert config["repos"][0]["admins"] == ["Alice", "bob"]
    assert m.repo_admins(config, "ACME/web#7") == ["Alice", "bob"] and m.repo_admins(config, "acme/api#1") == []
    assert app.set_admins("acme/api", "carol") == "Not tracking acme/api"
    app.set_admins("acme/web", "")
    assert "admins" not in m.load_config()["repos"][0]


def test_reviews_get_the_repos_admins(app, monkeypatch):
    given = []
    monkeypatch.setattr(m.cursor_review, "prepare",
                        lambda key, workdir, clones, token, admins, profile=None: given.append(admins) or {"base": "main"})
    monkeypatch.setattr(m.cursor_review, "start", lambda *a, **kw: None)
    monkeypatch.setattr(app, "_review_started", lambda *a: None)
    load(app, make_pr(1))
    app.set_admins("acme/web", "alice")
    app._start_review(key(1))
    assert given == [["alice"]]


def test_reviews_start_with_the_chosen_model_and_subagents(app, monkeypatch):
    started = []
    monkeypatch.setattr(m.cursor_review, "prepare", lambda key, workdir, clones, token, admins, profile=None: {"base": "main"})
    monkeypatch.setattr(m.cursor_review, "start", lambda *a, **kw: started.append(kw) or None)
    monkeypatch.setattr(app, "_review_started", lambda *a: None)
    load(app, make_pr(1))
    app.set_model("claude-opus-5")
    app.set_agent("prr-conventions", False)
    app._start_review(key(1))
    assert started[0] == {"model": "claude-opus-5",
                          "agents": ["prr-acceptance", "prr-docs", "prr-code", "prr-tests", "prr-simplicity",
                                     "prr-verify"]}
    job = app.state["reviews"][key(1)]
    assert job["model"] == "claude-opus-5" and "effort" not in job and "context" not in job
    assert job["verified"]  # only what verification signs off will reach me


def test_both_model_dropdowns_recover_after_sign_in_and_save_separate_picks(app, monkeypatch):
    settings = m.settings_view.SettingsWindow(app)
    app.settings_window = settings
    app.set_model("claude-opus-5", "explain_model")
    monkeypatch.setattr(m.cursor_review, "default_model", lambda: "composer-2.5")
    monkeypatch.setattr(settings, "show", lambda **kwargs: None)  # exercise AppKit controls without showing a window
    outcomes = iter([RuntimeError("Sign in with `cursor-agent login`."), ["composer-2.5", "claude-opus-5"]])

    def models():
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(m.cursor_review, "models", models)
    app.show_settings()
    assert "cursor-agent login" in settings.model_hint.stringValue()
    assert "cursor-agent login" in settings.explain_hint.stringValue()
    assert settings.model_popup.itemTitles() == ["Cursor default (composer-2.5)", "Auto: Cursor picks"]
    assert settings.explain_popup.titleOfSelectedItem() == "claude-opus-5 (configured)"

    app.show_settings()
    for popup in (settings.model_popup, settings.explain_popup):
        assert {"composer-2.5", "claude-opus-5"} <= set(popup.itemTitles())
    assert settings.explain_popup.titleOfSelectedItem() == "claude-opus-5"
    assert "cursor-agent login" not in settings.explain_hint.stringValue()
    settings.model_popup.selectItemWithTitle_("claude-opus-5")
    settings._pick_model()
    settings.explain_popup.selectItemWithTitle_("composer-2.5")
    settings._pick_explain_model()
    config = m.load_config()
    assert config["cursor_model"] == "claude-opus-5"
    assert config["explain_model"] == "composer-2.5"

    settings.model_popup.selectItemAtIndex_(0)  # Cursor default
    settings._pick_model()
    assert "cursor_model" not in m.load_config()
    assert m.load_config()["explain_model"] == "composer-2.5"


def test_model_dropdowns_switch_back_to_the_cached_harness_and_save_the_visible_choice(app, monkeypatch):
    settings = m.settings_view.SettingsWindow(app)
    app.settings_window = settings
    monkeypatch.setattr(app, "_render", lambda: app._update_settings({}))
    monkeypatch.setattr(m.cursor_review, "default_model", lambda: None)
    monkeypatch.setattr(m.copilot_review, "default_model", lambda: None)
    monkeypatch.setattr(app, "_fetch_models", lambda provider: app.models_loading.add(provider))
    app.config.update(cursor_model="cursor-one", explain_model="cursor-two",
                      copilot_model="copilot-two", copilot_explain_model="copilot-one")
    app._got_models("cursor", ["cursor-one", "cursor-two"], None)

    def pick(provider):
        settings.harness_popup.selectItemWithTitle_(provider)
        settings._pick_harness()

    def assert_models(provider, models, review, explain):
        for popup in (settings.model_popup, settings.explain_popup):
            assert [title for title in popup.itemTitles() if title] == [
                f"{provider} default", f"Auto: {provider} picks", *models]
        assert settings.model_popup.titleOfSelectedItem() == review
        assert settings.explain_popup.titleOfSelectedItem() == explain

    assert_models("Cursor", ["cursor-one", "cursor-two"], "cursor-one", "cursor-two")
    pick("Copilot")
    assert "Loading models from Copilot CLI" in settings.model_hint.stringValue()
    assert "cursor-one" not in settings.model_popup.itemTitles()
    assert "cursor-two" not in settings.explain_popup.itemTitles()
    app._got_models("copilot", ["copilot-one", "copilot-two"], None)
    assert_models("Copilot", ["copilot-one", "copilot-two"], "copilot-two", "copilot-one")

    pick("Cursor")
    assert_models("Cursor", ["cursor-one", "cursor-two"], "cursor-one", "cursor-two")
    pick("Copilot")
    assert_models("Copilot", ["copilot-one", "copilot-two"], "copilot-two", "copilot-one")
    app._got_models("cursor", ["cursor-late"], None)
    assert_models("Copilot", ["copilot-one", "copilot-two"], "copilot-two", "copilot-one")

    settings.model_popup.selectItemWithTitle_("copilot-one")
    settings._pick_model()
    settings.explain_popup.selectItemWithTitle_("copilot-two")
    settings._pick_explain_model()
    config = m.load_config()
    assert (config["copilot_model"], config["copilot_explain_model"]) == ("copilot-one", "copilot-two")
    assert (config["cursor_model"], config["explain_model"]) == ("cursor-one", "cursor-two")
