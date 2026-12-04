"""What the runs cost: the ledger, and the admin API's usage events matched to the runs that made them."""
import json

import pytest

import usage
from conftest import NOW

ADMIN_KEY = usage.admin_key  # the real one: conftest stubs it for the other tests


def event(chat, cents, model="composer-2.5", at=NOW, **more):
    return {"conversationId": chat, "chargedCents": cents, "model": model, "timestamp": str(int(at * 1000)), **more}


def run(chat, start, end=None):
    usage.start(chat, at=start)
    if end:
        usage.finish(chat, tokens=100, at=end)


def test_a_run_is_in_the_ledger_from_its_start_and_its_cost_is_unknown_not_zero():
    run("c1", NOW - 60)
    assert usage.entry("c1")["end"] is None and usage.cost("c1") is None
    assert usage.pending() == []  # still running: nothing to ask the API about
    usage.finish("c1", tokens=900, at=NOW)
    usage.finish("c1", tokens=900, at=NOW + 5)  # told twice: the first end stands
    assert usage.entry("c1")["end"] == NOW and usage.tokens("c1") == 900
    assert usage.pending() == ["c1"] and usage.cost("c1") is None
    assert usage.cost("nobody") is None and usage.cost(None) is None


def test_each_event_goes_to_the_chat_it_names_and_costs_what_it_was_charged():
    run("c1", NOW - 100, NOW - 50)
    run("c2", NOW - 100, NOW - 50)  # at the same time: only the conversation id tells them apart
    events = [event("c1", 12.5), event("c1", 7.5, model="gpt-5"), event("c2", 100, at=NOW - 70),
              event("somebody-else", 99)]
    found = usage.attribute(events, usage.load()["sessions"], NOW)
    assert found["c1"] == {"cents": 20.0, "models": {"composer-2.5": 12.5, "gpt-5": 7.5}, "events": 2}
    assert found["c2"]["cents"] == 100 and "somebody-else" not in found


def test_an_event_of_a_subagents_own_chat_goes_to_the_one_run_going_on_then():
    run("c1", NOW - 100, NOW - 50)
    run("c2", NOW + 1000, NOW + 1100)
    sessions = usage.load()["sessions"]
    sub = event("a-subagents-chat", 30, at=NOW - 80)
    assert usage.attribute([sub], sessions, NOW)["c1"]["cents"] == 30
    assert usage.attribute([event("a-subagents-chat", 30, at=NOW + 500)], sessions, NOW) == {}  # nobody's
    run("c3", NOW - 90, NOW - 60)  # now two were going on: there's no telling whose it was
    assert usage.attribute([sub], usage.load()["sessions"], NOW) == {}


def test_the_charge_includes_cursors_fee_else_the_models_own_cost():
    assert usage.event_cents({"chargedCents": 21.36, "tokenUsage": {"totalCents": 20.18}}) == 21.36
    assert usage.event_cents({"tokenUsage": {"totalCents": 20.18}}) == 20.18
    assert usage.event_cents({"chargedCents": True}) == 0.0 and usage.event_cents({}) == 0.0


def test_sync_updates_the_runs_and_settles_them_once_their_events_must_be_all_in():
    run("c1", NOW - 600, NOW - 300)
    asked = []

    def fetch(key, email, start, end):
        asked.append((key, email, start, end))
        return [event("c1", 250.0, at=NOW - 400)]

    assert usage.sync("k", "me@acme.com", NOW, fetch=fetch) == 1
    assert asked == [("k", "me@acme.com", NOW - 600 - usage.SLACK, NOW)]  # from the earliest run's start
    assert usage.cost("c1") == 2.5 and usage.models("c1") == [("composer-2.5", 2.5)]
    assert not usage.entry("c1")["settled"] and usage.pending() == ["c1"]  # more may still come
    later = NOW + usage.SETTLE_AFTER
    usage.sync("k", "me@acme.com", later, fetch=lambda *a: [event("c1", 250.0, at=NOW - 400),
                                                             event("c1", 50.0, at=NOW - 350)])
    assert usage.cost("c1") == 3.0 and usage.entry("c1")["settled"] and usage.pending() == []
    assert usage.sync("k", "me@acme.com", later, fetch=lambda *a: pytest.fail("nothing left to ask")) == 0


def test_a_run_with_no_events_by_the_time_it_settles_cost_nothing():
    run("c1", NOW - 600, NOW - 300)
    usage.sync("k", "me", NOW + usage.SETTLE_AFTER, fetch=lambda *a: [])
    assert usage.cost("c1") == 0.0 and usage.entry("c1")["settled"]


def test_an_api_that_cant_be_asked_leaves_the_runs_as_they_were():
    run("c1", NOW - 600, NOW - 300)

    def fetch(*args):
        raise RuntimeError("Cursor refused the admin API key.")

    with pytest.raises(RuntimeError, match="refused"):
        usage.sync("k", "me", NOW, fetch=fetch)
    assert usage.cost("c1") is None and usage.pending() == ["c1"]


def test_every_page_of_events_is_read():
    pages = {1: {"usageEvents": [{"a": 1}], "pagination": {"hasNextPage": True}},
             2: {"usageEvents": [{"a": 2}, "junk"], "pagination": {"hasNextPage": False}}}
    asked = []

    def ask(key, body):
        asked.append(body)
        return pages[body["page"]]

    assert usage.fetch_events("k", "me@acme.com", 10, 20, ask=ask) == [{"a": 1}, {"a": 2}]
    assert asked[0] == {"startDate": 10000, "endDate": 20000, "email": "me@acme.com", "page": 1,
                        "pageSize": usage.PAGE_SIZE}


