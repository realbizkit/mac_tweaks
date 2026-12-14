"""A model of its own for a check: written into the copy of the agent files a run gets, never into the committed ones.

Cursor and Copilot both read a `model:` line in an agent's front matter; without one, the agent uses the run's model.
"""
import os
import re

MODEL = re.compile(r"[\w.\-]+(?:\[[^\]\n]*\])?")  # an id, with the options a model takes in brackets


def valid(model):
    return isinstance(model, str) and MODEL.fullmatch(model.strip()) is not None


def clean(value, agents):
    """{agent: model} from the config: only the agents that exist, with a model that's one."""
    return {a: m.strip() for a, m in value.items() if a in agents and valid(m)} if isinstance(value, dict) else {}


def set_model(text, model):
    """The agent file's text with its front matter's model line set; text itself for no model or `inherit`."""
    if not model or model == "inherit" or not text.startswith("---\n"):
        return text
    end = text.find("\n---", 4)
    if end < 0:
        return text
    head, rest = text[4:end], text[end:]
    lines = head.split("\n")
    line = f"model: {model}"
    for i, existing in enumerate(lines):
        if re.match(r"model\s*:", existing):
            lines[i] = line
            break
    else:
        lines.append(line)
    return "---\n" + "\n".join(lines) + rest


def apply(folder, models, suffix):
    """Set the models of the agent files in a folder, in place: {agent name: model}, files named <agent><suffix>."""
    for agent, model in models.items():
        path = os.path.join(folder, agent + suffix)
        if not os.path.isfile(path) or os.path.islink(path):
            continue
        with open(path, encoding="utf-8") as f:
            text = f.read()
        changed = set_model(text, model)
        if changed != text:
            with open(path, "w", encoding="utf-8") as f:
                f.write(changed)
