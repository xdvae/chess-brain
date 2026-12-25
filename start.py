"""Run this one. First time: sets everything up. After that: just starts."""
import shutil, subprocess, sys, time, venv
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV = HERE / ".venv"
PY = ENV / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
TORCH = "https://download.pytorch.org/whl/"


def pip(*args):
    return subprocess.call([str(PY), "-m", "pip", "install", "--disable-pip-version-check", *args]) == 0


def works(code):
    return subprocess.call([str(PY), "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0


def setup():
    if not PY.exists():
        print("Making a private Python environment in .venv")
        venv.create(ENV, with_pip=True)
    if not works("import chess, zstandard, orjson, numpy") and not pip("chess", "zstandard", "orjson", "numpy"):
        sys.exit("Could not install the small packages. Check your internet and run this again.")
    if not works("import torch"):
        if shutil.which("nvidia-smi"):
            print("\nNVIDIA card found. Installing PyTorch with CUDA. This is a few GB, so give it time.\n")
            ok = any(pip("torch", "--index-url", TORCH + v) for v in ("cu126", "cu130", "cu132"))
        else:
            print("\nNo NVIDIA card found. Installing the normal PyTorch.\n")
            ok = pip("torch")
        if not ok:
            sys.exit("Could not install PyTorch. Try a Python version from 3.11 to 3.13 (64-bit) and run this again.")
    if shutil.which("nvidia-smi") and not works("import torch; assert torch.cuda.is_available()"):
        print("\nPyTorch cannot see your graphics card. Training would be very slow.\n"
              "Update the NVIDIA driver, delete the .venv folder, and run this again.\n")


if sys.version_info < (3, 10):
    sys.exit(f"You have Python {sys.version.split()[0]}. This needs 3.10 or newer: https://www.python.org/downloads/")
setup()
asked_to_stop, first, crashes = False, True, 0
while True:
    began = time.time()
    program = subprocess.Popen([str(PY), str(HERE / "main.py"), *sys.argv[1:]] + ([] if first else ["--no-browser"]), cwd=HERE)
    first, code = False, None
    while code is None:
        try:
            code = program.wait()
        except KeyboardInterrupt:  # Ctrl+C reaches main.py too. Let it finish saving.
            asked_to_stop = True
    if asked_to_stop or code in (0, 1, 2):  # 1 and 2: it already said what was wrong
        sys.exit(code)
    if code == 42:  # the Restart button on the page
        continue
    crashes = crashes + 1 if time.time() - began < 600 else 1
    pause = 12 if crashes <= 3 else 300  # the other parts notice, save and stop meanwhile
    print(f"The main program stopped unexpectedly. Starting it again in {pause} seconds...", flush=True)
    time.sleep(pause)
