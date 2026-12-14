"""py2app configuration for PR Reviewer.app. Run through build.sh, from the tool's folder, not by hand."""
import os
import sys

from setuptools import setup

sys.path.insert(0, os.getcwd())
import version  # noqa: E402

# build.sh gives a build from the working tree its own name, e.g. 1.0.0+local.ab12cd3.dirty
build = os.environ.get("PR_REVIEWER_BUILD_VERSION") or version.__version__
assert build.startswith(version.__version__), f"{build} isn't a build of {version.__version__}"

OPTIONS = {
    "iconfile": "packaging/PRReviewer.icns",
    "resources": ["cursor", "copilot"],  # both runners find their prompts and agents through $RESOURCEPATH
    "excludes": ["pytest", "tkinter", "unittest", "test", "pip", "setuptools", "wheel"],
    "plist": {
        "CFBundleName": "PR Reviewer",
        "CFBundleDisplayName": "PR Reviewer",
        "CFBundleIdentifier": "io.github.realbizkit.pr-reviewer",
        "CFBundleShortVersionString": version.__version__,
        "CFBundleVersion": build,
        "LSMinimumSystemVersion": "14.0",
        "LSUIElement": True,  # a menu bar app: no Dock icon
        "NSHumanReadableCopyright": "mac_tweaks, https://github.com/realbizkit/mac_tweaks",
    },
}

setup(
    name="PR Reviewer",
    app=["pr_reviewer.py"],
    options={"py2app": OPTIONS},
)
