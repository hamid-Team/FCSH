#!/usr/bin/env python3
"""Modern GCS for the ArduCopter / Pixhawk 2.4.8 project -- PyQt5 + pyqtgraph + QtWebEngine.

A dark, instrumented ground station in the style of QGroundControl / ArduDeck:
  - a primary flight display (PFD) attitude horizon, custom-painted
  - compact gauges: battery, GPS, altitude, ground speed, throttle, RC
  - fast live plots (pyqtgraph): roll/pitch, battery, altitude
  - an OpenStreetMap view (QtWebEngine) with a live aircraft marker
  - a docked log and an action panel (ARM/DISARM, per-motor bars with an
    M4/front-left idle warning, and the project's bench tools)

Built on this project's own tested stack (pymavlink + the mavlink-router TCP
layer). Read-only by default; ARM/DISARM are separate and marked.

Run:
    python3 tools/gcs_modern.py                       # router tcp:127.0.0.1:5760
    python3 tools/gcs_modern.py --conn /dev/ttyUSB0 --baud 57600
"""

import argparse
import math
import os
import subprocess
import sys
import threading
import time

from PyQt5 import QtCore, QtGui, QtWidgets

try:
    from pymavlink import mavutil
except ImportError:
    mavutil = None

try:
    import pyqtgraph as pg

    HAVE_PG = True
except Exception:
    HAVE_PG = False

try:
    from PyQt5 import QtWebEngineWidgets

    HAVE_WEB = True
except Exception:
    HAVE_WEB = False

# Real calibrated flight instruments (QFlightInstruments, MIT). Vendored under tools/qfi.
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from qfi.qfi_ADI import qfi_ADI
    from qfi.qfi_ALT import qfi_ALT
    from qfi.qfi_HSI import qfi_HSI
    from qfi.qfi_VSI import qfi_VSI
    from qfi.qfi_TC import qfi_TC

    HAVE_QFI = True
except Exception:
    HAVE_QFI = False

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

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

ACCENT = "#00d1ff"
DARK = "#16191d"
PANEL = "#1e2228"
CARD = "#242a31"

QSS = """
QWidget { background: %(dark)s; color: #d8dee6; font-family: 'Segoe UI', 'DejaVu Sans', sans-serif; font-size: 13px; }
QGroupBox { border: 1px solid #2e353d; border-radius: 8px; margin-top: 10px; padding: 8px; background: %(card)s; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: %(accent)s; font-weight: 600; }
QLabel#gauge_val { color: #ffffff; font-size: 26px; font-weight: 700; }
QLabel#gauge_lbl { color: #8b98a8; font-size: 11px; letter-spacing: 1px; }
QPushButton { background: %(panel)s; border: 1px solid #333b44; border-radius: 6px; padding: 7px 14px; }
QPushButton:hover { border-color: %(accent)s; color: #ffffff; }
QPushButton#danger { background: #b8321f; border-color: #d9482f; color: #fff; font-weight: 700; }
QPushButton#danger:hover { background: #d9482f; }
QProgressBar { border: 1px solid #333b44; border-radius: 5px; background: %(panel)s; text-align: center; height: 16px; }
QProgressBar::chunk { background: %(accent)s; border-radius: 4px; }
QPlainTextEdit { background: #101317; border: 1px solid #2e353d; border-radius: 6px; }
QStatusBar { background: %(panel)s; }
""" % {"dark": DARK, "panel": PANEL, "card": CARD, "accent": ACCENT}


