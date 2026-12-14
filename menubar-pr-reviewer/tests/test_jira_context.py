"""Jira: the fields that hold acceptance criteria come from config, a parent is read for the criteria of a ticket the PR
delivers, and its comments can be read."""
import json

import copilot_review
import cursor_review as cr
import profile as repo_profiles
import pr_reviewer as m
import render_prompts_helper as render
from conftest import key, load, make_pr
from test_config import cli


def test_the_fields_are_written_for_the_acceptance_check(tmp_path):
    (tmp_path / "context").mkdir()
    cr.write_jira_context(str(tmp_path), ["customfield_1", "customfield_2"])
    text = (tmp_path / "context" / "jira.md").read_text()
    assert "`customfield_1`, `customfield_2`" in text and "`parent`" in text
    cr.write_jira_context(str(tmp_path), [])
    assert "none are set" in (tmp_path / "context" / "jira.md").read_text()


def test_the_default_fields_are_in_config_and_a_repos_own_win(config_path):
    config = m.load_config()
    assert config["jira_ac_fields"] == ["customfield_12273", "customfield_12498"]
    assert m.review_profile(config, "acme/web#1")["jira_fields"] == ["customfield_12273", "customfield_12498"]
    config_path.write_text(json.dumps({"repos": [{"owner": "acme", "repo": "web",
                                                  "profile": {"jira_fields": ["customfield_7"]}}],
                                       "jira_ac_fields": ["customfield_9", "bad field", 3]}))
    config = m.load_config()
    assert config["jira_ac_fields"] == ["customfield_9"]
    assert m.review_profile(config, "acme/web#1")["jira_fields"] == ["customfield_7"]
    assert m.review_profile(config, "other/repo#1")["jira_fields"] == ["customfield_9"]


def test_the_profile_takes_jira_fields(config_path, capsys):
    assert repo_profiles.validate({"jira_fields": ["customfield_7"]}, "a/b") == {"jira_fields": ["customfield_7"]}
    for bad in ("customfield_7", ["a b"], [3]):
        try:
            repo_profiles.validate({"jira_fields": bad}, "a/b")
        except ValueError as e:
            assert "jira_fields" in str(e)
        else:
            raise AssertionError(bad)
    cli(capsys, "add", "acme/web")
    assert cli(capsys, "profile", "acme/web", "--jira-field", "customfield_7", "customfield_8") == \
        "jira fields: customfield_7, customfield_8"
    assert cli(capsys, "profile", "acme/web", "--jira-field", "customfield_7", "--remove") == \
        "jira fields: customfield_8"


def test_a_review_is_prepared_with_the_repos_jira_fields(app, monkeypatch):
    given = []
    monkeypatch.setattr(m.cursor_review, "prepare",
                        lambda key, workdir, clones, token, admins, profile=None: given.append(profile) or {
                            "base": "main", "head": "h"})
    monkeypatch.setattr(m.cursor_review, "start", lambda *a, **kw: None)
    monkeypatch.setattr(app, "_review_started", lambda *a: None)
    load(app, make_pr(1))
    app._start_review(key(1))
    assert given[0]["jira_fields"] == ["customfield_12273", "customfield_12498"]


def test_a_ticket_read_through_a_parent_says_where_it_came_from():
    found = cr.tickets([{"key": "ABC-9", "read": True, "via": "ABC-1"}, {"key": "ABC-2", "read": True, "via": "no"}])
    assert [(t["key"], t["via"]) for t in found] == [("ABC-9", "ABC-1"), ("ABC-2", None)]


def test_comments_can_be_read_and_nothing_can_be_written():
    assert "listJiraIssueComments" in cr.ATLASSIAN_READ_TOOLS
    assert copilot_review.ATLASSIAN_READ_TOOLS is cr.ATLASSIAN_READ_TOOLS
    assert copilot_review.ATLASSIAN_WRITE_TOOLS is cr.ATLASSIAN_WRITE_TOOLS
    assert not set(cr.ATLASSIAN_READ_TOOLS) & set(cr.ATLASSIAN_WRITE_TOOLS)
    assert {"addOrEditJiraIssueComment", "deleteJiraComment", "createJiraIssueLink", "editJiraIssue"} \
        <= set(cr.ATLASSIAN_WRITE_TOOLS)


def test_the_acceptance_check_has_no_fields_of_one_site_in_its_instructions():
    for harness in render.render_prompts.HARNESSES:
        text = render.agent(harness, "prr-acceptance")
        assert "customfield_" not in text and "`context/jira.md`" in text
        assert "**Parents.**" in text and "**Comments.**" in text and "`listJiraIssueComments`" in text
        assert '"via"' in text
