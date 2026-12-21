"""Mode and parameter control over the LTE link, in a Mission Planner-style table.

Interface reference
-------------------
The layout follows **Mission Planner's Full Parameter List** (C#/WinForms,
ArduPilot/ardupilot repo): a flat table of name | value, a filter box above it,
and an editable value cell. Two behaviours are taken from other projects
because Mission Planner's own is weaker than this link needs:

* **read-back confirmation** as in MAVProxy (`param set <name> <v>` prints the
  aircraft's value before returning) and QGroundControl (which confirms a write
  from the echoed value rather than assuming success). Here nothing is reported
  as written until the aircraft has been re-read and the value compared.  This
  firmware silently ignores a REAL32 PARAM_SET (thesis Ch. 17), so "Sent" is not
  evidence and this panel never says it;
* **typed writes**: MAV_PARAM_TYPE_INT32 rather than REAL32, because that is the
  only type this airframe honours.

Every write goes through tools/param_policy.py, which refuses families that
could make the aircraft unflyable (motor mapping, frame type, sensor
calibration, serial configuration, board orientation). Read-only parameters can
still be browsed: the panel shows what the aircraft says, and says *why* a value
cannot be changed here rather than hiding the row.

What this panel deliberately does not do
----------------------------------------
It does not arm, change mode by editing a parameter, or write while the LTE
guard has no RTT measurement. Mode requests reuse the guarded path from
lte_command.py so there is one rule about commands over LTE, not two.
"""

import time

from PyQt5 import QtCore, QtGui, QtWidgets

try:
    import param_policy as policy

    HAVE_POLICY = True
except Exception:
    HAVE_POLICY = False


def _mav_type_int32():
    """ArduPilot's MAV_PARAM_TYPE_INT32, without importing pymavlink here."""
    return 6


