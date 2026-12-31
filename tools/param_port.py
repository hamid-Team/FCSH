"""Project this aircraft's parameter backup onto a newer firmware, and say what is lost.

`ABSENT_IN_4.8.txt` answers *which names disappear*. It does not answer the
question a SITL run actually needs: **what file do I load into the new firmware
so the simulated vehicle carries this aircraft's configuration as far as the new
firmware allows?**

TWO TARGET DUMPS, BECAUSE ONE IS NOT ENOUGH

The first version of this tool compared against a single dump
(`sitl_arducopter_4.8.0_defaults.parm`) and got `ANGLE_MAX` wrong. That dump does
not contain `ANGLE_MAX`; the 4.6 firmware does contain it
(`AP_GROUPINFO_FRAME("ANGLE_MAX", 2, AC_Avoid, ...)`). Comparing against one
source therefore reported a parameter as lost that the firmware held, and the
emitted file omitted it -- the aircraft's 45 degree lean limit was replaced by
the default 30 and nothing said so.

So the tool reads BOTH:

  * `--target`   the firmware that will run (a runtime dump: `mav.parm`)
  * `--other`    the other dump on file, used only to surface disagreement

and reports three things a single comparison cannot:

  * names the two dumps disagree about -- an incomplete capture, which is what
    `ANGLE_MAX` was;
  * renames that only make sense between a *particular* pair of versions. The
    `ANGLE_MAX -> ATC_ANGLE_MAX` rename is real between 4.6 and 4.8 and wrong
    between 3.6 and 4.6, so renames are declared per version pair rather than
    globally;
  * the count of aircraft parameters actually carried.

WHAT THIS DOES NOT DO

It does not decide whether an absent parameter mattered. `ARMING_CHECK` being
absent in 4.x is a *safety* change; `SR0_*` being absent is cosmetic because
stream rates moved. The tool reports names and counts and leaves the judgement
in the open-work record.

Usage:
    python3 tools/param_port.py
    python3 tools/param_port.py --target params/sitl_arducopter_4.6.3_runtime.parm \
                               --emit-param /tmp/sitl_4.6.parm
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PARAMS = ROOT / "params"

AIRCRAFT = PARAMS / "arducopter_3.6.12_pre_flash_usb.parm"
TARGET_46 = PARAMS / "sitl_arducopter_4.6.3_runtime.parm"
TARGET_48 = PARAMS / "sitl_arducopter_4.8.0_defaults.parm"

# Renames are version-pair specific. An entry here says: when projecting onto
# THIS target, a name the target lacks has this equivalent. The same rename
# applied to a different target is wrong and would silently discard a value.
#
#   ("<source family>", "<target family>") -> {old: new}
#
# EMPTY for 3.6 -> 4.6. `ANGLE_MAX` survives into 4.6 as itself, and
# `ATC_ANGLE_MAX` does not exist there; renaming it was the defect fixed here.
RENAMES: dict[tuple[str, str], dict[str, str]] = {
    ("4.6", "4.8"): {
        # Confirmed by comparing the two runtime dumps: ANGLE_MAX is in the 4.6
        # table and absent from 4.8, while ATC_ANGLE_MAX is the reverse. Both are
        # present in exactly one, which is what a rename looks like.
        "ANGLE_MAX": "ATC_ANGLE_MAX",
        "TELEM_DELAY": "MAV_TELEM_DELAY",
    },
}


def read_parm(path: Path) -> dict[str, str]:
    """Read a .parm file as name -> raw value string.

    Three shapes occur in this repository and all are accepted: `NAME,VALUE`
    (the aircraft backup), `NAME<whitespace>VALUE` (a `mav.parm` dump) and
    `NAME VALUE` (Mission Planner). The raw string is preserved so a value is
    never reformatted on the way through -- a float printed as 0.1 instead of
    0.100000001 has changed.
    """
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if "," in line:
            name, value = line.split(",", 1)
        else:
            parts = line.split(None, 1)
            if len(parts) != 2:
                continue
            name, value = parts
        name, value = name.strip(), value.strip()
        if name:
            out[name] = value
    return out


def renames_for(source: str, target: str) -> dict[str, str]:
    return RENAMES.get((source, target), {})


def port(
    aircraft: dict[str, str], target: dict[str, str], renames: dict[str, str] | None = None
) -> dict[str, list[str]]:
    """Classify every aircraft parameter against the target firmware."""
    renames = renames or {}
    survive = [n for n in aircraft if n in target]
    renamed = [
        f"{old}->{new}"
        for old, new in renames.items()
        if old in aircraft and new in target and old not in target
    ]
    lost = [n for n in aircraft if n not in target and n not in renames]

    # A declared rename whose destination the target does not hold is NOT a
    # rename: the meaning is gone from that firmware. Counting it as renamed
    # would hide the loss, so it is counted as lost. It is reported separately
    # because it means a RENAMES entry has gone stale for this target.
    lost_renames = [old for old, new in renames.items() if old in aircraft and new not in target]
    lost.extend(lost_renames)
    return {"survive": survive, "renamed": renamed, "lost": lost, "lost_renames": lost_renames}


def disagreement(a: dict[str, str], b: dict[str, str]) -> dict[str, list[str]]:
    """Names one dump has and the other does not, in both directions.

    A non-empty result means at least one capture is incomplete, and any name in
    it should not be trusted as 'absent from the firmware'.
    """
    return {
        "only_in_a": sorted(set(a) - set(b)),
        "only_in_b": sorted(set(b) - set(a)),
    }


def emit(aircraft: dict[str, str], survive: list[str], renamed: list[str]) -> str:
    """Render the loadable file: only names the target firmware accepts."""
    lines = [
        f"# {len(survive)} parameters carried from {AIRCRAFT.name}",
        "# generated by tools/param_port.py -- do not edit by hand",
        "# names absent from the target firmware are omitted; see params/ABSENT_IN_4.8.txt",
        "",
    ]
    for name in sorted(survive):
        lines.append(f"{name},{aircraft[name]}")
    for entry in sorted(renamed):
        old, new = entry.split("->")
        lines.append(f"{new},{aircraft[old]}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--aircraft", type=Path, default=AIRCRAFT)
    ap.add_argument(
        "--target", type=Path, default=TARGET_46, help="dump of the firmware that will run"
    )
    ap.add_argument(
        "--other",
        type=Path,
        default=TARGET_48,
        help="second dump, used only to surface disagreement",
    )
    ap.add_argument(
        "--renames",
        default="4.6,4.8",
        help="version pair giving which rename table to use, or 'none' (default: 4.6,4.8)",
    )
    ap.add_argument(
        "--emit-param",
        type=Path,
        default=None,
        help="write a loadable .parm of the surviving names",
    )
    args = ap.parse_args(argv)

    for p in (args.aircraft, args.target):
        if not p.exists():
            print(f"missing: {p}", file=sys.stderr)
            return 2

    aircraft = read_parm(args.aircraft)
    target = read_parm(args.target)

    if args.renames == "none":
        renames: dict[str, str] = {}
    else:
        src, dst = [x.strip() for x in args.renames.split(",", 1)]
        renames = renames_for(src, dst)

    r = port(aircraft, target, renames)

    print(f"aircraft : {len(aircraft)} parameters  ({args.aircraft.name})")
    print(f"target   : {len(target)} parameters  ({args.target.name})")
    print(f"renames  : {len(renames)} declared for {args.renames}")
    print(f"survive  : {len(r['survive'])}")
    print(f"renamed  : {len(r['renamed'])}  {', '.join(r['renamed']) or '-'}")
    print(f"lost     : {len(r['lost'])}")
    if r["lost_renames"]:
        print(f"          of which stale renames: {', '.join(r['lost_renames'])}")

    if args.other and args.other.exists():
        other = read_parm(args.other)
        d = disagreement(target, other)
        n = len(d["only_in_a"]) + len(d["only_in_b"])
        print(f"\ndisagreement with {args.other.name}: {n} names")
        if d["only_in_a"]:
            print(f"  in target only ({len(d['only_in_a'])}): {' '.join(d['only_in_a'][:15])}")
        if d["only_in_b"]:
            print(f"  in other only  ({len(d['only_in_b'])}): {' '.join(d['only_in_b'][:15])}")
        if n:
            print("  NOTE: both dumps cannot be complete. Prefer the target dump")
            print("        for what the firmware HAS; treat 'lost' as provisional.")

    if r["lost"]:
        groups: dict[str, list[str]] = {}
        for n in r["lost"]:
            groups.setdefault(n.split("_", 1)[0], []).append(n)
        print("\nlost, by family:")
        for prefix in sorted(groups, key=lambda k: -len(groups[k])):
            print(f"  {prefix} ({len(groups[prefix])}): {' '.join(sorted(groups[prefix]))}")

    if args.emit_param:
        args.emit_param.write_text(emit(aircraft, r["survive"], r["renamed"]), encoding="utf-8")
        print(f"\nwrote {args.emit_param}  ({len(r['survive']) + len(r['renamed'])} lines)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
