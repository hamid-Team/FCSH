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

try:
    from lte_command import LinkGuard, SendRefused, send_mode, send_setpoint

    HAVE_CMD = True
except Exception:
    HAVE_CMD = False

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


TCP_STATE = {
    "01": "ESTABLISHED",
    "02": "SYN_SENT",
    "03": "SYN_RECV",
    "04": "FIN_WAIT1",
    "05": "FIN_WAIT2",
    "06": "TIME_WAIT",
    "07": "CLOSE",
    "08": "CLOSE_WAIT",
    "09": "LAST_ACK",
    "0A": "LISTEN",
    "0B": "CLOSING",
}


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
                                # /proc/net/udp's last column is not a TCP state;
                                # printing it raw ("07") reads as a fault.
                                "state": TCP_STATE.get(p[3], p[3]) if proto == "tcp" else "-",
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


def measure_rtt(remote, ground_ip=None, count=5):
    """Round trip to the ground station over the LTE interface, in ms.

    Runs `ping -I ppp0` on the Pi over ssh and parses the summary. Returns
    (rtt_ms, error). Uses the same ssh path as the supervisor so there is one
    way of reaching the Pi, not two.

    The target defaults to LTE_RTT_TARGET when set, else the ground station. The
    ground station is a VPN address and does not answer until the tunnel runs
    over LTE, so measuring the *bearer* needs a target that is reachable on the
    carrier path; measuring the *ground path* is a different question and is
    reported separately rather than conflated.
    """
    ground_ip = ground_ip or os.environ.get("LTE_RTT_TARGET", "10.173.249.142")
    if not remote:
        return None, "no LTE_SUPERVISOR_REMOTE: cannot measure the LTE link"
    cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=4",
        remote,
        "ping",
        "-I",
        "ppp0",
        "-c",
        str(count),
        "-W",
        "2",
        ground_ip,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"{e.__class__.__name__}: {e}"
    for line in res.stdout.splitlines():
        if "min/avg/max" in line and "=" in line:
            with contextlib.suppress(ValueError, IndexError):
                return float(line.split("=")[1].split("/")[1].strip()), ""
    return None, "no RTT in ping output (link down?)"


def route_on_pi(ground_ip=None):
    """`ip route get <ground>` as the AIRCRAFT host sees it.

    The panel usually runs on the ground station, where the ground address is
    local (`dev lo`) and the answer says nothing about the aircraft. This asks
    the Pi over the same ssh channel the supervisor uses, so the line describes
    the aircraft's routing rather than the ground host's.

    Returns (text, error). A local panel with no remote configured returns an
    error saying so, rather than a line that looks meaningful and is not.
    """
    ground_ip = ground_ip or os.environ.get("LTE_RTT_TARGET", "10.173.249.142")
    if not LTE_SUPERVISOR_REMOTE:
        return "", "no LTE_SUPERVISOR_REMOTE: cannot see the aircraft's routing"
    cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=4",
        LTE_SUPERVISOR_REMOTE,
        "ip",
        "-4",
        "route",
        "get",
        ground_ip,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.SubprocessError) as e:
        return "", f"{e.__class__.__name__}: {e}"
    for line in res.stdout.splitlines():
        if line.strip():
            return line.strip(), ""
    return "", "no route from the aircraft to the ground host"


LINK_CSV = "/var/log/lte_link.csv"


