"""Folders, settings, and small JSON files the different processes use to talk to each other."""
import faulthandler, json, os, time, traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("CHESS_DATA", ROOT / "data"))
RUN = Path(os.environ.get("CHESS_RUN", ROOT / "run"))
SNAPS = RUN / "snapshots"
HOMEWORK = RUN / "homework"
LESSONS = RUN / "lessons"
MADE = DATA / "made"

DEFAULTS = dict(hours=10, positions_millions=20, channels=128, blocks=10, batch=1024, learning_rate=1e-3,
                exam_games=40, exam_every_minutes=10, duel_every_minutes=60, thinking_moves=64,
                stockfish_ms=50, stockfish_workers=2, coach_nodes=60000, port=8000,
                maker_workers=3, maker_nodes=10000, pause_on_battery=True)


def settings():
    path = Path(os.environ.get("CHESS_SETTINGS", ROOT / "settings.json"))
    return {**DEFAULTS, **json.loads(path.read_text(encoding="utf-8"))}


def make_folders():
    for p in (DATA, RUN, SNAPS, HOMEWORK, LESSONS, MADE):
        p.mkdir(parents=True, exist_ok=True)


def replace(tmp, path):
    """Swap a finished file into place. Windows refuses while someone is reading it, so retry."""
    for i in range(100):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.02 * (1 + i % 5))
    os.replace(tmp, path)


def write_json(path, obj):
    path = Path(path)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj), encoding="utf-8")
    replace(tmp, path)


def read_json(path, default=None):
    for _ in range(5):
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return default
        except (PermissionError, json.JSONDecodeError):
            time.sleep(0.02)
    return default


def append_line(path, obj):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj) + "\n")


def control():
    return {"paused": False, "effort": 100, **(read_json(RUN / "control.json") or {})}


orphan = False  # set when the main program is gone


def stopping():
    return orphan or (RUN / "stop").exists()


def watch_parent():
    """If the main program dies, save and stop too, instead of running on unseen."""
    import multiprocessing, threading

    def wait():
        global orphan
        multiprocessing.parent_process().join()
        orphan = True
    if multiprocessing.parent_process():
        threading.Thread(target=wait, daemon=True).start()


def holding():
    """The mains power is out. main.py watches for that and writes it down here."""
    return (read_json(RUN / "power.json") or {}).get("hold", False)


def resting():
    return control()["paused"] or holding()


def wait_while_paused():
    while resting() and not stopping():
        time.sleep(0.5)


def guarded(name, fn):
    """Run one process. If it crashes, leave the reason where the web page can show it."""
    make_folders()
    watch_parent()
    # even a crash too hard for Python to report leaves a trace here
    faulthandler.enable(open(RUN / f"crash_{name}.log", "w"))
    path = RUN / f"error_{name}.json"
    try:
        path.unlink(missing_ok=True)
        fn()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        time.sleep(1)
        if stopping():  # we were being shut down anyway
            return
        write_json(path, {"part": name, "message": f"{type(e).__name__}: {e}", "at": time.time()})
        with open(RUN / "errors.log", "a", encoding="utf-8") as f:
            f.write(f"\n[{time.ctime()}] {name}\n{traceback.format_exc()}")
        raise