class LteControlTab(QtWidgets.QWidget):
    """Mode request + parameter editor for the LTE link."""

    def __init__(self, guard=None, parent=None):
        super().__init__(parent)
        self.guard = guard
        self._master = None
        self._params = {}
        self._rows = []  # (row, name)
        self._build()

    # ---- construction ---------------------------------------------------
    def _build(self):
        top = QtWidgets.QVBoxLayout(self)
        title = QtWidgets.QLabel("LTE control -- mode requests and flight parameters")
        f = title.font()
        f.setBold(True)
        title.setFont(f)
        top.addWidget(title)

        warn = QtWidgets.QLabel(
            "Writes are refused unless the aircraft echoes the new value. "
            "Motor mapping, frame type, sensor calibration, serial configuration "
            "and board orientation are read-only here by policy."
        )
        warn.setWordWrap(True)
        warn.setStyleSheet("color:#a04000")
        top.addWidget(warn)

        # ---- mode
        mode_row = QtWidgets.QHBoxLayout()
        mode_row.addWidget(QtWidgets.QLabel("mode"))
        self.mode_box = QtWidgets.QComboBox()
        self.mode_box.addItems(["GUIDED", "LOITER", "RTL", "LAND"])
        mode_row.addWidget(self.mode_box)
        self.mode_btn = QtWidgets.QPushButton("Request mode")
        self.mode_btn.clicked.connect(self.request_mode)
        mode_row.addWidget(self.mode_btn)
        self.rtt_lbl = QtWidgets.QLabel("RTT: no guard")
        mode_row.addWidget(self.rtt_lbl, 1)
        top.addLayout(mode_row)

        # ---- parameters
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("filter by name (e.g. FENCE, RTL_, ATC_RAT) ...")
        self.search.textChanged.connect(self._filter)
        top.addWidget(self.search)

        self.table = QtWidgets.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["parameter", "value", "writable", "why"])
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(3, QtWidgets.QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._edit)
        top.addWidget(self.table, 1)

        self.status = QtWidgets.QLabel("no parameter download yet")
        self.status.setWordWrap(True)
        top.addWidget(self.status)

        btn_row = QtWidgets.QHBoxLayout()
        self.reload_btn = QtWidgets.QPushButton("Read parameters from aircraft")
        self.reload_btn.clicked.connect(self.request_params)
        btn_row.addWidget(self.reload_btn)
        btn_row.addStretch(1)
        top.addLayout(btn_row)

        # Keep the RTT readout live. Previously it only updated when a mode was
        # requested, so the panel said "no guard" long after the link was measured.
        self._rtt_timer = QtCore.QTimer(self)
        self._rtt_timer.timeout.connect(self._refresh_rtt)
        self._rtt_timer.start(4000)
        self._refresh_rtt()

    # ---- wiring ---------------------------------------------------------
    def set_master(self, master):
        self._master = master

    def set_guard(self, guard):
        self.guard = guard

    def request_params(self):
        """Ask the cockpit's worker for a parameter download."""
        w = self.window()
        worker = getattr(w, "worker", None)
        if worker is None or not hasattr(worker, "fetch_params"):
            self.status.setText("cannot read: no parameter downloader in this window")
            return
        self.status.setText("reading parameters from the aircraft ...")
        worker.fetch_params()

    def set_params(self, params):
        """Receive a parameter download and render it."""
        if params is None:
            return
        if not params:
            self.status.setText(
                "no parameters received -- the link is not ready or the read was "
                "interrupted. Press Read parameters again once LINK OK appears."
            )
            return
        self._params = dict(params or {})
        rows = sorted(self._params.items())
        self.table.setRowCount(len(rows))
        self._rows = []
        for i, (name, value) in enumerate(rows):
            if HAVE_POLICY:
                allowed, why = policy.family_reason(name)
            else:
                allowed, why = False, "policy module missing: read-only"
            self.table.setItem(i, 0, QtWidgets.QTableWidgetItem(name))
            self.table.setItem(i, 1, QtWidgets.QTableWidgetItem(f"{value:g}"))
            w_item = QtWidgets.QTableWidgetItem("yes" if allowed else "read-only")
            if not allowed:
                w_item.setForeground(QtGui.QBrush(QtGui.QColor("#888")))
            self.table.setItem(i, 2, w_item)
            self.table.setItem(i, 3, QtWidgets.QTableWidgetItem(why))
            self._rows.append((i, name))
        # Re-apply the filter the operator already typed. The first version only
        # filtered on textChanged, so a filter entered BEFORE the download left
        # every row hidden -- it looked like the read had failed.
        self._filter(self.search.text())
        writable = sum(1 for n in self._params if HAVE_POLICY and policy.family_reason(n)[0])
        self.status.setText(
            f"{len(self._params)} parameters read; {writable} writable over LTE. "
            "Double-click a writable value to change it."
        )
        self._filter(self.search.text())

    # ---- editing --------------------------------------------------------
    def _filter(self, text):
        t = text.upper()
        for row, name in self._rows:
            self.table.setRowHidden(row, t not in name.upper())

    def _read(self, names):
        """Read specific parameters back through the live connection."""
        out = {}
        if self._master is None:
            return out
        m = self._master
        deadline = time.time() + 6.0
        pending = list(names)
        while pending and time.time() < deadline:
            try:
                m.mav.param_request_read_send(
                    m.target_system, m.target_component, pending[0].encode(), -1
                )
            except Exception:
                break
            x = m.recv_match(type="PARAM_VALUE", blocking=True, timeout=1.5)
            if x is None:
                continue
            name = (
                x.param_id.rstrip("\x00")
                if isinstance(x.param_id, str)
                else x.param_id.rstrip(b"\x00").decode()
            )
            if name in pending:
                out[name] = float(x.param_value)
                pending.remove(name)
        return out

    def _write(self, name, value):
        """Send PARAM_SET as INT32, the only type this firmware honours."""
        self._master.mav.param_set_send(
            self._master.target_system,
            self._master.target_component,
            name.encode(),
            int(round(value)),
            _mav_type_int32(),
        )

    def _edit(self, row, col):
        if col != 1:
            return
        name = self.table.item(row, 0).text()
        cur = self.table.item(row, 1).text()
        if not HAVE_POLICY:
            QtWidgets.QMessageBox.warning(self, "No policy", "param_policy.py missing; read-only.")
            return
        allowed, why = policy.family_reason(name)
        if not allowed:
            QtWidgets.QMessageBox.information(self, f"{name} is read-only", why)
            return
        if self._master is None:
            QtWidgets.QMessageBox.warning(self, "No link", "No aircraft connection.")
            return

        txt, ok = QtWidgets.QInputDialog.getText(
            self, f"Set {name}", f"{name}\ncurrent {cur}\nnew value:", text=cur
        )
        if not ok:
            return
        try:
            value = float(txt)
        except ValueError:
            QtWidgets.QMessageBox.warning(self, "Not a number", f"{txt!r}")
            return

        try:
            seen = policy.write_verified(
                name,
                value,
                set_fn=self._write,
                read_fn=lambda n: self._read([n]).get(n),
                attempts=3,
            )
        except policy.WriteRefused as e:
            self.status.setText(str(e))
            self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(f"{cur}"))
            QtWidgets.QMessageBox.warning(
                self,
                "Write not confirmed",
                f"{e}\n\nThe aircraft is unchanged. Not retried silently.",
            )
            return
        except Exception as e:  # link died mid-write
            self.status.setText(f"write failed: {e.__class__.__name__}: {e}")
            return

        self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(f"{seen:g}"))
        self.status.setText(
            f"{name} = {seen:g} confirmed by read-back at {time.strftime('%H:%M:%S')}"
        )

    def _refresh_rtt(self):
        if self.guard is None:
            self.rtt_lbl.setText("RTT: no guard")
            return
        st = self.guard.rtt_stats()
        if not st:
            self.rtt_lbl.setText("RTT: waiting for a sample")
            return
        ok, why = self.guard.check("mode")
        self.rtt_lbl.setText(
            f"RTT mean {st['mean']:.0f} ms · max {st['max']:.0f} · n={st['n']} · "
            f"{'ALLOWED' if ok else 'BLOCKED'}"
        )
        self.rtt_lbl.setStyleSheet("color:#1e8449" if ok else "color:#c0392b")
        self.rtt_lbl.setToolTip(why)

    # ---- mode -----------------------------------------------------------
    def request_mode(self):
        if self.guard is None:
            self.rtt_lbl.setText("RTT: no guard -- mode request disabled")
            return
        st = self.guard.rtt_stats()
        if not st:
            self.rtt_lbl.setText("RTT: not measured -- refusing")
            return
        self.rtt_lbl.setText(f"RTT mean {st['mean']:.0f} ms, max {st['max']:.0f} ms, n={st['n']}")
        allowed, why = self.guard.check("mode")
        if not allowed:
            self.status.setText(f"mode refused: {why}")
            return
        if self._master is None:
            self.status.setText("mode refused: no aircraft connection")
            return
        try:
            from lte_command import send_mode

            self.guard.send("mode", lambda: send_mode(self._master, self.mode_box.currentText()))
            self.status.setText(f"mode {self.mode_box.currentText()} requested")
        except Exception as e:
            self.status.setText(f"mode failed: {e}")
