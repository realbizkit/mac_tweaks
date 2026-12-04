#!/bin/sh
# install-local.sh: builds PR Reviewer from the working tree (uncommitted changes included) and installs it from the
# disk image it makes, replacing the installed copy. For testing a change the way a user gets it.
#
#   install-local.sh [--no-launch] [--build-only] [--dest FOLDER]
#
#   --no-launch   install, but don't start the app
#   --build-only  build the disk image into dist/ and stop
#   --dest        install in FOLDER instead of /Applications (e.g. a scratch folder)
#
# Environment: PYTHON, the Python to make the build environment with (default: the newest python3.x on PATH).
set -eu

tool=$(cd "$(dirname "$0")/.." && pwd)
name="PR Reviewer"
dest=/Applications
launch=1
build_only=0

while [ $# -gt 0 ]; do
    case $1 in
        --no-launch) launch=0 ;;
        --build-only) build_only=1 ;;
        --dest)
            [ $# -ge 2 ] || { echo "--dest needs a folder" >&2; exit 2; }
            dest=$2
            shift
            ;;
        -h | --help)
            sed -n '2,/^set -eu/p' "$0" | sed '$d; s/^# \{0,1\}//'
            exit 0
            ;;
        *) echo "Unknown option: $1 (see --help)" >&2; exit 2 ;;
    esac
    shift
done

say() { printf '\n==> %s\n' "$*"; }

# --- the build environment: .venv-build, remade when the requirements or the Python change ---

if [ -z "${PYTHON:-}" ]; then
    for candidate in python3.13 python3.12 python3.11 python3; do
        if command -v "$candidate" >/dev/null 2>&1; then
            PYTHON=$(command -v "$candidate")
            break
        fi
    done
fi
[ -n "${PYTHON:-}" ] || { echo "No python3 found" >&2; exit 1; }

venv="$tool/.venv-build"
stamp=$( (cat "$tool/requirements.txt" "$tool/requirements-build.txt"; "$PYTHON" -V) | shasum | cut -d' ' -f1)
if [ ! -x "$venv/bin/python" ] || [ "$(cat "$venv/.stamp" 2>/dev/null)" != "$stamp" ]; then
    say "Setting up the build environment with $("$PYTHON" -V)"
    rm -rf "$venv"
    "$PYTHON" -m venv "$venv"
    "$venv/bin/pip" install -q --upgrade pip
    "$venv/bin/pip" install -q -r "$tool/requirements.txt" -r "$tool/requirements-build.txt"
    echo "$stamp" >"$venv/.stamp"
fi

# --- the build, named for the commit and for uncommitted changes in the tool's folder ---

base=$("$venv/bin/python" -c "import sys; sys.path.insert(0, '$tool'); import version; print(version.__version__)")
build="$base+local"
if sha=$(git -C "$tool" rev-parse --short HEAD 2>/dev/null); then
    build="$build.$sha"
    [ -z "$(git -C "$tool" status --porcelain -- . 2>/dev/null)" ] || build="$build.dirty"
fi

say "Building PR Reviewer $build"
PYTHON="$venv/bin/python" PR_REVIEWER_BUILD_VERSION=$build "$tool/packaging/build.sh" >/dev/null
dmg=$(ls "$tool"/dist/*.dmg)
echo "$dmg"
if [ "$build_only" -eq 1 ]; then
    exit 0
fi

# --- the app's processes, found by path: the installed copy's, or a dev instance run from source ---

processes() { # processes <path prefix>: the PIDs of processes whose command starts with it
    ps -axo pid=,command= | while read -r pid command; do
        case $command in "$1"*) echo "$pid" ;; esac
    done
}
dev_instance() { ps -axo command= | grep -q '[p]r_reviewer\.py'; }

app="$dest/$name.app"
running=$(processes "$app/Contents/MacOS/")
if [ -n "$running" ]; then
    say "Quitting the installed $name"
    # shellcheck disable=SC2086  # a PID per word
    kill $running 2>/dev/null || true
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        [ -z "$(processes "$app/Contents/MacOS/")" ] && break
        sleep 1
    done
    # shellcheck disable=SC2046
    [ -z "$(processes "$app/Contents/MacOS/")" ] || kill -9 $(processes "$app/Contents/MacOS/") 2>/dev/null || true
fi

# --- the install, from the disk image ---

say "Installing into $dest"
mkdir -p "$dest"
mount=$(mktemp -d)
cleanup() {
    hdiutil detach -quiet "$mount" 2>/dev/null || hdiutil detach -quiet -force "$mount" 2>/dev/null || true
    rmdir "$mount" 2>/dev/null || true
    rm -rf "$dest/.$name.app.new"
}
trap cleanup EXIT
hdiutil attach -quiet -nobrowse -readonly -mountpoint "$mount" "$dmg"
[ -d "$mount/$name.app" ] || { echo "$dmg has no $name.app" >&2; exit 1; }
ditto "$mount/$name.app" "$dest/.$name.app.new"  # a failed copy leaves the old app in place
rm -rf "$app"
mv "$dest/.$name.app.new" "$app"

codesign --verify --deep --strict "$app"
"$app/Contents/MacOS/$name" --self-check
echo "Installed $app"

if [ "$launch" -eq 0 ]; then
    exit 0
fi
if dev_instance; then
    echo "A copy run from source (pr_reviewer.py) is running, and only one copy can run at a time." >&2
    echo "Quit it, then start the installed one:  open \"$app\"" >&2
    exit 0
fi
say "Starting $name"
open "$app"
