"""Finds Stockfish, or downloads the official release from GitHub."""
import io, os, platform, shutil, sys, tarfile, urllib.request, zipfile
from pathlib import Path
import chess.engine
from .store import ROOT

BASE = "https://github.com/official-stockfish/Stockfish/releases/download/sf_19/"
FOLDER = ROOT / "stockfish"


def find():
    if os.environ.get("STOCKFISH"):
        return os.environ["STOCKFISH"]
    if FOLDER.exists():
        for p in sorted(FOLDER.rglob("stockfish*")):
            if p.is_file() and (p.suffix == ".exe" if os.name == "nt" else os.access(p, os.X_OK)):
                return str(p)
    return shutil.which("stockfish")


def ensure():
    found = find()
    if found:
        return found
    arm = platform.machine().lower() in ("arm64", "aarch64")
    if os.name == "nt":
        name = f"stockfish-windows-{'arm64' if arm else 'x86-64'}-universal.zip"
    elif sys.platform == "darwin":
        name = "stockfish-macos-universal.tar.gz"
    else:
        name = f"stockfish-linux-{'arm64' if arm else 'x86-64'}-universal.tar.gz"
    print(f"Downloading Stockfish 19 (about 78 MB): {BASE + name}")
    blob = io.BytesIO(urllib.request.urlopen(BASE + name, timeout=60).read())
    FOLDER.mkdir(exist_ok=True)
    if name.endswith(".zip"):
        zipfile.ZipFile(blob).extractall(FOLDER)
    else:
        tarfile.open(fileobj=blob).extractall(FOLDER, filter="data")
    found = find()
    if not found:
        raise RuntimeError(f"Downloaded Stockfish but could not find the program in {FOLDER}")
    return found


def open_engine(**options):
    e = chess.engine.SimpleEngine.popen_uci(find())
    e.configure({"Threads": 1, "Hash": 32, **options})
    return e
