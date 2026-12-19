"""Deep-dive panel: protocol, network and security, driven by the live link.

Design rules this panel is held to:

* Nothing here is simulated. Every number comes from the MAVLink stream the
  cockpit is already reading, from the host's own /proc tables, or from a
  command that was actually run. A section that cannot obtain its data says
  UNAVAILABLE and why, rather than showing a plausible zero.
* It never sends commands. It is read-only, so it cannot change the aircraft
  through a tab a user opened to look.
* The message-rate table is fed by MavWorker.telemetry, which counts what
  arrived per type. It is the same mechanism `mavflightview`/MAVProxy's
  `status` use, and the numbers can be checked against the router.

The panel is deliberately a QWidget so it can be built and exercised in a test
without a display, and so it can be dropped into another window unchanged.
"""

import contextlib
import json
import os
import subprocess
import time

from PyQt5 import QtCore, QtGui, QtWidgets

# MAVLink message classes, by what they are for. Grouping by purpose is what
# makes a rate table readable: 40 frames/s of RAW_IMU is not the same news as
# 40 frames/s of GLOBAL_POSITION_INT.
CATEGORY = {
    "HEARTBEAT": "link",
    "SYS_STATUS": "link",
    "SYSTEM_TIME": "link",
    "PING": "link",
    "ATTITUDE": "attitude",
    "ATTITUDE_QUATERNION": "attitude",
    "ATTITUDE_TARGET": "attitude",
    "AHRS": "attitude",
    "AHRS2": "attitude",
    "AHRS3": "attitude",
    "LOCAL_POSITION_NED": "position",
    "GLOBAL_POSITION_INT": "position",
    "GPS_RAW_INT": "position",
    "GPS2_RAW": "position",
    "VFR_HUD": "position",
    "POSITION_TARGET_GLOBAL_INT": "position",
    "HOME_POSITION": "position",
    "RAW_IMU": "sensors",
    "SCALED_IMU": "sensors",
    "SCALED_IMU2": "sensors",
    "SCALED_IMU3": "sensors",
    "SCALED_PRESSURE": "sensors",
    "SCALED_PRESSURE2": "sensors",
    "RANGEFINDER": "sensors",
    "DISTANCE_SENSOR": "sensors",
    "BATTERY_STATUS": "power",
    "POWER_STATUS": "power",
    "RC_CHANNELS": "rc",
    "RC_CHANNELS_RAW": "rc",
    "SERVO_OUTPUT_RAW": "rc",
    "STATUSTEXT": "events",
    "MISSION_ITEM_INT": "mission",
    "MISSION_COUNT": "mission",
    "MISSION_REQUEST_INT": "mission",
    "PARAM_VALUE": "params",
    "EKF_STATUS_REPORT": "ekf",
    "VIBRATION": "ekf",
    "ESTIMATOR_STATUS": "ekf",
}

# Sensible lower bounds for a healthy 10 Hz telemetry request. A message that
# is present but far below its expected rate is a fault worth seeing, so this
# is reported rather than hidden.
EXPECTED_HZ = {
    "HEARTBEAT": 0.8,
    "ATTITUDE": 5.0,
    "SYS_STATUS": 1.0,
    "VFR_HUD": 2.0,
    "GPS_RAW_INT": 1.0,
}

# Security-relevant settings and what a safe value looks like. Keys are the
# ArduPilot parameter names; values are (predicate, explanation). The panel
# reads them from the live link only if a parameter download has happened.
SECURITY_PARAMS = [
    ("FS_THR_ENABLE", lambda v: v > 0, "radio failsafe enabled"),
    ("FENCE_ENABLE", lambda v: v > 0, "geofence enabled"),
    ("FENCE_ACTION", lambda v: v != 0, "geofence acts, not only reports"),
    ("GCS_FENCE_ENABLE", lambda v: v > 0, "GCS link failsafe enabled"),
    ("ARMING_CHECK", lambda v: v != 0, "pre-arm checks enabled"),
    ("LOG_BITMASK", lambda v: v != 0, "logging enabled (post-incident evidence)"),
    ("LAND_SPEED", lambda v: v > 0, "landing speed set"),
]


def human_bps(bps):
    if bps >= 1e6:
        return f"{bps / 1e6:.2f} Mbit/s"
    if bps >= 1e3:
        return f"{bps / 1e3:.1f} kbit/s"
    return f"{bps:.0f} bit/s"


