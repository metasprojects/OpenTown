"""First-run checks. Run by Setup.bat (safe to run again).

  1. the Python packages work
  2. finds Teardown (Steam library folders, or --teardown PATH) and catalogues its OWN built-in parts
     (object names and sizes only; nothing of the game is copied into the tool or the maps)
  3. checks the CC0 prop library is present
Anything still missing is listed at the end with how to fix it; the app shows the same in its setup card.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE / "gen"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--teardown", help="the Teardown folder (the one with teardown.exe), if Steam search misses it")
    a = ap.parse_args()
    todo = []
    print("\n[1/3] Python packages")
    try:
        import duckdb, flask, numpy, PIL, requests, scipy, shapely, webview  # noqa: F401,E401
        print("  ok")
    except ImportError as e:
        print("  missing:", e)
        todo.append("Run Setup.bat again (a package did not install).")
    else:
        import duck_ext
        try:
            own = duck_ext.check(BASE / "data" / "cache" / "duckdb")
            print("  map reader ok" if own else "  map reader ok (the second way: maps work the same)")
        except duck_ext.NotReady as e:
            todo.append(str(e))
    print("\n[2/3] Teardown's built-in parts")
    import kit_scan
    b = kit_scan.find_builtin(a.teardown)
    if b is None:
        print("  Teardown not found in your Steam libraries.")
        todo.append("Start the tool and give the Teardown folder in the setup card, or run: Setup.bat --teardown \"D:\\...\\Teardown\"")
    else:
        rc = kit_scan.main(str(b))
        if rc:
            todo.append("Cataloguing Teardown's parts failed; see the message above.")
    print("\n[3/3] CC0 prop library")
    lib = BASE / "assets" / "library" / "library.json"
    if lib.exists():
        import json
        print(f"  {len(json.loads(lib.read_text(encoding='utf-8'))['items'])} props ready")
    else:
        todo.append("The prop library is missing: download the tool again (assets/library).")
    print()
    if todo:
        print("Still to do:")
        for t in todo:
            print("  -", t)
        return 0
    print("All set.")
    return 0


class Both:
    """The window and logs/setup.log at once ("report a problem" packs the log)."""

    def __init__(self, f):
        self.f, self.out = f, sys.stdout

    def write(self, t):
        self.out.write(t)
        self.f.write(t)

    def flush(self):
        self.out.flush()
        self.f.flush()


if __name__ == "__main__":
    (BASE / "logs").mkdir(exist_ok=True)
    with open(BASE / "logs" / "setup.log", "w", encoding="utf-8") as log_:
        sys.stdout = Both(log_)
        code = main()
        sys.stdout = sys.stdout.out
    sys.exit(code)
