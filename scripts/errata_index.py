#!/usr/bin/env python3
"""List the thesis's retracted statements, one row per numbered box.

Every retracted statement stays where it was said, in a ``corrected`` box
whose heading carries its number:

  \\begin{corrected}[title={Corrected earlier statement; number c7: <title>}]

The numbers are written by hand, in the order the boxes are typeset, so the
box is its own record: this script reads the heading and writes the report.

  python3 scripts/errata_index.py            list the boxes, in order
  python3 scripts/errata_index.py --check    fail unless the numbers run
                                             c1, c2, ... without a gap

The front-matter chapter that documents the box has an unnumbered example; it
is skipped, because it is not a retraction.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "thesis" / "sources"
MASTER = "thesis_unified.tex"
EXCLUDED = {"ch_front_readme.tex"}

BEGIN = re.compile(r"^\\begin\{corrected\}\[title=\{(?P<title>.*)\}\]$")
NUMBERED = re.compile(r"^Corrected earlier statement; number c(?P<n>\d+): (?P<t>.*)$")


def clean(tex: str) -> str:
    """The title as text: drop the markup, keep the words."""
    s = tex
    s = re.sub(r"\\SI\{([^}]*)\}\{([^}]*)\}", r"\1 \2", s)
    s = re.sub(r"\\[a-zA-Z]+\s*", "", s)
    s = s.replace("\\_", "_").replace("\\%", "%").replace("\\,", " ")
    s = s.replace("{", "").replace("}", "").replace("~", " ")
    return re.sub(r"\s+", " ", s).strip()


def inputs() -> list[str]:
    """The chapter files, in the order the master reads them."""
    out = []
    for line in (SRC / MASTER).read_text(encoding="utf-8").split("\n"):
        m = re.match(r"^\\input\{([^}]+)\}", line)
        if m:
            out.append(m.group(1) + ".tex")
    return out


def events() -> list[tuple[int, str]]:
    """(number, title) for every numbered box, in document order."""
    rows: list[tuple[int, str]] = []
    todo = [(MASTER, None)] + [(f, None) for f in inputs()]
    for name, _ in todo:
        path = SRC / name
        if not path.exists() or name in EXCLUDED:
            continue
        for line in path.read_text(encoding="utf-8").split("\n"):
            m = BEGIN.match(line)
            if not m:
                continue
            n = NUMBERED.match(m.group("title"))
            if n:
                rows.append((int(n.group("n")), clean(n.group("t"))))
    rows.sort()
    return rows


def main(argv: list[str]) -> int:
    rows = events()
    if not rows:
        print("FAIL  no numbered retraction box found")
        return 1
    for want, (got, title) in enumerate(rows, 1):
        if got != want:
            print(
                f"FAIL  box {want} in document order is numbered c{got}; "
                "the numbers must run c1, c2, ... without a gap"
            )
            return 1
    for n, title in rows:
        print(f"  c{n:<3d} {title}")
    print(f"  {len(rows)} retraction box(es), numbered c1 to c{rows[-1][0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
