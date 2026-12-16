"""Fetch pinned public upstream without executing its code."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "workspace" / "agentmem"
REV = "14a5b85b143285029fb72958424d903d8fe4b08c"
URL = "https://github.com/oxgeneral/agentmem.git"

def git(*args):
    subprocess.run(["git", *args], check=True)

def main():
    DEST.parent.mkdir(parents=True, exist_ok=True)
    if DEST.exists():
        raise SystemExit("Destination already exists; inspect or remove the disposable checkout manually.")
    git("clone", "--no-checkout", URL, str(DEST))
    git("-C", str(DEST), "checkout", "--detach", REV)
    actual = subprocess.check_output(["git", "-C", str(DEST), "rev-parse", "HEAD"], text=True).strip()
    if actual != REV:
        raise SystemExit("Upstream revision mismatch")
    print("Pinned upstream fetched; review source before running tests.")

if __name__ == "__main__":
    main()
