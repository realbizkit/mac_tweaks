"""What the app works out about a change before any agent reads it, so the agents don't each do it again.

For a PR it writes, in the review's `context/` folder:

- `manifest.json`: the files the PR changes, each {"path", "status" (added, modified, deleted, renamed, copied or
  type-changed), "previous_path", "similarity", "additions", "deletions" (None for a binary file), "binary", "kind"}.
- `diffs/<path>.patch`: each file's diff with no context lines (a lock file's or an asset's is left out, with a note).
- `docs-index.md`: the docs that apply to the change, and the review rules the repo's profile names.

No model is involved: the same PR always gives the same files. The pure parts (kinds, globs, parsing) don't touch git,
so the tests run them on text.
"""
import json
import os
import re
import subprocess

KINDS = ("source", "test", "docs", "config", "lock-or-generated", "asset")
STATUSES = {"A": "added", "M": "modified", "D": "deleted", "R": "renamed", "C": "copied", "T": "type-changed"}
NO_DIFF_KINDS = ("lock-or-generated", "asset")  # nobody reads their diffs; they only cost tokens
DIFF_LIMIT = 400_000  # characters of one file's diff kept

ROOT_DOCS = ["AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "README.md", ".github/copilot-instructions.md"]
INSTRUCTION_FOLDERS = [(".github/instructions", ".md", "applyTo"), (".cursor/rules", ".mdc", "globs")]
INSTRUCTION_LIMIT = 60  # instruction files read for their globs

# kinds by file name and folder, first match wins; a repo can put its own patterns first (see classify)
LOCK_NAMES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "npm-shrinkwrap.json", "cargo.lock", "poetry.lock",
              "pipfile.lock", "composer.lock", "gemfile.lock", "go.sum", "mix.lock", "pubspec.lock", "bun.lockb",
              "podfile.lock", "flake.lock", "uv.lock"}
GENERATED_DIRS = {"node_modules", "vendor", "dist", ".next", "coverage", "__generated__"}
GENERATED_SUFFIXES = (".lock", ".min.js", ".min.css", ".map", ".pb.go", ".pb.cc", ".pb.h", "_pb2.py", ".generated.ts",
                      ".g.dart", ".designer.cs")
ASSET_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp", ".avif", ".bmp", ".tiff", ".icns",
                  ".woff", ".woff2", ".ttf", ".otf", ".eot", ".mp3", ".mp4", ".mov", ".wav", ".webm", ".pdf",
                  ".zip", ".gz", ".tar", ".jar", ".dmg")
DOCS_SUFFIXES = (".md", ".mdx", ".rst", ".txt", ".adoc")
TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "__mocks__", "e2e", "testdata", "fixtures",
             "__snapshots__"}
TEST_NAME = re.compile(r"(?:^test_.+|.+_test\.\w+$|.+\.(?:test|spec)\.\w+$|.+_spec\.\w+$|.+tests?\.(?:java|kt|cs|swift)$)",
                       re.I)
CONFIG_SUFFIXES = (".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".properties", ".env", ".xml", ".plist",
                   ".gradle", ".tf", ".lockfile")
CONFIG_NAMES = {"dockerfile", "makefile", "package.json", "tsconfig.json", ".gitignore", ".editorconfig",
                ".npmrc", ".nvmrc", "procfile", "jenkinsfile"}


# --- Globs ---------------------------------------------------------------------------

_glob_cache = {}


def _glob_regex(pattern):
    """A glob as a regex: ** crosses folders, * and ? don't, {a,b} is either. A pattern without a slash matches the
    file's name in any folder, as in a .gitignore."""
    cached = _glob_cache.get(pattern)
    if cached:
        return cached
    out, i, depth = [], 0, 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
            continue
        if pattern.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        if c == "*":
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "{":
            out.append("(?:")
            depth += 1
        elif c == "}" and depth:
            out.append(")")
            depth -= 1
        elif c == "," and depth:
            out.append("|")
        else:
            out.append(re.escape(c))
        i += 1
    out.append(")" * depth)
    body = "".join(out)
    regex = re.compile(body if "/" in pattern else r"(?:.*/)?" + body)
    _glob_cache[pattern] = regex
    return regex


