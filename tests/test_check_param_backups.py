"""Tests for the gate in scripts/check_param_backups.py.

A gate that prints FAIL and exits 0 is worse than no gate, because CI reads the
exit code. That is exactly what happened the first time the SITL overlay check
was added: `check_absent_list()`'s return value was assigned over the overlay's
count, so a malformed overlay produced a FAIL line and a green build. It was
caught by mutating the servo order and watching the exit code.

These tests therefore assert the EXIT CODE, not the printed text.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_param_backups.py"


def run_gate() -> subprocess.CompletedProcess:
    # -B: never write bytecode. A stale .pyc served the mutated servo dict once
    # already, and it made a correct source file look broken.
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_gate_passes_on_the_committed_tree():
    r = run_gate()
    assert r.returncode == 0, r.stdout + r.stderr


def test_overlay_failure_changes_the_exit_code(tmp_path, monkeypatch):
    """The overlay check must reach the exit status, not just stdout.

    Simulates the overlay disagreeing with the standard X order by running the
    gate against a copy of the tool with one servo value changed.
    """
    tools = tmp_path / "tools"
    tools.mkdir()
    tool = (ROOT / "tools" / "sitl_launch_param.py").read_text()
    mutated = tool.replace('"SERVO2_FUNCTION": "34"', '"SERVO2_FUNCTION": "36"')
    assert mutated != tool, "the anchor the mutation targets has moved"
    (tools / "sitl_launch_param.py").write_text(mutated)

    import os

    env = dict(os.environ, SITL_LAUNCH_PARAM_PATH=str(tools / "sitl_launch_param.py"))
    r = subprocess.run(
        [sys.executable, "-B", str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
    )
    assert r.returncode != 0, (
        "a mutated servo order was accepted; the overlay check does not "
        "reach the exit code\n" + r.stdout
    )
    assert "servo order" in r.stdout


def test_overlay_check_would_catch_a_carried_device_id(tmp_path):
    """COMPASS_* must never appear in the overlay.

    Carrying the aircraft's device IDs into SITL produced a pre-arm failure
    ("Compass not calibrated"), because the ID selects a slot the simulator has
    no calibration for.
    """
    tools = tmp_path / "tools"
    tools.mkdir()
    tool = (ROOT / "tools" / "sitl_launch_param.py").read_text()
    mutated = tool.replace(
        "COMPASS: dict[str, str] = {}",
        'COMPASS: dict[str, str] = {"COMPASS_USE": "1"}',
    )
    assert mutated != tool
    (tools / "sitl_launch_param.py").write_text(mutated)

    import os

    env = dict(os.environ, SITL_LAUNCH_PARAM_PATH=str(tools / "sitl_launch_param.py"))
    r = subprocess.run(
        [sys.executable, "-B", str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
    )
    assert r.returncode != 0, r.stdout
    assert "compass" in r.stdout.lower() or "identity" in r.stdout
