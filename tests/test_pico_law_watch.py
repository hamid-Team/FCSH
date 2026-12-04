"""Tests for code/pico_law_watch.py -- the Stage 2 diagnosis.

The first version of this tool called a correctly-inert law "frozen", because
it saw the measured rate move while the output did not. That is wrong: with no
command the reference model stays at zero, theta_x cannot adapt, and u is zero
by construction. Sending someone to look for a bug that is not there is worse
than saying nothing, so the distinction is tested.

Run:  pytest tests/test_pico_law_watch.py -v
"""

import sys
from pathlib import Path

import pytest

CODE = Path(__file__).resolve().parent.parent / "code"
sys.path.insert(0, str(CODE))

import pico_law_watch as w  # noqa: E402


def stats(cm, cr, xm, tx, tr, u):
    """Build the summary dict the judge() consumes: (min, max, last, n).

    judge() treats fewer than 20 samples as "nodata", so each list is padded
    to a realistic length (the real capture was 206 samples in 20 s at 10 Hz).
    """
    N = 206

    def s(vals):
        if not vals:
            return (0.0, 0.0, 0.0, 0)
        vals = list(vals)
        while len(vals) < N:
            vals.append(vals[-1])
        return (min(vals), max(vals), vals[-1], len(vals))

    return {
        "mrac_cm": s(cm),
        "mrac_cr": s(cr),
        "mrac_xm": s(xm),
        "mrac_tx": s(tx),
        "mrac_tr": s(tr),
        "mrac_u": s(u),
    }


def test_no_command_is_inert_not_frozen():
    """The real measurement from the bench: cmd=0, xm=0, theta_x=0, u=0,
    while the measured rate wobbles on gyro noise."""
    st = stats(
        cm=[0.0] * 206,
        cr=[-0.0017, -0.0014, -0.0007, 0.0014],
        xm=[0.0] * 206,
        tx=[0.0] * 206,
        tr=[1.0] * 206,
        u=[0.0] * 206,
    )
    verdict, why = w.judge(st)
    assert verdict == "inert", f"expected inert, got {verdict}: {why}"
    assert "no command" in why.lower() or "identically zero" in why


def test_unmoved_aircraft_with_a_command_is_still():
    st = stats(
        cm=[0.0, 0.3, 0.3],
        cr=[0.0, 0.0, 0.0],
        xm=[0.0, 0.1, 0.2],
        tx=[0.0, 0.0, 0.0],
        tr=[1.0] * 3,
        u=[0.0] * 3,
    )
    verdict, _ = w.judge(st)
    assert verdict == "still"


def test_command_and_motion_but_no_output_is_frozen():
    """This one really is a fault: the inputs moved and the output did not."""
    st = stats(
        cm=[0.0, 0.3, 0.3],
        cr=[0.0, 0.2, 0.25],
        xm=[0.0, 0.1, 0.2],
        tx=[0.0, 0.0, 0.0],
        tr=[1.0] * 3,
        u=[0.0] * 3,
    )
    verdict, _ = w.judge(st)
    assert verdict == "frozen"


def test_output_without_tracking_is_open_loop():
    """The real bench result: the law produces output but the rate does not
    follow the command (no motors, nothing flying). That is open-loop, not
    live -- calling it live was the mistake this test pins."""
    st = stats(
        cm=[0.0, 0.3, 0.2],
        cr=[0.0, 0.25, -0.10],
        xm=[0.0, 0.29, 0.2],
        tx=[1.5, 1.6, 1.5],
        tr=[2.9, 3.0, 2.9],
        u=[0.0, 1.4, 0.9],
    )
    verdict, why = w.judge(st, agreement=0.5, considered=20)
    assert verdict == "open-loop", why
    assert "chance" in why


def test_a_working_law_is_live():
    """Tracked: the rate follows the command well above chance."""
    st = stats(
        cm=[0.0, 0.3, 0.2],
        cr=[0.0, 0.25, 0.18],
        xm=[0.0, 0.12, 0.10],
        tx=[0.0, 0.03, 0.02],
        tr=[1.0, 1.01, 1.0],
        u=[0.0, 0.004, 0.003],
    )
    verdict, why = w.judge(st, agreement=0.9, considered=20)
    assert verdict == "live", why
    assert "follows the command" in why


def test_static_plant_is_not_a_fault():
    """Measured on the bench with the stream fix in place: inputs fresh (stale
    stops incrementing), the law adapting, but the airframe cannot rotate
    because no motors are connected. Reporting that as 'open-loop' invites a
    search for a control bug; it is the expected state on a bench."""
    st = stats(
        cm=[0.0, 0.5, -0.5, 0.3],
        cr=[0.0, 0.0005, -0.001, 0.0002],
        xm=[0.0, 0.49, -0.49, 0.3],
        tx=[1.3, 2.1, 1.5, 1.8],
        tr=[2.6, 3.5, 2.9, 3.2],
        u=[0.0, 1.9, -1.9, 1.1],
    )
    verdict, why = w.judge(st, agreement=0.52, considered=219)
    assert verdict == "static-plant", why
    assert "does not rotate" in why or "cannot move" in why


def test_moving_plant_that_does_not_follow_is_open_loop():
    """Here the airframe really does move, and the rate still does not follow
    the command. That is a control-path fault, not a bench artefact."""
    st = stats(
        cm=[0.0, 0.5, -0.5, 0.3],
        cr=[0.0, 0.4, -0.3, 0.1],
        xm=[0.0, 0.49, -0.49, 0.3],
        tx=[1.3, 2.1, 1.5, 1.8],
        tr=[2.6, 3.5, 2.9, 3.2],
        u=[0.0, 1.9, -1.9, 1.1],
    )
    verdict, why = w.judge(st, agreement=0.5, considered=100)
    assert verdict == "open-loop", why


def test_output_without_enough_samples_is_untested():
    st = stats(
        cm=[0.0, 0.3],
        cr=[0.0, 0.1],
        xm=[0.0, 0.1],
        tx=[0.0, 0.1],
        tr=[1.0, 1.0],
        u=[0.0, 0.01],
    )
    verdict, _ = w.judge(st, agreement=None, considered=2)
    assert verdict == "untested"


def test_no_pico_data():
    st = {k: None for k in ("mrac_cm", "mrac_cr", "mrac_xm", "mrac_tx", "mrac_tr", "mrac_u")}
    verdict, _ = w.judge(st)
    assert verdict == "nodata"


def test_too_few_samples_is_nodata():
    st = {
        "mrac_cm": (0.0, 0.0, 0.0, 1),
        "mrac_cr": (0.0, 0.0, 0.0, 1),
        "mrac_xm": (0.0, 0.0, 0.0, 1),
        "mrac_tx": (0.0, 0.0, 0.0, 1),
        "mrac_tr": (1.0, 1.0, 1.0, 1),
        "mrac_u": (0.0, 0.0, 0.0, 1),
    }
    verdict, _ = w.judge(st)
    assert verdict == "nodata"


def test_tracked_names_match_the_firmware():
    """The six names are what main.cpp publishes; a rename there must fail
    here rather than silently watching for something nobody sends."""
    src = (CODE / "main.cpp").read_text()
    for name in w.TRACKED:
        assert f'"{name}"' in src, f"{name} is not published by main.cpp"
