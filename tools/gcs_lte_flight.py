"""Flight control over the LTE link: a guarded command panel.

Design boundary, stated once and enforced everywhere
----------------------------------------------------
The control loop runs at 400 Hz (2.5 ms). The measured LTE round trip is 34-55 ms.
Stick input over that path arrives several loop periods late, so this panel does
NOT send RC_CHANNELS_OVERRIDE. What it sends is what a flight controller can
absorb safely at a few hertz:

  * **mode requests** (GUIDED / LOITER / RTL / LAND) -- the FC keeps flying,
  * **position setpoints** -- the FC's own position loop closes around them,
  * **velocity setpoints** in GUIDED -- bounded, low-rate, and stopped the
    moment the link degrades.

Every send goes through tools/lte_command.py's guard, which refuses when there is
no RTT measurement, fewer than three samples, a mean above 150 ms, or a worst-case
above 300 ms. The panel shows the guard's verdict *before* the button is pressed,
so a refusal is never a surprise.

Interface elements follow the patterns drone operators already know:
  * mode buttons grouped like Mission Planner's Actions tab,
  * altitude/speed nudges as spin boxes,
  * a prominent RTL and a LAND that is visually distinct (destructive),
  * a live state line so the operator always knows what the aircraft was told and
    whether it was confirmed.
"""

import time

from PyQt5 import QtCore, QtGui, QtWidgets

try:
    import lte_command as cmd

    HAVE_CMD = True
except Exception:
    HAVE_CMD = False


# Velocities are bounded; the panel never offers anything a GUIDED controller
# cannot follow comfortably at a 5 Hz update rate.
MAX_VEL = 2.0  # m/s
MAX_YAW_RATE = 0.6  # rad/s
STEP_ALT = 0.5  # m per click
STEP_VEL = 0.2  # m/s per click


class _ModeButton(QtWidgets.QPushButton):
    """A mode button that states whether the link currently permits it."""

    def __init__(self, text, mode, danger=False, parent=None):
        super().__init__(text, parent)
        self.mode = mode
        self.setMinimumHeight(38)
        self.setFont(QtGui.QFont("", 11, QtGui.QFont.Bold))
        base = "#c0392b" if danger else "#2c3e50"
        self._base = base
        self.setStyleSheet(
            f"QPushButton{{background:{base};color:white;border-radius:6px;}}"
            "QPushButton:disabled{background:#7f8c8d;}"
        )

    def set_permitted(self, ok, why):
        self.setEnabled(ok)
        self.setToolTip(why)


