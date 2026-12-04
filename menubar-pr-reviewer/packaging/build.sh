#!/bin/sh
# build.sh: builds "PR Reviewer.app" and its disk image from the working tree, into menubar-pr-reviewer/dist/:
#   dist/PR Reviewer.app
#   dist/PR-Reviewer-<version>-<arch>.dmg and the same with .sha256
#
# The Python that runs it needs requirements.txt and requirements-build.txt (install-local.sh and the release
# workflow set that up). Environment:
#   PYTHON                      the Python to build with (default: python3)
#   PR_REVIEWER_BUILD_VERSION   what the build calls itself, e.g. 1.0.0+local.ab12cd3 (default: version.py's)
#   CODESIGN_IDENTITY           a signing identity; without one the app is signed ad hoc
set -eu

cd "$(dirname "$0")/.."
python=${PYTHON:-python3}
version=$("$python" -c 'import version; print(version.__version__)')
build=${PR_REVIEWER_BUILD_VERSION:-$version}
arch=$(uname -m)
name="PR Reviewer"
app="dist/$name.app"
dmg="dist/PR-Reviewer-$build-$arch.dmg"

rm -rf build dist
PR_REVIEWER_BUILD_VERSION=$build "$python" packaging/setup.py py2app --bdist-base build --dist-dir dist >build.log 2>&1 || {
    tail -40 build.log >&2
    echo "The build failed; the full log is in $PWD/build.log" >&2
    exit 1
}

# the app's own files, tidied: py2app leaves byte-code of the build's Python beside them
find "$app" -name '__pycache__' -prune -exec rm -rf {} +

identity=${CODESIGN_IDENTITY:--}
if [ "$identity" = "-" ]; then
    codesign --force --deep --sign - "$app"
else
    codesign --force --deep --options runtime --timestamp --sign "$identity" "$app"
fi
codesign --verify --deep --strict "$app"

stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
ditto "$app" "$stage/$name.app"
ln -s /Applications "$stage/Applications"
hdiutil create -quiet -volname "$name" -srcfolder "$stage" -fs HFS+ -format UDZO -ov "$dmg"
(cd dist && shasum -a 256 "$(basename "$dmg")" >"$(basename "$dmg").sha256")

echo "$app"
echo "$dmg"
