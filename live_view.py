"""Live camera view of a Reachy Mini (real or simulator) with the face-tracking result drawn on top.

Run:  ./env_reachy/bin/python live_view.py [--host localhost] [--port 8002] [--view-port 8300]
Then open http://localhost:8300 . Frames are held in memory only (nothing is saved or sent anywhere);
the page is served on 127.0.0.1. Face tracking is switched on while this runs and off when it stops.
"""
import argparse
import json
import os
import signal
import threading
import time
import urllib.request

import cv2
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, StreamingResponse

ap = argparse.ArgumentParser()
ap.add_argument("--host", default="localhost")
ap.add_argument("--port", type=int, default=8002, help="robot/simulator daemon port")
ap.add_argument("--view-port", type=int, default=8300)
ap.add_argument("--follow", action="store_true", help="also make the head and body follow the face (shares this camera connection)")
args = ap.parse_args()
API = f"http://{args.host}:{args.port}/api"


def call(path, body=None):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"content-type": "application/json"},
                                 method="POST" if body is not None else "GET")
    return json.loads(urllib.request.urlopen(req, timeout=4).read())


DET_W = 320
latest = {"jpg": None, "info": {}}
follower = None  # set when --follow is used


def grab_loop():
    global follower
    from reachy_mini import ReachyMini
    mini = ReachyMini(connection_mode="network", host=args.host, port=args.port, timeout=10.0, log_level="ERROR")
    try:
        print("face tracking:", call("/media/tracking/enable", {"weight": 0.7}), flush=True)
    except Exception as e:
        print("could not enable tracking:", e, flush=True)
    from reachy_mini.vision.face_detector import FaceDetector
    detector = FaceDetector()  # same detector the robot uses; run here so detection is visible even in the simulator
    faces = []
    if args.follow:
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "deskmate"))
        import follow
        local = args.host in ("localhost", "127.0.0.1")
        if local:  # the simulator's webcam is fixed to the Mac, not on the robot's head
            os.environ["FACE_STATIC_CAMERA"] = "1"
            print("follow: TEST MODE (fixed webcam, nominal calibration)", flush=True)
        follower = follow.Follower(follow.Robot(f"http://{args.host}:{args.port}"), use_camera=True, face_mode="client", mini=mini)
        follower.start()
        print("follow:", follower.status, flush=True)
        last_log = [0.0]
    n = 0
    while True:
        frame = mini.media.get_frame()
        if frame is None:
            time.sleep(0.05)
            continue
        h, w = frame.shape[:2]
        info = {}
        if n % 3 == 0:  # poll the robot ~10x/s, not every frame
            try:
                ft = call("/media/tracking/face")["face_target"]
                st = call("/state/full")
                info = {"detected": bool(ft.get("detected")), "x": ft.get("x"), "y": ft.get("y"),
                        "yaw": st["head_pose"]["yaw"], "body": st.get("body_yaw") or 0.0}
                latest["info"] = info
                if args.follow and time.time() - last_log[0] >= 1.0:
                    last_log[0] = time.time()
                    fx = ((faces[0].bbox[0] + faces[0].bbox[2] / 2) / 320 - 0.5) * 100 if faces else float("nan")
                    print(f"{time.strftime('%H:%M:%S')} facex={fx:+.0f}% yaw={info['yaw']:+.2f} body={info['body']:+.2f} seen={int(follower._client.face_seen) if follower._client else None} cmds={follower._client.commands if follower._client else None}", flush=True)
            except Exception:
                pass
        if n % 2 == 0:
            try:
                faces = detector.detect(cv2.resize(frame, (320, int(h * 320 / w))))
            except Exception:
                faces = []
        n += 1
        info = latest["info"]
        img = frame.copy()
        k = w / 320
        for fc in faces:
            x, y, bw, bh = [v * k for v in fc.bbox]
            cv2.rectangle(img, (int(x), int(y)), (int(x + bw), int(y + bh)), (0, 220, 0), 4)
        fxo = ((faces[0].bbox[0] + faces[0].bbox[2] / 2) / DET_W - 0.5) * 100 if faces else 0.0
        label = f"FACE FOUND ({len(faces)}) at {fxo:+.0f}%" if faces else "no face"
        txt = f"{label} | head yaw {info.get('yaw', 0):+.2f} rad ({info.get('yaw', 0) * 57.3:+.0f} deg) | body {info.get('body', 0):+.2f}"
        cv2.rectangle(img, (0, 0), (w, 44), (0, 0, 0), -1)
        cv2.putText(img, txt, (12, 31), cv2.FONT_HERSHEY_SIMPLEX, 0.85, (0, 220, 0) if faces else (80, 80, 255), 2)
        ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
        if ok:
            latest["jpg"] = jpg.tobytes()
        time.sleep(0.03)


app = FastAPI()


@app.get("/", response_class=HTMLResponse)
def page():
    return ("<body style='margin:0;background:#111;color:#ddd;font:16px system-ui'>"
            "<img src='/stream' style='width:100%;max-width:1280px;display:block;margin:auto'>"
            "<p style='text-align:center'>Live camera view (not saved). Green box = face found by the detector.</p></body>")


@app.get("/stream")
def stream():
    def gen():
        last = None
        while True:
            jpg = latest["jpg"]
            if jpg is not None and jpg is not last:
                last = jpg
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
            time.sleep(0.04)
    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame")


def shutdown(*_):
    try:
        if args.follow and follower:
            follower.stop()
    except Exception:
        pass
    try:
        call("/media/tracking/disable", {})
    except Exception:
        pass
    os._exit(0)


signal.signal(signal.SIGTERM, shutdown)
signal.signal(signal.SIGINT, shutdown)
threading.Thread(target=grab_loop, daemon=True).start()
uvicorn.run(app, host="127.0.0.1", port=args.view_port, log_level="warning")
