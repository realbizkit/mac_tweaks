"""Writes the notes of a PR Reviewer release, as Markdown, to stdout.

The repo commits straight to main, so GitHub's own notes (which list pull requests) would be empty. These list the
commits that touched the tool since the previous release instead:

    release_notes.py --version 1.2.0 --dmg PR-Reviewer-1.2.0-arm64.dmg --sha256 <hash> \
        --repo realbizkit/mac_tweaks [--notes "Text for the top"]
"""
import argparse
import os
import subprocess
import sys

TOOL = "menubar-pr-reviewer"
TAG_PREFIX = "pr-reviewer-v"
README = "https://github.com/realbizkit/mac_tweaks/tree/main/menubar-pr-reviewer#readme"


def git(repo_dir, *args):
    out = subprocess.run(["git", "-C", repo_dir, *args], capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {out.stderr.strip()}")
    return out.stdout


def previous_tag(repo_dir, version):
    """The newest release tag before this version's, among those HEAD contains; None for the first release."""
    tags = git(repo_dir, "tag", "--merged", "HEAD", "--list", TAG_PREFIX + "*", "--sort=-v:refname").split()
    return next((t for t in tags if t != TAG_PREFIX + version), None)


def commits(repo_dir, since):
    """[(full hash, subject)] of the commits touching the tool, newest first, since a tag or (None) all of them."""
    args = ["log", "--no-merges", "--pretty=format:%H%x00%s"]
    if since:
        args.append(f"{since}..HEAD")
    out = git(repo_dir, *args, "--", f":(top){TOOL}")  # from the repo's root, wherever repo_dir is in it
    return [tuple(line.split("\0", 1)) for line in out.splitlines() if line]


def clean(subject):
    """A commit's subject as a line of the notes: the tool's name prefix is left out."""
    for prefix in (TOOL + ": ", TOOL + " "):
        if subject.startswith(prefix):
            subject = subject[len(prefix):]
    return subject[:1].upper() + subject[1:]


def render(version, repo, dmg, sha256, history, previous, notes=""):
    lines = []
    if notes.strip():
        lines += [notes.strip(), ""]
    lines.append("## What's new")
    if previous is None:
        lines.append("First packaged release.")
    elif not history:
        lines.append(f"No changes to the app since {previous[len(TAG_PREFIX) - 1:]}.")
    else:
        for sha, subject in history:
            lines.append(f"- {clean(subject)} ([`{sha[:7]}`](https://github.com/{repo}/commit/{sha}))")
    if previous:
        lines += ["", f"[All changes](https://github.com/{repo}/compare/{previous}...{TAG_PREFIX}{version})"]
    lines += [
        "",
        "## Install",
        "",
        f"1. Download `{dmg}` below, open it and drag **PR Reviewer** to **Applications**.",
        "2. The app isn't signed by an Apple developer, so macOS blocks its first start. Allow it once, either in "
        "**System Settings > Privacy & Security** (**Open Anyway**), or with:",
        "",
        "   ```sh",
        '   xattr -dr com.apple.quarantine "/Applications/PR Reviewer.app"',
        "   ```",
        "",
        "3. Start **PR Reviewer**. It needs macOS 14 or later on Apple silicon, and the Cursor CLI and GitHub CLI "
        f"signed in: see the [README]({README}).",
        "",
        f"SHA-256 of `{dmg}`: `{sha256}`",
    ]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True, help="the release's version, e.g. 1.2.0")
    parser.add_argument("--repo", required=True, help="owner/name on GitHub, for the links")
    parser.add_argument("--dmg", required=True, help="the file name of the disk image")
    parser.add_argument("--sha256", required=True, help="its SHA-256")
    parser.add_argument("--notes", default="", help="text to put at the top")
    parser.add_argument("--git-dir", default=os.path.dirname(os.path.abspath(__file__)), help="somewhere in the repo")
    args = parser.parse_args(argv)
    previous = previous_tag(args.git_dir, args.version)
    sys.stdout.write(render(args.version, args.repo, args.dmg, args.sha256, commits(args.git_dir, previous), previous,
                            args.notes))


if __name__ == "__main__":
    main()
