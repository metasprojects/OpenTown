"""The game's own sandbox script: the "Spawn" button in the pause menu, unlimited ammo, coming back after dying, the weather button. Every
map of the game loads it; towns made with OpenTown 0.1.0 did not. LINE goes into every new town, repair() puts it into the ones already made."""
import os
import re
from pathlib import Path

LINE = '\t<script file="sandbox.lua"/>'
START = re.compile(rb"([ \t]*<spawnpoint\b[^>]*/>)(\r?\n)")          # the line goes right behind the first one


def add(level):
    """The level file (bytes) with the line in it, or None when there is nothing to do."""
    if b"sandbox.lua" in level or b"MOD/script/net.lua" not in level:
        return None
    new, n = START.subn(lambda m: m[1] + m[2] + LINE.encode() + m[2], level, count=1)
    return new if n else None


def ours(mod):
    """Was this map made by this tool? Its name does not matter, people rename their towns."""
    try:
        return b"Nobody falls out of the map" in (mod / "script" / "net.lua").read_bytes()[:400]
    except OSError:
        return False


def repair(folders):
    """Puts the line into every town in these folders that lacks it. Nothing else in a town changes, other maps are not touched.
    Returns the names of the towns it changed."""
    done = []
    for folder in folders:
        if not folder or not Path(folder).is_dir():
            continue
        for mod in sorted(Path(folder).iterdir()):
            if not ours(mod):
                continue
            for name in ("main.xml", "map.xml"):                      # map.xml: a town with a start menu
                f, tmp = mod / name, mod / (name + ".tmp")
                try:
                    new = add(f.read_bytes()) if f.exists() else None
                    if new is None:
                        continue
                    tmp.write_bytes(new)                              # whole file first, then swap: never half a map
                    os.replace(tmp, f)
                except OSError:                                       # in use or read-only: the next start tries again
                    tmp.unlink(missing_ok=True)
                    continue
                info = mod / "info.txt"
                said = re.search(r"^name\s*=\s*(.+)$", info.read_text(encoding="utf-8", errors="replace"), re.M) if info.exists() else None
                done.append(said[1].strip() if said else mod.name)
    return done