def test_the_request_is_basic_auth_with_the_key_as_the_username(monkeypatch):
    seen = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps({"usageEvents": []}).encode()

    def urlopen(req, timeout):
        seen.update(url=req.full_url, auth=req.get_header("Authorization"), body=json.loads(req.data))
        return Response()

    monkeypatch.setattr(usage.urllib.request, "urlopen", urlopen)
    assert usage.request("key_123", {"page": 1}) == {"usageEvents": []}
    assert seen["url"] == "https://api.cursor.com/teams/filtered-usage-events"
    assert seen["auth"] == "Basic a2V5XzEyMzo="  # "key_123:"


def test_a_refused_key_says_what_to_do(monkeypatch):
    def urlopen(req, timeout):
        raise usage.urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(usage.urllib.request, "urlopen", urlopen)
    with pytest.raises(RuntimeError, match="team admin's key"):
        usage.request("k", {})


def test_the_admin_key_comes_from_the_environment_before_the_keychain(monkeypatch):
    monkeypatch.setattr(usage, "admin_key", ADMIN_KEY)
    monkeypatch.setattr(usage.subprocess, "run", lambda cmd, **kw: type(
        "Out", (), {"returncode": 0, "stdout": "keychain-key\n", "stderr": ""})())
    assert usage.admin_key() == "keychain-key"
    monkeypatch.setenv("CURSOR_ADMIN_API_KEY", " env-key ")
    assert usage.admin_key() == "env-key"
    monkeypatch.delenv("CURSOR_ADMIN_API_KEY")
    monkeypatch.setattr(usage.subprocess, "run", lambda cmd, **kw: type(
        "Out", (), {"returncode": 44, "stdout": "", "stderr": "not found"})())
    assert usage.admin_key() is None


def test_the_key_goes_to_the_keychain_through_stdin_not_a_command_line(monkeypatch):
    seen = {}

    def run_(cmd, input=None, **kw):
        seen.update(cmd=cmd, input=input)
        return type("Out", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(usage.subprocess, "run", run_)
    usage.store_admin_key("key_abc.123")
    assert seen["cmd"] == ["security", "-i"] and "-w key_abc.123" in seen["input"]
    with pytest.raises(ValueError):
        usage.store_admin_key("key; rm -rf /")  # nothing that isn't a key reaches the tool's input


def test_money_is_dollars_and_shows_a_fraction_of_a_cent():
    assert usage.money(0) == "$0.00" and usage.money(12.5) == "$12.50" and usage.money(1234.5) == "$1,234.50"
    assert usage.money(0.004) == "$0.004"


def test_a_broken_ledger_is_an_empty_one(tmp_path):
    path = tmp_path / "usage.json"
    path.write_text("not json")
    assert usage.load(str(path)) == {"sessions": {}}
    path.write_text('{"sessions": [1]}')
    assert usage.load(str(path)) == {"sessions": {}}


# --- the app ------------------------------------------------------------------------------

def test_the_app_polls_the_api_while_runs_wait_for_their_cost(app, monkeypatch, notes):
    asked = []
    monkeypatch.setattr(usage, "admin_key", lambda: "key")
    monkeypatch.setattr("pr_reviewer.cursor_review.email", lambda: "me@acme.com")
    monkeypatch.setattr(usage, "sync", lambda key, email, **kw: asked.append((key, email)) or 1)
    app._sync_usage(NOW)
    assert asked == []  # no run is waiting for one
    run("c1", NOW - 600, NOW - 300)
    app._sync_usage(NOW)
    assert asked == [("key", "me@acme.com")]
    app._sync_usage(NOW + 30)
    assert len(asked) == 1  # not again for a few minutes
    app._sync_usage(NOW + usage.SYNC_EVERY + 1)
    assert len(asked) == 2


def test_without_an_admin_key_the_app_says_so_once(app, monkeypatch, notes):
    run("c1", NOW - 600, NOW - 300)
    app._sync_usage(NOW)
    assert app.usage_error.startswith("No Cursor admin API key") and notes == ["Couldn't read the Cursor costs"]
    app._sync_usage(NOW + usage.SYNC_EVERY + 1)
    assert notes == ["Couldn't read the Cursor costs"]  # the same trouble isn't announced again


def test_a_failure_of_the_api_is_shown_and_cleared_once_it_answers(app, monkeypatch, notes):
    monkeypatch.setattr(usage, "admin_key", lambda: "key")
    monkeypatch.setattr("pr_reviewer.cursor_review.email", lambda: "me@acme.com")

    def refuse(*args, **kwargs):
        raise RuntimeError("Cursor's admin API answered 503.")

    monkeypatch.setattr(usage, "sync", refuse)
    run("c1", NOW - 600, NOW - 300)
    app._sync_usage(NOW)
    assert app.usage_error == "Cursor's admin API answered 503."
    monkeypatch.setattr(usage, "sync", lambda *a, **kw: 1)
    app._sync_usage(NOW + usage.SYNC_EVERY + 1)
    assert app.usage_error is None


def test_the_account_comes_from_the_config_before_cursor_is_asked(app, monkeypatch):
    seen = []
    monkeypatch.setattr(usage, "admin_key", lambda: "key")
    monkeypatch.setattr("pr_reviewer.cursor_review.email", lambda: pytest.fail("not needed"))
    monkeypatch.setattr(usage, "sync", lambda key, email, **kw: seen.append(email))
    app.config["cursor_email"] = "set@acme.com"
    run("c1", NOW - 600, NOW - 300)
    app._sync_usage(NOW)
    assert seen == ["set@acme.com"]
