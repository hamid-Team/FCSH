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
import csv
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

VISION_DEFAULT_URL = "http://10.0.0.161:8080/"
# The detector reads the HIGH stream from the same process; the link keeps the
# LOW one at "/". Measured on one frame, same model: the person scored 0.356 on
# LOW and 0.635 on HIGH, so the detector earns its pixels and the radio does not
# pay for them.
VISION_HIGH_PATH = "high"

try:
    import cv2
    import numpy as np

    HAVE_CV = True

    # `import cv2` sets QT_QPA_PLATFORM_PLUGIN_PATH and QT_QPA_FONTDIR to its own
    # bundled Qt, and the FIRST of those overrides the platform-plugin search
    # completely -- QT_PLUGIN_PATH does not help against it. The bundled plugin
    # then fails to load ("xcb ... even though it was found") and Qt aborts
    # before any window exists. Both variables are put back to what they were
    # before cv2 touched them, so Qt loads the plugins that belong to PyQt5.
    os.environ.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)
    os.environ.pop("QT_QPA_FONTDIR", None)
except Exception:
    HAVE_CV = False

try:
    from gcs_deepdive import DeepDiveTab

    HAVE_DEEPDIVE = True
except Exception:
    HAVE_DEEPDIVE = False

try:
    from gcs_lte_control import LteControlTab

    HAVE_LTE_CTRL = True
except Exception:
    HAVE_LTE_CTRL = False

try:
    from gcs_lte_flight import LteFlightTab

    HAVE_LTE_FLIGHT = True
except Exception:
    HAVE_LTE_FLIGHT = False

try:
    import pygame

    HAVE_JOY = True
except Exception:
    HAVE_JOY = False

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
QLabel#gauge_val { color: #ffffff; font-size: 18px; font-weight: 700; }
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
    text_msg = QtCore.pyqtSignal(int, str)  # (severity, text)
    mission_ready = QtCore.pyqtSignal(list)  # list of dict items
    mission_done = QtCore.pyqtSignal(str)  # result text
    # Per-second aggregates for the deep-dive tab: measured, not simulated.
    telemetry = QtCore.pyqtSignal(dict)
    # The live pymavlink connection, handed to panels that need to send.
    linked = QtCore.pyqtSignal(object)
    # lat/lon/alt for panels that need a position, at the update rate.
    position = QtCore.pyqtSignal(dict)
    # GPS fix type from GPS_RAW_INT (0-3+), kept separate from the position.
    deepdive_fix = QtCore.pyqtSignal(int)
    # Text produced off the GUI thread (e.g. a tool's stdout) must cross a
    # signal, not call self.out() directly: appending to a QPlainTextEdit from
    # a QThread raises "Cannot queue arguments of type 'QTextBlock'" and can
    # segfault, which is exactly what happened when a tool finished.
    log_line = QtCore.pyqtSignal(str)

    def __init__(self, conn, baud):
        super().__init__()
        self.conn = conn
        self.baud = baud
        self._run = True
        self._dl_req = False
        self._ul_req = None  # list of item dicts to upload
        self.master = None
        self._fetch_req = False
        self.batt_cells = 0   # set from BATT_CELLS on a parameter download
        # message accounting: type -> count, reset each emission window
        self._mcount = {}
        self._bytes = 0
        self._bad = 0
        self._t0 = None
        self._tlast = 0.0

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
        self.linked.emit(self.master)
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
            "health": 0,
            "present": 0,
            "rng": 0.0,
            "press": 0.0,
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
                    snap["health"] = msg.onboard_control_sensors_health
                    snap["present"] = msg.onboard_control_sensors_present
                    snap["accerr"] = getattr(msg, "errors_comm", 0)
                elif t == "STATUSTEXT":
                    try:
                        txt = (
                            msg.text
                            if isinstance(msg.text, str)
                            else msg.text.decode("utf-8", "replace")
                        )
                    except Exception:
                        txt = str(msg.text)
                    self.text_msg.emit(int(getattr(msg, "severity", 6)), txt.strip())
                elif t == "VFR_HUD":
                    snap["thr"] = msg.throttle
                    snap["alt"] = msg.alt
                    snap["gspd"] = msg.groundspeed
                    snap["climb"] = msg.climb
                elif t == "GPS_RAW_INT":
                    snap["fix"] = msg.fix_type
                    snap["sats"] = msg.satellites_visible
                    # The fix type comes from this message, not from the
                    # position message, so it is handed over separately.
                    if self.deepdive_fix is not None:
                        self.deepdive_fix.emit(int(msg.fix_type))
                elif t == "RANGEFINDER":
                    snap["rng"] = msg.distance
                elif t == "SCALED_PRESSURE":
                    snap["press"] = msg.press_abs
                elif t == "GLOBAL_POSITION_INT":
                    snap["lat"] = msg.lat / 1e7
                    snap["lon"] = msg.lon / 1e7
                    self.position.emit(
                        {
                            "lat": snap["lat"],
                            "lon": snap["lon"],
                            "alt": msg.alt / 1000.0,
                            "fix": snap.get("fix", 0),
                        }
                    )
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
            if self._dl_req:
                self._dl_req = False
                self._do_mission_download()
            if self._ul_req is not None:
                items = self._ul_req
                self._ul_req = None
                self._do_mission_upload(items)
            # Account for what actually arrived, per type, for the deep-dive tab.
            if msg is not None:
                t = msg.get_type()
                self._mcount[t] = self._mcount.get(t, 0) + 1
                try:
                    self._bytes += len(msg.get_msgbuf())
                except Exception:
                    pass
            now = time.time()
            if self._t0 is None:
                self._t0 = now
            if now - last >= 0.1:
                snap["t_last"] = now       # the GUI's staleness clock
                self.updated.emit(dict(snap))
                last = now
            if now - self._tlast >= 1.0:
                span = now - self._t0
                if span > 0:
                    agg = {
                        "rates": {k: v / span for k, v in self._mcount.items()},
                        "bps": self._bytes * 8.0 / span,
                        "types": len(self._mcount),
                        "total": sum(self._mcount.values()),
                        "conn": self.conn,
                        "sysid": getattr(self.master, "target_system", None),
                        "link": getattr(self.master, "address", str(self.conn)),
                    }
                    self.telemetry.emit(agg)
                self._mcount = {}
                self._bytes = 0
                self._t0 = now
                self._tlast = now
            time.sleep(0.004)
        try:
            self.master.close()
        except Exception:
            pass

    def _do_param_fetch(self):
        """Fetch every parameter inside the worker thread (single reader).

        The first version waited a fixed 12 s, which is too short for this
        aircraft: a full list is 600-680 parameters, and over a 50 ms cellular
        link 12 s delivers only a few hundred. A truncated list is not merely
        incomplete -- filtering it looks like a failed read. The loop now ends
        when the flight controller's own `param_count` has been reached, with a
        generous ceiling and a stall detector so a lost stream cannot hang it.
        """
        if self.master is None:
            # No link yet. Emit an empty set so the caller is told, instead of
            # returning silently and leaving the table showing "0 parameters"
            # as if the aircraft had none.
            self.params_ready.emit({})
            return
        try:
            self.master.mav.param_request_list_send(
                self.master.target_system, self.master.target_component
            )
        except Exception:
            self.params_ready.emit({})
            return
        params = {}
        expected = None
        deadline = time.time() + 120      # hard ceiling
        stall_after = 8.0                 # give up if nothing arrives for this long
        last_msg = time.time()
        while time.time() < deadline:
            try:
                x = self.master.recv_match(type="PARAM_VALUE", blocking=False)
            except Exception:
                continue
            if x is None:
                if time.time() - last_msg > stall_after:
                    break
                time.sleep(0.002)
                continue
            last_msg = time.time()
            params[x.param_id.strip("\x00")] = x.param_value
            if getattr(x, "param_count", 0):
                expected = x.param_count
            # Complete when the aircraft's own count is reached; the +2 allows
            # for a re-sent value and avoids waiting on a lost final frame.
            if expected and len(params) >= expected:
                break
        self.params_ready.emit(params)

    # ---- mission protocol (download / upload), run inside the worker thread
    def request_mission(self):
        self._dl_req = True

    def upload_mission(self, items):
        self._ul_req = items

    def _recv(self, types, sec):
        end = time.time() + sec
        while time.time() < end:
            try:
                x = self.master.recv_match(type=types, blocking=False)
            except Exception:
                continue
            if x is None:
                time.sleep(0.002)
                continue
            return x
        return None

    def _do_mission_download(self):
        MV = mavutil.mavlink
        try:
            self.master.mav.mission_request_list_send(
                self.master.target_system, self.master.target_component, 0
            )
        except Exception as e:
            self.mission_done.emit("mission download failed: %s" % e)
            return
        cnt = self._recv("MISSION_COUNT", 4)
        if cnt is None:
            self.mission_done.emit("mission download: no MISSION_COUNT (check link)")
            return
        n = cnt.count
        items = []
        for seq in range(n):
            try:
                self.master.mav.mission_request_int_send(
                    self.master.target_system, self.master.target_component, seq
                )
            except Exception:
                pass
            it = self._recv("MISSION_ITEM_INT", 3)
            if it is None:
                self.mission_done.emit("mission download: timed out at item %d" % seq)
                return
            items.append(
                {
                    "seq": it.seq,
                    "frame": it.frame,
                    "cmd": it.command,
                    "lat": it.x / 1e7,
                    "lon": it.y / 1e7,
                    "alt": it.z,
                    "current": it.current,
                }
            )
        try:
            self.master.mav.mission_ack_send(
                self.master.target_system, self.master.target_component, 0
            )
        except Exception:
            pass
        self.mission_ready.emit(items)
        self.mission_done.emit("download: %d item(s)" % len(items))

    def _do_mission_upload(self, items):
        if self.master is None:
            self.mission_done.emit("not connected")
            return
        n = len(items)
        try:
            self.master.mav.mission_count_send(
                self.master.target_system, self.master.target_component, n
            )
        except Exception as e:
            self.mission_done.emit("upload failed: %s" % e)
            return
        sent = 0
        end = time.time() + max(8, n * 2)
        while sent < n and time.time() < end:
            req = self._recv("MISSION_REQUEST_INT", 3) or self._recv("MISSION_REQUEST", 1)
            if req is None:
                self.mission_done.emit("upload: no request from FC at item %d" % sent)
                return
            it = items[req.seq]
            try:
                self.master.mav.mission_item_int_send(
                    self.master.target_system,
                    self.master.target_component,
                    it["seq"],
                    it.get("frame", 6),
                    it.get("cmd", 16),
                    0,
                    0,
                    int(round(it["lat"] * 1e7)),
                    int(round(it["lon"] * 1e7)),
                    float(it["alt"]),
                    1,
                )
            except Exception as e:
                self.mission_done.emit("upload item %d failed: %s" % (req.seq, e))
                return
            sent += 1
        ack = self._recv("MISSION_ACK", 4)
        if ack is not None and getattr(ack, "type", 0) == 0:
            self.mission_done.emit("upload: %d item(s) accepted" % n)
        else:
            self.mission_done.emit("upload: sent %d, ack=%s" % (n, getattr(ack, "type", "none")))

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

    def set_mode(self, mode_num):
        """Request a flight mode via MAV_CMD_DO_SET_MODE (custom mode)."""
        if self.master is None:
            return False
        try:
            # ArduCopter: MAV_MODE_FLAG_CUSTOM_MODE_ENABLED (1) | MAV_MODE_FLAG_SAFETY_ARMED-aware base
            self.master.mav.command_long_send(
                self.master.target_system,
                self.master.target_component,
                mavutil.mavlink.MAV_CMD_DO_SET_MODE,
                0,
                1,
                int(mode_num),
                0,
                0,
                0,
                0,
                0,
            )
            return True
        except Exception:
            return False

    def takeoff(self, alt_m):
        if self.master is None:
            return False
        try:
            self.master.mav.command_long_send(
                self.master.target_system,
                self.master.target_component,
                mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                float(alt_m),
            )
            return True
        except Exception:
            return False

    def land(self):
        return self.command(mavutil.mavlink.MAV_CMD_NAV_LAND, (0, 0, 0, 0, 0, 0, 0))

    def send_body_velocity(self, vx, vy, vz, yaw_rate=0.0):
        """GUIDED body-frame velocity setpoint (m/s). Only meaningful while armed+guided."""
        if self.master is None:
            return False
        try:
            self.master.mav.set_position_target_local_ned_send(
                0,
                self.master.target_system,
                self.master.target_component,
                mavutil.mavlink.MAV_FRAME_BODY_NED,
                0b0000111111000111,  # use vel + yaw-rate only
                0,
                0,
                0,
                vx,
                vy,
                vz,
                0,
                0,
                0,
                0,
                yaw_rate,
            )
            return True
        except Exception:
            return False


