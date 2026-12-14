"""The Copilot CLI adapter; PR preparation and result handling are shared with Cursor."""
import json
from functools import lru_cache
import os
import platform
import re
import select
import shutil
import subprocess
import tempfile
import time
import uuid
from urllib.parse import urlsplit

import agent_models as agent_files
from cursor_review import (
    AGENT_LABELS, ANSI, ATLASSIAN_READ_TOOLS, ATLASSIAN_WRITE_TOOLS, TOOL_DIR, git_env, inside, open_new, remove,
    remove_planted, review_prompt, start_recheck as _start_recheck, unread_tickets,
)

COPILOT_DIR = os.path.join(TOOL_DIR, "copilot")  # .github/agents/*.agent.md (loaded with --add-dir) and the prompt
AGENTS_DIR = os.path.join(COPILOT_DIR, ".github", "agents")
AGENT_SUFFIX = ".agent.md"
PROMPT_PATH = os.path.join(COPILOT_DIR, "review-prompt.md")
RECHECK_PROMPT_PATH = os.path.join(COPILOT_DIR, "recheck-prompt.md")
EXPLAIN_PROMPT_PATH = os.path.join(COPILOT_DIR, "explain-prompt.md")
LOG = "copilot.log"
SESSION_STATE = os.path.expanduser("~/.copilot/session-state")
APP_HOME = os.path.expanduser("~/Library/Application Support/menubar-pr-reviewer/copilot-cli")
COPILOT_SETTINGS = os.path.expanduser("~/.copilot/settings.json")
MCP_CONFIG = os.path.expanduser("~/.copilot/mcp-config.json")
NANO_AIU = 1e9  # per AI credit
ALLOWED_SHELL = [
    "git diff", "git log", "git show", "git blame", "git status",
    "cd", "pwd", "ls", "cat", "head", "tail", "wc", "grep", "diff",
]
EFFORTS = ["none", "minimal", "low", "medium", "high", "xhigh", "max"]  # --reasoning-effort
CONTEXTS = ["default", "long_context"]  # --context: the context window tier
# a backstop: deny rules win over allow rules
DENIED_TOOLS = ["shell(gh)", "shell(git push)", "shell(git fetch)", "shell(curl)", "shell(wget)", "url"]
# The Jira tickets a PR names are read with the Atlassian MCP server from ~/.copilot/mcp-config.json, signed in as
# me: its read tools (the same as for Cursor) are allowed, the ones that write are denied by name, as a backstop. The other MCP servers
# there are turned off for reviews.
ATLASSIAN_ALIAS = "atlassian"  # Copilot permission rules do not accept spaces in server names.


def _write_config(name, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=APP_HOME, delete=False) as f:
        try:
            json.dump(data, f)
            f.flush()
            os.replace(f.name, os.path.join(APP_HOME, name))
        finally:
            if os.path.exists(f.name):
                os.unlink(f.name)


def _cli_env():
    names = ("HOME", "PATH", "TMPDIR", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE")
    return git_env({**{k: os.environ[k] for k in names if k in os.environ},
                    "COPILOT_HOME": APP_HOME, "COPILOT_PLUGIN_DIR_ONLY": "true"})


def _configure_sandbox(atlassian_host=None):
    os.makedirs(APP_HOME, mode=0o700, exist_ok=True)
    # Copilot shares this policy with remote MCP. Keep outbound off unless we can pin it to Atlassian.
    network = {"allowOutbound": bool(atlassian_host), "allowLocalNetwork": False}
    if atlassian_host:
        network["allowedHosts"] = list(dict.fromkeys((atlassian_host, "auth.atlassian.com")))
    policy = {
        "enabled": True, "allowBypass": False, "allowDevToolAccess": False,
        "auth": {"git": False, "gh": False},
        "userPolicy": {"network": network, "seatbelt": {"keychainAccess": False}},
    }
    settings = {"sandbox": policy, "disableAllHooks": True}
    if model := default_model():
        settings["model"] = model
    _write_config("settings.json", settings)


def find_copilot():
    return shutil.which("copilot") or shutil.which(
        "copilot", path=os.pathsep.join((os.path.expanduser("~/.local/bin"), "/opt/homebrew/bin", "/usr/local/bin")))


@lru_cache(maxsize=4)
def _check_version(cli, mtime):
    try:
        out = subprocess.run([cli, "--no-auto-update", "--version"], capture_output=True, text=True, timeout=10,
                             check=True)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"Couldn't check the Copilot CLI version: {error}") from error
    found = re.search(r"GitHub Copilot CLI (\d+)\.(\d+)\.(\d+)", out.stdout)
    if not found or tuple(map(int, found.groups())) < (1, 0, 122):
        raise RuntimeError("Copilot CLI 1.0.122 or later is required for sandboxed reviews.")


