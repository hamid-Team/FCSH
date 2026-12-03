#!/usr/bin/env bash
# make_repository.sh -- copy the thesis repository to a new location.
#
# Copies exactly the committed working tree (74 tracked files), the git
# history, and the two symlinks (thesis/sources/code, thesis/sources/data). LaTeX build
# artefacts are not copied: a fresh clone regenerates them.
#
#   ./make_repository.sh                          # -> ~/drone_repos_final
#   ./make_repository.sh /some/where              # -> /some/where
#
# The destination must not exist, or must be an empty directory. Pass
# --force to delete and replace an existing directory.
#
# Exit codes: 0 success, 1 usage/environment error, 2 destination problem.
set -uo pipefail

# ---------------------------------------------------------------- defaults --
DEST_DEFAULT="$HOME/drone_repos_final"
# This script lives in <repo>/scripts/, so the repository root is its parent.
# Resolve symlinks first so running through a link still finds the root.
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
SRC_DEFAULT="$(dirname "$SCRIPT_DIR")"
FORCE=0

# ------------------------------------------------------------------ output --
if [ -t 1 ]; then
    RED=$'\033[31m' GRN=$'\033[32m' YEL=$'\033[33m' DIM=$'\033[2m' RST=$'\033[0m'
else
    RED='' GRN='' YEL='' DIM='' RST=''
fi
say()  { printf '%s\n' "$*"; }
ok()   { printf '  %sOK%s    %s\n'   "$GRN" "$RST" "$1"; }
bad()  { printf '  %sFAIL%s  %s\n'   "$RED" "$RST" "$1"; }
note() { printf '  %snote%s  %s\n'   "$YEL" "$RST" "$1"; }
hdr()  { printf '\n%s== %s%s\n' "$DIM" "$1" "$RST"; }
die()  { bad "$1"; exit "${2:-1}"; }

# -------------------------------------------------------------------- args --
DEST="$DEST_DEFAULT"
for arg in "$@"; do
    case "$arg" in
        -h|--help)
            sed -n '2,17p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        --force) FORCE=1 ;;
        -*) die "unknown option: $arg" 1 ;;
        *)  DEST="$arg" ;;
    esac
done

# Expand a leading ~ and make the path absolute without requiring it to exist.
case "$DEST" in
    "~")   DEST="$HOME" ;;
    "~/"*) DEST="$HOME/${DEST#\~/}" ;;