# ---------------------------------------------------------------- camera
class VideoThread(QtCore.QThread):
    """Owns the OpenCV capture loop; emits QImage frames (Qt-safe pattern)."""

    frame = QtCore.pyqtSignal(QtGui.QImage)

    def __init__(self, index=0):
        super().__init__()
        self.index = index
        self._run = True

    def stop(self):
        self._run = False

    def run(self):
        if not HAVE_CV:
            return
        cap = cv2.VideoCapture(self.index)
        if not cap.isOpened():
            return
        while self._run:
            ok, img = cap.read()
            if not ok:
                time.sleep(0.05)
                continue
            img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            h, w, ch = img.shape
            qimg = QtGui.QImage(img.data, w, h, ch * w, QtGui.QImage.Format_RGB888).copy()
            self.frame.emit(qimg)
            time.sleep(0.03)
        cap.release()


# ---------------------------------------------------------------- vision
# ------------------------------------------------------- onnx detector path
# The COCO class names, in index order, so a box drawn from raw ONNX output
# carries the same label the PyTorch path would give it.
COCO_NAMES = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck",
    "boat", "traffic light", "fire hydrant", "stop sign", "parking meter", "bench",
    "bird", "cat", "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra",
    "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove",
    "skateboard", "surfboard", "tennis racket", "bottle", "wine glass", "cup",
    "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
    "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier",
    "toothbrush",
]


def _letterbox(img, size):
    """YOLO's own pre-processing: aspect preserved, grey pad, BGR->RGB, /255."""
    h, w = img.shape[:2]
    r = min(size / h, size / w)
    nh, nw = int(round(h * r)), int(round(w * r))
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((size, size, 3), 114, np.uint8)
    top, left = (size - nh) // 2, (size - nw) // 2
    canvas[top : top + nh, left : left + nw] = resized
    rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)
    return (rgb.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]