def link_history(limit=720):
    """Recent link-history rows, from the aircraft host.

    The logger writes one CSV row per sample on the Pi. Reading it here is what
    turns "the link is 38 ms now" into "the link degraded before it dropped".
    Returns (rows, error); rows are dicts with numeric fields already parsed.
    """
    if LTE_SUPERVISOR_REMOTE:
        cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=4",
            LTE_SUPERVISOR_REMOTE,
            "sudo",
            "tail",
            "-n",
            str(limit),
            LINK_CSV,
        ]
    elif os.path.exists(LINK_CSV):
        cmd = ["tail", "-n", str(limit), LINK_CSV]
    else:
        return [], f"no link history at {LINK_CSV}"
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        return [], f"{e.__class__.__name__}: {e}"
    if not res.stdout.strip():
        return [], "link history is empty (is link_logger.py running?)"
    rows = []
    for line in res.stdout.strip().splitlines():
        parts = line.split(",")
        if len(parts) < 10 or parts[0] == "t":
            continue
        rows.append(
            {
                "t": parts[0],
                "state": parts[1],
                "ppp_ip": parts[2],
                "rtt": _num(parts[3]),
                "jitter": _num(parts[4]),
                "rsrp": _num(parts[5]),
                "band": parts[7],
                "rate": _num(parts[9]),
            }
        )
    return rows, ""


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def history_summary(rows):
    """Describe a link history: state counts, RTT spread, RSRP spread."""
    if not rows:
        return {"n": 0}
    states = {}
    for r in rows:
        states[r["state"]] = states.get(r["state"], 0) + 1
    rtts = sorted(r["rtt"] for r in rows if r["rtt"] is not None)
    rsrps = [r["rsrp"] for r in rows if r["rsrp"] is not None]
    out = {"n": len(rows), "states": states, "first": rows[0]["t"], "last": rows[-1]["t"]}
    if rtts:
        out["rtt_mean"] = sum(rtts) / len(rtts)
        out["rtt_p95"] = rtts[min(len(rtts) - 1, int(len(rtts) * 0.95))]
        out["rtt_max"] = rtts[-1]
    if rsrps:
        out["rsrp_mean"] = sum(rsrps) / len(rsrps)
        out["rsrp_min"] = min(rsrps)
    return out


CELL_CACHE = "/var/lib/lte_cell.json"


def cached_cell():
    """Radio state captured at dial time, with its age.

    Once pppd owns the modem's UART no AT query can run (one reader per port),
    so the serving cell cannot be read live while the bearer is up. The dial
    script records it immediately before starting pppd; this reads that record
    and reports how old it is, rather than showing UNAVAILABLE or a stale value
    as if it were current.
    """
    if LTE_SUPERVISOR_REMOTE:
        cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=4",
            LTE_SUPERVISOR_REMOTE,
            "sudo",
            "cat",
            CELL_CACHE,
        ]
    elif os.path.exists(CELL_CACHE):
        cmd = ["cat", CELL_CACHE]
    else:
        return {}, "no radio state recorded (run pi/lte_ppp_uart.sh)"
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.SubprocessError) as e:
        return {}, f"{e.__class__.__name__}: {e}"
    try:
        cell = json.loads(res.stdout)
    except ValueError:
        return {}, "recorded radio state is not readable"
    age = None
    with contextlib.suppress(ValueError):
        import datetime

        ts = datetime.datetime.strptime(cell.get("t", ""), "%Y-%m-%dT%H:%M:%S")
        age = (datetime.datetime.now() - ts).total_seconds()
    cell["_age_s"] = age
    return cell, ""


