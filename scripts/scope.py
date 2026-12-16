#!/usr/bin/env python3
"""Signal scope for replayed CSI frames: Signal display — not body tracking. No pose, no identity, no image.

Local, read-only diagnostic oscilloscope for replayed amplitude (and
optional phase) rows while calibrating gates G2/G3. It shows raw signal
traces only, so an empty room, a fan, and a walk-in can be eyeballed as
signals. It draws no body, pose, skeleton, or camera view, and nothing
it shows is evidence of presence by itself — scoring stays with the
receiver and the gate scripts.

Serving uses a self-polling fetch endpoint (/data.json) rather than
SSE: polling is stateless, needs no long-lived per-client threads,
and shuts down cleanly on Ctrl-C. Replay or follow only — this file owns
no UDP listener; csi_receiver.py (or the RavenScope CSI backend) owns UDP.

Usage:
  python3 scripts/scope.py --replay frames.jsonl
  python3 scripts/scope.py --replay frames.jsonl --port 8765 --bind 127.0.0.1
  python3 scripts/scope.py --replay frames.jsonl --loop
  python3 scripts/scope.py --follow live.jsonl
Prints the bound address to stderr. Ctrl-C stops playback and serving.
"""

import argparse
import collections
import ipaddress
import json
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DISCLAIMER = "Signal display — not body tracking. No pose, no identity, no image."
DEFAULT_CAPACITY = 1200
DEFAULT_MAX_POINTS = 800


class RingBuffer:
    """Bounded frame buffer: oldest frames drop off, order preserved."""

    def __init__(self, capacity=DEFAULT_CAPACITY):
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = int(capacity)
        self._frames = collections.deque(maxlen=self.capacity)

    def append(self, frame):
        self._frames.append(frame)

    def extend(self, frames):
        for frame in frames:
            self.append(frame)

    def clear(self):
        self._frames.clear()

    def snapshot(self):
        return list(self._frames)

    def __len__(self):
        return len(self._frames)


def _epoch(v):
    """Epoch float from a number, numeric string, or ISO8601 string."""
    if isinstance(v, bool):
        raise ValueError("bool is not a timestamp")
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        try:
            return float(s)
        except ValueError:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
    raise ValueError(f"unsupported timestamp {v!r}")


def _float_list(v, name):
    if not isinstance(v, list) or not v:
        raise ValueError(f"{name} must be a non-empty list")
    out = []
    for x in v:
        if isinstance(x, bool) or not isinstance(x, (int, float)):
            raise ValueError(f"{name} entries must be numbers")
        out.append(float(x))
    return out


_ON_WORDS = {"present", "on", "true", "1"}
_OFF_WORDS = {"absent", "off", "false", "0"}


def _normalize_state(row):
    """Receiver state label ON/OFF from a row, or None when absent.

    Accepts state/presence_state strings (present/absent/on/off/...),
    a boolean presence field, or a boolean on field.
    """
    for key in ("state", "presence_state"):
        if key in row and row[key] is not None:
            v = row[key]
            if isinstance(v, bool):
                return "ON" if v else "OFF"
            s = str(v).strip().lower()
            if s in _ON_WORDS:
                return "ON"
            if s in _OFF_WORDS:
                return "OFF"
            return str(v).strip().upper()
    for key in ("presence", "on"):
        if key in row and row[key] is not None:
            return "ON" if row[key] else "OFF"
    return None


def normalize_row(row):
    """One replay row -> normalized frame dict (raises ValueError/KeyError)."""
    if not isinstance(row, dict):
        raise ValueError("row must be a JSON object")
    amplitudes = _float_list(row["amplitudes"], "amplitudes")
    phases = None
    if row.get("phases") is not None:
        phases = _float_list(row["phases"], "phases")
        if len(phases) != len(amplitudes):
            raise ValueError("phases length must match amplitudes")
    rssi = row.get("rssi")
    noise = row.get("noise", row.get("noise_floor"))
    return {
        "ts": _epoch(row["ts"]),
        "node_id": row.get("node_id", 0),
        "amplitudes": amplitudes,
        "phases": phases,
        "rssi": float(rssi)
        if isinstance(rssi, (int, float)) and not isinstance(rssi, bool)
        else None,
        "noise": float(noise)
        if isinstance(noise, (int, float)) and not isinstance(noise, bool)
        else None,
        "state": _normalize_state(row),
    }


