"""Exams and duels.

Exam: a match against the opponent on its current rung of the ladder. Half the points or more and
it climbs. Two students sit the exam: Instinct (one look) and Thinking (looks ahead first).
Duel: every hour the newest brain plays the reigning champion. The winner is the one we keep.
"""
import math, random, time
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
import chess, chess.engine
from . import store
from .ladder import LADDER
from .net import load_brain
from .openings import OPENINGS
from .search import Thinker
from .stockfish import open_engine


class Opponents:
    """A few Stockfish programs playing many games between them."""

    def __init__(self, count, ms):
        self.ms, self.free, self.engines = ms, Queue(), []
        for _ in range(count):
            e = open_engine()
            self.engines.append(e)
            self.free.put(e)
        self.pool = ThreadPoolExecutor(count)

    def moves(self, boards, rung):
        _, _, elo, blunder = LADDER[rung]

        def one(b):
            if random.random() < blunder:
                return random.choice(list(b.legal_moves))
            e = self.free.get()
            try:
                opts = {"UCI_LimitStrength": elo is not None}
                if elo:
                    opts["UCI_Elo"] = elo
                return e.play(b, chess.engine.Limit(time=self.ms / 1000), options=opts, game=id(b)).move
            finally:
                self.free.put(e)
        return list(self.pool.map(one, boards))

    def close(self):
        for e in self.engines:
            try:
                e.quit()
            except Exception:
                pass


def new_games(n):
    lines = random.sample(OPENINGS, min(len(OPENINGS), math.ceil(n / 2)))
    lines += random.choices(OPENINGS, k=max(0, math.ceil(n / 2) - len(lines)))
    games = []
    for line in lines:
        for white in (True, False):
            b = chess.Board()
            for san in line.split():
                b.push_san(san)
            games.append((b, white))
    return games[:n]


def verdict(b):
    """'1-0', '0-1', '1/2-1/2', or None while the game goes on."""
    o = b.outcome(claim_draw=False)
    if o:
        return o.result()
    if b.is_repetition(3) or b.halfmove_clock >= 100 or b.ply() >= 240:
        return "1/2-1/2"
    return None


def play_match(games, ours, theirs, show, keep_going):
    """ours/theirs: boards -> moves. Returns our score per game and the positions we faced."""
    homework, score, live = [], [None] * len(games), 0
    while True:
        open_ = [i for i in range(len(games)) if score[i] is None]
        if not open_ or not keep_going():
            return score, homework
        for mover in (ours, theirs):
            turn = [i for i in open_ if score[i] is None and (games[i][0].turn == games[i][1]) == (mover is ours)]
            if not turn:
                continue
            for i, m in zip(turn, mover([games[i][0] for i in turn])):
                b, white = games[i]
                if mover is ours:
                    homework.append([b.fen(), m.uci()])
                b.push(m)
                r = verdict(b)
                if r:
                    score[i] = 0.5 if r == "1/2-1/2" else float((r == "1-0") == white)
            if score[live] is not None:
                left = [i for i in open_ if score[i] is None]
                live = left[0] if left else live
            show(games[live], score)


def estimate(rating, points, n):
    s = min(max(points / n, 0.5 / n), 1 - 0.5 / n)
    return rating + 400 * math.log10(s / (1 - s))


