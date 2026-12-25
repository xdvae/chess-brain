"""Plays against you in the browser.

Runs in a process of its own and on the processor, so it never takes graphics memory from the
training and cannot bring anything else down.
"""
import os
import chess
import torch
from . import store
from .arena import tiles
from .net import load_brain
from .search import Thinker


def serve(pipe):
    torch.set_num_threads(max(1, min(4, (os.cpu_count() or 2) // 2)))
    key = brain = None
    while True:
        try:
            req = pipe.recv()
        except EOFError:  # the main program is gone
            return
        try:
            path = find(str(req.get("brain", "latest")))
            now = (path, path.stat().st_mtime)
            if now != key:
                brain, key = Thinker(load_brain(path, "cpu")[0]), now
            answer = reply(brain, req)
        except (ValueError, KeyError, TypeError, OSError) as e:
            answer = {"error": str(e)}
        pipe.send(answer)


def find(name):
    if name not in ("champion", "latest") and not name.isdigit():
        raise ValueError("Unknown brain")
    path = store.SNAPS / f"{int(name):012d}.pt" if name.isdigit() else store.RUN / f"{name}.pt"
    if not path.exists():
        raise ValueError("That brain has not been saved yet. Give it a minute.")
    return path


def reply(brain, req):
    board = chess.Board()
    for u in req.get("moves", []):
        m = chess.Move.from_uci(u)
        if m not in board.legal_moves:
            raise ValueError(f"{u} is not a legal move")
        board.push(m)
    r = {"over": over(board)}
    (judged, maps) = brain.judge([board], peek=True)
    moves, p, v = judged[0]
    if not r["over"] and req.get("reply"):
        tries = max(0, min(3000, int(req.get("tries", 0))))
        if tries:
            root = brain.think([board], tries, 8)[0]
            m, v = root.best()
            share = root.n / max(1, root.n.sum())
        else:
            m, share = moves[int(p.argmax())], p
        r["ideas"] = [{"uci": moves[i].uci(), "san": board.san(moves[i]), "share": float(share[i])} for i in share.argsort()[::-1][:5]]
        r["move"], r["san"] = m.uci(), board.san(m)
        board.push(m)
        v = -v
        r["over"] = over(board)
    white = (v + 1) / 2 if board.turn else (1 - v) / 2
    return {**r, "white": white, "maps": tiles(maps), "fen": board.fen(),
            "legal": [m.uci() for m in board.legal_moves] if not r["over"] else [],
            "check": chess.square_name(board.king(board.turn)) if board.is_check() else None}


def over(b):
    o = b.outcome(claim_draw=False)
    if o:
        why = {1: "checkmate", 2: "stalemate", 3: "not enough pieces left"}.get(o.termination.value, "draw")
        return {"result": o.result(), "why": why}
    if b.is_repetition(3):
        return {"result": "1/2-1/2", "why": "same position three times"}
    if b.halfmove_clock >= 100:
        return {"result": "1/2-1/2", "why": "fifty moves without progress"}
    return None
