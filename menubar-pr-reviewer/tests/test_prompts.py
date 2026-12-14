"""The cursor/ and copilot/ prompts are generated from prompts/: see scripts/render_prompts.py."""
import importlib.util
import os
import re

import pytest

TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("render_prompts", os.path.join(TOOL_DIR, "scripts", "render_prompts.py"))
render_prompts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(render_prompts)


def test_the_committed_prompts_are_what_the_source_renders_to():
    assert render_prompts.stale() == [], "run scripts/render_prompts.py after editing prompts/"


def test_a_block_is_only_for_its_harness():
    text = "a\n[[if cursor]]\nonly cursor\n[[endif]]\nb\n"
    assert render_prompts.render_text(text, "cursor") == "a\nonly cursor\nb\n"
    assert render_prompts.render_text(text, "copilot") == "a\nb\n"


def test_words_are_the_harnesses_own_and_placeholders_pass_through():
    text = "use [[tool.task]] on {{key}}\n"
    assert render_prompts.render_text(text, "cursor") == "use Task on {{key}}\n"
    assert render_prompts.render_text(text, "copilot") == "use task on {{key}}\n"


@pytest.mark.parametrize("text", ["[[if cursor]]\nx\n", "x\n[[endif]]\n", "[[nope]]\n",
                                  "[[if cursor]]\n[[if copilot]]\n[[endif]]\n[[endif]]\n"])
def test_a_broken_source_is_refused(text):
    with pytest.raises(ValueError):
        render_prompts.render_text(text, "cursor")


def test_both_harnesses_render_every_prompt_and_agent():
    for harness in render_prompts.HARNESSES:
        paths = render_prompts.outputs(harness)
        assert len(paths) == 3 + len(render_prompts.AGENT_NAMES)
        assert all(os.path.isfile(p) for p in paths)
        assert not any(re.search(r"\[\[(?:[\w.]+|if \w+)\]\]", text) for text in paths.values())


def test_the_explain_prompts_use_the_same_placeholder_for_the_rechecks_reason():
    # the Copilot copy once had {{copilot_reason}}, which nothing fills in
    for harness in render_prompts.HARNESSES:
        text = render_prompts.outputs(harness)[os.path.join(TOOL_DIR, harness, "explain-prompt.md")]
        assert "{{recheck_reason}}" in text and "copilot_reason" not in text


def _agent(harness, name):
    spec = render_prompts.HARNESSES[harness]
    return render_prompts.outputs(harness)[os.path.join(TOOL_DIR, spec["folder"], spec["agents"],
                                                        name + spec["suffix"])]


def test_each_check_says_what_it_owns_and_what_it_leaves_to_the_others():
    for harness in render_prompts.HARNESSES:
        for name in ("prr-acceptance", "prr-docs", "prr-code", "prr-tests", "prr-simplicity", "prr-conventions"):
            text = _agent(harness, name)
            assert "**What's yours.** You own:" in text and "Leave to the others:" in text, name


def test_findings_about_behaviour_need_a_way_to_reach_it():
    for harness in render_prompts.HARNESSES:
        assert "names the sequence that reaches it" in _agent(harness, "prr-code")
        assert "Is there a way to reach it?" in _agent(harness, "prr-verify")
        assert "A test that cannot fail is a finding too" in _agent(harness, "prr-tests")
        prompt = render_prompts.outputs(harness)[os.path.join(TOOL_DIR, harness, "review-prompt.md")]
        assert "**Reaching rule.**" in prompt


def test_each_check_reports_what_it_couldnt_check_as_gaps_for_the_author_or_the_reviewer():
    for harness in render_prompts.HARNESSES:
        for name in ("prr-acceptance", "prr-docs", "prr-code", "prr-tests", "prr-simplicity", "prr-conventions"):
            assert '"author_action"' in _agent(harness, name) and "`gaps` lists what you couldn't check" in \
                _agent(harness, name), name


def test_the_checks_are_pointed_at_the_manifest_the_diffs_and_the_docs_index():
    for harness in render_prompts.HARNESSES:
        for name in ("prr-acceptance", "prr-docs", "prr-code", "prr-tests", "prr-simplicity", "prr-conventions"):
            text = _agent(harness, name)
            assert "`context/manifest.json`" in text and "`context/diffs/<path>.patch`" in text, name
            assert "git diff --name-only" not in text, name
        assert "`context/docs-index.md`" in _agent(harness, "prr-docs")
        prompt = render_prompts.outputs(harness)[os.path.join(TOOL_DIR, harness, "review-prompt.md")]
        assert "git diff --name-only" not in prompt and "context/manifest.json" in prompt


def test_the_checks_read_economically_and_skip_lock_and_asset_files_by_rule():
    for harness in render_prompts.HARNESSES:
        for name in ("prr-acceptance", "prr-docs", "prr-code", "prr-tests", "prr-simplicity", "prr-conventions"):
            text = _agent(harness, name)
            assert "**Read economically.**" in text and "under 400 lines" in text, name
            assert "`lock-or-generated` or `asset`" in text, name
        prompt = render_prompts.outputs(harness)[os.path.join(TOOL_DIR, harness, "review-prompt.md")]
        assert "need no check: don't run one again" in prompt
