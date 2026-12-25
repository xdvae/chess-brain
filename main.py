"""Starts everything: the data download, the trainer, the exams, the coach, and the web page."""
import argparse, json, math, multiprocessing as mp, os, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import chess, chess.svg
from brain import store
from brain.power import Watcher

PARTS = {"data": "Position download", "train": "Training", "arena": "Exams", "coach": "Coach", "maker": "Position maker"}
WEB = store.ROOT / "web"
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript"}


def run_part(name):
    import importlib, signal
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C is handled by the main program, so work gets saved
    store.guarded(name, importlib.import_module(f"brain.{name}").main)


def keep_awake():
    """A sleeping laptop does not train."""
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


def read_lines(path, cap=1500):
    try:
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.endswith("}")]
    except FileNotFoundError:
        return []
    k = math.ceil(len(rows) / cap) if rows else 1
    return rows[::k] + ([rows[-1]] if rows and (len(rows) - 1) % k else [])


class Player:
    """Hands your moves to brain/play.py, which runs as its own process. If that one crashes,
    the page and the training carry on, and it is simply started again."""

    def __init__(self, ctx):
        self.ctx, self.lock, self.proc, self.pipe = ctx, threading.Lock(), None, None

    def choices(self):
        r = []
        if (store.RUN / "latest.pt").exists():
            r.append({"id": "latest", "name": "Newest"})
        if (store.RUN / "champion.pt").exists():
            r.append({"id": "champion", "name": "Champion"})
        for p in sorted(store.SNAPS.glob("*.pt"), reverse=True):
            n = int(p.stem)
            r.append({"id": p.stem, "name": f"After {n // 10**9} billion positions" if n >= 10**9 else
                      f"After {n // 10**6} million positions" if n >= 10**6 else f"After {n:,} positions"})
        return r

    def move(self, req):
        with self.lock:
            for attempt in (1, 2):
                if self.proc is None or not self.proc.is_alive():
                    self.pipe, theirs = self.ctx.Pipe()
                    self.proc = self.ctx.Process(target=run_player, args=(theirs,), name="play", daemon=True)
                    self.proc.start()
                    theirs.close()
                try:
                    self.pipe.send(req)
                    if not self.pipe.poll(240):
                        raise EOFError
                    answer = self.pipe.recv()
                    break
                except (EOFError, OSError):
                    self.proc.kill()
                    self.proc.join()
                    self.proc = None
                    if attempt == 2:
                        raise ValueError("The playing brain crashed twice. Training is not affected. Details are in run/crash_play.log")
        if "error" in answer:
            raise ValueError(answer["error"])
        return answer


def run_player(pipe):
    import signal
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    from brain import play
    store.guarded("play", lambda: play.serve(pipe))


def allowed_host(host):
    """Only this computer and your private Tailscale network may talk to the page."""
    name = (host or "").rsplit(":", 1)[0].lower()
    return name in ("localhost", "127.0.0.1") or name.endswith(".ts.net") or "." not in name or name.startswith("100.")


