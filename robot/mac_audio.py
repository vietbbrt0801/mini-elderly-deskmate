"""For the simulator (voice_loop.py --sim): this Mac's microphone and speakers stand in for the robot's.

The microphone is read through the GStreamer that comes with reachy_mini (nothing extra to install); replies are played
with macOS's afplay from a temporary file that is deleted straight afterwards. macOS asks once for microphone permission.
"""
import os
import subprocess
import tempfile

import numpy as np

from listen_loop import FRAME
from voice_loop import RobotSpeaker


class MacMic:
    def __init__(self, log=print):
        self.log, self.stopped = log, False

    def frames(self):
        import reachy_mini  # noqa: F401  (sets up the bundled GStreamer)
        import gi
        gi.require_version("Gst", "1.0")
        gi.require_version("GstApp", "1.0")
        from gi.repository import Gst, GstApp  # noqa: F401
        Gst.init(None)
        pipe = Gst.parse_launch("osxaudiosrc ! audioconvert ! audioresample ! "
                                "audio/x-raw,format=S16LE,rate=16000,channels=1 ! appsink name=s sync=false")
        sink = pipe.get_by_name("s")
        pipe.set_state(Gst.State.PLAYING)
        buf = b""
        try:
            while not self.stopped:
                sample = sink.try_pull_sample(Gst.SECOND)
                if sample is None:
                    continue
                b = sample.get_buffer()
                buf += b.extract_dup(0, b.get_size())
                while len(buf) >= FRAME * 2:
                    yield np.frombuffer(buf[:FRAME * 2], dtype="<i2").astype(np.float32) / 32768.0
                    buf = buf[FRAME * 2:]
        finally:
            pipe.set_state(Gst.State.NULL)

    def stop(self):
        self.stopped = True


class MacSpeaker(RobotSpeaker):
    def __init__(self, tts, log=print, run=subprocess.run):
        super().__init__(tts, "localhost", log=log)
        self._runner = run

    stream = None                                 # the simulator plays each reply as one file

    def _play(self, wav: bytes, seconds: float) -> float:
        fd, path = tempfile.mkstemp(suffix=".wav")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(wav)
            self._runner(["afplay", path], check=True, timeout=seconds + 15)
        finally:
            os.unlink(path)
        return seconds