# ---------------------------------------------------------------- worker
class MavWorker(QtCore.QThread):
    updated = QtCore.pyqtSignal(dict)
    status = QtCore.pyqtSignal(str)
    params_ready = QtCore.pyqtSignal(dict)

    def __init__(self, conn, baud):
        super().__init__()
        self.conn = conn
        self.baud = baud
        self._run = True
        self.master = None
        self._fetch_req = False

    def stop(self):
        self._run = False

    def run(self):
        if mavutil is None:
            self.status.emit("pymavlink missing")
            return
        self.status.emit("connecting %s ..." % self.conn)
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
            "roll": 0.0,
            "pitch": 0.0,
            "yaw": 0.0,
            "volt": 0.0,
            "batt": 0,
            "fix": 0,
            "sats": 0,
            "thr": 0,
            "alt": 0.0,
            "gspd": 0.0,
                "climb": 0.0,
            "lat": 0.0,
            "lon": 0.0,
            "rc": [0] * 8,
            "sv": [1000] * 4,
        }
        last = 0.0
        while self._run:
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
                    snap["roll"] = math.degrees(msg.roll)
                    snap["pitch"] = math.degrees(msg.pitch)
                    snap["yaw"] = math.degrees(msg.yaw)
                elif t == "SYS_STATUS":
                    snap["volt"] = msg.voltage_battery / 1000.0
                    snap["batt"] = msg.battery_remaining
                elif t == "VFR_HUD":
                    snap["thr"] = msg.throttle
                    snap["alt"] = msg.alt
                    snap["gspd"] = msg.groundspeed
                    snap["climb"] = msg.climb
                elif t == "GPS_RAW_INT":
                    snap["fix"] = msg.fix_type
                    snap["sats"] = msg.satellites_visible
                elif t == "GLOBAL_POSITION_INT":
                    snap["lat"] = msg.lat / 1e7
                    snap["lon"] = msg.lon / 1e7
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
            if self._fetch_req:
                self._fetch_req = False
                self._do_param_fetch()
            now = time.time()
            if now - last >= 0.1:
                self.updated.emit(dict(snap))
                last = now
            time.sleep(0.004)
        try:
            self.master.close()
        except Exception:
            pass

    def _do_param_fetch(self):
        """Fetch every parameter inside the worker thread (single reader)."""
        try:
            self.master.mav.param_request_list_send(
                self.master.target_system, self.master.target_component
            )
        except Exception:
            return
        params, end = {}, time.time() + 12
        while time.time() < end:
            try:
                x = self.master.recv_match(type="PARAM_VALUE", blocking=False)
            except Exception:
                continue
            if x is None:
                time.sleep(0.002)
                continue
            params[x.param_id.strip("\x00")] = x.param_value
        self.params_ready.emit(params)

    def command(self, cmd, params):
        if self.master is None:
            return False
        try:
            self.master.mav.command_long_send(
                self.master.target_system, self.master.target_component, cmd, 0, *params
            )
            return True
        except Exception:
            return False

    def fetch_params(self):
        """Thread-safe: ask the worker thread to fetch and emit params_ready."""
        self._fetch_req = True

    def set_param(self, name, value):
        if self.master is None:
            return False
        try:
            self.master.mav.param_set_send(
                self.master.target_system,
                self.master.target_component,
                name.encode(),
                float(value),
                mavutil.mavlink.MAV_PARAM_TYPE_REAL32,
            )
            return True
        except Exception:
            return False

    def motor_test(self, motor, pct, seconds):
        """Bounded per-motor test via DO_MOTOR_TEST (the safe, dedicated command)."""
        if self.master is None:
            return False
        try:
            self.master.mav.command_long_send(
                self.master.target_system,
                self.master.target_component,
                mavutil.mavlink.MAV_CMD_DO_MOTOR_TEST,
                0,
                int(motor),
                0,
                int(pct),
                float(seconds),
                1,
                0,
                0,
            )
            return True
        except Exception:
            return False


# ---------------------------------------------------------------- PFD
class AttitudeIndicator(QtWidgets.QWidget):
    """Custom-painted attitude horizon (roll + pitch)."""

    def __init__(self):
        super().__init__()
        self.roll = 0.0
        self.pitch = 0.0
        self.setMinimumSize(220, 220)

    def set_attitude(self, roll, pitch):
        self.roll = roll
        self.pitch = pitch
        self.update()

    def paintEvent(self, ev):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        w, h = self.width(), self.height()
        r = min(w, h) / 2.0 - 6
        cx, cy = w / 2.0, h / 2.0
        p.translate(cx, cy)
        p.save()
        clip = QtGui.QPainterPath()
        clip.addEllipse(QtCore.QPointF(0, 0), r, r)
        p.setClipPath(clip)

        # sky / ground, rotated by roll, shifted by pitch (deg -> px)
        p.rotate(-self.roll)
        off = self.pitch * (r / 45.0)
        p.translate(0, off)
        sky = QtGui.QLinearGradient(0, -2 * r, 0, 0)
        sky.setColorAt(0, QtGui.QColor("#1f7fd6"))
        sky.setColorAt(1, QtGui.QColor("#4aa8e0"))
        p.fillRect(QtCore.QRectF(-2 * r, -2 * r, 4 * r, 2 * r), QtGui.QBrush(sky))
        ground = QtGui.QLinearGradient(0, 0, 0, 2 * r)
        ground.setColorAt(0, QtGui.QColor("#7a5230"))
        ground.setColorAt(1, QtGui.QColor("#5a3d24"))
        p.fillRect(QtCore.QRectF(-2 * r, 0, 4 * r, 2 * r), QtGui.QBrush(ground))
        p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 2))
        p.drawLine(QtCore.QPointF(-2 * r, 0), QtCore.QPointF(2 * r, 0))
        # pitch ladder
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 160), 1))
        for d in (-30, -20, -10, 10, 20, 30):
            y = -d * (r / 45.0)
            half = r * 0.55 if d % 20 == 0 else r * 0.35
            p.drawLine(QtCore.QPointF(-half, y), QtCore.QPointF(half, y))
        p.restore()

        # roll arc + fixed aircraft symbol
        p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 2))
        p.drawArc(QtCore.QRectF(-r, -r, 2 * r, 2 * r), 0, 180 * 16)
        p.setPen(QtGui.QPen(QtGui.QColor(ACCENT), 3))
        p.drawLine(QtCore.QPointF(-r * 0.42, 0), QtCore.QPointF(-r * 0.15, 0))
        p.drawLine(QtCore.QPointF(r * 0.15, 0), QtCore.QPointF(r * 0.42, 0))
        p.drawLine(QtCore.QPointF(0, -6), QtCore.QPointF(0, 6))
        p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 2))
        p.setBrush(QtCore.Qt.NoBrush)
        p.drawEllipse(QtCore.QPointF(0, 0), r, r)
        p.end()


