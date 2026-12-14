"""A comment's one-line suggestion: the app validates it against the diff and posts it as a GitHub suggestion block."""
import json

import pytest

import cursor_review as cr
import render_prompts_helper as render
from test_cursor_review import DIFF

LINES = cr.commentable_lines(DIFF)  # src/a.ts: lines 10 to 13


def comment(**kw):
    return dict({"severity": "SHOULD-FIX", "title": "Title", "path": "src/a.ts", "line": 11, "body": "Body.",
                 "source": "code", "suggestion": "  const x = 1;"}, **kw)


def with_suggestion(c):
    return cr.with_suggestion(c, c["severity"], c["path"], c["line"], c["body"], LINES)


def test_a_good_suggestion_becomes_a_suggestion_block_keeping_its_indentation():
    body, why = with_suggestion(comment())
    assert why is None and body == "Body.\n\n```suggestion\n  const x = 1;\n```"


def test_a_trailing_newline_is_dropped():
    assert with_suggestion(comment(suggestion="x = 1\n"))[0].endswith("```suggestion\nx = 1\n```")


@pytest.mark.parametrize("change, reason", [
    ({"suggestion": "a\nb"}, "more than one line"),
    ({"suggestion": ""}, "wasn't a line of text"),
    ({"suggestion": "\n"}, "wasn't a line of text"),
    ({"suggestion": 3}, "wasn't a line of text"),
    ({"suggestion": "x ``` y"}, "code fence"),
    ({"severity": "QUESTION"}, "question"),
    ({"followup": "C1"}, "reply"),
    ({"path": None, "line": None}, "isn't on a line the diff shows"),
    ({"line": 99}, "isn't on a line the diff shows"),
    ({"path": "other.ts"}, "isn't on a line the diff shows"),
])
def test_a_suggestion_that_cant_be_applied_is_left_out_with_the_reason(change, reason):
    c = comment(**change)
    body, why = cr.with_suggestion(c, c["severity"], c["path"], c["line"], c["body"], LINES)
    assert body == "Body." and reason in why


def test_a_comment_without_one_or_with_its_own_block_is_left_alone():
    assert with_suggestion(comment(suggestion=None)) == ("Body.", None)
    own = comment(body="Body.\n\n```suggestion\nx\n```")
    assert with_suggestion(own) == (own["body"], None)


def write(tmp_path, comments, diff=DIFF, extra=None):
    (tmp_path / "context").mkdir(exist_ok=True)
    (tmp_path / "context" / "diff.patch").write_text(diff)
    (tmp_path / "result.json").write_text(json.dumps(dict({"summary": "S", "comments": comments}, **(extra or {}))))
    return str(tmp_path)


def test_reading_a_result_adds_the_block_and_notes_what_wasnt_used(tmp_path):
    result = cr.read_result(write(tmp_path, [comment(), comment(title="Far", line=99), comment(title="Plain",
                                                                                              suggestion=None)]))
    bodies = {c["title"]: c["body"] for c in result["comments"]}
    assert bodies["Title"].endswith("```suggestion\n  const x = 1;\n```")
    assert "```suggestion" not in bodies["Far"] and "```suggestion" not in bodies["Plain"]
    assert result["dropped_suggestions"] == [{"title": "Far", "reason": "the comment isn't on a line the diff shows"}]
    assert "suggestion" not in result["comments"][0]
    assert cr.coverage_rows(result)[0][:2] == ("Suggestions", "1 not used")


def test_a_saved_result_isnt_given_the_block_twice(tmp_path):
    workdir = write(tmp_path, [comment()])
    result = cr.read_result(workdir)
    cr.save_result(workdir, result)
    again = cr.read_result(workdir)
    assert again["comments"][0]["body"].count("```suggestion") == 1
    cr.save_result(workdir, again)
    assert cr.read_result(workdir)["comments"][0]["body"].count("```suggestion") == 1


def test_the_dropped_ones_are_kept_when_the_result_is_saved(tmp_path):
    workdir = write(tmp_path, [comment(line=99)])
    cr.save_result(workdir, cr.read_result(workdir))
    assert cr.read_result(workdir)["dropped_suggestions"] == [
        {"title": "Title", "reason": "the comment isn't on a line the diff shows"}]


def test_without_a_diff_nothing_can_be_checked_so_no_suggestion_is_used(tmp_path):
    (tmp_path / "result.json").write_text(json.dumps({"summary": "S", "comments": [comment()]}))
    result = cr.read_result(str(tmp_path))
    assert "```suggestion" not in result["comments"][0]["body"] and len(result["dropped_suggestions"]) == 1


def test_the_prompts_ask_for_the_field_and_not_for_a_fence():
    for harness in render.render_prompts.HARNESSES:
        prompt = render.prompt(harness)
        assert '"suggestion": null' in prompt and "`suggestion` is for an exact replacement" in prompt
        assert "use a GitHub ```` ```suggestion ```` block" not in prompt
        assert "`suggestion`" in render.agent(harness, "prr-verify")
        assert '"suggestion": null' in render.agent(harness, "prr-verify")


def test_the_suggestion_goes_in_the_pushed_comment_body(tmp_path):
    result = cr.read_result(write(tmp_path, [comment()]))
    assert "```suggestion\n  const x = 1;\n```" in cr.comment_text(result["comments"][0])