def _draw(frame, boxes, labels, confs):
    """Draw the same way Ultralytics would, so the two paths look alike."""
    out = frame.copy()
    for (x1, y1, x2, y2, conf, cls), name in zip(boxes, labels):
        x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 200, 0), 2)
        text = f"{name} {conf:.2f}"
        cv2.putText(
            out, text, (x1, max(0, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 200, 0), 1
        )
    return out


class DetectionWorker(QtCore.QThread):
    """Object detection off the GUI thread, fed by the Pi's camera.

    Why this is on the ground station and not the Pi: one 3x3 convolution layer
    measured on the Zero 2W (2026-12-31) takes 2.9 s, which puts a whole
    yolov8n frame near two minutes. Here it is a measured 16.6 s/frame.

    WHY FRAMES ARE DROPPED, NOT QUEUED
    The detector is ~65x slower than the 4 fps stream. A queue would grow
    without bound and the view would drift minutes behind reality -- showing a
    person where they were, not where they are. So the worker always takes the
    newest frame and discards the rest, and the UI says how many were skipped
    rather than pretending they were seen.

    The detector sends no command to any vehicle. It draws boxes and counts.
    """

    annotated = QtCore.pyqtSignal(QtGui.QImage, int, float, object)   # frame, n, ms, (labels, confs)
    failed = QtCore.pyqtSignal(str)

    def __init__(self, source, model="models/yolov8n.pt", imgsz=320, conf=0.35):
        super().__init__()
        self.source = source          # ("mjpeg", url) or ("udp", port)
        self.model_path = model
        self.imgsz = imgsz
        self.conf = conf
        self._run = True
        self._latest = None
        self._lock = threading.Lock()
        self.skipped = 0
        self.seen = 0

    def stop(self):
        self._run = False

    def submit(self, jpeg_bytes):
        """Hand over a frame without blocking; replaces any waiting one."""
        with self._lock:
            if self._latest is not None:
                self.skipped += 1
            self._latest = jpeg_bytes

    def run(self):
        try:
            import numpy as np
            from ultralytics import YOLO
        except ImportError as e:
            self.failed.emit(
                f"detection unavailable: {e}. Install with "
                ".venv/bin/pip install ultralytics"
            )
            return
        # Prefer the ONNX engine when its weights exist. Measured on one real
        # photograph, same weights and imgsz: PyTorch 14,106 ms against ONNX
        # Runtime 228 ms for the convolution stack -- 62x. The model did not get
        # better; the runtime stopped being the bottleneck. Ultralytics still
        # does non-maximum suppression in Python either way, so the end-to-end
        # gain is smaller than 62x and is measured separately.
        onnx_path = self.model_path.rsplit(".", 1)[0] + ".onnx"
        use_onnx = os.path.exists(onnx_path)
        try:
            if use_onnx:
                import onnxruntime as ort
                import torch as _torch  # noqa: F401 - used by the NMS call below
                import numpy as _np  # noqa: F401

                model = ort.InferenceSession(
                    onnx_path, providers=["CPUExecutionProvider"]
                )
                self.engine = "onnx"
            else:
                model = YOLO(self.model_path)
                self.engine = "pytorch"
        except Exception as e:                      # noqa: BLE001 - report, never crash the GCS
            self.failed.emit(f"could not load {self.model_path}: {e}")
            return

        while self._run:
            with self._lock:
                jpeg, self._latest = self._latest, None
            if jpeg is None:
                time.sleep(0.02)
                continue
            frame = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                continue
            t0 = time.monotonic()
            try:
                if self.engine == "onnx":
                    # ONNX Runtime returns raw (1, 84, 8400) tensors; NMS is
                    # still done here, by Ultralytics' own code, so the boxes
                    # are produced by the same post-processing as the PT path.
                    import torch
                    from ultralytics.utils.nms import non_max_suppression

                    x = _letterbox(frame, self.imgsz)
                    raw = model.run(None, {model.get_inputs()[0].name: x})[0]
                    pred = non_max_suppression(
                        torch.from_numpy(raw),
                        self.conf,
                        0.45,
                        max_det=100,
                    )[0]
                    boxes_out = pred.cpu().numpy() if pred is not None and len(pred) else []
                    labels = [COCO_NAMES[int(b[5])] for b in boxes_out]
                    confs = [float(b[4]) for b in boxes_out]
                    n = len(boxes_out)
                    drawn = _draw(frame, boxes_out, labels, confs)
                else:
                    result = model.predict(
                        frame, conf=self.conf, imgsz=self.imgsz, verbose=False
                    )[0]
                    drawn = result.plot()
                    boxes = result.boxes
                    n = len(boxes) if boxes is not None else 0
                    labels = [result.names[int(c)] for c in boxes.cls] if n else []
                    confs = [float(v) for v in boxes.conf] if n else []
            except Exception as e:                  # noqa: BLE001
                self.failed.emit(f"inference failed: {e}")
                return
            ms = (time.monotonic() - t0) * 1000.0
            self.seen += 1
            rgb = cv2.cvtColor(drawn, cv2.COLOR_BGR2RGB)
            h, w, ch = rgb.shape
            qimg = QtGui.QImage(
                rgb.data, w, h, ch * w, QtGui.QImage.Format_RGB888
            ).copy()
            self.annotated.emit(qimg, n, ms, (labels, confs))


class MjpegReader(QtCore.QThread):
    """Pull JPEGs from an MJPEG HTTP stream by SOI/EOI markers."""

    jpeg = QtCore.pyqtSignal(bytes)
    failed = QtCore.pyqtSignal(str)

    def __init__(self, url):
        super().__init__()
        self.url = url
        self._run = True

    def stop(self):
        self._run = False

    def run(self):
        import urllib.request

        try:
            resp = urllib.request.urlopen(self.url, timeout=10)
        except Exception as e:                      # noqa: BLE001
            self.failed.emit(f"camera {self.url} not reachable: {e}")
            return
        buf = b""
        while self._run:
            try:
                chunk = resp.read(65536)
            except Exception:                       # noqa: BLE001
                break
            if not chunk:
                break
            buf += chunk
            while True:
                start = buf.find(b"\xff\xd8")
                if start < 0:
                    buf = buf[-1:]
                    break
                end = buf.find(b"\xff\xd9", start)
                if end < 0:
                    buf = buf[start:]
                    break
                self.jpeg.emit(buf[start : end + 2])
                buf = buf[end + 2 :]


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
        self.val.setMinimumHeight(38)
        self.setFixedHeight(84)
        self.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Fixed)

    def mark_stale(self, age_seconds):
        """Show that the number is historic, not current.

        A frozen value presented as live is the most dangerous GUI defect: a
        pilot reads 101 m and 13 sats from a link that died ten seconds ago.
        The value is kept (it is the last known state) but struck through and
        suffixed with its age, so it cannot be mistaken for present tense.
        """
        txt = self.val.text()
        if not txt.endswith(")") and "stale" not in txt:
            self._live_text = txt
        base = getattr(self, "_live_text", txt)
        self.val.setText(f"{base}  (stale {age_seconds:.0f}s)")
        self.val.setStyleSheet("color:#c0392b;")

    def mark_live(self):
        """Restore the normal colour after an update."""
        if getattr(self, "_live_text", None):
            self.val.setText(self._live_text)
        self.val.setStyleSheet("")

    def set(self, text):
        self.val.setText(text)


