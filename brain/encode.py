"""Turns chess positions into numbers.

The board is always seen from the side that is about to move: for Black it is flipped and the
colours are swapped. So the network only ever has to learn "my pieces" and "their pieces".

One position = 37 bytes:
  0..31  the 64 squares, two per byte. 0 empty, 1-6 my P N B R Q K, 7-12 theirs
  32     castling rights (4 bits) and en passant file (4 bits)
  33,34  the best move, from * 64 + to
  35,36  chance of winning for the side to move, 0..65535
"""
import math
import chess
import numpy as np

SIZE = 37
PIECES = {c: i + 1 for i, c in enumerate("PNBRQKpnbrqk")}
SWAP = [0, 7, 8, 9, 10, 11, 12, 1, 2, 3, 4, 5, 6]


def win_chance(cp=None, mate=None):
    """Lichess's formula for turning an engine score into a chance of winning."""
    if mate is not None:
        return 1.0 if mate > 0 else 0.0
    return 1 / (1 + math.exp(-0.00368208 * max(-3000, min(3000, cp))))


def pack(squares, castle, ep, move=0, win=0.5):
    r = bytearray(SIZE)
    for i in range(32):
        r[i] = squares[2 * i] | squares[2 * i + 1] << 4
    r[32] = castle | ep << 4
    r[33] = move & 255
    r[34] = move >> 8
    v = int(win * 65535)
    r[35] = v & 255
    r[36] = v >> 8
    return bytes(r)


def parse_fen(fen):
    """Fast FEN reader. Returns (squares, castling, en passant file + 1, black to move)."""
    parts = fen.split(" ")
    sq = [0] * 64
    i = 56
    for c in parts[0]:
        if c == "/":
            i -= 16
        elif c.isdigit():
            i += int(c)
        else:
            sq[i] = PIECES[c]
            i += 1
    black = parts[1] == "b"
    rights = parts[2]
    castle = ("K" in rights) | ("Q" in rights) << 1 | ("k" in rights) << 2 | ("q" in rights) << 3
    ep = 0 if parts[3] == "-" else ord(parts[3][0]) - 96
    if black:
        sq = [SWAP[sq[s ^ 56]] for s in range(64)]
        castle = (castle >> 2) | (castle & 3) << 2
    return sq, castle, ep, black


def parse_move(uci, sq, black):
    """Move number for a UCI move. None if it is a promotion to something other than a queen."""
    if len(uci) > 4 and uci[4] != "q":
        return None
    a = ord(uci[0]) - 97 + 8 * (ord(uci[1]) - 49)
    b = ord(uci[2]) - 97 + 8 * (ord(uci[3]) - 49)
    if black:
        a ^= 56
        b ^= 56
    if sq[a] == 6 and sq[b] == 4:  # "king takes own rook" is how Chess960 notation writes castling
        b = 6 if b > a else 2
    return a * 64 + b


def move_index(m, black):
    return (m.from_square ^ 56) * 64 + (m.to_square ^ 56) if black else m.from_square * 64 + m.to_square


def board_record(board, move=None, win=0.5):
    """Same 37 bytes, from a python-chess board."""
    black = board.turn == chess.BLACK
    flip = 56 if black else 0
    sq = [0] * 64
    for s, p in board.piece_map().items():
        sq[s ^ flip] = p.piece_type + (0 if p.color == board.turn else 6)
    me, you = board.turn, not board.turn
    castle = (board.has_kingside_castling_rights(me) | board.has_queenside_castling_rights(me) << 1 |
              board.has_kingside_castling_rights(you) << 2 | board.has_queenside_castling_rights(you) << 3)
    ep = chess.square_file(board.ep_square) + 1 if board.has_legal_en_passant() else 0
    return pack(sq, castle, ep, move_index(move, black) if move else 0, win)


def useful_moves(board):
    """Legal moves, leaving out promotions to anything but a queen."""
    return [m for m in board.legal_moves if m.promotion in (None, chess.QUEEN)]


def to_array(records):
    return np.frombuffer(b"".join(records), dtype=np.uint8).reshape(-1, SIZE).copy()
