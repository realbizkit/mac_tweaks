"""The comments only the docs check found can go out as one checklist."""
import cursor_review as cr
import pr_reviewer as m
from test_markers import push as push_review


def docs(cid, **kw):
    return dict({"id": cid, "severity": "SHOULD-FIX", "title": f"Doc {cid}", "path": f"docs/{cid}.md", "line": 10,
                 "body": f"The doc {cid} says the old thing, and this PR changes it.\n\n**Reference:** docs/x.md",
                 "source": "docs", "sources": ["docs"]}, **kw)


def code(cid, **kw):
    return dict(docs(cid, source="code", sources=["code"], path="src/a.ts", line=10), **kw)


def test_only_a_comment_the_docs_check_alone_found_counts():
    assert cr.is_docs_comment(docs(1)) and not cr.is_docs_comment(code(1))
    assert not cr.is_docs_comment(docs(1, sources=["docs", "code"]))
    assert not cr.is_docs_comment(docs(1, reply_to="url")) and not cr.is_docs_comment(docs(1, followup="C1"))


def test_the_checklist_has_an_item_for_each_most_serious_first():
    text = cr.docs_checklist([docs(1, severity="CONSIDER"), docs(2, severity="MUST-FIX", line=None),
                              docs(3, path=None, line=None, body="General.")], lambda c: f"<!-- m{c['id']} -->")
    assert text.startswith(cr.DOCS_HEADING)
    assert "`docs/2.md`: Doc 2" in text and "`docs/1.md:10`: Doc 1" in text and "General: Doc 3" in text
    assert text.index("[MUST-FIX]") < text.index("[SHOULD-FIX]") < text.index("[CONSIDER]")
    assert "  The doc 1 says the old thing" in text and "<!-- m1 -->" in text


def test_a_suggestion_block_in_the_list_is_a_plain_one_and_mentions_are_defanged():
    c = docs(1, body="Fix:\n\n```suggestion\nx\n```\n\nAsk @alice.")
    text = cr.docs_checklist([c])
    assert "```suggestion" not in text and "  ```\n  x\n  ```" in text and "`@alice`" in text


def test_two_docs_comments_go_out_as_one_checklist_in_the_reviews_text(tmp_path, monkeypatch):
    review = push_review(tmp_path, monkeypatch, [docs(1), docs(2), code(3, line=10)], summary="Fine.",
                         consolidate_docs=True)
    assert [c["path"] for c in review["comments"]] == ["src/a.ts"]
    assert review["body"].count(cr.DOCS_HEADING) == 1 and review["body"].index("Fine.") < review["body"].index("Doc 1")
    assert review["body"].count("- [ ] ") == 2
    for cid in (1, 2):
        assert cr.marker("acme/web#1", "s", cid) in review["body"]


def test_one_docs_comment_alone_is_posted_as_usual(tmp_path, monkeypatch):
    review = push_review(tmp_path, monkeypatch, [docs(1, path="src/a.ts", line=10), code(3)], consolidate_docs=True)
    assert len(review["comments"]) == 2 and "body" not in review


def test_it_is_off_by_default(tmp_path, monkeypatch):
    review = push_review(tmp_path, monkeypatch, [docs(1, path="src/a.ts", line=10), docs(2, path="src/a.ts", line=11)])
    assert len(review["comments"]) == 2 and "body" not in review


def test_a_comment_in_a_posted_checklist_is_found_again_as_posted(tmp_path, monkeypatch):
    review = push_review(tmp_path, monkeypatch, [docs(1), docs(2)], consolidate_docs=True)
    existing = [{"author": "me", "path": None, "line": None, "body": cr.split_markers(review["body"])[0]}]
    assert cr.already_on_pr(docs(1), existing) and cr.already_on_pr(docs(2), existing)
    assert not cr.already_on_pr(docs(3, body="Something else entirely that the checklist doesn't say."), existing)
    assert not cr.already_on_pr(code(1, body=docs(1)["body"]), existing)  # only a docs comment is looked for there


def test_the_switch_is_off_until_config_says_so_and_reaches_the_push(app, monkeypatch, config_path):
    assert m.load_config()["consolidate_docs"] is False
    assert app._push_extras("s") == {"session": "s"}
    app.config["consolidate_docs"] = True
    assert app._push_extras("s") == {"session": "s", "consolidate_docs": True}