def load_replay(path):
    """Load amplitudes JSONL ({ts,node_id,amplitudes[,rssi,phases,state]})."""
    frames = []
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            frames.append(normalize_row(json.loads(line)))
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"line {i}: malformed replay row ({exc})") from exc
    return frames


def downsample(seq, max_points):
    """At most max_points items, preserving first/last (indices evenly spaced)."""
    items = list(seq)
    if max_points <= 0:
        raise ValueError("max_points must be positive")
    if len(items) <= max_points or max_points == 1:
        return items[:1] if max_points == 1 and items else items
    if len(items) <= max_points:
        return items
    last = len(items) - 1
    out = [items[round(i * last / (max_points - 1))] for i in range(max_points)]
    return out


def build_state_band(frames):
    """Collapse consecutive equal ON/OFF labels into labeled intervals.

    Frames without a state are skipped. Each interval:
    {state, label, start_ts, end_ts, count}.
    """
    band = []
    for frame in frames:
        state = frame.get("state")
        if state is None:
            continue
        ts = float(frame["ts"])
        if band and band[-1]["state"] == state:
            band[-1]["end_ts"] = ts
            band[-1]["count"] += 1
        else:
            band.append(
                {
                    "state": state,
                    "label": state,
                    "start_ts": ts,
                    "end_ts": ts,
                    "count": 1,
                }
            )
    return band


def frame_stats(frames):
    """Numeric readout values for the latest snapshot."""
    if not frames:
        return {
            "count": 0,
            "row_rate": None,
            "first_ts": None,
            "last_ts": None,
            "node_id": None,
            "rssi": None,
            "noise": None,
            "n_subcarriers": 0,
        }
    first, last = frames[0], frames[-1]
    span = float(last["ts"]) - float(first["ts"])
    rate = (len(frames) - 1) / span if span > 0 and len(frames) > 1 else None
    return {
        "count": len(frames),
        "row_rate": rate,
        "first_ts": float(first["ts"]),
        "last_ts": float(last["ts"]),
        "node_id": last.get("node_id"),
        "rssi": last.get("rssi"),
        "noise": last.get("noise"),
        "n_subcarriers": len(last.get("amplitudes") or []),
    }


def snapshot_payload(frames, max_points=DEFAULT_MAX_POINTS):
    """JSON-able payload for /data.json and the embedded initial data."""
    frames = list(frames)
    return {
        "frames": downsample(frames, max_points),
        "state_band": build_state_band(frames),
        "stats": frame_stats(frames),
    }


