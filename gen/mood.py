"""What a place sounds like and where steam rises: read from the finished map (water, trees, air units, soda machines, manholes),
so it is right for any place. gen/mood.lua plays the few spots nearest to each player; the loops are the game's own."""
import math
import re
import shutil
from pathlib import Path

HERE = Path(__file__).parent
POS = re.compile(r'pos="([-\d.]+) ([-\d.]+) ([-\d.]+)"')
CALM = {"sunny": "ambience/outdoor/field.ogg", "night": "ambience/outdoor/night.ogg", "winter": ""}      # rain and winter bring their own


def thin(points, gap, most):
    """Points at least gap metres apart, nearest to the start first."""
    out = []
    for p in points:
        if all(math.hypot(p[0] - q[0], p[2] - q[2]) > gap for q in out):
            out.append(p)
            if len(out) >= most:
                break
    return out


def write(out, xml, water, manholes, gy, spawn, weather, season, dense):
    """xml: the lines of the map; water: points along its edge (x, y, z, is it the sea); manholes: [(x, z, class)];
    dense: metres of house front per hectare or so, 0 (fields) to 1 (downtown). Returns how much of each."""
    near = lambda p: math.hypot(p[0] - spawn[0], p[2] - spawn[1])  # noqa: E731
    have = {"birds": [], "vent": [], "fridge": []}
    steam = []
    for line in xml:
        m = POS.search(line)
        if not m:
            continue
        p = tuple(float(v) for v in m.groups())
        if "/tree" in line:
            have["birds"].append((p[0], p[1] + 5, p[2]))
        elif "st_aircon" in line or "/roof_ac" in line:
            have["vent"].append((p[0], p[1] + 0.5, p[2]))
            if "/roof_ac" in line:
                steam.append((p[0], p[1] + 1.4, p[2], 1.0))
        elif "soda_machine" in line or "mp_vending" in line:
            have["fridge"].append((p[0], p[1] + 1, p[2]))
    if weather == "night" or season == "winter":
        have["birds"] = []
    spots = [(k, *p) for k, gap, most in (("birds", 28, 60), ("vent", 7, 90), ("fridge", 4, 60)) for p in thin(sorted(have[k], key=near), gap, most)]
    edge = {"sea": [], "water": []}
    for x, y, z, sea in water:
        edge["sea" if sea else "water"].append((x, y + 0.3, z))
    spots += [(k, *p) for k in edge for p in thin(sorted(edge[k], key=near), 24, 40)]
    hot = [(x, gy(x, z) + 0.1, z, 0.9) for x, z, cls in manholes if cls in ("primary", "secondary", "tertiary", "unclassified")] if dense > 0.45 else []
    steam = thin(sorted(steam, key=near)[::3], 30, 14) + thin(sorted(hot, key=near)[2::4], 55, 6)
    if season == "summer":
        steam = steam[:8]
    lua = (HERE / "mood.lua").read_text(encoding="utf-8")
    air = CALM.get("winter" if season == "winter" else weather, CALM["sunny"] if weather in ("overcast", "sunset", "fog", "haze") else "")
    for key, val in (("@SPOTS@", ",".join(f'"{k}",{x:.1f},{y:.1f},{z:.1f}' for k, x, y, z in spots)), ("@STEAM@", ",".join(f"{x:.2f},{y:.2f},{z:.2f},{s:g}" for x, y, z, s in steam)),
                     ("@CITY@", f"{min(1, max(0, dense)):.2f}"), ("@AIR@", air)):
        lua = lua.replace(key, val)
    (out / "script" / "mood.lua").write_text(lua, encoding="utf-8")
    (out / "snd").mkdir(exist_ok=True)
    if dense > 0:
        shutil.copyfile(HERE / "sounds" / "city.ogg", out / "snd" / "city.ogg")
    n = {k: sum(1 for q in spots if q[0] == k) for k in ("sea", "water", "birds", "vent", "fridge")}
    return {**n, "steam": len(steam), "city": round(dense, 2)}