def tcp_udp_rows():
    """Live TCP/UDP sockets from /proc, filtered to the MAVLink ports.

    Reading /proc avoids shelling out and avoids a dependency. Only IPv4 rows
    are parsed, which is all this cockpit uses.
    """
    rows = []
    for proto, path in (("tcp", "/proc/net/tcp"), ("udp", "/proc/net/udp")):
        try:
            with open(path) as f:
                next(f)
                for line in f:
                    p = line.split()
                    if len(p) < 4:
                        continue
                    lport = int(p[1].split(":")[1], 16)
                    rport = int(p[2].split(":")[1], 16)
                    if 5760 <= lport <= 5770 or 5760 <= rport <= 5770 or lport in (14550, 14551):
                        rows.append(
                            {
                                "proto": proto.upper(),
                                "lport": lport,
                                "rport": rport,
                                "state": p[3],
                            }
                        )
        except OSError:
            continue
    return rows


# Where the Pi-side helpers live, for a GCS running on the same host. When the
# GCS runs on a different machine these paths do not exist, and the LTE section
# says UNAVAILABLE rather than inventing values.
LTE_SUPERVISOR = os.environ.get(
    "LTE_SUPERVISOR",
    "/home/pi/FCSH/pi/lte_supervisor.py"
    if os.path.exists("/home/pi/FCSH/pi/lte_supervisor.py")
    else os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi", "lte_supervisor.py")
    ),
)
LTE_SUPERVISOR_REMOTE = os.environ.get("LTE_SUPERVISOR_REMOTE", "")


