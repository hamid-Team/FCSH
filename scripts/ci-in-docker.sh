#!/usr/bin/env bash
# ci-in-docker.sh -- run this repository's CI steps on this machine, exactly
# as GitHub runs them, without installing anything into the host.
#
# Why this exists: every CI failure in this project was found by reproducing
# the workflow in a container rather than guessing from the red badge. The
# host has packages the runner does not, so a local `make check` can pass
# while CI fails. This runs the runner's environment.
#
#   ./scripts/ci-in-docker.sh                 # all steps, from HEAD
#   ./scripts/ci-in-docker.sh --worktree      # include uncommitted changes
#   ./scripts/ci-in-docker.sh --keep          # keep the temp export
#
# Exit code 0 only if every step passes.
#
# Requires Docker. On a disk with little free space, see the note at the end
# of docs/DOCKER.md: the apt install needs about 1.5 GB inside the layer.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE="ubuntu:24.04"
WORKTREE=0
KEEP=0
for arg in "$@"; do
    case "$arg" in
        --worktree) WORKTREE=1 ;;
        --keep)     KEEP=1 ;;
        -h|--help)  sed -n '2,18p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done

command -v docker >/dev/null || { echo "SKIP  docker not installed"; exit 0; }

TMP="$(mktemp -d /tmp/ci-export-XXXXXX)"
# The container is root, so its .venv is root-owned; try plain rm, fall back
# to sudo, and never fail the run over cleanup.
cleanup() {
    [ "$KEEP" -eq 1 ] && return 0
    rm -rf "$TMP" 2>/dev/null || sudo rm -rf "$TMP" 2>/dev/null || {
        echo "   note: could not remove $TMP (root-owned); remove it with sudo" >&2
    }
}
trap cleanup EXIT

# Export the tree. `git archive HEAD` matters: copying the working directory
# carries build artefacts (the PDF, .aux files, .venv) that mask failures the
# real clone would hit.
cd "$ROOT"
if [ "$WORKTREE" -eq 1 ]; then
    echo "== exporting the working tree (including uncommitted changes)"
    tar -c --exclude=.git --exclude=.venv --exclude=__pycache__ . | tar -x -C "$TMP"
else
    echo "== exporting HEAD ($(git rev-parse --short HEAD))"
    git archive HEAD | tar -x -C "$TMP"
fi

# Build the image once and reuse it. Installing TeX Live takes about seven
# minutes and 1.5 GB; with --rm on every run that cost is paid every time.
IMAGE_TAG="fcsh-ci:latest"
echo "== runner image: $IMAGE_TAG (from $IMAGE)"
if ! docker image inspect "$IMAGE_TAG" >/dev/null 2>&1; then
    echo "== building $IMAGE_TAG (first run: downloads 1.5 GB of TeX, 15 minutes here)"
    docker build -q -t "$IMAGE_TAG" -f "$ROOT/scripts/Dockerfile.ci" "$ROOT/scripts" >/dev/null \
        || { echo "FAIL  could not build the image"; exit 1; }
    echo "== image built; later runs reuse it"
else
    echo "== using cached $IMAGE_TAG"
fi

docker run --rm -v "$TMP":/repo -w /repo "$IMAGE_TAG" bash -c '
set -o pipefail
pass=0; fail=0
r() { if eval "$2" >/dev/null 2>&1; then printf "  OK    %s\n" "$1"; pass=$((pass+1));
      else printf "  FAIL  %s\n" "$1"; fail=$((fail+1)); fi; }

r "Build the thesis"             "make thesis"
r "Build companion documents"    "make docs"
r "Dependencies declared once"   "make deps-check"
r "Gate 1 -- build"              "bash scripts/check_build.sh"
r "Gate 2 -- errata"             "python3 scripts/errata_index.py --check"
r "Gate 3 -- repository"         "bash scripts/verify.sh"
r "Install test dependencies"    "python3 -m venv .venv && .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q --group test"
r "Unit tests with coverage"     ".venv/bin/python -m pytest tests/ --cov --cov-report=term-missing"
r "Compile and smoke-test"       "make test"
r "PDF artifact present"         "test -s thesis/thesis_unified.pdf"

# The container ran as root, so remove what it created before exiting:
# otherwise the export leaks root-owned files the host cannot delete.
# .hypothesis is the one that bites: pytest-hypothesis writes its example
# database as root and it is not caught by a .venv-only cleanup.
rm -rf .venv .hypothesis __pycache__ code/__pycache__ code/sdr/__pycache__ \
       scripts/__pycache__ tests/__pycache__ .pytest_cache .coverage 2>/dev/null
find . -name "*.aux" -o -name "*.log" -o -name "*.toc" | xargs rm -f 2>/dev/null

echo
if [ "$fail" -eq 0 ]; then echo "== all $pass steps passed"; else echo "== $fail of $((pass+fail)) failed"; fi
exit "$fail"
'
rc=$?
[ "$KEEP" -eq 1 ] && echo "== export kept at $TMP"
exit $rc
