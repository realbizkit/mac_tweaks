"""The app's version, the single source for the app, the build, the release workflow and the tests.

A release is a bump of __version__ in a commit, then the "Release PR Reviewer" workflow, which tags it
pr-reviewer-v<version>."""
import os
import plistlib
import sys

__version__ = "1.0.0"


def full_version():
    """What this build calls itself: __version__, or for a build from the working tree (install-local.sh), the longer
    string its Info.plist keeps in CFBundleVersion, e.g. 1.0.0+local.ab12cd3.dirty. Running from source, __version__."""
    plist = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), os.pardir, "Info.plist")
    try:
        with open(plist, "rb") as f:
            build = plistlib.load(f).get("CFBundleVersion")
    except (OSError, ValueError):
        return __version__
    return build if isinstance(build, str) and build.startswith(__version__) else __version__
