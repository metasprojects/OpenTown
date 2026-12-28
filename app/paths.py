"""Where the tool keeps things: everything inside its own folder."""
import json
import shutil
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
GEN = BASE / "gen"
BENCH = BASE / "bench"
DATA = BASE / "data"
BUILDS = BASE / "builds"
RESULTS = BASE / "research" / "bench"
LOGS = BASE / "logs"
CACHE = BASE / "cache"
PY = sys.executable
BASH = shutil.which("bash") or r"C:\Program Files\Git\bin\bash.exe"
sys.path.insert(0, str(GEN))
import product  # noqa: E402  (name, version, services: product.json)

APP_VERSION = product.VERSION
# in-game benchmark PC: developer only, from config/pc.json (not part of the public tool)
_pc = BASE / "config" / "pc.json"
_PC = json.loads(_pc.read_text(encoding="utf-8")) if _pc.exists() else {}
PC_HOST = _PC.get("host")
PC_KEY = _PC.get("key")
PC_KNOWN = _PC.get("known_hosts")
# only where it can work: a copy of this folder on another computer (the gaming PC itself) has pc.json but not the key file
PC_TEST = bool(PC_HOST and PC_KEY and Path(PC_KEY).is_file()) and (BASE / "bench").exists()
_app = BASE / "config" / "app.json"
AUTHOR = (json.loads(_app.read_text(encoding="utf-8")).get("author", "") if _app.exists() else "")
for d in (DATA, BUILDS, RESULTS, LOGS, CACHE):
    d.mkdir(parents=True, exist_ok=True)