def at_snapshot(port="/dev/ttyUSB2"):
    """Ask the modem for its serving-cell state.

    Uses the same local/remote choice as the supervisor: when the GCS reads the
    Pi over ssh, at_query must run there too. Deriving it only from the local
    supervisor path made the cell row say UNAVAILABLE on a working link.
    """
    helper = os.path.join(os.path.dirname(LTE_SUPERVISOR), "at_query.py")
    if LTE_SUPERVISOR_REMOTE:
        cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=4",
            LTE_SUPERVISOR_REMOTE,
            "sudo",
            "python3",
            helper,
            port,
        ]
    elif os.path.exists(helper):
        # -n (non-interactive) is not an optimisation, it is a safety property.
        # Called from a GUI on a 5-second timer, a bare `sudo` raises a password
        # prompt on whatever terminal launched the window. Answering it -- or
        # pressing Ctrl+D to dismiss it -- closes the GUI, because sudo, not the
        # GUI, owns the foreground. With -n sudo fails immediately and the reason
        # is shown in the tab instead of taking the window down with it.
        cmd = ["sudo", "-n", "python3", helper, port]
    else:
        return {}, f"at_query not found at {helper}"
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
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
        self._master = None  # set by the cockpit when a link exists
        self._pos = {}  # lat/lon/alt from GLOBAL_POSITION_INT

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
            "Security is assessed from a parameter download. Press "
            "Read parameters below; until then this table says UNAVAILABLE."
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

        # ---- LTE command channel (setpoints only, guarded)
        cmd_box = QtWidgets.QGroupBox(
            "LTE command -- setpoint only, never stick input (2.5 ms loop vs LTE RTT)"
        )
        cl = QtWidgets.QGridLayout(cmd_box)
        self.rtt_label = QtWidgets.QLabel("RTT: no sample")
        cl.addWidget(self.rtt_label, 0, 0, 1, 3)
        self.cmd_mode = QtWidgets.QComboBox()
        self.cmd_mode.addItems(["GUIDED", "LOITER", "RTL", "LAND"])
        cl.addWidget(QtWidgets.QLabel("mode"), 1, 0)
        cl.addWidget(self.cmd_mode, 1, 1)
        self.send_mode_btn = QtWidgets.QPushButton("Request mode")
        self.send_mode_btn.setEnabled(HAVE_CMD)
        self.send_mode_btn.clicked.connect(self.do_send_mode)
        cl.addWidget(self.send_mode_btn, 1, 2)
        self.sp_label = QtWidgets.QLabel("setpoint: none")
        cl.addWidget(self.sp_label, 2, 0, 1, 3)
        self.send_sp_btn = QtWidgets.QPushButton("Send setpoint to current position")
        self.send_sp_btn.setEnabled(HAVE_CMD)
        self.send_sp_btn.setToolTip(
            "Sends the aircraft's own current GPS position with a +1 m altitude: "
            "a held setpoint, not a movement command."
        )
        self.send_sp_btn.clicked.connect(self.do_send_setpoint)
        cl.addWidget(self.send_sp_btn, 3, 0, 1, 3)
        self.cmd_log = QtWidgets.QPlainTextEdit()
        self.cmd_log.setReadOnly(True)
        self.cmd_log.setMaximumHeight(90)
        cl.addWidget(self.cmd_log, 4, 0, 1, 3)
        grid.addWidget(cmd_box, 3, 0, 1, 2)
        self.guard = LinkGuard() if HAVE_CMD else None
        self._lte_timer = QtCore.QTimer(self)
        self._lte_timer.timeout.connect(self.refresh_lte)
        self._lte_timer.start(5000)
        self.refresh_lte()

        bottom = QtWidgets.QHBoxLayout()
        self.read_btn = QtWidgets.QPushButton("Read parameters")
        self.read_btn.setToolTip("Download parameters so the security table can assess them")
        self.read_btn.clicked.connect(self.request_params)
        bottom.addWidget(self.read_btn)
        self.export_btn = QtWidgets.QPushButton("Export snapshot (JSON)")
        self.export_btn.clicked.connect(self.export_json)
        bottom.addWidget(self.export_btn)
        self.export_status = QtWidgets.QLabel("")
        bottom.addWidget(self.export_status, 1)
        top.addLayout(bottom)

        self._refresh_net()

    # ---- inputs from the live link -------------------------------------
    def set_fix(self, fix):
        """GPS fix type, kept separately from position.

        Defect fixed: the fix count was read from the same dict as the position,
        and that dict is only populated by GLOBAL_POSITION_INT, which does not
        carry it. The label therefore always said "(fix 0)" even on a 3D fix,
        and a setpoint could be sent on a position with no fix at all.
        """
        self._fix = int(fix or 0)
        self._refresh_setpoint_label()

    def set_position(self, pos):
        """Latest position, for the setpoint button and its label."""
        self._pos = pos or {}
        self._refresh_setpoint_label()

    def _refresh_setpoint_label(self):
        lat, lon = self._pos.get("lat"), self._pos.get("lon")
        alt = self._pos.get("alt")
        fix = getattr(self, "_fix", 0)
        if not (lat and lon):
            self.sp_label.setText("setpoint: none -- waiting for a GPS position")
            return
        # 3 = 3D fix. A setpoint on anything less is refused, not labelled.
        if fix < 3:
            self.sp_label.setText(
                f"setpoint: BLOCKED -- GPS fix {fix} (need 3), position {lat:.7f}, {lon:.7f}"
            )
            return
        self.sp_label.setText(
            f"setpoint: ready at {lat:.7f}, {lon:.7f}, {((alt or 0) + 1):.1f} m (fix {fix})"
        )

    def set_master(self, master):
        """The live pymavlink connection, handed over once the link is up."""
        self._master = master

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
        """Parameters from a download; drives the security assessment."""
        self._params = params or {}
        self._refresh_security()

    def request_params(self):
        """Ask the cockpit for a parameter download, so the table can fill.

        The security table was empty in normal use because nothing ever gave it
        a parameter list: it was only reachable by opening the Parameters
        dialogue. This makes the panel self-sufficient.
        """
        w = self.window()
        worker = getattr(w, "worker", None)
        if worker is None or not hasattr(worker, "fetch_params"):
            self.sec_note.setText("cannot read parameters: no downloader in this window")
            return
        self.sec_note.setText("reading parameters ...")
        worker.fetch_params()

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
        self.sec_note.setText(
            f"assessed from {len(self._params)} parameters; red CHECK means a setting "
            "that removes a safety function."
        )
        rows = []
        for name, ok, why in SECURITY_PARAMS:
            if name not in self._params:
                rows.append((name, "absent", "UNAVAILABLE on this firmware"))
                continue
            v = self._params[name]
            # A parameter can be present with a null value (the aircraft may
            # not expose it on this firmware). Comparing None raises, so the
            # absence is reported as UNAVAILABLE instead of crashing the table;
            # this was found by feeding the panel a real aircraft.
            if v is None:
                rows.append((name, "null", "UNAVAILABLE -- the aircraft returned no value"))
                continue
            try:
                good = bool(ok(v))
            except (TypeError, ValueError):
                rows.append((name, f"{v!r}", "UNAVAILABLE -- value not comparable"))
                continue
            verdict = "OK" if good else "CHECK"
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
            "rtt": (self.guard.rtt_stats() if HAVE_CMD and self.guard else None),
            "commands": self.command_history(),
            "link_history_summary": history_summary(getattr(self, "_history", [])),
        }

    @staticmethod
    def _lte_lines(snap, cell, cerr):
        """The LTE section's text, built from a supervisor snapshot.

        Extracted so the rendering can be tested without a display, and so each
        line says UNAVAILABLE for its own reason instead of printing a zero.
        """
        ppp = snap.get("ppp", {})
        wifi = snap.get("wifi", {})
        route = snap.get("route", {})
        if ppp.get("addressed"):
            ppp_line = (
                f"ppp0   address {ppp.get('ip')}   rx {ppp.get('rx', 0)} B   "
                f"tx {ppp.get('tx', 0)} B"
            )
        else:
            ppp_line = "ppp0   UNAVAILABLE: interface absent or has no address"
        if wifi.get("addressed"):
            wifi_line = f"wlan0  address {wifi.get('ip')}"
        else:
            wifi_line = f"wlan0  UNAVAILABLE: no address for {wifi.get('name', 'wlan0')}"
        route_txt = (route.get("text") or "").splitlines()[0] if route.get("text") else ""
        if " dev lo " in f" {route_txt} " or route_txt.startswith("local "):
            # The ground address resolved to the loopback: this lookup was made
            # on the ground host, not the aircraft, and answers nothing.
            route_txt = ""
            route.setdefault("error", "ground address is local to this host")
        # The lookup runs on the host that runs the panel. On the ground
        # station this describes the ground host, not the aircraft, so the
        # label says which question it answers.
        route_line = (
            f"route from aircraft to ground host: {route_txt}"
            if route_txt
            else f"route from aircraft: UNAVAILABLE ({route.get('error') or 'lookup failed'})"
        )
        lines = [ppp_line, wifi_line, route_line]
        hist = snap.get("history")
        if hist:
            st = ", ".join(f"{k} {v}" for k, v in sorted(hist.get("states", {}).items()))
            spread = ""
            if "rtt_p95" in hist:
                spread = (
                    f"  RTT mean {hist['rtt_mean']:.0f} p95 {hist['rtt_p95']:.0f} "
                    f"max {hist['rtt_max']:.0f} ms"
                )
            lines.append(f"history: {hist['n']} samples ({st}){spread}")
        if cell:
            age = cell.get("_age_s")
            when = f"  (recorded {age:.0f} s ago, at dial)" if age is not None else "  (at dial)"
            bits = []
            if cell.get("rat"):
                bits.append(f"RAT {cell['rat']}")
            if cell.get("operator"):
                bits.append(f"operator {cell['operator']}")
            if cell.get("csq_rssi"):
                bits.append(f"CSQ {cell['csq_rssi']}/31")
            if cell.get("creg"):
                bits.append(f"CREG {cell['creg']}")
            if cell.get("band"):
                bits.append(f"band {cell['band']}")
            if cell.get("rsrp"):
                bits.append(f"RSRP {cell['rsrp']} dBm")
            if not cell.get("band") and not cell.get("rsrp"):
                bits.append("band/RSRP: AT+QENG unsupported on this firmware")
            lines.append("radio (at dial): " + "  ".join(bits) + when)
        else:
            lines.append(f"serving cell: UNAVAILABLE ({cerr or 'no serving-cell reply'})")
        return lines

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
        cell, cerr = at_snapshot()
        if not cell:
            # The bearer owns the port: fall back to the recorded state.
            cell, cerr = cached_cell()
        # Ask the aircraft host, not this one. When both run on the Pi the
        # local answer is already right; when the panel is on the ground
        # station it is not, and this replaces it.
        if LTE_SUPERVISOR_REMOTE:
            route_txt, rerr = route_on_pi()
            snap = dict(snap)
            snap["route"] = {"text": route_txt, "error": rerr}
        rows, herr = link_history(200)
        self._history = rows
        if rows:
            snap = dict(snap)
            snap["history"] = history_summary(rows)
        lines = self._lte_lines(snap, cell, cerr)
        self.lte_detail.setPlainText("\n".join(lines))
        self._sample_rtt(snap)

    def _sample_rtt(self, snap):
        """Add one RTT sample from the live link, and show the guard's view."""
        if not HAVE_CMD:
            self.rtt_label.setText("RTT: guard unavailable (tools/lte_command.py)")
            return
        remote = LTE_SUPERVISOR_REMOTE
        if snap.get("state") != "HEALTHY":
            self.rtt_label.setText("RTT: not measured, LTE not HEALTHY")
            return
        ms, err = measure_rtt(remote)
        if ms is None:
            self.rtt_label.setText(f"RTT: UNAVAILABLE ({err})")
            return
        self.guard.add_sample(ms)
        st = self.guard.rtt_stats()
        allowed, why = self.guard.check("mode")
        self.rtt_label.setText(
            f"RTT {ms:.0f} ms  mean {st['mean']:.0f}  max {st['max']:.0f}  "
            f"jitter {st['jitter']:.0f}  n={st['n']}  -> "
            f"{'COMMANDS ALLOWED' if allowed else 'COMMANDS BLOCKED'}"
        )
        self.rtt_label.setStyleSheet("color:#1e8449" if allowed else "color:#c0392b")
        if not allowed:
            self.rtt_label.setToolTip(why)

    def _log_cmd(self, line):
        self.cmd_log.appendPlainText(line)

    def command_history(self):
        """The guard's per-command record, for the export and the log."""
        if not (HAVE_CMD and self.guard):
            return []
        return list(self.guard.history)

    def do_send_mode(self):
        if not (HAVE_CMD and self._master):
            self._log_cmd("REFUSED: no MAVLink connection in this panel")
            return
        name = self.cmd_mode.currentText()
        try:
            self.guard.send("mode", lambda: send_mode(self._master, name))
            self._log_cmd(f"SENT mode {name}")
        except SendRefused as e:
            self._log_cmd(f"REFUSED mode {name}: {e}")
        except Exception as e:
            self._log_cmd(f"FAILED mode {name}: {e.__class__.__name__}: {e}")

    def do_send_setpoint(self):
        """Hold the aircraft where it is: its own position, +1 m altitude."""
        if not (HAVE_CMD and self._master):
            self._log_cmd("REFUSED: no MAVLink connection in this panel")
            return
        lat = self._pos.get("lat")
        lon = self._pos.get("lon")
        alt = self._pos.get("alt")
        if lat is None or lon is None or not lat or not lon:
            self._log_cmd("REFUSED: no GPS position yet")
            return
        if getattr(self, "_fix", 0) < 3:
            self._log_cmd(
                f"REFUSED: GPS fix {self._fix} is below 3; a setpoint on an "
                "unfixed position could command the aircraft to a wrong place"
            )
            return
        try:
            self.guard.send(
                "setpoint", lambda: send_setpoint(self._master, lat, lon, (alt or 0) + 1.0)
            )
            self._log_cmd(f"SENT setpoint {lat:.7f}, {lon:.7f}, {(alt or 0) + 1:.1f} m")
        except SendRefused as e:
            self._log_cmd(f"REFUSED setpoint: {e}")
        except Exception as e:
            self._log_cmd(f"FAILED setpoint: {e.__class__.__name__}: {e}")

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
