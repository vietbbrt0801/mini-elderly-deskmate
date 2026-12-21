"""Heart rate from a wrist band over Bluetooth, read the way the xiaozhi-esp32 health module does (main/health/mv_heart_rate.c):
the standard Heart Rate Service (0x180D), measurement notifications (0x2A37), about one a second. A Xiaomi Smart Band offers the
service only while "Heart rate broadcast" is on (Settings > Heart rate). No Xiaomi-specific protocol, so any band or chest strap
with the standard service works.

Runs on its own thread with its own asyncio loop; reconnects by itself. Needs `bleak` (on the robot: ~/deskmate-test/blelib).
Readings stay on the robot: nothing is sent anywhere."""
import asyncio
import collections
import threading
import time

HRS = "0000180d-0000-1000-8000-00805f9b34fb"
HRM = "00002a37-0000-1000-8000-00805f9b34fb"
SCAN_S, PAUSE_S = 10.0, 20.0           # as on the ESP32: scanning in bursts leaves the radio to Wi-Fi in between


def parse(data: bytes) -> dict:
    """A Heart Rate Measurement packet: flags, bpm (8 or 16 bit), optional energy, then RR intervals in 1/1024 s."""
    flags, i = data[0], 1
    if flags & 0x01:
        bpm, i = int.from_bytes(data[1:3], "little"), 3
    else:
        bpm, i = data[1], 2
    contact = {2: False, 3: True}.get((flags >> 1) & 0x03)        # None: the band does not say
    if flags & 0x08:
        i += 2
    rr = []
    if flags & 0x10:
        while i + 1 < len(data):
            rr.append(round(int.from_bytes(data[i:i + 2], "little") * 1000 / 1024))
            i += 2
    return {"bpm": bpm, "contact": contact, "rr_ms": rr}


class HeartRate:
    def __init__(self, address: str = "", name: str = "", log=print, clock=time.time):
        self.address, self.name, self.log, self.clock = address.upper(), name.lower(), log, clock
        self.lock = threading.Lock()
        self.samples = collections.deque(maxlen=600)          # (time, bpm), the last ten minutes or so
        self.latest = None                                    # (time, parsed packet)
        self.connected, self.band = False, ""

    def start(self):
        threading.Thread(target=lambda: asyncio.run(self._run()), daemon=True, name="heart").start()
        return self

    def feed(self, data: bytes):
        try:
            s = parse(bytes(data))
        except (IndexError, ValueError):
            return
        now = self.clock()
        with self.lock:
            self.latest = (now, s)
            if s["bpm"] and s["contact"] is not False:
                self.samples.append((now, s["bpm"]))

    def _wanted(self, device, adv) -> bool:
        if self.address:
            return device.address.upper() == self.address
        if HRS not in [u.lower() for u in (adv.service_uuids or [])]:
            return False
        return not self.name or self.name in (adv.local_name or device.name or "").lower()

    async def _run(self):
        from bleak import BleakClient, BleakScanner
        said_missing, failed, said_at = False, 0, float("-inf")
        while True:
            step, band = "scan", None
            try:
                found = await BleakScanner.discover(timeout=SCAN_S, return_adv=True)
                band = next((d for d, a in sorted(found.values(), key=lambda x: -x[1].rssi) if self._wanted(d, a)), None)
                if not band:
                    if not said_missing:
                        self.log("[heart] no band broadcasting heart rate nearby (turn on 'Heart rate broadcast' on the band)")
                        said_missing = True
                    await asyncio.sleep(PAUSE_S)
                    continue
                said_missing = False
                step = "connect"
                gone = asyncio.Event()
                async with BleakClient(band, disconnected_callback=lambda c: gone.set(), timeout=30) as client:
                    step = "subscribe"
                    try:
                        await client.start_notify(HRM, lambda _, d: self.feed(d))
                    except Exception:                 # the band asks for pairing first (Just Works)
                        step = "pair"
                        await client.pair()
                        await client.start_notify(HRM, lambda _, d: self.feed(d))
                    self.connected, self.band = True, band.name or band.address
                    self.log(f"[heart] connected to {self.band}")
                    failed = 0
                    await gone.wait()
            except Exception as e:
                failed += 1
                if failed == 1 or time.monotonic() - said_at >= 600:      # once, then every ten minutes: not every minute all day
                    said_at = time.monotonic()
                    who = f" {band.name or ''} {band.address}" if band else ""
                    hint = (" (the band was seen but did not answer; dmesg 'Opcode 0x2005 failed: -16' means this robot's own Bluetooth was busy)"
                            if step == "connect" and isinstance(e, (asyncio.TimeoutError, TimeoutError)) else "")
                    self.log(f"[heart] {step}{who} failed ({failed}x): {type(e).__name__}: {str(e)[:120]}{hint}")
            if self.connected:
                self.log("[heart] band disconnected")
            self.connected = False
            await asyncio.sleep(PAUSE_S)

    def summary(self, now=None) -> dict:
        """What the robot can say: the latest reading and the last minute, or why there is none."""
        now = self.clock() if now is None else now
        with self.lock:
            latest, recent = self.latest, [b for t, b in self.samples if now - t <= 60]
        if not latest or now - latest[0] > 30:
            return {"ok": False, "why": "connected, no reading" if self.connected else "no band"}
        t, s = latest
        if s["contact"] is False or not s["bpm"]:
            return {"ok": False, "why": "not worn"}
        out = {"ok": True, "bpm": s["bpm"], "age_s": round(now - t)}
        if len(recent) >= 10:
            out.update(avg=round(sum(recent) / len(recent)), low=min(recent), high=max(recent))
        return out


def describe(s: dict) -> str:
    """For the model, in Vietnamese: the number, plainly, never a diagnosis."""
    if not s.get("ok"):
        return {"no band": "Chưa đọc được nhịp tim: chưa kết nối được vòng đeo. Bảo bác bật 'Phát nhịp tim' trên vòng và để vòng gần robot.",
                "not worn": "Vòng không chạm da nên không đo được. Bảo bác đeo sát cổ tay rồi hỏi lại sau ít giây.",
                "connected, no reading": "Đã nối vòng nhưng chưa có số đo. Bảo bác đợi vài giây rồi hỏi lại."}[s["why"]]
    text = f"Nhịp tim vừa đo: {s['bpm']} lần mỗi phút."
    if "avg" in s:
        text += f" Một phút qua trung bình {s['avg']}, thấp nhất {s['low']}, cao nhất {s['high']}."
    text += (" Nói con số đơn giản, KHÔNG chẩn đoán. Lúc nghỉ thường khoảng 60 đến 100. Nếu số ngoài khoảng đó hoặc bác thấy mệt, "
             "hồi hộp, khó thở, đau ngực thì hỏi han nhẹ nhàng và gợi ý nghỉ ngơi, báo người nhà hoặc bác sĩ; đau ngực, khó thở thì gọi alert_family.")
    return text