# ---------------------------------------------------------------- main window
class ModernGCS(QtWidgets.QMainWindow):
    def __init__(self, conn, baud):
        super().__init__()
        self.setWindowTitle("Modern GCS -- ArduCopter / Pixhawk 2.4.8")
        # fit to the screen so nothing is cut off
        try:
            scr = QtWidgets.QApplication.primaryScreen().availableGeometry()
            w = min(1600, scr.width() - 40)
            h = min(1000, scr.height() - 60)
            self.resize(w, h)
        except Exception:
            self.resize(1280, 820)
        self.worker = MavWorker(conn, baud)
        self.worker.updated.connect(self.on_update)
        self.worker.status.connect(self.on_status)
        self.worker.params_ready.connect(self._on_params)
        self.worker.text_msg.connect(self.on_text)
        self.worker.mission_ready.connect(self._on_mission)
        self.worker.mission_done.connect(self.out)
        self.worker.log_line.connect(self.out)
        self._mission_items = []
        self._h = {"t": [], "roll": [], "pitch": [], "volt": [], "alt": []}
        self._last_map = 0.0
        self._build()
        # The deep-dive tab is fed by the same worker that drives the cockpit,
        # so it reports the link being read rather than a second connection.
        # Staleness watchdog: a QTimer, independent of the worker, so a thread
        # that stops without saying so is still noticed. STALE_AFTER_S is the
        # point where displayed values stop being described as current.
        self._t_last = time.time()
        self._stale = False
        self._watch = QtCore.QTimer(self)
        self._watch.timeout.connect(self._check_stale)
        self._watch.start(500)
        self.deepdive = None
        self.lte_ctrl = None
        if HAVE_DEEPDIVE:
            self.deepdive = DeepDiveTab()
            self.worker.telemetry.connect(self.deepdive.set_telemetry)
            self.worker.position.connect(self.deepdive.set_position)
            self.worker.deepdive_fix.connect(self.deepdive.set_fix)
            self.worker.linked.connect(self.deepdive.set_master)
            self.worker.params_ready.connect(self.deepdive.set_params)
            self._tabs.addTab(self.deepdive, "Deep dive")
            self.worker.linked.connect(self._link_badge)
            if HAVE_LTE_FLIGHT:
                # Flight commands share the same guard as the deep-dive tab, so
                # there is one RTT measurement and one policy for LTE commands.
                self.lte_flight = LteFlightTab(guard=getattr(self.deepdive, "guard", None))
                self.worker.linked.connect(self.lte_flight.set_master)
                self.worker.position.connect(self.lte_flight.set_position)
                self.worker.deepdive_fix.connect(self.lte_flight.set_fix)
                self._tabs.addTab(self.lte_flight, "LTE flight")
            if HAVE_LTE_CTRL:
                # The parameter guard is shared with the Deep-dive tab, so there
                # is one RTT measurement and one policy for commands over LTE.
                # Share the FLIGHT tab's guard: it samples RTT on its own, so the
                # control tab's RTT line is live without visiting another tab.
                self.lte_ctrl = LteControlTab(
                    guard=getattr(getattr(self, "lte_flight", None), "guard", None)
                    or getattr(self.deepdive, "guard", None)
                )
                self.worker.linked.connect(self.lte_ctrl.set_master)
                self.worker.params_ready.connect(self.lte_ctrl.set_params)
                self._tabs.addTab(self.lte_ctrl, "LTE control")
        self.worker.start()

    def _build(self):
        cw = QtWidgets.QWidget()
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        scroll.setWidget(cw)
        # The cockpit becomes the first tab; extra panels are added after
        # _build returns. Wrapping it changes no layout inside the cockpit.
        self._tabs = QtWidgets.QTabWidget()
        self._tabs.addTab(scroll, "Cockpit")
        self._tabs.addTab(self._build_vision_tab(), "Vision")
        self.setCentralWidget(self._tabs)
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
                w.setMinimumSize(120, 120)
            left.addLayout(ins, 1)
        else:
            self.pfd = AttitudeIndicator()
            left.addWidget(self.pfd, 3)
        gg = QtWidgets.QGridLayout()
        self.g_batt = Gauge("battery")
        self.cell_count = 3      # 3S on this aircraft; operator-set, not reported
        self.g_gps = Gauge("gps")
        self.g_alt = Gauge("altitude")
        self.g_spd = Gauge("gnd speed")
        self.g_thr = Gauge("throttle")
        self.g_rc = Gauge("rc ch1-4")
        gg.addWidget(self.g_batt, 0, 0)
        # The aircraft reports no cell count, so the divisor is set here. It is
        # a control, not a label, because a wrong value silently misreports the
        # per-cell voltage.
        self.cells_sel = QtWidgets.QComboBox()
        for n in (2, 3, 4, 6):
            self.cells_sel.addItem(f"{n}S", n)
        self.cells_sel.setCurrentIndex(list((2, 3, 4, 6)).index(3))
        self.cells_sel.setToolTip(
            "Cell count for the per-cell readout. The flight controller does not "
            "report it (ArduCopter 3.6.12 has no BATT_CELLS); this is an operator setting."
        )
        self.cells_sel.currentIndexChanged.connect(self._set_cells)
        gg.addWidget(self.cells_sel, 2, 2)
        self.g_gps = Gauge("gps")
        gg.addWidget(self.g_gps, 0, 1)
        gg.addWidget(self.g_alt, 1, 0)
        gg.addWidget(self.g_spd, 1, 1)
        gg.addWidget(self.g_thr, 2, 0)
        gg.addWidget(self.g_rc, 2, 1)
        self.g_rng = Gauge("rangefinder")
        self.g_baro = Gauge("baro alt")
        gg.addWidget(self.g_rng, 3, 0)
        gg.addWidget(self.g_baro, 3, 1)
        left.addLayout(gg, 0)
        # SIM attitude toggle (UI verification only -- never sent to the aircraft)
        simrow = QtWidgets.QHBoxLayout()
        self.sim_chk = QtWidgets.QCheckBox("SIM attitude (UI test only, not real)")
        self.sim_chk.setStyleSheet("font-size:11px;color:#ffb020;")
        simrow.addWidget(self.sim_chk)
        left.addLayout(simrow)
        self._sim_t = 0.0
        # joystick panel (only if pygame + a device)
        self.joy = None
        self.joy_lbl = None
        self.joy_enable = None
        if HAVE_JOY:
            jbox = QtWidgets.QGroupBox("Joystick (GUIDED velocity)")
            jl = QtWidgets.QVBoxLayout(jbox)
            self.joy_lbl = QtWidgets.QLabel("no joystick")
            self.joy_lbl.setStyleSheet("font-family:monospace;font-size:11px;")
            self.joy_enable = QtWidgets.QCheckBox(
                "Enable (sends body velocity while armed + GUIDED)"
            )
            self.joy_enable.setStyleSheet("font-size:11px;")
            jl.addWidget(self.joy_lbl)
            jl.addWidget(self.joy_enable)
            left.addWidget(jbox, 1)
            try:
                pygame.init()
                pygame.joystick.init()
            except Exception:
                pass
            self._joy_timer = QtCore.QTimer(self)
            self._joy_timer.timeout.connect(self.poll_joystick)
            self._joy_timer.start(100)  # 10 Hz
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
            self._map_mode = "2d"
            self.map = QtWebEngineWidgets.QWebEngineView()
            self.map.setHtml(self._map_html(0, 0, "2d"))
            mbar = QtWidgets.QHBoxLayout()
            mb = QtWidgets.QPushButton("Switch 2D / 3D globe")
            mb.clicked.connect(self.toggle_map)
            mbar.addWidget(mb)
            right.addLayout(mbar)
            right.addWidget(self.map, 2)
        else:
            self.map = None
            right.addWidget(QtWidgets.QLabel("map unavailable"))
        # camera panel (only if a camera exists and cv2 is available)
        self.video = None
        self.cam_lbl = None
        if HAVE_CV:
            import os as _os

            if _os.path.exists("/dev/video0"):
                cbox = QtWidgets.QGroupBox("Camera (/dev/video0)")
                self.cam_lbl = QtWidgets.QLabel("starting camera...")
                self.cam_lbl.setAlignment(QtCore.Qt.AlignCenter)
                self.cam_lbl.setMinimumHeight(140)
                self.cam_lbl.setStyleSheet("background:#000;")
                QtWidgets.QVBoxLayout(cbox).addWidget(self.cam_lbl)
                right.addWidget(cbox, 1)
                self.video = VideoThread(0)
                self.video.frame.connect(self._on_frame)
                self.video.start()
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
        # console (bottom dock) show/hide toggle -- always reachable in the status bar
        self.console_btn = QtWidgets.QPushButton("Console \u25b2")
        self.console_btn.setStyleSheet(
            "background:#242a31;border:1px solid #333b44;border-radius:4px;padding:2px 10px;"
        )
        self.console_btn.clicked.connect(self.toggle_console)
        sb.addPermanentWidget(self.console_btn)

        # ---- bottom dock: log + actions
        dock = QtWidgets.QDockWidget("Console", self)
        dw = QtWidgets.QWidget()
        dl = QtWidgets.QHBoxLayout(dw)
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(800)
        dl.addWidget(self.log, 3)
        act = QtWidgets.QVBoxLayout()

        # flight-mode selector
        md = QtWidgets.QGroupBox("Flight mode")
        mdl = QtWidgets.QHBoxLayout(md)
        self.mode_sel = QtWidgets.QComboBox()
        for code, nm in [
            (0, "STABILIZE"),
            (2, "ALT_HOLD"),
            (4, "GUIDED"),
            (5, "LOITER"),
            (6, "RTL"),
            (9, "LAND"),
            (16, "POSHOLD"),
        ]:
            self.mode_sel.addItem(nm, code)
        self.mode_sel.setCurrentIndex(4)  # GUIDED
        mb = QtWidgets.QPushButton("Set")
        mb.clicked.connect(self.set_mode)
        mdl.addWidget(self.mode_sel, 3)
        mdl.addWidget(mb, 1)
        act.addWidget(md)

        # flight commands
        fc = QtWidgets.QGroupBox("Commands")
        fg = QtWidgets.QGridLayout(fc)
        self.takeoff_alt = QtWidgets.QSpinBox()
        self.takeoff_alt.setRange(1, 30)
        self.takeoff_alt.setValue(2)
        self.takeoff_alt.setSuffix(" m")
        b_arm = QtWidgets.QPushButton("ARM")
        b_arm.setObjectName("danger")
        b_arm.clicked.connect(self.arm)
        b_dis = QtWidgets.QPushButton("DISARM")
        b_dis.setObjectName("danger")
        b_dis.clicked.connect(self.disarm)
        b_to = QtWidgets.QPushButton("TAKEOFF")
        b_to.clicked.connect(self.takeoff)
        b_land = QtWidgets.QPushButton("LAND")
        b_land.clicked.connect(self.land)
        b_rtl = QtWidgets.QPushButton("RTL")
        b_rtl.clicked.connect(lambda: self.set_mode_num(6))
        b_gd = QtWidgets.QPushButton("GUIDED")
        b_gd.clicked.connect(lambda: self.set_mode_num(4))
        fg.addWidget(b_arm, 0, 0)
        fg.addWidget(b_dis, 0, 1)
        fg.addWidget(b_to, 1, 0)
        fg.addWidget(self.takeoff_alt, 1, 1)
        fg.addWidget(b_land, 2, 0)
        fg.addWidget(b_rtl, 2, 1)
        fg.addWidget(b_gd, 3, 0, 1, 2)
        act.addWidget(fc)

        # tools + recorder
        tl = QtWidgets.QGroupBox("Tools")
        tll = QtWidgets.QVBoxLayout(tl)
        b_par = QtWidgets.QPushButton("Parameters...")
        b_par.clicked.connect(self.open_params)
        b_mis = QtWidgets.QPushButton("Mission...")
        b_mis.clicked.connect(self.open_mission)
        b_hov = QtWidgets.QPushButton("Hover test checklist...")
        b_hov.setStyleSheet("background:#7a4a10;border-color:#b06a10;color:#ffd9a0;")
        b_hov.clicked.connect(self.open_hover)
        b_hw = QtWidgets.QPushButton("Hardware check")
        b_hw.clicked.connect(lambda: self.run_tool("check_hardware.py"))
        self.rec_btn = QtWidgets.QPushButton("Start recording")
        self.rec_btn.clicked.connect(self.toggle_record)
        tll.addWidget(b_par)
        tll.addWidget(b_mis)
        tll.addWidget(b_hov)
        tll.addWidget(b_hw)
        tll.addWidget(self.rec_btn)
        act.addWidget(tl)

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
        act_w = QtWidgets.QWidget()
        act_w.setLayout(act)
        act_scroll = QtWidgets.QScrollArea()
        act_scroll.setWidgetResizable(True)
        act_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        act_scroll.setWidget(act_w)
        act_scroll.setMinimumWidth(300)
        dl.addWidget(act_scroll, 1)

        # middle: status/severity pane + sensor health
        mid = QtWidgets.QVBoxLayout()
        self.status_pane = QtWidgets.QPlainTextEdit()
        self.status_pane.setReadOnly(True)
        self.status_pane.setMaximumBlockCount(400)
        self.status_pane.setStyleSheet("background:#0d1014;font-family:monospace;font-size:11px;")
        sh = QtWidgets.QGroupBox("Vehicle messages (pre-arm / events)")
        shl = QtWidgets.QVBoxLayout(sh)
        shl.addWidget(self.status_pane)
        mid.addWidget(sh, 2)
        hb = QtWidgets.QGroupBox("Sensor health")
        self.health_lbl = QtWidgets.QLabel("--")
        self.health_lbl.setWordWrap(True)
        self.health_lbl.setStyleSheet("font-family:monospace;font-size:11px;")
        QtWidgets.QVBoxLayout(hb).addWidget(self.health_lbl)
        mid.addWidget(hb, 1)
        dl.addLayout(mid, 2)
        dock.setWidget(dw)
        self.addDockWidget(QtCore.Qt.BottomDockWidgetArea, dock)
        self.console_dock = dock
        dock.setMinimumHeight(120)
        dock.hide()  # start hidden so the cockpit has the full window; toggle button in status bar
        dock.setMaximumHeight(380)
        dock.setAllowedAreas(QtCore.Qt.BottomDockWidgetArea | QtCore.Qt.TopDockWidgetArea)
        # keep the dock modest (collapsible, floatable) so the cockpit above stays fully visible
        self.resizeDocks([dock], [230], QtCore.Qt.Vertical)

        # recorder
        self._rec_file = None
        self._rec_writer = None

    def _style_arm(self, armed):
        self.arm_lbl.setText("ARMED" if armed else "DISARMED")
        self.arm_lbl.setStyleSheet(
            "color:#fff;font-weight:700;padding:2px 12px;border-radius:4px;background:%s;"
            % ("#c0392b" if armed else "#3a424c")
        )

    def poll_joystick(self):
        if not HAVE_JOY or self.joy_lbl is None:
            return
        try:
            pygame.event.pump()
            if pygame.joystick.get_count() == 0:
                self.joy_lbl.setText("no joystick connected")
                return
            if self.joy is None:
                self.joy = pygame.joystick.Joystick(0)
                self.joy.init()
            ax = [round(self.joy.get_axis(i), 2) for i in range(min(4, self.joy.get_numaxes()))]
            self.joy_lbl.setText("%s\naxes %s" % (self.joy.get_name(), ax))
            if self.joy_enable is not None and self.joy_enable.isChecked() and len(ax) >= 4:
                # left stick: yaw(x) / throttle(y) ; right stick: fwd/back(y) / strafe(x)
                yaw_rate = -ax[0] * 1.0  # rad/s
                fwd = -ax[1] * 1.5  # m/s forward
                strafe = ax[2] * 1.5  # m/s right
                self.worker.send_body_velocity(fwd, strafe, 0.0, yaw_rate)
        except Exception:
            pass

    # ------------------------------------------------------------ vision tab
    def _build_vision_tab(self):
        """Detection view fed by the Pi's camera.

        The panel states its own rate and its own frame losses. A detector at
        0.06 fps that silently dropped most frames would look like a steady
        video with occasional boxes; here the gap is the headline.
        """
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)

        bar = QtWidgets.QHBoxLayout()
        bar.addWidget(QtWidgets.QLabel("source"))
        self._vis_url = QtWidgets.QLineEdit(VISION_DEFAULT_URL + VISION_HIGH_PATH)
        bar.addWidget(self._vis_url, 3)
        bar.addWidget(QtWidgets.QLabel("size"))
        self._vis_imgsz = QtWidgets.QComboBox()
        # Measured on this laptop against the Pi's 352x256 feed (2026-12-31):
        # 320 costs 3.2 s and MISSED a person that 640 found; 640 costs ~16 s.
        # The choice is recall against rate, so it is exposed rather than fixed.
        for label, val in (("320 (fast, misses small targets)", 320),
                           ("640 (slower, finds more)", 640)):
            self._vis_imgsz.addItem(label, val)
        bar.addWidget(self._vis_imgsz)
        self._vis_btn = QtWidgets.QPushButton("Start detection")
        self._vis_btn.clicked.connect(self._vision_toggle)
        bar.addWidget(self._vis_btn)
        lay.addLayout(bar)

        self._vis_img = QtWidgets.QLabel(
            "Detection is off.\n\nStart it to send this camera's frames to "
            "YOLO on this machine.\nNo command is sent to the aircraft."
        )
        self._vis_img.setAlignment(QtCore.Qt.AlignCenter)
        self._vis_img.setMinimumHeight(360)
        self._vis_img.setStyleSheet("background:#0b0b0b;color:#aaa;")
        lay.addWidget(self._vis_img, 1)

        # rate line, deliberately blunt about the gap
        self._vis_rate = QtWidgets.QLabel("detector: idle")
        self._vis_rate.setStyleSheet("font-family:monospace;font-size:12pt;")
        lay.addWidget(self._vis_rate)
        self._vis_detail = QtWidgets.QLabel("")
        self._vis_detail.setStyleSheet("font-family:monospace;color:#777;")
        lay.addWidget(self._vis_detail)

        self._reader = None
        self._detector = None
        return w

    def _vision_toggle(self):
        if self._reader is not None:
            self._vision_stop()
            return
        url = self._vis_url.text().strip()
        self._vis_btn.setText("Stop detection")
        self._vis_img.setText("connecting to the camera...")
        self._reader = MjpegReader(url)
        self._detector = DetectionWorker(
            ("mjpeg", url), imgsz=int(self._vis_imgsz.currentData())
        )
        self._reader.jpeg.connect(self._detector.submit)
        self._reader.failed.connect(self._vision_problem)
        self._detector.failed.connect(self._vision_problem)
        self._detector.annotated.connect(self._on_detection)
        self._reader.start()
        self._detector.start()

    def _vision_stop(self):
        for t in (self._reader, self._detector):
            if t is not None:
                t.stop()
                t.wait(2000)
        self._reader = self._detector = None
        self._vis_btn.setText("Start detection")
        self._vis_rate.setText("detector: idle")
        self._vis_detail.setText("")

    def _vision_problem(self, msg):
        self._vis_rate.setText(f"detector: stopped -- {msg}")
        self._vis_rate.setStyleSheet("font-family:monospace;font-size:12pt;color:#c0392b;")
        self._vision_stop()

    # ------------------------------------------------- detection record
    def _det_record_open(self):
        """Open a CSV of detections beside the telemetry recorder.

        A detection is only useful with the aircraft's state at the instant the
        frame was taken. The detector runs at about 0.3 fps while telemetry
        arrives at several hertz, so pairing them after the fact by timestamp
        is guesswork; pairing them here, at the moment the frame is analysed,
        is exact.

        The record is deliberately separate from the telemetry CSV: detections
        are sparse and telemetry is dense, and interleaving them would make
        neither readable.
        """
        # Beside the telemetry record, under logs/, so one session's files sit
        # together. logs/ is git-ignored.
        path = os.path.join(
            REPO, "logs", "detections_%s.csv" % time.strftime("%Y%m%d_%H%M%S")
        )
        os.makedirs(os.path.dirname(path), exist_ok=True)
        f = open(path, "w", newline="")
        w = csv.writer(f)
        w.writerow(
            [
                "t", "timestamp", "objects", "labels", "confidences",
                "infer_ms", "mode", "armed", "roll", "pitch", "yaw",
                "volt", "fix", "sats", "lat", "lon", "alt",
            ]
        )
        self._det_file, self._det_writer, self._det_path = f, w, path
        self.out("detection record -> %s" % path)

    def _det_record_close(self):
        if getattr(self, "_det_file", None) is not None:
            try:
                self._det_file.close()
                self.out("detection record closed")
            except Exception:
                pass
        self._det_file = self._det_writer = None

    def _on_detection(self, qimg, objects, ms, dets=((), ())):
        self._last_det = dets
        self._vis_img.setPixmap(
            QtGui.QPixmap.fromImage(qimg).scaled(
                self._vis_img.width(), self._vis_img.height(),
                QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation,
            )
        )
        # Pair the detection with the aircraft state at this instant. If there
        # is no telemetry the row still records the detection, with every
        # aircraft field left blank -- never filled with a stale guess.
        if getattr(self, "_det_writer", None) is not None:
            snap = getattr(self, "_last_snap", None) or {}
            latest = getattr(self, "_last_det", None)
            try:
                self._det_writer.writerow(
                    [
                        round(time.time(), 3),
                        time.strftime("%Y-%m-%d %H:%M:%S"),
                        objects,
                        "|".join(latest[0]) if latest else "",
                        "|".join("%.3f" % c for c in latest[1]) if latest else "",
                        round(ms, 1),
                        snap.get("mode", ""),
                        int(bool(snap.get("armed", 0))),
                        round(snap["roll"], 2) if "roll" in snap else "",
                        round(snap["pitch"], 2) if "pitch" in snap else "",
                        round(snap["yaw"], 2) if "yaw" in snap else "",
                        round(snap["volt"], 2) if "volt" in snap else "",
                        snap.get("fix", ""),
                        snap.get("sats", ""),
                        round(snap["lat"], 7) if "lat" in snap else "",
                        round(snap["lon"], 7) if "lon" in snap else "",
                        round(snap["alt"], 2) if "alt" in snap else "",
                    ]
                )
                self._det_file.flush()
            except Exception:
                pass

        det = self._detector
        skipped = det.skipped if det else 0
        seen = det.seen if det else 1
        fps = 1000.0 / ms if ms > 0 else 0.0
        self._vis_rate.setText(f"detector {fps:.2f} fps   {ms / 1000:.1f} s/frame   {objects} object(s)")
        self._vis_rate.setStyleSheet(
            "font-family:monospace;font-size:12pt;"
            + ("color:#c0392b;" if fps < 1.0 else "color:#e67e22;")
        )
        # name the gap instead of hiding it
        self._vis_detail.setText(
            f"frames analysed {seen}, skipped {skipped} "
            f"({seen + skipped} received) -- the camera runs at ~4 fps, the "
            f"detector at {fps:.2f}"
        )

    def _on_frame(self, img):
        if self.cam_lbl is not None:
            self.cam_lbl.setPixmap(
                QtGui.QPixmap.fromImage(img).scaled(
                    self.cam_lbl.width(),
                    self.cam_lbl.height(),
                    QtCore.Qt.KeepAspectRatio,
                    QtCore.Qt.SmoothTransformation,
                )
            )

    # ---- map html
    def _map_html(self, lat, lon, mode="2d"):
        if mode == "3d":
            return (
                """<!DOCTYPE html><html><head><meta charset="utf-8"/>
<script src="https://cesium.com/downloads/cesiumjs/releases/1.120/Build/Cesium/Cesium.js"></script>
<link href="https://cesium.com/downloads/cesiumjs/releases/1.120/Build/Cesium/Widgets/widgets.css" rel="stylesheet"/>
<style>html,body,#c{height:100%%;margin:0;} #c{background:%s;}</style></head>
<body><div id="c"></div><script>
var viewer=new Cesium.Viewer('c',{baseLayer:new Cesium.ImageryLayer(new Cesium.OpenStreetMapImageryProvider({url:'https://tile.openstreetmap.org/'})),baseLayerPicker:false,geocoder:false,timeline:false,
 animation:false,homeButton:false,sceneModePicker:false,navigationHelpButton:false,
 infoBox:false,selectionIndicator:false,terrainProvider:new Cesium.EllipsoidTerrainProvider()});
viewer.cesiumWidget.creditContainer.style.display='none';
var ent=null;
window.setVeh=function(lat,lon){ if(!lat)return;
  var pos=Cesium.Cartesian3.fromDegrees(lon,lat,30);
  if(!ent){ent=viewer.entities.add({position:pos,point:{pixelSize:12,color:Cesium.Color.CYAN}});
    viewer.camera.flyTo({destination:Cesium.Cartesian3.fromDegrees(lon,lat,800)});}
  else ent.position=pos; };
</script></body></html>"""
                % DARK
            )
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
window.setVeh=function(lat,lon){ if(!lat)return; if(window.veh)map.removeLayer(window.veh);
 window.veh=L.circleMarker([lat,lon],{radius:7,color:'#00d1ff',fillOpacity:.9}).addTo(map); };
