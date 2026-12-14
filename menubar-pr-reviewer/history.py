"""The review history: one JSON object per line, appended as things happen.

Events (all have "event", "key" and "at", a Unix time). "credits" is what a run cost in US dollars, and "session" the
run's chat: the cost is only known hours after the run ended, so load() takes it, with the models and tokens, from
usage.py's ledger by session, in place of what the event was written with.
- review: a Cursor review ended. "status" (done, failed or stopped), "started", "title", "author", "credits",
  "session", "tokens", "models" ([[model, credits]], the most first), "model" (what it was started with: a model id,
  "auto", or missing), "comments", "must_fix", "coverage" ({"checks": how many checks reported, "reruns": how many
  of them ran again on files they left out, "skipped": files they left out in all, "gaps": what they couldn't
  check}, missing before it was kept)
- recheck: Cursor's verifier checked one comment again, after the explanation questioned it. "status", "credits",
  "session", "tokens", "models", "model" as in review, and "outcome" (kept, corrected, dropped). Its cost counts in
  the totals, per day, per kind and per model; it isn't a review round.
- explain: Cursor explained one comment. "status", "credits", "session", "tokens", "models", "model" as in recheck,
  and "verdict" (correct, partly, incorrect or None). Counted as a recheck is.
- push: its comments were posted. "posted", "skipped"
- approve: the PR was approved from the review window
- discard: the review was discarded
"""
import json
import os
import time
from datetime import datetime, timedelta

import usage
import harness

SPENDING = ("review", "recheck", "explain")  # the events that cost money
FOLLOWING = ("recheck", "explain")  # spending on one comment of a review, after it


def append(path, event):
    with open(path, "a") as f:
        f.write(json.dumps(dict(event, at=event.get("at") or time.time())) + "\n")


def load(path):
    """The events, with what their runs cost where usage.py's ledger next to the file knows."""
    events = _read(path)
    return usage.overlay(events, os.path.join(os.path.dirname(path), "usage.json"))


def provider_of(event):
    if "harness" in event:
        return event["harness"]
    if "session" not in event and any(k in event for k in ("agents", "effort", "context")):
        return "copilot"
    return "cursor"


def for_harness(events, provider):
    return [e for e in events if e["event"] not in SPENDING or provider_of(e) == provider]


def _read(path):
    events = []
    try:
        with open(path) as f:
            for line in f:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict) and event.get("event") and event.get("key") and event.get("at"):
                    events.append(event)
    except FileNotFoundError:
        pass
    return events


def periods(now=None):
    """[(label, start)]: today, this week (from Monday), this month and all time, in local time."""
    today = datetime.fromtimestamp(now or time.time()).replace(hour=0, minute=0, second=0, microsecond=0)
    return [
        ("Today", today.timestamp()),
        ("This week", (today - timedelta(days=today.weekday())).timestamp()),
        ("This month", today.replace(day=1).timestamp()),
        ("All time", 0),
    ]


def spending(events, now=None):
    """[(label, dollars, reviews)] for each period."""
    spent = [e for e in events if e["event"] in SPENDING]
    return [
        (label, sum(e.get("credits") or 0 for e in spent if e["at"] >= start),
         sum(1 for e in spent if e["at"] >= start and e["event"] == "review"))
        for label, start in periods(now)
    ]


def daily(events, days=30, now=None):
    """[(date, dollars, reviews)] for each of the last `days` days, today included, oldest first."""
    today = datetime.fromtimestamp(now or time.time()).date()
    totals = {today - timedelta(days=i): [0.0, 0] for i in range(days)}
    for e in events:
        if e["event"] in SPENDING:
            day = totals.get(datetime.fromtimestamp(e["at"]).date())
            if day:
                day[0] += e.get("credits") or 0
                day[1] += e["event"] == "review"
    return [(day, *totals[day]) for day in sorted(totals)]


KINDS = {"review": "Reviews", "explain": "Explanations", "recheck": "Re-checks"}


def by_agent(events, since):
    """[(kind, dollars)] since a time, the most expensive first: reviews, explanations and re-checks. Cursor's usage
    doesn't say which subagent a model call was for."""
    totals = {}
    for e in events:
        if e["event"] in SPENDING and e["at"] >= since:
            credits = e.get("credits") or 0
            if provider_of(e) == "copilot" and e["event"] != "explain":
                agents = e.get("agents") or []
                for label, cost in agents:
                    totals[label] = totals.get(label, 0) + cost
                remainder = credits - sum(cost for _, cost in agents)
                if remainder > 0.05:
                    totals["Not broken down"] = totals.get("Not broken down", 0) + remainder
            else:
                label = KINDS[e["event"]]
                totals[label] = totals.get(label, 0) + credits
    return sorted(totals.items(), key=lambda item: -item[1])


def review_models(e):
    """[(model, dollars)] of a review event. Without per-model costs: an older event's one model, or the model
    it was started with (a stopped review has no final metrics), else "Unknown"."""
    models = e.get("models") or []
    credits = e.get("credits") or 0
    if models and all(isinstance(m, list) for m in models):
        return [(model, c) for model, c in models]
    if models:
        return [(" + ".join(models), credits)]
    return [(e.get("model") or "Unknown", credits)]


def by_model(events, since):
    """[(model, dollars)] of the reviews since a time, the most expensive first."""
    totals = {}
    for e in events:
        if e["event"] in SPENDING and e["at"] >= since:
            for model, credits in review_models(e):
                totals[model] = totals.get(model, 0) + credits
    return sorted(totals.items(), key=lambda item: -item[1])


