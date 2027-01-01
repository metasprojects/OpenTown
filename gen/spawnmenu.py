"""The game's own two scripts that its maps load, and that every town needs:
main.lua gives the player the tools (without it the tool bar has none of the game's tools, the hand is empty and some modded tools stay off);
sandbox.lua is the "Spawn" button in the pause menu, unlimited ammo, coming back after dying, the weather button.
Towns made with OpenTown 0.1.0 had neither, towns made with 0.1.1 to 0.1.3 had only the second. LINE goes into every new town, repair() puts
what is missing into the ones already made."""
import os
import re
from pathlib import Path

MAIN, SANDBOX = '\t<script file="main.lua"/>', '\t<script file="sandbox.lua"/>'
LINE = MAIN + "\n" + SANDBOX
HAS = {MAIN: re.compile(rb'<script\b[^>]*\bfile="main\.lua"'), SANDBOX: re.compile(rb'<script\b[^>]*\bfile="sandbox\.lua"')}   # the game's, not a MOD/... one
START = re.compile(rb"([ \t]*<spawnpoint\b[^>]*/>)(\r?\n)")          # the line goes right behind the first one


def add(level):
    """The level file (bytes) with the missing lines in it, or None when there is nothing to do."""
    lack = [line.encode() for line, has in HAS.items() if not has.search(level)]
    if not lack or b"MOD/script/net.lua" not in level:
        return None
    new, n = START.subn(lambda m: m[1] + m[2] + b"".join(line + m[2] for line in lack), level, count=1)
    return new if n else None


def ours(mod):
    """Was this map made by this tool? Its name does not matter, people rename their towns."""
    try:
        return b"Nobody falls out of the map" in (mod / "script" / "net.lua").read_bytes()[:400]
    except OSError:
        return False


def repair(folders):
    """Puts the lines into every town in these folders that lacks one. Nothing else in a town changes, other maps are not touched.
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