def glob_match(pattern, path):
    """Whether the repo-relative path matches the glob (a leading ./ or / is ignored)."""
    pattern = pattern.strip()
    if pattern.startswith("./"):
        pattern = pattern[2:]
    return bool(pattern) and _glob_regex(pattern.lstrip("/")).fullmatch(path) is not None


def any_match(patterns, path):
    return any(glob_match(p, path) for p in patterns)


# --- Kinds ---------------------------------------------------------------------------

def classify(path, overrides=None):
    """The kind of a changed file, one of KINDS. overrides: {kind: [globs]} for a repo that names its own, tried
    first, in the order of KINDS."""
    for kind in KINDS:
        if any_match((overrides or {}).get(kind) or [], path):
            return kind
    parts = path.split("/")
    name = parts[-1].lower()
    folders = {p.lower() for p in parts[:-1]}
    if name in LOCK_NAMES or name.endswith(GENERATED_SUFFIXES) or folders & GENERATED_DIRS:
        return "lock-or-generated"
    if name.endswith(ASSET_SUFFIXES):
        return "asset"
    if name.endswith(DOCS_SUFFIXES) or name.startswith(("license", "changelog", "copying")):
        return "docs"
    if folders & TEST_DIRS or TEST_NAME.match(parts[-1]):
        return "test"
    if name.endswith(CONFIG_SUFFIXES) or name in CONFIG_NAMES or name.startswith(".env") \
            or ".github" in folders or name.endswith((".config.js", ".config.ts", ".config.mjs", ".config.cjs", ".rc")):
        return "config"
    return "source"


# --- The manifest ----------------------------------------------------------------------

def _unquote(path):
    """A path as git prints it in a diff header: quoted C-style when it has unusual characters."""
    if len(path) > 1 and path.startswith('"') and path.endswith('"'):
        try:
            return path[1:-1].encode("latin-1").decode("unicode_escape").encode("latin-1").decode("utf-8")
        except (UnicodeError, ValueError):
            return None
    return path


def parse_name_status(text):
    """[(status, similarity or None, path, previous path or None)] from `git diff --name-status -z`."""
    tokens = text.split("\0")
    found, i = [], 0
    while i < len(tokens) and tokens[i]:
        code = tokens[i]
        status = STATUSES.get(code[0])
        i += 1
        if status in ("renamed", "copied"):
            if i + 1 >= len(tokens):
                break
            previous, path = tokens[i], tokens[i + 1]
            i += 2
            found.append((status, int(code[1:]) if code[1:].isdigit() else None, path, previous))
        elif status:
            if i >= len(tokens):
                break
            found.append((status, None, tokens[i], None))
            i += 1
        else:
            i += 1
    return found


def parse_numstat(text):
    """{path: (additions or None, deletions or None)} from `git diff --numstat -z`; a binary file's counts are None."""
    tokens = text.split("\0")
    found, i = {}, 0
    while i < len(tokens) and tokens[i]:
        counts = tokens[i].split("\t", 2)
        i += 1
        if len(counts) < 3:
            continue
        added, deleted, path = counts
        if path == "":  # a rename or copy: the old and the new path follow
            if i + 1 >= len(tokens):
                break
            path = tokens[i + 1]
            i += 2
        found[path] = (int(added) if added.isdigit() else None, int(deleted) if deleted.isdigit() else None)
    return found


def build_manifest(name_status, numstat, overrides=None):
    """The manifest entries, from git's two listings of the same change."""
    counts = parse_numstat(numstat)
    entries = []
    for status, similarity, path, previous in parse_name_status(name_status):
        added, deleted = counts.get(path, (None, None))
        entries.append({
            "path": path, "status": status, "previous_path": previous, "similarity": similarity,
            "additions": added, "deletions": deleted, "binary": added is None and deleted is None and path in counts,
            "kind": classify(path, overrides),
        })
    return entries


def manifest(checkout, base_ref, overrides=None, env=None):
    """The files the checkout's head changes against the merge base with base_ref."""
    span = f"{base_ref}...HEAD"
    options = ["diff", "-z", "--find-renames", "--find-copies"]
    status = _git(options + ["--name-status", span], checkout, env)
    numbers = _git(options + ["--numstat", span], checkout, env)
    return build_manifest(status, numbers, overrides)


