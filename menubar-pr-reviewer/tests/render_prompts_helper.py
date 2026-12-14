"""The prompt renderer and the rendered files, for tests."""
import importlib.util
import os

TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("render_prompts", os.path.join(TOOL_DIR, "scripts", "render_prompts.py"))
render_prompts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(render_prompts)


def agent(harness, name):
    spec = render_prompts.HARNESSES[harness]
    return render_prompts.outputs(harness)[os.path.join(TOOL_DIR, spec["folder"], spec["agents"], name + spec["suffix"])]


def prompt(harness, name="review-prompt.md"):
    return render_prompts.outputs(harness)[os.path.join(TOOL_DIR, harness, name)]