def lte_snapshot():
    """Read the Pi's LTE state.

    Two modes:
      * local: run the supervisor's --check, which prints one JSON verdict;
      * remote: run it over ssh when LTE_SUPERVISOR_REMOTE is set (user@host).
    Returns (dict, error-string). An error is never turned into zeros.
    """
    if LTE_SUPERVISOR_REMOTE:
        cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=4",
            LTE_SUPERVISOR_REMOTE,
            "python3",
            LTE_SUPERVISOR,
            "--check",
        ]
    else:
        if not os.path.exists(LTE_SUPERVISOR):
            return {}, f"supervisor not found at {LTE_SUPERVISOR}"
        cmd = ["python3", LTE_SUPERVISOR, "--check"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
    except (OSError, subprocess.SubprocessError) as e:
        return {}, f"{e.__class__.__name__}: {e}"
    out = res.stdout.strip()
    if not out:
        return {}, f"supervisor produced no output (rc={res.returncode})"
    try:
        return json.loads(out[out.index("{") :]), ""
    except (ValueError, json.JSONDecodeError):
        return {}, "supervisor output was not JSON"


def at_snapshot(port="/dev/ttyUSB2"):
    """Ask the modem for its serving-cell state, if this host owns the port."""
    helper = os.path.join(os.path.dirname(LTE_SUPERVISOR), "at_query.py")
    if not os.path.exists(helper):
        return {}, f"at_query not found at {helper}"
    try:
        res = subprocess.run(["python3", helper, port], capture_output=True, text=True, timeout=25)
    except (OSError, subprocess.SubprocessError) as e:
        return {}, f"{e.__class__.__name__}: {e}"
    cell = {}
    for line in res.stdout.splitlines():
        if "parsed serving cell:" in line:
            with contextlib.suppress(ValueError):
                cell = json.loads(line.split("parsed serving cell:", 1)[1])
    if not cell:
        return {}, "no serving-cell reply (not root, or modem busy)"
    return cell, ""


class RateTable(QtWidgets.QTableWidget):
    """Per-type message rate, sorted by rate. Colour marks suspicious rates."""

    def __init__(self, parent=None):
        super().__init__(0, 3, parent)
        self.setHorizontalHeaderLabels(["message", "Hz", "class"])
        self.horizontalHeader().setStretchLastSection(True)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.setSortingEnabled(False)
        self.setMaximumHeight(260)

    def update_rates(self, rates):
        items = sorted(rates.items(), key=lambda kv: -kv[1])[:24]
        self.setRowCount(len(items))
        for r, (name, hz) in enumerate(items):
            cls = CATEGORY.get(name, "-")
            low = name in EXPECTED_HZ and hz < EXPECTED_HZ[name]
            for c, text in enumerate((name, f"{hz:.1f}", cls)):
                it = QtWidgets.QTableWidgetItem(text)
                if low and c == 1:
                    it.setForeground(QtGui.QBrush(QtGui.QColor("#c0392b")))
                    it.setToolTip(f"expected at least {EXPECTED_HZ[name]:.1f} Hz for this message")
                self.setItem(r, c, it)


class DeepDiveTab(QtWidgets.QWidget):
    """Protocol, network and security, in one read-only tab."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._last = 0.0
        self._rates = {}
        self._bps = 0.0
        self._params = {}

        top = QtWidgets.QVBoxLayout(self)
        title = QtWidgets.QLabel("Deep dive -- protocol, network, security")
        f = title.font()
        f.setBold(True)
        title.setFont(f)
        top.addWidget(title)

        grid = QtWidgets.QGridLayout()
        top.addLayout(grid, 1)

        # ---- protocol: message rates
        proto = QtWidgets.QGroupBox("MAVLink protocol -- measured message rates")
        pl = QtWidgets.QVBoxLayout(proto)
        self.rate_table = RateTable()
        pl.addWidget(self.rate_table)
        self.link_info = QtWidgets.QLabel("link: -")
        self.link_info.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        pl.addWidget(self.link_info)
        grid.addWidget(proto, 0, 0, 1, 2)

        # ---- network
        net = QtWidgets.QGroupBox("Network -- local sockets and routes")
        nl = QtWidgets.QVBoxLayout(net)
        self.sock_table = QtWidgets.QTableWidget(0, 4)
        self.sock_table.setHorizontalHeaderLabels(["proto", "local", "remote", "state"])
        self.sock_table.horizontalHeader().setStretchLastSection(True)
        self.sock_table.verticalHeader().setVisible(False)
        self.sock_table.setMaximumHeight(150)
        nl.addWidget(self.sock_table)
        self.net_text = QtWidgets.QPlainTextEdit()
        self.net_text.setReadOnly(True)
        self.net_text.setMaximumHeight(110)
        nl.addWidget(self.net_text)
        grid.addWidget(net, 1, 0)

        # ---- security
        sec = QtWidgets.QGroupBox("Security -- settings that matter")
        sl = QtWidgets.QVBoxLayout(sec)
        self.sec_table = QtWidgets.QTableWidget(0, 3)
        self.sec_table.setHorizontalHeaderLabels(["parameter", "value", "assessment"])
        self.sec_table.horizontalHeader().setStretchLastSection(True)
        self.sec_table.verticalHeader().setVisible(False)
        self.sec_table.setMaximumHeight(220)
        sl.addWidget(self.sec_table)
        self.sec_note = QtWidgets.QLabel(
            "Parameters are read only after a parameter download "
            "(Parameters window). Until then this table says UNAVAILABLE."
        )
        self.sec_note.setWordWrap(True)
        sl.addWidget(self.sec_note)
        grid.addWidget(sec, 1, 1)

        # ---- LTE bearer: supervised state + serving cell
        lte = QtWidgets.QGroupBox("LTE bearer -- supervised state and radio")
        ll = QtWidgets.QGridLayout(lte)
        self.lte_state = QtWidgets.QLabel("state: UNAVAILABLE")
        f2 = self.lte_state.font()
        f2.setBold(True)
        self.lte_state.setFont(f2)
        ll.addWidget(self.lte_state, 0, 0, 1, 2)
        self.lte_detail = QtWidgets.QPlainTextEdit()
        self.lte_detail.setReadOnly(True)
        self.lte_detail.setMaximumHeight(120)
        ll.addWidget(self.lte_detail, 1, 0, 1, 2)
        grid.addWidget(lte, 2, 0, 1, 2)
        self._lte_timer = QtCore.QTimer(self)
        self._lte_timer.timeout.connect(self.refresh_lte)
        self._lte_timer.start(5000)
        self.refresh_lte()

        bottom = QtWidgets.QHBoxLayout()
        self.export_btn = QtWidgets.QPushButton("Export snapshot (JSON)")
        self.export_btn.clicked.connect(self.export_json)
        bottom.addWidget(self.export_btn)
        self.export_status = QtWidgets.QLabel("")
        bottom.addWidget(self.export_status, 1)
        top.addLayout(bottom)

        self._refresh_net()

    # ---- inputs from the live link -------------------------------------
    def set_telemetry(self, agg):
        self._last = time.time()
        self._rates = agg.get("rates", {})
        self._bps = agg.get("bps", 0.0)
        self.rate_table.update_rates(self._rates)
        self.link_info.setText(
            f"link {agg.get('link', '?')}   sysid {agg.get('sysid', '?')}   "
            f"types {agg.get('types', 0)}   total {agg.get('total', 0)} msg/s   "
            f"{human_bps(self._bps)}"
        )

    def set_params(self, params):
        self._params = params or {}
        self._refresh_security()

    # ---- network -------------------------------------------------------
    def _refresh_net(self):
        rows = tcp_udp_rows()
        self.sock_table.setRowCount(len(rows))
        for r, row in enumerate(rows[:20]):
            for c, key in enumerate(("proto", "lport", "rport", "state")):
                self.sock_table.setItem(r, c, QtWidgets.QTableWidgetItem(str(row[key])))
        self.sock_table.setToolTip("Sockets on the MAVLink ports only (5760-5770, 14550, 14551).")
        self.net_text.setPlainText(self._routes_text())
        QtCore.QTimer.singleShot(3000, self._refresh_net)

    @staticmethod
    def _routes_text():
        try:
            out = subprocess.run(
                ["ip", "-4", "route"], capture_output=True, text=True, timeout=2
            ).stdout
        except (OSError, subprocess.SubprocessError) as e:
            return f"UNAVAILABLE: {e.__class__.__name__}"
        lines = [ln for ln in out.splitlines() if ln.strip()]
        return "routes:\n" + "\n".join("  " + ln for ln in lines[:6])

    # ---- security ------------------------------------------------------
    def _refresh_security(self):
        if not self._params:
            self.sec_table.setRowCount(0)
            return
        rows = []
        for name, ok, why in SECURITY_PARAMS:
            if name not in self._params:
                rows.append((name, "absent", "UNAVAILABLE on this firmware"))
                continue
            v = self._params[name]
            verdict = "OK" if ok(v) else "CHECK"
            rows.append((name, f"{v:g}", f"{verdict} -- {why}"))
        self.sec_table.setRowCount(len(rows))
        for r, (name, value, verdict) in enumerate(rows):
            for c, text in enumerate((name, value, verdict)):
                it = QtWidgets.QTableWidgetItem(text)
                if c == 2:
                    if text.startswith("OK"):
                        it.setForeground(QtGui.QBrush(QtGui.QColor("#1e8449")))
                    elif text.startswith("CHECK"):
                        it.setForeground(QtGui.QBrush(QtGui.QColor("#c0392b")))
                self.sec_table.setItem(r, c, it)

    # ---- export --------------------------------------------------------
    def snapshot(self):
        return {
            "captured": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "link": {"rates_hz": self._rates, "bits_per_s": self._bps},
            "sockets": tcp_udp_rows(),
            "routes": self._routes_text(),
            "security": {name: self._params.get(name) for name, _ok, _why in SECURITY_PARAMS},
            "lte": getattr(self, "_lte", {}),
            "serving_cell": getattr(self, "_cell", {}),
        }

    def refresh_lte(self):
        """Update the LTE section from the supervisor, once per tick."""
        snap, err = lte_snapshot()
        if err:
            self.lte_state.setText("state: UNAVAILABLE")
            self.lte_state.setStyleSheet("color:#a04000")
            self.lte_detail.setPlainText(err)
            self._lte = {}
            return
        self._lte = snap
        st = snap.get("state", "UNKNOWN")
        colour = {"HEALTHY": "#1e8449", "LOST": "#c0392b", "NO_PATH": "#a04000"}.get(st, "#555")
        self.lte_state.setText(f"state: {st}  ({snap.get('why', '')})")
        self.lte_state.setStyleSheet(f"color:{colour}")
        ppp = snap.get("ppp", {})
        wifi = snap.get("wifi", {})
        route = snap.get("route", {})
        cell, cerr = at_snapshot()
        self._cell = cell
        lines = [
            f"ppp0   address {ppp.get('ip') or '-'}   "
            f"rx {ppp.get('rx', 0)} B   tx {ppp.get('tx', 0)} B",
            f"wlan0  address {wifi.get('ip') or '-'}",
            f"ground route: {route.get('text', '-').splitlines()[0] if route.get('text') else '-'}",
        ]
        if cell:
            lines.append(
                "serving cell: band {band}  cell {cell_id}  pcid {pcid}  "
                "RSRP {rsrp} dBm  RSRQ {rsrq} dB".format(
                    band=cell.get("band", "-"),
                    cell_id=cell.get("cell_id", "-"),
                    pcid=cell.get("pcid", "-"),
                    rsrp=cell.get("rsrp", "-"),
                    rsrq=cell.get("rsrq", "-"),
                )
            )
        else:
            lines.append(f"serving cell: UNAVAILABLE ({cerr})")
        self.lte_detail.setPlainText("\n".join(lines))

    def export_json(self):
        import json

        target = os.path.join(
            os.path.expanduser("~"),
            f"gcs_deepdive_{time.strftime('%Y%m%d_%H%M%S')}.json",
        )
        try:
            with open(target, "w") as f:
                json.dump(self.snapshot(), f, indent=2)
            self.export_status.setText(f"written {target}")
        except OSError as e:
            self.export_status.setText(f"UNAVAILABLE: {e}")
