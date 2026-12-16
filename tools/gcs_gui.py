#!/usr/bin/env python3
"""Drone GCS -- a PyQt5 ground station for the ArduCopter / Pixhawk 2.4.8 project.

Built on this project's own, tested stack (pymavlink + the mavlink-router layer),
not on a dronekit fork. It connects to the MAVLink router's TCP server (default
127.0.0.1:5760) or straight to a serial port, and shows live telemetry; the
buttons run the project's existing tools.

Read-only by default. Arm/Disarm are separate, clearly marked, and require the
aircraft to be safe to arm first.

Run:
    python3 tools/gcs_gui.py                 # router TCP 127.0.0.1:5760
    python3 tools/gcs_gui.py --conn tcp:127.0.0.1:5760
    python3 tools/gcs_gui.py --conn /dev/ttyUSB0 --baud 57600
"""

import argparse
import os
import subprocess
import sys
import threading
import time

from PyQt5 import QtCore, QtWidgets

try:
    from pymavlink import mavutil
except ImportError:
    mavutil = None

# Live plot (attitude + battery over time). Optional: the GUI still runs
# without matplotlib, just without the plot.
try:
    import matplotlib

    matplotlib.use("Qt5Agg")
    from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
    from matplotlib.figure import Figure

    HAVE_PLOT = True
except Exception:
    HAVE_PLOT = False

HIST = 150  # samples kept for the rolling plot (~30 s at 5 Hz)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

# ArduCopter flight modes commonly used
MODE_NAMES = {
    0: "STABILIZE",
    1: "ACRO",
    2: "ALT_HOLD",
    3: "AUTO",
    4: "GUIDED",
    5: "LOITER",
    6: "RTL",
    7: "CIRCLE",
    9: "LAND",
    16: "POSHOLD",
    17: "BRAKE",
    21: "SPORT",
    22: "FLIP",
    23: "AUTOTUNE",
    24: "POSHOLD",
    27: "AUTO_RTL",
}


class MavLinkWorker(QtCore.QThread):
    """Owns the pymavlink connection and emits a snapshot dict at ~5 Hz."""

    updated = QtCore.pyqtSignal(dict)
    status = QtCore.pyqtSignal(str)

    def __init__(self, conn, baud):
        super().__init__()
        self.conn = conn
        self.baud = baud
        self._running = True
        self.master = None
        self._lock = threading.Lock()

    def stop(self):
        self._running = False

    def run(self):
        if mavutil is None:
            self.status.emit("pymavlink not installed")
            return
        self.status.emit("connecting to %s ..." % self.conn)
        try:
            if self.conn.startswith(("tcp:", "udp:", "udpin:", "udpout:")):
                self.master = mavutil.mavlink_connection(self.conn, source_system=254)
            else:
                self.master = mavutil.mavlink_connection(self.conn, baud=self.baud)
        except Exception as e:
            self.status.emit("connect failed: %s" % e)
            return

        hb = self.master.wait_heartbeat(timeout=12)
        if hb is None:
            self.status.emit("no heartbeat on %s" % self.conn)
            return
        self.status.emit("LINK OK  sys=%d" % hb.get_srcSystem())

        # request the streams we display
        for s in (1, 2, 6, 10, 24, 30):
            try:
                self.master.mav.request_data_stream_send(
                    self.master.target_system, self.master.target_component, s, 5, 1
                )
            except Exception:
                pass

        snap = {
            "armed": False,
            "mode": "-",
            "roll": 0,
            "pitch": 0,
            "yaw": 0,
            "volt": 0,
            "batt": 0,
            "fix": 0,
            "sats": 0,
            "thr": 0,
            "rc": [0] * 8,
            "sv": [0] * 4,
            "att_t": 0,
        }
        last_emit = 0.0
        while self._running:
            try:
                msg = self.master.recv_match(blocking=False)
            except Exception:
                time.sleep(0.05)
                continue
            if msg is not None:
                t = msg.get_type()
                if t == "HEARTBEAT" and msg.type == 2:
                    snap["armed"] = bool(msg.base_mode & 128)
                    snap["mode"] = MODE_NAMES.get(msg.custom_mode, str(msg.custom_mode))
                elif t == "ATTITUDE":
                    import math

                    snap["roll"] = math.degrees(msg.roll)
                    snap["pitch"] = math.degrees(msg.pitch)
                    snap["yaw"] = math.degrees(msg.yaw)
                    snap["att_t"] = time.time()
                elif t == "SYS_STATUS":
                    snap["volt"] = msg.voltage_battery / 1000.0
                    snap["batt"] = msg.battery_remaining
                elif t == "VFR_HUD":
                    snap["thr"] = msg.throttle
                elif t == "GPS_RAW_INT":
                    snap["fix"] = msg.fix_type
                    snap["sats"] = msg.satellites_visible
                elif t == "RC_CHANNELS":
                    snap["rc"] = [
                        msg.chan1_raw,
                        msg.chan2_raw,
                        msg.chan3_raw,
                        msg.chan4_raw,
                        msg.chan5_raw,
                        msg.chan6_raw,
                        msg.chan7_raw,
                        msg.chan8_raw,
                    ]
                elif t == "SERVO_OUTPUT_RAW":
                    snap["sv"] = [msg.servo1_raw, msg.servo2_raw, msg.servo3_raw, msg.servo4_raw]
            now = time.time()
            if now - last_emit >= 0.2:
                self.updated.emit(dict(snap))
                last_emit = now
            time.sleep(0.005)
        try:
            self.master.close()
        except Exception:
            pass

    def command(self, cmd, params):
        """Send a COMMAND_LONG if connected (used by arm/disarm)."""
        if self.master is None:
            return False
        try:
            self.master.mav.command_long_send(
                self.master.target_system, self.master.target_component, cmd, 0, *params
            )
            return True
        except Exception:
            return False


