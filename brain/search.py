"""Choosing moves.

Instinct: one look at the board, play the move the network likes most.
Thinking: a small tree search (the AlphaZero kind). It tries out its favourite moves in its head,
asks the network how good the resulting positions are, and plays the move it explored the most.
"""
import math
import chess
import numpy as np
import torch
from .encode import board_record, move_index, to_array, useful_moves
from .net import planes


class Thinker:
    def __init__(self, net):
        self.net = net
        self.device = next(net.parameters()).device

    @torch.inference_mode()
    def judge(self, boards, peek=False):
        """For each board: (legal moves, how much it likes each, expected result -1..1)."""
        rec = torch.from_numpy(to_array([board_record(b) for b in boards])).to(self.device)
        with torch.autocast(self.device.type, enabled=self.device.type == "cuda"):
            out = self.net(planes(rec), peek)
        logits = out[0].float().cpu().numpy()
        values = (torch.sigmoid(out[1].float()) * 2 - 1).cpu().numpy()
        res = []
        for b, l, v in zip(boards, logits, values):
            moves = useful_moves(b)
            black = b.turn == chess.BLACK
            p = l[[move_index(m, black) for m in moves]] if moves else np.zeros(0, np.float32)
            if moves:
                p = np.exp(p - p.max())
                p /= p.sum()
            res.append((moves, p, float(v)))
        return (res, out[2][0].float().cpu().numpy()) if peek else res

    def instinct(self, boards):
        return [(m[int(p.argmax())], v) for m, p, v in self.judge(boards)]

    def think(self, boards, tries, per_step=1):
        """Search several games at once, so the graphics card always gets a full plate."""
        roots = [Node(*j) for j in self.judge(boards)]
        done = 0
        while done < tries:
            leaves, asks = [], []
            for root, board in zip(roots, boards):
                for _ in range(min(per_step, tries - done)):
                    leaf = root.descend(board)
                    if leaf:
                        leaves.append(leaf)
                        asks.append(leaf[2])
            if asks:
                for (path, move_at, _), judged in zip(leaves, self.judge(asks)):
                    parent, i = path[-1]
                    if parent.kids[i] is None:
                        parent.kids[i] = Node(*judged)
                    backup(path, judged[2])
            done += per_step
        return roots


class Node:
    __slots__ = ("moves", "p", "n", "w", "kids", "value")

    def __init__(self, moves, p, value):
        self.moves, self.p, self.value = moves, p, value
        self.n = np.zeros(len(moves), np.float32)
        self.w = np.zeros(len(moves), np.float32)
        self.kids = [None] * len(moves)

    def pick(self):
        total = self.n.sum()
        q = np.where(self.n > 0, self.w / np.maximum(self.n, 1), self.value - 0.25)
        return int((q + 1.6 * self.p * math.sqrt(total + 1) / (1 + self.n)).argmax())

    def descend(self, board):
        """Walk down to a position it has not judged yet. Finished games are scored on the spot."""
        node, path, depth = self, [], 0
        result = None
        while True:
            i = node.pick()
            path.append((node, i))
            node.n[i] += 1
            node.w[i] -= 1  # pretend it lost, so the next try in this batch looks elsewhere
            board.push(node.moves[i])
            depth += 1
            kid = node.kids[i]
            if kid is None:
                result = finished(board)
                break
            if not kid.moves or board.is_repetition(2) or board.is_insufficient_material() or board.halfmove_clock >= 100:
                result = finished(board) or 0.0
                break
            node = kid
        leaf = None if result is not None else (path, i, board.copy(stack=False))
        for _ in range(depth):
            board.pop()
        if result is not None:
            backup(path, result)
        return leaf

    def best(self):
        i = int((self.n + self.p * 0.01).argmax())
        q = self.w[i] / self.n[i] if self.n[i] else self.value
        return self.moves[i], float(q)


def finished(board):
    """Result for the side to move if the game is over here, else None."""
    if board.is_checkmate():
        return -1.0
    if (board.is_insufficient_material() or board.halfmove_clock >= 100 or board.is_repetition(2)
            or not any(board.generate_legal_moves())):
        return 0.0
    return None


def backup(path, value):
    """value: result for the side to move at the leaf. Flips at every step back up."""
    for node, i in reversed(path):
        value = -value
        node.w[i] += value + 1  # +1 undoes the pretend loss
