#!/usr/bin/env python3
r"""Render figures/hardware/credits.json as LaTeX macros (ch_plates_credits.tex).

Each photograph k becomes \cr<k>, e.g. \crpico2, so a caption can write
\platesource{\crpico2} and theft attribution is generated, not typed.
"""

import json, os, re

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
C = json.load(open(os.path.join(ROOT, "thesis", "figures", "hardware", "credits.json")))


def esc(s):
    # & and % are escaped first: an author whose name starts with either would
    # otherwise comment out (or column-break) the generated \newcommand.
    for a, b in [
        ("&", r"\&"),
        ("%", r"\%"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("^", r"\textasciicircum{}"),
        ("~", r"\textasciitilde{}"),
        ("{", r"\{"),
        ("}", r"\}"),
    ]:
        s = s.replace(a, b)
    return s


out = [
    "% AUTO-GENERATED from figures/hardware/credits.json - do not edit by hand.",
    "% Regenerate: python3 scripts/curate_hardware_photos.py && python3 scripts/make_plate_credits.py",
]
for k in sorted(C):
    v = C[k]
    # No trailing period: \platesource already prints one after the credit, so
    # ending here would render "Commons..".
    out.append(
        r"\expandafter\def\csname cr%s\endcsname{%s. %s, %s, via Wikimedia Commons}"
        % (
            k.replace("_", ""),
            esc(v.get("build", "Equivalent part, not this build")),
            esc(v["author"] or "unknown"),
            esc(v["licence"]),
        )
    )
# A digit inside a control word would end it (\crpico2 reads \crpico then 2);
# M is the roman form used throughout the file.
LATEX_ROMAN = dict(zip("0123456789", "MNBVDXLCIZ"))
for i, line in enumerate(out):
    m = __import__("re").match(
        r"(\\expandafter\\def\\csname cr)([a-z0-9]+)(\\endcsname)", line
    )
    if m:
        name = "".join(LATEX_ROMAN.get(c, c) for c in m.group(2))
        out[i] = m.group(1) + name + m.group(3) + line[m.end() :]
open(os.path.join(ROOT, "thesis", "sources", "ch_plates_credits.tex"), "w").write(
    "\n".join(out) + "\n"
)
print(f"{len(C)} credit macros written")
