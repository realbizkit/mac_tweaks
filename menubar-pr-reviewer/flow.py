"""Where a comment is in the loop that settles it: Cursor wrote it, the explainer (Cursor too, with a model of its
own) explains it, and when it disagrees, Cursor re-checks it and the explainer explains it again, until both agree or
Cursor drops it.

Works on what PRReviewerApp.explanation returns for a comment (its "steps", "status", "verdict", "stale",
"recheck"), so the review window and its tests share it, and past reviews read the same way.
"""

BUSY, YOU, DONE = "busy", "you", "done"

EXPLAINER = "explainer"  # who took a step; "claude" in steps from when Claude Code explained the comments
EXPLAINERS = (EXPLAINER, "claude")
EXPLAINED = {"correct": ("Explainer agrees", "green"), "partly": ("Explainer: partly correct", "amber"),
             "incorrect": ("Explainer: incorrect", "red"), None: ("Explainer: no verdict", "gray")}
CURSOR = {"kept": ("Cursor kept it", "plain"), "corrected": ("Cursor corrected it", "plain"),
           "dropped": ("Cursor dropped it", "red"), "gone": ("Cursor: the comment was gone", "gray")}
LONG = 8  # steps shown in full; a longer trail keeps the first and the latest ones
AUTO_ROUNDS = 5  # re-checks the automatic loop runs on a comment; after that it's your turn


def _name(provider):
    return "Copilot" if provider == "copilot" else "Cursor"


def steps(info):
    """The steps done so far, oldest first: {"who": "explainer", "verdict"}, {"who": "cursor", "outcome"} or
    {"who": "you"} (an edit). From info["steps"]; for an explanation and a re-check made before steps were kept,
    from those two, in the order they finished."""
    if info.get("steps"):
        return info["steps"]
    found = []
    if info.get("status") == "done":
        found.append((info.get("finished") or 0, 0, {"who": EXPLAINER, "verdict": info.get("verdict")}))
    recheck = info.get("recheck") or {}
    if recheck.get("status") == "done":
        found.append((recheck.get("finished") or 0, 1, {"who": "cursor", "outcome": recheck.get("outcome"),
                                                        "harness": recheck.get("harness")}))
    return [step for _, _, step in sorted(found, key=lambda f: f[:2])]


def label(step):
    """(text, tone) of a step: tone is green, amber, red, gray or plain."""
    if step["who"] in EXPLAINERS:
        return EXPLAINED.get(step.get("verdict"), EXPLAINED[None])
    if step["who"] == "cursor":
        text, tone = CURSOR.get(step.get("outcome"), CURSOR["gone"])
        return text.replace("Cursor", _name(step.get("harness"))), tone
    return "you edited it", "plain"


def trail(info, edited=False, latest=False):
    """[(text, tone)] of the steps so far, starting with Cursor writing the comment. A long one keeps its first
    step and the latest ones, with "…" between. With latest, only the latest step after Cursor writing the
    comment, if any: the review window's rows show that, the pane the whole trail."""
    found = [label(s) for s in steps(info)]
    if edited and not any(s["who"] == "you" for s in steps(info)):
        found.insert(0, label({"who": "you"}))  # edited before steps were kept, or before the first explanation
    if latest:
        return found[-1:]
    found.insert(0, (_name(info.get("review_harness")), "plain"))
    if len(found) > LONG:
        found = found[:1] + [("…", "gray")] + found[-(LONG - 2):]
    return found


