"""A repo's review profile: what PR Reviewer is told about one repo that it can't work out by itself.

It lives in config.json, on the repo's entry (`repos[].profile`), and is edited with `pr_reviewer.py profile`:

    "profile": {
        "rules": ["docs/review/*.md"],      # globs of the repo's own review rules, read on the base branch
        "kinds": {"test": ["spec/**"]},     # globs that decide a changed file's kind before the built-in guesses
        "jira_fields": ["customfield_10042"], # the Jira fields that hold this repo's acceptance criteria
        "checks": [{"when": ["src/widgets/*/index.ts"], "require": ["app/wiring.ts"], "message": "…"}]  # file_checks.py
    }

Everything is optional, and an empty profile is the same as none.
"""
import re

import context_files
import file_checks

JIRA_FIELD = re.compile(r"[\w.\-]+")


def _globs(value, where):
    if not (isinstance(value, list) and all(isinstance(g, str) and g.strip() and "\0" not in g for g in value)):
        raise ValueError(f"{where} must be a list of globs")
    return [g.strip() for g in value]


def validate(profile, name):
    """Raises ValueError, naming the repo, when the profile isn't one. Returns the profile as it'll be used."""
    if profile is None:
        return {}
    if not isinstance(profile, dict):
        raise ValueError(f'"profile" of {name} must be an object')
    clean = {}
    unknown = set(profile) - {"rules", "kinds", "jira_fields", "checks"}
    if unknown:
        raise ValueError(f'"profile" of {name} has unknown fields: {", ".join(sorted(unknown))}')
    if "rules" in profile:
        clean["rules"] = _globs(profile["rules"], f'"profile.rules" of {name}')
    if "kinds" in profile:
        kinds = profile["kinds"]
        if not isinstance(kinds, dict) or set(kinds) - set(context_files.KINDS):
            raise ValueError(f'"profile.kinds" of {name} must map file kinds ({", ".join(context_files.KINDS)}) '
                             "to lists of globs")
        clean["kinds"] = {k: _globs(v, f'"profile.kinds.{k}" of {name}') for k, v in kinds.items()}
    if "jira_fields" in profile:
        fields = profile["jira_fields"]
        if not (isinstance(fields, list) and all(isinstance(f, str) and JIRA_FIELD.fullmatch(f.strip()) for f in fields)):
            raise ValueError(f'"profile.jira_fields" of {name} must be a list of Jira field ids, like customfield_10042')
        clean["jira_fields"] = [f.strip() for f in fields]
    if "checks" in profile:
        clean["checks"] = file_checks.validate(profile["checks"], name)
    return {k: v for k, v in clean.items() if v}


def edit(profile, rules=(), kinds=(), remove=False, jira_fields=(), checks=()):
    """The profile with these rule globs, (kind, glob) pairs and Jira fields added, or taken out with remove."""
    profile = validate(profile, "the repo")
    change = list(dict.fromkeys(rules))
    have = list(profile.get("rules", []))
    have = [g for g in have if g not in change] if remove else have + [g for g in change if g not in have]
    kept = {k: list(v) for k, v in profile.get("kinds", {}).items()}
    for kind, glob in kinds:
        if kind not in context_files.KINDS:
            raise ValueError(f'"{kind}" isn\'t a file kind ({", ".join(context_files.KINDS)})')
        current = kept.setdefault(kind, [])
        if remove:
            kept[kind] = [g for g in current if g != glob]
        elif glob not in current:
            current.append(glob)
    fields = list(profile.get("jira_fields", []))
    change = list(dict.fromkeys(jira_fields))
    fields = [f for f in fields if f not in change] if remove else fields + [f for f in change if f not in fields]
    rules_now = list(profile.get("checks", []))
    for rule in file_checks.validate(list(checks), "the repo"):
        same = [r for r in rules_now if (r["when"], r["require"], r["status"]) == (rule["when"], rule["require"],
                                                                                      rule["status"])]
        rules_now = [r for r in rules_now if r not in same] if remove else (rules_now if same else rules_now + [rule])
    return validate({"rules": have, "kinds": {k: v for k, v in kept.items() if v}, "jira_fields": fields,
                     "checks": rules_now}, "the repo")


def lines(profile):
    """The profile as the `list` and `profile` commands show it."""
    profile = profile or {}
    out = []
    if profile.get("rules"):
        out.append("rules: " + ", ".join(profile["rules"]))
    for kind, globs in (profile.get("kinds") or {}).items():
        out.append(f"{kind} files: " + ", ".join(globs))
    if profile.get("jira_fields"):
        out.append("jira fields: " + ", ".join(profile["jira_fields"]))
    for rule in profile.get("checks") or []:
        status = "" if rule.get("status", "any") == "any" else f' ({rule["status"]})'
        out.append(f'check: {", ".join(rule["when"])}{status} needs {", ".join(rule["require"])}: {rule["message"]}')
    return out
