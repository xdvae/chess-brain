"""Streams positions that Stockfish already analysed on Lichess, and shrinks each to 37 bytes.

The full file has over 400 million positions. We only read as much of it as settings.json asks for,
and training starts as soon as the first piece is ready.
"""
import io, os, time, urllib.error, urllib.request
import numpy as np
import orjson
import zstandard
from . import store
from .encode import pack, parse_fen, parse_move, to_array, win_chance

URL = os.environ.get("CHESS_DATA_URL", "https://database.lichess.org/lichess_db_eval.jsonl.zst")
CACHE = store.DATA / "download.part"
SHARD = int(os.environ.get("CHESS_SHARD", 250_000))
WORTH = [0, 1, 3, 3, 5, 9, 0, -1, -3, -3, -5, -9, 0]


class Stream(io.RawIOBase):
    """A download that picks itself up again when the connection drops.

    Everything that arrives is also kept in a file, so after a restart the part we already had
    is read from the disk instead of from the internet."""

    def __init__(self, url):
        self.url, self.at, self.r = url, 0, None
        self.cache = open(CACHE, "a+b")
        self.cached = self.cache.seek(0, 2)
        self.cache.seek(0)
        self.synced = time.time()

    def readable(self):
        return True

    def readinto(self, buf):
        if self.at < self.cached:
            chunk = self.cache.read(min(len(buf), self.cached - self.at))
            buf[:len(chunk)] = chunk
            self.at += len(chunk)
            return len(chunk)
        for attempt in range(60):
            try:
                if self.r is None:
                    req = urllib.request.Request(self.url, headers={"Range": f"bytes={self.at}-", "User-Agent": "chess-brain"})
                    self.r = urllib.request.urlopen(req, timeout=60)
                    if self.at and self.r.status != 206:
                        raise RuntimeError("The server cannot resume downloads")
                chunk = self.r.read(len(buf))
                if not chunk and self.r.length:
                    raise ConnectionError("cut off")
                buf[:len(chunk)] = chunk
                self.cache.write(chunk)
                if time.time() - self.synced > 60:  # so a sudden power cut costs a minute at most
                    self.cache.flush()
                    os.fsync(self.cache.fileno())
                    self.synced = time.time()
                self.at += len(chunk)
                return len(chunk)
            except urllib.error.HTTPError as e:
                if e.code == 416:
                    return 0
                if e.code < 500 and e.code != 429:
                    raise
                self.r = None
            except (OSError, urllib.error.URLError):
                self.r = None
            store.write_json(store.RUN / "data.json", {**(store.read_json(store.RUN / "data.json") or {}), "note": "Connection lost, retrying"})
            for _ in range(min(60, 2 + attempt * 3)):
                if store.stopping():
                    return 0
                time.sleep(1)
        raise RuntimeError("Could not reach the Lichess database. Check your internet, then restart.")


def read_line(line):
    """One JSON line -> (squares, castling, ep, black, move, cp, mate), or None to skip it."""
    d = orjson.loads(line)
    ev = max(d["evals"], key=lambda e: (e["depth"], e["knodes"]))
    if ev["depth"] < 10 and not os.environ.get("CHESS_DATA_URL"):
        return None
    pv = ev["pvs"][0]
    if not pv.get("line"):
        return None
    sq, castle, ep, black = parse_fen(d["fen"])
    move = parse_move(pv["line"].split(" ", 1)[0], sq, black)
    return None if move is None else (sq, castle, ep, black, move, pv.get("cp"), pv.get("mate"))


def scores_are_from_whites_side(items):
    """The page does not say whose side the scores are from, so check: when Black is to move and
    clearly ahead in material, does the score go down (White's view) or up (Black's view)?"""
    white = mover = 0
    for sq, _, _, black, _, cp, _ in items:
        if black and cp is not None and abs(cp) > 200:
            ahead = sum(WORTH[p] for p in sq)  # squares are already from the mover's side
            if abs(ahead) >= 3:
                if (cp > 0) == (ahead > 0):
                    mover += 1
                else:
                    white += 1
    return white >= mover


def main():
    try:
        download()
    except zstandard.ZstdError:  # the kept part got damaged, for example by a sudden power cut
        CACHE.unlink(missing_ok=True)
        raise


def download():
    want = int(store.settings()["positions_millions"] * 1e6)
    status = store.RUN / "data.json"
    have = len(list(store.DATA.glob("shard_*.npy")))
    total = have * SHARD
    book = store.read_json(store.DATA / "progress.json") or {"lines": 0, "white_view": None}
    if total >= want:
        CACHE.unlink(missing_ok=True)
        store.write_json(status, {"have": total, "want": want, "done": True})
        return
    store.write_json(status, {"have": total, "want": want, "note": "Connecting to Lichess"})
    raw = Stream(URL)
    text = io.BufferedReader(zstandard.ZstdDecompressor(max_window_size=2 ** 31).stream_reader(
        io.BufferedReader(raw, 1 << 20), read_across_frames=True), 1 << 20)
    skip, lines = book["lines"], 0
    if skip:
        store.write_json(status, {"have": total, "want": want, "note": "Finding where it stopped last time"})
    white_view, items, rng, last = book["white_view"], [], np.random.default_rng(have), time.time()

    def flush():
        nonlocal items, have, total, white_view
        if white_view is None:
            white_view = scores_are_from_whites_side(items)
        recs = []
        for sq, castle, ep, black, move, cp, mate in items:
            w = win_chance(cp, mate)
            recs.append(pack(sq, castle, ep, move, 1 - w if black and white_view else w))
        a = to_array(recs)
        rng.shuffle(a)
        tmp = store.DATA / "part.tmp"
        with open(tmp, "wb") as f:
            np.save(f, a)
        store.replace(tmp, store.DATA / f"shard_{have:05d}.npy")
        have += 1
        total += len(a)
        items = []
        store.write_json(store.DATA / "progress.json", {"lines": lines, "white_view": white_view})

    for line in text:
        lines += 1
        if lines % 5000 == 0:
            if store.stopping():
                raw.cache.close()
                return
            while store.holding() and not store.stopping():
                time.sleep(1)
        if lines <= skip:
            continue
        try:
            it = read_line(line)
        except (KeyError, ValueError, IndexError):
            it = None  # a damaged or unusual line
        if it:
            items.append(it)
        if len(items) >= SHARD:
            flush()
            if total >= want:
                break
        if lines % 2000 == 0 and time.time() - last > 1:
            last = time.time()
            store.write_json(status, {"have": total + len(items), "want": want, "mb": round(raw.at / 1e6)})
    store.write_json(status, {"have": total, "want": min(want, total), "mb": round(raw.at / 1e6), "done": True})
    raw.cache.close()
    CACHE.unlink(missing_ok=True)