def main():
    cfg = store.settings()
    book = store.RUN / "arena.json"
    st = store.read_json(book) or {"instinct": {"rung": 0, "rating": None}, "thinking": {"rung": 0, "rating": None},
                                   "duels": [], "last_duel": 0, "games": 0}
    latest, champion = store.RUN / "latest.pt", store.RUN / "champion.pt"
    while not latest.exists():
        if store.stopping():
            return
        time.sleep(1)
    def keep_going():
        store.wait_while_paused()
        return not store.stopping()

    fish = Opponents(cfg["stockfish_workers"], cfg["stockfish_ms"])

    def show(title, them, thinker, last=[0]):
        def f(game, score):
            if time.time() - last[0] < 0.7:
                return
            last[0] = time.time()
            b, white = game
            judged, maps = thinker.judge([b], peek=True)
            _, _, v = judged[0]
            if b.turn != white:
                v = -v
            done = [s for s in score if s is not None]
            store.write_json(store.RUN / "live.json", {
                "title": title, "them": them, "fen": b.fen(), "last": b.peek().uci() if b.move_stack else None, "white": white,
                "confidence": (v + 1) / 2, "won": done.count(1.0), "drawn": done.count(0.5), "lost": done.count(0.0),
                "total": len(score), "maps": tiles(maps), "at": time.time()})
        return f

    def exam(kind, brain, info):
        """Keep playing up the ladder until a rung holds it."""
        t = st[kind]
        while keep_going():
            name, rating, _, _ = LADDER[t["rung"]]
            # games are played in batches: thinking is slower, so it gets half as many
            n = cfg["exam_games"] if kind == "instinct" else max(10, cfg["exam_games"] // 2)
            if kind == "instinct":
                ours = lambda bs: [m for m, _ in brain.instinct(bs)]
            else:
                ours = lambda bs: [r.best()[0] for r in brain.think(bs, cfg["thinking_moves"], 2)]
            title = "Instinct" if kind == "instinct" else "Thinking ahead"
            score, homework = play_match(new_games(n), ours, lambda bs: fish.moves(bs, t["rung"]), show(title, name, brain), keep_going)
            if None in score:
                return
            points = sum(score)
            t["rating"] = estimate(rating, points, n)
            t["result"] = {"against": name, "won": score.count(1.0), "drawn": score.count(0.5), "lost": score.count(0.0)}
            st["games"] += n
            passed = points / n >= 0.5
            store.append_line(store.RUN / "exams.jsonl", {"h": info["hours"], "seen": info["seen"], "kind": kind, "rung": t["rung"],
                                                         "rating": t["rating"], "score": points / n, "passed": passed, "at": time.time()})
            if len(list(store.HOMEWORK.glob("*.json"))) < 40:
                store.write_json(store.HOMEWORK / f"{time.time_ns()}.json", homework)
            if passed and t["rung"] < len(LADDER) - 1:
                t["rung"] += 1
            elif points / n < 0.1 and t["rung"]:
                t["rung"] -= 1
                passed = False
            store.write_json(book, st)
            if not passed or t["rung"] == len(LADDER) - 1:
                return

    def duel(new, info):
        """Newest brain against the champion."""
        if not champion.exists():
            store.replace(copy(latest), champion)
            st["last_duel"] = info["hours"]
            return
        old, old_info = load_brain(champion)
        old = Thinker(old)
        n = 80
        score, _ = play_match(new_games(n), lambda bs: [m for m, _ in new.instinct(bs)], lambda bs: [m for m, _ in old.instinct(bs)],
                              show("Newest brain", "the champion", new), keep_going)
        if None in score:
            return
        s = sum(score) / n
        if s >= 0.5:
            store.replace(copy(latest), champion)
            what = "new champion"
        elif s < 0.35:
            store.write_json(store.RUN / "rollback.json", {})
            what = "sent back"
        else:
            what = "champion stays"
        st["last_duel"] = info["hours"]
        st["duels"] = (st["duels"] + [{"h": info["hours"], "score": s, "what": what}])[-50:]
        store.write_json(book, st)

    def copy(path):
        tmp = store.RUN / "champion.tmp"
        tmp.write_bytes(held["bytes"])
        return tmp

    held = {"bytes": b"", "seen": -1}
    last_exam = {"seen": -1, "at": 0}
    try:
        while keep_going():
            wait = cfg["exam_every_minutes"] * 60
            early = 2 * 60 if st["games"] < 1500 else wait  # look in more often while it is a baby
            if time.time() - last_exam["at"] < min(wait, early):
                time.sleep(1)
                continue
            data = latest.read_bytes()
            tmp = store.RUN / "exam.pt"
            tmp.write_bytes(data)
            net, info = load_brain(tmp)
            if info["seen"] == last_exam["seen"]:
                time.sleep(2)
                continue
            held = {"bytes": data, "seen": info["seen"]}
            brain = Thinker(net)
            # a baby improves fast, so its first duels come sooner
            gap = min(cfg["duel_every_minutes"] / 60, max(5 / 60, st["last_duel"] / 2))
            if not champion.exists() or info["hours"] - st["last_duel"] >= gap:
                duel(brain, info)
            exam("instinct", brain, info)
            exam("thinking", brain, info)
            last_exam = {"seen": info["seen"], "at": time.time()}
    finally:
        fish.close()


def tiles(maps, count=48):
    """The last layer's busiest neurons, squeezed to one character per square for the web page."""
    order = maps.reshape(len(maps), -1).std(1).argsort()[::-1][:count]
    top = maps[order]
    peak = top.reshape(len(top), -1).max(1)[:, None, None] + 1e-6
    q = (top / peak * 9).clip(0, 9).astype(int)
    return ["".join(map(str, t.reshape(-1))) for t in q]