class LteFlightTab(QtWidgets.QWidget):
    """Guarded flight commands over the LTE link."""

    def __init__(self, guard=None, parent=None):
        super().__init__(parent)
        self.guard = guard
        self._master = None
        self._pos = {}
        self._fix = 0
        self._alt_target = None
        self._pos_ok = False
        self._build()
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self.refresh_state)
        self._timer.start(1500)
        # The guard needs its own measurements. Relying on another tab to have
        # sampled RTT left this panel showing "no measurement" on a working link,
        # so it samples for itself, at a rate that does not disturb the link.
        self._rtt_timer = QtCore.QTimer(self)
        self._rtt_timer.timeout.connect(self.sample_rtt)
        self._rtt_timer.start(6000)
        self.sample_rtt()
        self.refresh_state()

    def sample_rtt(self):
        """Take one RTT sample through the LTE interface, in the background."""
        if self.guard is None:
            return
        try:
            import gcs_deepdive as dd
        except Exception:
            return
        ms, err = dd.measure_rtt(dd.LTE_SUPERVISOR_REMOTE)
        if ms is not None:
            self.guard.add_sample(ms)
            self._last_rtt_err = ""
        else:
            self._last_rtt_err = err

    # ---- construction ---------------------------------------------------
    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        title = QtWidgets.QLabel("Flight control over LTE")
        f = title.font()
        f.setBold(True)
        f.setPointSize(f.pointSize() + 2)
        title.setFont(f)
        root.addWidget(title)

        note = QtWidgets.QLabel(
            "Setpoints and modes only -- no stick input. Every command is refused "
            "unless the measured round trip permits it (mean < 150 ms, worst < 300 ms)."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color:#7f8c8d")
        root.addWidget(note)

        # ---- state line
        self.state = QtWidgets.QLabel("link: unknown")
        self.state.setObjectName("lte_state")
        self.state.setStyleSheet("font-size:15px;font-weight:bold")
        root.addWidget(self.state)

        self.verdict = QtWidgets.QLabel("guard: no measurement")
        self.verdict.setWordWrap(True)
        root.addWidget(self.verdict)

        # ---- modes
        gb_mode = QtWidgets.QGroupBox("Mode")
        ml = QtWidgets.QHBoxLayout(gb_mode)
        self.mode_buttons = {}
        for text, mode, danger in (
            ("GUIDED", "GUIDED", False),
            ("LOITER", "LOITER", False),
            ("RTL", "RTL", True),
            ("LAND", "LAND", True),
        ):
            b = _ModeButton(text, mode, danger)
            b.clicked.connect(lambda _=False, m=mode: self.request_mode(m))
            self.mode_buttons[mode] = b
            ml.addWidget(b)
        root.addWidget(gb_mode)

        # ---- position setpoint
        gb_pos = QtWidgets.QGroupBox("Position setpoint (GUIDED)")
        pl = QtWidgets.QGridLayout(gb_pos)

        self.lbl_here = QtWidgets.QLabel("current: -")
        pl.addWidget(self.lbl_here, 0, 0, 1, 4)

        self.alt_spin = QtWidgets.QDoubleSpinBox()
        self.alt_spin.setRange(-5.0, 200.0)
        self.alt_spin.setSingleStep(STEP_ALT)
        self.alt_spin.setDecimals(1)
        self.alt_spin.setSuffix(" m")
        self.alt_spin.setValue(2.0)
        pl.addWidget(QtWidgets.QLabel("altitude"), 1, 0)
        pl.addWidget(self.alt_spin, 1, 1)

        self.btn_here = QtWidgets.QPushButton("Hold here")
        self.btn_here.clicked.connect(self.send_here)
        pl.addWidget(self.btn_here, 1, 2, 1, 2)

        self.btn_alt = QtWidgets.QPushButton("Go to altitude")
        self.btn_alt.clicked.connect(self.send_altitude)
        pl.addWidget(self.btn_alt, 2, 2, 1, 2)

        self.lbl_target = QtWidgets.QLabel("target: none")
        pl.addWidget(self.lbl_target, 3, 0, 1, 4)
        root.addWidget(gb_pos)

        # ---- velocity nudges
        gb_vel = QtWidgets.QGroupBox("Velocity nudge (GUIDED, bounded)")
        vl = QtWidgets.QHBoxLayout(gb_vel)
        self.vel = QtWidgets.QDoubleSpinBox()
        self.vel.setRange(0.0, MAX_VEL)
        self.vel.setSingleStep(STEP_VEL)
        self.vel.setDecimals(1)
        self.vel.setValue(0.5)
        self.vel.setSuffix(" m/s")
        vl.addWidget(self.vel)
        for text, key in (
            ("forward", "fwd"),
            ("back", "back"),
            ("left", "left"),
            ("right", "right"),
        ):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _=False, k=key: self.nudge(k))
            self.mode_buttons[key] = b
            vl.addWidget(b)
        self.btn_stop = QtWidgets.QPushButton("STOP")
        self.btn_stop.setStyleSheet("background:#c0392b;color:white;font-weight:bold")
        self.btn_stop.clicked.connect(self.stop)
        vl.addWidget(self.btn_stop)
        root.addWidget(gb_vel)

        # ---- command log
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(150)
        root.addWidget(self.log, 1)

    # ---- inputs ---------------------------------------------------------
    def set_master(self, master):
        self._master = master

    def set_guard(self, guard):
        self.guard = guard

    def set_position(self, pos):
        self._pos = pos or {}
        lat, lon, alt = self._pos.get("lat"), self._pos.get("lon"), self._pos.get("alt")
        if lat and lon:
            self.lbl_here.setText(
                f"current: {lat:.7f}, {lon:.7f}, {(alt or 0):.1f} m  (fix {self._fix})"
            )
        else:
            self.lbl_here.setText("current: waiting for GPS")

    def set_fix(self, fix):
        self._fix = int(fix or 0)

    # ---- guard verdict --------------------------------------------------
    def refresh_state(self):
        if self.guard is None or not HAVE_CMD:
            self.verdict.setText("guard: unavailable -- commands disabled")
            self.state.setText("link: no guard")
            for b in self.mode_buttons.values():
                b.set_permitted(False, "no guard")
            return
        stats = self.guard.rtt_stats()
        pos_ok = self._fix >= 3 and bool(self._pos.get("lat"))
        self._pos_ok = pos_ok
        if not stats:
            self.state.setText("link: no RTT measurement")
            self.verdict.setText("guard: waiting for a round-trip sample")
            ok = False
            why = "no RTT sample yet"
        else:
            ok, why = self.guard.check("mode")
            colour = "#1e8449" if ok else "#c0392b"
            self.state.setText(
                f"RTT mean {stats['mean']:.0f} ms · max {stats['max']:.0f} ms · "
                f"jitter {stats['jitter']:.0f} ms · n={stats['n']}"
            )
            self.state.setStyleSheet(f"color:{colour}")
            self.verdict.setText(f"guard: {'COMMANDS ALLOWED' if ok else 'BLOCKED'} -- {why}")
        # Only the mode buttons track the guard; the velocity nudges are plain
        # buttons and are enabled separately below (a nudge is a setpoint, but it
        # also needs a position to move from).
        for name, b in self.mode_buttons.items():
            if name in ("fwd", "back", "left", "right"):
                b.setEnabled(ok and pos_ok)
                b.setToolTip("" if (ok and pos_ok) else (why if not ok else "needs a 3D fix"))
            else:
                b.set_permitted(ok, why)
        self.btn_here.setEnabled(ok and pos_ok)
        self.btn_alt.setEnabled(ok and pos_ok)
        self.btn_here.setToolTip(
            "" if (ok and pos_ok) else ("link blocked" if not ok else "needs a 3D fix")
        )
        self.btn_alt.setToolTip(self.btn_here.toolTip())
        self.btn_stop.setEnabled(self._master is not None)

    # ---- sending --------------------------------------------------------
    def _do(self, action, what, fn):
        if not (HAVE_CMD and self._master):
            self._say(f"REFUSED {what}: no aircraft connection")
            return
        # A disabled button is a UI hint, not a safeguard: a scripted call or a
        # stale refresh could still reach here, so the conditions are re-checked.
        if action == "setpoint" and not self._pos_ok:
            self._say(f"REFUSED {what}: needs a 3D fix and a position")
            return
        try:
            self.guard.send(action, fn)
            self._say(f"SENT {what}")
        except Exception as e:
            self._say(f"REFUSED {what}: {e}")
        self.refresh_state()

    def _say(self, line):
        self.log.appendPlainText(f"{time.strftime('%H:%M:%S')}  {line}")

    def request_mode(self, mode):
        self._do("mode", f"mode {mode}", lambda: cmd.send_mode(self._master, mode))

    def send_here(self):
        lat, lon = self._pos.get("lat"), self._pos.get("lon")
        alt = self.alt_spin.value()
        self._alt_target = alt
        self.lbl_target.setText(f"target: hold {lat:.7f}, {lon:.7f} @ {alt:.1f} m")
        self._do(
            "setpoint",
            f"hold here @ {alt:.1f} m",
            lambda: cmd.send_setpoint(self._master, lat, lon, alt),
        )

    def send_altitude(self):
        lat, lon = self._pos.get("lat"), self._pos.get("lon")
        alt = self.alt_spin.value()
        self._alt_target = alt
        self.lbl_target.setText(f"target: climb/descend to {alt:.1f} m")
        self._do(
            "setpoint",
            f"altitude {alt:.1f} m",
            lambda: cmd.send_setpoint(self._master, lat, lon, alt),
        )

    def nudge(self, key):
        """One bounded velocity step, held for a short pulse then stopped.

        A velocity setpoint in GUIDED persists until replaced, so each nudge is
        a pulse followed by an explicit stop: the aircraft moves a little and
        then holds, which is the only safe shape for a command arriving with
        30-50 ms of latency.
        """
        v = self.vel.value()
        vec = {
            "fwd": (v, 0.0),
            "back": (-v, 0.0),
            "left": (0.0, -v),
            "right": (0.0, v),
        }[key]
        label = {"fwd": "forward", "back": "back", "left": "left", "right": "right"}[key]

        def send():
            self._master.mav.set_position_target_local_ned_send(
                0,
                self._master.target_system,
                self._master.target_component,
                9,  # MAV_FRAME_BODY_OFFSET_NED
                0b0000111111000111,
                0,
                0,
                0,
                vec[0],
                vec[1],
                0,
                0,
                0,
                0,
                0,
                0.0,
            )

        self._do("setpoint", f"nudge {label} {v:.1f} m/s", send)
        # Explicit stop after the pulse so the aircraft does not keep moving.
        QtCore.QTimer.singleShot(500, self.stop)

    def stop(self):
        if not self._master:
            return

        def send():
            self._master.mav.set_position_target_local_ned_send(
                0,
                self._master.target_system,
                self._master.target_component,
                9,
                0b0000111111000111,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0.0,
            )

        try:
            send()
            self._say("SENT stop (zero velocity)")
        except Exception as e:
            self._say(f"stop failed: {e}")
