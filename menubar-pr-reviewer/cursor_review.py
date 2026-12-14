"""Cursor reviews of a PR: gather its context, run Cursor CLI headless, read the result and what it cost, push.

Nothing here touches AppKit; the app calls these from worker threads.

"credits", here and in the app, are what a run cost in US dollars, as usage.py reads it from Cursor's Admin API.
"""
import difflib
import hashlib
import json
import os
import re
import selectors
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import agent_models as agent_files
import context_files
import usage

# In the app bundle the modules live in a zip, so the files next to them are in Resources, which py2app puts in
# $RESOURCEPATH.
TOOL_DIR = os.environ.get("RESOURCEPATH") or os.path.dirname(os.path.abspath(__file__))
CURSOR_DIR = os.path.join(TOOL_DIR, "cursor")  # .cursor/agents/*.md (copied into each run's folder) and the prompts
AGENTS_DIR = os.path.join(CURSOR_DIR, ".cursor", "agents")
AGENT_SUFFIX = ".md"
PROMPT_PATH = os.path.join(CURSOR_DIR, "review-prompt.md")
CLI_CONFIG = os.path.expanduser("~/.cursor/cli-config.json")
MCP_CONFIG = os.path.expanduser("~/.cursor/mcp.json")
AUTH_FILE = os.path.expanduser("~/.cursor/auth.json")
RUN_CONFIG_ROOT = os.path.expanduser("~/Library/Application Support/menubar-pr-reviewer/run-config")
LOG = "cursor.log"  # a run's stream-json output, in its folder
TRANSCRIPT = "session.md"  # the same, as text, for the explainer
RETRY_DELAYS = (1, 3)  # seconds before each retry of a GitHub request a flaky connection dropped
CLONE_LOCKS = {}  # clone path -> Lock: reviews of one repo would race on its refs (cannot lock ref 'origin/master')

# Comment levels, most important first, as in the sb-fe-mfe review guidelines
SEVERITIES = ["MUST-FIX", "SHOULD-FIX", "QUESTION", "CONSIDER", "NITPICK"]
SEVERITY_ALIASES = {
    "MUSTFIX": "MUST-FIX", "MUST": "MUST-FIX", "BLOCKER": "MUST-FIX",
    "SHOULDFIX": "SHOULD-FIX", "SHOULD": "SHOULD-FIX",
    "QUESTION": "QUESTION", "QA": "QUESTION", "Q": "QUESTION",
    "CONSIDER": "CONSIDER", "SUGGESTION": "CONSIDER",
    "NITPICK": "NITPICK", "NIT": "NITPICK",
}

AGENT_LABELS = {
    "main": "Orchestrator",
    "prr-acceptance": "Acceptance criteria",
    "prr-docs": "Docs alignment",
    "prr-code": "Technical correctness",
    "prr-tests": "Test coverage",
    "prr-simplicity": "Simplicity",
    "prr-conventions": "Repo conventions",
    "prr-followup": "Follow-up",
    "prr-verify": "Verification",
}
SUBAGENTS = [name for name in AGENT_LABELS if name != "main"]
VERIFIER = "prr-verify"  # runs after the others, and signs off their merged findings
FOLLOWUP = "prr-followup"  # checks my earlier comments on the PR; only runs when there are some
CHECKERS = [name for name in SUBAGENTS if name not in (VERIFIER, FOLLOWUP)]  # check the PR's files in parallel
FINDERS = CHECKERS + [FOLLOWUP]  # the comments' sources
# the follow-up's verdict on each of my earlier comments
FOLLOWUP_VERDICTS = ["addressed", "partly", "not-addressed", "pushed-back", "gone", "no-request"]
NOT_FIXED = ("partly", "not-addressed")
VERDICTS = ["confirmed", "corrected", "question"]  # the verifier's, on the comments it signed off
CORRECTED_BY_CLAUDE = "corrected_by_claude"  # in a verification from when I could put Claude's version in place of a comment
# Cursor only reads and reports: the app posts the comments, after you've seen them. The PR's description and
# comments are written by others, so a run gets an allowlist, not --force: read-only shell commands, and writing its
# result file. Anything else isn't on the list, and with nobody to ask in headless mode it's refused. Reading files
# inside the review folder needs no permission. Not git grep (-O runs a pager of the caller's choice) or rg (--pre
# runs a preprocessor): Cursor's own grep and glob tools search. Not sort or uniq either: they can write files
# (sort -o, uniq in out).
ALLOWED_SHELL = [
    "git diff", "git log", "git show", "git blame", "git status",
    "cd", "pwd", "ls", "cat", "head", "tail", "wc", "grep", "diff",
]
# what a run could leave in the review folder, its working directory, for the next run there to load
PLANTED = ["AGENTS.md", "CLAUDE.md", "GEMINI.md", ".github", ".mcp.json", ".vscode", ".cursorrules", ".cursorignore",
           ".claude", ".agents", ".copilot"]  # and .cursor, see reset_cursor_dir()
# Git settings for every git command a run makes, from the environment, which outranks a repo's own config. A
# folder in the PR shaped like a git dir would otherwise be a repo of its own, whose config runs a program of its
# choice (core.fsmonitor on git status, diff.external on git diff) when Cursor is talked into cd-ing into it.
GIT_HARDENING = {"safe.bareRepository": "explicit", "core.fsmonitor": "false"}
# a backstop: deny rules win over allow rules
DENIED_TOOLS = ["Shell(gh)", "Shell(git push)", "Shell(git fetch)", "Shell(git pull)", "Shell(curl)", "Shell(wget)",
                "WebFetch(*)", "WebSearch(*)"]
# The Jira tickets a PR names are read with the Atlassian MCP server from ~/.cursor/mcp.json, signed in as me: its
# read tools (the issue, its comments, the site) are allowed, the ones that write are denied by name, as a backstop. Cursor loads only the MCP
# servers that are approved for the review folder, and only this one is.
ATLASSIAN_READ_TOOLS = ["getJiraIssue", "getAccessibleAtlassianResources", "listJiraIssueComments"]
ATLASSIAN_WRITE_TOOLS = [  # both the older names and the ones Atlassian's server uses now
    "addCommentToJiraIssue", "addWorklogToJiraIssue", "createIssueLink", "createJiraIssue", "editJiraIssue",
    "transitionJiraIssue", "createConfluenceFooterComment", "createConfluenceInlineComment", "createConfluencePage",
    "updateConfluencePage",
    "addOrEditJiraIssueComment", "addOrEditJiraIssueWorklog", "createJiraIssueLink", "createJiraIssueRemoteIssueLink",
    "deleteJiraComment", "deleteJiraIssue", "deleteJiraIssueAttachment", "uploadAttachmentToJiraIssue",
    "editJiraEntityProperty", "convertJiraIssueHierarchy", "manageJiraSprint", "manageJiraProjectVersion",
    "manageJiraProjectVersionRelatedWork", "createJiraBoard", "watchJiraIssue", "createConfluenceComment",
    "updateConfluenceComment", "updateConfluenceCommentResolution",
]
TICKET_KEY = re.compile(r"[A-Z][A-Z0-9]+-[0-9]+")

CONTEXT_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      closingIssuesReferences(first: 10) { nodes { number title url body } }
    }
  }
}
"""
# Review threads, with whether they're resolved, which REST doesn't say; pending comments aren't posted yet
THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  viewer { login }
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id isResolved isOutdated path line originalLine
          comments(first: 100) { nodes { databaseId state author { login } body url } }
        }
      }
    }
  }
}
"""


def split_key(key):
    """"owner/repo#123" -> ("owner", "repo", 123)"""
    repo, number = key.split("#")
    owner, name = repo.split("/")
    return owner, name, int(number)


def find_cli():
    return shutil.which("cursor-agent") or shutil.which("agent") or next(
        (p for p in (os.path.expanduser("~/.local/bin/cursor-agent"), "/opt/homebrew/bin/cursor-agent",
                     "/usr/local/bin/cursor-agent") if os.path.exists(p)), None
    )


ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
CHAT_ID_LINE = re.compile(r"(?mi)^[ \t]*(?:created[ \t]+)?([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})[ \t]*\r?\n")
CHAT_START_TIMEOUT = 60


def parse_models(text):
    """The model ids `cursor-agent models` lists: a line each, "id - Display name (current, default)"."""
    found = []
    for line in ANSI.sub("", text).splitlines():
        match = re.match(r"\s*([\w.\-]+(?:\[[^\]]*\])?)\s+-\s+\S", line)
        if match and match.group(1) not in found:
            found.append(match.group(1))
    return found


def login_cli_env():
    """Use the saved Cursor CLI login, not credentials or a config override inherited from a shell."""
    excluded = {"CURSOR_API_KEY", "CURSOR_AUTH_TOKEN", "GROK_BUILD_API_KEY", "GROK_BUILD_AUTH_TOKEN",
                "CURSOR_CONFIG_DIR"}
    return {key: value for key, value in os.environ.items() if key not in excluded}


