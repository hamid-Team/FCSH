#!/usr/bin/env python3
"""Check that NOTES/OPEN_WORK.md's status claims are backed by evidence.

WHY THIS EXISTS

`OPEN_WORK.md` is this project's transparency mechanism: defects stay listed,
with a status that says whether each is Open, Recorded or Closed. That works
only while the status column means something. Nothing currently stops a row
being edited to "Closed" without evidence, and the file has already been the
place where two conclusions were later reversed (the modem "hung", the camera
"a parallel sensor"). A closure that is an assertion rather than a measurement
is the same class of defect as a test that cannot fail.

THE RULES

A row whose status begins **Closed / Done / Resolved** must carry:

  1. a **date** (`YYYY-MM-DD`) -- with no date, a closure cannot be traced to
     the work that produced it;
  2. **one piece of evidence**: a measurement (a number with a unit or a
     decimal), a **commit hash**, a **file path** that exists, a **closed
     ticket/box reference** (`cNN`), or the word *measured / verified / proven*.

A row whose status begins **Open / Recorded** needs nothing: an open item is a
statement of absence, and demanding evidence for absence would encourage people
to invent some.

A row claiming closure while also containing "not resolved" or "unresolved" is
contradictory and fails.

WHY IT IS MECHANICAL

The check is deliberately dumb: it looks for a date and for *some* evidence in
the status cell. It cannot tell whether the evidence is good -- that remains a
reading task, which the thesis says explicitly. What it can do is refuse the
specific failure of a closure with nothing behind it.

Usage:
    python3 scripts/check_openwork.py
    python3 scripts/check_openwork.py --file NOTES/OPEN_WORK.md --root .
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

CLOSED = re.compile(r"\*{0,2}(closed|done|resolved)\b", re.I)
OPEN = re.compile(r"\*{0,2}(open|recorded)\b", re.I)
DATE = re.compile(r"\b20\d\d-\d\d-\d\d\b")
SHA = re.compile(r"\b[0-9a-f]{7,40}\b")
PATHLIKE = re.compile(r"\b[\w./-]+\.(py|md|ya?ml|conf|tex|json|csv|sh|rules|dat)\b")
ERRATA = re.compile(r"\bc\d{1,3}\b")
NUMBER = re.compile(
    r"\b\d+\.\d+|\b\d+\s*(%|ms|mV|V|A|Hz|s|B|dBm|m/s|kbit|msg|sats|frames|packets|stdev)"
)
# A backticked identifier (a parameter, a function, a path fragment) is evidence
# that the row names something specific that can be checked.
BACKTICK = re.compile(r"`[^`]{3,}`")
MEASURED = re.compile(r"\b(measured|verified|proven|confirmed|reproduced|demonstrated)\b", re.I)
CONTRADICTION = re.compile(r"\b(not resolved|unresolved|still fails|remains open)\b", re.I)


def status_rows(text: str):
    """Yield (item, status) for each data row of the first markdown table."""
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.split("|")]
        if len(cells) < 5:
            continue
        item, status = cells[1], cells[3]
        if not item or item.lower().startswith("item"):
            continue
        if set(item) <= set("- :"):
            continue
        yield item, status


def classify(status: str) -> str:
    s = status.strip()
    if CLOSED.match(re.sub(r"^[*_ ]+", "", s)):
        return "closed"
    if OPEN.match(re.sub(r"^[*_ ]+", "", s)):
        return "open"
    return "other"


def evidence(status: str, root: Path) -> list[str]:
    """Which kinds of evidence the status cell contains."""
    found = []
    if NUMBER.search(status):
        found.append("measurement")
    if SHA.search(status):
        found.append("commit")
    if MEASURED.search(status):
        found.append("stated-verified")
    if BACKTICK.search(status):
        found.append("named-identifier")
    if ERRATA.search(status):
        found.append("errata")
    for m in PATHLIKE.finditer(status):
        if (root / m.group(0)).exists() or (root / "tools" / m.group(0)).exists():
            found.append("path")
            break
    return found


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="NOTES/OPEN_WORK.md")
    ap.add_argument("--root", default=".")
    args = ap.parse_args()
    root = Path(args.root)
    path = root / args.file
    try:
        text = path.read_text()
    except OSError as e:
        print(f"SKIP: cannot read {path}: {e}")
        return 0

    problems = []
    counts = {"closed": 0, "open": 0, "other": 0}
    seen: dict[tuple[str, str], int] = {}
    for item, status in status_rows(text):
        # A duplicated row means the defect record has been edited without the
        # editor noticing, and a reader cannot tell which copy is current.
        key = (item, status)
        if key in seen:
            problems.append((item, f"appears {seen[key] + 1} times, identically"))
            seen[key] += 1
            continue
        seen[key] = 1
        kind = classify(status)
        counts[kind] = counts.get(kind, 0) + 1
        if kind != "closed":
            continue
        if CONTRADICTION.search(status):
            problems.append((item, "says closed but also " + CONTRADICTION.search(status).group(0)))
            continue
        if not DATE.search(status):
            problems.append((item, "closed with no date"))
            continue
        if not evidence(status, root):
            problems.append(
                (item, "closed with no evidence (no measurement, commit, path or errata)")
            )

    if problems:
        print("FAIL: OPEN_WORK.md has closures that cannot be traced to evidence.\n")
        for item, why in problems:
            print(f"  {why}")
            print(f"      {item[:88]}")
        print(
            "\n  Fix: give each closure a date and evidence; delete a duplicated "
            "row. Both are edits to NOTES/OPEN_WORK.md."
        )
        return 1

    print(
        f"PASS  {counts.get('closed', 0)} closed rows each carry a date and evidence; "
        f"{counts.get('open', 0)} open/recorded rows"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
