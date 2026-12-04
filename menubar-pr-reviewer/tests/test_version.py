"""The version, the PATH a Finder-launched app needs, and the build's self-check."""
import os
import plistlib
import re
import subprocess
import sys

import pytest

import cursor_review
import pr_reviewer as m
import version

TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_version_is_semver():
    assert re.fullmatch(r"\d+\.\d+\.\d+", version.__version__)


def test_from_source_the_version_is_plain():
    assert version.full_version() == version.__version__


def bundle(tmp_path, monkeypatch, build):
    """A fake app bundle whose Info.plist has this CFBundleVersion, and whose executable is running."""
    contents = tmp_path / "PR Reviewer.app" / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    with open(contents / "Info.plist", "wb") as f:
        plistlib.dump({"CFBundleVersion": build}, f)
    monkeypatch.setattr(sys, "executable", str(contents / "MacOS" / "PR Reviewer"))


def test_a_local_build_names_itself_in_full(tmp_path, monkeypatch):
    bundle(tmp_path, monkeypatch, f"{version.__version__}+local.ab12cd3.dirty")
    assert version.full_version() == f"{version.__version__}+local.ab12cd3.dirty"


def test_a_build_of_another_version_is_not_believed(tmp_path, monkeypatch):
    bundle(tmp_path, monkeypatch, "0.0.1+local.ab12cd3")  # a stale plist next to some other executable
    assert version.full_version() == version.__version__


def test_the_version_option_prints_it():
    out = subprocess.run([sys.executable, os.path.join(TOOL_DIR, "pr_reviewer.py"), "--version"],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0
    assert out.stdout.strip() == f"PR Reviewer {version.__version__}"


def test_the_menu_shows_the_version(app):
    app._render_menu(*app._groups())
    titles = list(app.menu.keys())
    assert f"PR Reviewer {version.__version__}" in titles
    assert titles.index(f"PR Reviewer {version.__version__}") == titles.index("Quit") - 1


def test_path_gets_the_tool_folders_it_lacks(tmp_path, monkeypatch):
    local, brew = tmp_path / ".local" / "bin", tmp_path / "brew"
    local.mkdir(parents=True)
    brew.mkdir()
    monkeypatch.setattr(m, "TOOL_PATHS", (str(local), str(brew), str(tmp_path / "missing")))
    env = {"PATH": f"/usr/bin:{brew}"}
    m.extend_path(env)
    assert env["PATH"] == f"/usr/bin:{brew}:{local}"  # in order, once each, only the folders that exist


def test_path_is_made_when_there_is_none(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "TOOL_PATHS", (str(tmp_path),))
    env = {}
    m.extend_path(env)
    assert env["PATH"] == str(tmp_path)


def test_the_self_check_passes_on_the_source(capsys):
    m.self_check()
    assert capsys.readouterr().out.strip() == f"PR Reviewer {version.__version__}: OK"


def test_the_self_check_names_what_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(cursor_review, "PROMPT_PATH", str(tmp_path / "review-prompt.md"))
    with pytest.raises(SystemExit) as e:
        m.self_check()
    assert "review-prompt.md" in str(e.value)
