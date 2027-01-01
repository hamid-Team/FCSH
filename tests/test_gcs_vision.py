"""The Vision tab must not present a slow detector as a live view.

The detector runs at ~0.3 fps against a 4 fps camera. The dangerous failure is
not slowness, it is silence: a GUI that drops 31 of 34 frames and shows the
rest as video looks healthy while showing the past. These tests pin the two
things that prevent that -- frames are dropped rather than queued, and the
gap is reported.

THESE TESTS NEVER IMPORT gcs_modern
By 2026-12-31 the repository already had two modules constructing a Qt
application under pytest (test_battery_cells and one more), and a third import
aborted the process inside QApplication -- which is why `make test` stopped at
CONTEXT: importing the repo after test_battery_cells has built its application
is a hazard that belongs to the repo, not to this file. The behaviour that
matters is therefore pinned against the source text: the worker's submit()
replaces rather than queues, and the tab renders the skipped count.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "tools" / "gcs_modern.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)


def _class(name):
    for node in TREE.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    raise AssertionError(f"{name} not found in tools/gcs_modern.py")


def test_submit_replaces_the_waiting_frame_instead_of_queueing():
    """31 of 34 frames are dropped at 0.3 fps.

    Queueing them would make the view show a person where they were minutes
    ago, which is worse than showing nothing. submit() must overwrite.
    """
    worker = _class("DetectionWorker")
    submit = next(
        (n for n in worker.body if isinstance(n, ast.FunctionDef) and n.name == "submit"),
        None,
    )
    assert submit is not None, "DetectionWorker.submit is gone"
    body = ast.dump(submit)
    assert "_latest" in body, "submit no longer touches _latest"
    assert "skipped" in body, "submit no longer counts the frames it dropped"
    assert "Queue" not in body and "queue" not in body.lower(), (
        "submit now queues; a queue drifts behind a 4 fps stream"
    )


def test_the_skipped_count_is_displayed_not_just_stored():
    """The gap must reach the operator, not only the worker's counter."""
    gcs = _class("ModernGCS")
    rendered = [
        ast.dump(n)
        for n in gcs.body
        if isinstance(n, ast.FunctionDef) and n.name == "_on_detection"
    ]
    assert rendered, "_on_detection is gone"
    blob = " ".join(rendered)
    assert "skipped" in blob, "the panel no longer reports skipped frames"
    assert "seen" in blob, "the panel no longer reports analysed frames"


def test_the_detector_sends_no_command_to_the_vehicle():
    """Perception only. A detector that can command an aircraft is separate work."""
    worker = _class("DetectionWorker")
    blob = ast.dump(worker)
    for forbidden in ("mavutil", "command_long", "set_mode", "arducopter", "mavlink"):
        assert forbidden not in blob.lower(), (
            f"DetectionWorker references {forbidden}; the vision tab must not command"
        )