def with_model(events, model):
    """The reviews that used a model, whole, and the pushes, approvals and discards that followed them; and the
    re-checks and explanations that used it, which go by their own model: the review's may have changed since."""
    kept, last = [], {}  # key -> whether its latest review is kept
    for e in sorted(events, key=lambda e: e["at"]):
        if e["event"] == "review":
            last[e["key"]] = model in [m for m, _ in review_models(e)]
        if e["event"] in FOLLOWING:
            if model in [m for m, _ in review_models(e)]:
                kept.append(e)
        elif last.get(e["key"]):
            kept.append(e)
    return kept


def by_pr(events, since=0, provider=None, model=None):
    """The PRs reviewed since a time, the most recently reviewed first:
    [{"key", "title", "author", "rounds", "credits", "tokens", "last"}], where each round is a review event since
    then with "actions": the push, approve, discard, re-check and explain events that followed it, and "number":
    which round of the PR it was. The PR's credits and tokens count its rounds' re-checks and explanations too."""
    prs, rounds, started = {}, {}, {}
    for e in sorted(events, key=lambda e: e["at"]):
        pr = prs.setdefault(e["key"], {"key": e["key"], "title": "", "author": "", "rounds": []})
        if e["event"] == "review":
            pr["title"] = e.get("title") or pr["title"]
            pr["author"] = e.get("author") or pr["author"]
            entry = dict(e, actions=[], number=len(pr["rounds"]) + 1)
            pr["rounds"].append(entry)
            if e.get("review_id"):
                rounds[(e["key"], e["review_id"])] = entry
            if e.get("started"):
                started[(e["key"], e["started"])] = entry
        elif pr["rounds"]:
            if e.get("review_id"):
                entry = rounds.get((e["key"], e["review_id"])) or started.get((e["key"], e.get("review_started")))
            else:
                entry = pr["rounds"][-1]
            if entry is not None:
                entry["actions"].append(e)
    for pr in prs.values():
        visible = []
        for r in pr["rounds"]:
            def matches(e):
                return (provider is None or provider_of(e) == provider) and (
                    model is None or model in [m for m, _ in review_models(e)])

            own = matches(r)
            actions = [a for a in r["actions"] if a["event"] not in FOLLOWING or
                       (a["at"] >= since and matches(a))]
            following = any(a["event"] in FOLLOWING for a in actions)
            if (own and r["at"] >= since) or following:
                visible.append(dict(r, actions=actions, followups_only=not (own and r["at"] >= since)))
        pr["rounds"] = visible
    reviewed = [pr for pr in prs.values() if pr["rounds"]]
    for pr in reviewed:
        following = [a for r in pr["rounds"] for a in r["actions"] if a["event"] in FOLLOWING]
        counted = [r for r in pr["rounds"] if not r["followups_only"]] + following
        pr["credits"] = sum(r.get("credits") or 0 for r in counted)
        pr["tokens"] = sum(r.get("tokens") or 0 for r in counted)
        pr["last"] = pr["rounds"][-1]["at"]
    return sorted(reviewed, key=lambda pr: -pr["last"])


def tokens_text(n):
    if n >= 1e6:
        return f"{n / 1e6:.1f}M"
    if n >= 1e3:
        return f"{n / 1e3:.0f}k"
    return str(int(n))


def cost_text(e):
    """An event's cost, or "cost pending" while Cursor's usage events don't show it yet."""
    if e.get("pending") and not e.get("credits"):
        return "cost pending"
    return harness.format_cost(provider_of(e), e.get("credits") or 0)


def round_text(r):
    """One review round, e.g. "9 Oct 10:20 · claude-sonnet-5 · $1.20 · 1.2M tokens · 4 comments (1 must-fix) · pushed 3, approved"."""
    parts = [datetime.fromtimestamp(r["at"]).strftime("%-d %b %H:%M")]
    models = ", ".join(m for m, _ in review_models(r) if m != "Unknown")
    options = [r["effort"]] if r.get("effort") else []
    if r.get("context"):
        options.append("long context" if r["context"] == "long_context" else "standard context")
    if r.get("followups_only"):
        parts.append("Follow-ups only")
    else:
        if models or options:
            parts.append(f'{models} ({", ".join(options)})' if models and options else models or ", ".join(options))
        parts.append(cost_text(r))
    if r.get("tokens") and not r.get("followups_only"):
        parts.append(f'{tokens_text(r["tokens"])} tokens')
    if r.get("status") == "done":
        n = r.get("comments") or 0
        parts.append(f'{n} comment{"s" if n != 1 else ""}' + (f' ({r["must_fix"]} must-fix)' if r.get("must_fix") else ""))
    else:
        parts.append(r.get("status") or "?")
    done = []
    for event, noun in (("explain", "explanation"), ("recheck", "re-check")):
        found = [a for a in r["actions"] if a["event"] == event]
        if found:
            parts_by_provider = {}
            for a in found:
                provider = provider_of(a)
                parts_by_provider[provider] = parts_by_provider.get(provider, 0) + (a.get("credits") or 0)
            spent = " + ".join(harness.format_cost(p, c) for p, c in parts_by_provider.items())
            done.append(f'{len(found)} {noun}{"s" if len(found) != 1 else ""} ({spent})')
    for a in r["actions"]:
        if a["event"] == "push":
            done.append(f'pushed {a.get("posted", 0)}' + (" and the summary" if a.get("summary") else ""))
        elif a["event"] == "approve":
            done.append("approved")
        elif a["event"] == "discard":
            done.append("discarded")
    if done:
        parts.append(", ".join(done))
    return " · ".join(parts)
