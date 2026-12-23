#!/usr/bin/env python3
"""Save, compare and restore a full ArduPilot parameter set.

    # save every parameter, having checked the aircraft agrees it is complete
    .venv/bin/python tools/param_backup.py save  --port /dev/ttyACM0 --baud 115200 \
        -o params/arducopter_3.6.12_before_flash.parm

    # compare two backups (after a flash: what changed, what was lost)
    .venv/bin/python tools/param_backup.py compare old.parm new.parm

    # restore from a backup, writing INT32 and reading every value back
    .venv/bin/python tools/param_backup.py restore old.parm --port /dev/ttyACM0

    # prove a backup file is well-formed without an aircraft
    .venv/bin/python tools/param_backup.py check old.parm

Why a separate tool rather than extending `report_params.py`: that tool answers
"does it match the expected table". This one answers "can the aircraft be put
back exactly as it is now", which is a different question with a different
failure (an incomplete file). Mixing them let a 26-value summary pass for a
backup once already.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import param_backup as pb  # noqa: E402


def cmd_save(args) -> int:
    import param_io as pio

    m = pio.connect(args.port, args.baud)
    values, announced, counts = pio.dump_until_complete(m, passes=args.passes)
    complete, why = pio.completeness(values, announced)
    print(f"downloaded {len(values)} parameters; aircraft announced {announced}")
    print(f"  per pass: {counts} (union, because a contended link drops frames)")
    if not complete and args.gappy_list:
        # ask for the names another backup has but this dump lacks
        try:
            ref = pb.parse(Path(args.gappy_list).read_text())
        except (OSError, pb.BackupError) as e:
            print(f"  reference {args.gappy_list}: {e}")
        else:
            still = pio.fill_gaps(m, values, sorted(ref.values))
            print(f"  re-requested {len(ref)} names from the reference: {len(still)} still missing")
            if still:
                print(f"  STILL MISSING: {', '.join(still[:20])}")
    print(f"completeness: {why}")

    if not values:
        # Writing a file here is the exact failure this tool exists to prevent:
        # an empty file named like a backup. Refuse, and leave nothing behind.
        m.close()
        print(f"REFUSED: wrote no file. 0 parameters came back from {args.port}.")
        print("  An empty file named like a backup is worse than no file: it looks")
        print("  restorable. The link answered a heartbeat but returned no PARAM_VALUE.")
        return 3

    out = pb.save(args.output, values, source=f"{args.port}")
    print(f"wrote {args.output}: {len(out)} parameters")
    m.close()
    return 0 if complete else 2


def cmd_check(args) -> int:
    try:
        b = pb.parse(Path(args.file).read_text())
    except (OSError, pb.BackupError) as e:
        print(f"FAIL {args.file}: {e}")
        return 1
    print(f"PASS {args.file}: {len(b)} parameters, all name,value lines")
    return 0


def cmd_compare(args) -> int:
    old = pb.parse(Path(args.old).read_text())
    new = pb.parse(Path(args.new).read_text())
    diff = pb.compare(old, new)
    lost = pb.missing(old, new)
    gained = pb.extra(old, new)
    print(f"{len(old)} -> {len(new)} parameters")
    if diff:
        print(f"\n{len(diff)} value(s) differ:")
        for name, (o, n) in sorted(diff.items()):
            shown = "ABSENT" if n is None else f"{pb.format_value(n)}"
            print(f"  {name:<24} {pb.format_value(o):>12} -> {shown:>12}")
    if lost:
        print(f"\n{len(lost)} present before, ABSENT now: {', '.join(lost)}")
    if gained:
        print(f"\n{len(gained)} new: {', '.join(gained)}")
    if not (diff or lost or gained):
        print("identical")
    return 0


def cmd_restore(args) -> int:
    import param_io as pio

    b = pb.parse(Path(args.file).read_text())
    m = pio.connect(args.port, args.baud)
    report = pio.restore_with_readback(m, b, dry_run=args.dry_run)
    print(f"backup has {report['total']} parameters; {report['written']} needed writing")
    if report["failed_readback"]:
        print(f"FAIL {len(report['failed_readback'])} did not read back as written:")
        for name, want, got in report["failed_readback"][:30]:
            print(f"  {name:<24} wanted {pb.format_value(want):>10}  read {got}")
        m.close()
        return 1
    print("PASS every parameter reads back as in the backup")
    m.close()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("save", help="download every parameter and write a backup")
    s.add_argument("-o", "--output", required=True)
    s.add_argument("--port", default="tcp:127.0.0.1:5760")
    s.add_argument("--baud", type=int, default=115200)
    s.add_argument("--gappy-list", default="", help="a backup to pull missing names from")
    s.add_argument("--passes", type=int, default=4, help="list dumps to merge (default 4)")
    s.set_defaults(fn=cmd_save)

    c = sub.add_parser("check", help="prove a backup file is well-formed")
    c.add_argument("file")
    c.set_defaults(fn=cmd_check)

    d = sub.add_parser("compare", help="what changed between two backups")
    d.add_argument("old")
    d.add_argument("new")
    d.set_defaults(fn=cmd_compare)

    r = sub.add_parser("restore", help="write a backup back, with read-back")
    r.add_argument("file")
    r.add_argument("--port", default="tcp:127.0.0.1:5760")
    r.add_argument("--baud", type=int, default=115200)
    r.add_argument("--dry-run", action="store_true", help="report what would be written")
    r.set_defaults(fn=cmd_restore)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
