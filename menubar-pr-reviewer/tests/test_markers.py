"""Hidden marks on posted comments: the same comment is never posted twice, even after an edit or a lost reply."""
import os

import cursor_review as cr
import pr_reviewer as m
from conftest import NOW, key, load, make_pr
from test_push_approve import COMMENT, Window


def test_a_mark_depends_on_the_review_and_the_comment_not_on_its_words():
    a = cr.marker("acme/web#1", "s1", 0)
    assert a == cr.marker("acme/web#1", "s1", 0) and a.startswith("<!-- prr:") and a.endswith(" -->")
    assert len({a, cr.marker("acme/web#1", "s2", 0), cr.marker("acme/web#1", "s1", 1), cr.marker("acme/web#2", "s1", 0),
                cr.marker("acme/web#1", "s1", "summary")}) == 5
    assert cr.marker_hash("acme/web#1", "s1", 0) in a


def test_marks_are_taken_out_of_the_text_and_counted():
    text = f'**[MUST-FIX]** T\n\nBody.\n\n{cr.marker("k#1", "s", 0)}'
    clean, found = cr.split_markers(text)
    assert clean == "**[MUST-FIX]** T\n\nBody." and found == [cr.marker_hash("k#1", "s", 0)]
    two = f'A\n\n{cr.marker("k#1", "s", 1)}\n\n---\n\nB\n\n{cr.marker("k#1", "s", 2)}'
    assert cr.split_markers(two) == ("A\n\n---\n\nB", [cr.marker_hash("k#1", "s", 1), cr.marker_hash("k#1", "s", 2)])
    assert cr.split_markers("<!-- a normal comment -->") == ("<!-- a normal comment -->", [])
    assert cr.split_markers(None) == ("", [])


def push(tmp_path, monkeypatch, comments, session="s", **kw):
    posted = []
    monkeypatch.setattr(cr, "api", lambda method, path, token, body=None: posted.append(body) or {})
    os.makedirs(tmp_path / "context", exist_ok=True)
    (tmp_path / "context" / "diff.patch").write_text("+++ b/src/a.ts\n@@ -1,0 +10,2 @@\n+x\n+y\n")
    cr.push("acme/web#1", str(tmp_path), "head", comments, "t", session=session, **kw)
    return posted[0]


def test_every_posted_comment_ends_with_its_mark(tmp_path, monkeypatch):
    inline = dict(COMMENT, id=3, path="src/a.ts", line=10)
    general = dict(COMMENT, id=4, path="src/a.ts", line=99, body="Elsewhere.")
    review = push(tmp_path, monkeypatch, [inline, general], summary="All good.")
    assert review["comments"][0]["body"].endswith(cr.marker("acme/web#1", "s", 3))
    assert review["body"].count("<!-- prr:") == 2
    parts = cr.parts(review["body"])
    assert parts[0].strip().endswith(cr.marker("acme/web#1", "s", "summary"))
    assert parts[1].strip().endswith(cr.marker("acme/web#1", "s", 4))


def test_a_push_without_a_review_has_no_marks(tmp_path, monkeypatch):
    review = push(tmp_path, monkeypatch, [dict(COMMENT, path="src/a.ts", line=10)], session=None)
    assert "<!-- prr:" not in review["comments"][0]["body"]


def stub_pr(monkeypatch, bodies):
    monkeypatch.setattr(cr, "pr_threads", lambda key, token: ("me", []))
    monkeypatch.setattr(cr, "api_all", lambda path, token: bodies if path.endswith("/pulls/1/comments") else [])


def test_the_checks_dont_see_the_marks_but_the_app_knows_them(monkeypatch):
    mark = cr.marker("acme/web#1", "s", 0)
    stub_pr(monkeypatch, [{"user": {"login": "me"}, "path": "a.ts", "line": 2, "id": 1, "body": f"Hello.\n\n{mark}",
                           "html_url": "u", "created_at": "t"}])
    [found] = cr.existing_comments("acme/web#1", "t")
    assert found["body"] == "Hello." and found["markers"] == [cr.marker_hash("acme/web#1", "s", 0)]
    assert cr.posted_markers("acme/web#1", "t") == {cr.marker_hash("acme/web#1", "s", 0)}