def changed_lines(entry):
    return (entry["additions"] or 0) + (entry["deletions"] or 0)


# --- Diffs -----------------------------------------------------------------------------

def _header_path(block):
    """The path a diff block is about: the new one, or the old one for a deleted file."""
    old = None
    for line in block[1:]:
        if line.startswith("+++ "):
            path = _unquote(line[4:].rstrip("\n").rstrip("\t"))
            if path and path.startswith("b/"):
                return path[2:]
        elif line.startswith("--- "):
            path = _unquote(line[4:].rstrip("\n").rstrip("\t"))
            if path and path.startswith("a/"):
                old = path[2:]
        elif line.startswith("rename to "):
            return _unquote(line[len("rename to "):].rstrip("\n"))
        elif line.startswith("copy to "):
            return _unquote(line[len("copy to "):].rstrip("\n"))
    if old:
        return old
    rest = block[0][len("diff --git "):].rstrip("\n")  # a binary or empty change: "a/x b/x"
    half = (len(rest) - 1) // 2
    if len(rest) % 2 == 1 and rest[half] == " " and rest[:half].startswith("a/") and rest[half + 1:].startswith("b/") \
            and rest[2:half] == rest[half + 3:]:
        return rest[2:half]
    return None


def split_diff(text):
    """{path: its part of a `git diff`}."""
    blocks, current = {}, None

    def close():
        if current:
            path = _header_path(current)
            if path:
                blocks[path] = "".join(current)

    for line in text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            close()
            current = [line]
        elif current is not None:
            current.append(line)
    close()
    return blocks


def diff_text(entry, blocks):
    """What diffs/<path>.patch says for a manifest entry."""
    if entry["kind"] in NO_DIFF_KINDS:
        return (f'({entry["kind"]} file, {changed_lines(entry)} lines changed: its diff is left out, since reading it '
                "doesn't help a review)\n")
    text = blocks.get(entry["path"])
    if text is None:
        return "(no diff was recorded for this file)\n"
    if len(text) > DIFF_LIMIT:
        return text[:DIFF_LIMIT] + f"\n(cut here: the diff is {len(text)} characters long; read the rest in the checkout)\n"
    return text


def write_diffs(folder, entries, text):
    """diffs/<path>.patch for every entry; returns how many were written."""
    blocks = split_diff(text)
    base = os.path.abspath(folder)
    written = 0
    for entry in entries:
        target = os.path.abspath(os.path.join(base, entry["path"] + ".patch"))
        if not target.startswith(base + os.sep) or os.path.islink(os.path.dirname(target)):
            continue  # git doesn't allow a path out of the repo, but nothing here should depend on it
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.islink(target):
            os.remove(target)
        with open(target, "w", encoding="utf-8") as f:
            f.write(diff_text(entry, blocks))
        written += 1
    return written


# --- The docs index ----------------------------------------------------------------------

def front_matter(text):
    """{key: value} of the simple `key: value` lines in a file's leading --- block."""
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    found = {}
    for line in text[3:end].splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() and not key.startswith((" ", "\t", "-")):
            found[key.strip()] = value.strip().strip("\"'")
    return found


def split_globs(value):
    return [g.strip() for g in re.split(r",(?![^{]*})", value or "") if g.strip()]


def ancestors(path):
    """The folders above a file, nearest first, ending with "" (the root)."""
    parts = path.split("/")[:-1]
    return ["/".join(parts[:i]) for i in range(len(parts), 0, -1)] + [""]


