"""Which checks a change needs, from what kind of files it changes. The app decides before the review starts, so a
check with nothing to look at is never paid for.

The always-on checks stay: the acceptance criteria and the docs apply to any change, the follow-up and the
verification are about the review itself.
"""
import json
import os

CODE_KINDS = ("source", "test", "config")
# what each check needs to find a change in; a check not listed always runs
NEEDS = {
    "prr-code": (CODE_KINDS, "No source, test or config files changed (only docs, lock or generated files and assets)."),
    "prr-simplicity": (CODE_KINDS, "No source, test or config files changed (only docs, lock or generated files and assets)."),
    "prr-conventions": (CODE_KINDS, "No source, test or config files changed (only docs, lock or generated files and assets)."),
    "prr-tests": (("source", "test"), "No source or test files changed."),
}


def route(agents, entries):
    """(the agents to run, [{"check": its source name, "reason"}] for the ones left out), from the manifest entries.
    An empty manifest leaves every agent in: nothing is known about the change."""
    if not entries:
        return list(agents), []
    kinds = {e["kind"] for e in entries}
    kept, skipped = [], []
    for agent in agents:
        needs = NEEDS.get(agent)
        if needs and not kinds & set(needs[0]):
            skipped.append({"check": agent[len("prr-"):], "reason": needs[1]})
        else:
            kept.append(agent)
    return kept, skipped


# --- Big changes -----------------------------------------------------------------------

SHARD_FILES = 25  # files in a shard of a big change
SHARD_LINES = 1500  # changed lines in one
CONFIRM_LAUNCHES = 12  # agent runs a review may need before it asks first
ONCE = ("prr-followup", "prr-verify")  # about comments and findings, not files: one run however many shards
NO_CHECK_KINDS = ("lock-or-generated", "asset")  # outside every check, so in no shard


def shards(entries, max_files=SHARD_FILES, max_lines=SHARD_LINES):
    """The paths of the changed files that need checking, in shards of at most max_files files and max_lines changed
    lines (one bigger file is a shard of its own), in path order so a folder's files stay together. One shard, or
    none when every file is outside the checks, means a change that needs no splitting."""
    files = sorted((e for e in entries if e["kind"] not in NO_CHECK_KINDS), key=lambda e: e["path"])
    found, current, lines = [], [], 0
    for e in files:
        size = (e.get("additions") or 0) + (e.get("deletions") or 0)
        if current and (len(current) >= max_files or lines + size > max_lines):
            found.append(current)
            current, lines = [], 0
        current.append(e["path"])
        lines += size
    if current:
        found.append(current)
    return found


def launches(agents, shard_count):
    """How many agent runs a review of these agents needs: each check runs once per shard."""
    return sum(1 for a in agents if a not in ONCE) * max(shard_count, 1) + sum(1 for a in agents if a in ONCE)


def write_shards(workdir, found):
    """context/shards.json and context/shards/<n>.txt (a path a line, n from 1) for a change in several shards."""
    folder = os.path.join(workdir, "context", "shards")
    os.makedirs(folder, exist_ok=True)
    for n, paths in enumerate(found, start=1):
        with open(os.path.join(folder, f"{n}.txt"), "w", encoding="utf-8") as f:
            f.write("".join(p + "\n" for p in paths))
    with open(os.path.join(workdir, "context", "shards.json"), "w", encoding="utf-8") as f:
        json.dump([{"shard": n, "files": paths} for n, paths in enumerate(found, start=1)], f, indent=1)