def parse_models(help_text):
    """The model ids listed under `model` in `copilot help config`."""
    lines = help_text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip().startswith("`model`:")), None)
    models = []
    for line in lines[start + 1:] if start is not None else []:
        match = re.fullmatch(r'\s*- "([^"]+)"\s*', line)
        if not match:
            break
        models.append(match.group(1))
    return models


def models():
    """The models Copilot CLI offers me, as its /model picker lists them: the ones my license and my organization's
    policies allow. Fall back to the CLI's built-in catalog when ACP cannot supply a list."""
    if not find_copilot():
        raise RuntimeError("Copilot CLI not found; install it with `brew install copilot-cli`")
    found = available_models() or known_models()
    if not found:
        raise RuntimeError("Couldn't list Copilot models. Check that Copilot CLI is installed and signed in for PR Reviewer.")
    return found


def known_models():
    """Every model Copilot CLI knows, available to me or not, from `copilot help config`; [] if it can't tell."""
    copilot = find_copilot()
    if not copilot:
        return []
    try:
        out = subprocess.run([copilot, "--no-auto-update", "help", "config"], capture_output=True,
                             encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=20, check=True)
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_models(out.stdout)


def available_models(timeout=30):
    """The models I can use, without "auto", or [] if it can't tell: from a session Copilot CLI opens over ACP
    (`copilot --acp`), which lists them. No prompt goes to it, so it costs nothing. It runs in an empty folder, and
    the empty session it leaves is removed."""
    copilot = find_copilot()
    if not copilot:
        return []
    folder = tempfile.mkdtemp(prefix="prr-models-")
    session = None
    try:
        # unbuffered: a reply read ahead into a buffer would be invisible to select()
        proc = subprocess.Popen([copilot, "--acp", "--disable-builtin-mcps", "--no-auto-update"],
                                cwd=folder, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
                                env=_cli_env())
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
        return []
    try:
        end = time.monotonic() + timeout
        replies = _acp_requests(proc, end, [
            ("initialize", {"protocolVersion": 1, "clientCapabilities": {}}),
            ("session/new", {"cwd": folder, "mcpServers": []}),
        ])
        result = (replies[-1] or {}).get("result") if len(replies) == 2 else None
        if not isinstance(result, dict):
            return []
        session = result.get("sessionId")
        return parse_acp_models(result)
    except (OSError, ValueError):
        return []
    finally:
        proc.kill()
        proc.wait()
        shutil.rmtree(folder, ignore_errors=True)
        remove_empty_session(session)


def _acp_requests(proc, end, requests):
    """Send JSON-RPC requests to an ACP agent one by one; returns each one's reply, until one has none by end."""
    replies = []
    pending = bytearray()
    for i, (method, params) in enumerate(requests, start=1):
        proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n").encode())
        proc.stdin.flush()
        reply = None
        while reply is None:
            remaining = end - time.monotonic()
            if remaining <= 0:
                return replies
            newline = pending.find(b"\n")
            if newline < 0:
                # A readable pipe may have only part of a JSON line. readline() would block past our deadline.
                ready, _, _ = select.select([proc.stdout], [], [], remaining)
                if not ready or not (chunk := os.read(proc.stdout.fileno(), 65536)):
                    return replies
                pending.extend(chunk)
                continue
            line = pending[:newline]
            del pending[:newline + 1]
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict) and message.get("id") == i and ("result" in message or "error" in message):
                reply = message
        replies.append(reply)
    return replies


def parse_acp_models(result):
    """The model ids an ACP session/new result lists as available, in its order, without "auto" and without the
    ones whose Copilot enablement says they're off."""
    listed = ((result.get("models") or {}) if isinstance(result.get("models"), dict) else {}).get("availableModels")
    found = []
    for m in listed if isinstance(listed, list) else []:
        if not isinstance(m, dict) or not isinstance(m.get("modelId"), str):
            continue
        meta = m.get("_meta") if isinstance(m.get("_meta"), dict) else {}
        if m["modelId"] != "auto" and meta.get("copilotEnablement", "enabled") == "enabled" \
                and m["modelId"] not in found:
            found.append(m["modelId"])
    return found


