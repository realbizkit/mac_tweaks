"""What the Cursor runs cost, from the Admin API's usage events.

Cursor CLI says how many tokens a run used, not what it cost. The cost comes from the team's Admin API
(`POST /teams/filtered-usage-events`), which lists every model call with `chargedCents` and the `conversationId` of
the chat that made it, and which is hours behind: it's polled once the runs have ended, a few minutes apart. Until
then a run's cost is unknown, which isn't the same as 0.

Each run is a line in a ledger, `usage.json` next to the config, keyed by its chat's id (the "session"):

    {"sessions": {"<id>": {"start": 1.7e9, "end": 1.7e9 or None, "tokens": n, "cents": float or None,
                           "models": {"<model>": cents}, "events": n, "settled": bool}}}

cents is None until an event for the run has shown up. A run is settled once it ended long enough ago that its
events are all there; until then its cost may still grow. Nothing here touches AppKit.
"""
import base64
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request

API = "https://api.cursor.com/teams/filtered-usage-events"
KEYCHAIN_SERVICE, KEYCHAIN_ACCOUNT = "menubar-pr-reviewer", "cursor-admin-api-key"
SETTLE_AFTER = 90 * 60  # seconds after a run ended, when its events are all in the API
SLACK = 60  # seconds around a run in which an event that names no known chat may belong to it
SYNC_EVERY = 5 * 60  # seconds between two polls of the API
PAGE_SIZE = 1000

PATH = None  # the ledger's file; the app sets it next to its config
LOCK = threading.RLock()


# --- The ledger ------------------------------------------------------------------------------------------------

def load(path=None):
    """{"sessions": {...}}; empty when there's no ledger or it can't be read."""
    try:
        with open(path or PATH) as f:
            data = json.load(f)
    except (OSError, ValueError, TypeError):
        data = {}
    sessions = data.get("sessions") if isinstance(data, dict) else None
    return {"sessions": {sid: s for sid, s in sessions.items() if isinstance(s, dict)}
            if isinstance(sessions, dict) else {}}


def save(data, path=None):
    path = path or PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f:
        json.dump(data, f, indent=1)
    os.replace(path + ".tmp", path)


def _update(session, change, path=None):
    """Apply change(entry) to the session's entry, created if there's none."""
    if not session or not (path or PATH):
        return
    with LOCK:
        data = load(path)
        entry = data["sessions"].setdefault(session, {"start": time.time(), "end": None, "tokens": 0, "cents": None,
                                                      "models": {}, "events": 0, "settled": False})
        change(entry)
        save(data, path)


def start(session, at=None, path=None):
    """A run began."""
    _update(session, lambda e: e.update(start=at or time.time(), end=None, settled=False), path)


def finish(session, tokens=0, at=None, path=None):
    """A run ended, having used this many tokens. Telling it twice changes nothing."""
    def change(entry):
        entry["tokens"] = tokens
        if entry.get("end") is None:
            entry["end"] = at or time.time()

    _update(session, change, path)


def entry(session, path=None):
    return load(path)["sessions"].get(session) if session and (path or PATH) else None


def cost(session, path=None):
    """What the run cost in US dollars so far, or None when no event for it has shown up."""
    e = entry(session, path)
    return None if not e or e.get("cents") is None else e["cents"] / 100


def tokens(session, path=None):
    e = entry(session, path)
    return int(e.get("tokens") or 0) if e else 0


def models(session, path=None):
    """[(model, dollars)], the most expensive first."""
    e = entry(session, path)
    return sorted(((m, c / 100) for m, c in ((e or {}).get("models") or {}).items()), key=lambda item: -item[1])


def pending(path=None):
    """The sessions whose cost may still change: not settled, and not still running."""
    return [sid for sid, e in load(path)["sessions"].items() if not e.get("settled") and e.get("end")]


# --- The Admin API ---------------------------------------------------------------------------------------------

def admin_key():
    """The team admin's API key: $CURSOR_ADMIN_API_KEY, else the one in the macOS Keychain; None if there's none."""
    key = os.environ.get("CURSOR_ADMIN_API_KEY", "").strip()
    if key:
        return key
    try:
        out = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT,
                              "-w"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None if out.returncode == 0 else None


def store_admin_key(key):
    """Keep the key in the Keychain. It goes in through the tool's stdin, so it's on no command line."""
    if not re.fullmatch(r"[\w.\-]+", key):
        raise ValueError("That doesn't look like an API key.")
    out = subprocess.run(["security", "-i"], input=f"add-generic-password -U -s {KEYCHAIN_SERVICE} "
                         f"-a {KEYCHAIN_ACCOUNT} -w {key}\n", capture_output=True, text=True, timeout=20)
    if out.returncode:
        raise RuntimeError("The Keychain refused the key: " + (out.stderr or out.stdout).strip()[-200:])


