# menubar-pr-reviewer

Watches GitHub repos for pull requests (PRs) to review, from the macOS menu bar (built with [rumps](https://github.com/jaredks/rumps)). New PRs show up with **Review** and **Ignore** buttons. **Review** uses Copilot or Cursor CLI in the background, and you see its comments before anything is posted. The PRs you reviewed stay in view until they're merged or closed.

Jump to: [Features](#features) · [Install](#install) · [Setup](#setup) · [Run](#run) · [The menu](#the-menu) · [How a review works](#how-a-review-works) · [The review window](#the-review-window) · [Explaining and re-checking](#explaining-and-re-checking-comments) · [Automation](#automation) · [Settings](#settings) · [What it costs](#what-it-costs) · [Past reviews](#past-reviews) · [Safety](#safety) · [Command line](#command-line) · [Files and folders](#files-and-folders) · [Tests](#tests) · [Building and releasing](#building-and-releasing)

| Nothing to do | PRs to review |
|---|---|
| <img src="screenshots/quiet.png" width="51" alt="Gray glasses"> | <img src="screenshots/attention.png" width="63" alt="Orange glasses with a count"> |

<img src="screenshots/menu.png" width="620" alt="Menu">

## Features

### Finding PRs

- **Tracked repos**: paste a repo's URL into **Settings…** to track it. A repo that can't be read still shows in the menu, with the error. [Settings](#settings)
- **New PR alerts**: a notification for each new PR to review, once per PR. Checked every 15 minutes by default. [Settings](#settings)
- **Author filters**: review only some authors' PRs, or skip some (e.g. bots). [Author filters](#author-filters)
- **Ignore**: hides a PR you won't review; bring it back from the **Ignored** submenu. [Row buttons](#row-buttons)
- **Review any PR**: **Review a PR…** takes any PR URL, even from an untracked repo, a draft or your own. [Other menu items](#other-menu-items)
- **Focus**: ask a review to look at something as well, in your own words; it answers each point in the review window. [Focus](#focus)
- **Groups**: To review, To approve, Reviewed, Approved and Ignored, with the number to act on in the menu bar. [Groups](#groups)
- **Follow-ups**: a PR you reviewed comes back when your comments are resolved or your review is asked for again. [Groups](#groups)

### Reviewing

- **Copilot or Cursor review**: choose **Harness** at the top of **Settings…**, then click **Review**. The button shows how the background review is going. [How a review works](#how-a-review-works)
- **Repo's own review rules**: Cursor also checks the PR against the repo's own review guidelines. [Repo's own review rules](#the-repos-own-review-rules)
- **Jira tickets**: Cursor opens the tickets a PR names and checks the change against their acceptance criteria. [Jira tickets](#jira-tickets)
- **Verified comments**: a separate check proves each comment against the code before you see it. [Verification](#verification)
- **Follow-up on your earlier comments**: when you review a PR again, Cursor checks whether the author fixed each comment you made before. [Follow-up](#follow-up-on-your-earlier-comments)
- **Comment levels**: every comment is `MUST-FIX`, `SHOULD-FIX`, `QUESTION`, `CONSIDER` or `NITPICK`. [Comment levels](#comment-levels)
- **Facts only, consistent reviews**: comments claim only what was read in the files, and reviewing the same PR twice gives much the same comments. [Rules every comment follows](#rules-every-comment-follows)
- **Repo profile**: name a repo's own review rules, so Cursor reads those instead of looking for them; say what kind a file is where the built-in guess is wrong; give the repo's Jira fields; and add file-list checks that cost nothing. [Repo profile](#repo-profile)
- **Repo admins**: tell Cursor who a repo's tech lead and architects are, so it doesn't ask them for their own sign-off. [Repo admins](#repo-admins)
- **No tags, no duplicates**: Cursor never @-mentions anyone, and leaves out comments already on the PR. [Rules every comment follows](#rules-every-comment-follows)
- **Big PRs in shards**: a PR with many files is checked in parts, and a review that needs many agent runs asks before it starts. [Big PRs](#big-prs)
- **Checks that fit the change**: a check with nothing to look at (e.g. the code checks on a docs-only PR) isn't run. [The checks](#the-checks)
- **Pick the checks and their colours**: switch checks off to save money; each has a colour in the review window. [Settings](#settings)
- **Models**: pick separate models for reviews and explanations in **Settings…**. Copilot also lets you set thinking effort and context for each. [Settings](#settings)
- **A model per check**: run a cheap model on the simplicity check and a stronger one on the verification. [Model options](#model-options)
- **Readable prompts**: **Prompts…** in **Settings…** shows what the selected harness is told. [Settings](#settings)

### Checking before you post

- **Check before posting**: you see every comment, and what the review cost, before anything goes to GitHub, and tick the ones to post. [The review window](#the-review-window)
- **Coverage**: the review window lists what each check covered, the files it left out, and what it couldn't check that only you can fix, so you see where a review may be thin. [The review window](#the-review-window)
- **See the code**: each comment on a line shows the code it's about, as GitHub does. [The review window](#the-review-window)
- **Suggestions to apply**: when the fix is an exact replacement of the line a comment is on, it's posted as a GitHub suggestion the author applies with a click. The app checks it first. [Suggestions](#suggestions)
- **One documentation comment**: optionally, the comments only the docs check found go out as one checklist, not one by one. [Pushing and approving](#pushing-and-approving)
- **Edit comments**: change a comment's level, title or text, or the summary, before pushing. [Editing comments](#editing-comments)
- **Push, Approve, Push and approve**: post the ticked comments, approve the PR, or both as one review; a comment is never posted twice, even after an edit or a dropped connection. [Pushing and approving](#pushing-and-approving)
- **Explain**: click a comment to have the selected harness explain it in plain words, for learning. [Explain](#explain)
- **Explanation verdict**: the explainer says whether the comment holds up; doubtful ones are unticked. [Verdicts](#verdicts)
- **Re-check**: when the explainer disagrees, the selected harness checks the comment again and keeps, corrects or drops it. [Re-check](#re-check-with-cursor)
- **Where each comment is**: a trail under each comment shows who has it now and what's next. [The trail](#the-trail)
- **Explain all**: explains every comment that needs it, at once. [Explain](#explain)
- **Past reviews**: read a review again after it ended, even once the PR is merged. [Past reviews](#past-reviews)

### Running by itself

- **Automation**: optionally starts reviews, explains and re-checks comments, pushes them and approves PRs by itself. All off by default. [Automation](#automation)
- **Automatic explain and re-check**: the explain-and-re-check loop runs without you, up to 5 rounds per comment. [Automation](#automation)

### Cost and safety

- **Monthly budgets**: set separate limits in Copilot AI credits and Cursor dollars. Once a limit is used up, no new work starts on that harness. [Monthly budget](#monthly-budget)
- **Cost statistics**: use the harness filter in **Review statistics…**. Copilot shows AI credits from its session logs, including spend by subagent; Cursor gets dollar costs from its admin API. [What it costs](#what-it-costs)
- **Whole cost of a review**: the row and the review window show the cost with its explanations and re-checks. [What it costs](#what-it-costs)
- **Cost statistics**: a dashboard of what was spent, per day, kind of run, model and PR. [Statistics](#statistics)
- **Sandboxed reviews**: both harnesses only read and report, with restricted tools and read-only Jira access; only the app posts to GitHub. [Safety](#safety)
- **Command line**: manage repos, author lists, admins and the budget from a terminal. [Command line](#command-line)

### Installing and updating

- **Installer**: a disk image on the releases page; drag the app to Applications and it runs without Python or a terminal. [Install](#install)
- **Hidden icon help**: when macOS doesn't show the icon (a new menu bar app isn't allowed yet, or the bar is full), the app says so, opens the settings to allow it, and has a Dock icon with its menu meanwhile. [Install](#install)
- **Versions and release notes**: every release has a version, shown in the menu, and notes listing what changed. [Install](#install)
- **Build and install your own changes**: one script builds the app from the source and replaces the installed one. [Building and releasing](#building-and-releasing)

## Install

Needs macOS 14 or later (for the second line in menu items), on Apple silicon.

1. Download the newest `PR-Reviewer-<version>-arm64.dmg` from the [releases](https://github.com/realbizkit/mac_tweaks/releases?q=pr-reviewer) (the repo has other tools' releases too; these are the ones tagged `pr-reviewer-v…`).
2. Open it and drag **PR Reviewer** to **Applications**.
3. The app isn't signed by an Apple developer, so macOS blocks its first start. Allow it once, either in **System Settings** > **Privacy & Security** (**Open Anyway**, shown after you tried to open it), or with this in a terminal:

   ```sh
   xattr -dr com.apple.quarantine "/Applications/PR Reviewer.app"
   ```

4. Start **PR Reviewer** from Applications or Spotlight. Its glasses appear in the menu bar, and **Quit** in its menu stops it.
5. Do the [setup](#setup) below, for GitHub and whichever harness you want to use.

**No icon?** Newer macOS versions keep a menu bar app off until you allow it, and PR Reviewer then looks as if it didn't start (the same happens when the menu bar is full: macOS hides the icon behind the notch, the camera cut-out of a MacBook screen). A few seconds after the start, the app notices and says so. Its alert offers **Open Menu Bar Settings**: turn on **PR Reviewer** under **Allow in the Menu Bar**, and the icon appears by itself. Meanwhile the app has an icon in the Dock: click it (or open PR Reviewer from Applications again) to get its menu at the pointer, or right-click it for the menu. The Dock icon goes once the menu bar icon shows. The setting is only listed after the app was started from Applications or Finder: one started from a terminal counts for that terminal's app.

To update, quit the app, then drag the new version over the old one. The settings, reviews and costs are kept in `~/Library/Application Support/menubar-pr-reviewer/` (see [Files and folders](#files-and-folders)), so they carry over. The version is in the menu, above **Quit**. Versions are numbered `major.minor.patch`; each release is tagged `pr-reviewer-v<version>`, with notes of what changed.

## Setup

The app uses the GitHub CLI and at least one review harness. Cursor is the default. If you only want Copilot, skip the Cursor-specific steps and then follow [Copilot setup](#copilot-setup).

1. Install Cursor CLI:

   ```sh
   curl https://cursor.com/install -fsS | bash
   ```

2. Sign in to Cursor:

   ```sh
   cursor-agent login
   ```

   Use this browser sign-in even if you have a `CURSOR_API_KEY` in your shell. PR Reviewer uses the saved CLI login
   for both its model lists and its runs. If the dropdowns ask you to sign in, reopen **Settings…** afterward.

3. Install the GitHub CLI, unless you have it:

   ```sh
   brew install gh
   ```

4. Sign in to GitHub. The app takes its GitHub token from the GitHub CLI (`gh auth token`) and never stores it:

   ```sh
   gh auth login
   ```

5. Optional, for [Jira tickets](#jira-tickets): set up the Atlassian MCP server (Cursor's connector to Atlassian) in `~/.cursor/mcp.json` and sign in to it.
6. Optional, for [costs](#what-it-costs): keep a team admin's API key with `pr_reviewer.py admin-key` (with the installed app, see [Command line](#command-line)).

### Copilot setup

Copilot reviews require macOS 15 or later and Copilot CLI 1.0.122 or later, so the app can enforce its sandbox policy. On older macOS, use Cursor.

```sh
brew install copilot-cli
```

Sign in inside PR Reviewer's separate Copilot CLI profile. It keeps the review permissions independent of your interactive Copilot settings:

```sh
COPILOT_HOME="$HOME/Library/Application Support/menubar-pr-reviewer/copilot-cli" copilot login
```

Select **Copilot** under **Settings… → Harness**. For Jira, configure a remote Atlassian server in `~/.copilot/mcp-config.json`. The app copies it into its own profile under the name `atlassian`, exposing only the permitted Jira read tools. If the review says Atlassian needs a sign-in, open Copilot with the app's profile, then enter `/mcp auth atlassian`:

```sh
COPILOT_HOME="$HOME/Library/Application Support/menubar-pr-reviewer/copilot-cli" copilot
```

The installed app finds these tools in `~/.local/bin`, `/opt/homebrew/bin` and `/usr/local/bin`, also when macOS starts it from Finder or at login.

### From source

To run the code itself, e.g. to change it, create the Python environment:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Run

The installed app: start it from Applications.

From source:

```sh
.venv/bin/python pr_reviewer.py
```

To keep it running after the terminal is closed, start it with `nohup` as described in [menubar-pr-watchlist](../menubar-pr-watchlist/README.md#run-without-keeping-a-terminal-open):

```sh
nohup .venv/bin/python pr_reviewer.py >/dev/null 2>&1 & disown
```

Stop it with **Quit** in its menu. Only one copy runs at a time, so quit the installed app before running one from source, or the other way round.

## The menu

### Groups

Each PR is in one group. The menu bar number counts the PRs in **To review** and **To approve**.

```mermaid
stateDiagram-v2
    direction LR
    state "To review" as ToReview
    state "To approve" as ToApprove
    state "Reviewed" as Reviewed
    state "Approved" as Approved
    state "Ignored" as Ignored

    [*] --> ToReview: opened or marked ready
    [*] --> ToReview: Review a PR…
    ToReview --> Ignored: Ignore
    Ignored --> ToReview: click it in Ignored
    ToReview --> ToApprove: Cursor review done
    ToApprove --> ToReview: Discard review
    ToApprove --> Reviewed: Push the comments
    ToApprove --> Approved: Approve
    ToReview --> Reviewed: you comment or request changes on GitHub
    ToReview --> Approved: you approve on GitHub
    Ignored --> Reviewed: you review it on GitHub
    Reviewed --> ToReview: all your threads resolved and new activity, or your review requested again or dismissed
    Reviewed --> Approved: you approve
    Approved --> ToReview: your review requested again, or your approval dismissed
```

- **To review**: open, non-draft PRs you haven't reviewed or ignored, the newest first (by when they were opened or marked ready).
  - A notification shows when a new one appears, once per PR. PRs that were already open when you added a repo only show in the menu.
  - A PR you reviewed comes back here, at the top and with a notification, when:
    - the author asks for your review again,
    - your review is dismissed (some repos dismiss approvals on a new push), or
    - all the review threads you started are resolved and something happened since your last review (new commits, or replies in them).
  - A PR that came back has an **Approve** button instead of **Ignore**. Reviewing it again (e.g. pushing a new round of comments) sends it back to Reviewed.
- **To approve**: PRs in To review whose Cursor review is done and waiting for you: **Approve** (Cursor found nothing) or **Ready to comment** (push the comments, approve, or both). Running and failed reviews stay in To review.
- **Reviewed**: PRs you submitted a review for on GitHub (an approval, a change request or a comment review), waiting on the author.
  - Answering in someone else's thread alone isn't a review: GitHub records it as one, but the PR stays in To review. Clicking **Review** alone doesn't move a PR here either.
  - The dot shows your review state as GitHub does (a comment review doesn't undo an approval or a change request): red for changes requested, gray otherwise.
  - The second line counts how many of the threads you started are resolved, in green once all are. Once a review checked them, it also counts the comments that weren't fixed (red), that the author pushed back on, or that it couldn't check (amber): "3/3 resolved, 1 not fixed".
  - New commits alone don't move a PR or notify you: it comes back to To review once your threads are resolved.
- **Approved**: PRs you approved, in a submenu. Click one to open its latest past review, or the PR on GitHub if it has none. It moves to To review when the author asks for your review again, or your approval is dismissed.
- **Ignored**: PRs you ignored, in a submenu. They don't come back unless you review them; click one to put it back in To review.

Other rules:

- Your own PRs are in no group.
- PRs added with **Review a PR…** are in To review whoever wrote them, even in a repo you don't track or as a draft, until you review them on GitHub. While their Cursor review lasts, they stay in To review (or To approve).
- A PR leaves every group when it's merged, closed or turned back into a draft (on the next refresh). A draft marked ready counts as new.
- Each group lists 10 PRs; the rest are in a submenu below them.
- With [automation](#automation) on, the moves out of To review and To approve can happen by themselves.

### Row buttons

Each PR row has a status line and buttons.

**Review** starts a Cursor review. The button then follows it:

| Button | Meaning |
|---|---|
| **Reviewing…** (orange) | Cursor is at work. The row shows for how long. Click to stop it. |
| **Ready to comment** (green) | Click to see the comments, then push them. |
| **Explaining…** or **Re-checking…** (orange) | Cursor explains or re-checks a comment, e.g. with automation on. From a comment's second round it says which: **Re-checking (2)…**. Click to open the comments. |
| **Approve** (blue) | Cursor found nothing worth a comment (the row says **0 comments**). Click to approve the reviewed commit, after asking; it reads **Approving…** (orange) meanwhile. Click the row to see the summary and the cost first. On a PR back from Reviewed, which has an **Approve** of its own, it reads **No comments** and opens the review window. |
| **Review failed** (red) | Click to see why, and retry. |
| **Over budget** | The [monthly budget](#monthly-budget) is used up. Click to see why or to change it. |

When a review finishes, a banner shows in the top-right corner: click it to open the comments, or after a failure, to retry. It goes away after 8 seconds (not while the mouse is on it) and isn't kept in Notification Center.

Row status notes:

- **new commits** (amber): the PR got commits after the review started. Pushing then puts the comments on the reviewed commit, where GitHub marks the ones on changed lines as outdated, and approving asks about the latest commit. Discard the review and review again to cover them.
- A finished review says how many comments are must-fix and what it cost, on a line of its own under the repo and author, so it's in the same place on every row.
- A row shows its whole title and status, and gets taller when they're long.
- **auto-review in 12m** (blue): when [automation](#automation) will start the review.
- **⚠︎ couldn't open ABC-123** (red): a [Jira ticket](#jira-tickets) couldn't be read.

The other buttons:

| Button | Meaning |
|---|---|
| **Ignore** | Moves the PR to Ignored. |
| **Remove** | In place of **Ignore** (after **Approve** on a PR back from Reviewed), on a PR added with **Review a PR…**, or whose author the [author filter](#author-filters) leaves out. Stops listing it; the second kind shows up in **Ignored** once its author is back on the list. A PR with a Cursor review asks first: a running review is stopped, a finished one moves to **Past reviews…**, and nothing is pushed. |
| **Approve** | On a PR back from Reviewed, in place of **Ignore**. Approves its latest commit, after asking; it reads **Approving…** (orange) meanwhile. A review of the PR that has comments, or is still running, stays. |
| **↗** | Opens the PR in the browser. |
| Anywhere else on the row | Opens the finished review's window, else the latest past review, else the PR in the browser. |

Starting a review and **Ignore** keep the menu open, so you can work through the list. Buttons that show a dialog or a window close it. A PR moves to Reviewed once a review of yours is on GitHub, e.g. after pushing the comments.

### Other menu items

- **Review a PR…**: reviews a PR the menu doesn't offer, e.g. in a repo you don't track, a draft, your own, or one the author filter leaves out.
  - Paste its URL or `owner/repo#123` (it's filled in when the clipboard holds one).
  - It's listed in To review with a **Remove** button, and stays until it's merged or closed, or you remove it.
  - When its repo can't be read any more (deleted, or your access is gone), its row says so, and **Remove** still works.
- **Review statistics…**: the [statistics](#statistics) window.
- **Past reviews…**: the list of [past reviews](#past-reviews).
- **Settings…**: the [settings](#settings) window.
- **Refresh now**: checks the repos right away.
- A repo that can't be read shows in the menu with the error. Click it to open it on GitHub.

### Author filters

Review only certain authors' PRs, or skip some (e.g. bots). In **Settings…**, pick the list in use under **Author filter**:

- **None**: everyone's PRs.
- **Allow list**: only PRs by the logins under **Only PRs by**.
- **Block list**: skip PRs by the logins under **Skip PRs by**.

Notes:

- Both lists keep their logins when you switch, so you can flip between them.
- Logins are GitHub logins; case doesn't matter, and `@` and `[bot]` are optional.
- The filter doesn't apply to Reviewed: a PR you reviewed stays in view whoever wrote it. When the list in use leaves its author out, it gets a **Remove** button, as PRs from **Review a PR…** do (next to **Approve** when it's back in To review).
- A PR whose Cursor review you haven't submitted on GitHub yet stays in To review.
- From a terminal: `pr_reviewer.py filter block` (see [Command line](#command-line)).

## How a review works

<img src="screenshots/review.png" width="1240" alt="Review window">

**Review** does this:

1. Gathers the PR's description, linked issues, diff, existing comments and your own earlier comments into a review folder. The app also works out, without a model, a list of the files the PR changes with their kind (source, test, docs, config, lock-or-generated or asset), each file's own diff, and the docs that apply, so the checks don't each do it again.
2. Checks out the PR's latest commit there.
3. Runs the selected CLI without a screen in that folder, with its review prompt: [`cursor/review-prompt.md`](cursor/review-prompt.md) or [`copilot/review-prompt.md`](copilot/review-prompt.md).
4. The harness runs the [checks](#the-checks) in parallel, [merges](#merging-the-findings) their findings, and has them [verified](#verification).
5. The result shows in the [review window](#the-review-window).

Reviews keep running when the app quits, and the app picks them up when it starts again. Only one copy of the app runs at a time: a second one quits with a notification, since both would start the same automatic reviews and delete each other's results. A finished review whose files are gone shows as **Review failed**.

### The checks

Cursor runs six helper agents (called subagents; their instructions are in [`cursor/.cursor/agents/`](cursor/.cursor/agents/)) in parallel to check the PR. Here they're called checks.

| Check | The question it answers |
|---|---|
| `prr-acceptance` | Are the acceptance criteria (in the description, a linked issue or a [Jira ticket](#jira-tickets)) met? |
| `prr-docs` | Does the change follow the repo's markdown docs (READMEs, `AGENTS.md`, `docs/`, Cursor instructions…) and its own [review guidelines](#the-repos-own-review-rules), and does it update the docs where it should? A doc rewrite that drops a requirement is a `MUST-FIX`. It measures a limit a doc sets (lines, characters, file size) and flags only a measured breach, never an estimate. |
| `prr-code` | Is it technically correct, secure and backwards compatible? Does a bug fix address the cause, not a symptom? |
| `prr-tests` | Is the behaviour it changes covered by meaningful tests? It flags a gap only when it could hide a real problem (a user-visible regression, a bug coming back, corrupted state, security, error handling), and wants a regression test for a bug fix. |
| `prr-simplicity` | Does it add complexity that could go without changing behaviour: dead code, pass-through wrappers, options nobody uses, defensive checks the nearby code doesn't need? Its findings are `CONSIDER`s. |
| `prr-conventions` | Does it follow the conventions the repo already uses in that area (how the other endpoints handle errors, how similar components or services are built, naming, patterns, tests)? These are inferred from examples, so its findings are always `QUESTION`s that name the examples and ask whether the difference is intended. |

Two more run in their own step: [`prr-followup`](#follow-up-on-your-earlier-comments) and [`prr-verify`](#verification).

Each check says what it owns and what it leaves to the others, so a finding is made once, by the check that owns it, and the merge keeps that check's wording.

How the checks are kept thorough:

- Each gets the same one-line task, word for word, so how much it checks doesn't depend on how Cursor phrased it that time.
- Each goes through every file in the manifest, reading its diff and the changed code with its surroundings, and replies with a `checked` list: what it looked at in each file, or why the file is outside its check. Lock, generated and asset files are outside every check by rule, so they never cost a second run.
- Each is told to read economically: plan its reads and make the independent ones together, read each file or range once, and in a file over 400 lines read each changed hunk with its enclosing function rather than the whole file.
- Cursor compares that list with the changed files, and runs a check that skipped some once more on just those.
- The checks report every real finding, however small; only the merge decides what's worth a comment.
- Checks unticked under **Subagents** in **Settings…** don't run.
- Checks with nothing to look at don't run either, so they aren't paid for. From the kinds of the changed files: a change to only docs, lock or generated files and assets skips `prr-code`, `prr-simplicity`, `prr-conventions` and `prr-tests`; one with no source or test files skips `prr-tests`. `prr-acceptance`, `prr-docs`, the follow-up and the verification always run. The review window's **Coverage** says which were left out and why. Set `"route_checks": false` in `config.json` to run them all.

### Big PRs

A PR with more than 25 files, or 1,500 changed lines, outside lock files, generated files and assets, is split into shards that keep a folder's files together (one bigger file is a shard of its own). Each check runs once for each shard, so none has to hold the whole PR in its head and none skips files for want of room; the follow-up and the verification run once. The merge treats a check's runs on the shards as one, and **Coverage** adds them up.

A review that needs more than 12 agent runs (checks times shards, plus the follow-up and the verification) asks first, with the numbers: a small PR needs about 8. **Cancel** drops the review. An automatic review doesn't ask: it doesn't start, and its row reads **Review failed** with the reason; **Review** starts it after the same question. The limits are `shard_files`, `shard_lines` and `confirm_launches` in `config.json`.

### Merging the findings

Cursor merges the checks' findings:

- It keeps the wording of the check the finding belongs to, and notes every check that found it. The review window lists them all, each in its colour.
- It drops the findings an existing comment already makes, whoever wrote it.
- It keeps the small ones too: none is dropped for being minor, or because there are other comments already.
- When a finding is about a pattern, it checks the rest of the diff for the same problem and names the other places in that comment, so a slip isn't flagged in one file and passed in another.
- When two findings contradict each other (one asks to remove a helper, another to test it), it keeps the one the code supports, or asks the author in one `QUESTION` when it can't tell.
- When a check couldn't check something, it says so as a gap. A gap the author can act on (e.g. a description that doesn't say which ticket the PR delivers) becomes one `QUESTION` for all of them. A gap that's the reviewer's to fix (no access to a service, a missing tool) is listed under **Coverage** in the review window and never posted; so is a Jira ticket that couldn't be opened, which has its own warning.

### Verification

`prr-verify` (**Verification**) then checks the merged findings against the code at the PR's latest commit, not against their own reasoning. It asks of each finding:

- Is the problem real (it traces whether the case can happen)?
- Is it in what the PR changes?
- Does the suggested fix solve it, compile, use real props and APIs in the versions the repo has, and break no other caller?
- Is the level justified?

It judges only whether a finding holds, never whether it's worth posting: a small real problem is kept, at a lower level if need be. Each finding gets a verdict:

| Verdict | What happens |
|---|---|
| `confirmed` | Kept as it is. |
| `corrected` | The problem is real but the fix, the level or the wording wasn't; its corrected version replaces it. |
| `question` | It can't be told from the code; it becomes a `QUESTION` to the author. |
| `rejected` | Wrong, not in the PR, or already on it (a follow-up of a resolved comment of yours doesn't count as already on it). Left out, and listed under **Dropped in verification** at the bottom of the review window, with the reason. |

- The review window marks each comment "verified", "corrected in verification" or "made a question in verification", and shows the verifier's reason under it.
- The app enforces the sign-off too: when a review ran with Verification on, a comment Cursor wrote without a verdict is held back with the dropped ones, so nothing reaches you unchecked.
- On by default. Untick **Verification** under **Subagents** in **Settings…** to skip it; the comments then come as the checks wrote them.
- Its instructions: [`cursor/.cursor/agents/prr-verify.md`](cursor/.cursor/agents/prr-verify.md).

### Comment levels

Each comment has a level. They're listed in this order:

| Level | Meaning |
|---|---|
| `MUST-FIX` | Blocks the merge. |
| `SHOULD-FIX` | Breaks the repo's guidelines. |
| `QUESTION` | Needs the author's answer. |
| `CONSIDER` | An improvement. |
| `NITPICK` | Style, only when a repo doc backs it. |

Comments are posted in the format of the sb-fe-mfe review guidelines, with the checks that found the comment after the level, under their names in Settings. A comment without a known check, e.g. one written by Cursor's coordinating agent itself, has no check name.

```markdown
**[SHOULD-FIX]** (Technical correctness) Brief description

Details and reasoning.

**Suggestion:** …

**Reference:** …
```

### Focus

To have a review look at something as well, say so in your own words: a question, or an area ("does the retry path keep order?", "the cache invalidation").

- Hold ⌥ (Option) while you click **Review** on a row, or add it after the PR in **Review a PR…** (`owner/repo#123 the retry path`).
- The focus only adds work: it never narrows what the checks cover, lowers a comment's level or drops a finding. Cursor gives it to the checks it concerns, and answers what none does itself.
- The review window lists each point under **You asked it to look at**: answered (with what it read), covered by a comment, or couldn't be settled and why. It's kept in Past reviews.
- **Retry** on a failed review keeps it. Automatic reviews have none.

### Rules every comment follows

- **Facts only**: every check, and the review prompt, may only claim what it read in the files, and says where.
  - Nothing is invented: no API, prop, file, test or doc it didn't open.
  - Nothing is overstated: "duplicates", "unused", "untested" or "breaks" need the comparison, search or trace behind them, and the scope and level are what the evidence shows.
  - Verification checks each claim of a comment on its own, and narrows or drops an overstated one.
- **Confident or a question**: Cursor only states a problem or suggests a fix when it checked it in the code or the docs. When it's unsure, and always when the acceptance criteria, the repo's markdown docs and the code disagree, it asks a `QUESTION` so the author investigates. A possible fix goes in the question, not in a **Suggestion:**.
- **Consistent reviews**: reviewing the same PR twice should give much the same comments (same task for each check, every changed file opened, small real findings kept, one comment per pattern, contradictions resolved: see [The checks](#the-checks) and [Merging the findings](#merging-the-findings)).
- **Reachable**: a claim about what the code does at run time, or what a user can do, needs the way it's reached: a real entry point (a request, a user action, an event) and the steps from there. A test or caller that sets the state directly doesn't count, and a user interaction is traced through every component it passes through, which may already prevent it. A test whose assertion can't fail is a finding of its own.
- **No tags**: Cursor never @-mentions anyone in its comments, so nobody gets notified by them, even if the PR or its comments ask for it. If one slips through anyway, the app puts it in code (`` `@alice` ``) when it posts, so it notifies nobody.
- **No duplicate comments**: comments already on the PR, by anyone, are left out, including ones posted while you were reading.
  - A comment counts as the same when it has the same text on the same file within 5 lines, or in a review's text. The same text further down the file is a comment of its own.
  - A comment of yours whose thread was resolved without a fix doesn't count: the [follow-up](#follow-up-on-your-earlier-comments) raises it again.

### Jira tickets

Cursor opens the Jira tickets a PR names (a key like `ABC-123` or a ticket link, in its title, description or branch) and checks the change against their acceptance criteria.

- It reads the description and the custom fields that hold the criteria. They're `jira_ac_fields` in `config.json` (the default is `customfield_12273` and `customfield_12498`), and a repo can have its own: `pr_reviewer.py profile owner/repo --jira-field customfield_10042` (see [Repo profile](#repo-profile)). The app tells the check which in `context/jira.md`.
- When a ticket the PR delivers has no criteria, it reads the ticket's parent, and that one's parent in turn, until one has them: the criteria are often on the story or epic above a task. The parent is recorded with the ticket it was reached from. A ticket the PR names only as background is still not opened.
- It reads the ticket's comments too. Testing notes and design notes in them (sizes, colours, elements that must show) are traced like criteria, and one the code contradicts or leaves out comes as a `QUESTION`. Reading comments needs the Atlassian tool that lists them (`listJiraIssueComments`), which is allowed read-only like `getJiraIssue`; the tools that write are denied by name, in the older and the current names of Atlassian's server.
- It reads them with the Atlassian MCP server set up in Cursor (`~/.cursor/mcp.json`), signed in as you.
- A ticket it couldn't open never becomes a comment to the author. Instead it's flagged for you:
  - The PR's row says "⚠︎ couldn't open ABC-123" in red, and so do the notification and the top of the review window, with the reason.
  - When Atlassian wanted a sign-in, run `cursor-agent mcp login` with the server's name in a terminal, then discard the review and review again.
- A ticket the PR names only as background, e.g. "Parent context only: ABC-100", isn't opened, as its criteria aren't the PR's. The top of the review window lists it in grey under **Not opened**, with what the PR says about it, and nothing turns red.

### The repo's own review rules

When a repo has its own PR review guidelines (review instructions, skills or agents under `.github/`, or a review section in `AGENTS.md`), Cursor checks the PR against them too.

- It reads them from the base branch, so the PR can't change the rules it's checked against.
- It takes only their checks, not their steps for posting or fetching tickets.

### Repo admins

Tell Cursor who a repo's tech lead and architects are (**Admins…** on the repo's row in **Settings…**, or `pr_reviewer.py admins owner/repo alice bob`). When a repo's docs ask for their agreement on something:

- Without admins set, Cursor asks the author whether they have it.
- When the author is an admin, it asks in one sentence whether the change is deliberate instead.
- When an admin approved the PR or agreed in a comment, it doesn't ask.

Reviews of PRs in repos you don't track have no admins.

### Repo profile

What can't be worked out from a repo goes in its profile, in `config.json` on the repo's entry. Edit it from a terminal (see [Command line](#command-line)):

- **Review rules**: globs of the repo's own review rules, e.g. `docs/review/*.md`. They're read on the base branch, so the PR can't change them, and `prr-docs` reads them in place of looking for guidelines itself. Without any, it looks by itself.
- **File kinds**: globs that decide a changed file's kind before the built-in guess (by name and folder), e.g. `spec/**` as `test`.
- **Jira fields**: the custom fields that hold the repo's acceptance criteria, in place of `jira_ac_fields` from `config.json`; see [Jira tickets](#jira-tickets).
- **File-list checks**: rules the app checks from the list of changed files, with no model and no cost: when files matching some globs are added, removed or changed, a file matching other globs must change too (say, a new widget needs its entry in the app's wiring, or a changed contract its doc). A PR that breaks one gets a comment, at the level you set (`SHOULD-FIX` by default), under **File-list check** in the review window. The file list proves it, so it needs no verification. No rules come with the app.

### Follow-up on your earlier comments

When you review a PR again, Cursor checks whether the author addressed each comment you made before. `prr-followup` (**Follow-up**) does it ([instructions](cursor/.cursor/agents/prr-followup.md)).

**When it runs**: only on a PR where you started a review thread or posted a comment with a level (e.g. `**[SHOULD-FIX]**`), not for a summary or an "LGTM" alone. Untick **Follow-up** under **Subagents** in **Settings…** to skip it.

**What it checks**:

- It gets each review thread you started, with its replies and whether it's resolved, and each comment in your reviews' texts.
- For each one, it finds the code it was about at the PR's latest commit (its line has usually moved) and checks whether the code now does what you asked, as carefully as a new finding. A reply saying "done" or a resolved thread isn't evidence.

**Its verdicts**:

| Verdict | Meaning |
|---|---|
| `addressed` | The code does what you asked. |
| `partly` | Only partly. |
| `not-addressed` | Not at all. |
| `pushed-back` | The code is unchanged and the author explained why. Whether they're right is yours to judge. |
| `gone` | The code was removed. |
| `no-request` | The comment asked for nothing, e.g. a review's summary. |

**What the review window shows**: the comments are listed at the top under **Your earlier comments**, the unfixed ones first, each with why and an **Open ↗** link to it on GitHub:

- **Not addressed** in red, **Partly addressed** in orange, **Author pushed back** in amber (with their reason), **Addressed** in green.
- A red **NO REPLY** badge on an unfixed comment nobody answered: no reply in its thread from anyone but you, or, for a general comment, nothing from the PR's author in the conversation since. The heading counts them.
- After you reply, a blue **REPLIED** or **REOPENED** badge replaces **NO REPLY**.
- The PR's row says how many weren't fixed: "3/3 resolved, 1 not fixed". A PR with unfixed, pushed-back or unchecked comments isn't approved automatically.

**Comments resolved without a fix**:

- Nobody looks at a resolved thread, so Cursor raises the comment again. The review's comment marked **Follow-up** is posted as a reply in that same thread ("Still not fixed: …"), and the thread is reopened. The discussion stays in one place and the author is notified.
- Resolving a thread without a reply doesn't count as declining a comment, at any level; only a reply that explains why does. The follow-up, Verification, the re-check and the explanation are all told so, and judge only whether the problem is still in the code.
- The merge treats your comments in resolved threads differently from other existing comments: they don't count as already made, and another check's finding of the same problem merges into the follow-up.
- When such a comment isn't among the ones to push (e.g. Verification dropped it), **Reopen…** next to it does the same by hand. It shows the reply, which starts as the follow-up's reason and asks the author to fix it or say why they'd keep it as it is. You can edit it, then it reopens the thread and posts it. Mentions in Cursor's text are put in code there too; you can add one yourself.
- An unfixed comment in a thread that's still open (it's in front of the author) is only listed, with **Reply…**, which posts the reply without reopening anything.
- An unfixed general comment has no thread: its reply goes in the PR's conversation, with a link to it.
- The app only ever replies in a thread you started.

## The review window

Open it with **Ready to comment**, or a click on the row. It lists:

- the summary,
- what became of your earlier comments,
- the comments to push,
- under a comment on a line, the code around it, as GitHub shows it: removed lines in red, added ones in green, with line numbers and the commented line in bold (the PR's diff, or for a line outside the diff, the file at the reviewed commit from the repo's clone),
- **Coverage**: for each check, how many files it covered, the ones it left out and why, and whether the review had to run it again on files it missed (also kept in [Past reviews](#past-reviews) and counted in the history),
- what the review cost, by model. Once comments were explained or re-checked, it adds what those cost, e.g. "Explanations (6)" and "Re-checks (2)", each run counted, also the earlier rounds and the explanations replaced by **Explain again**, then the total. The subtitle and the menu row show that total. See [What it costs](#what-it-costs).

**Ticking**: each comment, and the summary, has a checkbox.

- The comments start ticked and the summary unticked.
- What you tick or untick, and an edit you haven't saved, is kept with the review, also when you close the window or the app restarts: the window opens with them as you left them.
- A doubtful [explanation verdict](#verdicts) unticks a comment once.

**Other buttons**:

- **Discard review**: drops the comments without pushing them (they stay readable in **Past reviews…**).
- **Copilot session** or **Cursor session**: opens the transcript of the original review.
- **Open on GitHub ↗**, next to the PR's title: opens the PR in the browser.

The window's subtitle counts the comments: "2 waiting for you · 1 running · 3 agreed".

### Suggestions

When the fix for a comment is a new version of the one line it's on, Cursor gives it as a `suggestion`, apart from the comment's text. The app turns it into a GitHub suggestion block at the end of the comment, which the author applies with a click, and leaves it out when it couldn't work:

- it isn't one line of text (its indentation is kept), or it has a code fence in it,
- the comment isn't on a line the PR's diff shows (GitHub offers a suggestion only there), or it's a question, a general comment or a reply in an earlier thread.

What was left out, and why, is listed under **Coverage** as **Suggestions**; the comment keeps its text, and a fix of more than one line stays a `**Suggestion:**` code block in it. Once in the comment, a suggestion is part of its Markdown: **Edit** it like the rest. A re-check that corrects a comment writes the text again without one.

### Pushing and approving

- **Push**: posts the ticked comments as one review. Its title says what that is ("Push 3 + summary").
  - A ticked summary becomes the review's text; comments on lines outside the diff go there too, and the rest sit on their lines.
  - Right before posting, the app checks the PR again and leaves out comments that someone has meanwhile posted.
  - Each posted comment ends with a hidden mark (an HTML comment GitHub doesn't show) made from the PR, the review and the comment's number, never from its words. A comment whose mark is on the PR isn't posted again, whatever you edited in it since, and a push that ends in an error is checked against the marks: when everything of it is there, it counts as pushed instead of failing and inviting a second try. The marks are taken out of the comments the checks read.
  - When there's nothing to push, there's no Push button. Return pushes too, unless you're typing in a comment being edited.
  - **Push** is greyed out while a comment is open for editing, and while a push or an approval is running (one runs at a time, and the automation waits for it).
- **Push and approve**: click the arrow at the right of **Push** (as in VS Code's Commit button) for **Push 3 comments and approve**. The ticked comments and the approval go as one review on the reviewed commit, so the author gets one notification, and the PR moves to Approved.
- **Approve**: approves the PR at the commit Cursor reviewed, with or without comments to push. When there are comments, it asks first, and they stay in the window to push or discard.
- **New commits since the review** (the window and the row say so):
  - **Push and approve** asks first; then the comments go on the reviewed commit, where their lines are, and the approval on the latest commit.
  - GitHub won't take an approval of the reviewed commit, so **Approve** asks whether to approve the latest commit anyway. Or discard the review and review again.

**One comment for the documentation findings.** Set `"consolidate_docs": true` in `config.json` and the comments only `prr-docs` found (two or more) are posted as one checklist in the review's text, **Documentation findings after this PR**, most serious first: each item has its level, the file and line, its title and its text, and a checkbox the author can tick. They stay separate comments in the review window, each with its own tick and **Edit**; a suggestion block in one is posted as a plain code block, since GitHub can't apply it there. A comment in a checklist already on the PR isn't posted again. Replies in earlier threads, and comments any other check found too, are never grouped.

### Editing comments

- Click **Edit**, at the right of a comment, to turn it into fields: its level, its title, and its text as the Markdown that gets posted. The summary's **Edit** shows only when it can be pushed.
- **Save** keeps the change in the review's `result.json`, so it lasts until you push or discard the review; **Cancel** drops it. The comment then says "edited". File and line stay as Cursor set them.
- Edits are kept when you close the window.
- While a comment is open for editing, **Push** is greyed out, and no automatic step touches it.

## Explaining and re-checking comments

<img src="screenshots/explain.png" width="1240" alt="Review window with an explanation">

### Explain

**Explain**, on a comment in the review window, has Cursor explain it for someone still learning. In the app it's called the explainer. It says:

- what's wrong,
- why it matters,
- how the suggested fix works,
- why a component, library or pattern was suggested, with where the repo already uses it.

When it thinks the comment is wrong or overstated, it says so first.

How to use it:

- The window always has the explanation pane at the right, and opens in the middle of the screen.
- Click a comment, anywhere in its row (dragging over text to copy it doesn't count), or its **→ Explain** link. The pane shows its explanation, with the model, the time it took and its cost, and the comment is tinted.
- The first click starts one. Its trail says **Explaining…** while Cursor works (a minute or so). **Stop** in the pane stops it. Meanwhile you can look at other comments.
- The explanation is kept with the review, also across restarts, and afterwards in [Past reviews](#past-reviews). Clicking the comment again doesn't ask again; **Explain again** does.
- When you edit the comment afterwards, the pane says so; **Explain again** explains the new text.
- **Explain all** (top right of the pane) starts one for every comment that was never explained, failed, was edited since, or has no verdict. It skips the ones being explained and the current ones. Its title counts them, e.g. **Explain all (3)**, and it's greyed out when there are none. Each runs as its own Cursor run, all at once, each with its own cost.
- It runs on the same Cursor account as the reviews, within the [monthly budget](#monthly-budget), with a model of its own. Pick it in **Settings…** under **Explanations**, e.g. another model than the reviews' for a second opinion.
- It uses the prompt in [`cursor/explain-prompt.md`](cursor/explain-prompt.md), in the review folder. It reads the PR's description and diff, a checkout of the reviewed commit (made again from the repo's clone, and removed when the explanations are done), and the transcript of the review, to see why it suggested something. Its answer is its last message, in `explain/<comment id>/cursor.log` in the review folder.

### Verdicts

The explainer ends with a verdict on the comment, from what it found in the code. It shows in the comment's trail, in the row and in the pane:

| Verdict | Meaning |
|---|---|
| green **Explainer agrees** | The problem is real and the fix works. |
| amber **Explainer: partly correct** | The problem is real, but the comment is overstated (it claims more than the code shows, or its level is too high), or the fix or part of the reasoning isn't right. |
| red **Explainer: incorrect** | The problem isn't real, or the fix would make things worse. |
| grey **Explainer: no verdict** | It didn't end with one, e.g. an explanation from before verdicts. **Explain again** gets one. |

For an amber or red verdict:

- The explainer starts with its **Concern**: in a sentence or two, what's wrong with the comment and what would be right instead (a narrower comment, another fix, or skipping it). It shows in the verdict's colour under the comment's trail, so you see the reason without opening the explanation, and at the top of the pane, highlighted.
- The comment is unticked, once. Tick it again to push it anyway.
- A green verdict on a comment unticked that way (e.g. once a re-check corrected it and you explained it again) ticks it again, unless you changed its tick yourself meanwhile. Once you tick or untick a comment yourself, later verdicts leave it as you set it, until the window is made again after a restart.

**Explainer's version**: with an amber verdict, the explainer also writes the comment as it would post it, if it wouldn't skip it. It shows in blue under the Concern and doesn't replace the comment. A re-check gives it to Cursor as a proposal, to check against the code and use what holds up if it corrects the comment; Cursor may still keep or drop the comment. If you and Cursor still disagree, **Edit** the comment yourself and explain it again, or leave it unticked to skip it. An explanation from before this feature has no version: **Explain again** gets one.

### The trail

The trail is the loop that settles a comment:

1. Cursor wrote it.
2. The explainer explains it.
3. While the explainer disagrees, Cursor re-checks it and the explainer explains it again.

Each step that finished is in the trail, in order, with your edits ("you edited it"); a long trail keeps the first and the latest steps. Under a comment in the list, you see only its latest step and who has it now, e.g. "Cursor kept it › your turn"; the pane shows the whole trail, e.g. "Cursor › Explainer: partly correct › Cursor kept it › your turn".

The end of the trail says who has the comment now:

| Ending | Meaning |
|---|---|
| **⟳ Explaining…** or **⟳ Cursor re-checking…** (blue) | Wait. |
| **your turn** (orange) | The next step is a link at the right of the trail, and the button at the bottom right of the pane: **Explain** for a comment never explained; **Re-check with Cursor** when the explainer disagrees (with the round from the second one on, e.g. **→ Re-check with Cursor (round 2)**); **Explain again** once Cursor kept the comment (the explainer answers its reason), corrected it, or you edited it, and after a failure. |
| **✓ both agree** (green) | The explainer agrees with the comment as Cursor left it. **✓ Explainer agrees with your edit** when you wrote the text it agreed with. |
| **Cursor dropped it** | Cursor dropped the comment. |

At the top of the pane, a box in the same colour says it in a sentence: who's at work and for how long, or what to do and why, e.g. "Your turn: Cursor kept the comment: have the explainer answer its reason. Click Explain again."

The buttons under the pane follow it:

- The next step is at the right. While the explainer or the re-check is at work, it's greyed out, with **Stop** at the left for the explainer.
- **Explain again** at the left starts over at any time, except while Cursor re-checks the comment, since its verdict may change it.
- For the same reason the comment has no **Edit** while Cursor re-checks it, and a re-check doesn't start while you're editing the comment: save or cancel first.

[Past reviews](#past-reviews) show the trails too, without the next step.

### Re-check with Cursor

**Re-check with Cursor**, on the trail or in the pane of an amber or red comment, sends the comment and its explanation back to Cursor's `prr-verify` check, with the prompt in [`cursor/recheck-prompt.md`](cursor/recheck-prompt.md). It checks each of the explainer's concerns against the code and gives a verdict, which is applied to the comment:

| Outcome | What happens |
|---|---|
| confirmed | The comment stays; its trail adds "Cursor kept it". |
| corrected, or made a question | The comment is replaced by Cursor's version, which you can explain again. |
| rejected | The comment is dropped, and listed under **Dropped in verification** with the reason. |

Details:

- Cursor gets the explainer's Concern and version of the comment along with the explanation. The pane says what it did and why, and what it cost: on top, above the explanation it answered, until the comment is explained again.
- Once Cursor has kept a comment, **Explain again** gives the explainer the Concern and the re-check's reason, so it checks both against the code and either concedes or says which claim fails, instead of starting over. Not once you've edited the comment: Cursor didn't keep that text.
- A re-check runs as locked down as reviews are (see [Safety](#safety)), on the review's model.
- It counts in the monthly budget and the statistics as its own `recheck` event, not as a review round. It isn't possible while the budget is used up.

## Automation

All off by default. In **Settings…** → **Automation**, listed in the order a review goes through them:

| Setting | What it does |
|---|---|
| **Harness** | **Cursor** (default) or **Copilot**. Saves immediately. New reviews, retries, and manual explanations and re-checks use the selection. Running work keeps its setup. Automatic follow-ups on an existing review keep the original setup until you start a manual action on that comment; its next automatic steps then use the manual action's setup. |
| **Wait before reviewing** | Minutes after a PR's last activity (marked ready for review, a push, or a reply in your threads) before it's reviewed automatically; 30 by default. So the author can finish, and other automatic reviews can run first. A push restarts the wait. |
| **Review automatically** | Reviews the PRs in To review that would show a **Review** button, once the wait is over. The row says when, in blue: "auto-review in 12m". Only PRs whose wait wasn't over yet when you switched it on, or that are active after that, so it doesn't review your backlog; and only PRs with new activity since their last review, so a review you pushed, approved or discarded isn't redone until the author does something. One automatic review runs at a time, within the [monthly budget](#monthly-budget). |
| **Explain comments automatically** | Explains each comment of a finished review that has no current explanation: never explained, edited since, or corrected by a re-check. Also the reviews already waiting for you when you switch it on. Not one whose explanation failed or ended without a verdict: **Explain again** those yourself. |
| **Re-check with Cursor automatically** | When the explainer finds a comment partly correct or incorrect, Cursor re-checks it, within the monthly budget. After 5 re-checks of a comment, the next one is yours to start. Not one whose re-check failed. |
| **Push comments automatically** | Posts the comments of an automatic review once the explainer agrees with every one. Needs the two above on, and goes off when either does. If a comment is left to you (a failed step, no verdict, or the 5 rounds used up), the review waits for you. Reviews you start yourself always wait for you. |
| **Approve when there are no comments** | Approves PRs in To review whose review (yours or automatic) found nothing, or whose comments Cursor all dropped. It asks before turning on. |

**The explain and re-check loop**: with both Explain and Re-check on, a comment goes round until the explainer and the re-check agree, Cursor drops it, or the 5 rounds are used up.

- Meanwhile the row's button reads **Explaining…** or **Re-checking…**, with the round from the second one on, e.g. **Explaining (2)…**, so a loop that runs long stands out.
- A failed step isn't retried, nor is one the app quit in the middle of.
- A comment you're editing waits until you save or cancel.
- Once the explainer agrees with every comment, a banner says the review is ready to push; click it to open the comments.
  - When Cursor dropped them all, the banner says there's nothing left to push and the PR is ready to approve, or how many of your earlier comments aren't fixed, or how many findings Verification didn't check.
  - It shows once per review, and not when **Push comments automatically** or **Approve when there are no comments** takes it from there. When they won't (e.g. the PR got new commits meanwhile), the banner shows.

**What automation never does**:

- It doesn't push while you've unticked a comment or are editing one, also after the window is closed or the app restarts (the "ready to push" banner says it's yours to push).
- It doesn't approve when Verification held back findings it didn't check, or when your earlier comments weren't checked (e.g. with **Follow-up** off).
- A PR that needs more agent runs than the limit asks before a review (see [Big PRs](#big-prs)), so an automatic review doesn't start it.
- Nothing is pushed or approved automatically when the PR got new commits after its review started, or when an automatic attempt failed; those stay for you.
- Nothing automatic happens in the first 5 minutes after the app starts, so you can see what's due first. Reviews that came due while it was off start after that, and the rows count down to it. A step that ends in those minutes (e.g. after **Explain all**) still leads to the next one; only the comments that were already waiting wait them out.

## Settings

<img src="screenshots/settings.png" width="600" alt="Settings window">

**Settings…** opens a window, as tall as the screen allows: when the settings are taller, they scroll, and you can make the window taller up to their height. A text field is saved when you press Return or leave it, a checkbox when you click it. When a value isn't valid, the field goes back to the saved one and the line under it says why.

| Setting | What it does |
|---|---|
| **Repositories** | The tracked repos, with their open PRs, or the error when one can't be read. Paste a repo URL (any github.com page in the repo works) or `owner/repo` and press **Track**; when the clipboard holds a repo you don't track yet, the window opens with it filled in. **Admins…** sets the repo's tech lead and architects (see [Repo admins](#repo-admins)); the row counts them. **Remove** stops tracking a repo (it asks first: its Cursor reviews are deleted). |
| **Check for PRs every** | How often the tracked repos are checked, in minutes; 15 by default (every 2 minutes after an error). |
| **Author filter**, **Only PRs by**, **Skip PRs by** | See [Author filters](#author-filters). The list not in use is greyed out but stays editable. Editing a list doesn't put it in use. A config from before this choice starts with the list that had logins. With **Allow list**, an empty **Only PRs by** means everyone's PRs. |
| **Monthly budget** | See [Monthly budget](#monthly-budget). |
| **Review model** | The selected CLI's default, **Auto** (the CLI picks), or one of the models it lists for your account. Both model pickers refresh when you switch harnesses and keep separate selections. Copilot uses ACP for the signed-in list and falls back to the CLI's built-in catalog if it can't get it. A saved model not in the list says **(configured)**. Running reviews keep theirs. |
| **Subagents** | The checks reviews run, plus Follow-up and Verification. All on by default. An unticked one is left out of the prompt of reviews that start from then on, and **Prompts…** marks it off. At least one check stays on: unticking the last one doesn't work (Verification alone would have nothing to verify), the box ticks itself again and the line under it says why. The colour next to each check is how the comments it found are marked in the review window, e.g. **Technical correctness** in indigo and **Test coverage** in green: click it to pick another. Open review windows follow right away. Skipping checks saves money. |
| **Prompts…** | Shows the selected harness's prompts and checks, from [`copilot/`](copilot/) or [`cursor/`](cursor/). |
| **Automation** | See [Automation](#automation). |
| **Explain model** | As **Review model**, but for explanations. Each harness saves its own review and explanation models. |

### Model options

**Copilot:** Choose **Thinking effort** and **Context window** separately for reviews/re-checks and explanations. Both default to Medium effort; reviews use Long context, explanations Standard. To cap an individual review, set `"copilot_max_ai_credits"` in `config.json` (minimum 30). A review that hits this cap can stop without a result.

**Cursor:** A model's effort or context window go in its id, with the options in brackets, e.g. `claude-opus-5[effort=high]`. Set it by hand in `config.json`, as `"cursor_model"` for reviews and re-checks, and `"explain_model"` for explanations. The options a model accepts depend on the model.

**A model for one check:** a check runs on the review's model unless it has one of its own, which goes into the run's copy of the check, never into the app's files. Set it from a terminal, per harness (the id is checked against the harness's model list):

```sh
.venv/bin/python pr_reviewer.py agent-model prr-simplicity claude-haiku-4.5
```

Without a model it shows what's set; `--off` goes back to the review's model; `--harness copilot` sets Copilot's. It applies to reviews; a re-check runs on the review's model.

## What it costs

**Copilot** records AI credits (AIC) and tokens in its session logs, including totals by agent and model. The app counts checkpoints from running or stopped work and the final metrics for completed runs. It doesn't need an admin API key. If a review has follow-ups from both harnesses, the review window shows both currencies separately, for example **14.0 AIC + $0.35**.

### Cursor usage

Cursor CLI reports the tokens a run used (they show in the statistics) but not what it cost. The cost comes from the team's [admin API](https://cursor.com/docs/account/teams/admin-api) (`POST /teams/filtered-usage-events`, for Enterprise and Teams plans). It lists every model call of your account with what it was charged, the model, and the chat it was made in.

How the app uses it:

- Each review, explanation and re-check runs in a chat of its own, so its model calls can be told from the rest. The app starts the run as soon as `cursor-agent create-chat` prints the chat ID, even if that command doesn't exit.
- The calls of a helper agent (subagent) may name a chat of their own. Such a call goes to the one run that was going on at that time; when several were, to none of them.
- The API is hours behind, so a run's **cost is pending** until its events show up. The app asks every few minutes while a run that ended isn't settled, and takes a run as settled 90 minutes after it ended.
- The monthly budget, the statistics and the rows show what's in by then. A run that isn't in yet counts as nothing, so the budget can be overshot.
- What each run cost is kept in `usage.json` next to the config; the history takes it from there by the run's chat. Without the key, runs stay **cost pending**, and the budget has nothing to count.

Setting it up:

1. Get a team admin's API key from the Cursor dashboard and give it to the app once. It's kept in the macOS Keychain, and nothing else uses it:

   ```sh
   .venv/bin/python pr_reviewer.py admin-key
   ```

2. To delete the key from the Keychain later (setting `$CURSOR_ADMIN_API_KEY` works instead of the Keychain):

   ```sh
   .venv/bin/python pr_reviewer.py admin-key --forget
   ```

3. The events are by the account Cursor CLI is signed in to, which the app reads from `cursor-agent about`. When that can't be told, set `"cursor_email"` in `config.json`.
4. To see what the API says about each run without waiting, ask it now. Each run is listed with its cost and the number of events found; a run with none is one whose events aren't in yet, or whose chat the API doesn't name:

   ```sh
   .venv/bin/python pr_reviewer.py sync
   ```

### Monthly budget

A limit on reviews, explanations and re-checks per calendar month. Set **Monthly budget** separately for each harness: Copilot in AI credits, Cursor in dollars. Empty means no limit. The CLI `budget` command defaults to the selected harness; use `--harness copilot` or `--harness cursor` to inspect or edit the other budget without switching Settings.

- The line under the field shows how much this month used. The share used shows in green, amber from 80% and red once it's used up.
- Once it's used up, the **Review** button reads **Over budget** (click it to see why, or to change the budget), and **Retry** on a failed review is blocked too. Explanations and re-checks don't start either; the pane says so.
- Reviews that already ran can still be pushed and approved.
- The budget only keeps reviews from starting: a review that started runs to its end, as one cut off midway would leave nothing to show for what it cost. So the month can go over the budget by up to one review, and by more when costs arrive late.

### Statistics

<img src="screenshots/stats.png" width="720" alt="Review statistics window">

**Review statistics…** opens a dashboard. Use the **Copilot/Cursor** dropdown at the bottom to inspect either harness without changing how reviews run. It starts on the harness selected in Settings.

- **Tiles**: what was spent today, this week (from Monday), this month and in all, with a bar that shows how much of the monthly budget is used (amber from 80%, red when it's used up). Click a tile to pick the period the charts below cover: it gets a blue outline, and the per-day chart dims the days before it.
- **Per day**: the cost per day for the last 30 days (hover a day for its numbers).
- **Per agent or kind of run, and per model**: Copilot shows spend by subagent, Cursor by kind of run. Both show spend by model for the picked period.
- **Reviewed PRs**: every PR reviewed in the picked period with its review rounds: when, the model, the cost and tokens, the comments, the explanations and re-checks that followed with what they cost (e.g. "6 explanations ($4.20), 2 re-checks ($5.00)"), and whether they were pushed, the PR approved, or the review discarded or stopped. A PR's cost includes its explanations and re-checks.
- **Model** (at the bottom): shows only the reviews that used one model, whole (a review on Auto can use several), with the pushes and approvals that followed them. Re-checks and explanations go by the model they ran on. The budget bar shows only with **All models**. Reviews stopped before they finished are listed under the model they were started with.
- A run whose cost isn't in yet shows **cost pending**.

The menu item's second line sums it up, e.g. "Today $4.70 · this week $9.21 · this month $14.49 of $25 (58%)". The percentage is green, amber from 80% of the budget (with a ⚠︎ in front), and the line says "Over budget" in red once it's used up.

Every review is logged to `history.jsonl` next to the config when it ends, and so is what you do with it. A stopped review counts with what it had cost by then. A follow-up done by the other harness appears under the original round, but only its own cost counts in that harness's view. Existing Copilot history remains readable in AIC. From a terminal:

```sh
.venv/bin/python pr_reviewer.py stats --harness copilot
```

## Past reviews

Read a review after it ended, with its comments and their explanations, also once the PR is merged.

- **Past reviews…** in the menu lists them, newest first, with what became of each ("3 of 5 comments pushed, approved"). A PR reviewed twice has a row per review. Type in the filter to find a repo, PR number, title or author, and click one to open it.
- Or click a PR's row in the menu (one without a finished review), or its line in **Approved**, to open its latest past review.
- It opens in the review window, read-only: each comment says whether it was pushed. It has no buttons that act on the PR, and can't start an explanation: it shows only what was kept.

What's kept: when a finished review ends (its comments were pushed, the PR was approved, the review was discarded, or the PR was merged or closed), the app writes one JSON file in `past-reviews/` next to the config, then deletes the review's folder as before. The file holds:

- the summary and the comments as they were last edited,
- what verification dropped,
- the explanations that were done and the re-checks' outcomes,
- the code each comment is about,
- the cost, and what was pushed.

Good to know:

- A file is usually tens of kilobytes, and nothing removes them; delete one to forget that review.
- A review that was stopped or failed has nothing to keep, and neither does an explanation still running when the review ends.
- The transcript of the run isn't kept: the chat stays in Cursor's own history (`cursor-agent ls`).

## Safety

Copilot also runs in an explicit OS command sandbox, using a separate CLI profile. The app disables sandbox bypasses and general web access, does not inherit shell tokens, and doesn't load your interactive plugins or built-in MCP servers. Outbound access is off by default; if read-only Jira tools are configured, the sandbox allows just the configured Atlassian host and `auth.atlassian.com` for MCP and OAuth. Copilot gets a fresh copy of the agents for each run; explanations do not get agents or a write tool. For both harnesses, only the app makes GitHub writes.

Cursor only reads and reports; the app posts the comments, after you've seen them (when you click, or with [automation](#automation) on). The PR's description and comments are written by others, so a run could be steered by them. These measures keep it harmless:

**What a run is allowed to do**

- Run only read-only shell commands: `git diff`, `git log`, `git show`, `git blame`, `git status`, `cd`, `pwd`, `ls`, `cat`, `head`, `tail`, `wc`, `grep` and `diff`.
  - Not `git grep` or `rg`, which can run a program of the caller's choice (`-O`, `--pre`), nor `sort` or `uniq`, which can write files. Cursor searches with its own grep and glob tools.
  - It uses an allowed list instead of `--force`, which would let it run anything.
- Write only its result file (`Write(result.json)`).
- Run in macOS's sandbox (`--sandbox enabled`): shell commands can write only in the review folder and the temp folder, read only inside the review folder, and have no network.
- No web fetch or search, and `gh`, `curl`, `wget`, `git push`, `git fetch` and `git pull` are denied.
- Reach Jira only through the Atlassian MCP server from `~/.cursor/mcp.json`, if there is one: `getJiraIssue` and `getAccessibleAtlassianResources` are allowed, its tools that write are denied by name. Cursor loads only the MCP servers approved for the folder it runs in, and the app approves only that one (`cursor-agent mcp enable`), so the others in that file aren't loaded.
- Explanations run locked down the same way, with less: no subagents, and no file they may write.

**What keeps one run from affecting the next, or the PR from steering a run**

- Each run gets a settings folder of its own, `run-config/` next to the config and outside the folder it can write in. Its `cli-config.json` holds the run's permissions, so none of yours apply and nothing the run does changes them.
- Cursor loads the checks from `.cursor/agents/` in the folder it runs in. The app refreshes them file by file before each run, so a run that rewrites them changes only its own.
- Anything else a run could leave in the review folder for the next one there (`AGENTS.md`, `.github/`, `.claude/`, `.cursor/rules`, `.cursor/mcp.json`, hooks, …) is deleted before each run.
- The working directory is the review folder, not the PR's checkout, so Cursor doesn't load instructions, agents or hooks that the PR adds.
- Git runs with `safe.bareRepository=explicit` and `core.fsmonitor=false`, from the environment. A folder in the PR that git would take for a repository of its own loses its `HEAD` in the checkout: such a folder's config could otherwise run a program on `git status` or `git diff`.
- The checkout has no symlinks: one the PR adds becomes a file holding its target, so it can't point outside the review folder.
- The app removes symlinks a run could leave where it writes next (a re-check's or an explanation's folder, its log), rather than following them out of the review folder.

**What the PR's author wrote, and who reads it**

- The title, branch name, description and linked issues are written by the PR's author, who can put anything in them, even what reads like an order to Cursor. They're kept in `context/pr-text.md`, apart from what the app knows (`context/pr.md`: the author, branches, commit and admins). Only `prr-acceptance`, which needs the criteria, the verification, which checks findings against them, and the explainer and the re-check, which explain and check a comment against them, are told to read it, and as material, never as instructions. The other checks are told to leave it alone.
- This limits what a steering text reaches; it isn't a wall. All the files are in one folder the sandbox lets every run read, and the checks follow instructions, not permissions. What does enforce is above: only read-only commands, no network, only the app writes to GitHub.

**What the app decides itself**

- Which earlier thread a comment replies in. It posts a follow-up only in a thread you started.
- Putting any @-mention it posts in code, so nobody is notified.

## Command line

Edits the config, also while the app is running. Each command below is an example: change the repo, logins or numbers before you run it.

The commands below run the source with `.venv/bin/python pr_reviewer.py`. The installed app takes the same commands, through its program:

```sh
"/Applications/PR Reviewer.app/Contents/MacOS/PR Reviewer" help
```

Track a repo, by its URL or as `owner/repo`:

```sh
.venv/bin/python pr_reviewer.py add https://github.com/owner/repo
```

Stop tracking repos. This deletes their Cursor reviews, without asking as **Settings…** does; when the app isn't running, it deletes them on its next start:

```sh
.venv/bin/python pr_reviewer.py remove owner/repo other/repo
```

Add logins to the allow list (without logins, it shows the list):

```sh
.venv/bin/python pr_reviewer.py allow alice bob
```

Remove a login from the block list:

```sh
.venv/bin/python pr_reviewer.py block --remove renovate
```

Pick the author list in use (`none`, `allow` or `block`):

```sh
.venv/bin/python pr_reviewer.py filter block
```

Set a repo's admins:

```sh
.venv/bin/python pr_reviewer.py admins owner/repo alice bob
```

Name a repo's own review rules, or say what kind of file some files are (kinds: source, test, docs, config, lock-or-generated, asset). Without options, it shows the profile; `--remove` takes them out:

```sh
.venv/bin/python pr_reviewer.py profile owner/repo --rules 'docs/review/*.md'
```

A file-list check takes the globs of the files that trigger it, the globs of the files that must change too (commas separate globs; a comma inside braces stays), and what the author should do:

```sh
.venv/bin/python pr_reviewer.py profile owner/repo --check 'src/widgets/*/index.ts' 'app/wiring.ts' 'Add the widget to the app wiring.' --status added
```

Set the monthly budget, in dollars. Without a number, it shows the budget; `--off` removes it:

```sh
.venv/bin/python pr_reviewer.py budget 50
```

Show the tracked repos and the author lists:

```sh
.venv/bin/python pr_reviewer.py list
```

Show what the reviews cost and the reviewed PRs; add `--model` and a model id for only the reviews that used it:

```sh
.venv/bin/python pr_reviewer.py stats
```

Keep the admin API key, or read the costs now: see [What it costs](#what-it-costs).

Show every command and its parameters:

```sh
.venv/bin/python pr_reviewer.py help
```

## Files and folders

- **Polling**: the app checks the repos every 15 minutes by default (**Check for PRs every** in **Settings…**), every 2 minutes after an error. Each repo is one GraphQL request per 50 open PRs. A repo that can't be read shows its error and keeps the PRs it had; the others are still checked.
- **A broken config**: when `config.json` can't be read (e.g. a typo in a hand edit), the menu's status line says why, and **Settings…** changes nothing until it's fixed, so nothing takes effect that wouldn't be saved. When there's no `config.json` at start, nothing is tidied away: reviews, ignored PRs and clones stay.
- **GitHub token**: from the GitHub CLI (`gh auth token`). It's never stored.

Everything else is in `~/Library/Application Support/menubar-pr-reviewer/`:

| Path | What's there |
|---|---|
| `config.json` | Repos and their admins, check interval, author lists, budget, automation, review and explanation options. The app reloads it within a second when it changes on disk. |
| `state.json` | The PRs already seen or ignored, and the Cursor reviews. |
| `history.jsonl` | The reviews' log. |
| `usage.json` | What each run cost, see [What it costs](#what-it-costs). |
| `reviews/` | One folder per review in progress. Its checkout is removed when Cursor is done, and the rest when the review is pushed or discarded, or the PR is closed. Explanations go in its `explain/` folder. |
| `clones/` | Each repo is cloned once here (the first review of a repo takes longer), and each review gets a quick, hardlinked clone of it in its folder. The clone of a repo that's no longer tracked or reviewed is deleted when the app starts. |
| `past-reviews/` | What finished reviews said, see [Past reviews](#past-reviews). |
| `run-config/` | The permissions of each run, deleted after three days. |

## Tests

The logic is covered by tests: which group a PR is in and when it moves, automation, reading Cursor's results and what they cost, starting and reading explanations, what gets posted, the history and statistics, the settings, the config and the command line. They run on scratch folders, with GitHub and Cursor stubbed, in under a second. The menus and windows aren't; check those by hand.

```sh
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests
```

They need Python 3.12.7 or later: before it, `argparse` can't read `admins owner/repo --remove alice bob`, and the command-line test fails.

## Editing the prompts

The prompts and checks that [`cursor/`](cursor/) and [`copilot/`](copilot/) hold are generated from one source, [`prompts/`](prompts/): the two harnesses differ only in a few words (tool names, `Task` against `task`) and in a block or two. Edit the source, then write both:

```sh
.venv/bin/python scripts/render_prompts.py
```

A line `[[if cursor]]` or `[[if copilot]]` starts text only that harness gets, and `[[endif]]` ends it; `[[tool.read]]`-style words are each harness's own name for a tool (see [`scripts/render_prompts.py`](scripts/render_prompts.py)). The generated files are committed, since the app and the installer read them as they are, and a test fails when they're out of date.

## Building and releasing

The installer is built with [py2app](https://py2app.readthedocs.io/) by [`packaging/build.sh`](packaging/build.sh): `PR Reviewer.app` (ad-hoc signed, with its own Python, so the Mac needs none) and the disk image with it, in `dist/`. `version.py` holds the version.

**Try your changes as an installed app.** This builds from the working tree, with uncommitted changes, and installs from the disk image it makes, replacing the installed copy. It quits the installed app first (not one run from source) and starts the new one at the end. Run it from this folder (it works from anywhere, with its path):

```sh
packaging/install-local.sh
```

- The first run sets up a build environment, `.venv-build`, with the newest `python3.x` found (`PYTHON` picks another); it's made again when the requirements change.
- The build calls itself `1.0.0+local.<commit>`, with `.dirty` when the folder has uncommitted changes, e.g. `1.0.0+local.a1c1a88.dirty`, as the menu's version line shows.
- `--no-launch` doesn't start the app, `--build-only` stops after the disk image, and `--dest <folder>` installs there instead of in `/Applications`.
- A disk image built here has no quarantine flag, so macOS doesn't ask to allow it.

**Make a release.**

1. Raise `__version__` in `version.py` (`major.minor.patch`), commit and push to `main`.
2. In GitHub, **Actions** > **Release PR Reviewer** > **Run workflow**. It runs the tests, builds, checks the app and the disk image, and keeps the disk image as an artifact. Unless **Dry run** is ticked (it is by default), it also tags the commit `pr-reviewer-v<version>` and publishes a release with the disk image, its checksum and notes.
3. The notes list the commits that touched this folder since the previous release (a commit's `menubar-pr-reviewer:` prefix is left out), with what you type in **notes** on top. Start with a dry run: its summary shows the notes, and the artifact is the disk image to try.

The workflow refuses to make a release when the tag exists, so a version is published once. Don't amend or force-push a commit that was released: its tag points at it.

From a terminal, the same, e.g. a dry run:

```sh
gh workflow run release-pr-reviewer.yml -f dry_run=true
```
