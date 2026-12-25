"""Watches the mains power. On battery everything saves and rests; when power is back it carries on."""
import os, time
from . import store


def read():
    """(plugged in, battery percent). None when the computer cannot tell."""
    fake = os.environ.get("CHESS_POWER_FILE")  # for testing
    if fake:
        a, b = open(fake).read().split()
        return a == "1", int(b)
    if os.name != "nt":
        return None, None
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte), ("saver", ctypes.c_ubyte),
                    ("left", ctypes.c_ulong), ("full", ctypes.c_ulong)]
    s = Status()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)) or s.ac > 1:
        return None, None
    return s.ac == 1, s.percent if s.percent <= 100 else None


class Watcher:
    """Waits a little before acting, so a flicker does not stop and start everything."""

    def __init__(self, on):
        self.on, self.hold, self.changed, self.told = on, False, None, 0
        self.tell(None)

    def check(self):
        plugged, percent = read() if self.on else (None, None)
        want = plugged is False
        now = time.time()
        if want == self.hold:
            self.changed = None
        else:
            self.changed = self.changed or now
            if now - self.changed >= (20 if self.hold else 8):  # 8 s to stop, 20 s to start again
                self.hold, self.changed = want, None
                line = "Power is out. Everything is saved and resting." if want else "Power is back. Carrying on."
                print(time.strftime("%H:%M  ") + line, flush=True)
                store.append_line(store.RUN / "power.log", {"at": time.time(), "text": line, "battery": percent})
                self.told = 0
        if now - self.told > 15:
            self.tell(percent, plugged)
            self.told = now

    def tell(self, percent, plugged=None):
        store.write_json(store.RUN / "power.json", {"hold": self.hold, "battery": percent, "plugged": plugged})
