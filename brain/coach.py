"""The coach. Goes through the brain's own exam games with full Stockfish.

Every move is compared with the best one. Good moves are confirmed, bad ones come back as lessons:
the same position, with the move it should have played. Mistakes are repeated more often.
"""
import time
from collections import deque
import chess, chess.engine
import numpy as np
from . import store
from .encode import board_record, to_array, win_chance
from .stockfish import open_engine


def chance(score):
    return win_chance(score.score(), score.mate()) if score.mate() is None or score.mate() != 0 else 0.0


def main():
    cfg = store.settings()
    engine = open_engine(Hash=64)
    path = store.RUN / "coach.json"
    st = store.read_json(path) or {"perfect": 0, "fine": 0, "mistake": 0, "blunder": 0}
    st.setdefault("examples", [])
    recent = deque(st.get("recent", []), 2000)
    out = []
    limit = chess.engine.Limit(nodes=cfg["coach_nodes"])

    def hand_in():
        nonlocal out
        if out:
            # the .tmp name keeps the trainer from reading half a file
            tmp = store.LESSONS / "part.tmp"
            with open(tmp, "wb") as f:
                np.save(f, to_array(out))
            store.replace(tmp, store.LESSONS / f"lesson_{time.time_ns()}.npy")
            out = []

    said = 0
    try:
        while not store.stopping():
            store.wait_while_paused()
            jobs = sorted(store.HOMEWORK.glob("*.json"))
            if not jobs:
                time.sleep(1)
                continue
            for fen, uci in store.read_json(jobs[0]) or []:
                if store.stopping() or store.control()["paused"]:
                    break
                b, played = chess.Board(fen), chess.Move.from_uci(uci)
                r = engine.analyse(b, limit)
                if not r.get("pv"):
                    continue
                best, w = r["pv"][0], chance(r["score"].relative)
                if best.promotion not in (None, chess.QUEEN):
                    continue
                lost = 0.0
                if played != best:
                    lost = max(0.0, w - chance(engine.analyse(b, limit, root_moves=[played])["score"].relative))
                kind = "perfect" if played == best else "fine" if lost < 0.1 else "mistake" if lost < 0.25 else "blunder"
                st[kind] += 1
                recent.append(kind[0])
                rec = board_record(b, best, w)
                out += [rec] * {"perfect": 1, "fine": 1, "mistake": 3, "blunder": 4}[kind]
                if kind == "blunder":
                    st["examples"] = (st["examples"] + [{"fen": fen, "played": uci, "best": best.uci(), "from": w, "to": w - lost}])[-12:]
                if time.time() - said > 1:
                    said = time.time()
                    st["recent"] = list(recent)
                    store.write_json(path, {**st, "waiting": len(jobs)})
                if len(out) >= 5000:
                    hand_in()
            else:
                jobs[0].unlink(missing_ok=True)
                hand_in()
                continue
            time.sleep(0.2)
    finally:
        hand_in()
        engine.quit()