%s
</script></body></html>""" % (DARK, center[0], center[1], zoom, marker)

    # ---- slots
    def out(self, s):
        self.log.appendPlainText(time.strftime("%H:%M:%S  ") + s)

    def _check_stale(self):
        age = time.time() - getattr(self, "_t_last", 0.0)
        self._set_stale(age > self.STALE_AFTER_S, age)

    def _set_stale(self, stale, age=0.0):
        """Mark every data display stale or live. Idempotent."""
        if stale == getattr(self, "_stale", None):
            return  # no change; nothing to redraw
        self._stale = stale
        if stale:
            self.link_lbl.setText(f"STALE -- no data for {age:.1f} s")
            self.link_lbl.setStyleSheet("color:#c0392b;font-weight:bold")
            for g in ("g_batt", "g_gps", "g_rng", "g_baro", "g_alt", "g_spd", "g_thr", "g_rc"):
                w = getattr(self, g, None)
                if w is not None and hasattr(w, "mark_stale"):
                    w.mark_stale(age)
            # The attitude instruments have no text, so an overlay says it.
            # IMPORTANT: their enabled state is NOT used, because QFI sets it
            # False in its constructor by design (read-only display); reusing it
            # would make "stale" indistinguishable from "normal".
            self._show_stale_overlay(age)
            self._out_stale = True
        else:
            # Restore the status text too. Clearing only the colour left the
            # word STALE on screen after data returned: the values were live
            # again but the banner still said the link was dead.
            self.link_lbl.setStyleSheet("")
            self.link_lbl.setText(getattr(self, "_last_status", "LINK OK"))
            for g in ("g_batt", "g_gps", "g_rng", "g_baro", "g_alt", "g_spd", "g_thr", "g_rc"):
                w = getattr(self, g, None)
                if w is not None and hasattr(w, "mark_live"):
                    w.mark_live()
            self._hide_stale_overlay()
            if getattr(self, "_out_stale", False):
                self.out("link recovered: data current again")
                self._out_stale = False

    def _show_stale_overlay(self, age):
        """A red STALE banner over the attitude instruments."""
        ov = getattr(self, "_stale_overlay", None)
        if ov is None:
            ov = QtWidgets.QLabel("STALE", self)
            ov.setAlignment(QtCore.Qt.AlignCenter)
            ov.setStyleSheet(
                "background:rgba(192,57,43,200); color:white; font-size:22px;"
                "font-weight:bold; border:2px solid #c0392b;"
            )
            ov.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
            self._stale_overlay = ov
        if getattr(self, "adi", None) is not None:
            ov.setGeometry(self.adi.geometry().adjusted(0, 0, 0, 0))
        ov.setText(f"STALE  {age:.0f}s")
        ov.raise_()
        ov.show()

    def _hide_stale_overlay(self):
        ov = getattr(self, "_stale_overlay", None)
        if ov is not None:
            ov.hide()

    def _set_cells(self, _idx):
        self.cell_count = int(self.cells_sel.currentData() or 3)

    def _link_badge(self, master):
        """Mark the Deep-dive tab when the MAVLink link exists and can send."""
        if getattr(self, "deepdive", None) is None:
            return
        idx = self._tabs.indexOf(self.deepdive)
        if idx >= 0:
            self._tabs.setTabText(idx, f"Deep dive [{master.target_system}]")

    def on_status(self, s):
        # While the link is stale, the status line belongs to the watchdog;
        # an old "LINK OK" arriving late must not overwrite it.
        self._last_status = s
        if not getattr(self, "_stale", False):
            self.link_lbl.setText(s)
        self.out(s)

    STALE_AFTER_S = 2.0

    def on_update(self, s):
        self._last_snap = s
        self._t_last = s.get("t_last") or time.time()
        # A window built without __init__ (as a test may do) has no watchdog
        # state; treat "no flag" as live rather than raising.
        if getattr(self, "_stale", False):
            self._set_stale(False)
        # SIM attitude override (UI verification only; does not touch the aircraft)
        if getattr(self, "sim_chk", None) is not None and self.sim_chk.isChecked():
            self._sim_t = getattr(self, "_sim_t", 0.0) + 0.1
            s["roll"] = 30.0 * math.sin(self._sim_t * 0.7)
            s["pitch"] = 20.0 * math.sin(self._sim_t * 0.5 + 0.6)
            s["yaw"] = (self._sim_t * 20.0) % 360.0
            s["climb"] = 2.0 * math.sin(self._sim_t * 0.5)
        if HAVE_QFI:
            self.adi.setRoll(s["roll"])
            self.adi.setPitch(s["pitch"])
            self.hsi.setHeading((s["yaw"] % 360.0))
            self.alt.setAltitude(s["alt"])
            self.alt.setPressure((s.get("press") or 1013.25))
            self.vsi.setClimbRate(s.get("climb", 0.0))
            self.tc.setTurnRate(0.0)
            self.tc.setSlipSkid(0.0)
        else:
            self.pfd.set_attitude(s["roll"], s["pitch"])
        if s["volt"]:
            self.g_batt.set("%.2f V" % s["volt"])
            # A pack can report a high capacity percentage while its cell
            # voltage says it is nearly flat: the flight controller estimates
            # remaining capacity from consumed current, not from the voltage.
            # The per-cell figure is what an operator needs to see, so it is
            # shown beside the pack voltage and labelled as derived.
            # ArduCopter 3.6.12 reports no cell count (the BATT_* list has no
            # such parameter), so the divisor is the operator's setting, not a
            # value reported by the aircraft. The tooltip says so.
            cells = getattr(self, "cell_count", 0) or 0
            if cells > 0:
                self.g_batt.lbl.setText(
                    "BATTERY %d%%  \u00b7 %.2f V/cell" % (s["batt"], s["volt"] / cells)
                )
                self.g_batt.lbl.setToolTip(
                    f"{s['volt']:.2f} V / BATT_CELLS={cells}. Cell voltage is computed "
                    "from the reported pack voltage; the percentage is the aircraft's own "
                    "estimate."
                )
            else:
                self.g_batt.lbl.setText("BATTERY %d%%" % s["batt"])
        else:
            self.g_batt.set("--")
            self.g_batt.lbl.setText("BATTERY")
        self.g_gps.set("fix %d" % s["fix"])
        self.g_gps.lbl.setText("GPS %d sats" % s["sats"])
        self.g_rng.set("%.2f m" % s.get("rng", 0.0))
        self.g_baro.set("%.1f hPa" % s.get("press", 0.0) if s.get("press") else "--")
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

        # sensor-health panel from SYS_STATUS bits
        h = s.get("health", 0)
        present = s.get("present", 0)

        def bit(b):
            if not (present & b):
                return ("--", "#555")
            return ("OK", "#5cff8f") if (h & b) else ("BAD", "#ff6b6b")

        rows = {
            "gyro": 0x01,
            "accel": 0x02,
            "mag": 0x04,
            "baro": 0x08,
            "GPS": 0x20,
            "RC": 0x10000,
            "AHRS": 0x200000,
            "LOG": 0x1000000,
        }
        parts = []
        for nm, b in rows.items():
            txt, col = bit(b)
            parts.append('<span style="color:%s">%s: %s</span>' % (col, nm, txt))
        self.health_lbl.setText("  ".join(parts))

        # CSV recording
        if self._rec_writer is not None:
            try:
                self._rec_writer.writerow(
                    [
                        round(time.time(), 3),
                        int(s["armed"]),
                        s["mode"],
                        round(s["roll"], 2),
                        round(s["pitch"], 2),
                        round(s["yaw"], 2),
                        round(s["volt"], 2),
                        s["batt"],
                        s["fix"],
                        s["sats"],
                        s["thr"],
                        round(s["alt"], 2),
                        round(s["gspd"], 2),
                        round(s["lat"], 7),
                        round(s["lon"], 7),
                        *s["sv"],
                    ]
                )
            except Exception:
                pass

        # plots
        h = getattr(self, "_h", None)
        if h is None:
            h = self._h = {"t": [], "roll": [], "pitch": [], "volt": [], "alt": []}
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
                    "window.setVeh&&setVeh(%f,%f);" % (s["lat"], s["lon"])
                )
                self._last_map = now
                self._last_pos = (s["lat"], s["lon"])

    def _load_map(self, lat, lon, mode):
        """Load map HTML; 3D (Cesium) needs a file:// base URL to resolve workers."""
        html = self._map_html(lat, lon, mode)
        if mode == "3d":
            path = os.path.join("/tmp", "gcs_globe.html")
            try:
                with open(path, "w") as f:
                    f.write(html)
                self.map.setUrl(QtCore.QUrl.fromLocalFile(path))
                return
            except Exception:
                pass
        self.map.setHtml(html)

    def toggle_console(self):
        d = getattr(self, "console_dock", None)
        if d is None:
            return
        vis = not d.isVisible()
        d.setVisible(vis)
        self.console_btn.setText("Console \u25bc" if vis else "Console \u25b2")

    def toggle_map(self):
        if self.map is None:
            return
        self._map_mode = "3d" if self._map_mode == "2d" else "2d"
        lat, lon = getattr(self, "_last_pos", (0, 0))
        self._load_map(lat, lon, self._map_mode)
        self.out("map -> %s" % ("3D globe" if self._map_mode == "3d" else "2D"))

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
            # Runs in a plain thread: emit, never touch a widget here.
            try:
                for line in p.stdout:
                    self.worker.log_line.emit(line.rstrip())
                self.worker.log_line.emit(f"{name} finished")
            except Exception as e:  # the subprocess may die mid-line
                self.worker.log_line.emit(f"{name}: {e.__class__.__name__}")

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

    def set_mode(self):
        self.set_mode_num(self.mode_sel.currentData())

    def set_mode_num(self, mode):
        ok = self.worker.set_mode(mode)
        self.out(
            "mode -> %s %s" % (MODE_NAMES.get(mode, mode), "sent" if ok else "(not connected)")
        )

    def takeoff(self):
        alt = self.takeoff_alt.value()
        ok = self.worker.takeoff(alt)
        self.out(
            "TAKEOFF %d m %s (refused unless in GUIDED + armed)"
            % (alt, "sent" if ok else "not connected")
        )

    def land(self):
        ok = self.worker.land()
        self.out("LAND sent" if ok else "LAND: not connected")

    def on_text(self, severity, text):
        # MAV_SEVERITY: 0 emergency .. 7 debug ; <=4 = warning/error
        colour = "#ff6b6b" if severity <= 4 else ("#ffd24a" if severity == 5 else "#9fb")
        self.status_pane.appendHtml(
            '<span style="color:%s">%s  %s</span>'
            % (colour, time.strftime("%H:%M:%S"), text.replace("<", "&lt;"))
        )

    def toggle_record(self):

        if self._rec_writer is None:
            path = os.path.join(REPO, "logs", "telemetry_%s.csv" % time.strftime("%Y%m%d_%H%M%S"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            self._rec_file = open(path, "w", newline="")
            self._rec_writer = csv.writer(self._rec_file)
            self._det_record_open()
            self._rec_writer.writerow(
                [
                    "t",
                    "armed",
                    "mode",
                    "roll",
                    "pitch",
                    "yaw",
                    "volt",
                    "batt",
                    "fix",
                    "sats",
                    "thr",
                    "alt",
                    "gspd",
                    "lat",
                    "lon",
                    "sv1",
                    "sv2",
                    "sv3",
                    "sv4",
                ]
            )
            self.rec_btn.setText("Stop recording")
            self.out("recording -> %s" % path)
        else:
            self._rec_file.close()
            self._rec_writer = None
            self._rec_file = None
            self._det_record_close()
            self.rec_btn.setText("Start recording")
            self.out("recording stopped")

    def open_params(self):
        self.out("fetching parameters (may take ~10 s) ...")
        self.worker.fetch_params()

    def open_mission(self):
        self.out("opening mission editor ...")
        MissionWindow(self.worker, self._mission_items, self).exec_()

    def open_hover(self):
        self.out("opening hover-test checklist ...")
        HoverTestWindow(self).exec_()

    def _on_mission(self, items):
        self._mission_items = items
        self.out("mission loaded: %d item(s)" % len(items))

    def _on_params(self, params):
        if not params:
            self.out("no parameters (not connected?)")
            return
        self.out("%d parameters loaded" % len(params))
        # The deep-dive security view uses the same download, not a second one.
        if getattr(self, "deepdive", None) is not None:
            self.deepdive.set_params(params)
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
        if getattr(self, "video", None) is not None:
            self.video.stop()
            self.video.wait(1500)
        if getattr(self, "_reader", None) is not None or getattr(self, "_detector", None) is not None:
            self._vision_stop()
        if self._rec_writer is not None:
            try:
                self._rec_file.close()
            except Exception:
                pass
        self.worker.stop()
        self.worker.wait(2000)
        super().closeEvent(e)


class HoverTestWindow(QtWidgets.QDialog):
    """Live safety checklist for the props-ON hover test (docs/HOVER_TEST_PLAN.md).

    Ticks each pre-condition against real telemetry, and watches M4 vs M1-M3
    during the hold, raising a big abort banner if the front-left drops or tilt
    exceeds 15 deg. Read-only: it never arms or moves anything.
    """

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Hover test checklist -- READ BEFORE SPINNING")
        self.resize(560, 640)
        self.parent_win = parent
        lay = QtWidgets.QVBoxLayout(self)

        self.banner = QtWidgets.QLabel("PRE-CONDITIONS PENDING")
        self.banner.setAlignment(QtCore.Qt.AlignCenter)
        self.banner.setStyleSheet(
            "font-size:16px;font-weight:700;padding:10px;border-radius:6px;"
            "background:#3a424c;color:#fff;"
        )
        lay.addWidget(self.banner)

        self.rows = {}
        box = QtWidgets.QGroupBox("Pre-conditions (live)")
        bl = QtWidgets.QVBoxLayout(box)
        for key, label in [
            ("batt", "Battery >= 12.3 V (4.10/cell)"),
            ("imu", "IMU healthy (EKF attitude OK)"),
            ("link", "Telemetry link up"),
            ("rc", "RC throttle live in range"),
            ("disarmed", "Aircraft DISARMED (checks run before arm)"),
        ]:
            lbl = QtWidgets.QLabel("  ?  " + label)
            bl.addWidget(lbl)
            self.rows[key] = lbl
        self.cb_props = QtWidgets.QCheckBox("Props ON, correct CW/CCW, curved-up, nuts firm")
        self.cb_restraint = QtWidgets.QCheckBox(
            "Aircraft restrained; clear; hand on TX; no-failsafe accepted"
        )
        bl.addWidget(self.cb_props)
        bl.addWidget(self.cb_restraint)
        lay.addWidget(box)

        mbox = QtWidgets.QGroupBox("During hold -- M4 (front-left) vs M1-M3")
        ml = QtWidgets.QVBoxLayout(mbox)
        self.m_lbl = QtWidgets.QLabel("M1 FR --   M2 RR --   M3 RL --   M4 FL --")
        self.m_lbl.setStyleSheet("font-family:monospace;font-size:13px;")
        self.m_warn = QtWidgets.QLabel("")
        self.m_warn.setWordWrap(True)
        ml.addWidget(self.m_lbl)
        ml.addWidget(self.m_warn)
        lay.addWidget(mbox)

        self.hint = QtWidgets.QLabel(
            "Abort if: tilt > 15 deg, M4 falls to idle while others are high, "
            "battery < 10.8 V, or loss of stick response -> throttle to zero, then disarm."
        )
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.accept)
        lay.addWidget(close)

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(200)
        self.refresh()

    def _tick(self, label_w, ok, text=None):
        if ok:
            label_w.setText("  \u2713  " + label_w.text()[5:])
            label_w.setStyleSheet("color:#5cff8f;")
        else:
            label_w.setText("  \u2717  " + label_w.text()[5:])
            label_w.setStyleSheet("color:#ff6b6b;")

    def refresh(self):
        s = getattr(self.parent_win, "_last_snap", None)
        if s is None:
            self.banner.setText("NO TELEMETRY -- open the connection first")
            return
        batt_ok = s.get("volt", 0) >= 12.3
        h = s.get("health", 0)
        present = s.get("present", 0)
        imu_ok = bool(present & 0x02) and bool(h & 0x02) and bool(present & 0x01) and bool(h & 0x01)
        link_ok = s.get("mode", "-") != "-"
        rc_thr = s["rc"][2] if len(s.get("rc", [])) > 2 else 0
        rc_ok = 990 <= rc_thr <= 2010
        disarmed = not s.get("armed", False)

        self._tick(self.rows["batt"], batt_ok)
        self._tick(self.rows["imu"], imu_ok)
        self._tick(self.rows["link"], link_ok)
        self._tick(self.rows["rc"], rc_ok)
        self._tick(self.rows["disarmed"], disarmed)

        auto_ok = batt_ok and imu_ok and link_ok and rc_ok and disarmed
        manual_ok = self.cb_props.isChecked() and self.cb_restraint.isChecked()
        if auto_ok and manual_ok:
            self.banner.setText("ALL PRECONDITIONS MET -- ready to arm & brief hover")
            self.banner.setStyleSheet(
                "font-size:16px;font-weight:700;padding:10px;border-radius:6px;"
                "background:#1e7d3a;color:#fff;"
            )
        elif auto_ok:
            self.banner.setText("Auto checks OK -- tick the two MANUAL boxes once physically done")
            self.banner.setStyleSheet(
                "font-size:16px;font-weight:700;padding:10px;border-radius:6px;"
                "background:#8a6d10;color:#fff;"
            )
        else:
            self.banner.setText("PRECONDITIONS PENDING -- do not spin props")
            self.banner.setStyleSheet(
                "font-size:16px;font-weight:700;padding:10px;border-radius:6px;"
                "background:#b8321f;color:#fff;"
            )

        sv = s.get("sv", [1000] * 4)
        self.m_lbl.setText(
            "M1 FR %4d   M2 RR %4d   M3 RL %4d   M4 FL %4d" % (sv[0], sv[1], sv[2], sv[3])
        )
        tilt = max(abs(s.get("roll", 0)), abs(s.get("pitch", 0)))
        m4_drop = sv[3] <= 1150 and max(sv[0], sv[1], sv[2]) >= 1350
        if tilt > 15:
            self.m_warn.setText("\u26a0 ABORT: tilt %.1f deg > 15 -- throttle zero, disarm" % tilt)
            self.m_warn.setStyleSheet("color:#ff6b6b;font-weight:700;")
        elif m4_drop:
            self.m_warn.setText(
                "\u26a0 ABORT: M4 (front-left) at idle while others high -- the fault"
            )
            self.m_warn.setStyleSheet("color:#ff6b6b;font-weight:700;")
        elif s.get("volt", 99) < 10.8:
            self.m_warn.setText("\u26a0 ABORT: battery < 10.8 V")
            self.m_warn.setStyleSheet("color:#ff6b6b;font-weight:700;")
        else:
            self.m_warn.setText("M4 tracks the others -- no fault seen in this instant")
            self.m_warn.setStyleSheet("color:#8b98a8;")


class MissionWindow(QtWidgets.QDialog):
    """Waypoint mission editor: download, list, add/remove, upload (MISSION protocol)."""

    def __init__(self, worker, items, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Mission editor (%d items)" % len(items))
        self.resize(560, 520)
        self.worker = worker
        self.parent_win = parent
        lay = QtWidgets.QVBoxLayout(self)

        self.table = QtWidgets.QTableWidget(len(items), 4)
        self.table.setHorizontalHeaderLabels(["seq", "cmd", "lat", "lon / alt"])
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        for i, it in enumerate(items):
            self.table.setItem(i, 0, QtWidgets.QTableWidgetItem(str(it["seq"])))
            self.table.setItem(i, 1, QtWidgets.QTableWidgetItem(str(it["cmd"])))
            self.table.setItem(i, 2, QtWidgets.QTableWidgetItem("%.7f" % it["lat"]))
            self.table.setItem(
                i, 3, QtWidgets.QTableWidgetItem("%.7f / %.1f m" % (it["lon"], it["alt"]))
            )
        lay.addWidget(self.table)

        form = QtWidgets.QHBoxLayout()
        self.lat = QtWidgets.QLineEdit()
        self.lat.setPlaceholderText("lat")
        self.lon = QtWidgets.QLineEdit()
        self.lon.setPlaceholderText("lon")
        self.alt = QtWidgets.QLineEdit()
        self.alt.setPlaceholderText("alt m")
        self.alt.setText("10")
        form.addWidget(self.lat)
        form.addWidget(self.lon)
        form.addWidget(self.alt)
        lay.addLayout(form)

        btns = QtWidgets.QHBoxLayout()
        b_dl = QtWidgets.QPushButton("Download from FC")
        b_dl.clicked.connect(self.download)
        b_add = QtWidgets.QPushButton("Add waypoint")
        b_add.clicked.connect(self.add)
        b_del = QtWidgets.QPushButton("Remove selected")
        b_del.clicked.connect(self.remove)
        b_up = QtWidgets.QPushButton("Upload to FC")
        b_up.setObjectName("danger")
        b_up.clicked.connect(self.upload)
        for b in (b_dl, b_add, b_del, b_up):
            btns.addWidget(b)
        lay.addLayout(btns)

        self.note = QtWidgets.QLabel(
            "Upload replaces the flight controller's stored mission. Home (seq 0) is "
            "set by the FC; waypoints are NAV_WAYPOINT in global-relative-alt frame. "
            "Arming and auto-mission still require the FC's own checks."
        )
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.accept)
        lay.addWidget(close)

    def download(self):
        self.worker.request_mission()

    def add(self):
        try:
            lat = float(self.lat.text())
            lon = float(self.lon.text())
            alt = float(self.alt.text())
        except ValueError:
            QtWidgets.QMessageBox.warning(self, "Invalid", "lat/lon/alt must be numbers")
            return
        seq = self.table.rowCount() + 1  # seq 0 is home
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QtWidgets.QTableWidgetItem(str(seq)))
        self.table.setItem(r, 1, QtWidgets.QTableWidgetItem("16"))
        self.table.setItem(r, 2, QtWidgets.QTableWidgetItem("%.7f" % lat))
        self.table.setItem(r, 3, QtWidgets.QTableWidgetItem("%.7f / %.1f m" % (lon, alt)))

    def remove(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)

    def upload(self):
        items = []
        for r in range(self.table.rowCount()):
            try:
                seq = int(self.table.item(r, 0).text())
                cmd = int(self.table.item(r, 1).text())
                lat = float(self.table.item(r, 2).text())
                lonalt = self.table.item(r, 3).text().split("/")
                lon = float(lonalt[0].strip())
                alt = float(lonalt[1].replace("m", "").strip())
            except Exception:
                continue
            items.append({"seq": seq, "cmd": cmd, "frame": 6, "lat": lat, "lon": lon, "alt": alt})
        if not items:
            QtWidgets.QMessageBox.warning(self, "Empty", "No items to upload")
            return
        self.worker.upload_mission(items)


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
    os.environ.setdefault(
        "QTWEBENGINE_CHROMIUM_FLAGS",
        "--no-sandbox --ignore-gpu-blocklist --enable-webgl --use-gl=swiftshader",
    )

    app = QtWidgets.QApplication(sys.argv)
    app.setStyleSheet(QSS)
    w = ModernGCS(args.conn, args.baud)
    w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
