#!/usr/bin/env bash
# check_build.sh -- is the thesis PDF on disk the one the log describes?
#
# Answers the question "how do I know this PDF is the current build?" in the
# six ways it can be answered, and fails if any of them disagree.
#
#   ./check_build.sh                    # checks thesis_unified.pdf
#   ./check_build.sh thesis_unified_tutorial.pdf
#
# Exit code 0 = current and clean, 1 = something is wrong.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../thesis/sources"

PDF="${1:-thesis_unified.pdf}"
BASE="${PDF%.pdf}"
LOG="$BASE.log"
fail=0
ok()   { printf '  \033[32mOK\033[0m    %s\n' "$1"; }
bad()  { printf '  \033[31mFAIL\033[0m  %s\n' "$1"; fail=1; }
note() { printf '  \033[33mnote\033[0m  %s\n' "$1"; }

[ -f "$PDF" ] || { echo "$PDF not found"; exit 1; }
[ -f "$LOG" ] || { echo "$LOG not found -- build first"; exit 1; }

echo "== $PDF =="

# 1. The log must name this exact file.
if grep -q "Output written on $PDF" "$LOG"; then
    ok "log records an output written to this file"
else
    bad "log is from a different document"
fi

# 2. Page count: log vs PDF vs source.
log_pages=$(grep "Output written on $PDF" "$LOG" | sed -E 's/.*\(([0-9]+) pages.*/\1/' | head -1)
pdf_pages=$(pdfinfo "$PDF" 2>/dev/null | awk '/^Pages/{print $2}')
if [ -n "$log_pages" ] && [ "$log_pages" = "$pdf_pages" ]; then
    ok "page count agrees: log $log_pages = pdf $pdf_pages"
else
    bad "page count differs: log '$log_pages' vs pdf '$pdf_pages' (log is stale)"
fi

# 3. Byte size: log vs PDF. This is the strictest check that they are the
#    same build and not just the same page count.
log_bytes=$(grep "Output written on $PDF" "$LOG" | grep -oE '[0-9]+ bytes' | awk '{print $1}')
pdf_bytes=$(stat -c %s "$PDF")
if [ -n "$log_bytes" ] && [ "$log_bytes" = "$pdf_bytes" ]; then
    ok "byte size agrees: $pdf_bytes bytes (same build)"
else
    bad "byte size differs: log $log_bytes vs pdf $pdf_bytes (log is stale)"
fi

# 4. No hard errors.
errs=$(grep -cE '^!' "$LOG")
[ "$errs" -eq 0 ] && ok "0 errors" || bad "$errs errors (grep '^!' $LOG)"

# 5. No unresolved references or rerun requests. A missing text font shape
#    (T1/lmtt/b/sc etc.) is a silent substitution, not an unresolved
#    \ref or \cite, so it is counted separately.
undef=$(grep "undefined" "$LOG" | grep -vc "Font shape")
fonts=$(grep -c "Font shape .* undefined" "$LOG")
rerun=$(grep -c "Rerun to get" "$LOG")
if [ "$undef" -eq 0 ] && [ "$rerun" -eq 0 ]; then
    ok "no undefined references, no rerun pending ($fonts silent font-shape substitutions)"
else
    bad "undefined=$undef rerun=$rerun -- run latexmk again"
fi

# 6. No overfull boxes or missing glyphs.
over=$(grep -c "Overfull" "$LOG")
miss=$(grep -c "Missing character" "$LOG")
if [ "$over" -eq 0 ] && [ "$miss" -eq 0 ]; then
    ok "0 overfull boxes, 0 missing characters"
else
    bad "overfull=$over missing-characters=$miss"
fi

# 7. Underfull boxes are only a typesetting nuisance, never an error. Report
#    the count so a spike is visible, but do not fail on them.
u=$(grep -c "Underfull" "$LOG")
[ "$u" -gt 0 ] && note "$u underfull box(es) -- cosmetic only (loose lines)" || ok "0 underfull boxes"

# 8. Staleness: is any source newer than the PDF?
newer=$(find . -name '*.tex' -newer "$PDF" 2>/dev/null | wc -l)
newer_code=$(find ./code -newer "$PDF" -type f 2>/dev/null | wc -l)
if [ "$newer" -eq 0 ] && [ "$newer_code" -eq 0 ]; then
    ok "no source file is newer than the PDF"
else
    bad "$newer .tex and $newer_code code file(s) newer than the PDF -- rebuild"
fi

echo
if [ "$fail" -eq 0 ]; then
    echo "$PDF is the current, clean build."
    exit 0
else
    echo "$PDF needs a rebuild:  latexmk -C ${BASE}.tex && latexmk -lualatex ${BASE}.tex"
    exit 1
fi
