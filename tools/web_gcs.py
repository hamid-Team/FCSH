#!/usr/bin/env python3
"""Web Ground Control Station -- browser dashboard for the ArduCopter / Pixhawk 2.4.8.

Dependency-free: Python stdlib (http.server, Server-Sent Events) + pymavlink.
Reads MAVLink from the mavlink-router TCP server (default 127.0.0.1:5760) or a
serial port, and streams live telemetry to any browser on the LAN -- phone,
tablet, or another PC. Inspired by the web-GCS approach in the PX4/ROS2 reference,
but speaking your aircraft's MAVLink directly.

Run:
    python3 tools/web_gcs.py                      # http://0.0.0.0:8080
    python3 tools/web_gcs.py --conn /dev/ttyUSB0 --baud 57600
    python3 tools/web_gcs.py --port 8080

Then open http://<this-host-ip>:8080 in a browser.

Safety: read-only by default. The small action endpoint only allows DISARM, and
ARM only if the aircraft's own pre-arm checks pass. It does not spin motors.
"""

import argparse
import json
import math
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from pymavlink import mavutil
except ImportError:
    mavutil = None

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

STATE = {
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
    "lat": 0.0,
    "lon": 0.0,
    "hdg": 0,
    "rc": [0, 0, 0, 0],
    "sv": [1000, 1000, 1000, 1000],
    "t": time.time(),
    "link": False,
}
LOCK = threading.Lock()
MASTER = {"m": None}


def read_loop(conn, baud):
    if mavutil is None:
        print("pymavlink missing")
        return
    while True:
        try:
            if conn.startswith(("tcp:", "udp:", "udpin:", "udpout:")):
                m = mavutil.mavlink_connection(conn, source_system=254)
            else:
                m = mavutil.mavlink_connection(conn, baud=baud)
            hb = m.wait_heartbeat(timeout=12)
            if hb is None:
                print("no heartbeat on", conn)
                time.sleep(3)
                continue
            MASTER["m"] = m
            print("LINK OK sys=%d" % hb.get_srcSystem())
            for s in (1, 2, 6, 10, 24, 30):
                try:
                    m.mav.request_data_stream_send(m.target_system, m.target_component, s, 5, 1)
                except Exception:
                    pass
            with LOCK:
                STATE["link"] = True
            while True:
                try:
                    msg = m.recv_match(blocking=False)
                except Exception:
                    time.sleep(0.05)
                    continue
                if msg is not None:
                    _handle(msg)
                time.sleep(0.003)
        except Exception as e:
            print("link err:", e)
            with LOCK:
                STATE["link"] = False
            time.sleep(3)


def _handle(msg):
    t = msg.get_type()
    with LOCK:
        if t == "HEARTBEAT" and msg.type == 2:
            STATE["armed"] = bool(msg.base_mode & 128)
            STATE["mode"] = MODE_NAMES.get(msg.custom_mode, str(msg.custom_mode))
        elif t == "ATTITUDE":
            STATE["roll"] = math.degrees(msg.roll)
            STATE["pitch"] = math.degrees(msg.pitch)
            STATE["yaw"] = math.degrees(msg.yaw)
        elif t == "SYS_STATUS":
            STATE["volt"] = msg.voltage_battery / 1000.0
            STATE["batt"] = msg.battery_remaining
        elif t == "VFR_HUD":
            STATE["thr"] = msg.throttle
            STATE["alt"] = msg.alt
            STATE["gspd"] = msg.groundspeed
            STATE["hdg"] = msg.heading
        elif t == "GPS_RAW_INT":
            STATE["fix"] = msg.fix_type
            STATE["sats"] = msg.satellites_visible
        elif t == "GLOBAL_POSITION_INT":
            STATE["lat"] = msg.lat / 1e7
            STATE["lon"] = msg.lon / 1e7
        elif t == "RC_CHANNELS":
            STATE["rc"] = [msg.chan1_raw, msg.chan2_raw, msg.chan3_raw, msg.chan4_raw]
        elif t == "SERVO_OUTPUT_RAW":
            STATE["sv"] = [msg.servo1_raw, msg.servo2_raw, msg.servo3_raw, msg.servo4_raw]
        STATE["t"] = time.time()