def remove_empty_session(session):
    """Remove the folder an ACP session left in Copilot's session state, if nothing happened in it."""
    if not isinstance(session, str) or not re.fullmatch(r"[0-9a-f-]{8,}", session):
        return
    folder = os.path.join(APP_HOME, "session-state", session)
    if os.path.isdir(folder) and not os.path.islink(folder) and not os.path.exists(os.path.join(folder, "events.jsonl")):
        shutil.rmtree(folder, ignore_errors=True)


def default_model():
    """The model Copilot uses without --model: the one set in Copilot CLI, or None."""
    try:
        with open(COPILOT_SETTINGS) as f:
            model = json.load(f).get("model")
    except (OSError, ValueError, AttributeError):
        return None
    return model if isinstance(model, str) and model else None


def new_session():
    return str(uuid.uuid4())


def start(key, workdir, session_id, base, model=None, effort=None, context=None, agents=None, max_ai_credits=None,
          shards=1, agent_models=None, focus=False):
    """Start Copilot in the background; returns the Popen. It outlives the app, so a restart can pick it up.
    model, effort, context: None for Copilot's own setting. The subagents inherit them. agents, shards, focus: as review_prompt()."""
    return launch(review_prompt(key, base, agents, prompt_path=PROMPT_PATH, shards=shards, focus=focus), workdir, workdir, session_id,
                  os.path.join(workdir, "result.json"), model, effort, context, max_ai_credits, name=f"Review {key}",
                  agent_models=agent_models)


def start_recheck(key, workdir, cid, session_id, comment, concerns, **options):
    return _start_recheck(key, workdir, cid, session_id, comment, concerns,
                          runner=launch, prompt_path=RECHECK_PROMPT_PATH, **options)


def launch(prompt, workdir, files, session_id, output, model=None, effort=None, context=None,
           max_ai_credits=None, agents=True, name="PR Reviewer", agent_models=None):
    """Run Copilot headless on a prompt, in the review folder, locked down as reviews are. files: the folder for its
    log (copilot.log), usage.json and transcript (session.md), and its own copy of the agents. output: the one file
    it may write, None for none: its answer is its last message, see final_message(). agents: whether it gets the
    subagents."""
    copilot = find_copilot()
    if not copilot:
        raise RuntimeError("Copilot CLI not found; install it with `brew install copilot-cli`")
    if platform.system() == "Darwin" and tuple(int(n) for n in platform.mac_ver()[0].split(".")[:1]) < (15,):
        raise RuntimeError("Copilot's command sandbox requires macOS 15 or later. Choose Cursor on this Mac.")
    _check_version(copilot, os.stat(copilot).st_mtime_ns)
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
    for written in ("copilot", "copilot.log", "usage.json", "session.md"):  # here by the app or by Copilot
        if os.path.islink(os.path.join(files, written)):
            os.remove(os.path.join(files, written))
    # The sandbox can write in the folders it's given: each run gets a copy of the agents, so nothing a run writes
    # reaches the next one, and the app reads its prompts from the original.
    copy = os.path.join(files, "copilot")
    remove(copy)
    if agents:
        shutil.copytree(COPILOT_DIR, copy, ignore=shutil.ignore_patterns("__pycache__"))
        if agent_models:  # a check on a model of its own: in this run's copy only
            agent_files.apply(os.path.join(copy, ".github", "agents"), agent_models, AGENT_SUFFIX)
    remove_planted(workdir)
    cmd = [
        copilot, "-p", prompt,
        "--no-ask-user", "--disable-builtin-mcps", "--sandbox", "--disallow-temp-dir", "--no-auto-update",
        "--no-custom-instructions", "--disable-mcp-server", "github-mcp-server", "--disable-mcp-server", "githubiq",
        *(["--add-dir", copy] if agents else []),
        "--session-id", session_id, "--name", name,
        "--output-format", "json",
        "--usage-output-file", os.path.join(files, "usage.json"),
        "--share", os.path.join(files, "session.md"),
        f"--allow-tool=write({output})" if output else "--deny-tool=write",
    ]
    cmd += [f"--allow-tool=shell({command})" for command in ALLOWED_SHELL]
    cmd += [f"--deny-tool={tool}" for tool in DENIED_TOOLS]
    servers = mcp_servers()
    source = atlassian_server(servers=servers)
    connector = {}
    host = None
    if source:
        remote = servers[source]
        verified = {k: remote[k] for k in ("type", "url", "headers") if k in remote}
        allowed = remote.get("tools", ["*"])
        verified["tools"] = [tool for tool in ATLASSIAN_READ_TOOLS if "*" in allowed or tool in allowed] \
            if isinstance(allowed, list) else []
        if verified["tools"]:
            host = _atlassian_host(remote)
            connector[ATLASSIAN_ALIAS] = verified
            cmd += [f"--allow-tool={ATLASSIAN_ALIAS}({tool})" for tool in verified["tools"]]
            cmd += [f"--deny-tool={ATLASSIAN_ALIAS}({tool})" for tool in ATLASSIAN_WRITE_TOOLS]
    _configure_sandbox(host)
    _write_config("mcp-config.json", {"mcpServers": connector})
    if model:
        cmd += ["--model", model]
    if effort:
        cmd += ["--reasoning-effort", effort]
    if context:
        cmd += ["--context", context]
    if max_ai_credits:
        cmd += ["--max-ai-credits", str(max_ai_credits)]
    # The review folder is the working directory: the sandbox can read and write there, and in the agents' copy. It
    # isn't the checkout, so Copilot doesn't load the PR's own instructions, agents or hooks. Copilot gets its own
    # copy of the log file.
    with open_new(os.path.join(files, "copilot.log")) as log:
        return subprocess.Popen(cmd, cwd=workdir, env=_cli_env(), stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, start_new_session=True)


