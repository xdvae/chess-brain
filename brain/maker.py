"""The position maker. Starts once the download is done, so the brain never runs out of new things.

Every position begins somewhere real or possible, gets a few random moves so it becomes one that
nobody has seen, and is then played on. Stockfish finds the best move for each.
  60%  a random position from the library, sent off in a new direction
  20%  a random opening
  20%  an endgame: a few pieces on random squares, following the rules
"""
import os, random, threading, time
import chess, chess.engine
import numpy as np
from . import store
from .encode import SIZE, board_record, to_array, win_chance
from .openings import OPENINGS
from .stockfish import open_engine

KEEP_FILES = 400
BITS = 27  # memory of what was already played: 134 million boxes, 16 MB


def board_from(rec):
    """37 bytes back to a board. The side to move always comes out as White, which is all the brain sees."""
    b = chess.Board(None)
    for i in range(64):
        p = (rec[i // 2] >> (4 * (i % 2))) & 15
        if p:
            b.set_piece_at(i, chess.Piece((p - 1) % 6 + 1, p <= 6))
    for bit, sq in enumerate((chess.H1, chess.A1, chess.H8, chess.A8)):
        if rec[32] >> bit & 1:
            b.castling_rights |= chess.BB_SQUARES[sq]
    if rec[32] >> 4:
        b.ep_square = 40 + (rec[32] >> 4) - 1
    return b


def random_endgame():
    while True:
        b = chess.Board(None)
        squares = random.sample(range(64), random.randint(3, 7))
        for i, sq in enumerate(squares):
            kind = chess.KING if i < 2 else random.choices((1, 2, 3, 4, 5), (6, 1, 1, 3, 1))[0]
            if kind == chess.PAWN and not 8 <= sq < 56:
                kind = chess.ROOK
            b.set_piece_at(sq, chess.Piece(kind, i == 0 if i < 2 else random.random() < 0.5))
        b.turn = random.random() < 0.5
        if b.is_valid() and not b.is_game_over():
            return b


class Maker:
    def __init__(self, cfg):
        self.limit = chess.engine.Limit(nodes=cfg["maker_nodes"])
        self.lock = threading.Lock()
        self.out, self.total = [], (store.read_json(store.RUN / "maker.json") or {}).get("made", 0)
        self.seen = np.zeros(1 << BITS - 3, np.uint8)
        self.files = sorted(store.DATA.glob("shard_*.npy"))
        self.since, self.at = 0, time.time()

    def is_new(self, rec):
        h = hash(rec[:33]) & (1 << BITS) - 1
        with self.lock:
            old = self.seen[h >> 3] >> (h & 7) & 1
            self.seen[h >> 3] |= 1 << (h & 7)
        return not old

    def start(self):
        x = random.random()
        if x < 0.2:
            return random_endgame()
        if x < 0.4 or not self.files:
            b = chess.Board()
            for san in random.choice(OPENINGS).split():
                b.push_san(san)
        else:
            shard = np.load(random.choice(self.files), mmap_mode="r")
            b = board_from(shard[random.randrange(len(shard))].tolist())
            if not b.is_valid():
                return self.start()
        for _ in range(random.randint(1, 4)):
            moves = list(b.legal_moves)
            if not moves:
                break
            b.push(random.choice(moves))
        return b

    def work(self):
        engine = open_engine()
        try:
            while not store.stopping():
                store.wait_while_paused()
                b = self.start()
                for _ in range(14):
                    if b.is_game_over() or store.stopping():
                        break
                    if self.is_new(board_record(b)):
                        r = engine.analyse(b, self.limit)
                        if not r.get("pv"):
                            break
                        best, score = r["pv"][0], r["score"].relative
                        w = win_chance(score.score(), score.mate())
                        # won and lost positions teach little, so keep only some of them
                        if best.promotion in (None, chess.QUEEN) and (0.03 < w < 0.97 or random.random() < 0.25):
                            self.add(board_record(b, best, w))
                        b.push(best if random.random() < 0.7 else random.choice(list(b.legal_moves)))
                    else:
                        b.push(random.choice(list(b.legal_moves)))
        finally:
            try:
                engine.quit()
            except chess.engine.EngineError:
                pass

    def add(self, rec):
        with self.lock:
            self.out.append(rec)
            self.total += 1
            self.since += 1
            if len(self.out) >= 20_000:
                self.hand_in()

    def hand_in(self):
        if not self.out:
            return
        tmp = store.MADE / "part.tmp"
        with open(tmp, "wb") as f:
            np.save(f, to_array(self.out))
        store.replace(tmp, store.MADE / f"made_{time.time_ns()}.npy")
        self.out = []
        for old in sorted(store.MADE.glob("made_*.npy"))[:-KEEP_FILES]:
            try:
                old.unlink()
            except OSError:
                pass

    def report(self):
        now = time.time()
        with self.lock:
            store.write_json(store.RUN / "maker.json", {"made": self.total, "speed": self.since / max(1, now - self.at)})
            self.since, self.at = 0, now


def main():
    cfg = store.settings()
    if cfg["maker_workers"] < 1:
        return
    while not (store.read_json(store.RUN / "data.json") or {}).get("done"):
        if store.stopping():
            return
        time.sleep(2)
    m = Maker(cfg)
    problems = []

    def run():
        try:
            m.work()
        except Exception as e:
            problems.append(e)
    threads = [threading.Thread(target=run, daemon=True) for _ in range(min(cfg["maker_workers"], os.cpu_count() or 1))]
    for t in threads:
        t.start()
    while not store.stopping() and not problems:
        time.sleep(3)
        m.report()
    for t in threads:
        t.join(10)
    with m.lock:
        m.hand_in()
    if problems and not store.stopping():
        raise problems[0]