# ---------------------------------------------------------------- gauges
class Gauge(QtWidgets.QGroupBox):
    def __init__(self, label, unit=""):
        super().__init__()
        self.unit = unit
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.val = QtWidgets.QLabel("--")
        self.val.setObjectName("gauge_val")
        self.val.setAlignment(QtCore.Qt.AlignCenter)
        self.lbl = QtWidgets.QLabel(label.upper())
        self.lbl.setObjectName("gauge_lbl")
        self.lbl.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(self.val)
        lay.addWidget(self.lbl)

    def set(self, text):
        self.val.setText(text)


# ---------------------------------------------------------------- main window
class ModernGCS(QtWidgets.QMainWindow):
    def __init__(self, conn, baud):
        super().__init__()
        self.setWindowTitle("Modern GCS -- ArduCopter / Pixhawk 2.4.8")
        self.resize(1360, 860)
        self.worker = MavWorker(conn, baud)
        self.worker.updated.connect(self.on_update)
        self.worker.status.connect(self.on_status)
        self.worker.params_ready.connect(self._on_params)
        self._h = {"t": [], "roll": [], "pitch": [], "volt": [], "alt": []}
        self._last_map = 0.0
        self._build()
        self.worker.start()

    def _build(self):
        cw = QtWidgets.QWidget()
        self.setCentralWidget(cw)
        root = QtWidgets.QHBoxLayout(cw)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(10)

        # ---- left column: real flight instruments (QFlightInstruments) or PFD fallback
        left = QtWidgets.QVBoxLayout()
        if HAVE_QFI:
            self.adi = qfi_ADI(self)
            self.alt = qfi_ALT(self)
            self.hsi = qfi_HSI(self)
            self.vsi = qfi_VSI(self)
            self.tc = qfi_TC(self)
            ins = QtWidgets.QGridLayout()
            ins.addWidget(self.adi, 0, 0, 2, 2)
            ins.addWidget(self.alt, 0, 2)
            ins.addWidget(self.vsi, 1, 2)
            ins.addWidget(self.hsi, 0, 3, 2, 1)
            ins.addWidget(self.tc, 0, 4, 2, 1)
            for w in (self.adi, self.alt, self.hsi, self.vsi, self.tc):
                w.setMinimumSize(150, 150)
            left.addLayout(ins, 3)
        else:
            self.pfd = AttitudeIndicator()
            left.addWidget(self.pfd, 3)
        gg = QtWidgets.QGridLayout()
        self.g_batt = Gauge("battery")
        self.g_gps = Gauge("gps")
        self.g_alt = Gauge("altitude")
        self.g_spd = Gauge("gnd speed")
        self.g_thr = Gauge("throttle")
        self.g_rc = Gauge("rc ch1-4")
        gg.addWidget(self.g_batt, 0, 0)
        gg.addWidget(self.g_gps, 0, 1)
        gg.addWidget(self.g_alt, 1, 0)
        gg.addWidget(self.g_spd, 1, 1)
        gg.addWidget(self.g_thr, 2, 0)
        gg.addWidget(self.g_rc, 2, 1)
        left.addLayout(gg, 2)
        root.addLayout(left, 3)

        # ---- center: plots + motor bars
        center = QtWidgets.QVBoxLayout()
        self.p_att = pg.PlotWidget(title="Roll / Pitch (deg)") if HAVE_PG else None
        if self.p_att:
            self.p_att.setBackground("#101317")
            self.p_att.addLegend(offset=(5, 5))
            self.c_roll = self.p_att.plot(pen=pg.mkPen("#ff5c5c", width=2), name="roll")
            self.c_pitch = self.p_att.plot(pen=pg.mkPen(ACCENT, width=2), name="pitch")
            center.addWidget(self.p_att, 2)
        self.p_bat = pg.PlotWidget(title="Battery (V)") if HAVE_PG else None
        if self.p_bat:
            self.p_bat.setBackground("#101317")
            self.c_bat = self.p_bat.plot(pen=pg.mkPen("#ffd24a", width=2))
            center.addWidget(self.p_bat, 1)
        self.p_alt = pg.PlotWidget(title="Altitude (m)") if HAVE_PG else None
        if self.p_alt:
            self.p_alt.setBackground("#101317")
            self.c_alt = self.p_alt.plot(pen=pg.mkPen("#5cff8f", width=2))
            center.addWidget(self.p_alt, 1)

        # motor bars
        mbox = QtWidgets.QGroupBox("Motors  (idle ~1100 .. max ~1900)   M4 = front-left")
        ml = QtWidgets.QGridLayout(mbox)
        self.bars = []
        for i, nm in enumerate(["M1 FR", "M2 RR", "M3 RL", "M4 FL"]):
            ml.addWidget(QtWidgets.QLabel(nm), i, 0)
            b = QtWidgets.QProgressBar()
            b.setRange(1000, 2000)
            b.setValue(1000)
            ml.addWidget(b, i, 1)
            self.bars.append(b)
        center.addWidget(mbox, 1)
        root.addLayout(center, 4)

        # ---- right column: map
        right = QtWidgets.QVBoxLayout()
        if HAVE_WEB:
            self.map = QtWebEngineWidgets.QWebEngineView()
            self.map.setHtml(self._map_html(0, 0))
            right.addWidget(self.map, 1)
        else:
            self.map = None
            right.addWidget(QtWidgets.QLabel("map unavailable"))
        root.addLayout(right, 4)

        # ---- status bar: armed / mode / link
        sb = self.statusBar()
        self.arm_lbl = QtWidgets.QLabel("DISARMED")
        self._style_arm(False)
        self.mode_lbl = QtWidgets.QLabel("mode: -")
        self.link_lbl = QtWidgets.QLabel("connecting...")
        sb.addWidget(self.link_lbl)
        sb.addPermanentWidget(self.mode_lbl)
        sb.addPermanentWidget(self.arm_lbl)

        # ---- bottom dock: log + actions
        dock = QtWidgets.QDockWidget("Console", self)
        dw = QtWidgets.QWidget()
        dl = QtWidgets.QHBoxLayout(dw)
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(800)
        dl.addWidget(self.log, 3)
        act = QtWidgets.QVBoxLayout()
        for txt, slot, danger in (
            ("Parameters...", self.open_params, False),
            ("Hardware check", lambda: self.run_tool("check_hardware.py"), False),
            ("ARM", self.arm, True),
            ("DISARM", self.disarm, True),
        ):
            b = QtWidgets.QPushButton(txt)
            if danger:
                b.setObjectName("danger")
            b.clicked.connect(slot)
            act.addWidget(b)

        # safe, bounded per-motor test (DO_MOTOR_TEST) -- the proper way to spin a
        # motor on the bench, NOT free throttle while disarmed
        mt = QtWidgets.QGroupBox("Motor test (props OFF)")
        mg = QtWidgets.QGridLayout(mt)
        self.mt_motor = QtWidgets.QComboBox()
        for i, nm in enumerate(["1 FR", "2 RL", "3 FL", "4 RR"]):
            self.mt_motor.addItem(nm, i + 1)
        self.mt_pct = QtWidgets.QSpinBox()
        self.mt_pct.setRange(5, 90)
        self.mt_pct.setValue(25)
        self.mt_sec = QtWidgets.QSpinBox()
        self.mt_sec.setRange(1, 20)
        self.mt_sec.setValue(3)
        mg.addWidget(QtWidgets.QLabel("motor"), 0, 0)
        mg.addWidget(self.mt_motor, 0, 1)
        mg.addWidget(QtWidgets.QLabel("%"), 1, 0)
        mg.addWidget(self.mt_pct, 1, 1)
        mg.addWidget(QtWidgets.QLabel("sec"), 2, 0)
        mg.addWidget(self.mt_sec, 2, 1)
        tb = QtWidgets.QPushButton("TEST")
        tb.clicked.connect(self.motor_test)
        mg.addWidget(tb, 3, 0, 1, 2)
        act.addWidget(mt)
        act.addStretch(1)
        dl.addLayout(act, 1)
        dock.setWidget(dw)
        self.addDockWidget(QtCore.Qt.BottomDockWidgetArea, dock)
        dock.setMinimumHeight(170)

    def _style_arm(self, armed):
        self.arm_lbl.setText("ARMED" if armed else "DISARMED")
        self.arm_lbl.setStyleSheet(
            "color:#fff;font-weight:700;padding:2px 12px;border-radius:4px;background:%s;"
            % ("#c0392b" if armed else "#3a424c")
        )

    # ---- map html
    def _map_html(self, lat, lon):
        if lat == 0 and lon == 0:
            center = [0, 0]
            zoom = 2
            marker = ""
        else:
            center = [lat, lon]
            zoom = 17
            marker = "L.marker([%f,%f]).addTo(map);" % (lat, lon)
        return """
<!DOCTYPE html><html><head>
<meta charset="utf-8"/>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>html,body,#m{height:100%%;margin:0;background:%s;}</style></head>
<body><div id="m"></div><script>
var map=L.map('m').setView([%f,%f],%d);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,
 attribution:'&copy; OpenStreetMap'}).addTo(map);
%s
</script></body></html>""" % (DARK, center[0], center[1], zoom, marker)

    # ---- slots
    def out(self, s):
        self.log.appendPlainText(time.strftime("%H:%M:%S  ") + s)

    def on_status(self, s):
        self.link_lbl.setText(s)
        self.out(s)

    def on_update(self, s):
        if HAVE_QFI:
            self.adi.setRoll(s["roll"])
            self.adi.setPitch(s["pitch"])
            self.hsi.setHeading((s["yaw"] % 360.0))
            self.alt.setAltitude(s["alt"])
            self.alt.setPressure(1013.25)
            self.vsi.setClimbRate(
                0.0
            )  # VSI needs vertical speed; VFR_HUD has climb not tracked here
            self.tc.setTurnRate(0.0); self.tc.setSlipSkid(0.0)
        else:
            self.pfd.set_attitude(s["roll"], s["pitch"])
        self.g_batt.set("%.2f V\n%d%%" % (s["volt"], s["batt"]) if s["volt"] else "--")
        self.g_gps.set("fix %d\n%d sats" % (s["fix"], s["sats"]))
        self.g_alt.set("%.1f m" % s["alt"])
        self.g_spd.set("%.1f m/s" % s["gspd"])
        self.g_thr.set("%d%%" % s["thr"])
        self.g_rc.set("%d/%d/%d/%d" % tuple(s["rc"][:4]))
        for i, v in enumerate(s["sv"]):
            self.bars[i].setValue(v)
        warn = s["sv"][3] <= 1130 and max(s["sv"][:3]) >= 1250
        self.bars[3].setStyleSheet("QProgressBar::chunk{background:#c0392b;}" if warn else "")
        if warn and not getattr(self, "_warned", False):
            self.out("WARNING: M4 (front-left) idle while others command high")
        self._warned = warn
        self._style_arm(s["armed"])
        self.mode_lbl.setText("mode: %s" % s["mode"])

        # plots
        h = self._h
        h["t"].append(time.time())
        for k, key in (("roll", "roll"), ("pitch", "pitch"), ("volt", "volt"), ("alt", "alt")):
            h[k].append(s[key])
        for k in h:
            if len(h[k]) > 300:
                del h[k][: len(h[k]) - 300]
        if HAVE_PG and len(h["t"]) > 1:
            xs = [t - h["t"][0] for t in h["t"]]
            self.c_roll.setData(xs, h["roll"])
            self.c_pitch.setData(xs, h["pitch"])
            self.c_bat.setData(xs, h["volt"])
            self.c_alt.setData(xs, h["alt"])

        # map: refresh ~1 Hz when a fix exists
        if self.map is not None and s["fix"] >= 3 and s["lat"] != 0:
            now = time.time()
            if now - self._last_map >= 1.0:
                self.map.page().runJavaScript(
                    "if(window.map){map.setView([%f,%f]);if(window.veh){map.removeLayer(veh);}"
                    "window.veh=L.circleMarker([%f,%f],{radius:7,color:'%s',fillOpacity:0.9}).addTo(map);}"
                    % (s["lat"], s["lon"], s["lat"], s["lon"], ACCENT)
                )
                self._last_map = now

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
            self.out("failed: %s" % e)
            return

        def drain():
            for line in p.stdout:
                self.out(line.rstrip())
            self.out("%s finished" % name)

        threading.Thread(target=drain, daemon=True).start()

    def arm(self):
        ok = self.worker.command(
            mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, (1, 0, 0, 0, 0, 0, 0)
        )
        self.out("ARM sent" if ok else "ARM: not connected")

    def disarm(self):
        ok = self.worker.command(
            mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, (0, 0, 0, 0, 0, 0, 0)
        )
        self.out("DISARM sent" if ok else "DISARM: not connected")

    def open_params(self):
        self.out("fetching parameters (may take ~10 s) ...")
        self.worker.fetch_params()

    def _on_params(self, params):
        if not params:
            self.out("no parameters (not connected?)")
            return
        self.out("%d parameters loaded" % len(params))
        ParamWindow(params, self.worker, self).exec_()

    def motor_test(self):
        motor = self.mt_motor.currentData()
        pct = self.mt_pct.value()
        sec = self.mt_sec.value()
        ok = self.worker.motor_test(motor, pct, sec)
        self.out(
            "motor test M%d %d%% %ds sent" % (motor, pct, sec)
            if ok
            else "motor test: not connected"
        )
        self.out("  (props OFF; bounded DO_MOTOR_TEST -- refuses if safety switch not solid)")

    def closeEvent(self, e):
        self.worker.stop()
        self.worker.wait(2000)
        super().closeEvent(e)


