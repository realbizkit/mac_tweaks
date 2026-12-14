"""Shared fixtures: the app on a scratch config folder, with no menu, no network and no background threads."""
import itertools
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import explainer  # noqa: E402
import pr_reviewer as m  # noqa: E402

NOW = time.time()
HOUR = 3600


def make_pr(number, *, author="ann", ready_h=50, pushed_h=None, review=None, review_h=10, requested=False,
            threads=(0, 0), replied_h=None):
    """A PR as summarize() returns it. The *_h arguments are hours ago."""
    def ago(hours):
        return NOW - hours * HOUR

    return {
        "number": number,
        "title": f"PR {number}",
        "url": f"https://github.com/acme/web/pull/{number}",
        "author": author,
        "ready": ago(ready_h),
        "pushed": ago(ready_h if pushed_h is None else pushed_h),
        "review": {"state": review, "at": ago(review_h)} if review else None,
        "requested": requested,
        "threads": threads,
        "replied": ago(replied_h) if replied_h is not None else 0,
    }


def key(number):
    return f"acme/web#{number}"


class InlineThread:
    """threading.Thread that runs its target right away, so a test sees the result."""

    def __init__(self, target, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Nothing reaches GitHub or anywhere else: a test that needs a response stubs the call that makes it."""
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to reach the network")
    monkeypatch.setattr(m.urllib.request, "urlopen", refuse)


@pytest.fixture(autouse=True)
def scratch_config(tmp_path, monkeypatch):
    """Every test's config, state, reviews, clones and history are in its own scratch folder, never the real ones:
    the app deletes clones and reviews it no longer needs when it starts."""
    monkeypatch.setattr(m, "CONFIG_PATH", str(tmp_path / "config.json"))


@pytest.fixture(autouse=True)
def no_browser(monkeypatch):
    """Nothing opens in the browser: a test that expects it stubs webbrowser.open."""
    def refuse(*args, **kwargs):
        raise AssertionError(f"a test opened {args[:1]} in the browser")
    monkeypatch.setattr(m.webbrowser, "open", refuse)


@pytest.fixture(autouse=True)
def no_dialogs(monkeypatch):
    """A real alert or text dialog would show on screen and block the run: a test that expects one stubs it."""
    def refuse(*args, **kwargs):
        raise AssertionError(f"a test opened a dialog: {args[:1]}")
    monkeypatch.setattr(m.rumps, "alert", refuse)
    monkeypatch.setattr(m.rumps, "Window", refuse)


@pytest.fixture(autouse=True)
def fake_pids(monkeypatch):
    """The pids in the tests' state are made up: after a restart they count as the runs the app started."""
    monkeypatch.setattr(m.cursor_review, "started_as", lambda pid, marker: bool(pid))


@pytest.fixture(autouse=True)
def no_usage(tmp_path, monkeypatch):
    """What the runs cost is kept in a scratch ledger, never the real one, and the admin API and the keychain are
    out of reach: a test that needs them stubs them."""
    monkeypatch.setattr(m.usage, "PATH", str(tmp_path / "usage.json"))
    monkeypatch.setattr(m.cursor_review, "RUN_CONFIG_ROOT", str(tmp_path / "run-config"))
    monkeypatch.delenv("CURSOR_ADMIN_API_KEY", raising=False)
    monkeypatch.setattr(m.usage, "admin_key", lambda: None)
    chats = itertools.count(1)
    monkeypatch.setattr(m.cursor_review, "new_session", lambda: f"chat-{next(chats)}")  # Cursor CLI isn't run


@pytest.fixture(autouse=True)
def no_mcp_config(tmp_path, monkeypatch):
    """Cursor's MCP servers come from a scratch file, none by default, never the real one."""
    monkeypatch.setattr(m.cursor_review, "MCP_CONFIG", str(tmp_path / "mcp.json"))


@pytest.fixture
def notes(monkeypatch):
    """The notifications the app shows, by title."""
    sent = []
    monkeypatch.setattr(m, "notify", lambda title, message, on_click=None: sent.append(title))
    return sent


@pytest.fixture
def app(tmp_path, monkeypatch, notes):
    """The app tracking acme/web, on a scratch config folder, without a menu, threads or GitHub."""
    monkeypatch.setattr(m, "CONFIG_PATH", str(tmp_path / "config.json"))
    m.save_config({"repos": [{"owner": "acme", "repo": "web"}], "allow": [], "block": []})
    monkeypatch.setattr(m.AppHelper, "callAfter", lambda f, *args, **kwargs: f(*args, **kwargs))
    monkeypatch.setattr(m.threading, "Thread", InlineThread)
    instance = m.PRReviewerApp()
    instance._render = lambda: None
    instance.login, instance.token = "me", "token"
    instance.started_at = NOW - HOUR  # past the grace period after starting
    return instance


def settle(chat, dollars, model="composer-2.5", tokens=0):
    """The usage events of a run's chat are in: it cost this much."""
    m.usage._update(chat, lambda e: e.update(end=NOW, tokens=tokens, cents=dollars * 100,
                                             models={model: dollars * 100}, events=1, settled=True))


def load(app, *prs):
    """A successful poll that found these PRs."""
    app._apply({"acme/web": {"prs": list(prs)}}, None)


def groups(app):
    """{group: [PR numbers]}"""
    to_review, reviewed, ignored, approved = app._groups()
    return {name: [int(k.split("#")[1]) for k in group] for name, group in
            (("to review", to_review), ("reviewed", reviewed), ("ignored", ignored), ("approved", approved))}


def write_explanation(workdir, cid, text, model="Claude Opus 5", events=None):
    """An explanation's Cursor run ends, its last message this text, as Cursor logs it (stream-json). events: the
    log's events instead."""
    files = explainer.explain_dir(workdir, cid)
    os.makedirs(files, exist_ok=True)
    if events is None:
        events = [{"type": "system", "subtype": "init", "model": model},
                  {"type": "assistant", "message": {"role": "assistant", "content": [
                      {"type": "text", "text": "I'll read the code."}]}},
                  {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}},
                  {"type": "result", "subtype": "success", "is_error": False, "result": text}]
    with open(os.path.join(files, "cursor.log"), "w") as f:
        f.writelines(json.dumps(e) + "\n" for e in events)


def finish_review(app, monkeypatch, result, **job):
    """A review whose Cursor exited after writing this result.json. job: more of the review's own fields. Returns
    (the review as the app keeps it, the result as read back)."""
    load(app, make_pr(1, ready_h=5))
    app.state["reviews"][key(1)] = dict({"status": "running", "session": "s", "started": NOW, "pid": 1}, **job)
    workdir = m.review_dir(key(1))
    os.makedirs(workdir, exist_ok=True)
    with open(os.path.join(workdir, "result.json"), "w") as f:
        json.dump(result, f)
    monkeypatch.setattr(m.cursor_review, "alive", lambda pid: False)
    monkeypatch.setattr(m.cursor_review, "credits", lambda workdir, session: {"total": 1.0, "agents": []})
    app._check_reviews()
    return app.state["reviews"][key(1)], m.cursor_review.read_result(workdir)


@pytest.fixture
def config_path(tmp_path, monkeypatch):
    """A scratch config.json, not written yet."""
    path = tmp_path / "config.json"
    monkeypatch.setattr(m, "CONFIG_PATH", str(path))
    return path
