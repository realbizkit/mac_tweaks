"""File-list checks: rules a repo's profile gives, which the app checks from the list of changed files, with no model.

A rule says: when files matching these globs are added, removed or changed, a file matching those globs must be
changed too. For example a new widget needs its entry in the list that wires the app, or a changed contract needs its
doc. When the PR breaks one, the review gets a comment for it, which needs no verification: the file list proves it.

    {"when": ["src/widgets/*/index.ts"], "status": "added", "require": ["app/wiring.ts"],
     "message": "A new widget has to be wired into the app.", "severity": "SHOULD-FIX", "title": "Widget not wired"}

"status" is added, removed, modified or any (the default); "severity" and "title" are optional.
"""
import context_files

SEVERITIES = ("MUST-FIX", "SHOULD-FIX", "QUESTION", "CONSIDER", "NITPICK")  # as cursor_review.SEVERITIES
STATUSES = {"any": None, "added": ("added", "copied"), "removed": ("deleted",),
            "modified": ("modified", "renamed", "type-changed")}
SOURCE = "manifest"  # what the comments say found them
SHOWN = 5  # triggering files a comment names
NOTE = "Checked by the app from the list of changed files."


def _globs(value, where):
    if not (isinstance(value, list) and value and all(isinstance(g, str) and g.strip() and "\0" not in g
                                                       for g in value)):
        raise ValueError(f"{where} must be a list of globs")
    return [g.strip() for g in value]


def validate(checks, name):
    """The rules as they'll be used, or a ValueError naming the repo."""
    if checks is None:
        return []
    if not isinstance(checks, list):
        raise ValueError(f'"profile.checks" of {name} must be a list')
    clean = []
    for i, rule in enumerate(checks, start=1):
        where = f'rule {i} of "profile.checks" of {name}'
        if not isinstance(rule, dict) or set(rule) - {"when", "require", "status", "message", "severity", "title"}:
            raise ValueError(f"{where} must be an object with when, require, message, and optionally status, "
                             "severity and title")
        status = rule.get("status", "any")
        severity = rule.get("severity", "SHOULD-FIX")
        if status not in STATUSES:
            raise ValueError(f'{where}: "status" must be one of {", ".join(STATUSES)}')
        if severity not in SEVERITIES:
            raise ValueError(f'{where}: "severity" must be one of {", ".join(SEVERITIES)}')
        if not (isinstance(rule.get("message"), str) and rule["message"].strip()):
            raise ValueError(f'{where}: "message" says what the author should do, and is needed')
        if "title" in rule and not (isinstance(rule["title"], str) and rule["title"].strip()):
            raise ValueError(f'{where}: "title" must be text')
        clean.append({"when": _globs(rule.get("when"), f'{where}: "when"'),
                      "require": _globs(rule.get("require"), f'{where}: "require"'), "status": status,
                      "message": rule["message"].strip(), "severity": severity,
                      "title": rule["title"].strip() if "title" in rule else "Related files weren't changed"})
    return clean


def evaluate(checks, entries):
    """The rules the manifest entries break, as [{"title", "severity", "message", "path", "triggers", "require"}]:
    path is the first file that triggered it."""
    hits = []
    for rule in validate(checks, "the repo"):
        wanted = STATUSES[rule["status"]]
        triggers = [e["path"] for e in entries if (wanted is None or e["status"] in wanted)
                    and context_files.any_match(rule["when"], e["path"])]
        if triggers and not any(context_files.any_match(rule["require"], e["path"]) for e in entries):
            hits.append({"title": rule["title"], "severity": rule["severity"], "message": rule["message"],
                         "path": triggers[0], "triggers": triggers, "require": rule["require"]})
    return hits


def comment_for(hit, cid):
    """The review comment for a hit, in the shape read_result gives."""
    named = ", ".join(f"`{p}`" for p in hit["triggers"][:SHOWN])
    more = len(hit["triggers"]) - SHOWN
    body = (f'{hit["message"]}\n\nIt applies because the PR changes {named}' + (f" and {more} more" if more > 0 else "")
            + ", but no file it changes matches " + ", ".join(f"`{g}`" for g in hit["require"]) + ".")
    return {"id": cid, "severity": hit["severity"], "title": hit["title"], "path": hit["path"], "line": None,
            "body": body, "source": SOURCE, "sources": [SOURCE], "edited": False,
            "verification": {"verdict": "confirmed", "note": NOTE}, "followup": None, "reply_to": None}


def add(result, hits):
    """Put a comment for each hit into the result, after the ones Cursor made, in level order. Returns whether any
    went in. The ones Cursor wrote under this source are never kept: see cursor_review.untrusted()."""
    if not hits:
        return False
    next_id = max((c["id"] for c in result["comments"] if isinstance(c.get("id"), int)), default=-1) + 1
    for n, hit in enumerate(hits):
        result["comments"].append(comment_for(hit, next_id + n))
    result["comments"].sort(key=lambda c: SEVERITIES.index(c["severity"]))
    return True
