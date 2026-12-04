"""The release notes: the commits touching the tool since the previous release tag, on a scratch git repo."""
import importlib.util
import os
import subprocess

import pytest

TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("release_notes", os.path.join(TOOL_DIR, "packaging", "release_notes.py"))
rn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rn)  # not `import packaging.release_notes`: pip has a package of that name

ARGS = dict(version="1.1.0", repo="acme/mac_tweaks", dmg="PR-Reviewer-1.1.0-arm64.dmg", sha256="abc123")


@pytest.fixture
def repo(tmp_path):
    """A repo with the tool's folder and another tool's. commit(folder, subject) adds a commit touching one."""
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    counter = iter(range(1000))

    def commit(folder, subject):
        (tmp_path / folder).mkdir(exist_ok=True)
        (tmp_path / folder / "f.txt").write_text(str(next(counter)))
        git("add", "-A")
        git("commit", "-q", "-m", subject)

    commit.git = git
    commit.path = str(tmp_path / rn.TOOL)  # somewhere inside the repo, not its root
    os.makedirs(commit.path, exist_ok=True)
    return commit


def notes(repo, **overrides):
    previous = rn.previous_tag(repo.path, "1.1.0")
    return rn.render(**{**ARGS, **overrides}, history=rn.commits(repo.path, previous), previous=previous)


def test_the_first_release_lists_no_commits(repo):
    repo(rn.TOOL, "menubar-pr-reviewer: first thing")
    text = notes(repo)
    assert "First packaged release." in text
    assert "first thing" not in text
    assert "All changes" not in text


def test_lists_the_tools_commits_since_the_last_release_without_the_prefix(repo):
    repo(rn.TOOL, "menubar-pr-reviewer: before the release")
    repo.git("tag", "pr-reviewer-v1.0.0")
    repo(rn.TOOL, "menubar-pr-reviewer: show the cost in the row")
    repo("menubar-timer", "menubar-timer: not this one")
    repo(rn.TOOL, "fix a crash on start")
    text = notes(repo)
    assert "- Show the cost in the row ([`" in text
    assert "- Fix a crash on start ([`" in text
    assert "before the release" not in text
    assert "not this one" not in text
    assert "menubar-pr-reviewer:" not in text
    assert text.index("Fix a crash") < text.index("Show the cost")  # newest first
    assert "(https://github.com/acme/mac_tweaks/commit/" in text
    assert "[All changes](https://github.com/acme/mac_tweaks/compare/pr-reviewer-v1.0.0...pr-reviewer-v1.1.0)" in text


def test_the_previous_release_is_the_newest_by_version_not_by_name(repo):
    repo(rn.TOOL, "a")
    repo.git("tag", "pr-reviewer-v1.9.0")
    repo(rn.TOOL, "b")
    repo.git("tag", "pr-reviewer-v1.10.0")
    repo.git("tag", "timer-v9.0.0")  # another tool's
    repo(rn.TOOL, "c")
    assert rn.previous_tag(repo.path, "1.11.0") == "pr-reviewer-v1.10.0"
    assert [s for _, s in rn.commits(repo.path, "pr-reviewer-v1.10.0")] == ["c"]


def test_the_release_being_made_is_not_its_own_previous(repo):
    repo(rn.TOOL, "a")
    repo.git("tag", "pr-reviewer-v1.0.0")
    repo(rn.TOOL, "b")
    repo.git("tag", "pr-reviewer-v1.1.0")  # e.g. the workflow was run again after tagging
    assert rn.previous_tag(repo.path, "1.1.0") == "pr-reviewer-v1.0.0"


def test_no_commits_since_the_last_release(repo):
    repo(rn.TOOL, "a")
    repo.git("tag", "pr-reviewer-v1.0.0")
    repo("menubar-timer", "something else")
    assert "No changes to the app since v1.0.0." in notes(repo)


def test_the_text_for_the_top_comes_first(repo):
    repo(rn.TOOL, "a")
    assert notes(repo, notes="  Needs the new Cursor CLI.  ").startswith("Needs the new Cursor CLI.\n\n## What's new")


def test_the_install_part_names_the_file_and_the_checksum(repo):
    repo(rn.TOOL, "a")
    text = notes(repo)
    assert "Download `PR-Reviewer-1.1.0-arm64.dmg`" in text
    assert "SHA-256 of `PR-Reviewer-1.1.0-arm64.dmg`: `abc123`" in text
    assert 'xattr -dr com.apple.quarantine "/Applications/PR Reviewer.app"' in text