def docs_index(head_files, base_files, entries, read, rules=()):
    """The markdown of docs-index.md.

    head_files, base_files: the repo's paths at the PR's head and at its base branch. entries: the manifest. read:
    fn(path) -> the file's text at the head, for the front matter of instruction files. rules: the globs of the
    repo's profile that name its review rules, looked for on the base branch, so the PR can't change them."""
    changed = [e["path"] for e in entries]
    head = set(head_files)
    lines = ["# Docs that apply to this change\n",
             "Read the ones that matter for the files the PR changes. Paths are in `checkout/`; the review rules are on "
             "the base branch.\n"]

    general = [p for p in ROOT_DOCS if p in head]
    if general:
        lines.append("\n## For the whole repo\n\n" + "".join(f"- `{p}`\n" for p in general))

    readmes = {}  # folder -> the READMEs in it
    for doc in head:
        folder, _, name = doc.rpartition("/")
        if name.upper().startswith("README") and doc not in general:
            readmes.setdefault(folder, []).append(doc)
    areas = {}
    for path in changed:
        for folder in ancestors(path):
            for doc in readmes.get(folder, ()):
                areas.setdefault(doc, []).append(path)
    if areas:
        lines.append("\n## READMEs near the changed files\n\n")
        for doc in sorted(areas):
            n = len(areas[doc])
            lines.append(f"- `{doc}`: {n} changed file{'s' if n != 1 else ''} under it\n")

    instructions, general_instructions = {}, []
    scanned = 0
    for folder, suffix, key in INSTRUCTION_FOLDERS:
        for doc in sorted(p for p in head if p.startswith(folder + "/") and p.endswith(suffix)
                          and "/" not in p[len(folder) + 1:]):
            if scanned >= INSTRUCTION_LIMIT:
                break
            scanned += 1
            data = front_matter(read(doc) or "")
            globs = split_globs(data.get(key))
            if data.get("alwaysApply", "").lower() == "true" and not globs:
                general_instructions.append(doc)
            elif globs:
                matched = [p for p in changed if any_match(globs, p)]
                if matched:
                    instructions[doc] = (globs, matched)
    if instructions or general_instructions:
        lines.append("\n## Instruction files that apply\n\n")
        for doc in general_instructions:
            lines.append(f"- `{doc}`: always\n")
        for doc, (globs, matched) in instructions.items():
            lines.append(f"- `{doc}` (`{', '.join(globs)}`): {len(matched)} changed file"
                         f"{'s' if len(matched) != 1 else ''}\n")

    named = sorted(p for p in set(base_files) if any_match(rules, p)) if rules else []
    lines.append("\n## The repo's own review rules (from its profile)\n\n")
    if named:
        lines.append("Read these on the base branch: `cd checkout && git show <base>:<path>`. Take the checks they ask "
                     "a reviewer to make, not their steps for posting or fetching.\n\n")
        lines.extend(f"- `{p}`\n" for p in named)
    elif rules:
        lines.append(f"None of the profile's rule patterns ({', '.join(f'`{r}`' for r in rules)}) matches a file on "
                     "the base branch.\n")
    else:
        lines.append("None are named. Look for the repo's review guidelines yourself, as your instructions say.\n")
    return "".join(lines)


# --- Writing it all -----------------------------------------------------------------------

def _git(args, cwd, env=None):
    out = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, encoding="utf-8", errors="replace",
                         timeout=600, env=dict(env or os.environ, GIT_TERMINAL_PROMPT="0"))
    if out.returncode:
        raise RuntimeError(f"git {args[0]} failed: {out.stderr.strip()[-300:]}")
    return out.stdout


def _files_at(checkout, ref, env=None):
    return [p for p in _git(["ls-tree", "-r", "--name-only", "-z", ref], checkout, env).split("\0") if p]


def write_all(workdir, checkout, base_ref, profile=None, env=None):
    """Write the manifest, the diffs and the docs index into workdir/context. Returns the manifest entries.
    profile: the repo's {"rules": [globs], "kinds": {kind: [globs]}} or None. env: the environment git runs in."""
    profile = profile or {}
    context = os.path.join(workdir, "context")
    os.makedirs(context, exist_ok=True)
    entries = manifest(checkout, base_ref, profile.get("kinds"), env)
    with open(os.path.join(context, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=1)
    diff = _git(["diff", "--unified=0", "--find-renames", "--find-copies", f"{base_ref}...HEAD"], checkout, env)
    write_diffs(os.path.join(context, "diffs"), entries, diff)

    def read(path):
        try:
            return _git(["show", f"HEAD:{path}"], checkout, env)
        except RuntimeError:
            return ""

    try:
        base_files = _files_at(checkout, base_ref, env)
    except RuntimeError:
        base_files = []
    text = docs_index(_files_at(checkout, "HEAD", env), base_files, entries, read, profile.get("rules") or [])
    with open(os.path.join(context, "docs-index.md"), "w", encoding="utf-8") as f:
        f.write(text)
    return entries
