"""A restorable parameter backup: save every value, prove it can be restored.

WHY THIS EXISTS

`report_params.py` prints 26 values against an expected table. It is a health
report, and when the aircraft was about to be flashed it saved a file that
looked like a backup and was not: it could not restore the board. Flashing
erases the parameter store, so the only thing that makes a flash reversible is a
file containing **every** parameter name and value, plus a way to know that the
file is complete.

THE FORMAT

A text file in ArduPilot's own `.parm` style, because that is the one format
every ArduPilot tool can read (`PARAM,VALUE` per line) and it is therefore not a
format of our invention:

    # fcsh parameter backup ...
    FRAME_CLASS,1
    SERVO1_FUNCTION,33

Comments start with `#`. Blank lines are ignored. A line that does not match
`NAME,VALUE` is an ERROR, not silently skipped: a corrupt backup that loads
"successfully" with 800 of 831 parameters is the failure this prevents.

THE TRAP THIS AVOIDS

The stored type is not recoverable from the file (ArduPilot's `.parm` has no
type column), and **this firmware silently ignores a REAL32 PARAM_SET** (thesis
Ch. 17). So a restore writes INT32 -- which the aircraft honours -- and then
**reads every value back** (see `param_io.restore_with_readback`). A restore is
not "done" when it sent the writes; it is done when the read-back matches.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# ArduPilot parameter names: letters, digits and underscore, starting with a
# letter. Enforcing it here means a stray line cannot enter the dictionary.
_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")

HEADER = "# fcsh parameter backup -- PARAM,VALUE per line -- see tools/param_backup.py"


class BackupError(ValueError):
    """The file is not a parameter backup, or is corrupt."""


@dataclass
class Backup:
    """An in-memory parameter set, plus where it came from."""

    values: dict[str, float] = field(default_factory=dict)
    source: str = ""

    def __len__(self) -> int:
        return len(self.values)

    def __contains__(self, name: str) -> bool:
        return name in self.values


def format_value(v: float) -> str:
    """A value as text that reparses to the same float.

    Integral values are written without a decimal point so the file reads like
    ArduPilot's own dumps (`FRAME_CLASS,1`); non-integral use repr, which is
    exact for a Python float.
    """
    f = float(v)
    if f.is_integer() and abs(f) < 1e15:
        return str(int(f))
    return repr(f)


def to_text(values: dict[str, float], source: str = "") -> str:
    """Serialise to the .parm text form. Names are sorted, so two dumps of the
    same aircraft are byte-identical and a diff means a real change."""
    lines = [HEADER]
    if source:
        lines.append(f"# source: {source}")
    for name in sorted(values):
        lines.append(f"{name},{format_value(values[name])}")
    return "\n".join(lines) + "\n"


def parse(text: str) -> Backup:
    """Read the .parm text form. Raises BackupError on any malformed line.

    Every line must be a comment, blank, or NAME,VALUE. A duplicate NAME is an
    error too: two values for one parameter means the file is not what it says.
    """
    values: dict[str, float] = {}
    source = ""
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            if line.startswith("# source:"):
                source = line[len("# source:") :].strip()
            continue
        if "," not in line:
            raise BackupError(f"line {lineno}: no comma in {line!r}")
        name, _, val = line.partition(",")
        name, val = name.strip(), val.strip()
        if not _NAME_RE.match(name):
            raise BackupError(f"line {lineno}: not a parameter name: {name!r}")
        try:
            value = float(val)
        except ValueError:
            raise BackupError(f"line {lineno}: {name} has a non-numeric value {val!r}") from None
        if name in values:
            raise BackupError(f"line {lineno}: duplicate {name}")
        values[name] = value
    if not values:
        raise BackupError("no parameters found: this is not a backup")
    return Backup(values, source)


def save(path: str | Path, values: dict[str, float], source: str = "") -> Backup:
    """Write a backup and re-read it, so a write that silently did nothing is
    caught here rather than at restore time.

    An empty `values` is refused rather than written: a file named like a
    backup with nothing in it is the failure this module exists to prevent.
    """
    if not values:
        raise BackupError("refusing to write a backup with zero parameters")
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(to_text(values, source))
    back = parse(p.read_text())
    want = {k: float(v) for k, v in values.items()}
    if back.values != want:
        raise BackupError(f"{p} does not round-trip through write/read")
    return back


def compare(old: Backup, new: Backup) -> dict[str, tuple[float, float | None]]:
    """Per-name differences: {name: (old_value, new_value_or_None)}.

    A name absent from `new` gets None -- it disappeared, which after a flash
    is the interesting case, not a missing key error.
    """
    out: dict[str, tuple[float, float | None]] = {}
    for name, old_v in old.values.items():
        if name not in new.values:
            out[name] = (old_v, None)
        elif new.values[name] != old_v:
            out[name] = (old_v, new.values[name])
    return out


def missing(old: Backup, new: Backup) -> list[str]:
    """Names in `old` that `new` does not have. This is what a flash loses."""
    return sorted(set(old.values) - set(new.values))


def extra(old: Backup, new: Backup) -> list[str]:
    """Names in `new` that `old` did not have. New firmware adds parameters."""
    return sorted(set(new.values) - set(old.values))


def restore_plan(old: Backup, new: Backup) -> list[tuple[str, float]]:
    """What to write to bring `new` back to `old`.

    Only names present in BOTH, and only where the value differs. A name the
    new firmware no longer has cannot be written, and pretending otherwise
    would be the same class of lie as a write that never took effect; it is
    reported by `missing()` instead.
    """
    return [
        (name, old.values[name])
        for name in sorted(old.values)
        if name in new.values and new.values[name] != old.values[name]
    ]