def test_a_comment_with_a_mark_on_the_pr_isnt_pushed_again_even_after_an_edit(monkeypatch):
    mark = cr.marker("acme/web#1", "s", 0)
    stub_pr(monkeypatch, [{"user": {"login": "me"}, "path": "a.ts", "line": 2, "id": 1,
                           "body": f"Entirely different words.\n\n{mark}", "html_url": "u", "created_at": "t"}])
    edited = dict(COMMENT, id=0, path="a.ts", line=2, body="I rewrote it after pushing the first time, completely.")
    other = dict(COMMENT, id=1, path="b.ts", line=7, title="Other", body="A different one.")
    fresh, skipped, _ = cr.to_push("acme/web#1", [edited, other], "t", None, "s")
    assert [c["id"] for c in fresh] == [1] and skipped == 1
    assert cr.to_push("acme/web#1", [edited, other], "t", None, "another review")[0] == [edited, other]


def test_a_summary_with_a_mark_isnt_pushed_again(monkeypatch):
    mark = cr.marker("acme/web#1", "s", "summary")
    monkeypatch.setattr(cr, "pr_threads", lambda key, token: ("me", []))
    monkeypatch.setattr(cr, "api_all", lambda path, token: [
        {"user": {"login": "me"}, "body": f"Another text.\n\n{mark}", "state": "COMMENTED", "html_url": "u",
         "submitted_at": "t"}] if path.endswith("/reviews") else [])
    assert cr.to_push("acme/web#1", [], "t", "A reworded summary.", "s")[2] is None
    assert cr.to_push("acme/web#1", [], "t", "A reworded summary.", "other")[2] == "A reworded summary."


def test_a_push_that_broke_off_is_known_to_have_landed_by_its_marks(monkeypatch):
    comments = [dict(COMMENT, id=0), dict(COMMENT, id=1)]
    landed = {cr.marker_hash("acme/web#1", "s", 0), cr.marker_hash("acme/web#1", "s", 1)}
    monkeypatch.setattr(cr, "posted_markers", lambda key, token: landed)
    assert cr.push_landed("acme/web#1", "t", "s", comments, None) is True
    monkeypatch.setattr(cr, "posted_markers", lambda key, token: {cr.marker_hash("acme/web#1", "s", 0)})
    assert cr.push_landed("acme/web#1", "t", "s", comments, None) is False  # one's missing: push again for it
    assert cr.push_landed("acme/web#1", "t", "s", [], None) is False  # nothing with a mark in it
    monkeypatch.setattr(cr, "posted_markers", lambda key, token: (_ for _ in ()).throw(OSError("offline")))
    assert cr.push_landed("acme/web#1", "t", "s", comments, None) is False


def review(app, monkeypatch, notes, landed):
    load(app, make_pr(1, ready_h=5))
    app.state["reviews"][key(1)] = {"status": "done", "session": "s", "head": "reviewed", "started": NOW,
                                     "credits": {"total": 1.0, "agents": []}}
    os.makedirs(os.path.join(m.review_dir(key(1)), "context"))
    app.windows[key(1)] = Window()
    alerts = []
    monkeypatch.setattr(m.cursor_review, "head_sha", lambda k, token: "reviewed")
    monkeypatch.setattr(m.cursor_review, "to_push", lambda k, comments, token, summary, session=None:
                        (comments, 0, summary))

    def broken(*a, **kw):
        raise OSError("the connection dropped")

    monkeypatch.setattr(m.cursor_review, "push", broken)
    monkeypatch.setattr(m.cursor_review, "push_landed", lambda *a: landed)
    monkeypatch.setattr(m.rumps, "alert", lambda title, *a, **kw: alerts.append(title) or 1)
    return alerts


def test_a_lost_reply_that_got_there_counts_as_pushed(app, monkeypatch, notes):
    alerts = review(app, monkeypatch, notes, landed=True)
    app._push_review(key(1), [COMMENT], None)
    assert alerts == [] and notes == [f"Review of {key(1)} pushed"] and key(1) not in app.state["reviews"]


def test_a_push_that_didnt_get_there_is_a_failure_to_retry(app, monkeypatch, notes):
    alerts = review(app, monkeypatch, notes, landed=False)
    app._push_review(key(1), [COMMENT], None)
    assert alerts == [f"Couldn't push the comments to {key(1)}"] and key(1) in app.state["reviews"]