def state(info, gone=False, past=False, edited=False):
    """Where the comment is now: {"kind": busy (the explainer or the re-check is at work), you (your turn), done, or
    None (a past review left unsettled), "text": what its trail says, "why": a sentence for the pane, on what's going
    on and what to do, "action": explain or recheck when it's your turn, "title": the title of the button or link that
    takes it, "round": the re-check it would be, from 1, "auto": whether the automatic loop may take the step: not
    to retry a failure, nor after an explanation without a verdict}."""
    done = steps(info)
    rounds = sum(1 for s in done if s["who"] == "cursor")
    last = done[-1] if done else None
    recheck = info.get("recheck") or {}
    status, verdict = info.get("status"), info.get("verdict")
    reviewer = _name(info.get("review_harness"))
    rechecker = _name(recheck.get("harness"))
    last_rechecker = _name(last.get("harness")) if last and last["who"] == "cursor" else reviewer
    manual = _name(info.get("manual_harness"))

    def you(text, action, why, title=None, auto=True):
        title = title or (f"Re-check with {manual}" + (f" (round {rounds + 1})" if rounds else "")
                          if action == "recheck" else "Explain again")
        return {"kind": YOU, "text": text, "why": f"{why} Click {title}.", "action": action, "title": title,
                "round": rounds + 1, "auto": auto}

    def other(kind, text, why=""):
        return {"kind": kind, "text": text, "why": why, "action": None, "title": None, "round": rounds + 1,
                "auto": False}

    if recheck.get("status") in ("preparing", "running"):
        return other(BUSY, f"{rechecker} re-checking…", f"{rechecker} is checking the explainer's concerns against the code. "
                     "Wait for its verdict: it keeps, corrects or drops the comment.")
    if status in ("preparing", "running"):
        return other(BUSY, "Explaining…", "The explainer is reading the PR and the code around this comment. Wait "
                     "for its verdict; it takes a minute or two. You can look at other comments meanwhile.")
    if gone:
        dropped = last and last.get("outcome") == "dropped"
        return other(DONE, "dropped" if dropped else "gone",
                     f"{last_rechecker} dropped the comment: it won't be pushed." if dropped
                     else "The comment is no longer in the review.")
    if status == "done" and not info.get("stale") and verdict == "correct":
        writer = next((s for s in reversed(done) if s["who"] not in EXPLAINERS), None)  # who wrote what it read
        mine = writer["who"] == "you" if writer else edited
        return other(DONE, "Explainer agrees with your edit" if mine else "both agree",
                     "The explainer agrees with your edit. Nothing left to do." if mine
                     else f"The explainer agrees with the comment as {last_rechecker} left it. Nothing left to do.")
    if past:
        return other(None, "")
    if status is None:
        return you("not explained yet", "explain", "This comment hasn't been explained yet.", "Explain")
    if status == "failed":
        return you("the explanation failed", "explain", "The explanation failed: try it again.", auto=False)
    if info.get("stale"):
        if last and last["who"] == "cursor" and last.get("outcome") == "corrected":
            return you("", "explain", f"{last_rechecker} corrected the comment: have the explainer check the new text.")
        return you("edited since the explanation", "explain", "You edited the comment after it was explained.")
    if not verdict:
        return you("no verdict", "explain", "The explanation ends without a verdict.", auto=False)
    # after the checks above: a re-check needs an explanation of the comment as it is now
    if recheck.get("status") == "failed" and (recheck.get("finished") or 0) >= (info.get("finished") or 0):
        return you("the re-check failed", "recheck", f"{rechecker}'s re-check failed: try it again.", auto=False)
    if last and last["who"] == "cursor" and last.get("outcome") == "kept":
        return you("", "explain", f"{last_rechecker} kept the comment: have the explainer answer its reason.")
    return you("", "recheck", f"The explainer disagrees with the comment: have {manual} check its concerns.")


def auto_step(st, explain=False, recheck=False):
    """The step the automatic loop takes from state st, with Explain automatically and Re-check automatically on or
    off: "explain", "recheck" or None. Re-checks stop after AUTO_ROUNDS."""
    if st["kind"] != YOU or not st["auto"]:
        return None
    if st["action"] == "explain":
        return "explain" if explain else None
    return "recheck" if recheck and st["round"] <= AUTO_ROUNDS else None


def counts(states):
    """The review window's tally: "2 waiting for you · 1 running · 3 agreed", leaving out the zeros."""
    you = sum(1 for s in states if s["kind"] == YOU)
    busy = sum(1 for s in states if s["kind"] == BUSY)
    agreed = sum(1 for s in states if s["kind"] == DONE and s["text"] not in ("gone", "dropped"))
    parts = [f"{you} waiting for you" if you else "", f"{busy} running" if busy else "",
             f"{agreed} agreed" if agreed else ""]
    return " · ".join(p for p in parts if p)
