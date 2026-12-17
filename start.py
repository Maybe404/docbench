"""Local bootstrap with no model downloads. All application code runs from this folder."""

import argparse
import hashlib
import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
LOCK = ROOT / "requirements.txt"
STAMP = VENV / ".docbench-installed"


def main():
    p = argparse.ArgumentParser(description="Start local DocBench on 127.0.0.1")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--check", action="store_true", help="Check runtime and starter pack, then exit")
    p.add_argument("--install", action="store_true", help="Re-check dependencies with pip")
    args = p.parse_args()
    if sys.version_info < (3, 11) or not (1 <= args.port <= 65535):
        raise SystemExit("Python 3.11+ and a port in 1-65535 are required. Python 3.12 is recommended.")
    os.chdir(ROOT)
    os.environ["PYTHONUTF8"] = "1"
    if not PYTHON.is_file():
        if VENV.exists() and any(VENV.iterdir()):
            raise SystemExit("Existing .venv cannot be reused. Choose a fresh project folder.")
        print("Creating .venv ...", flush=True)
        venv.EnvBuilder(with_pip=True).create(str(VENV))
    key = hashlib.sha256(LOCK.read_bytes()).hexdigest()
    if args.install or not STAMP.exists() or STAMP.read_text().strip() != key:
        print("Installing local runtime from requirements.txt ...", flush=True)
        subprocess.run(
            [str(PYTHON), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(LOCK)],
            check=True,
        )
        subprocess.run([str(PYTHON), "-m", "pip", "check"], check=True)
        STAMP.write_text(key, encoding="ascii")
    if args.check:
        for argv in [["lab", "list"], ["lab", "verify", "starter", "--deep"]]:
            subprocess.run([str(PYTHON), "-m", *argv], check=True)
        return 0
    print(f"Open http://127.0.0.1:{args.port}   ·   Ctrl+C to stop", flush=True)
    os.execv(str(PYTHON), [str(PYTHON), "-m", "lab", "web", "--port", str(args.port)])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
