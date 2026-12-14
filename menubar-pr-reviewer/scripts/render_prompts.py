"""Writes the prompts and agents each harness reads, from the one source in prompts/.

The source holds one text for both harnesses. A line `[[if cursor]]` or `[[if copilot]]` starts a block that only
that harness gets, and `[[endif]]` ends it. `[[name]]` is replaced by the harness's word for it, from HARNESSES.
`{{name}}` placeholders are the app's own, filled in at run time: they pass through untouched.

Run it from anywhere after editing the source; the files it writes are committed, since the app and the installer
read them as they are (`cursor/`, `copilot/`):

    .venv/bin/python scripts/render_prompts.py          write the files
    .venv/bin/python scripts/render_prompts.py --check  say which are out of date (the tests do this)
"""
import os
import re
import sys

TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(TOOL_DIR, "prompts")
AGENT_NAMES = ["prr-acceptance", "prr-code", "prr-conventions", "prr-docs", "prr-followup", "prr-simplicity",
               "prr-tests", "prr-verify"]

HARNESSES = {
    "cursor": {
        "folder": "cursor", "agents": os.path.join(".cursor", "agents"), "suffix": ".md",
        "words": {
            "tool.read": "Read", "tool.grep": "Grep", "tool.glob": "Glob", "tool.task": "Task",
            "jira.server": "Atlassian MCP server's `getJiraIssue` tool (call it through your MCP tool, naming the "
                           "Atlassian server as it's listed there)",
            "jira.name": "Atlassian",
        },
    },
    "copilot": {
        "folder": "copilot", "agents": os.path.join(".github", "agents"), "suffix": ".agent.md",
        "words": {
            "tool.read": "view", "tool.grep": "grep", "tool.glob": "glob", "tool.task": "task",
            "jira.server": "`atlassian` MCP server's `getJiraIssue` tool",
            "jira.name": "atlassian",
        },
    },
}

_BLOCK = re.compile(r"^\[\[(if (\w+)|endif)\]\]\n?$")
_WORD = re.compile(r"\[\[([\w.]+)\]\]")


def render_text(text, harness):
    """The source text for one harness: its blocks kept, the others' dropped, its words filled in."""
    words = HARNESSES[harness]["words"]
    out, skipping, depth = [], False, 0
    for line in text.splitlines(keepends=True):
        marker = _BLOCK.match(line)
        if marker:
            if marker.group(2):
                if depth:
                    raise ValueError("blocks don't nest")
                depth = 1
                skipping = marker.group(2) != harness
            else:
                if not depth:
                    raise ValueError("[[endif]] without [[if]]")
                depth, skipping = 0, False
            continue
        if not skipping:
            out.append(line)
    if depth:
        raise ValueError("[[if]] without [[endif]]")

    def word(match):
        if match.group(1) not in words:
            raise ValueError(f"unknown word [[{match.group(1)}]]")
        return words[match.group(1)]

    return _WORD.sub(word, "".join(out))


def sources():
    """(source file, folder-relative output path) of every prompt and agent."""
    found = [(os.path.join(SOURCE, name), name) for name in ("review-prompt.md", "explain-prompt.md",
                                                             "recheck-prompt.md")]
    found += [(os.path.join(SOURCE, "agents", name + ".md"), os.path.join("agents", name)) for name in AGENT_NAMES]
    return found


def outputs(harness):
    """{path: text} of every file the harness reads, as it should be."""
    spec = HARNESSES[harness]
    result = {}
    for path, name in sources():
        with open(path, encoding="utf-8") as f:
            text = render_text(f.read(), harness)
        if name.startswith("agents" + os.sep):
            target = os.path.join(TOOL_DIR, spec["folder"], spec["agents"], os.path.basename(name) + spec["suffix"])
        else:
            target = os.path.join(TOOL_DIR, spec["folder"], name)
        result[target] = text
    return result


def stale():
    """The files that differ from what the source renders to."""
    found = []
    for harness in HARNESSES:
        for path, text in outputs(harness).items():
            try:
                with open(path, encoding="utf-8") as f:
                    same = f.read() == text
            except FileNotFoundError:
                same = False
            if not same:
                found.append(path)
    return found


def write():
    for harness in HARNESSES:
        for path, text in outputs(harness).items():
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)


def main(argv):
    if argv == ["--check"]:
        old = stale()
        for path in old:
            print(f"out of date: {os.path.relpath(path, TOOL_DIR)}")
        return 1 if old else 0
    if argv:
        print(__doc__)
        return 2
    write()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