def forget_admin_key():
    subprocess.run(["security", "delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT],
                   capture_output=True, timeout=10)


def request(key, body):
    """The API's JSON reply to one page of the usage events query; raises with why it didn't answer."""
    req = urllib.request.Request(API, method="POST", data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json",
        "Authorization": "Basic " + base64.b64encode(f"{key}:".encode()).decode(),
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise RuntimeError("Cursor refused the admin API key. It needs to be a team admin's key from the "
                               "Cursor dashboard.") from None
        raise RuntimeError(f"Cursor's admin API answered {e.code}.") from None


def fetch_events(key, email, start, end, ask=None):
    """Every usage event of the user between two times (Unix seconds), all pages."""
    ask = ask or request
    events, page = [], 1
    while True:
        reply = ask(key, {"startDate": int(start * 1000), "endDate": int(end * 1000), "email": email,
                          "page": page, "pageSize": PAGE_SIZE}) or {}
        events += [e for e in reply.get("usageEvents") or [] if isinstance(e, dict)]
        if not (reply.get("pagination") or {}).get("hasNextPage"):
            return events
        page += 1


def event_cents(event):
    """What the event was charged, in cents: chargedCents, which includes Cursor's token fee, else the model's
    own cost."""
    for value in (event.get("chargedCents"), (event.get("tokenUsage") or {}).get("totalCents")):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return 0.0


def event_time(event):
    try:
        return int(event.get("timestamp")) / 1000
    except (TypeError, ValueError):
        return None


def attribute(events, sessions, now):
    """{session: {"cents", "models": {model: cents}, "events"}} for the sessions in the ledger: each event goes to
    the run whose chat it names. An event that names none of them (e.g. a subagent's own chat) goes to the one run
    that was going on at that time, if it was only one: with several at once there's no telling, and it's left out."""
    found = {}

    def add(session, event):
        total = found.setdefault(session, {"cents": 0.0, "models": {}, "events": 0})
        cents = event_cents(event)
        total["cents"] += cents
        total["events"] += 1
        model = str(event.get("model") or "unknown")
        total["models"][model] = total["models"].get(model, 0.0) + cents

    for event in events:
        chat = event.get("conversationId")
        if chat in sessions:
            add(chat, event)
            continue
        at = event_time(event)
        if at is None:
            continue
        going = [sid for sid, s in sessions.items()
                 if s.get("start", 0) - SLACK <= at <= (s.get("end") or now) + SLACK]
        if len(going) == 1:
            add(going[0], event)
    return found


def sync(key, email, now=None, fetch=None, path=None):
    """Poll the API for the runs that aren't settled and update their costs. Returns how many it updated; raises
    when the API can't be asked."""
    now = now or time.time()
    fetch = fetch or fetch_events
    with LOCK:
        data = load(path)
    sessions = data["sessions"]
    open_ = {sid: s for sid, s in sessions.items() if not s.get("settled") and s.get("end")}
    if not open_:
        return 0
    events = fetch(key, email, min(s["start"] for s in open_.values()) - SLACK, now)
    found = attribute(events, sessions, now)
    changed = 0
    with LOCK:
        data = load(path)  # the runs that began meanwhile are in it too
        for sid in open_:
            s = data["sessions"].get(sid)
            if s is None:
                continue
            total = found.get(sid)
            if total:
                s.update(cents=round(total["cents"], 4), models={m: round(c, 4) for m, c in total["models"].items()},
                         events=total["events"])
            if now >= (s.get("end") or now) + SETTLE_AFTER:
                s["settled"] = True
                if s.get("cents") is None:
                    s.update(cents=0.0, models={}, events=0)  # nothing was charged
            changed += 1
        save(data, path)
    return changed


def overlay(events, path=None):
    """The history's events with what their runs cost, where the ledger knows: a spending event that names its run
    ("session") gets that run's cost, models and tokens in place of what it was written with."""
    sessions = load(path)["sessions"]
    if not sessions:
        return events
    out = []
    for e in events:
        s = sessions.get(e.get("session")) if e.get("harness", "cursor") == "cursor" and e.get("session") else None
        if s and s.get("cents") is not None:
            e = dict(e, credits=s["cents"] / 100, models=sorted(([m, c / 100] for m, c in (s.get("models") or {}).items()),
                                                                 key=lambda item: -item[1]),
                     tokens=s.get("tokens") or e.get("tokens") or 0)
        elif s:  # its cost isn't known yet
            e = dict(e, pending=True, tokens=e.get("tokens") or s.get("tokens") or 0)
        out.append(e)
    return out


def money(dollars):
    """"$1.23", or "$0.004" for less than a cent."""
    return f"${dollars:.3f}" if 0 < dollars < 0.01 else f"${dollars:,.2f}"