class ParamWindow(QtWidgets.QDialog):
    """Searchable full parameter list with edit-with-confirm."""

    def __init__(self, params, worker, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Parameters (%d)  --  double-click a row to edit" % len(params))
        self.resize(560, 720)
        self.worker = worker
        self.params = dict(params)
        lay = QtWidgets.QVBoxLayout(self)

        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("filter by name (e.g. SERVO, MOT_, SERIAL4, BATT) ...")
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)

        self.table = QtWidgets.QTableWidget(len(params), 2)
        self.table.setHorizontalHeaderLabels(["Parameter", "Value"])
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._edit)
        for i, (k, v) in enumerate(sorted(params.items())):
            self.table.setItem(i, 0, QtWidgets.QTableWidgetItem(k))
            self.table.setItem(i, 1, QtWidgets.QTableWidgetItem("%g" % v))
        lay.addWidget(self.table)
        self.note = QtWidgets.QLabel(
            "Edits are written to the aircraft immediately and usually need a reboot "
            "to take effect. Double-click a value to change it."
        )
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.accept)
        lay.addWidget(close)

    def _filter(self, text):
        t = text.upper()
        for row in range(self.table.rowCount()):
            name = self.table.item(row, 0).text().upper()
            self.table.setRowHidden(row, t not in name)

    def _edit(self, row, col):
        if col != 1:
            return
        name = self.table.item(row, 0).text()
        cur = self.table.item(row, 1).text()
        txt, ok = QtWidgets.QInputDialog.getText(
            self, "Edit %s" % name, "New value for %s (current %s):" % (name, cur), text=cur
        )
        if not ok:
            return
        try:
            val = float(txt)
        except ValueError:
            QtWidgets.QMessageBox.warning(self, "Invalid", "Not a number: %r" % txt)
            return
        if self.worker.set_param(name, val):
            self.table.setItem(row, 1, QtWidgets.QTableWidgetItem("%g" % val))
            QtWidgets.QMessageBox.information(
                self,
                "Sent",
                "%s = %g written.\nReboot the aircraft for it to take effect." % (name, val),
            )
        else:
            QtWidgets.QMessageBox.warning(self, "Failed", "Could not write %s" % name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--conn", default="tcp:127.0.0.1:5760")
    ap.add_argument("--baud", type=int, default=57600)
    args = ap.parse_args()
    if mavutil is None:
        sys.exit("pymavlink not installed")

    # QtWebEngine needs this before QApplication for some sandboxed setups
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox")

    app = QtWidgets.QApplication(sys.argv)
    app.setStyleSheet(QSS)
    w = ModernGCS(args.conn, args.baud)
    w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
