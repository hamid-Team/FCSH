"""Every module must import without hardware, and without killing the caller.

Why this file exists. The same defect was fixed three times in three modules
and then appeared a fourth:

    verify_serial2_pi.py      sys.exit() at import when pymavlink was absent
    takeoff_land.py           unguarded `from pymavlink import mavutil`
    mavlink_bridge_pi.py      (guarded, but only inside a function)
    pixhawk_panel_signature.py sys.exit() at import, again

Each fix was local. The lesson is not "guard this import" but "no module may
make importing it a decision the caller cannot take back". This test is that
rule, applied to every module at once, so the fifth instance fails here rather
than after it has been found by hand.

What is asserted, for each module:

  1. importing it does not raise -- including ImportError for a dependency
     that is only needed at run time
  2. importing it does not call sys.exit()
  3. importing it does not block (serial reads, server binds, infinite loops)

Run:  pytest tests/test_imports.py -v
"""

import importlib
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CODE = ROOT / "code"
SDR = CODE / "sdr"
SCRIPTS = ROOT / "scripts"


def _module_files():
    """Every Python module in code/, code/sdr/ and scripts/.

    Tests and __init__ files are excluded: a test module importing hardware is
    a fault in the test, and the point here is the shipped code.
    """
    files = []
    for base in (CODE, SDR, SCRIPTS):
        for p in sorted(base.glob("*.py")):
            if p.name.startswith("test_"):
                continue
            files.append(p)
    return files


MODULES = _module_files()


def _import_name(path):
    return path.stem


@pytest.fixture(autouse=True)
def _path():
    for p in (str(CODE), str(SDR), str(SCRIPTS)):
        if p not in sys.path:
            sys.path.insert(0, p)
    yield


@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.name)
def test_import_does_not_exit_or_raise(path):
    """Importing must succeed on a machine with no radio, no autopilot and no
    network. A dependency that is only needed at run time must be imported
    defensively and reported by main()."""
    name = _import_name(path)
    sys.modules.pop(name, None)

    # Modules that target MicroPython by design import `machine`, which does
    # not exist off the Pico. That is not the defect this file is about: the
    # module is meant to run on the board, and the tests supply a fake
    # (tests/conftest.py). Skip rather than demand a shim in shipped code.
    source = path.read_text()
    if "import machine" in source or "from machine import" in source:
        pytest.skip("targets MicroPython; `machine` is faked in conftest")

    started = time.monotonic()
    try:
        importlib.import_module(name)
    except SystemExit as exc:  # the failure this file exists to catch
        pytest.fail(
            f"{path.name} called sys.exit({exc.code!r}) at import. "
            f"Set the dependency to None and report it from main() instead."
        )
    except ImportError as exc:
        pytest.fail(
            f"{path.name} needs {exc.name!r} at import. Guard it:\n"
            f"    try:\n"
            f"        from X import y\n"
            f"    except ImportError:\n"
            f"        y = None\n"
            f"and have main() report it."
        )
    elapsed = time.monotonic() - started

    # An import that touches a serial port or binds a socket shows up here.
    assert elapsed < 5.0, (
        f"{path.name} took {elapsed:.1f}s to import -- it is probably doing "
        f"work (I/O, a server bind, or a loop) that belongs in main()"
    )


@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.name)
def test_no_module_level_sys_exit(path):
    """A static check, independent of what the environment happens to provide.

    The import test above only catches sys.exit() on *this* machine; if the
    dependency is installed, the exit path is not taken and the defect hides.
    Walking the AST catches it either way.
    """
    import ast

    tree = ast.parse(path.read_text())
    offenders = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        is_exit = (
            isinstance(fn, ast.Attribute)
            and fn.attr == "exit"
            and isinstance(fn.value, ast.Name)
            and fn.value.id == "sys"
        ) or (isinstance(fn, ast.Name) and fn.id == "exit")
        if is_exit:
            offenders.append(node.lineno)

    if not offenders:
        return

    # Calls inside a function are fine: they run only when the function does.
    # So is the standard `if __name__ == "__main__": sys.exit(main())` guard,
    # which runs only when the file is executed. What is a defect is an
    # unconditional module-level call, or one inside a try/except that runs
    # on import.
    top_level = set()

    def is_main_guard(node):
        try:
            return (
                isinstance(node, ast.If)
                and ast.unparse(node.test) == "__name__ == '__main__'"
            )
        except Exception:
            return False

    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            top_level.add(node.value.lineno)
        elif is_main_guard(node):
            continue  # only runs as a script
        elif isinstance(node, (ast.If, ast.Try)):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Expr) and isinstance(sub.value, ast.Call):
                    top_level.add(sub.value.lineno)

    bad = [ln for ln in offenders if ln in top_level]
    assert not bad, (
        f"{path.name} calls sys.exit() at module level (line {bad}). "
        f"Importing it must not end the caller."
    )


def test_the_module_list_is_not_empty():
    """A parametrised test over an empty list passes vacuously. This project
    does not accept that, so the list is checked."""
    assert len(MODULES) >= 10, f"only found {len(MODULES)} modules -- check the globs"
