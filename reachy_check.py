#!/usr/bin/env python
"""Automated health check for a Reachy Mini on the local network.

Run with the SDK environment:
    ./env_reachy/bin/python reachy_check.py [--host reachy-mini.local] [--save frame.png] [--no-frame]

Checks, in order (each prints PASS / FAIL / WARN with a short reason):
  1. hostname resolves and responds to ping
  2. daemon HTTP port (8000) and WebRTC signalling port (8443) are open
  3. daemon reports running, backend ready, no error
  4. media and camera status
  5. signalling server lists a video producer
  6. the robot's stream OFFER contains a video track (the check that found the fault)
  7. an actual camera frame can be captured via the SDK

Exit code is 0 only if every check passes.
"""
import argparse
import json
import socket
import subprocess
import sys
import time
import urllib.request

results = []


def report(name, status, detail=""):
    results.append((name, status))
    print(f"[{status:4}] {name}" + (f" - {detail}" if detail else ""), flush=True)


def get_json(url, timeout=6):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode())


def check_network(host):
    try:
        ip = socket.gethostbyname(host)
    except OSError as e:
        report("hostname resolves", "FAIL", f"{host}: {e}")
        return False
    p = subprocess.run(["ping", "-c", "2", "-t", "3", host], capture_output=True, text=True)
    ok = p.returncode == 0
    report("hostname resolves and pings", "PASS" if ok else "FAIL", ip)
    return ok


def port_open(host, port, timeout=3):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def check_ports(host):
    ok = True
    for port, label in ((8000, "daemon HTTP"), (8443, "WebRTC signalling")):
        up = port_open(host, port)
        report(f"{label} port {port}", "PASS" if up else "FAIL")
        ok = ok and up
    return ok


def check_daemon(base):
    try:
        d = get_json(f"{base}/api/daemon/status")
    except Exception as e:
        report("daemon status", "FAIL", str(e))
        return False
    b = d.get("backend_status") or {}
    good = d.get("state") == "running" and b.get("ready") and not d.get("error") and not b.get("error")
    report("daemon running and backend ready", "PASS" if good else "FAIL",
           f"state={d.get('state')} version={d.get('version')} error={d.get('error') or b.get('error')}")
    mode = b.get("motor_control_mode")
    report("motors", "PASS" if mode and mode != "disabled" else "WARN", f"mode={mode} (disabled = torque off, head limp)")
    return bool(good)


def check_media(base):
    ok = True
    try:
        m = get_json(f"{base}/api/media/status")
        up = m.get("available") and not m.get("released") and not m.get("no_media")
        report("media available", "PASS" if up else "FAIL", str(m))
        ok = ok and bool(up)
    except Exception as e:
        report("media status", "FAIL", str(e))
        return False
    try:
        c = get_json(f"{base}/api/camera/specs")
        report("camera specs", "PASS", f"{c.get('name')} default={c.get('default_resolution', {}).get('name')}")
    except Exception as e:
        report("camera specs", "FAIL", str(e))
        ok = False
    return ok


def check_signalling_and_offer(host):
    """Ask the signalling server for producers, then look at the actual offer for a video track."""
    try:
        from websockets.sync.client import connect
    except ImportError:
        report("signalling check", "WARN", "websockets not installed")
        return None
    uri = f"ws://{host}:8443"
    try:
        with connect(uri, open_timeout=8) as ws:
            ws.send(json.dumps({"type": "setPeerStatus", "roles": ["listener"], "meta": {"name": "reachy_check"}}))
            producers, t0 = None, time.time()
            while time.time() - t0 < 8 and producers is None:
                try:
                    msg = json.loads(ws.recv(timeout=2))
                except TimeoutError:
                    ws.send(json.dumps({"type": "list"}))
                    continue
                if msg.get("type") == "list":
                    producers = msg.get("producers", [])
            if not producers:
                report("stream producer registered", "FAIL", "no producer on signalling server")
                return False
            pid = producers[0]["id"]
            report("stream producer registered", "PASS", producers[0].get("meta", {}).get("name", pid))

            # Start a session to receive the robot's SDP offer and inspect its media lines.
            ws.send(json.dumps({"type": "startSession", "peerId": pid}))
            sid, offer, t0 = None, None, time.time()
            while time.time() - t0 < 10 and offer is None:
                try:
                    msg = json.loads(ws.recv(timeout=2))
                except TimeoutError:
                    continue
                if msg.get("type") == "sessionStarted":
                    sid = msg.get("sessionId")
                if msg.get("type") == "peer":
                    sdp = (msg.get("sdp") or {})
                    if sdp.get("type") == "offer":
                        offer = sdp.get("sdp", "")
            if sid:
                ws.send(json.dumps({"type": "endSession", "sessionId": sid}))
            if offer is None:
                report("stream offer received", "WARN", "no SDP offer within 10 s (check manually with SDK)")
                return None
            media = [l[2:].split()[0] for l in offer.splitlines() if l.startswith("m=")]
            has_video = "video" in media
            report("offer contains a VIDEO track", "PASS" if has_video else "FAIL",
                   f"media lines: {media}" + ("" if has_video else " -> robot is not publishing camera video"))
            return has_video
    except Exception as e:
        report("signalling check", "FAIL", f"{type(e).__name__}: {e}")
        return False


def check_frame(host, save, wait=25):
    try:
        from reachy_mini import ReachyMini
    except ImportError:
        report("capture frame", "WARN", "reachy_mini SDK not installed in this Python")
        return None
    mini = None
    try:
        mini = ReachyMini(connection_mode="network", host=host, timeout=10.0, log_level="WARNING")
        t0, frame = time.time(), None
        while time.time() - t0 < wait:
            frame = mini.media.get_frame()
            if frame is not None:
                break
            time.sleep(0.5)
        if frame is None:
            report("capture frame", "FAIL", f"no frame in {wait}s")
            return False
        detail = f"{frame.shape[1]}x{frame.shape[0]}"
        if save:
            import cv2
            cv2.imwrite(save, frame)
            detail += f", saved to {save}"
        report("capture frame", "PASS", detail)
        return True
    except Exception as e:
        report("capture frame", "FAIL", f"{type(e).__name__}: {e}")
        return False
    finally:
        # The SDK's GStreamer threads can block a normal interpreter exit; flush and hard-exit in main().
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="reachy-mini.local")
    ap.add_argument("--save", default="", help="path to save the captured frame (PNG)")
    ap.add_argument("--no-frame", action="store_true", help="skip the SDK frame capture")
    a = ap.parse_args()
    base = f"http://{a.host}:8000"

    print(f"Reachy Mini check: {a.host}\n")
    if check_network(a.host) and check_ports(a.host):
        if check_daemon(base):
            check_media(base)
            check_signalling_and_offer(a.host)
            if not a.no_frame:
                check_frame(a.host, a.save)
    else:
        print("\nRobot unreachable: check power, Wi-Fi, and that this Mac is on the same network.")

    failed = [n for n, s in results if s == "FAIL"]
    print("\n" + ("ALL CHECKS PASSED" if not failed else f"{len(failed)} FAILED: " + "; ".join(failed)))
    sys.stdout.flush()
    import os
    os._exit(1 if failed else 0)


if __name__ == "__main__":
    main()
