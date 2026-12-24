"""Run only on the MD UI thread. One request per tick, no socket or background MD calls."""
import atexit
import ctypes
import json
import os
from pathlib import Path
import re
import time
import traceback
import uuid


def publish(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    os.replace(tmp, path)


class Host:
    def __init__(self, root, service):
        self.session = uuid.uuid4().hex
        self.runtime = root / "runtime"
        self.base = self.runtime / "sessions" / self.session
        self.queue = self.base / "queue"
        self.results = self.base / "jobs"
        for folder in (self.queue, self.results):
            folder.mkdir(parents=True, exist_ok=True)
        self.service = service
        service.session = self.session
        self.timer = None
        self.last_ping = 0
        self.busy = False
        self.current = self.runtime / "active.json"

    def start(self):
        ptr = ctypes.c_size_t
        callback_type = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ptr, ctypes.c_uint)
        self.callback = callback_type(self.tick)
        self.win = ctypes.WinDLL("user32", use_last_error=True)
        self.win.SetTimer.argtypes = (ctypes.c_void_p, ptr, ctypes.c_uint, callback_type)
        self.win.SetTimer.restype = ptr
        self.win.KillTimer.argtypes = (ctypes.c_void_p, ptr)
        self.win.KillTimer.restype = ctypes.c_int
        self.timer = self.win.SetTimer(None, 0, 150, self.callback)
        if not self.timer:
            raise ctypes.WinError(ctypes.get_last_error())
        # Keep callback references until process exit even after KillTimer. A message
        # already dispatched by a nested Qt loop might still hold the function pointer.
        atexit.register(self.stop)
        (self.base / "alive").touch()
        publish(self.current, {"sessionId": self.session, "pid": os.getpid(), "protocol": 1})

    def stop(self):
        if self.timer:
            self.win.KillTimer(None, self.timer)
            self.timer = None
        (self.base / "alive").unlink(missing_ok=True)

    def tick(self, hwnd, msg, timer, tick):
        if self.busy or timer != self.timer:
            return
        self.busy = True
        try:
            if time.monotonic() - self.last_ping >= 2:
                self.last_ping = time.monotonic()
                if json.loads(self.current.read_text(encoding="utf-8"))["sessionId"] != self.session:
                    self.stop()
                    return
                (self.base / "alive").touch()
            item = next(self.queue.glob("*.ready"), None)
            if item and re.fullmatch("[0-9a-f]{32}", item.stem):
                self.accept(item)
            # Service enquiries and cancellation before advancing one native frame.
            self.service.animation.tick()
        except Exception:
            (self.base / "last-error.log").write_text(traceback.format_exc(), encoding="utf-8")
        finally:
            self.busy = False

    def accept(self, item: Path):
        job = item.stem
        claimed = item.with_suffix(".running")
        try:
            item.rename(claimed)
        except FileNotFoundError:
            return  # Client cancelled before the claim.
        result = self.results / (job + ".json")
        if result.exists():
            claimed.unlink(missing_ok=True)
            return
        base = {"jobId": job, "sessionId": self.session}
        try:
            if claimed.stat().st_size > 262144:
                raise ValueError("Request exceeds 256 KiB")
            req = json.loads(claimed.read_text(encoding="utf-8"))
            if req["sessionId"] != self.session or time.time() * 1000 > req["deadline"]:
                raise ValueError("Request expired before execution")
            data = self.service.call(req["tool"], req["args"])
            publish(result, {**base, "status": "ok", **data})
        except Exception as exc:
            (self.results / (job + ".log")).write_text(traceback.format_exc(), encoding="utf-8")
            publish(result, {**base, "status": "error", "message": str(exc)[:1400],
                             **getattr(exc, "details", {})})
        claimed.unlink(missing_ok=True)