def make_handler(player, again):
    from brain.ladder import LADDER
    ladder = [{"name": n, "rating": r} for n, r, _, _ in LADDER]

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def send(self, body, kind="application/json", code=200, cache="no-store"):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not allowed_host(self.headers.get("Host")):
                return self.send({"error": "Not allowed"}, code=403)
            path = self.path.split("?")[0]
            if path == "/api/state":
                get = lambda n, d=None: store.read_json(store.RUN / f"{n}.json", d)
                coach = get("coach", {})
                recent = coach.pop("recent", [])
                errors = [e for e in (get(f"error_{n}") for n in PARTS) if e]
                self.send({"train": get("train", {}), "data": get("data", {}), "arena": get("arena", {}), "live": get("live"),
                           "coach": {**coach, "rate": {k: recent.count(k[0]) / len(recent) for k in ("perfect", "fine", "mistake", "blunder")} if recent else None},
                           "control": store.control(), "power": get("power", {}), "maker": get("maker", {}), "ladder": ladder, "errors": errors, "brains": player.choices(), "now": time.time()})
            elif path == "/api/history":
                self.send({"exams": read_lines(store.RUN / "exams.jsonl"), "progress": read_lines(store.RUN / "progress.jsonl")})
            elif path.startswith("/piece/") and path[7:8] in tuple("PNBRQKpnbrqk") and len(path) == 8:
                self.send(chess.svg.piece(chess.Piece.from_symbol(path[7])).encode(), "image/svg+xml", cache="max-age=86400")
            else:
                f = WEB / {"/": "index.html"}.get(path, path.lstrip("/"))
                if f.parent == WEB and f.suffix in TYPES and f.exists():
                    self.send(f.read_bytes(), TYPES[f.suffix])
                else:
                    self.send({"error": "Not found"}, code=404)

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if not allowed_host(self.headers.get("Host")):
                return self.send({"error": "Not allowed"}, code=403)
            if self.headers.get("Content-Type") != "application/json":
                return self.send({"error": "Send JSON"}, code=415)
            try:
                req = json.loads(body)
                if self.path == "/api/control":
                    c = store.control()
                    if "paused" in req:
                        c["paused"] = bool(req["paused"])
                    if "effort" in req:
                        c["effort"] = max(20, min(100, int(req["effort"])))
                    store.write_json(store.RUN / "control.json", c)
                    self.send(c)
                elif self.path == "/api/restart":
                    self.send({"ok": True})
                    again.set()
                elif self.path == "/api/play":
                    self.send(player.move(req))
                else:
                    self.send({"error": "Not found"}, code=404)
            except (ValueError, KeyError, TypeError) as e:
                self.send({"error": str(e)}, code=400)

    return Handler


def already_running():
    """The trainer writes its status every two seconds. Two of them would fight over the same files."""
    f = store.RUN / "train.json"
    before = f.stat().st_mtime if f.exists() else 0
    if time.time() - before > 60:
        return False
    time.sleep(7)
    return f.stat().st_mtime != before


def main():
    ap = argparse.ArgumentParser(description="Teach a neural network chess.")
    ap.add_argument("--no-browser", action="store_true", help="don't open the web page")
    ap.add_argument("--play-only", action="store_true", help="only play against it, no training")
    args = ap.parse_args()
    store.make_folders()
    cfg = store.settings()
    if not args.play_only and already_running():
        sys.exit("The training is already running in another window. Close that window first, then start this again.")
    (store.RUN / "stop").unlink(missing_ok=True)
    ctx = mp.get_context("spawn")
    again = threading.Event()
    power = Watcher(cfg["pause_on_battery"] and not args.play_only)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", cfg["port"]), make_handler(Player(ctx), again))
    except OSError:
        sys.exit(f"Port {cfg['port']} is busy. Is it already running? Otherwise change \"port\" in settings.json.")
    server.daemon_threads = True
    procs, crashes, later = {}, {n: [] for n in PARTS}, {}
    if not args.play_only:
        from brain import stockfish
        stockfish.ensure()
        for n in PARTS:
            procs[n] = ctx.Process(target=run_part, args=(n,), name=n)
            procs[n].start()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://localhost:{cfg['port']}"
    print(f"\nRunning. Open {url}\nPress Ctrl+C here to stop. Progress is saved and continues next time.\n")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        while not again.wait(2):
            keep_awake()
            power.check()
            for n, p in procs.items():
                if n in later:
                    if time.time() < later[n]:
                        continue
                    del later[n]
                elif not p.exitcode:
                    continue
                else:  # it crashed. Start it again, but take a break if it keeps happening
                    now = time.time()
                    p.join()
                    crashes[n] = [t for t in crashes[n] if now - t < 600] + [now]
                    if len(crashes[n]) > 3:
                        print(f"{PARTS[n]} keeps failing. Trying again in 5 minutes. See run/errors.log", flush=True)
                        later[n] = now + 300
                        continue
                    print(f"{PARTS[n]} stopped unexpectedly, restarting. Details are in run/errors.log", flush=True)
                procs[n] = ctx.Process(target=run_part, args=(n,), name=n)
                procs[n].start()
        print("Restarting, as asked from the page...", flush=True)
    except KeyboardInterrupt:
        print("Saving and stopping...", flush=True)
    (store.RUN / "stop").touch()
    try:
        for p in procs.values():
            p.join(60)
            if p.is_alive():
                p.terminate()
    except KeyboardInterrupt:
        pass
    if again.is_set():
        sys.exit(42)  # start.py takes this as "start me again"


if __name__ == "__main__":
    main()
