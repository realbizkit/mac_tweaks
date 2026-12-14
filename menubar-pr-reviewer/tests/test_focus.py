"""What the reviewer asks a review to look at as well: it adds to the review, answers come back, a retry keeps it."""
import os

import pytest

import cursor_review as cr
import pr_reviewer as m
import render_prompts_helper as render
from conftest import finish_review, key, load, make_pr


@pytest.mark.parametrize("text, expected", [
    ("acme/web#3", ("acme/web#3", None)),
    ("https://github.com/acme/web/pull/3", ("acme/web#3", None)),
    ("acme/web#3 the retry path", ("acme/web#3", "the retry path")),
    ("https://github.com/acme/web/pull/3   does it keep order? and the cache", ("acme/web#3",
                                                                              "does it keep order? and the cache")),
    ("  acme/web#3  ", ("acme/web#3", None)),
    ("not a pr", (None, None)),
    ("", (None, None)),
])
def test_a_pr_and_what_to_look_at_as_well(text, expected):
    assert m.split_focus(text) == expected


def test_the_answers_are_read_tolerantly():
    found = cr.focus_answers([
        {"item": " The retry path ", "outcome": "FINDING", "evidence": "see the comment"},
        {"item": "Cache", "outcome": "nonsense"}, {"item": "", "outcome": "gap"}, {"outcome": "gap"}, "junk"])
    assert found == [{"item": "The retry path", "outcome": "finding", "evidence": "see the comment"},
                     {"item": "Cache", "outcome": "answered", "evidence": ""}]
    assert cr.focus_answers(None) == []


def test_the_prompt_mentions_the_focus_only_when_there_is_one():
    plain = cr.review_prompt("acme/web#1", "origin/main")
    asked = cr.review_prompt("acme/web#1", "origin/main", focus=True)
    assert "focus" not in plain and "<!--" not in plain
    assert "`context/focus.md`" in asked and "The reviewer also asks you to look at" in asked and '"focus": [' in asked
    assert "never narrows" in asked and "<!--" not in asked and "{{" not in asked


def test_both_harnesses_have_the_focus_blocks():
    for harness in render.render_prompts.HARNESSES:
        assert "<!-- focus -->" in open(os.path.join(render.TOOL_DIR, harness, "review-prompt.md")).read()


def start(app, monkeypatch, **kw):
    started, folders = [], []
    monkeypatch.setattr(m.cursor_review, "prepare", lambda *a: {"base": "main", "head": "h", "manifest": []})
    monkeypatch.setattr(m.cursor_review, "start", lambda key, workdir, *a, **o: started.append(o) or folders.append(workdir))
    monkeypatch.setattr(app, "_review_started", lambda *a: None)
    load(app, make_pr(1))
    app._start_review(key(1), **kw)
    return started[0], folders[0]


def test_a_review_with_a_focus_writes_it_and_tells_the_prompt(app, monkeypatch):
    options, workdir = start(app, monkeypatch, focus="the retry path")
    assert options["focus"] is True
    assert open(os.path.join(workdir, "context", "focus.md")).read() == "the retry path\n"
    assert app.state["reviews"][key(1)]["focus"] == "the retry path"


def test_a_review_without_one_has_none(app, monkeypatch):
    options, workdir = start(app, monkeypatch)
    assert "focus" not in options and not os.path.exists(os.path.join(workdir, "context", "focus.md"))
    assert "focus" not in app.state["reviews"][key(1)]


def test_a_failed_review_is_retried_with_its_focus(app, monkeypatch):
    monkeypatch.setattr(m.rumps, "alert", lambda *a, **kw: 1)
    app.state["reviews"][key(1)] = {"status": "failed", "session": "s", "error": "x", "focus": "the retry path",
                                     "started": 0}
    load(app, make_pr(1))
    calls = []
    monkeypatch.setattr(app, "_start_review", lambda k, **kw: calls.append((k, kw)))
    app._review_dialog(key(1))
    assert calls == [(key(1), {"focus": "the retry path"})]


def test_review_a_pr_passes_the_focus_on(app, monkeypatch):
    class Reply:
        clicked, text = 1, "acme/web#1 the retry path"

    class Window:
        def __init__(self, *a, **kw):
            pass

        def run(self):
            return Reply()

    threads = []
    monkeypatch.setattr(m.rumps, "Window", Window)
    monkeypatch.setattr(m.threading, "Thread", lambda target, args, daemon: type("T", (), {
        "start": lambda self: threads.append(args)})())
    app.review_pr(None)
    assert threads == [("acme/web#1", "the retry path")]


def test_the_answers_are_kept_with_the_review(app, monkeypatch):
    job, result = finish_review(app, monkeypatch, {"summary": "S", "comments": [], "focus": [
        {"item": "The retry path", "outcome": "answered", "evidence": "It stops after 3 (retry.ts:20)."}]})
    assert result["focus"] == [{"item": "The retry path", "outcome": "answered",
                                "evidence": "It stops after 3 (retry.ts:20)."}]
