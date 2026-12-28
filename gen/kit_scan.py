"""Build the catalogue of Teardown's own parts (BUILT-IN kit) from the player's OWN game install.

The public tool never ships Teardown's files or a copy of their data: on first run it finds the game (Steam library
folders, or a path the user gives), reads each built-in .vox's object names and sizes, and writes them to
data/kit_catalog.json next to the tool. Maps then reference BUILT-IN/... at runtime, as before.

    kit_scan.py [TEARDOWN_DIR_or_BUILT-IN_DIR]
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from voxio import read_objects  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "data" / "kit_catalog.json"


def steam_libraries():
    """Steam library folders from the registry path and libraryfolders.vdf (Windows)."""
    roots = []
    for base in (os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), os.environ.get("ProgramFiles", r"C:\Program Files")):
        roots.append(Path(base) / "Steam")
    try:
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"), (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for val in ("SteamPath", "InstallPath"):
                        try:
                            roots.append(Path(winreg.QueryValueEx(k, val)[0]))
                        except OSError:
                            pass
            except OSError:
                pass
    except ImportError:
        pass
    libs = []
    for r in roots:
        vdf = r / "steamapps" / "libraryfolders.vdf"
        if vdf.exists():
            libs += [Path(m.replace("\\\\", "\\")) for m in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(errors="ignore"))]
        libs.append(r)
    seen, out = set(), []
    for lib in libs:
        k = str(lib).lower()
        if k not in seen:
            seen.add(k)
            out.append(lib)
    return out


def find_builtin(hint=None):
    cands = []
    if hint:                                   # the Teardown folder, its data folder, or built-in itself; never the root
        h = Path(hint)
        cands += [h / "data" / "built-in", h / "built-in"] + ([h] if h.name.lower() == "built-in" else [])
    for lib in steam_libraries():
        cands.append(lib / "steamapps" / "common" / "Teardown" / "data" / "built-in")
    for c in cands:
        if c.is_dir() and any(c.rglob("*.vox")):
            return c
    return None


def scan(builtin):
    cat = {"_files": sorted(f.relative_to(builtin).as_posix() for f in Path(builtin).rglob("*")
                            if f.is_file() and f.suffix.lower() in (".xml", ".lua", ".ogg", ".png", ".dds"))}
    for f in sorted(Path(builtin).rglob("*.vox")):
        rel = f.relative_to(builtin).as_posix()
        try:
            objs = read_objects(f)
        except Exception:  # noqa: BLE001
            continue
        if objs:
            cat[rel] = {k: list(v) for k, v in objs.items()}
    return cat


def write(b, cat):
    """The lists next to the tool: sizes of all parts, boxes and backs of the furniture, how far trees reach."""
    import crowns
    import kit_front
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.with_name("kit_front.json").write_text(json.dumps(kit_front.scan(b, {k: v for k, v in cat.items() if k != "_files"})), encoding="utf-8")
    OUT.with_name("kit_trees.json").write_text(json.dumps(crowns.measure(b)), encoding="utf-8")
    OUT.write_text(json.dumps(cat, indent=0), encoding="utf-8")          # last: the tool counts this one as "setup done"


def main(hint=None):
    b = find_builtin(hint)
    if b is None:
        print("Teardown's built-in kit not found: give the Teardown folder as an argument.")
        return 1
    cat = scan(b)
    write(b, cat)
    print(f"{len(cat) - 1} built-in models and {len(cat['_files'])} prefabs catalogued from {b} -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