_PAGE_HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Signal display — not body tracking. No pose, no identity, no image. · CSI scope</title>
<style>
:root{--bg:#101418;--panel:#161c22;--line:#2a333d;--text:#d6dde3;--muted:#8a97a3;--accent:#4fb3a9;--amber:#d8a441}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;padding:16px 20px 28px}
.disclaimer{border:1px solid var(--amber);color:var(--amber);padding:10px 14px;font-size:15px;font-weight:700;letter-spacing:.02em;background:var(--panel)}
h1{font-size:15px;margin:14px 0 4px;font-weight:600}
.sub{color:var(--muted);font-size:12px;margin:0 0 10px}
#readout{white-space:pre-wrap;background:var(--panel);border:1px solid var(--line);padding:8px 12px;font-size:13px;margin:0 0 14px;overflow-x:auto}
section{background:var(--panel);border:1px solid var(--line);margin:0 0 14px;padding:10px 12px 12px}
h2{font-size:12px;margin:0 0 8px;color:var(--muted);font-weight:600;letter-spacing:.08em}
canvas{display:block;width:100%;background:#0b0f13;border:1px solid var(--line)}
footer{color:var(--muted);font-size:12px}
</style>
</head>
<body>
<header>
<div class="disclaimer">Signal display — not body tracking. No pose, no identity, no image.</div>
<h1>CSI signal scope — replay</h1>
<p class="sub">Oscilloscope for recorded amplitude/phase rows. Replay only; the receiver owns UDP. Nothing here is a detection.</p>
<pre id="readout">waiting for data…</pre>
</header>
<section>
<h2>AMPLITUDE PER SUBCARRIER (STACKED LANES, TOP = SUBCARRIER 0)</h2>
<canvas id="amp" width="1200" height="640"></canvas>
</section>
<section>
<h2>PHASE PER SUBCARRIER (HEAT STRIP, ONLY WHEN ROWS CARRY phases)</h2>
<canvas id="phase" width="1200" height="256"></canvas>
</section>
<section>
<h2>RECEIVER STATE BAND (ONLY WHEN ROWS CARRY state)</h2>
<canvas id="band" width="1200" height="56"></canvas>
</section>
<footer>Self-polling local page · no network assets · loopback by default</footer>
"""

_PAGE_SCRIPT = """<script>
"use strict";
function fmt(v,d){return (v===null||v===undefined)?"—":Number(v).toFixed(d===undefined?3:d);}
function payloadFromInitial(){
  var el=document.getElementById("initial-data");
  if(!el){return null;}
  try{return JSON.parse(el.textContent);}catch(e){return null;}
}
function draw(payload){
  var frames=(payload&&payload.frames)||[];
  var stats=(payload&&payload.stats)||{};
  var band=(payload&&payload.state_band)||[];
  var ro=document.getElementById("readout");
  ro.textContent="rows="+stats.count+"  row_rate="+(stats.row_rate==null?"—":fmt(stats.row_rate,2)+" rows/s")+
    "  ts="+(stats.last_ts==null?"—":fmt(stats.last_ts,3))+
    "  node_id="+(stats.node_id==null?"—":stats.node_id)+
    "  subcarriers="+stats.n_subcarriers+
    "  rssi="+(stats.rssi==null?"—":fmt(stats.rssi,1))+
    "  noise_floor="+(stats.noise==null?"—":fmt(stats.noise,1));
  var amp=document.getElementById("amp"),actx=amp.getContext("2d");
  var W=amp.width,H=amp.height;
  actx.clearRect(0,0,W,H);
  actx.fillStyle="#8a97a3";actx.font="11px monospace";
  if(!frames.length){actx.fillText("no frames in buffer",12,20);drawPhase(frames);drawBand(frames,band);return;}
  var nSub=0,i,j,f;
  for(i=0;i<frames.length;i++){nSub=Math.max(nSub,(frames[i].amplitudes||[]).length);}
  var laneH=H/Math.max(1,nSub),pad=2;
  for(j=0;j<nSub;j++){
    var lo=Infinity,hi=-Infinity;
    for(i=0;i<frames.length;i++){var a=(frames[i].amplitudes||[])[j];if(a===undefined)continue;if(a<lo)lo=a;if(a>hi)hi=a;}
    if(hi===lo){hi=lo+1;}
    actx.strokeStyle="#232b33";actx.beginPath();actx.moveTo(44,j*laneH+laneH/2);actx.lineTo(W-8,j*laneH+laneH/2);actx.stroke();
    if(j%8===0){actx.fillStyle="#8a97a3";actx.fillText("sc"+j,4,j*laneH+laneH/2+3);}
    actx.strokeStyle=(j%2===0)?"#4fb3a9":"#7fc7bf";actx.lineWidth=1;actx.beginPath();
    var started=false;
    for(i=0;i<frames.length;i++){
      var v=(frames[i].amplitudes||[])[j];if(v===undefined)continue;
      var x=44+(W-52)*(frames.length===1?0:i/(frames.length-1));
      var y=j*laneH+pad+(1-(v-lo)/(hi-lo))*(laneH-2*pad);
      if(!started){actx.moveTo(x,y);started=true;}else{actx.lineTo(x,y);}
    }
    actx.stroke();
  }
  drawPhase(frames);drawBand(frames,band);
}
function drawPhase(frames){
  var c=document.getElementById("phase"),x=c.getContext("2d"),W=c.width,H=c.height;
  x.clearRect(0,0,W,H);x.fillStyle="#8a97a3";x.font="11px monospace";
  var n=0,i,j;
  for(i=0;i<frames.length;i++){if(frames[i].phases)n=Math.max(n,frames[i].phases.length);}
  if(!n){x.fillText("no phase values in replay rows (phases absent)",12,20);return;}
  var cw=W/Math.max(1,frames.length),ch=H/n;
  for(i=0;i<frames.length;i++){
    var ph=frames[i].phases||[];
    for(j=0;j<ph.length;j++){
      var t=Math.max(0,Math.min(1,(ph[j]/Math.PI+1)/2));
      var r=Math.round(18+(216-18)*t),g=Math.round(38+(164-38)*t),b=Math.round(52+(65-52)*t);
      x.fillStyle="rgb("+r+","+g+","+b+")";
      x.fillRect(i*cw,j*ch,Math.ceil(cw),Math.ceil(ch));
    }
  }
}
function drawBand(frames,band){
  var c=document.getElementById("band"),x=c.getContext("2d"),W=c.width,H=c.height;
  x.clearRect(0,0,W,H);x.fillStyle="#8a97a3";x.font="11px monospace";
  if(!band.length){x.fillText("no receiver state in replay rows (state absent)",12,24);return;}
  var t0=band[0].start_ts,t1=band[band.length-1].end_ts;
  if(t1===t0)t1=t0+1;
  for(var i=0;i<band.length;i++){
    var s=band[i],xa=(s.start_ts-t0)/(t1-t0)*W,xb=(s.end_ts-t0)/(t1-t0)*W;
    if(xb-xa<2)xb=xa+2;
    x.fillStyle=(s.state==="ON")?"#d8a441":"#26313b";
    x.fillRect(xa,6,Math.max(1,xb-xa),H-12);
    if(xb-xa>44){x.fillStyle=(s.state==="ON")?"#101418":"#d6dde3";x.fillText(s.label,xa+4,H/2+4);}
  }
}
function poll(){
  fetch("/data.json",{cache:"no-store"}).then(function(r){return r.json();}).then(draw).catch(function(e){});
}
draw(payloadFromInitial());poll();setInterval(poll,500);
</script>
</body>
</html>
"""


def build_html(frames=(), max_points=DEFAULT_MAX_POINTS):
    """The single served page, with the initial snapshot embedded inline."""
    payload = snapshot_payload(list(frames), max_points=max_points)
    embedded = json.dumps(payload).replace("</", "<\\/")
    return (
        _PAGE_HEAD
        + '<script id="initial-data" type="application/json">'
        + embedded
        + "</script>\n"
        + _PAGE_SCRIPT
    )


def play_replay(frames, buffer, stop_event, loop=False, sleep=time.sleep):
    """Push frames into buffer at replay cadence (ts deltas clamped 0..0.5s).

    Plays once by default and leaves the final frame in the buffer.
    """
    frames = list(frames)
    while not stop_event.is_set():
        prev_ts = None
        for frame in frames:
            if stop_event.is_set():
                return
            if prev_ts is not None:
                delay = max(0.0, min(0.5, float(frame["ts"]) - prev_ts))
                if delay:
                    sleep(delay)
            buffer.append(frame)
            prev_ts = float(frame["ts"])
        if not loop:
            return
        buffer.clear()
        if stop_event.is_set():
            return
        sleep(0.5)


def follow_jsonl(path, buffer, stop_event, poll=0.2, sleep=time.sleep):
    """Tail a growing JSONL file, appending each new row to the buffer.

    Starts at end-of-file so a long capture does not replay from the
    beginning, then polls. Incomplete trailing lines are held back until
    their newline arrives, and a row that fails normalization is dropped
    rather than killing a live feed — unlike ``load_replay``, which is a
    one-shot validation of a complete file and should be strict.

    A file that shrinks (truncated/rotated) is reopened from the start.
    Returns when ``stop_event`` is set.
    """
    path = Path(path)
    handle = None
    pos = 0
    tail = ""
    # If the file already exists we join mid-stream (history is for --replay).
    # If it does not exist yet the writer is about to create it, so its first
    # rows are live data and must not be skipped.
    skip_history = path.exists()
    while not stop_event.is_set():
        if handle is None:
            try:
                handle = path.open("r", encoding="utf-8", errors="replace")
                if skip_history:
                    handle.seek(0, 2)  # SEEK_END
                pos = handle.tell()
                skip_history = True  # only the first open joins late
            except OSError:
                sleep(poll)
                continue
        else:
            try:
                if path.stat().st_size < pos:
                    handle.close()
                    handle = None
                    tail = ""
                    continue
            except OSError:
                pass
        chunk = handle.read()
        if not chunk:
            sleep(poll)
            continue
        pos = handle.tell()
        tail += chunk
        *lines, tail = tail.split("\n")
        for line in lines:
            if not line.strip():
                continue
            try:
                buffer.append(normalize_row(json.loads(line)))
            except (ValueError, KeyError, TypeError):
                continue
    if handle is not None:
        handle.close()


def is_loopback_bind(bind):
    if bind in ("localhost", "::1"):
        return True
    try:
        return ipaddress.ip_address(bind).is_loopback
    except ValueError:
        return False


def make_handler(buffer, max_points=DEFAULT_MAX_POINTS):
    class ScopeHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, body, content_type):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send(
                    build_html(buffer.snapshot(), max_points=max_points),
                    "text/html; charset=utf-8",
                )
            elif self.path == "/data.json":
                payload = snapshot_payload(buffer.snapshot(), max_points=max_points)
                self._send(json.dumps(payload), "application/json")
            else:
                body = b"not found\n"
                self.send_response(404)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        do_HEAD = do_GET

    return ScopeHandler


def make_server(bind, port, buffer, max_points=DEFAULT_MAX_POINTS):
    server = ThreadingHTTPServer((bind, port), make_handler(buffer, max_points))
    server.daemon_threads = True
    return server


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--replay",
        help="amplitudes JSONL ({ts,node_id,amplitudes[,rssi,phases,state]}); replay only, no UDP listener",
    )
    source.add_argument(
        "--follow",
        metavar="PATH",
        help="tail a JSONL growing on disk (e.g. RavenScope --csi-record); live frames, no UDP listener",
    )
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument(
        "--allow-nonloopback",
        action="store_true",
        help="required to bind a non-loopback address (prints a warning)",
    )
    ap.add_argument(
        "--capacity",
        type=int,
        default=DEFAULT_CAPACITY,
        help="max frames kept in the ring buffer",
    )
    group = ap.add_mutually_exclusive_group()
    group.add_argument(
        "--once", action="store_true", help="play once, keep final frame (default)"
    )
    group.add_argument("--loop", action="store_true", help="loop the replay")
    args = ap.parse_args(argv)
    if not (0 <= args.port <= 65535):
        print(f"error: port out of range: {args.port}", file=sys.stderr)
        return 2
    if args.capacity <= 0:
        print("error: capacity must be positive", file=sys.stderr)
        return 2
    if not is_loopback_bind(args.bind) and not args.allow_nonloopback:
        print(
            f"error: refusing non-loopback bind {args.bind!r} without --allow-nonloopback",
            file=sys.stderr,
        )
        return 2
    if args.follow and args.loop:
        print("error: --loop applies to --replay only", file=sys.stderr)
        return 2
    rows = []
    if args.replay:
        try:
            rows = load_replay(args.replay)
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    if not is_loopback_bind(args.bind):
        print(
            f"warning: binding non-loopback {args.bind}:{args.port} — signal frames have no auth; keep on a trusted LAN only",
            file=sys.stderr,
            flush=True,
        )
    buffer = RingBuffer(args.capacity)
    stop_event = threading.Event()
    if args.follow:
        player = threading.Thread(
            target=follow_jsonl,
            args=(args.follow, buffer, stop_event),
            daemon=True,
            name="scope-follow",
        )
    else:
        player = threading.Thread(
            target=play_replay,
            args=(rows, buffer, stop_event),
            kwargs={"loop": args.loop},
            daemon=True,
            name="scope-replay",
        )
    try:
        server = make_server(args.bind, args.port, buffer)
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    player.start()
    source_desc = (
        f"follow {args.follow}"
        if args.follow
        else f"replay {len(rows)} rows ({'loop' if args.loop else 'once'})"
    )
    print(
        f"serving {args.bind}:{server.server_address[1]} {source_desc} — Ctrl-C to stop",
        file=sys.stderr,
        flush=True,
    )
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        server.shutdown()
        server.server_close()
        player.join(timeout=2.0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