esac
case "$DEST" in
    /*) ;;
    *)  DEST="$(pwd)/$DEST" ;;
esac

SRC="$SRC_DEFAULT"

# --------------------------------------------------------------- preflight --
hdr "Preflight"

command -v git >/dev/null 2>&1 || die "git is not installed" 1
ok "git found: $(git --version)"

git -C "$SRC" rev-parse --git-dir >/dev/null 2>&1 \
    || die "source is not a git repository: $SRC" 1
ok "source is a git repository"

# The root must contain the deliverable, not just be any git directory.
# Without this, pointing at the wrong level fails much later and confusingly.
for must in thesis/thesis_unified.pdf thesis/sources/thesis_unified.tex; do
    [ -e "$SRC/$must" ] || die "source does not look like the thesis repository (missing $must): $SRC" 1
done
ok "source contains the thesis deliverables"

# Refuse to copy a repository with uncommitted changes: the copy would either
# lose them or silently differ from the source.
if [ -n "$(git -C "$SRC" status --porcelain)" ]; then
    die "source has uncommitted changes; commit or stash them first:
$(git -C "$SRC" status --short | head -5)"
fi
ok "source working tree is clean"

TRACKED=$(git -C "$SRC" ls-files | wc -l)
[ "$TRACKED" -gt 0 ] || die "source repository has no tracked files" 1
ok "$TRACKED tracked files"

# Every tracked file must exist on disk: a tracked-but-missing file (for
# example a broken symlink target) would produce an incomplete copy.
missing=0
while IFS= read -r f; do
    [ -e "$SRC/$f" ] || [ -L "$SRC/$f" ] || { note "tracked but missing: $f"; missing=$((missing+1)); }
done < <(git -C "$SRC" ls-files)
[ "$missing" -eq 0 ] || die "$missing tracked file(s) missing on disk" 1
ok "every tracked file is present"

# Symlinked directories must resolve, or the thesis will not find code/data.
link_count=0
for l in $(find "$SRC" -type l -not -path "$SRC/.git/*"); do
    if [ ! -e "$l" ]; then
        die "broken symlink in source: ${l#$SRC/} -> $(readlink "$l")" 1
    fi
    link_count=$((link_count+1))
done
ok "$link_count symlink(s), all resolving"

# Destination must be absent, empty, or replaceable.
if [ -e "$DEST" ]; then
    if [ -d "$DEST" ] && [ -z "$(ls -A "$DEST" 2>/dev/null)" ]; then
        ok "destination exists and is empty: $DEST"
    elif [ "$FORCE" -eq 1 ]; then
        note "destination exists; --force given, it will be replaced: $DEST"
    else
        die "destination already exists and is not empty: $DEST
       remove it, choose another path, or re-run with --force" 2
    fi
else
    ok "destination does not exist yet: $DEST"
fi

DEST_PARENT=$(dirname "$DEST")
[ -d "$DEST_PARENT" ] || { mkdir -p "$DEST_PARENT" || die "cannot create $DEST_PARENT" 1; }
[ -w "$DEST_PARENT" ] || die "no write permission in $DEST_PARENT" 1
ok "destination parent is writable: $DEST_PARENT"

# Enough space? Use the tracked file sizes as a conservative estimate.
NEED_KB=$(git -C "$SRC" ls-files -z | xargs -0 du -ck 2>/dev/null | tail -1 | awk '{print $1}')
NEED_KB=$(( NEED_KB + 4096 ))   # headroom for the git objects
FREE_KB=$(df -Pk "$DEST_PARENT" | awk 'NR==2{print $4}')
if [ -n "$FREE_KB" ] && [ "$FREE_KB" -lt "$NEED_KB" ]; then
    die "not enough space: need ~$((NEED_KB/1024)) MB, have $((FREE_KB/1024)) MB" 1
fi
ok "space: need ~$((NEED_KB/1024)) MB, have $((FREE_KB/1024)) MB free"

# -------------------------------------------------------------------- copy --
hdr "Copying"

if [ -e "$DEST" ]; then
    if [ "$FORCE" -eq 1 ]; then
        rm -rf "$DEST" || die "could not remove $DEST" 1
        note "removed existing $DEST"
    else
        rmdir "$DEST" 2>/dev/null || true
    fi
fi

# git clone carries the history and reproduces symlinks exactly. It is the
# only method that also asserts the source is a valid repository.
if ! git clone --quiet "$SRC" "$DEST" 2>/dev/null; then
    die "git clone failed" 1
fi
ok "cloned history to $DEST"

# git clone names the source as 'origin'. That points at the old location, so
# a push from the copy would write back into the source. Drop it: this is a
# standalone repository, not a fork.
if git -C "$DEST" remote get-url origin >/dev/null 2>&1; then
    git -C "$DEST" remote remove origin
    note "removed 'origin' remote (it pointed back at $SRC)"
fi

# --------------------------------------------------------------- verify --
hdr "Verifying"

new_tracked=$(git -C "$DEST" ls-files | wc -l)
[ "$new_tracked" -eq "$TRACKED" ] \
    && ok "file count matches: $new_tracked" \
    || die "file count differs: source $TRACKED, copy $new_tracked" 1

src_head=$(git -C "$SRC" rev-parse HEAD)
dst_head=$(git -C "$DEST" rev-parse HEAD)
[ "$src_head" = "$dst_head" ] \
    && ok "HEAD matches: ${src_head:0:7}" \
    || die "HEAD differs: source ${src_head:0:7}, copy ${dst_head:0:7}" 1

commits=$(git -C "$DEST" rev-list --count HEAD)
ok "$commits commit(s) of history"

# Content must be byte-identical, not merely the same count.
changed=$(git -C "$DEST" status --porcelain | wc -l)
[ "$changed" -eq 0 ] \
    && ok "working tree clean in the copy" \
    || die "$changed file(s) differ in the copy" 1

link_ok=0
for l in $(find "$DEST" -type l -not -path "$DEST/.git/*"); do
    [ -e "$l" ] || die "broken symlink in copy: ${l#$DEST/}" 1
    link_ok=$((link_ok+1))
done
[ "$link_ok" -eq "$link_count" ] \
    && ok "$link_ok symlink(s) resolve in the copy" \
    || die "symlink count differs: source $link_count, copy $link_ok" 1

# The two files the deliverable is judged on.
for f in thesis_unified.pdf thesis_unified_tutorial.pdf; do
    [ -s "$DEST/$f" ] && ok "$f present ($(stat -c %s "$DEST/$f") bytes)" \
                      || die "$f missing or empty in the copy" 1
done

# No build artefacts crept in.
junk=$(find "$DEST" -not -path "$DEST/.git/*" -type f \
       \( -name '*.aux' -o -name '*.log' -o -name '*.toc' \
          -o -name '*.fls' -o -name '*.fdb_latexmk' -o -name '*.synctex.gz' \) \
       | wc -l)
[ "$junk" -eq 0 ] && ok "no LaTeX build artefacts copied" \
                  || note "$junk build artefact(s) present (from git, not the copy step)"

# ------------------------------------------------------------------ summary --
hdr "Done"
say "  Source: $SRC"
say "  Copy:   $DEST"
say "  Files:  $new_tracked tracked, $link_ok symlinks, $commits commits"
say ""
say "  Build the tutorial:  cd $DEST && latexmk -lualatex thesis_unified_tutorial.tex"
say "  Build the thesis:    make thesis   (or cd $DEST/thesis/sources && latexmk -lualatex thesis_unified.tex)"
say "  Check both:          cd $DEST && ./scripts/verify.sh && ./scripts/check_build.sh"
say ""
exit 0
