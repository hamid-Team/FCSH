#!/usr/bin/env python3
"""Gate: every committed parameter backup must be complete and well-formed.

WHY THIS EXISTS

A backup that cannot restore the aircraft is worse than none, because it is
believed. This project already saved a 26-value health report under the name
"params_before_flash", and it would not have brought one parameter back. The
file round-trip is tested in tests/test_param_backup.py; this gate checks the
FILES that are actually stored, so a hand-edited or truncated backup in the
repository is caught before it is used in anger.

WHAT A BACKUP IN params/ MUST PASS

  1. it parses: every non-comment line is NAME,VALUE, no duplicates
  2. it is not trivially short: a full ArduCopter parameter set is in the
     hundreds. A file of 20 lines is a summary, not a backup -- exactly the
     mistake this gate exists for.
  3. it carries the header written by param_backup.save, so it is recognisable
     as ours and not a stray .parm from somewhere else.

No backup is committed yet, so today this gate passes with a SKIP-style note
rather than a false green. When the first one lands it must be complete.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import param_backup as pb  # noqa: E402

PARAMS_DIR = ROOT / "params"
# A real ArduCopter 3.6 build exposes ~900 parameters; anything under this is a
# partial dump and must not be presented as a backup.
MIN_COMPLETE = 500


def check_absent_list() -> int:
    """The 'absent in 4.8' report is a measurement, so it must stay consistent
    with the two .parm files it was derived from. If either file is replaced
    and the report is not regenerated, the report silently describes a
    different aircraft."""
    report = PARAMS_DIR / "ABSENT_IN_4.8.txt"
    have = ROOT / "params" / "arducopter_3.6.12_pre_flash_usb.parm"
    newer = ROOT / "params" / "sitl_arducopter_4.8.0_defaults.parm"
    if not report.exists():
        return 0
    if not (have.exists() and newer.exists()):
        print(f"  [FAIL] {report.name} exists but the .parm files it was derived from do not")
        return 1
    names = 0
    for line in report.read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        names += len(line.split(":", 1)[1].split())
    a = pb.parse(have.read_text())
    b = pb.parse(newer.read_text())
    actual = len(pb.missing(a, b))
    if names != actual:
        print(f"  [FAIL] {report.name} lists {names} absent names but the two backups "
              f"differ by {actual}; regenerate the report")
        return 1
    print(f"  [PASS] {report.name}: {names} absent names, consistent with the backups")
    return 0


def main() -> int:
    # A derived projection is not a backup: it is generated from two files that
    # are themselves gated, and it is checked for drift at the end of this run.
    DERIVED = {"sitl_4.6_from_aircraft.parm"}
    # Captured dumps come from MAVProxy's own `mav.parm`, which is
    # whitespace-separated and carries no param_backup header. They are evidence
    # of what a firmware holds, not restorable backups, so they are counted but
    # not held to the header/comma format.
    CAPTURED = {"sitl_arducopter_4.6.3_runtime.parm"}
    backups = sorted(
        p for p in PARAMS_DIR.glob("*.parm")
        if p.name not in DERIVED and p.name not in CAPTURED
    ) if PARAMS_DIR.is_dir() else []
    if not backups:
        print("SKIP  no backup in params/ yet -- nothing to check (not a pass)")
        return 0

    fails = check_absent_list()
    for path in backups:
        rel = path.relative_to(ROOT)
        try:
            b = pb.parse(path.read_text())
        except pb.BackupError as e:
            print(f"  [FAIL] {rel}: {e}")
            fails += 1
            continue
        if pb.HEADER not in path.read_text():
            print(f"  [FAIL] {rel}: missing the param_backup header")
            fails += 1
            continue
        if len(b) < MIN_COMPLETE:
            print(
                f"  [FAIL] {rel}: {len(b)} parameters, under the {MIN_COMPLETE} "
                "a complete set has -- this is a summary, not a restorable backup"
            )
            fails += 1
            continue
        print(f"  [PASS] {rel}: {len(b)} parameters")

    # A captured dump must at least be parseable by the same reader the tool uses.
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("param_port", ROOT / "tools" / "param_port.py")
    _mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    for name in sorted(CAPTURED):
        path = PARAMS_DIR / name
        if not path.exists():
            continue
        n = len(_mod.read_parm(path))
        if n < MIN_COMPLETE:
            print(f"  [FAIL] {name}: {n} parameters, under {MIN_COMPLETE}")
            fails += 1
        else:
            print(f"  [PASS] {name}: {n} parameters (captured dump)")

    # The projected file is generated, so it can drift from the two files it was
    # derived from. A stale projection is worse than none: it looks like the
    # aircraft's configuration and is not.
    proj = ROOT / "params" / "sitl_4.6_from_aircraft.parm"
    if proj.exists():
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "param_port", ROOT / "tools" / "param_port.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        aircraft = mod.read_parm(mod.AIRCRAFT)
        # Against the firmware that RUNS, not the other dump: the first version
        # of this gate used TARGET_DEFAULTS and blessed a projection that had
        # already dropped ANGLE_MAX.
        target = mod.read_parm(mod.TARGET_46)
        result = mod.port(aircraft, target, mod.renames_for("3.6", "4.6"))
        fresh = mod.emit(aircraft, result["survive"], result["renamed"])
        if proj.read_text(encoding="utf-8") == fresh:
            print(f"  [PASS] {proj.name}: projection is current")
        else:
            print(f"  [FAIL] {proj.name}: stale -- rerun "
                  f"tools/param_port.py --emit-param {proj}")
            fails += 1

    print()
    if fails:
        print(f"FAIL: {fails} backup file(s) unusable")
        return 1
    print(f"PASS  {len(backups)} parameter backup(s) well-formed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