def mcp_servers(path=None):
    """{name: server} of the MCP servers in Copilot's config; {} when it can't be read."""
    try:
        with open(path or MCP_CONFIG) as f:
            servers = json.load(f).get("mcpServers")
    except (OSError, ValueError, AttributeError):
        return {}
    return servers if isinstance(servers, dict) else {}


def _atlassian_host(server):
    if not isinstance(server, dict) or server.get("type", "http") not in ("http", "sse"):
        return None
    url = server.get("url")
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if parsed.scheme == "https" and parsed.username is None and parsed.port in (None, 443) \
                and host and re.fullmatch(r"(?:[a-z0-9-]+\.)*atlassian\.com", host):
            return host
    except ValueError:
        return None
    return None


def atlassian_server(path=None, *, servers=None):
    """The name of the Atlassian MCP server in Copilot's config, or None when there's none."""
    return next((name for name, server in (mcp_servers(path) if servers is None else servers).items()
                 if _atlassian_host(server)), None)


def mcp_status(workdir, server):
    """The MCP server's last status in the run's log ("connected", "needs-auth", "failed", ...), None if it isn't
    there."""
    status = None
    try:
        with open(os.path.join(workdir, "copilot.log"), errors="ignore") as f:
            for line in f:
                if server not in line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue
                data = event.get("data") if isinstance(event.get("data"), dict) else {}
                if event.get("type") == "session.mcp_server_status_changed" and data.get("serverName") == server:
                    status = data.get("status")
    except FileNotFoundError:
        pass
    return status


SIGN_IN = "Atlassian needs you to sign in again"


def note_access(workdir, result, server=None):
    """Put the reason I can fix in place of Copilot's for each ticket it couldn't open: Atlassian wanted a sign-in,
    didn't connect, or isn't set up. Returns whether it changed anything."""
    unread = unread_tickets(result)
    if not unread:
        return False
    source = server or atlassian_server()
    server = ATLASSIAN_ALIAS if source else None
    status = mcp_status(workdir, server) if server else None
    if not server:
        reason = "no Atlassian MCP server is set up in Copilot"
    elif status in ("needs-auth", "requires-auth"):
        reason = SIGN_IN
    elif status not in (None, "connected"):
        reason = f"Copilot's Atlassian MCP server didn't connect ({status})"
    else:
        return False
    for ticket in unread:
        ticket["reason"] = reason
    return True

STARTUP_ERROR = re.compile(r"^(?:error:|invalid --[\w-]+|(?:unrecognized|unknown) option)", re.I)


def why_no_result(workdir):
    """(the error that stopped the session, the orchestrator's last words) from the run's JSONL output; each None if
    there's none. A subagent's words aren't the orchestrator's: they're its report, e.g. its findings."""
    error = said = None
    printed = []
    try:
        with open(os.path.join(workdir, "copilot.log"), errors="ignore") as f:
            for line in f:
                try:
                    event = json.loads(line)
                except ValueError:
                    text = ANSI.sub("", line).strip()
                    if len(printed) < 3 and STARTUP_ERROR.match(text):
                        printed.append(re.sub(r"^error:\s*", "", text, flags=re.I)[:400])
                    continue
                if not isinstance(event, dict):
                    continue
                data = event.get("data") if isinstance(event.get("data"), dict) else {}
                if event.get("type") == "session.error" and isinstance(data.get("message"), str):
                    error = data["message"].strip()
                    if data.get("errorCode") == "ai_credit_soft_cap_exhausted":
                        error += ' The cap per review is "copilot_max_ai_credits" in the config.'
                elif event.get("type") == "assistant.message" and isinstance(data.get("content"), str) and not (
                        data.get("parentToolCallId") or event.get("agentId")):
                    said = data["content"].strip()
    except FileNotFoundError:
        pass
    return error or ": ".join(printed) or None, said[:600] if said else None


