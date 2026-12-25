"""The opponents. Kept apart so the web page can read it without loading PyTorch."""

# (name, rating, Stockfish strength or None for full power, share of its moves that are random)
# Ratings from 1320 up are Stockfish's own scale. The ones below are measured by us, see README.
LADDER = [
    ("Random mover", 0, 1320, 1.0),
    ("Stockfish, 3 in 4 moves random", 210, 1320, 0.75),
    ("Stockfish, half its moves random", 500, 1320, 0.5),
    ("Stockfish, 1 in 4 moves random", 760, 1320, 0.25),
    ("Stockfish, 1 in 10 moves random", 1030, 1320, 0.1),
    *[(f"Stockfish {e}", e, e, 0.0) for e in (1320, 1500, 1650, 1800, 1950, 2100, 2250, 2400, 2600, 2800, 3000)],
    ("Full Stockfish", 3600, None, 0.0),
]
