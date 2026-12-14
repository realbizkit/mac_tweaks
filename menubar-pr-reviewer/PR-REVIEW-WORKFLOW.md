# PR Reviewer: review workflow for optimisers

A map of how one PR review runs end to end, where each rule is defined, and where to optimise. Paths are relative to `menubar-pr-reviewer/`. Functions are named, not numbered by line: search for them.

The user-facing description is in [`README.md`](README.md). This file points at the code and prompts that implement it. It was refreshed after the optimisation plan (shared prompts, coverage report, routing, shards, profile, and so on): [What changed](#8-what-the-optimisation-plan-changed) lists it, [How to measure a prompt change](#7-how-to-measure-a-prompt-change) says how to judge the next change.

## 1. The whole process at a glance

```mermaid
flowchart TD
    A[Poll tracked repos] --> B[PR lands in a group]
    B --> C{Review started?}
    C -->|click Review, or Option-click with a focus| D
    C -->|automation: wait elapsed| D
    D[1. Prepare: context, manifest, diffs, docs index, PR text] --> R[2. Route checks by file kinds]
    R --> S{3. Big PR?}
    S -->|more than the limit of agent runs| Q[Ask first, or do not start if automatic]
    Q --> E
    S --> E[4. Orchestrator run in a sandbox]
    E --> F[5. Checks in parallel, once per shard]
    F --> G[6. Coverage check: re-run checks that skipped files]
    G --> H[7. Merge findings, answer the focus]
    H --> I[8. prr-verify signs off or rejects]
    I --> J[9. result.json written]
    J --> K[10. App reads and validates: signed off, suggestions, routing, file-list checks]
    K --> L[11. Review window: tick, edit, coverage]
    L --> M[12. Explain]
    M -->|explainer disagrees| N[13. Re-check via prr-verify]
    N --> M
    M -->|agrees| O[14. Push / Approve with marks]
    L --> O
    O --> P[15. Past review + history + cost]
```

Three kinds of Cursor or Copilot run exist, all headless, read-only, in a sandbox:

| Run | Source prompt | Starts in | Output |
|---|---|---|---|
| Review | [`prompts/review-prompt.md`](prompts/review-prompt.md) | `PRReviewerApp._start_review` | `result.json` |
| Explain | [`prompts/explain-prompt.md`](prompts/explain-prompt.md) | `PRReviewerApp.explain` | last message in `explain/<id>/cursor.log` |
| Re-check | [`prompts/recheck-prompt.md`](prompts/recheck-prompt.md) | `PRReviewerApp.recheck` | JSON verdict file |

## 2. Files that matter

| File | Role |
|---|---|
| [`pr_reviewer.py`](pr_reviewer.py) | The menu bar app: polling, groups, review lifecycle, automation, review window, push and approve, the command line. |
| [`cursor_review.py`](cursor_review.py) | Cursor harness and the shared review logic: GitHub context, checkout, CLI launch, sandbox, reading `result.json`, push. The Copilot harness reuses much of it. |
| [`copilot_review.py`](copilot_review.py) | Copilot harness: same job, different CLI, sandbox and cost source. |
| [`harness.py`](harness.py) | Chooses Cursor or Copilot, builds the per-run option snapshot, names the config keys per harness. |
| [`context_files.py`](context_files.py) | What the app works out before any agent reads: file kinds, the manifest, per-file diffs, the docs index, globs. |
| [`routing.py`](routing.py) | Which checks a change needs, sharding of big changes, the count of agent runs. |
| [`profile.py`](profile.py) | A repo's review profile: validation and editing (rules, kinds, Jira fields, file-list checks). |
| [`file_checks.py`](file_checks.py) | File-list checks from the profile, evaluated from the manifest with no model. |
| [`agent_models.py`](agent_models.py) | A model of its own for a check, written into the run's copy of the agent file. |
| [`flow.py`](flow.py) | State machine of a comment's explain and re-check loop. |
| [`prompts/`](prompts/) | The one source of every prompt and agent (see [Editing the prompts](README.md#editing-the-prompts)). |
| [`scripts/render_prompts.py`](scripts/render_prompts.py) | Writes the committed [`cursor/`](cursor/) and [`copilot/`](copilot/) trees from `prompts/`. |
| [`usage.py`](usage.py), [`history.py`](history.py), [`past_reviews.py`](past_reviews.py) | Cost, review log, archived reviews. |

## 3. Step by step

### Step 0: Finding PRs and choosing what to review

- Polling: `PRReviewerApp.poll` and `_poll_worker`; `DEFAULT_POLL_MINUTES` is 15.
- Grouping rules (To review, To approve, Reviewed, Approved, Ignored): `PRReviewerApp._groups`, `review_state`, `back_to_review`, `has_review`. README, [Groups](README.md#groups). Author filters: README, [Author filters](README.md#author-filters).

**Optimise here:** poll cost (one GraphQL request per 50 PRs), what counts as "needs review".

### Step 1: Start the review

- Entry: `PRReviewerApp._start_review(key, auto, focus)`. It snapshots harness, model and enabled checks into the job (`harness.setup`, `review_agents`), plus the per-check models (`config[harness.AGENT_MODEL_KEYS[...]]`) and the reviewer's focus.
- Manual trigger: `review` (Option held: `_review_with_focus`), `_review_dialog` (Retry keeps the focus). Automatic trigger: `_automate`, `_auto_review_in`.
- Gate: the monthly budget (`_over_budget`). It only blocks starting.
- Automation rules: README, [Automation](README.md#automation).

### Step 2: Prepare the review folder

`cursor_review.prepare` writes in `reviews/<key>/` (the work is in `_review_worker`):

| File | Content |
|---|---|
| `context/pr.md` | What the app knows: author, admins, base branch, head commit (`pr_markdown`) |
| `context/pr-text.md` | What the PR's author wrote: title, branch name, description, linked issues (`pr_text_markdown`). Read only by `prr-acceptance`, `prr-verify` and the explain and re-check runs. |
| `context/diff.patch` | The PR's diff. The app's `commentable_lines` and `push` read it. |
| `context/manifest.json` | Every changed file: status, additions, deletions, kind (source, test, docs, config, lock-or-generated, asset). From `context_files.manifest`. |
| `context/diffs/<path>.patch` | Each file's diff with no context lines (left out for lock and asset files). `context_files.write_diffs`. |
| `context/docs-index.md` | The docs that apply, and the profile's review rules (`context_files.docs_index`). |
| `context/existing-comments.md`, `previous-comments.md/.json` | Comments already on the PR, and the reviewer's own earlier ones. Marks are stripped (`split_markers`). |
| `context/jira.md` | The Jira fields that hold acceptance criteria (`write_jira_context`). |
| `context/focus.md` | The reviewer's focus, when there is one (`write_focus`). |
| `context/shards.json`, `context/shards/<n>.txt` | Only for a big change (`routing.write_shards`). |
| `checkout/` | Head commit from a per-repo cached clone, hardlinked, sealed (`seal`, `unrepo`). |

**Optimise here:** clone and fetch time on the first review of a repo; context size.

### Step 3: Route checks, shard, ask

In `_review_worker`, after `prepare`:

1. `routing.route(agents, manifest)` leaves out checks with nothing to look at (config switch `route_checks`). The skipped ones and why go to the job and then the result (`note_routing`).
2. `file_checks.evaluate(profile checks, manifest)`: the broken file-list rules, kept in the job.
3. `routing.shards(manifest, shard_files, shard_lines)` splits a big change; `routing.launches` counts agent runs. Above `confirm_launches`, `_review_is_big` asks first, or, for an automatic review, fails it with the reason.
4. `_launch_review` starts the run: `runner.start(..., shards, agent_models, focus)`.

### Step 4: Launch the orchestrator (sandboxed)

- `cursor_review.review_prompt` fills `{{key}}`, `{{base}}`, `{{shards}}` and strips the `<!-- name -->` blocks of checks that are off, and the `sharded` and `focus` blocks when they don't apply.
- `launch` runs `cursor-agent -p --sandbox enabled` in the review folder (not the checkout). `reset_cursor_dir` copies the agents in, with each check's own model if set.
- Safety rules: `ALLOWED_SHELL`, `DENIED_TOOLS`, `PLANTED`, `GIT_HARDENING`, `run_config`, and the Jira tool lists `ATLASSIAN_READ_TOOLS` and `ATLASSIAN_WRITE_TOOLS` (shared by both harnesses). README, [Safety](README.md#safety).

### Step 5: The checks (parallel subagents)

Defined in [`prompts/review-prompt.md`](prompts/review-prompt.md) step 1; labels and groups in `AGENT_LABELS`, `CHECKERS`, `FINDERS`. Each check says what it owns and what it leaves to the others.

| Agent | Source | Question |
|---|---|---|
| Acceptance | [`prompts/agents/prr-acceptance.md`](prompts/agents/prr-acceptance.md) | Are the criteria met? Reads the tickets, their parents when they have none, and comments. |
| Docs | [`prr-docs.md`](prompts/agents/prr-docs.md) | Does it follow the docs and the repo's review rules, and keep them true? |
| Code | [`prr-code.md`](prompts/agents/prr-code.md) | Correct, secure, compatible. Behavioural claims need a reaching sequence. |
| Tests | [`prr-tests.md`](prompts/agents/prr-tests.md) | Meaningful coverage, and tests that cannot fail. |
| Simplicity | [`prr-simplicity.md`](prompts/agents/prr-simplicity.md) | Removable complexity (`CONSIDER`). |
| Conventions | [`prr-conventions.md`](prompts/agents/prr-conventions.md) | Matches local conventions (always `QUESTION`). |
| Follow-up | [`prr-followup.md`](prompts/agents/prr-followup.md) | Did the author fix the earlier comments? |

Shared rules, repeated in each agent: the same one-line task word for word (a shard, and a focus, are the only additions), go through every file in the manifest, read economically, facts only, `gaps` for what couldn't be checked, a `checked` list.

### Step 6: Coverage check, merge, verification

- Coverage: the orchestrator compares each `checked` list with the manifest (or the shard), re-runs a check once on what it left out; lock and asset files need no check.
- Merge: [`review-prompt.md`](prompts/review-prompt.md) step 3. Owner's wording, highest justified level, sources noted; the facts, reaching, confidence and admins rules; gaps with `author_action` become one `QUESTION`, the rest go in the result's `gaps`.
- Verification: `prr-verify` ([`prr-verify.md`](prompts/agents/prr-verify.md)) signs off, corrects or rejects each finding; it also carries `suggestion`.

### Step 7: Output and its enforcement

- `result.json` schema: [`review-prompt.md`](prompts/review-prompt.md) step 4: summary, comments (with `suggestion`, `verification`, `sources`), `rejected`, `followups`, `tickets` (with `via`), `focus`, `gaps`, `coverage`.
- `cursor_review.read_result` validates and normalises it, and turns a valid `suggestion` into a GitHub suggestion block (`with_suggestion`). `PRReviewerApp._check_reviews` then applies what only the app may say: `untrusted` (clears routing, app comments, follow-up details), `signed_off` (unverified comments are held back), `note_followups`, `note_routing`, `file_checks.add`.

### Step 8: Review window, explain, re-check, push

- `ReviewWindow`: tick, edit, code excerpts, Coverage, the focus answers.
- Explain and re-check loop: `explain`, `recheck`, `_apply_recheck`, [`flow.py`](flow.py) (`AUTO_ROUNDS` is 5), `_auto_settle`.
- Push: `_push_review` calls `to_push` (skips what a mark or the fuzzy `already_on_pr` says is posted) and `push`, which adds marks, groups the docs findings when `consolidate_docs` is on, and replies in earlier threads. If a push raises, `push_landed` checks the marks before reporting a failure. Automation guards: `_auto_action`, `_window_lets_push`, `_settled`.

### Step 9: Afterwards

- Cost: `usage.py` (Cursor via the admin API, hours late), Copilot from session logs; `_budget_share`.
- Archive: `_past_review` writes `past-reviews/`; `history.py` logs `history.jsonl` (with the coverage counts); [`stats_view.py`](stats_view.py) renders statistics.

## 4. Where the rules are defined, by topic

| Topic | Source of truth |
|---|---|
| Severity levels, comment format | [`prompts/review-prompt.md`](prompts/review-prompt.md), `SEVERITIES` in [`cursor_review.py`](cursor_review.py) |
| Facts, reaching, confidence and admins rules | [`review-prompt.md`](prompts/review-prompt.md) (the rules after step 4), repeated in the agents |
| What each check owns | The "What's yours" paragraph of each agent, and the list in step 1 of the review prompt |
| File kinds, the manifest, the docs index | [`context_files.py`](context_files.py) |
| Which checks run, shards, the ceiling | [`routing.py`](routing.py); config `route_checks`, `shard_files`, `shard_lines`, `confirm_launches` |
| Repo profile | [`profile.py`](profile.py); `pr_reviewer.py profile` |
| File-list checks | [`file_checks.py`](file_checks.py) |
| Jira fields, parents, comments | `jira_ac_fields` in config, `profile.jira_fields`, [`prr-acceptance.md`](prompts/agents/prr-acceptance.md), `ATLASSIAN_READ_TOOLS` |
| A model per check | [`agent_models.py`](agent_models.py), config `cursor_agent_models` and `copilot_agent_models`, `pr_reviewer.py agent-model` |
| Verification and its enforcement | [`prr-verify.md`](prompts/agents/prr-verify.md) and `signed_off` |
| Explainer verdicts, re-check outcomes | [`explain-prompt.md`](prompts/explain-prompt.md), [`recheck-prompt.md`](prompts/recheck-prompt.md), [`flow.py`](flow.py) |
| Sandbox and permissions | `ALLOWED_SHELL`, `DENIED_TOOLS`, `PLANTED`, `launch` in [`cursor_review.py`](cursor_review.py) |
| Posting, marks, duplicates | `push`, `to_push`, `already_on_pr`, `marker`, `push_landed` in [`cursor_review.py`](cursor_review.py) |
| Automation switches | `_automate` in [`pr_reviewer.py`](pr_reviewer.py); README, [Automation](README.md#automation) |
| Budget | `_over_budget`, `parse_budget`; README, [Monthly budget](README.md#monthly-budget) |

## 5. Optimisation levers: what is in place, what is left

| Lever | State |
|---|---|
| Disable or merge checks | Settings → Subagents. Checks with nothing to look at are left out automatically (`routing.py`); look at the Coverage block and the history to see which checks earn their cost. |
| Coverage re-runs | Lock and asset files no longer cause them. A check's `skipped` list and re-runs are in Coverage and `history.jsonl` (`coverage` counts): the data to see which checks skip what. |
| A cheaper model for some checks | `pr_reviewer.py agent-model`. Re-checks still run on the review's model. |
| Context size and read count | The manifest, per-file diffs and docs index replace each check's own git listing and doc hunt; the read-budget rules cap re-reads. Trimming `existing-comments.md` is still open. |
| Merge-step workload | Still one prompt doing dedupe, pattern search and contradictions. Ownership lines and `sources` reduce overlap; a dedicated merge agent is still a candidate. |
| Explain and re-check loop | `AUTO_ROUNDS` in [`flow.py`](flow.py); Settings → Automation. Unchanged: still the most expensive part per comment. |
| Verification scope | Runs once in the review, and again in each re-check of a comment. |
| Big PRs | Sharded, with a confirmation above `confirm_launches` agent runs. |
| Polling | `DEFAULT_POLL_MINUTES`, `_poll_worker`. Unchanged. |

## 6. Things to know before editing

- **One source of prompts.** Edit [`prompts/`](prompts/), then run `.venv/bin/python scripts/render_prompts.py`. A test fails when [`cursor/`](cursor/) or [`copilot/`](copilot/) is out of date. Harness differences are `[[if cursor]]` blocks and `[[tool.read]]`-style words.
- **Conditional blocks.** `<!-- name -->…<!-- /name -->` markers in the review prompt are stripped by `review_prompt` for checks that are off, and for `sharded` and `focus`. Keep markers balanced and on their own line.
- **Rule repetition is deliberate.** The facts rule appears in the orchestrator prompt, each agent, `prr-verify` and the explain prompt. Edit all copies together. Tests in [`tests/test_prompts.py`](tests/test_prompts.py) guard the rules that were added (reaching, ownership, gaps, read-economically, manifest, PR text).
- **Hard guarantees live in code, soft ones in prompts.** `signed_off`, `already_on_pr`, the marks, `defang_mentions`, the suggestion validation, routing, sharding, file-list checks and the sandbox constants are enforced by the app. Everything else depends on the model following the prompt. The PR text separation is instruction-level only: see README, [Safety](README.md#safety).
- **Stubs in tests.** Tests stub `prepare`, `start`, `push` and `to_push`. Keep new arguments optional, and pass them only when set, as `_push_extras` and the `focus` and `shards` options do, so stubs with fixed signatures keep working.
- **Prompts are bundled files.** A new data file the app reads must be added to `resources` in [`packaging/setup.py`](packaging/setup.py) and read through `TOOL_DIR`, and `self_check()` should check for it. `prompts/` and `scripts/` are not bundled: only their output is.
- **Both harnesses.** `copilot_review.start` and `cursor_review.start` take the same options; a new option is added to both. The Atlassian tool lists are shared.
- **Tests.** Logic is covered in [`tests/`](tests/). `test_config.py::test_cli` fails on Python older than 3.12.7 (an argparse limit the README names); it fails the same way without these changes.

## 7. How to measure a prompt change

Prompt changes can't be unit-tested, so judge them on real reviews. This was not run for the optimisation plan: it needs Cursor, GitHub and a budget, so it is the next step.

1. Pick three reference PRs: small, medium, large. Review each twice on the current build, to see the run-to-run noise. Record the comments (path, title, level, sources) and the cost from `history.jsonl` or `pr_reviewer.py stats`.
2. After a change, review the same PRs again and compare: findings kept or lost, cost, files skipped, re-runs (the Coverage block, and the `coverage` counts in the history).
3. A change passes when the findings that survive verification aren't lost beyond the baseline noise, and cost or re-runs go down (or quality goes up, for a quality-only change).

Things worth comparing on the plan's changes: routing on a docs-only PR (cost down, nothing lost), read-budget rules on a large file (re-reads down, same findings), shards on a PR over 25 files (no skipped files, same findings as one run), the reaching rule (fewer overstated behavioural findings).

## 8. What the optimisation plan changed

| Step | Change | Where |
|---|---|---|
| 0 | One source for the prompts and agents, rendered for both harnesses (this fixed a `{{copilot_reason}}` placeholder nothing filled in) | `prompts/`, `scripts/render_prompts.py` |
| 1 | Coverage report kept, shown, logged | `coverage`, `coverage_rows`, `coverage_counts` |
| 2 | Reaching rule, tests that cannot fail | agents, review prompt |
| 3 | Ownership per check | agents, review prompt step 1 |
| 4 | Gaps for the author or the reviewer | `gaps` |
| 5 | Manifest, per-file diffs, docs index, repo profile | `context_files.py`, `profile.py` |
| 6 | Read-economically rules; lock and asset files by rule | agents |
| 7 | Checks routed by file kinds | `routing.route` |
| 8 | Shards and the big-PR question | `routing.shards`, `_review_is_big` |
| 9 | A model per check | `agent_models.py` |
| 10 | Jira fields from config, parents, comments, wider tool lists | `jira_ac_fields`, `write_jira_context`, `ATLASSIAN_*` |
| 11 | Reviewer focus | `write_focus`, `focus_answers`, `_review_with_focus` |
| 12 | File-list checks | `file_checks.py` |
| 13 | One-line suggestions as GitHub suggestion blocks | `with_suggestion` |
| 14 | Marks on posted comments, push reconciliation | `marker`, `to_push`, `push_landed` |
| 15 | Optional documentation checklist comment | `docs_checklist`, config `consolidate_docs` |
| 16 | PR text kept apart | `pr_text_markdown`, `context/pr-text.md` |

Left out on purpose: aligning the severity levels with one particular repo's guidelines, and every rule that belongs to one repo (events, architecture documents, content keys): the profile is where a repo's own rules go.
