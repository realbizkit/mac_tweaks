"""Provider selection, launch options, and the units used to report spending."""
import copilot_review
import cursor_review
import usage

NAMES = {"copilot": "Copilot", "cursor": "Cursor"}
RUNNERS = {"copilot": copilot_review, "cursor": cursor_review}
BUDGET_KEYS = {"copilot": "monthly_budget", "cursor": "monthly_budget_usd"}
MODEL_KEYS = {"copilot": ("copilot_model", "copilot_explain_model"), "cursor": ("cursor_model", "explain_model")}
AGENT_MODEL_KEYS = {"copilot": "copilot_agent_models", "cursor": "cursor_agent_models"}  # {agent: model}
COPILOT_CHOICES = {
    "copilot_effort": (copilot_review.EFFORTS, "medium"),
    "copilot_context": (copilot_review.CONTEXTS, "long_context"),
    "explain_effort": (copilot_review.EFFORTS, "medium"),
    "explain_context": (copilot_review.CONTEXTS, "default"),
}


def selected(config):
    return config.get("harness", "cursor")


def setup(config, provider):
    """A JSON-safe snapshot of the AI options for a review or a comment chain."""
    review, explain = MODEL_KEYS[provider]
    options = {"review": {"model": config.get(review)}, "explain": {"model": config.get(explain)}}
    if provider == "copilot":
        for kind, prefix in (("review", "copilot"), ("explain", "explain")):
            for option in ("effort", "context"):
                key = f"{prefix}_{option}"
                options[kind][option] = config.get(key, COPILOT_CHOICES[key][1])
    return {"harness": provider, **options}


def of(record):
    return record.get("harness", "cursor")


def format_cost(provider, value):
    return f"{value:,.1f} AIC" if provider == "copilot" else usage.money(value)


def live_cost(record):
    ident = record.get("chat")
    return RUNNERS[of(record)].credits_so_far(ident) if ident else None


def adopt_legacy(record, provider):
    """Copilot used the app's logical session id as the CLI process marker; Cursor did not."""
    if "harness" not in record:
        record["harness"] = provider
        if provider == "copilot" and record.get("status") in ("running", "done", "failed"):
            record.setdefault("chat", record.get("session"))
    return record


def separate_legacy_spending(job):
    """Old Copilot jobs stored [count, credits] where Cursor stores a list of chat ids."""
    for kind, values in list((job.get("spent") or {}).items()):
        if isinstance(values, list) and len(values) == 2 and isinstance(values[0], int):
            job.setdefault("legacy_copilot_spent", {})[kind] = values
            job["spent"][kind] = []


def legacy_provider(record, parent="cursor"):
    if "harness" in record:
        return record["harness"]
    if "chat" in record or "spent_runs" in record:
        return "cursor"
    if record.get("effort") or record.get("context") or any(
        isinstance(runs, list) and runs and isinstance(runs[0], int)
        for runs in (record.get("spent") or {}).values()
    ):
        return "copilot"
    return parent