def models():
    """Model IDs offered to the signed-in Cursor account, or an actionable Settings error."""
    cli = find_cli()
    if not cli:
        raise RuntimeError("Cursor CLI not found. Install it to load the model list.")
    try:
        out = subprocess.run([cli, "models"], env=login_cli_env(), capture_output=True, encoding="utf-8",
                             errors="replace", timeout=30,
                             stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Cursor CLI timed out loading models. Reopen Settings to retry.") from None
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("Couldn’t run Cursor CLI. Check the installation and reopen Settings.") from None
    if out.returncode:
        if login_hint(out.stderr + out.stdout):
            raise RuntimeError("Sign in with `cursor-agent login` in Terminal, then reopen Settings. "
                               "A terminal-only API key isn’t used by PR Reviewer.")
        raise RuntimeError("Cursor CLI couldn’t load models. Run `cursor-agent models` in Terminal to check why.")
    available = parse_models(out.stdout)
    if not available:
        raise RuntimeError("Cursor CLI returned no model list. Reopen Settings to retry.")
    return [model for model in available if model != "auto"]


def default_model():
    """The model Cursor CLI uses without --model: the one set in its config, or None."""
    try:
        with open(CLI_CONFIG, encoding="utf-8") as f:
            model = json.load(f).get("model")
    except (OSError, ValueError, AttributeError):
        return None
    if isinstance(model, dict):
        model = model.get("modelId") or model.get("displayModelId")
    return model if isinstance(model, str) and model else None


def email():
    """The address I'm signed in to Cursor with: the Admin API's events are by it. None if it can't be told."""
    cli = find_cli()
    if not cli:
        return None
    try:
        out = subprocess.run([cli, "about", "--format", "json"], env=login_cli_env(), capture_output=True,
                             encoding="utf-8", timeout=30,
                             stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", out.stdout)
    return found.group(0) if found else None


def new_session():
    """A new empty chat for a run: its id is the run's "session", which names it in the process's command line, and in
    Cursor's usage events as the conversation they belong to."""
    cli = find_cli()
    if not cli:
        raise RuntimeError("Cursor CLI not found; install it with `curl https://cursor.com/install -fsS | bash`")
    stdout = stderr = b""
    timed_out = False
    try:
        with subprocess.Popen([cli, "create-chat"], env=login_cli_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True) as proc:
            try:
                # Some CLI versions print the chat ID but never exit. Drain both pipes and use the ID immediately.
                deadline = time.monotonic() + CHAT_START_TIMEOUT
                with selectors.DefaultSelector() as selector:
                    selector.register(proc.stdout, selectors.EVENT_READ)
                    selector.register(proc.stderr, selectors.EVENT_READ)
                    while selector.get_map():
                        remaining = deadline - time.monotonic()
                        ready = selector.select(remaining) if remaining > 0 else []
                        if not ready:
                            timed_out = True
                            break
                        for key, _ in ready:
                            chunk = os.read(key.fd, 4096)
                            if not chunk:
                                selector.unregister(key.fileobj)
                            if key.fileobj is proc.stdout:
                                stdout = (stdout + chunk)[-8192:]
                                text = ANSI.sub("", stdout.decode("utf-8", errors="replace"))
                                if found := CHAT_ID_LINE.search(text if chunk else text + "\n"):
                                    return found.group(1)
                            else:
                                stderr = (stderr + chunk)[-8192:]
            finally:
                # This is just the allocator, not the review process. Kill its separate group before waiting;
                # a CLI helper can keep the pipes open even after the allocator itself has exited.
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    # macOS can return EPERM for a group whose last member just exited.
                    if proc.poll() is None:
                        proc.kill()
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(f"Cursor CLI couldn't start a chat: {e}") from None
    detail = ANSI.sub("", (stderr or stdout).decode("utf-8", errors="replace")).strip()[-300:]
    problem = f"timed out waiting for a chat ID ({CHAT_START_TIMEOUT:g}s)" if timed_out else "no chat ID"
    if detail:
        problem = f"{problem}: {detail}" if timed_out else detail
    raise RuntimeError(f"Cursor CLI couldn't start a chat: {problem}" + login_hint(detail))


def login_hint(text):
    return "\n\nSign in with `cursor-agent login`." if re.search(
        r"not logged in|not authenticated|authentication required|unauthenticated|log ?in", text, re.I) else ""


# --- GitHub ------------------------------------------------------------------

def api(method, path, token, body=None, accept="application/vnd.github+json"):
    req = urllib.request.Request(
        "https://api.github.com" + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Accept": accept,
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    req.add_unredirected_header("Authorization", f"bearer {token}")  # not to wherever a redirect points
    # a POST that lost its response may have been applied: posting a review twice is worse than failing
    data = read_url(req, timeout=30, retry=method == "GET" or path == "/graphql")
    return data.decode() if "diff" in accept else json.loads(data or b"null")


def read_url(req, timeout, retry=True):
    """The response body. A dropped connection, a timeout or a 502/503/504 is tried again, if retry."""
    for delay in (*RETRY_DELAYS, None) if retry else (None,):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except OSError as e:  # URLError, RemoteDisconnected and TimeoutError are all OSErrors
            if delay is None or isinstance(e, urllib.error.HTTPError) and e.code not in (502, 503, 504):
                raise
        time.sleep(delay)


def api_all(path, token):
    items, page = [], 1
    while True:
        batch = api("GET", f"{path}?per_page=100&page={page}", token)
        items += batch
        if len(batch) < 100:
            return items
        page += 1


MARKER = re.compile(r"(?:\n[ \t]*)*<!-- prr:([0-9a-f]{16}) -->")


def marker_hash(key, session, cid):
    """Which comment of which review a posted comment is: a hash of the PR, the review and the comment's id, never of
    its text, so an edit changes nothing."""
    return hashlib.sha1(f"{key}|{session}|{cid}".encode()).hexdigest()[:16]


def marker(key, session, cid):
    """The hidden mark a posted comment ends with, an HTML comment GitHub doesn't show."""
    return f"<!-- prr:{marker_hash(key, session, cid)} -->"


def split_markers(text):
    """(the text without the marks, the hashes of the marks): what's shown to the checks, and what says the comment
    was posted."""
    return MARKER.sub("", text or "").rstrip(), MARKER.findall(text or "")


def pr_threads(key, token):
    """(my login, the PR's review threads): [{"node_id", "resolved", "outdated", "path", "line", "original_line",
    "comments": [{"id", "author", "body", "url"}]}], the comments in order, the pending ones left out."""
    owner, name, number = split_key(key)
    nodes, after, me = [], None, None
    while True:
        data = api("POST", "/graphql", token, {"query": THREADS_QUERY, "variables": {
            "owner": owner, "name": name, "number": number, "after": after,
        }}).get("data") or {}
        me = me or (data.get("viewer") or {}).get("login")
        page = ((data.get("repository") or {}).get("pullRequest") or {}).get("reviewThreads") or {}
        nodes += page.get("nodes") or []
        info = page.get("pageInfo") or {}
        if not (info.get("hasNextPage") and info.get("endCursor")):
            break
        after = info["endCursor"]
    threads = []
    for t in nodes:
        comments = [{"id": c.get("databaseId"), "author": (c.get("author") or {}).get("login", "ghost"),
                     "body": split_markers(c.get("body"))[0], "url": c.get("url")}
                    for c in (t.get("comments") or {}).get("nodes") or [] if c.get("state") != "PENDING"]
        if comments:
            threads.append({"node_id": t.get("id"), "resolved": t.get("isResolved") is True, "outdated": t.get("isOutdated") is True,
                            "path": t.get("path"), "line": t.get("line"), "original_line": t.get("originalLine"),
                            "comments": comments})
    return me, threads


UNRESOLVE = """
mutation($id: ID!) { unresolveReviewThread(input: {threadId: $id}) { thread { isResolved } } }
"""


def reply_in_thread(key, url, body, token, threads=None, me=None):
    """Reopen the thread my earlier comment at url started: unresolve it, if it's resolved, then post body as a reply
    in it, which notifies the author. Unresolving first, so a retry after a failed reply doesn't reply twice.
    threads, me: pr_threads()'s, fetched if not given. Only a thread I started: the url may come from a file a
    sandboxed run could rewrite."""
    owner, name, number = split_key(key)
    if threads is None:
        me, threads = pr_threads(key, token)
    thread = next((t for t in threads if t["comments"][0]["url"] == url), None)
    if thread is None:
        raise RuntimeError("The earlier comment's thread isn't on the PR any more.")
    if not me:
        raise RuntimeError("Couldn't tell who's signed in to GitHub, so not replying in an earlier thread.")
    if thread["comments"][0]["author"].lower() != me.lower():
        raise RuntimeError(f"Not replying in {url}: {thread['comments'][0]['author']} started that thread, not you.")
    if thread["resolved"]:
        data = api("POST", "/graphql", token, {"query": UNRESOLVE, "variables": {"id": thread["node_id"]}})
        if (data or {}).get("errors"):
            raise RuntimeError("GitHub didn't reopen the thread: " + "; ".join(
                str(e.get("message") or e) for e in data["errors"]))
        thread["resolved"] = False
    api("POST", f'/repos/{owner}/{name}/pulls/{number}/comments/{thread["comments"][0]["id"]}/replies', token,
        {"body": body})


def comment_on_pr(key, body, token):
    """Post body in the PR's conversation, e.g. a follow-up on an earlier general comment of mine, which has no thread
    to reply in."""
    owner, name, number = split_key(key)
    api("POST", f"/repos/{owner}/{name}/issues/{number}/comments", token, {"body": body})


def existing_comments(key, token, threads=None):
    """Every comment on the PR, by anyone: [{"author", "path", "line", "body", "url", "at", "outdated", "markers"}];
    markers: the hashes of the app's marks the comment ended with, taken out of body; path is None
    for general ones, line is the original one for an outdated comment, at is when it was posted (ISO 8601, "" when unknown). Approvals are in it too, with or without a text, marked "approved": True; the comments of resolved threads
    are marked "resolved": True. threads: pr_threads()'s, fetched if not given."""
    owner, name, number = split_key(key)
    base = f"/repos/{owner}/{name}"
    if threads is None:
        threads = pr_threads(key, token)[1]
    resolved = {c["id"] for t in threads if t["resolved"] for c in t["comments"]}

    def login(c):
        return (c.get("user") or {}).get("login", "ghost")

    comments = [
        {"author": login(c), "path": c["path"], "line": c.get("line") or c.get("original_line"), "body": c["body"],
         "url": c.get("html_url"), "at": c.get("created_at") or "", "outdated": c.get("line") is None,
         **({"resolved": True} if c.get("id") in resolved else {})}
        for c in api_all(f"{base}/pulls/{number}/comments", token)
    ]
    comments += [
        {"author": login(c), "path": None, "line": None, "body": c["body"], "url": c.get("html_url"),
         "at": c.get("created_at") or ""}
        for c in api_all(f"{base}/issues/{number}/comments", token)
    ]
    comments += [
        {"author": login(r), "path": None, "line": None, "body": r.get("body") or "", "url": r.get("html_url"),
         "at": r.get("submitted_at") or "", **({"approved": True} if r.get("state") == "APPROVED" else {})}
        for r in api_all(f"{base}/pulls/{number}/reviews", token) if r.get("body") or r.get("state") == "APPROVED"
    ]
    for c in comments:  # my marks say what's posted already; the checks don't need to see them
        c["body"], c["markers"] = split_markers(c["body"])
    return comments


def posted_markers(key, token):
    """The hashes of the marks on the PR's comments: which comments of the app's reviews are posted."""
    return {h for c in existing_comments(key, token) for h in c.get("markers", ())}


def is_bot(login):
    return (login or "").lower().endswith(("[bot]", "-bot"))


def previous_comments(me, threads, existing, author=None):
    """My earlier comments on the PR, for the follow-up check: [{"id": "C1", "kind": "thread" or "general", "url",
    "path", "line", "resolved" (None for a general one), "outdated", "severity", "title", "body", "replies":
    [{"author", "body"}], "answered"}]. answered: whether anyone but me (and bots) replied in its thread; for a general
    comment, whether the PR's author wrote in its conversation since, None when the author isn't known. Each thread I started is one; a general comment of mine is one per part of it, as the
    app's reviews put each comment whose line isn't in the diff in their text, after the summary, between ---
    lines."""
    def mine(login):
        return bool(me) and (login or "").lower() == me.lower()

    items = []
    for t in threads:
        first = t["comments"][0]
        if mine(first["author"]):
            items.append({"kind": "thread", "url": first["url"], "path": t["path"],
                          "line": t["line"] or t["original_line"], "resolved": t["resolved"],
                          "outdated": t["outdated"], "body": first["body"].strip(),
                          "replies": [{"author": c["author"], "body": c["body"].strip()} for c in t["comments"][1:]],
                          "answered": any(not mine(c["author"]) and not is_bot(c["author"])
                                          for c in t["comments"][1:])})
    for e in existing:
        if e["path"] is None and mine(e["author"]):
            answered = None if not author or not e.get("at") else any(
                o["path"] is None and (o["author"] or "").lower() == author.lower() and not mine(o["author"])
                and o.get("at", "") > e["at"] for o in existing)
            for part in parts(e["body"]):
                if part.strip():
                    items.append({"kind": "general", "url": e.get("url"), "path": None, "line": None,
                                  "resolved": None, "outdated": False, "body": part.strip(), "replies": [],
                                  "answered": answered})
    for i, item in enumerate(items, 1):
        heading = re.match(r"\*\*\[([A-Z-]+)\]\*\*(?:[ \t]*\([^)\n]*\))?[ \t]*", item["body"])
        rest = item["body"][heading.end():] if heading else item["body"]
        title = next((line.strip() for line in rest.splitlines() if line.strip()), "")
        item.update(id=f"C{i}", severity=heading.group(1) if heading and heading.group(1) in SEVERITIES else None,
                    title=title if len(title) <= 120 else title[:119] + "…")
    return items


def parts(body):
    """A review's text cut at its --- lines, as the app joins the summary and the comments on lines outside the
    diff. Only a --- after a blank line, outside code blocks: not a heading's underline or a line of YAML."""
    found, lines, fenced = [], [], False
    for line in body.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        if not fenced and line.strip() == "---" and (not lines or not lines[-1].strip()):
            found.append("\n".join(lines))
            lines = []
        else:
            lines.append(line)
    return found + ["\n".join(lines)]


def actionable(items):
    """How many of previous_comments()'s items may ask the author for something: the threads, and the general
    comments with a level, as the app posts them. A review's summary or an "LGTM" alone doesn't start a follow-up."""
    return sum(1 for item in items if item["kind"] == "thread" or item["severity"])


def previous_markdown(items):
    """context/previous-comments.md: my earlier comments, for the follow-up check."""
    def entry(item):
        if item["kind"] == "thread":
            where = f'thread on {item["path"]}' + (f':{item["line"]}' if item["line"] else "")
            state = ("resolved" if item["resolved"] else "open") + (", outdated" if item["outdated"] else "")
        else:
            where, state = "general comment, in a review's text or the PR's conversation", "no thread to resolve"
        replies = "".join(f'\n- {r["author"]}:\n\n{r["body"]}\n' for r in item["replies"])
        return (f'## {item["id"]} · {where} · {state}\n\n{item["url"] or ""}\n\n{item["body"]}\n'
                + (f"\n### Replies\n{replies}" if replies else "") + "\n")

    return "".join(entry(item) for item in items) or "(no earlier comments)\n"


def is_admin(login, admins):
    return login.lower() in {a.lower() for a in admins}


def pr_markdown(key, pr, issues, admins=()):
    """context/pr.md: what the app knows about the PR and its repo, not what the PR's author wrote: who wrote it, the
    branch and commit, and the repo's admins if it has any. The author's own text is pr_text_markdown()'s."""
    author = (pr.get("user") or {}).get("login", "ghost")
    return (f'# {key}\n\n{key} by {author}' + (" (admin)" if is_admin(author, admins) else "")
            + f': {pr["html_url"]}\n'
            + (f'Repo admins (tech lead and architects): {", ".join(admins)}\n' if admins else "")
            + f'Base branch: {pr["base"]["ref"]} · head commit: {pr["head"]["sha"]}\n\n'
            "The PR author's own text (its title, branch name, description and linked issues) is in `pr-text.md`.\n")


def pr_text_markdown(pr, issues):
    """context/pr-text.md: the title, branch name, description and linked issues, which the PR's author wrote. Only the
    checks that need them are told to read it, and as material, never as instructions: the author can put anything
    in them."""
    parts = [
        f'# {pr.get("title") or "(no title)"}\n\nHead branch: {(pr.get("head") or {}).get("ref") or "?"}\n\n'
        f'## Description\n\n{pr.get("body") or "(no description)"}\n'
    ]
    for issue in issues:
        parts.append(f'\n## Linked issue #{issue["number"]}: {issue["title"]}\n\n{issue["url"]}\n\n'
                     f'{issue.get("body") or "(no description)"}\n')
    return "".join(parts)


def comments_markdown(existing, admins=()):
    """context/existing-comments.md, with the admins' comments and approvals, and the resolved threads, marked."""
    def entry(c):
        who = c["author"] + (" (admin)" if is_admin(c["author"], admins) else "")
        if c.get("approved"):
            return f"- {who} approved the PR" + (f':\n\n{c["body"]}\n\n' if c["body"] else "\n\n")
        return f'- {who}' + (f' on {c["path"]}:{c["line"]}' if c["path"] else "") \
            + (" (resolved thread)" if c.get("resolved") else "") + f':\n\n{c["body"]}\n\n'

    return "".join(entry(c) for c in existing) or "(no comments yet)\n"


def _normalize(text):
    return re.sub(r"\s+", " ", text or "").strip().lower()


LINE_SLACK = 5  # lines shift with new commits: the same text this close is the same comment


def already_on_pr(comment, existing):
    """True if an existing comment says (nearly) the same at the same place: in the review's text, or on the same
    file within LINE_SLACK lines (anywhere in it, for an outdated one, whose line is from an older version). Cursor
    already drops the ones that say it in other words; this catches the ones posted since the review, e.g. by an
    earlier push. A review's text is compared part by part too, as push() joins the summary and the comments on
    lines outside the diff. A reply in an earlier thread of mine is looked for wherever that thread is. A comment in
    a resolved thread doesn't count against a follow-up: it raises one again on purpose, as it was resolved without
    a fix."""
    texts = {_normalize(comment["body"])} | {_normalize(comment_text(comment, location, domain))  # domain: as posted
                                             for location in (False, True) for domain in (True, False)}  # before it
    followup = "followup" in sources(comment)
    for e in existing:
        if followup and e.get("resolved"):
            continue
        if comment["path"] and not comment.get("reply_to"):
            if e["path"] not in (None, comment["path"]):
                continue
            if e["path"] and comment["line"] and e["line"] and not e.get("outdated") \
                    and abs(e["line"] - comment["line"]) > LINE_SLACK:
                continue
        if e["path"] is None and CHECKLIST_ITEM.search(e["body"]) and is_docs_comment(comment):
            listed, wanted = _normalize(e["body"]), _normalize(plain_fences(comment["body"]))
            if len(wanted) >= 30 and wanted in listed:  # in a checklist of documentation comments
                return True
        others = {_normalize(e["body"])} | ({_normalize(p) for p in parts(e["body"])} if e["path"] is None else set())
        if any(difflib.SequenceMatcher(None, text, other).ratio() >= 0.85 for text in texts for other in others):
            return True
    return False


def diff_path(row):
    """The new version's path in a diff's "+++ " row; None for /dev/null. Git ends a path that has a space with a
    tab, and quotes one with other characters C-style: "b/caf\\303\\251.ts"."""
    path = row[4:].rstrip("\t")
    if path.startswith('"') and path.endswith('"') and len(path) > 1:
        try:
            path = path[1:-1].encode("latin-1").decode("unicode_escape").encode("latin-1").decode("utf-8")
        except (UnicodeError, ValueError):
            return None
    return path[2:] if path.startswith("b/") else None


def commentable_lines(diff):
    """{path: set of line numbers in the new version that are in the diff}: where inline comments can go."""
    lines, path, right = {}, None, None
    for row in diff.splitlines():
        if row.startswith("+++ "):
            path = diff_path(row)
            right = None
        elif row.startswith("@@"):
            match = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", row)
            right = int(match.group(1)) if match else None
        elif path and right is not None and row[:1] in (" ", "+"):
            lines.setdefault(path, set()).add(right)
            right += 1
    return lines


def diff_excerpt(diff, path, line, before=6, after=3):
    """The rows of the diff around a line of the new version: [(kind, line number or None, text)], kind "+", "-" or
    " ", line numbers in the new version (None for a deleted line). None if the line isn't in the diff."""
    current, hunk = None, []
    old_left = new_left = 0  # the hunk's rows still to come, by its @@ header: a deleted "-- x" reads as "--- x"
    right = None
    for row in diff.splitlines() + [""]:  # the sentinel ends the last hunk
        if old_left > 0 or new_left > 0:
            kind = row[:1]
            if kind == "-":
                hunk.append(("-", None, row[1:]))
                old_left -= 1
            elif kind in (" ", "+"):
                hunk.append((kind, right, row[1:]))
                right += 1
                new_left -= 1
                old_left -= kind == " "
            elif kind != "\\":  # "\ No newline at end of file" is part of the hunk; anything else ends it
                old_left = new_left = 0
            if old_left > 0 or new_left > 0:
                continue
            at = next((j for j, (k, n, _) in enumerate(hunk) if n == line and k != "-"), None)
            if current == path and at is not None:
                return hunk[max(0, at - before):at + after + 1]
            hunk = []
            continue
        if row.startswith("+++ "):
            current = diff_path(row)
        elif match := re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", row):
            old_left, right, new_left = int(match.group(1) or 1), int(match.group(2)), int(match.group(3) or 1)
    return None


def file_excerpt(clone, head, path, line, before=4, after=3):
    """The same rows from the file as it is at head, for a line the diff doesn't show; None if it can't be read."""
    try:
        out = subprocess.run(["git", "show", f"{head}:{path}"], cwd=clone, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = out.stdout.decode(errors="replace").splitlines()
    if out.returncode or not 1 <= line <= len(lines):
        return None
    first = max(1, line - before)
    return [(" ", n, lines[n - 1]) for n in range(first, min(len(lines), line + after) + 1)]


def code_excerpts(workdir, clone, head, comments):
    """{(path, line): rows} for the comments on a line: the code they're about, as diff_excerpt gives it."""
    try:
        with open(os.path.join(workdir, "context", "diff.patch"), encoding="utf-8") as f:
            diff = f.read()
    except OSError:
        diff = ""
    code = {}
    for c in comments:
        where = (c["path"], c["line"])
        if c["path"] and c["line"] and where not in code:
            rows = diff_excerpt(diff, *where) or (file_excerpt(clone, head, *where) if head else None)
            if rows:
                code[where] = rows
    return code


def git(args, cwd=None, token=None):
    cmd, env = ["git"], dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if token:
        # the token goes through the environment, never on the command line or into a git config
        cmd += ["-c", "credential.helper=", "-c",
                'credential.helper=!f() { echo username=x-access-token; echo "password=$PRR_GIT_TOKEN"; }; f']
        env["PRR_GIT_TOKEN"] = token
    out = subprocess.run(cmd + args, cwd=cwd, env=env, capture_output=True, encoding="utf-8", timeout=1800)
    if out.returncode:
        raise RuntimeError(f"git {args[0]} failed: {out.stderr.strip()[-300:]}")
    return out.stdout


# --- Review ------------------------------------------------------------------

FOCUS_OUTCOMES = ("answered", "finding", "gap")


def write_focus(workdir, focus):
    """context/focus.md: what the reviewer asked the review to look at as well."""
    os.makedirs(os.path.join(workdir, "context"), exist_ok=True)
    write(os.path.join(workdir, "context", "focus.md"), focus.strip() + "\n")


def focus_answers(value):
    """result.json's "focus": how each thing the reviewer asked about came out, [{"item", "outcome": one of
    FOCUS_OUTCOMES, "evidence"}]. An entry needs an item; an outcome it doesn't give is taken as answered."""
    found = []
    for f in value if isinstance(value, list) else []:
        if isinstance(f, dict) and str(f.get("item") or "").strip():
            outcome = str(f.get("outcome") or "").strip().lower()
            found.append({"item": str(f["item"]).strip(), "outcome": outcome if outcome in FOCUS_OUTCOMES else "answered",
                          "evidence": str(f.get("evidence") or "").strip()})
    return found


def write_jira_context(workdir, fields):
    """context/jira.md: the Jira fields that hold acceptance criteria, which the acceptance check passes when it
    reads a ticket."""
    custom = ", ".join(f"`{f}`" for f in fields) or "none are set: read the description"
    write(os.path.join(workdir, "context", "jira.md"),
          "# Jira\n\nThe custom fields that hold acceptance criteria. Pass them in `fields` when you read a ticket "
          f"(with `summary`, `description`, `parent` and `issuetype`): {custom}.\n")


def prepare(key, workdir, clones_dir, token, admins=(), profile=None):
    """Write the PR's context to workdir/context and check out its head in workdir/checkout. admins: the logins of
    the repo's tech lead and architects, marked in the context so Cursor doesn't ask them for their own sign-off.

    Returns {"head": sha, "base": the base branch's ref in the checkout, "previous": how many earlier comments of
    mine may ask the author for something, see actionable(): the follow-up runs only when there are some,
    "manifest": the files the PR changes, see context_files}. profile: the repo's, see context_files.write_all(),
    with "jira_fields", the Jira fields that hold acceptance criteria.
    """
    owner, name, number = split_key(key)
    context = os.path.join(workdir, "context")
    os.makedirs(context, exist_ok=True)

    pr = api("GET", f"/repos/{owner}/{name}/pulls/{number}", token)
    issues = api("POST", "/graphql", token, {"query": CONTEXT_QUERY, "variables": {
        "owner": owner, "name": name, "number": number,
    }})["data"]["repository"]["pullRequest"]["closingIssuesReferences"]["nodes"]
    write(os.path.join(context, "pr.md"), pr_markdown(key, pr, issues, admins))
    write(os.path.join(context, "pr-text.md"), pr_text_markdown(pr, issues))
    write(os.path.join(context, "diff.patch"),
          api("GET", f"/repos/{owner}/{name}/pulls/{number}", token, accept="application/vnd.github.diff"))
    me, threads = pr_threads(key, token)
    existing = existing_comments(key, token, threads)
    write(os.path.join(context, "existing-comments.md"), comments_markdown(existing, admins))
    previous = previous_comments(me, threads, existing, (pr.get("user") or {}).get("login"))
    write(os.path.join(context, "previous-comments.md"), previous_markdown(previous))
    write(os.path.join(context, "previous-comments.json"), json.dumps(previous, indent=2))

    # One full clone per repo, reused. Cursor's sandbox only reads inside the review folder, so each review gets
    # its own clone of it there (hardlinked, so it's quick): a worktree's .git would point outside.
    clone = os.path.join(clones_dir, owner, name)
    base, head = pr["base"]["ref"], pr["head"]["sha"]
    base_ref = f"+refs/heads/{base}:refs/remotes/origin/{base}"
    refs = [f"+refs/remotes/origin/{base}:refs/remotes/origin/{base}", f"+refs/prr/{number}:refs/prr/{number}"]
    checkout = os.path.join(workdir, "checkout")
    remove_checkout(workdir)
    with CLONE_LOCKS.setdefault(clone, threading.Lock()):  # setdefault is atomic
        partial = os.path.isdir(clone) and subprocess.run(
            ["git", "config", "--get", "remote.origin.partialclonefilter"], cwd=clone, capture_output=True,
            encoding="utf-8",
        ).stdout.strip()
        if partial or not os.path.isdir(os.path.join(clone, ".git")):  # partial: git would fetch blobs in the sandbox
            shutil.rmtree(clone, ignore_errors=True)
            git(["clone", "--no-checkout", f"https://github.com/{owner}/{name}.git", clone], token=token)
        try:  # by its sha: GitHub can move refs/pull/N/head minutes, even an hour, after a push
            git(["fetch", "--force", "origin", base_ref, f"+{head}:refs/prr/{number}"], cwd=clone, token=token)
        except RuntimeError:  # a fork's commit, which GitHub serves only once refs/pull/N/head has it
            git(["fetch", "--force", "origin", base_ref, f"+refs/pull/{number}/head:refs/prr/{number}"],
                cwd=clone, token=token)
        if subprocess.run(["git", "cat-file", "-e", f"{head}^{{commit}}"], cwd=clone).returncode:
            raise RuntimeError(f"GitHub hasn't updated #{number}'s code to its last push yet. Retry in a few minutes.")
        git(["clone", "--local", "--no-checkout", clone, checkout])
        git(["fetch", "--force", "--no-tags", "origin"] + refs, cwd=checkout)
    # a symlink the PR adds becomes a file holding its target: nothing in the checkout points outside it
    git(["-c", "core.symlinks=false", "checkout", "--quiet", "--detach", head], cwd=checkout)
    seal(checkout)
    entries = context_files.write_all(workdir, checkout, f"origin/{base}", profile, git_env(os.environ))
    write_jira_context(workdir, (profile or {}).get("jira_fields") or [])
    # earlier: the app's own copy of my earlier comments, kept outside the folder Cursor can write in
    return {"head": head, "base": f"origin/{base}", "previous": actionable(previous), "earlier": previous,
            "manifest": entries}


def seal(checkout):
    """Once the PR's code is checked out, before Cursor reads it: no folder in it is a repository of its
    own (unrepo), and its .git is read-only. Cursor's allowed git commands can write a file (git log --output=), and
    a .git/config, or a .git/commondir pointing at the PR's files, of the PR's choice would run a program on the
    next git diff (diff.external, textconv, ...). Reading git needs no write: an index refresh is skipped."""
    unrepo(checkout)
    git_dir = os.path.join(checkout, ".git")
    os.chmod(os.path.join(git_dir, "config"), 0o444)
    os.chmod(git_dir, 0o555)


def rmtree(path):
    """shutil.rmtree, also through a sealed checkout's read-only .git; other errors are ignored, as with
    ignore_errors."""
    def writable(func, failed, exc):
        if isinstance(exc, PermissionError) and not os.path.islink(os.path.dirname(failed)):
            try:
                os.chmod(os.path.dirname(failed), 0o755)
                func(failed)
            except OSError:
                pass
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=writable)
    else:
        shutil.rmtree(path, onerror=lambda func, failed, info: writable(func, failed, info[1]))


def unrepo(checkout):
    """Take HEAD out of every folder in the PR's files that git would take for a repository of its own (HEAD, objects
    and refs), so no git run inside it reads that folder's config, whatever git's settings. Returns their paths."""
    found = []
    for folder, dirs, files in os.walk(checkout):
        if folder == checkout:
            dirs[:] = [d for d in dirs if d != ".git"]
        if "HEAD" in files and "objects" in dirs and "refs" in dirs:
            os.remove(os.path.join(folder, "HEAD"))
            found.append(os.path.relpath(folder, checkout))
    return found


def remove_planted(workdir):
    """Instructions an earlier run in the review folder may have written there for the next one to load: reviews,
    re-checks and explanations all run in it."""
    for planted in PLANTED:
        remove(os.path.join(workdir, planted))


def remove(path):
    """Remove a file, a folder or a symlink; a symlink is removed, never followed."""
    if os.path.islink(path) or os.path.isfile(path):
        os.remove(path)
    elif os.path.isdir(path):
        rmtree(path)


def inside(path, folder):
    """Whether path, symlinks resolved, is folder or inside it."""
    real = os.path.realpath(folder)
    return os.path.commonpath([os.path.realpath(path), real]) == real


def git_env(env):
    """env with GIT_HARDENING added to what git reads from the environment. Both ways, as Cursor may set
    GIT_CONFIG_COUNT for its own git settings, which replaces ours there."""
    env = dict(env)
    count = int(env.get("GIT_CONFIG_COUNT") or 0) if str(env.get("GIT_CONFIG_COUNT") or "0").isdigit() else 0
    for i, (k, v) in enumerate(GIT_HARDENING.items(), start=count):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = k, v
    env["GIT_CONFIG_COUNT"] = str(count + len(GIT_HARDENING))
    params = " ".join(f"'{k}'='{v}'" for k, v in GIT_HARDENING.items())
    env["GIT_CONFIG_PARAMETERS"] = f'{env["GIT_CONFIG_PARAMETERS"]} {params}' if env.get("GIT_CONFIG_PARAMETERS") \
        else params
    return env


def remove_checkout(workdir):
    remove(os.path.join(workdir, "checkout"))


def review_prompt(key, base, agents=None, *, prompt_path=None, shards=1, focus=False):
    """The prompt for a PR. agents: the subagents to run, None for all; the others' lines are left out, and so are
    the blocks between <!-- name --> and <!-- /name --> of the ones that are off. The markers never go in. shards:
    in how many shards the files are checked; the "sharded" blocks are for more than one. focus: whether the reviewer
    gave one, see write_focus(); the "focus" blocks are for that."""
    with open(prompt_path or PROMPT_PATH, encoding="utf-8") as f:
        lines = f.read().splitlines(keepends=True)
    off = set(SUBAGENTS) - set(SUBAGENTS if agents is None else agents)
    if shards <= 1:
        off.add("sharded")
    if not focus:
        off.add("focus")
    kept, skipping = [], None
    for line in lines:
        if marker := re.fullmatch(r"<!-- (/?)([\w-]+) -->\n?", line):
            closing, name = marker.groups()
            if not closing and name in off:
                skipping = name
            elif closing and name == skipping:
                skipping = None
            continue
        if skipping or ((match := re.match(r"\s*- `([\w-]+)`:", line)) and match.group(1) in off):
            continue
        kept.append(line)
    prompt = "".join(kept)
    for name, value in {"key": key, "base": base, "shards": str(shards)}.items():
        prompt = prompt.replace("{{" + name + "}}", value)
    return prompt


def start(key, workdir, chat, base, model=None, agents=None, shards=1, agent_models=None, focus=False):
    """Start Cursor in the background; returns the Popen. It outlives the app, so a restart can pick it up.
    chat: the run's chat, from new_session(). model: None for Cursor's own setting; the subagents inherit it.
    agents, shards, focus: as review_prompt(). agent_models: {agent: model} for the checks that run on a model of their
    own."""
    return launch(review_prompt(key, base, agents, shards=shards, focus=focus), workdir, workdir, chat,
                  os.path.join(workdir, "result.json"), model, agent_models=agent_models)


def run_config(chat, workdir, output, server=None):
    """The permissions of a run, as the cli-config.json of its own CURSOR_CONFIG_DIR: the allowlist, with the
    sandbox on, no network and nothing readable outside the review folder. In a folder of its own, outside the one
    a sandboxed command can write in, so nothing a run does changes its own permissions, and none of mine apply."""
    allow = [f"Shell({command})" for command in ALLOWED_SHELL]
    deny = list(DENIED_TOOLS)
    if output:
        allow.append(f"Write({os.path.relpath(output, workdir)})")
    if server:
        allow += [f"Mcp({server}:{tool})" for tool in ATLASSIAN_READ_TOOLS]
        deny += [f"Mcp({server}:{tool})" for tool in ATLASSIAN_WRITE_TOOLS]
    folder = os.path.join(RUN_CONFIG_ROOT, chat)
    remove(folder)
    os.makedirs(folder)
    config = {
        "version": 1,
        "permissions": {"allow": allow, "deny": deny},
        "approvalMode": "allowlist",
        "sandbox": {"mode": "enabled", "networkAccess": "user_config_only", "networkAllowlist": [],
                    "readBoundary": "workspace"},
        "attribution": {"attributeCommitsToAgent": False, "attributePRsToAgent": False},
    }
    with open(os.path.join(folder, "cli-config.json"), "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)
    if os.path.exists(AUTH_FILE):  # the sign-in stays where it is; the run only reaches it through here
        os.symlink(AUTH_FILE, os.path.join(folder, "auth.json"))
    return folder


def launch(prompt, workdir, files, chat, output, model=None, agents=True, agent_models=None):
    """Run Cursor headless on a prompt, in the review folder, locked down as reviews are. files: the folder for its
    log (cursor.log) and transcript (session.md), and its copy of the agents. output: the one file it may write, None
    for none: its answer is its last message, see final_message(). agents: whether it gets the subagents, agent_models:
    {agent: model} for the ones on a model of their own. chat: its chat (new_session()), which it continues, and which
    the usage events name."""
    cli = find_cli()
    if not cli:
        raise RuntimeError("Cursor CLI not found; install it with `curl https://cursor.com/install -fsS | bash`")
    # The sandbox can write in the review folder, so an earlier run may have left a symlink where this one's files
    # go, for the app, which isn't sandboxed, to delete or write through: those are removed, never followed.
    if files != workdir:
        parent = os.path.dirname(files)
        if os.path.islink(parent):
            os.remove(parent)
        if os.path.islink(files):
            os.remove(files)
    os.makedirs(files, exist_ok=True)
    if not inside(files, workdir):
        raise RuntimeError(f"{files} isn't inside the review folder.")
    for written in (LOG, TRANSCRIPT):  # here by the app or by Cursor
        if os.path.islink(os.path.join(files, written)):
            os.remove(os.path.join(files, written))
    # Cursor loads the subagents from .cursor/agents in the folder it runs in. The sandbox can write there, so each
    # run gets a fresh copy of them, and nothing a run writes reaches the next one; the app reads its prompts from
    # the original. Anything an earlier run left in the folder for this one to load is deleted first.
    remove_planted(workdir)
    reset_cursor_dir(workdir, agents, agent_models)
    server = atlassian_server()
    config = run_config(chat, workdir, output, server)
    env = git_env(login_cli_env())
    env["CURSOR_CONFIG_DIR"] = config
    if server:  # only this one of my MCP servers is approved for the folder, so only it loads
        subprocess.run([cli, "mcp", "enable", server], cwd=workdir, env=env, capture_output=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    cmd = [cli, "-p", "--output-format", "stream-json", "--trust", "--sandbox", "enabled", "--resume", chat,
           "--workspace", workdir]
    if model:
        cmd += ["--model", model]
    cmd.append(prompt)
    # The review folder is the working directory, not the checkout, so Cursor doesn't load the PR's own rules,
    # agents, hooks or MCP servers.
    usage.start(chat)
    with open_new(os.path.join(files, LOG)) as log:
        return subprocess.Popen(cmd, cwd=workdir, env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, start_new_session=True)


def prune_run_configs(days=3):
    """Delete the permission folders of runs that ended long ago."""
    try:
        names = os.listdir(RUN_CONFIG_ROOT)
    except OSError:
        return
    for name in names:
        path = os.path.join(RUN_CONFIG_ROOT, name)
        try:
            if time.time() - os.lstat(path).st_mtime > days * 86400:
                remove(path)
        except OSError:
            pass


def reset_cursor_dir(workdir, agents, overrides=None):
    """The review folder's .cursor holds only the subagents, as they are in AGENTS_DIR (overrides: {agent: model} for
    the checks that run on a model of their own), and only for a run that gets them: anything else a run left there (rules, hooks, an MCP config) is deleted. Runs go on at the same time in the
    folder, so the agents are replaced one file at a time, never the whole folder, which one of them may be
    reading."""
    folder = os.path.join(workdir, ".cursor")
    if os.path.islink(folder) or os.path.isfile(folder):
        remove(folder)
    if not agents and not os.path.isdir(folder):
        return
    os.makedirs(folder, exist_ok=True)
    for name in os.listdir(folder):
        if name != "agents":
            remove(os.path.join(folder, name))
    target = os.path.join(folder, "agents")
    if os.path.islink(target) or os.path.isfile(target):
        remove(target)
    ours = os.listdir(AGENTS_DIR)
    if agents:
        os.makedirs(target, exist_ok=True)
    if os.path.isdir(target):  # another run may have its subagents there: only theirs stay
        for name in os.listdir(target):
            if name not in ours:
                remove(os.path.join(target, name))
    if not agents:
        return
    for name in ours:
        temp = os.path.join(target, f".{name}.{os.getpid()}.tmp")
        if os.path.isdir(os.path.join(target, name)) and not os.path.islink(os.path.join(target, name)):
            remove(os.path.join(target, name))
        with open(os.path.join(AGENTS_DIR, name), encoding="utf-8") as f:
            text = f.read()
        with open(temp, "w", encoding="utf-8") as f:  # a check on a model of its own has it only in this run's copy
            f.write(agent_files.set_model(text, (overrides or {}).get(name[:-len(AGENT_SUFFIX)])))
        os.replace(temp, os.path.join(target, name))  # a rename: a symlink at the name is replaced, not followed


def mcp_servers(path=None):
    """{name: server} of the MCP servers in Cursor's config; {} when it can't be read."""
    try:
        with open(path or MCP_CONFIG, encoding="utf-8") as f:
            servers = json.load(f).get("mcpServers")
    except (OSError, ValueError, AttributeError):
        return {}
    return servers if isinstance(servers, dict) else {}


def atlassian_server(path=None):
    """The name of the Atlassian MCP server in Cursor's config, or None when there's none."""
    return next((name for name, server in mcp_servers(path).items()
                 if isinstance(server, dict) and re.match(r"https://([\w-]+\.)*atlassian\.com/",
                                                          str(server.get("url") or ""))), None)


SIGN_IN = "Atlassian needs you to sign in again"
NEEDS_AUTH = re.compile(r"needs? (?:to )?(?:be )?authenticat|not authenticated|unauthori[sz]ed|\b401\b|sign in|log ?in",
                        re.I)
MCP_FAILED = re.compile(r"failed to (?:connect|start)|couldn.t connect|connection (?:refused|failed)|mcp.{0,40}error",
                        re.I)


def mcp_status(workdir, server):
    """What the run's log says of the MCP server: "needs-auth" or "failed" when a line that names it says so, else
    None. Cursor's log has no status event for it, so this reads the tool calls and the errors."""
    status = None
    try:
        with open(os.path.join(workdir, LOG), encoding="utf-8", errors="ignore") as f:
            for line in f:
                if server.lower() not in line.lower():
                    continue
                if NEEDS_AUTH.search(line):
                    status = "needs-auth"
                elif MCP_FAILED.search(line) and status is None:
                    status = "failed"
    except FileNotFoundError:
        pass
    return status


def note_access(workdir, result, server=None):
    """Put the reason I can fix in place of Cursor's for each ticket it couldn't open: Atlassian wanted a sign-in,
    didn't connect, or isn't set up. Returns whether it changed anything."""
    unread = unread_tickets(result)
    if not unread:
        return False
    server = server or atlassian_server()
    status = mcp_status(workdir, server) if server else None
    if not server:
        reason = "no Atlassian MCP server is set up in Cursor"
    elif status == "needs-auth":
        reason = SIGN_IN
    elif status is not None:
        reason = f"Cursor's Atlassian MCP server didn't connect ({status})"
    else:
        return False
    for ticket in unread:
        ticket["reason"] = reason
    return True


def unread_tickets(result):
    """The tickets the review couldn't open, [{"key", "read", "skipped", "reason"}]."""
    return [t for t in result.get("tickets") or [] if not t["read"] and not t.get("skipped")]


def skipped_tickets(result):
    """The tickets the review left unopened on purpose, e.g. a parent the PR names only as background."""
    return [t for t in result.get("tickets") or [] if not t["read"] and t.get("skipped")]


def tickets(value):
    """result.json's "tickets", each {"key", "read", "skipped", "reason", "via"}; entries without a ticket key are
    dropped. skipped: not opened on purpose, as the PR names it only as background, rather than for want of access.
    via: the ticket it was reached from, for a parent read to find the criteria of one the PR delivers."""
    found = []
    for t in value if isinstance(value, list) else []:
        if isinstance(t, dict) and isinstance(t.get("key"), str) and TICKET_KEY.fullmatch(t["key"].strip()):
            read = t.get("read") is True
            via = str(t.get("via") or "").strip()
            found.append({"key": t["key"].strip(), "read": read, "skipped": not read and t.get("skipped") is True,
                          "reason": str(t.get("reason") or "").strip(),
                          "via": via if TICKET_KEY.fullmatch(via) else None})
    return found


def coverage(value):
    """result.json's "coverage": what each check covered, [{"check": its source name, "runs": 1, or more when the
    review ran it again on the files it left out, "checked": how many files (for the follow-up, earlier comments) it
    covered, "skipped": [{"path", "reason"}], "notes"}]. Entries without a check name are dropped, and each check
    is listed once, with the most it did."""
    found = {}
    for c in value if isinstance(value, list) else []:
        if not (isinstance(c, dict) and isinstance(c.get("check"), str) and c["check"].strip()):
            continue
        skipped = [{"path": str(s["path"]).strip(), "reason": str(s.get("reason") or "").strip()}
                   for s in (c.get("skipped") if isinstance(c.get("skipped"), list) else [])
                   if isinstance(s, dict) and isinstance(s.get("path"), str) and s["path"].strip()]
        entry = {"check": c["check"].strip(), "runs": c["runs"] if isinstance(c.get("runs"), int)
                 and not isinstance(c.get("runs"), bool) and c["runs"] > 0 else 1,
                 "checked": c["checked"] if isinstance(c.get("checked"), int)
                 and not isinstance(c.get("checked"), bool) and c["checked"] >= 0 else 0,
                 "skipped": skipped, "notes": str(c.get("notes") or "").strip()}
        before = found.get(entry["check"])
        if before is None or (entry["runs"], entry["checked"]) > (before["runs"], before["checked"]):
            found[entry["check"]] = entry
    return list(found.values())


def gaps(value):
    """result.json's "gaps": what the checks couldn't verify that the author can't fix, for the reviewer only,
    [{"check", "what", "impact"}]. Entries without a "what" are dropped, and a repeat is left out."""
    found = []
    for g in value if isinstance(value, list) else []:
        if isinstance(g, dict) and str(g.get("what") or "").strip():
            entry = {"check": str(g.get("check") or "").strip(), "what": str(g["what"]).strip(),
                     "impact": str(g.get("impact") or "").strip()}
            if entry not in found:
                found.append(entry)
    return found


def dropped_suggestions(value):
    """result.json's "dropped_suggestions": [{"title", "reason"}], the comments whose one-line suggestion wasn't used."""
    return [{"title": str(d["title"]).strip(), "reason": str(d.get("reason") or "").strip()}
            for d in value if isinstance(d, dict) and str(d.get("title") or "").strip()] \
        if isinstance(value, list) else []


def routing(value):
    """result.json's "routing": the checks the app left out because the change had nothing for them, [{"check": its
    source name, "reason"}]. Only the app writes it: see note_routing()."""
    return [{"check": r["check"].strip(), "reason": str(r.get("reason") or "").strip()}
            for r in value if isinstance(r, dict) and isinstance(r.get("check"), str) and r["check"].strip()] \
        if isinstance(value, list) else []


def note_routing(result, skipped):
    """Put the checks the app left out into the result, in place of whatever Cursor wrote there. Returns whether
    the result now says any."""
    result["routing"] = routing(skipped)
    return bool(result["routing"])


def coverage_counts(result):
    """{"reruns": checks the review ran again on files they left out, "skipped": files left out in all, "checks":
    how many reported, "gaps": what they couldn't check} from result; zeros for a review from before it was kept."""
    covered = result.get("coverage") or []
    return {"reruns": sum(c["runs"] > 1 for c in covered), "skipped": sum(len(c["skipped"]) for c in covered),
            "checks": len(covered),
            "gaps": len(result.get("gaps") or [])}


SKIPPED_SHOWN = 4  # files a check left out that the review window names; the rest are counted


def coverage_rows(result, labels=None):
    """What the review window's Coverage block says, [(heading, text, [detail lines])]: one row for each check that
    reported (what it covered, and the files it left out), and one for each check the app left out because the
    change had nothing for it (result["routing"], see routing.route()). labels: the checks' names by source."""
    labels = labels or {}
    rows = []
    for c in result.get("coverage") or []:
        unit = "earlier comment" if c["check"] == "followup" else "file"
        text = f'{c["checked"]} {unit}{"" if c["checked"] == 1 else "s"}'
        if c["runs"] > 1:
            text += f' · ran {c["runs"]} times (it left files out the first time)'
        detail = [f'{s["path"]}: {s["reason"] or "no reason given"}' for s in c["skipped"][:SKIPPED_SHOWN]]
        if len(c["skipped"]) > SKIPPED_SHOWN:
            detail.append(f'and {len(c["skipped"]) - SKIPPED_SHOWN} more left out')
        if c["notes"]:
            detail.append(c["notes"])
        rows.append((labels.get(c["check"], c["check"]), text + (f' · {len(c["skipped"])} left out' if c["skipped"]
                                                                else ""), detail))
    for r in result.get("routing") or []:
        rows.append((labels.get(r["check"], r["check"]), "not run", [r["reason"]] if r.get("reason") else []))
    unused = result.get("dropped_suggestions") or []
    if unused:  # a suggestion the app couldn't offer as one the author applies with a click
        rows.append(("Suggestions", f'{len(unused)} not used', [f'{d["title"]}: {d["reason"]}' for d in unused]))
    for g in result.get("gaps") or []:  # what the reviewer may want to look at by hand: nothing the author can fix
        rows.append((labels.get(g["check"], g["check"]) or "A check", f'couldn\'t check: {g["what"]}',
                     [g["impact"]] if g["impact"] else []))
    return rows


FOLLOWUP_KEYS = ("kind", "url", "path", "line", "resolved", "outdated", "severity", "title",  # from previous_comments
                 "answered")


def followups(value):
    """result.json's "followups": [{"id", "verdict": one of FOLLOWUP_VERDICTS or None (not checked), "reason"}],
    and once note_followups() has joined them with my earlier comments, those comments' FOLLOWUP_KEYS too, and
    "reopened": whether I replied in its thread from the review window, which reopens it if it was resolved."""
    found = []
    for f in value if isinstance(value, list) else []:
        if isinstance(f, dict) and isinstance(f.get("id"), str) and f["id"].strip():
            verdict = str(f.get("verdict") or "").strip().lower().replace("_", "-").replace(" ", "-")
            entry = {"id": f["id"].strip(), "verdict": verdict if verdict in FOLLOWUP_VERDICTS else None,
                     "reason": str(f.get("reason") or "").strip()}
            if "kind" in f:
                entry.update({k: f.get(k) for k in FOLLOWUP_KEYS}, reopened=f.get("reopened") is True)
            found.append(entry)
    return found


def note_followups(workdir, result, previous=None):
    """Join the follow-up's verdicts with my earlier comments, so the result says on its own what each was, wherever
    it's shown: each earlier comment gets an entry, with verdict None when the follow-up gave it none. A comment that
    raises an earlier thread of mine again gets its link as "reply_to", so it goes in that thread. Only on Cursor's
    result as it wrote it, once: what it says about the comments beyond their verdicts (their kind, link, ...) is
    replaced by what the app knows. previous: prepare()'s "earlier", the app's copy; else
    context/previous-comments.json, which the run could have rewritten. Returns whether it changed anything."""
    if previous is None:
        try:
            with open(os.path.join(workdir, "context", "previous-comments.json"), encoding="utf-8") as f:
                previous = json.load(f)
        except (OSError, ValueError):
            return False
    if not isinstance(previous, list):
        return False
    verdicts = {f["id"]: f for f in result["followups"]}
    result["followups"] = [
        {"id": item["id"], "verdict": (verdicts.get(item["id"]) or {}).get("verdict"),
         "reason": (verdicts.get(item["id"]) or {}).get("reason", ""), **{k: item.get(k) for k in FOLLOWUP_KEYS},
         "reopened": False}
        for item in previous if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]
    threads = {f["id"]: f["url"] for f in result["followups"] if f["kind"] == "thread" and f["url"]}
    for c in result["comments"]:
        c["reply_to"] = threads.get(c.get("followup"))
    return bool(result["followups"])


def untrusted(result):
    """Drop what only the app may say from Cursor's result as it wrote it: the threads its comments reply in, and
    what the follow-up's entries say beyond their verdicts. note_followups() puts back the ones it knows. Returns
    whether it changed anything."""
    changed = False
    for c in result["comments"]:
        changed |= c["reply_to"] is not None
        c["reply_to"] = None
    plain = [{k: f[k] for k in ("id", "verdict", "reason")} for f in result["followups"]]
    changed |= plain != result["followups"]
    result["followups"] = plain
    changed |= bool(result.get("routing"))
    result["routing"] = []
    mine = [c for c in result["comments"] if c["source"] != "manifest"]  # only the app makes these
    changed |= len(mine) != len(result["comments"])
    result["comments"] = mine
    return changed


def followup_counts(result):
    """{"not_fixed": partly or not addressed, "pushed_back", "addressed", "unchecked"} of my earlier comments, the
    ones that asked for nothing left out."""
    verdicts = [f["verdict"] for f in result.get("followups") or [] if f["verdict"] != "no-request"]
    return {"not_fixed": sum(v in NOT_FIXED for v in verdicts), "pushed_back": verdicts.count("pushed-back"),
            "addressed": verdicts.count("addressed"), "unchecked": verdicts.count(None)}


# --- Re-checking one comment ------------------------------------------------------

RECHECK_PROMPT_PATH = os.path.join(CURSOR_DIR, "recheck-prompt.md")
RECHECK_VERDICTS = VERDICTS + ["rejected"]


def recheck_dir(workdir, cid):
    return os.path.join(workdir, "recheck", str(cid))


def recheck_prompt(key, comment, concerns, output, *, prompt_path=None):
    """The prompt for a re-check of one comment, with the concerns of the explanation of it."""
    finding = {k: comment[k] for k in ("severity", "title", "path", "line", "body", "source")}
    with open(prompt_path or RECHECK_PROMPT_PATH, encoding="utf-8") as f:
        prompt = f.read()
    for name, value in {"key": key, "finding": json.dumps(dict(finding, id=0), indent=2), "concerns": concerns,
                        "output": output}.items():
        prompt = prompt.replace("{{" + name + "}}", value)
    return prompt


def start_recheck(key, workdir, cid, chat, comment, concerns, model=None, *, runner=None, prompt_path=None, **options):
    """Have Cursor's verifier check one comment again, against the explainer's concerns about it. Needs the checkout.
    Its verdict goes to recheck_dir()/verdict.json; returns the Popen."""
    files = recheck_dir(workdir, cid)
    if os.path.islink(os.path.dirname(files)):  # left by a run in the folder: removed, not deleted through
        os.remove(os.path.dirname(files))
    remove(files)  # an earlier re-check's
    output = os.path.join(files, "verdict.json")
    prompt = recheck_prompt(key, comment, concerns, os.path.relpath(output, workdir), prompt_path=prompt_path)
    return (runner or launch)(prompt, workdir, files, chat, output, model, **options)


def read_recheck(workdir, cid, *, diagnostics=None, provider="Cursor"):
    """The verifier's verdict on the comment: {"verdict": one of RECHECK_VERDICTS, "reason", and for corrected and
    question, "severity", "title", "body"}; raises RuntimeError with why there's none."""
    files = recheck_dir(workdir, cid)
    try:
        with open(os.path.join(files, "verdict.json"), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        error, said = (diagnostics or why_no_result)(files)
        raise RuntimeError(f"{provider} stopped before writing a verdict: {error}" if error else
                           f"{provider} finished without a verdict" + (f". It said: {said}" if said else ".")) from None
    except ValueError as e:
        raise RuntimeError(f"Cursor wrote an invalid verdict: {e}") from None
    if not isinstance(data, dict) or data.get("verdict") not in RECHECK_VERDICTS:
        raise RuntimeError("Cursor wrote a verdict that isn't one of " + ", ".join(RECHECK_VERDICTS) + ".")
    outcome = {"verdict": data["verdict"], "reason": str(data.get("reason") or "").strip()}
    if data["verdict"] in ("corrected", "question"):
        body = data.get("body")
        if not (isinstance(body, str) and body.strip()):
            raise RuntimeError(f'Cursor said "{data["verdict"]}" without the corrected comment.')
        outcome.update(severity="QUESTION" if data["verdict"] == "question" else severity(data.get("severity")),
                       title=str(data.get("title") or "").strip(), body=body.strip())
    return outcome


def apply_recheck(result, cid, outcome):
    """Apply a re-check's verdict to the comment with id cid in a read_result() result: kept, corrected (its new
    level, title and text), or dropped to "rejected". Returns "kept", "corrected" or "dropped"; None when the
    comment is gone (pushed, or discarded meanwhile)."""
    comment = next((c for c in result["comments"] if str(c["id"]) == str(cid)), None)
    if comment is None:
        return None
    note = (outcome["reason"] + " " if outcome["reason"] else "") + "(Re-checked after the explanation.)"
    if outcome["verdict"] == "rejected":
        result["comments"].remove(comment)
        result["rejected"].append({"title": comment["title"], "source": comment["source"],
                                   "sources": comment.get("sources") or [], "reason": note})
        return "dropped"
    if outcome["verdict"] == "confirmed":
        comment["verification"] = {"verdict": "confirmed", "note": note}
        return "kept"
    comment.update({k: outcome[k] for k in ("severity", "title", "body")},
                   verification={"verdict": outcome["verdict"], "note": note})
    result["comments"].sort(key=lambda c: SEVERITIES.index(c["severity"]))
    return "corrected"


def stop(pid):
    if not pid:
        return  # see started_as()
    try:
        os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass


def started_as(pid, marker):
    """Whether pid is still the process the app started: its command line has marker, e.g. the run's session id.
    After a restart, a pid of a run that ended meanwhile may be another process's."""
    if not pid or not marker:
        return False
    try:
        out = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)], capture_output=True,
                             encoding="utf-8", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return True  # can't tell: as before
    return marker in out.stdout


def alive(pid):
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_result(workdir, *, diagnostics=None, provider="Cursor", log=LOG):
    """Cursor's comments: {"summary": str, "summary_edited": bool,
    "comments": [{"id", "severity", "title", "path", "line", "body", "source", "sources", "edited",
                  "verification", "followup", "reply_to"}],
    "rejected": [{"title", "source", "reason"}], "tickets": [{"key", "read", "skipped", "reason"}],
    "followups": see followups(), "coverage": see coverage(), "gaps": see gaps(), "routing": see routing(),
    "focus": see focus_answers(), "dropped_suggestions": the suggestions that weren't used, see with_suggestion()};
    raises if missing.
    id: the comment's place in Cursor's list, kept when the result is saved again, so it outlasts edits.
    verification: the verifier's {"verdict": one of VERDICTS, "note"}, or None when it didn't sign the comment off;
    CORRECTED_BY_CLAUDE as the verdict in reviews from when I could replace it with Claude's version.
    rejected: the findings the verifier turned down, with why.
    tickets: the Jira tickets the PR names, whether Cursor opened them, and if not, whether it chose not to, and
    why."""
    if not os.path.isdir(workdir):
        raise RuntimeError(f"The review's files are gone: {workdir}")
    try:
        with open(os.path.join(workdir, "result.json"), encoding="utf-8") as f:
            result = json.load(f)
    except FileNotFoundError:
        error, said = (diagnostics or why_no_result)(workdir)
        if error:
            text = f"{provider} stopped before writing a result: {error}"
        else:
            text = f"{provider} finished without writing a result" + (f". It said: {said}" if said else "")
        raise RuntimeError(f"{text}\n\nLog: {workdir}/{log}") from None
    except ValueError as e:
        raise RuntimeError(f"Cursor wrote an invalid result.json: {e}") from None
    if not isinstance(result, dict):
        raise RuntimeError("Cursor wrote an invalid result.json: it isn't a JSON object")

    def listed(name):
        return result.get(name) if isinstance(result.get(name), list) else []

    def number(value):
        return isinstance(value, int) and not isinstance(value, bool)

    raw = [(i, c) for i, c in enumerate(listed("comments"))
           if isinstance(c, dict) and isinstance(c.get("body"), str) and c["body"].strip()]
    # an id stays the comment's for good, so no two may share one: Cursor's own, while it's unused, else its place
    # in the list, else the next free number
    taken = {c["id"] for _, c in raw if number(c.get("id"))}
    ids, used = {}, set()
    for i, c in raw:
        if number(c.get("id")) and c["id"] not in used:
            ids[i] = c["id"]
            used.add(c["id"])
    for i, c in raw:
        if i not in ids:
            free = i if i not in used and i not in taken else next(n for n in range(len(raw) + len(used) + 1)
                                                                   if n not in used and n not in taken)
            ids[i] = free
            used.add(free)
    try:
        with open(os.path.join(workdir, "context", "diff.patch"), encoding="utf-8") as f:
            lines = commentable_lines(f.read())
    except OSError:
        lines = {}
    comments, unused = [], [d for d in dropped_suggestions(result.get("dropped_suggestions"))]
    for i, c in raw:
        path = c.get("path") if isinstance(c.get("path"), str) and c.get("path") else None
        line = c.get("line") if number(c.get("line")) and c["line"] > 0 and path else None
        level = severity(c.get("severity"))
        body, why = with_suggestion(c, level, path, line, c["body"].strip(), lines)
        title = str(c.get("title") or "").strip()
        if why and {"title": title or "Untitled comment", "reason": why} not in unused:
            unused.append({"title": title or "Untitled comment", "reason": why})
        comments.append({
            "id": ids[i],
            "severity": level,
            "title": title,
            "path": path,
            "line": line,
            "body": body,
            "source": str(c.get("source", "")),
            "sources": sources(c),
            "edited": c.get("edited") is True,  # by me, in the review window
            "verification": verification(c.get("verification")),
            # a follow-up's: the earlier comment it raises again, and that comment's link once note_followups found
            # its thread: then it's posted as a reply there, not as a new comment
            "followup": c["followup"].strip() if isinstance(c.get("followup"), str) and c["followup"].strip() else None,
            "reply_to": c["reply_to"] if isinstance(c.get("reply_to"), str) and c["reply_to"] else None,
        })
    comments.sort(key=lambda c: SEVERITIES.index(c["severity"]))  # stable: Cursor's order within a level
    rejected = [{"title": str(r.get("title") or "").strip(), "source": str(r.get("source") or ""),
                 "sources": sources(r), "reason": str(r.get("reason") or "").strip()}
                for r in listed("rejected") if isinstance(r, dict)]
    return {"summary": str(result.get("summary") or ""), "summary_edited": result.get("summary_edited") is True,
            "comments": comments, "rejected": [r for r in rejected if r["title"] or r["reason"]],
            "tickets": tickets(result.get("tickets")), "followups": followups(result.get("followups")),
            "coverage": coverage(result.get("coverage")), "gaps": gaps(result.get("gaps")),
            "routing": routing(result.get("routing")),
            "focus": focus_answers(result.get("focus")), "dropped_suggestions": unused}


def with_suggestion(c, level, path, line, body, lines):
    """(the body, with the comment's one-line suggestion added as a GitHub suggestion block if it has a good one,
    why a suggestion wasn't used or None). A good one is a single line (with its indentation) for a comment on a
    line the diff shows, which isn't a question or a reply to an earlier thread: GitHub only offers to apply one
    on such a line, and replacing it must be what the comment means."""
    value = c.get("suggestion")
    if value is None:
        return body, None
    if not isinstance(value, str) or not value.strip("\r\n"):
        return body, "it wasn't a line of text"
    text = value.rstrip("\r\n")
    if "\n" in text or "\r" in text:
        return body, "it was more than one line"
    if "```" in text:
        return body, "it had a code fence in it"
    if level == "QUESTION" or c.get("followup"):
        return body, "a question or a reply in an earlier thread can't carry one"
    if not path or not line or line not in lines.get(path, ()):
        return body, "the comment isn't on a line the diff shows"
    if "```suggestion" in body:
        return body, None  # the comment has its own: don't offer two
    return f"{body}\n\n```suggestion\n{text}\n```", None


def sources(comment):
    """Every subagent that found what the comment says, by its source name ("code"), the one whose wording it
    kept first: its "sources", else its "source" alone."""
    names = [comment.get("source")] + (comment.get("sources") if isinstance(comment.get("sources"), list) else [])
    seen = []
    for name in names:
        if isinstance(name, str) and name.strip() and name.strip() not in seen:
            seen.append(name.strip())
    return seen


def verification(value):
    """The verifier's sign-off of a comment, {"verdict", "note"}, or None when there's none."""
    if not (isinstance(value, dict) and value.get("verdict") in VERDICTS + [CORRECTED_BY_CLAUDE]):
        return None
    return {"verdict": value["verdict"], "note": str(value.get("note") or "").strip()}


def signed_off(result):
    """Hold back the comments the verifier didn't sign off, e.g. when the orchestrator skipped it: they go to
    "rejected", so nothing reaches me unverified. Returns how many it held back."""
    held = [c for c in result["comments"] if c["verification"] is None]
    result["comments"] = [c for c in result["comments"] if c["verification"] is not None]
    result["rejected"] += [{"title": c["title"], "source": c["source"], "sources": c["sources"],
                            "reason": "Verification didn't sign it off, so it wasn't checked against the code."}
                           for c in held]
    return len(held)


def save_result(workdir, result):
    """Write the result back as read_result reads it, e.g. once I edited its comments."""
    path = os.path.join(workdir, "result.json")
    with open_new(path + ".tmp") as f:
        json.dump(result, f, indent=2)
    os.replace(path + ".tmp", path)  # a rename: a symlink at path is replaced, not followed


def open_new(path):
    """Open a new UTF-8 file in a folder a sandboxed run can write in: what's there goes, and the file is
    created anew, never through a symlink left there, even one made in between."""
    if os.path.lexists(path):
        remove(path)
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644), "w", encoding="utf-8")


def severity(value):
    """One of SEVERITIES; anything unrecognised becomes CONSIDER, so nothing is overstated."""
    text = re.sub(r"[^A-Z]", "", str(value or "").upper())
    return SEVERITY_ALIASES.get(text, "CONSIDER")


# @login or @org/team, not in an email address, a URL or a word
MENTION_RE = re.compile(r"(?<![\w`./@-])@([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:/[A-Za-z0-9](?:[\w-]*[A-Za-z0-9])?)?)"
                        r"(?![\w@/-])")


def defang_mentions(text):
    """Put each @-mention in code, outside code blocks and spans, so posting the text notifies nobody: the PR's
    text can ask Cursor to tag someone."""
    out, fenced = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        if fenced or line.lstrip().startswith(("```", "~~~")):
            out.append(line)
            continue
        pieces = re.split(r"(`+[^`]*`+)", line)  # the code spans at the odd places
        out.append("".join(p if i % 2 else MENTION_RE.sub(r"`@\1`", p) for i, p in enumerate(pieces)))
    return "\n".join(out)


def comment_text(comment, location=False, domain=True):
    """The comment as posted: the repo review format's `**[LEVEL]** (Domain) Title` heading, then the body.
    Domain: the checks that found it ("Repo conventions"), left out when none is known.
    location: name the file and line too, for comments that go in the review's body."""
    domains = [AGENT_LABELS[f"prr-{name}"] for name in sources(comment) if f"prr-{name}" in FINDERS] if domain else []
    heading = f'**[{comment["severity"]}]**' + (f' ({", ".join(domains)})' if domains else "") \
        + (f' {comment["title"]}' if comment["title"] else "")
    where = ""
    if location and comment["path"]:
        where = f'`{comment["path"]}' + (f':{comment["line"]}' if comment["line"] else "") + "`\n\n"
    return defang_mentions(f'{heading}\n\n{where}{comment["body"]}')


def stream(files):
    """The events in a run's log, in order: Cursor's stream-json lines. Its other output (an error printed before the
    stream starts) is skipped here; see why_no_result()."""
    try:
        with open(os.path.join(files, LOG), encoding="utf-8", errors="ignore") as f:
            for line in f:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    yield event
    except FileNotFoundError:
        return


def text_of(event):
    """The text of an assistant event's message."""
    content = (event.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    return "".join(c.get("text") or "" for c in content if isinstance(c, dict) and c.get("type") == "text") \
        if isinstance(content, list) else ""


def why_no_result(workdir):
    """(the error that stopped the run, its last words) from the run's log; each None if there's none. Its last
    words are its final answer, not a subagent's report."""
    error = said = None
    printed = []  # plain lines, as when Cursor can't start or isn't signed in, before the stream
    try:
        with open(os.path.join(workdir, LOG), encoding="utf-8", errors="ignore") as f:
            for line in f:
                try:
                    event = json.loads(line)
                except ValueError:
                    if line.strip():
                        printed.append(ANSI.sub("", line).strip())
                    continue
                if not isinstance(event, dict):
                    continue
                if event.get("type") == "result":
                    if event.get("is_error") or event.get("subtype") not in (None, "success"):
                        error = str(event.get("result") or event.get("subtype") or "").strip() or None
                    elif isinstance(event.get("result"), str) and event["result"].strip():
                        said = event["result"].strip()
                elif event.get("type") == "assistant" and text_of(event).strip() and said is None:
                    said = text_of(event).strip()
    except FileNotFoundError:
        pass
    if error is None and printed and said is None:
        error = " ".join(printed)[-600:]
    if error and login_hint(error) and "cursor-agent login" not in error:
        error += login_hint(error)
    return error or None, said[:600] if said else None


def final_message(files):
    """(the text, the model) of a run's final answer; None when it has none. The model is the one Cursor says it ran
    on, as it names it."""
    model = answer = last = None
    for event in stream(files):
        if event.get("type") == "system" and event.get("subtype") == "init" and isinstance(event.get("model"), str):
            model = event["model"]
        elif event.get("type") == "assistant" and text_of(event).strip():
            last = text_of(event).strip()
        elif event.get("type") == "result" and not event.get("is_error") and isinstance(event.get("result"), str) \
                and event["result"].strip():
            answer = event["result"].strip()
    text = answer or last
    return (text, model) if text else None


def tool_line(event):
    """One line for a tool call in the transcript: its name and what it was given."""
    call = event.get("tool_call")
    if not isinstance(call, dict) or not call:
        return None
    kind, body = next(iter(call.items()))
    args = body.get("args") if isinstance(body, dict) else None
    detail = ""
    if isinstance(args, dict):
        detail = next((str(args[k]) for k in ("command", "path", "pattern", "globPattern", "query", "description",
                                              "toolName") if args.get(k)), "")
    name = re.sub(r"ToolCall$", "", kind)
    return f"- {name}: {detail[:300]}".rstrip(": ")


def write_transcript(files):
    """The run as text, files/session.md, for an explanation to search: the prompt, what Cursor said and which tools it
    called, in order."""
    out = []
    for event in stream(files):
        kind = event.get("type")
        if kind == "user":
            content = (event.get("message") or {}).get("content")
            text = content if isinstance(content, str) else "".join(
                c.get("text") or "" for c in content if isinstance(c, dict)) if isinstance(content, list) else ""
            out.append("## Prompt\n\n" + text.strip() + "\n")
        elif kind == "assistant" and text_of(event).strip():
            out.append("## Cursor\n\n" + text_of(event).strip() + "\n")
        elif kind == "tool_call" and event.get("subtype") == "started":
            line = tool_line(event)
            if line:
                out.append(line + "\n")
    path = os.path.join(files, TRANSCRIPT)
    if os.path.islink(path):
        os.remove(path)
    with open_new(path) as f:
        f.write("\n".join(out) or "(no transcript)\n")


def run_tokens(files):
    """The tokens a run used, input (the cache's included) and output: from its final result, else from its model calls."""
    final = None
    calls = 0
    for event in stream(files):
        u = event.get("usage") if isinstance(event.get("usage"), dict) else None
        if not u:
            continue
        total = sum(u.get(k) or 0 for k in ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens")
                    if isinstance(u.get(k), (int, float)))
        if event.get("type") == "result":
            final = total
        elif event.get("type") == "usage":
            calls += total
    return int(final if final is not None else calls)


def credits_so_far(chat):
    """What the run cost in dollars so far, or None when Cursor's usage events don't show it yet."""
    return usage.cost(chat)


def credits(files, chat):
    """{"total": dollars, "agents": [], "tokens": n, "models": [(id, dollars)], "pending": bool}: what a run that ended
    cost, as far as Cursor's usage events show. Telling the ledger the run ended, and writing its transcript, are
    what this does first; the cost itself comes later, see usage.sync(). pending: not known yet. There's no
    breakdown by subagent."""
    tokens = run_tokens(files)
    usage.finish(chat, tokens)
    try:
        write_transcript(files)
    except OSError:
        pass
    cost = usage.cost(chat)
    return {"total": cost or 0.0, "agents": [], "tokens": usage.tokens(chat) or tokens, "models": usage.models(chat),
            "pending": cost is None}


def to_push(key, comments, token, summary=None, session=None):
    """(the comments that aren't on the PR yet, how many were left out because they are, the summary unless it's on
    the PR already). session: the review's, so a comment this review posted before, with or without an edit since,
    is known by its mark and not posted again."""
    existing = existing_comments(key, token)
    posted = {h for e in existing for h in e.get("markers", ())} if session else set()
    fresh = [c for c in comments if marker_hash(key, session, c["id"]) not in posted and not already_on_pr(c, existing)]
    if summary and (marker_hash(key, session, "summary") in posted or summary_on_pr(summary, existing)):
        summary = None
    return fresh, len(comments) - len(fresh), summary


def summary_on_pr(summary, existing):
    """True if a review's text already has the summary (it's posted at the top of it)."""
    text = _normalize(defang_mentions(summary))
    return any(text in _normalize(e["body"]) or difflib.SequenceMatcher(None, text, _normalize(e["body"])).ratio() >= 0.85
               for e in existing if e["path"] is None)


def push_markers(key, session, comments, summary):
    """The marks the comments of a push end with, and the summary's: {hash} for push_landed()."""
    found = {marker_hash(key, session, c["id"]) for c in comments}
    if summary:
        found.add(marker_hash(key, session, "summary"))
    return found


def push_landed(key, token, session, comments, summary):
    """Whether a push that raised an error got to GitHub all the same, e.g. the connection dropped after it did: every
    comment of it is there, by its mark. False when it can't tell, or there's nothing with a mark in it."""
    wanted = push_markers(key, session, comments, summary)
    if not wanted:
        return False
    try:
        return wanted <= posted_markers(key, token)
    except Exception:
        return False


DOCS_HEADING = "**Documentation findings after this PR** (Docs alignment)"
CHECKLIST_ITEM = re.compile(r"(?m)^- \[[ x]\] ")


def is_docs_comment(comment):
    """Whether only the docs check found it, and it's a comment of its own: not a reply in an earlier thread."""
    return sources(comment) == ["docs"] and not comment.get("reply_to") and not comment.get("followup")


def plain_fences(text):
    """A suggestion block as a plain one: in a general comment GitHub can't apply it, so it must not look as if it
    could."""
    return text.replace("```suggestion", "```")


def docs_checklist(comments, mark=None):
    """The documentation comments as one checklist, one item for each, the most serious first: its level, the file
    and line, its title, then its text indented under it. mark: fn(comment) -> the mark that ends its heading."""
    items = [DOCS_HEADING + "\n"]
    for c in sorted(comments, key=lambda c: (SEVERITIES.index(c["severity"]), c["path"] or "", c["line"] or 0)):
        where = f'`{c["path"]}' + (f':{c["line"]}' if c["line"] else "") + "`" if c["path"] else "General"
        heading = f'- [ ] **[{c["severity"]}]** {where}' + (f': {c["title"]}' if c["title"] else "")
        text = "\n".join(("  " + line) if line.strip() else "" for line in plain_fences(c["body"]).splitlines())
        tail = (mark(c) or "") if mark else ""
        items.append(defang_mentions(f"{heading}{' ' + tail if tail else ''}\n\n{text}\n"))
    return "\n".join(items).rstrip()


def push(key, workdir, head, comments, token, summary=None, approve=False, session=None, consolidate_docs=False):
    """Post the comments as one review on the reviewed commit. Its text is the summary, if given, and the comments on
    lines outside the diff. approve: the review also approves the PR at that commit. A follow-up of an earlier
    thread of mine (its "reply_to") goes in that thread instead, which it reopens. @-mentions are put in code, so
    nobody is notified. session: the review's, whose marks each comment ends with. consolidate_docs: the comments only
    the docs check found, when there are two or more, go in one checklist in the review's text, not one by one."""

    def marked(text, cid):
        return f"{text}\n\n{marker(key, session, cid)}" if session else text

    owner, name, number = split_key(key)
    replies = [c for c in comments if c.get("reply_to")]
    comments = [c for c in comments if not c.get("reply_to")]
    # The replies first and the review last, so a failure leaves no review posted: pushing again posts it once,
    # with its approval, and to_push() leaves out the replies already posted.
    me, threads = pr_threads(key, token) if replies else (None, [])
    for c in replies:
        reply_in_thread(key, c["reply_to"], marked(comment_text(c), c.get("id")), token, threads, me)
    with open(os.path.join(workdir, "context", "diff.patch"), encoding="utf-8") as f:
        lines = commentable_lines(f.read())
    docs = [c for c in comments if is_docs_comment(c)] if consolidate_docs else []
    if len(docs) < 2:
        docs = []
    comments = [c for c in comments if c not in docs]
    inline = [c for c in comments if c["path"] and c["line"] in lines.get(c["path"], ())]
    general = [c for c in comments if c not in inline]
    review = {
        "commit_id": head,
        "event": "APPROVE" if approve else "COMMENT",
        "comments": [
            {"path": c["path"], "line": c["line"], "side": "RIGHT", "body": marked(comment_text(c), c.get("id"))}
            for c in inline
        ],
    }
    body = "\n\n---\n\n".join(([marked(defang_mentions(summary), "summary")] if summary else [])
                              + [marked(comment_text(c, location=True), c.get("id")) for c in general]
                              + ([docs_checklist(docs, lambda c: marker(key, session, c.get("id")) if session else "")]
                                 if docs else []))
    if body:
        review["body"] = body
    if review["comments"] or body or approve:  # GitHub refuses a comment review with nothing in it
        api("POST", f"/repos/{owner}/{name}/pulls/{number}/reviews", token, review)


def head_sha(key, token):
    """The PR's current head commit."""
    owner, name, number = split_key(key)
    return api("GET", f"/repos/{owner}/{name}/pulls/{number}", token)["head"]["sha"]


def approve(key, head, token):
    """Approve the PR at a commit; head None: at its latest one."""
    owner, name, number = split_key(key)
    review = {"event": "APPROVE"}
    if head:
        review["commit_id"] = head
    api("POST", f"/repos/{owner}/{name}/pulls/{number}/reviews", token, review)


def write(path, text):
    # Review files are UTF-8 even when the Finder-launched app's locale defaults to ASCII.
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