class GCS(QtWidgets.QMainWindow):
    def __init__(self, conn, baud):
        super().__init__()
        self.setWindowTitle("Drone GCS -- ArduCopter / Pixhawk 2.4.8")
        self.resize(1000, 860)
        self.worker = MavLinkWorker(conn, baud)
        self.worker.updated.connect(self.on_update)
        self.worker.status.connect(self.on_status)
        self._build_ui()
        self.worker.start()

    # ---------------- UI ----------------
    def _build_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QVBoxLayout(central)

        # connection + status bar
        top = QtWidgets.QHBoxLayout()
        self.conn_lbl = QtWidgets.QLabel("connecting...")
        self.conn_lbl.setStyleSheet("font-weight:bold;font-size:15px;")
        top.addWidget(self.conn_lbl)
        top.addStretch(1)
        self.arm_lbl = QtWidgets.QLabel("DISARMED")
        self.arm_lbl.setStyleSheet(
            "font-weight:bold;font-size:15px;color:white;background:#555;padding:2px 10px;border-radius:4px;"
        )
        top.addWidget(self.arm_lbl)
        self.mode_lbl = QtWidgets.QLabel("mode: -")
        self.mode_lbl.setStyleSheet("font-size:15px;")
        top.addWidget(self.mode_lbl)
        root.addLayout(top)

        # telemetry grid
        grid = QtWidgets.QGridLayout()
        self.fields = {}

        def add_field(row, col, key, label):
            box = QtWidgets.QGroupBox(label)
            v = QtWidgets.QLabel("--")
            v.setAlignment(QtCore.Qt.AlignCenter)
            v.setStyleSheet("font-size:22px;font-weight:bold;")
            QtWidgets.QVBoxLayout(box).addWidget(v)
            grid.addWidget(box, row, col)
            self.fields[key] = v

        add_field(0, 0, "attitude", "Attitude R/P/Y (deg)")
        add_field(0, 1, "battery", "Battery")
        add_field(0, 2, "gps", "GPS")
        add_field(1, 0, "thr", "Throttle %")
        add_field(1, 1, "rc", "RC ch1-4")
        add_field(1, 2, "motors", "Motors M1-4 (out)")
        root.addLayout(grid)

        # motor bars (M1..M4) for the front-left diagnosis
        mbox = QtWidgets.QGroupBox("Motor outputs (1100 idle .. 1900 max) -- watch M4 / front-left")
        ml = QtWidgets.QGridLayout(mbox)
        self.bars = []
        names = ["M1 FR", "M2 RR", "M3 RL", "M4 FL"]
        for i, nm in enumerate(names):
            lb = QtWidgets.QLabel(nm)
            bar = QtWidgets.QProgressBar()
            bar.setRange(1000, 2000)
            bar.setValue(1100)
            ml.addWidget(lb, i, 0)
            ml.addWidget(bar, i, 1)
            self.bars.append(bar)
        root.addWidget(mbox)

        # live plot: roll/pitch/alt (deg) and battery (V) over time
        self.hist = {"t": [], "roll": [], "pitch": [], "volt": []}
        if HAVE_PLOT:
            self.fig = Figure(figsize=(8, 2.4), tight_layout=True)
            self.ax = self.fig.add_subplot(111)
            self.ax2 = self.ax.twinx()
            self.ax.set_ylabel("roll/pitch (deg)")
            self.ax2.set_ylabel("battery (V)")
            self.ax.grid(True, alpha=0.3)
            (self.ln_roll,) = self.ax.plot([], [], "r-", label="roll")
            (self.ln_pitch,) = self.ax.plot([], [], "b-", label="pitch")
            (self.ln_volt,) = self.ax2.plot([], [], "g-", label="battery")
            self.ax.legend(loc="upper left", fontsize=8)
            self.canvas = FigureCanvasQTAgg(self.fig)
            self.canvas.setMinimumHeight(170)
            root.addWidget(self.canvas)
        else:
            self.canvas = None

        # actions
        act = QtWidgets.QHBoxLayout()

        def mkbtn(text, slot, danger=False):
            b = QtWidgets.QPushButton(text)
            if danger:
                b.setStyleSheet("background:#c0392b;color:white;font-weight:bold;")
            b.clicked.connect(slot)
            return b

        act.addWidget(mkbtn("Hardware check", self.run_hw_check))
        act.addWidget(mkbtn("Param report", self.run_param_report))
        act.addStretch(1)
        act.addWidget(mkbtn("Armed?", self.refresh_arm_state))
        act.addWidget(mkbtn("ARM", self.arm, danger=True))
        act.addWidget(mkbtn("DISARM", self.disarm, danger=True))
        root.addLayout(act)

        # log
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(500)
        root.addWidget(self.log, 1)

    def out(self, text):
        self.log.appendPlainText(time.strftime("%H:%M:%S  ") + text)

    # ---------------- slots ----------------
    def on_status(self, s):
        self.conn_lbl.setText(s)
        self.out(s)

    def on_update(self, snap):
        roll, pitch, yaw = snap["roll"], snap["pitch"], snap["yaw"]
        self.fields["attitude"].setText("%+.1f / %+.1f / %+.1f" % (roll, pitch, yaw))
        if snap["volt"]:
            self.fields["battery"].setText("%.2f V  %d%%" % (snap["volt"], snap["batt"]))
        self.fields["gps"].setText("fix %d  %d sats" % (snap["fix"], snap["sats"]))
        self.fields["thr"].setText("%d%%" % snap["thr"])
        self.fields["rc"].setText("%d/%d/%d/%d" % tuple(snap["rc"][:4]))
        self.fields["motors"].setText("%d/%d/%d/%d" % tuple(snap["sv"]))
        for i, v in enumerate(snap["sv"]):
            self.bars[i].setValue(v)
        # M4 (front-left) warning if it sits at idle while others are high
        others = snap["sv"][:3]
        m4 = snap["sv"][3]
        warn = m4 <= 1130 and max(others) >= 1250
        self.bars[3].setStyleSheet("QProgressBar::chunk{background:#c0392b;}" if warn else "")
        if warn:
            self.out("WARNING: M4 (front-left) at idle while others command high")
        # arm banner
        armed = snap["armed"]
        self.arm_lbl.setText("ARMED" if armed else "DISARMED")
        self.arm_lbl.setStyleSheet(
            "font-weight:bold;font-size:15px;color:white;padding:2px 10px;border-radius:4px;"
            "background:%s;" % ("#c0392b" if armed else "#555")
        )
        self.mode_lbl.setText("mode: %s" % snap["mode"])
        self._update_plot(snap)

    def _update_plot(self, snap):
        if not HAVE_PLOT or self.canvas is None:
            return
        h = self.hist
        h["t"].append(time.time())
        h["roll"].append(snap["roll"])
        h["pitch"].append(snap["pitch"])
        h["volt"].append(snap["volt"])
        for k in h:
            if len(h[k]) > HIST:
                del h[k][: len(h[k]) - HIST]
        if len(h["t"]) < 2:
            return
        t0 = h["t"][0]
        xs = [t - t0 for t in h["t"]]
        self.ln_roll.set_data(xs, h["roll"])
        self.ln_pitch.set_data(xs, h["pitch"])
        self.ln_volt.set_data(xs, h["volt"])
        self.ax.set_xlim(0, max(1.0, xs[-1]))
        # roll/pitch auto-y around current data (min +/-10 deg so it is stable)
        rp = h["roll"] + h["pitch"]
        self.ax.set_ylim(min(-10, min(rp) - 2), max(10, max(rp) + 2))
        v = [x for x in h["volt"] if x > 0]
        if v:
            self.ax2.set_ylim(min(v) - 0.3, max(v) + 0.3)
        self.canvas.draw_idle()

    def run_tool(self, name):
        self.out("running tools/%s ..." % name)
        try:
            p = subprocess.Popen(
                [sys.executable, os.path.join(HERE, name)],
                cwd=REPO,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
        except Exception as e:
            self.out("failed to start %s: %s" % (name, e))
            return

        def drain():
            for line in p.stdout:
                self.out(line.rstrip())
            self.out("%s finished" % name)

        threading.Thread(target=drain, daemon=True).start()

    def run_hw_check(self):
        self.run_tool("check_hardware.py")

    def run_param_report(self):
        self.run_tool("report_params.py")

    def refresh_arm_state(self):
        self.out("(arm state is shown live in the banner above)")

    def arm(self):
        ok = self.worker.command(
            mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, (1, 0, 0, 0, 0, 0, 0)
        )
        self.out("ARM command sent" if ok else "ARM: not connected")

    def disarm(self):
        ok = self.worker.command(
            mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, (0, 0, 0, 0, 0, 0, 0)
        )
        self.out("DISARM command sent" if ok else "DISARM: not connected")

    def closeEvent(self, e):
        self.worker.stop()
        self.worker.wait(2000)
        super().closeEvent(e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--conn", default="tcp:127.0.0.1:5760")
    ap.add_argument("--baud", type=int, default=57600)
    args = ap.parse_args()
    if mavutil is None:
        sys.exit("pymavlink not installed")

    app = QtWidgets.QApplication(sys.argv)
    w = GCS(args.conn, args.baud)
    w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