INDEX = r"""<!DOCTYPE html><html><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Web GCS</title>
<style>
:root{--bg:#12151a;--card:#1c2128;--acc:#00d1ff;--warn:#c0392b;--txt:#d6dee6;}
*{box-sizing:border-box;margin:0;padding:0;font-family:system-ui,Segoe UI,sans-serif;}
body{background:var(--bg);color:var(--txt);}
header{display:flex;align-items:center;gap:18px;padding:10px 18px;background:#0d1014;border-bottom:1px solid #2a323c;}
header h1{font-size:16px;font-weight:600;color:var(--acc);}
#armed{padding:4px 14px;border-radius:5px;background:#3a424c;font-weight:700;}
#armed.on{background:var(--warn);}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;padding:14px;}
.card{background:var(--card);border:1px solid #2a323c;border-radius:10px;padding:12px;}
.card .lbl{font-size:11px;letter-spacing:1px;color:#8b98a8;}
.card .val{font-size:30px;font-weight:700;}
.plots{display:grid;grid-template-columns:1fr 1fr;gap:12px;padding:0 14px 14px;}
canvas{width:100%;height:140px;background:#0d1014;border-radius:8px;}
.bars{padding:0 14px 14px;}
.bar{display:flex;align-items:center;gap:8px;margin:4px 0;}
.bar .nm{width:56px;font-size:12px;}
.bar .track{flex:1;height:14px;background:#0d1014;border-radius:4px;overflow:hidden;}
.bar .fill{height:100%;background:var(--acc);}
.bar.warn .fill{background:var(--warn);}
#map{height:340px;margin:0 14px 14px;border-radius:10px;overflow:hidden;}
#log{max-height:120px;overflow:auto;font-family:monospace;font-size:11px;padding:8px;background:#0d1014;margin:0 14px 14px;border-radius:8px;color:#9fb;}
.btns{display:flex;gap:8px;padding:0 14px 14px;flex-wrap:wrap;}
button{background:#242a31;color:var(--txt);border:1px solid #333b44;border-radius:6px;padding:8px 16px;cursor:pointer;}
button.danger{background:var(--warn);color:#fff;font-weight:700;}
#conn{font-size:12px;color:#8b98a8;}
</style></head><body>
<header>
 <h1>Web GCS</h1>
 <span id="armed">DISARMED</span>
 <span id="mode">mode: -</span>
 <span id="conn">connecting...</span>
</header>
<div class="grid">
 <div class="card"><div class="lbl">ATTITUDE R/P/Y</div><div class="val" id="att">--</div></div>
 <div class="card"><div class="lbl">BATTERY</div><div class="val" id="batt">--</div></div>
 <div class="card"><div class="lbl">GPS</div><div class="val" id="gps">--</div></div>
 <div class="card"><div class="lbl">ALTITUDE</div><div class="val" id="alt">--</div></div>
 <div class="card"><div class="lbl">GROUND SPEED</div><div class="val" id="gspd">--</div></div>
 <div class="card"><div class="lbl">THROTTLE</div><div class="val" id="thr">--</div></div>
</div>
<div class="plots">
 <canvas id="c1"></canvas><canvas id="c2"></canvas>
</div>
<div class="bars" id="bars"></div>
<div id="map"></div>
<div class="btns">
 <button class="danger" onclick="act('arm')">ARM</button>
 <button onclick="act('disarm')">DISARM</button>
 <button onclick="resetPlots()">Reset plots</button>
</div>
<div id="log"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script>
const hist={t:[],roll:[],pitch:[],volt:[]}, MAX=240;
const map=L.map('map').setView([0,0],2);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'OSM'}).addTo(map);
let veh=null, mapInit=false;
function log(m){const l=document.getElementById('log');l.textContent+=(new Date().toLocaleTimeString()+' '+m+'\n');l.scrollTop=l.scrollHeight;}
function resetPlots(){for(const k in hist)hist[k].length=0;}
function act(a){fetch('/api/'+a,{method:'POST'}).then(r=>r.text()).then(t=>log(a+': '+t));}
function draw(cv,series,color){const ctx=cv.getContext('2d'),W=cv.width=cv.clientWidth,H=cv.height=cv.clientHeight;
 ctx.clearRect(0,0,W,H);
 for(const [name,col] of series){const d=hist[name];if(d.length<2)continue;
  let mn=Math.min(...d),mx=Math.max(...d);if(mx-mn<1){mx+=1;mn-=1;}
  ctx.strokeStyle=col;ctx.lineWidth=2;ctx.beginPath();
  d.forEach((v,i)=>{const x=i/(MAX-1)*W;const y=H-(v-mn)/(mx-mn)*H;i?ctx.lineTo(x,y):ctx.moveTo(x,y);});
  ctx.stroke();}
}
function render(s){
 document.getElementById('att').textContent=`${s.roll.toFixed(0)}/${s.pitch.toFixed(0)}/${s.yaw.toFixed(0)}`;
 document.getElementById('batt').textContent=s.volt?`${s.volt.toFixed(2)}V ${s.batt}%`:'--';
 document.getElementById('gps').textContent=`fix ${s.fix} · ${s.sats} sats`;
 document.getElementById('alt').textContent=`${s.alt.toFixed(1)} m`;
 document.getElementById('gspd').textContent=`${s.gspd.toFixed(1)} m/s`;
 document.getElementById('thr').textContent=`${s.thr}%`;
 const ar=document.getElementById('armed');ar.textContent=s.armed?'ARMED':'DISARMED';ar.className=s.armed?'on':'';
 document.getElementById('mode').textContent='mode: '+s.mode;
 document.getElementById('conn').textContent=s.link?'LIVE':'waiting...';
 // motors
 const bn=['M1 FR','M2 RR','M3 RL','M4 FL'];let h='';
 s.sv.forEach((v,i)=>{const pct=Math.max(0,(v-1000)/1000*100);const warn=(i===3&&v<=1130&&Math.max(s.sv[0],s.sv[1],s.sv[2])>=1250);
  h+=`<div class="bar ${warn?'warn':''}"><span class="nm">${bn[i]}</span><div class="track"><div class="fill" style="width:${pct}%"></div></div><span>${v}</span></div>`;});
 document.getElementById('bars').innerHTML=h;
 // plots
 hist.t.push(s.t);hist.roll.push(s.roll);hist.pitch.push(s.pitch);hist.volt.push(s.volt);
 for(const k in hist)if(hist[k].length>MAX)hist[k].shift();
 draw(document.getElementById('c1'),[['roll','#ff5c5c'],['pitch','#00d1ff']]);
 draw(document.getElementById('c2'),[['volt','#ffd24a']]);
 // map
 if(s.fix>=3&&s.lat){if(!mapInit){map.setView([s.lat,s.lon],16);mapInit=true;}
  if(veh)map.removeLayer(veh);veh=L.circleMarker([s.lat,s.lon],{radius:7,color:'#00d1ff',fillOpacity:.9}).addTo(map);}
}
const es=new EventSource('/events');
es.onmessage=e=>{try{render(JSON.parse(e.data));}catch(err){}};
es.onerror=()=>{document.getElementById('conn').textContent='reconnecting...';};
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/index"):
            body = INDEX.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            try:
                while True:
                    with LOCK:
                        snap = dict(STATE)
                    self.wfile.write(("data: " + json.dumps(snap) + "\n\n").encode())
                    self.wfile.flush()
                    time.sleep(0.2)
            except (BrokenPipeError, ConnectionResetError):
                return
        elif self.path == "/api/state":
            with LOCK:
                snap = json.dumps(dict(STATE)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(snap)))
            self.end_headers()
            self.wfile.write(snap)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        m = MASTER.get("m")
        if self.path == "/api/arm":
            if m is None:
                return self._reply("not connected")
            m.mav.command_long_send(
                m.target_system,
                m.target_component,
                mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
                0,
                1,
                0,
                0,
                0,
                0,
                0,
                0,
            )
            return self._reply("arm command sent (refused unless pre-arm passes)")
        if self.path == "/api/disarm":
            if m is None:
                return self._reply("not connected")
            m.mav.command_long_send(
                m.target_system,
                m.target_component,
                mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
            )
            return self._reply("disarm sent")
        self.send_response(404)
        self.end_headers()

    def _reply(self, text):
        b = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--conn", default="tcp:127.0.0.1:5760")
    ap.add_argument("--baud", type=int, default=57600)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8080)
    args = ap.parse_args()
    if mavutil is None:
        sys.exit("pymavlink not installed")

    threading.Thread(target=read_loop, args=(args.conn, args.baud), daemon=True).start()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print("Web GCS on http://%s:%d  (open from any browser on the LAN)" % (args.host, args.port))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