def final_message(files):
    """(the text, the model) of Copilot's last message in a run's log, the orchestrator's, not a subagent's report;
    None when it has none. A message that also calls tools is one on the way, not the answer."""
    found = None
    try:
        with open(os.path.join(files, "copilot.log"), errors="ignore") as f:
            for line in f:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict) or event.get("type") != "assistant.message" or event.get("agentId"):
                    continue
                data = event.get("data") if isinstance(event.get("data"), dict) else {}
                content = data.get("content")
                if data.get("parentToolCallId") or data.get("toolRequests") or not isinstance(content, str):
                    continue
                if content.strip():
                    found = (content.strip(), data.get("model") if isinstance(data.get("model"), str) else None)
    except FileNotFoundError:
        pass
    return found


def _events(session_id):
    if not session_id or not re.fullmatch(r"[0-9a-f-]{8,}", session_id):
        return
    for root in (os.path.join(APP_HOME, "session-state"), SESSION_STATE):
        path = os.path.join(root, session_id, "events.jsonl")
        try:
            with open(path, errors="ignore") as f:
                for line in f:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(event, dict):
                        yield event
                return
        except FileNotFoundError:
            continue


def credits_so_far(session_id):
    """AI credits used by a running session, from its latest usage checkpoint; None before the first one."""
    total = None
    for e in _events(session_id):
        data = e.get("data")
        if e.get("type") == "session.usage_checkpoint" and isinstance(data, dict) \
                and isinstance(data.get("totalNanoAiu"), (int, float)):
            total = data["totalNanoAiu"]
    return None if total is None else total / NANO_AIU


def credits(workdir, session_id):
    """{"total": AI credits, "agents": [(label, AI credits)], "tokens": n, "models": [(id, AI credits)]}: the
    orchestrator and each subagent, and each model, the most credits first, from the session's final metrics. Without them (e.g. a stopped review) only the total is known."""
    summary = None
    for e in _events(session_id):
        if e.get("type") == "session.shutdown":
            summary = e.get("data") or {}
    if summary is None:
        try:
            with open(os.path.join(workdir, "usage.json")) as f:
                summary = json.load(f)
        except (FileNotFoundError, ValueError):
            summary = {}
    total = summary.get("totalNanoAiu")
    if total is None:
        so_far = credits_so_far(session_id)
        return {"total": so_far or 0.0, "agents": [], "tokens": 0, "models": []}
    model_metrics = summary.get("modelMetrics") or {}
    if not model_metrics:  # add up the agents' instead
        for metrics in (summary.get("agentMetrics") or {}).values():
            for model, m in (metrics.get("modelMetrics") or {}).items():
                total_m = model_metrics.setdefault(model, {"usage": {}, "totalNanoAiu": 0})
                total_m["totalNanoAiu"] += m.get("totalNanoAiu") or 0
                for k, v in (m.get("usage") or {}).items():
                    total_m["usage"][k] = total_m["usage"].get(k, 0) + (v or 0)
    tokens = sum((m.get("usage") or {}).get("inputTokens", 0) + (m.get("usage") or {}).get("outputTokens", 0)
                 for m in model_metrics.values())
    per_agent = {}
    for agent_id, metrics in (summary.get("agentMetrics") or {}).items():
        name = "main" if agent_id == "main" else metrics.get("agentName") or agent_id
        per_agent[name] = per_agent.get(name, 0) + (metrics.get("totalNanoAiu") or 0)
    order = list(AGENT_LABELS)
    agents = sorted(per_agent.items(), key=lambda item: order.index(item[0]) if item[0] in order else len(order))
    return {
        "total": total / NANO_AIU,
        "agents": [(AGENT_LABELS.get(name, name), nano / NANO_AIU) for name, nano in agents],
        "tokens": tokens,  # input (cached included) and output, every agent
        "models": sorted(((model, (m.get("totalNanoAiu") or 0) / NANO_AIU) for model, m in model_metrics.items()),
                         key=lambda item: -item[1]),
    }
