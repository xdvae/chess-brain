# Chess brain

A neural network that starts as random numbers and learns chess from Stockfish, on your own laptop.
You watch it climb a ladder of opponents, and you can play against it at any age.

## Play the trained brain

The trained brains are included, so you can play without training anything:

- **Windows:** `python start.py --play-only`
- **Linux:** `python3 start.py --play-only`

| File | Positions studied |
| --- | --- |
| `run/champion.pt` | 27.5 million. The winner of the last duel. |
| `run/latest.pt` | 42.7 million. The newest one. |
| `run/snapshots/` | Its younger selves, from 10 thousand to 20 million |

It learned from 20 million different Lichess positions, seeing many of them more than once, in about
1.9 hours of training on an RTX 3050 laptop. It has 3.2 million parameters. In its last exams it was rated roughly 1990 on
instinct and 2460 thinking ahead. Those are approximate, see [About the ratings](#about-the-ratings).

Starting **without** `--play-only` trains a new brain from zero and replaces `run/latest.pt`. The optimizer
state needed to continue this training is not included.

## Run it

You need Python 3.10 or newer (3.11 to 3.13 is the safest choice), 64-bit.

- **Windows:** double-click `start.bat`
- **Linux:** `python3 start.py`

The first start sets everything up by itself, which takes a while:

| What | Size |
| --- | --- |
| PyTorch with CUDA, into `.venv` in this folder | a few GB |
| Stockfish 19, from its official GitHub page | 78 MB |
| 20 million positions from the Lichess database, streamed while it trains | roughly 1 GB |

Then your browser opens http://localhost:8000. Press Ctrl+C in the terminal to stop. Everything is saved,
and the next start carries on where it left off.

## How it learns

1. **The books.** Lichess publishes positions that Stockfish already analysed. The network sees a position,
   guesses the best move and who is winning, and is corrected. Every weight gets nudged a tiny bit toward the
   right answer. That is backpropagation.
2. **Its own mistakes.** The coach goes through its exam games with full Stockfish. Good moves are confirmed.
   Mistakes come back as extra lessons, with the move it should have played.
3. **Survival of the strongest.** Every hour the newest brain plays 80 games against the champion. If it scores
   half or more, it takes the crown. If it loses badly, training goes back to the champion's weights.

**Exams.** *Instinct* plays the first move that comes to mind. *Thinking ahead* tries out moves in its head
first. Each has its own place on the ladder.

## Leaving it alone, and using your phone

| File | What it does |
| --- | --- |
| `phone-setup.bat` | Run once. Installs Tailscale, a private network between your own devices, and prints the address to open on your phone. |
| `server-mode.bat` | Use instead of `start.bat`. Asks you to save, closes other apps and the desktop, stops the laptop sleeping, and runs the brain. Ctrl+C in its window brings everything back. |
| `normal-mode.bat` | Brings the desktop and power settings back if server mode was closed the hard way. |

- **Power cut:** on battery, everything saves and rests. When power is back for 20 seconds, it carries on.
  Set `pause_on_battery` to `false` to switch this off.
- **Battery ran empty:** turn the laptop on and sign in to Windows. If it was in server mode, it starts by itself.
- **Internet gone:** training carries on, and the download waits. After a restart it reads what it already had from disk.
- **No Tailscale icon or a page that will not open on the phone:** check that both devices show as connected in Tailscale.

## The position maker

When the download is done, `brain/maker.py` starts making positions nobody has played: a real position, opening
or random endgame, a few random moves, then Stockfish finds the best move. Up to a quarter of each batch is these.
`maker_workers` is how many processor cores it uses. Set it to 0 to switch it off.

## Settings

Edit `settings.json`, then restart.

| Setting | Meaning |
| --- | --- |
| `maker_nodes` | How long Stockfish looks at each made position. Higher is better but fewer. |
| `hours` | How long you plan to train. It learns in big steps at first and small ones near the end, so set this honestly. Use 120 for five days. |
| `positions_millions` | How much to download. 20 is plenty overnight. For days, use 60 to 100 (about 37 MB of memory per million). |
| `channels`, `blocks` | Brain size. Changing it means starting a new brain: move the `run` folder away first. |
| `batch` | Lower it to 512 if you see "out of memory". |
| `thinking_moves` | How many tries "Thinking ahead" gets per move in exams. |

To raise `hours` later, just change it and restart.

## About the ratings

- From 1320 up, the opponents use Stockfish's own strength setting. That scale was set with much longer
  thinking time than we give it, so read the numbers as approximate. They are not a Lichess or FIDE rating.
- Below 1320, the opponents are Stockfish 1320 with some moves replaced by random ones. Their ratings
  (0, 210, 500, 760, 1030) come from matches of 120 to 160 games between neighbours.
- One match is 20 to 40 games, so the number jumps around. Watch the trend.

## Leaving it on for days

- Plug it in, and give it air: hard surface, vents free. "Laptop effort" at the top of the page slows it down.
- The program keeps Windows awake while it runs, but closing the lid can still put it to sleep.
- Turn off automatic Windows restarts, or just start it again afterwards.

## When something is wrong

- **It is not using my graphics card.** Update the NVIDIA driver, delete the `.venv` folder, start again.
- **Port 8000 is busy.** Change `port` in `settings.json`.
- **Out of memory.** Set `batch` to 512, or 256.
- **Anything else.** Look in `run/errors.log`.

Only want to play? `python start.py --play-only`

To start over with a fresh brain, delete the `run` folder and keep `data`.

## The files

| File | What is in it |
| --- | --- |
| `brain/net.py` | The neural network |
| `brain/train.py` | Showing it positions and correcting it |
| `brain/search.py` | Instinct and thinking ahead |
| `brain/arena.py` | Exams, the ladder, champion duels |
| `brain/coach.py` | Finding its mistakes and turning them into lessons |
| `brain/data.py`, `brain/encode.py` | Download, and positions as numbers |
| `main.py`, `web/` | Starts it all, and the page you look at |

Small simplification: it always promotes to a queen, and so do you when you play it here.

Positions: Lichess open database (CC0). Engine: Stockfish (GPL-3.0). Piece drawings: Colin M.L. Burnett, via python-chess (GPL).

## License

[GPL-3.0](LICENSE)
