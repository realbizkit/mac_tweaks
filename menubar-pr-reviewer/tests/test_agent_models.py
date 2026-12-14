"""A check on a model of its own, written into the run's copy of the agent file only."""
import os

import pytest

import agent_models as am
import copilot_review
import cursor_review as cr
import harness
import pr_reviewer as m
from conftest import key, load, make_pr
from test_config import cli

CURSOR_AGENT = "---\nname: prr-code\ndescription: Checks code.\nmodel: inherit\n---\n\nBody.\n"
COPILOT_AGENT = "---\nname: prr-code\ndescription: Checks code.\n---\n\nBody.\n"


@pytest.mark.parametrize("model, ok", [
    ("claude-opus-5", True), ("claude-opus-5[effort=high]", True), ("gpt-5.5-high", True), ("composer-2.5[]", True),
    ("a b", False), ("x\nmodel: y", False), ("", False), (None, False), ("[effort=high]", False),
])
def test_what_a_model_id_may_look_like(model, ok):
    assert am.valid(model) is ok


def test_the_model_line_is_replaced_or_added_and_inherit_changes_nothing():
    assert am.set_model(CURSOR_AGENT, "claude-opus-5") == CURSOR_AGENT.replace("inherit", "claude-opus-5")
    assert am.set_model(COPILOT_AGENT, "claude-opus-5") == \
        "---\nname: prr-code\ndescription: Checks code.\nmodel: claude-opus-5\n---\n\nBody.\n"
    assert am.set_model(CURSOR_AGENT, None) == am.set_model(CURSOR_AGENT, "inherit") == CURSOR_AGENT
    assert am.set_model("no front matter", "x") == "no front matter"


def test_the_config_keeps_only_real_checks_with_real_models():
    got = am.clean({"prr-code": " claude-opus-5 ", "prr-nope": "x", "prr-docs": "bad model", "prr-tests": 3},
                   cr.SUBAGENTS)
    assert got == {"prr-code": "claude-opus-5"} and am.clean("x", cr.SUBAGENTS) == {}


def test_a_cursor_run_gets_the_model_in_its_copy_only(tmp_path):
    work = tmp_path / "review"
    work.mkdir()
    cr.reset_cursor_dir(str(work), True, {"prr-simplicity": "claude-haiku-4.5", "prr-code": "inherit"})
    copy = work / ".cursor" / "agents"
    assert "model: claude-haiku-4.5\n" in (copy / "prr-simplicity.md").read_text()
    assert "model: inherit\n" in (copy / "prr-code.md").read_text()
    assert "claude-haiku" not in open(os.path.join(cr.AGENTS_DIR, "prr-simplicity.md")).read()


def test_a_copilot_copy_gets_the_model_added(tmp_path):
    folder = tmp_path / "agents"
    folder.mkdir()
    (folder / "prr-code.agent.md").write_text(COPILOT_AGENT)
    am.apply(str(folder), {"prr-code": "claude-opus-5", "prr-missing": "x"}, copilot_review.AGENT_SUFFIX)
    assert "model: claude-opus-5\n" in (folder / "prr-code.agent.md").read_text()
    assert "model:" not in open(os.path.join(copilot_review.AGENTS_DIR, "prr-code.agent.md")).read()


def test_a_symlinked_agent_file_isnt_written_through(tmp_path):
    target = tmp_path / "elsewhere.md"
    target.write_text(COPILOT_AGENT)
    folder = tmp_path / "agents"
    folder.mkdir()
    os.symlink(target, folder / "prr-code.agent.md")
    am.apply(str(folder), {"prr-code": "x"}, ".agent.md")
    assert target.read_text() == COPILOT_AGENT


def test_a_review_starts_with_its_checks_models(app, monkeypatch):
    started = []
    monkeypatch.setattr(m.cursor_review, "prepare", lambda *a: {"base": "main", "head": "h", "manifest": []})
    monkeypatch.setattr(m.cursor_review, "start", lambda *a, **kw: started.append(kw))
    monkeypatch.setattr(app, "_review_started", lambda *a: None)
    load(app, make_pr(1))
    app._start_review(key(1))
    assert "agent_models" not in started[0]
    app.config["cursor_agent_models"] = {"prr-simplicity": "claude-haiku-4.5"}
    app._start_review(key(1))
    assert started[1]["agent_models"] == {"prr-simplicity": "claude-haiku-4.5"}


def test_the_agent_model_command(config_path, capsys, monkeypatch):
    monkeypatch.setattr(m.cursor_review, "models", lambda: ["claude-opus-5", "claude-haiku-4.5"])
    assert cli(capsys, "agent-model") == "(the review's model)"
    assert cli(capsys, "agent-model", "prr-simplicity", "claude-haiku-4.5") == "prr-simplicity: claude-haiku-4.5"
    assert cli(capsys, "agent-model", "prr-verify", "claude-opus-5[effort=high]").splitlines() == [
        "prr-simplicity: claude-haiku-4.5", "prr-verify: claude-opus-5[effort=high]"][1:]
    assert m.load_config()["cursor_agent_models"] == {"prr-simplicity": "claude-haiku-4.5",
                                                      "prr-verify": "claude-opus-5[effort=high]"}
    assert cli(capsys, "agent-model", "prr-simplicity", "--off") == "(the review's model)"
    assert m.load_config()["cursor_agent_models"] == {"prr-verify": "claude-opus-5[effort=high]"}
    with pytest.raises(SystemExit, match="doesn't offer"):
        cli(capsys, "agent-model", "prr-docs", "gpt-nonsense")
    with pytest.raises(SystemExit, match="isn't a model id"):
        cli(capsys, "agent-model", "prr-docs", "bad model")


def test_the_model_is_checked_against_the_harness_that_is_asked_for(config_path, capsys, monkeypatch):
    monkeypatch.setattr(m.copilot_review, "models", lambda: ["gpt-5.5"])
    monkeypatch.setattr(m.cursor_review, "models", lambda: (_ for _ in ()).throw(RuntimeError("offline")))
    assert cli(capsys, "agent-model", "prr-docs", "gpt-5.5", "--harness", "copilot") == "prr-docs: gpt-5.5"
    assert m.load_config()["copilot_agent_models"] == {"prr-docs": "gpt-5.5"}
    assert cli(capsys, "agent-model", "prr-docs", "whatever-1") == "prr-docs: whatever-1"  # the list couldn't be read
    assert harness.AGENT_MODEL_KEYS["cursor"] in m.load_config()
