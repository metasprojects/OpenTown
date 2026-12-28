"""The start menu of a map: how much of it to load, chosen before it loads. Turns a finished mod into a tiny menu level (main.xml)
and the map itself (map.xml), in which the parts one can leave out stand in groups with a layer:

    <group layer="-no_cars">   there, unless "no_cars" is switched on

So the map without any layer is exactly the map as built. Works on any finished map: python gen/start.py <mod dir>"""
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARTS = [("Furniture", "no_furniture", r"BUILT-IN/vox/furniture/|BUILT-IN/vox/prop/(?!firehydrant)"),
         ("Street things", "no_street", r"MOD/vox/(?:st|stf)_(?!car|street|roadsign|pigeon|balcony|ivy|flowerbox|basket|terrace|roofhut|skylight|pipe|rw)|MOD/vox/lib/(?:bike|bench|furniture|dumpster)|MOD/vox/parasol"),
         ("Vehicles", "no_cars", r"prefab/vehicle/|MOD/vox/st_car"),
         ("Plants", "no_plants", r"BUILT-IN/vox/nature/|MOD/vox/lib/(?:bush|planter)|MOD/vox/st_(?:ivy|flowerbox|basket)|MOD/vox/mp_(?:hedge|bush)"),
         ("Pigeons", "no_birds", r"tdbird=")]
LESS = [("less1", 0.62), ("less2", 0.32)]                 # Normal leaves out what ranks over 62 %, Light what ranks over 32 %
UNIT = re.compile(r"<(/?)([a-z]+)\b[^>]*?(/?)>")


def units(lines):
    """Lines of a group -> [[lines of one element]], comments with what follows them."""
    out, cur, deep = [], [], 0
    for ln in lines:
        cur.append(ln)
        for m in UNIT.finditer(re.sub(r"<!--.*?-->", "", ln)):
            deep += -1 if m[1] else 0 if m[3] else 1
        if deep <= 0:
            out.append(cur)
            cur, deep = [], 0
    return out + ([cur] if cur else [])


def part_of(text):
    return next((layer for _n, layer, pat in PARTS if re.search(pat, text)), None)


def split(xml, ranks):
    """(xml with layers, {layer: how many elements}). ranks: {pos and file of a piece: 0 (stays longest) to 1}."""
    lines, out, n, i = xml.split("\n"), [], {}, 0
    spawn = [float(v) for v in re.search(r'<spawnpoint pos="([^"]+)"', xml)[1].split()]
    far = []                                              # street things are ranked by how far from the start they stand
    for m in re.finditer(r'<vox\b[^>]*pos="([^"]+)"[^>]*file="([^"]+)"', xml):
        if part_of(m[0]) == "no_street":
            p = [float(v) for v in m[1].split()]
            far.append(math.hypot(p[0] - spawn[0], p[2] - spawn[2]))
    far.sort()
    at = {d: j / max(1, len(far) - 1) for j, d in enumerate(far)}

    def rank(text, part):
        m = re.search(r'pos="([^"]+)"', text)
        if not m:
            return 0.0
        if part == "no_furniture":
            return ranks.get(m[1], 0.0)
        p = [float(v) for v in m[1].split()]
        return at.get(math.hypot(p[0] - spawn[0], p[2] - spawn[2]), 0.0) if part == "no_street" else 0.0
    while i < len(lines):
        out.append(lines[i])
        g = re.match(r"\t<group name=", lines[i])
        i += 1
        if not g:
            continue
        j = next(k for k in range(i, len(lines)) if lines[k] == "\t</group>")
        take = {}
        for u in units(lines[i:j]):
            t = "\n".join(u)
            part = part_of(u[0])
            if part is None:
                out += u
                continue
            r = rank(u[0], part)
            less = next((name for name, limit in LESS if r > limit), None)
            take.setdefault(part, {}).setdefault(less, []).append(t)
            n[part] = n.get(part, 0) + 1
            if less:
                n[less] = n.get(less, 0) + 1
        for part, by in take.items():
            out.append(f'\t\t<group name="{part[3:]}" layer="-{part}">')
            for less, q in by.items():
                if less:
                    out.append(f'\t\t\t<group layer="-{less}">')
                out += q
                if less:
                    out.append("\t\t\t</group>")
            out.append("\t\t</group>")
        i = j
    return "\n".join(out), n


def lua(s):
    return json.dumps(s, ensure_ascii=False)


def make(mod, title=None, place=None):
    """Puts the menu in front of a finished mod. Returns {layer: how many elements it takes away}."""
    mod = Path(mod)
    src = mod / "main.xml"
    xml = src.read_text(encoding="utf-8")
    if "MOD/script/start.lua" in xml:
        return None
    side = mod.with_name(mod.name + ".ranks.json")
    ranks = json.loads(side.read_text(encoding="utf-8")) if side.exists() else {}
    new, n = split(xml, ranks)
    info = (mod / "script/info.lua").read_text(encoding="utf-8")
    said = {k: json.loads(m[1]) for k in ("TITLE", "PLACE") if (m := re.search(rf'local {k} = ("(?:[^"\\]|\\.)*")', info))}
    title, place = title or said.get("TITLE", mod.name), place or said.get("PLACE", "")
    total = len(re.findall(r"<(?:vox|instance|voxbox|voxscript) ", xml))
    k = lambda v: f"about {round(v, -3):,} things"  # noqa: E731
    less1, less2 = n.get("less1", 0), n.get("less1", 0) + n.get("less2", 0)
    levels = [("Light", k(total - less2) + ", for older PCs", "less1 less2"), ("Normal", k(total - less1), "less1"), ("Rich", k(total) + ", everything there is", "")]
    parts = [(name, layer) for name, layer, _p in PARTS if n.get(layer)]
    t = (HERE / "start.lua").read_text(encoding="utf-8")
    for key, val in (("@TITLE@", lua(title)), ("@PLACE@", lua(place)), ("@LEVELS@", ", ".join("{ " + ", ".join(map(lua, q)) + " }" for q in levels)),
                     ("@PARTS@", ", ".join("{ " + ", ".join(map(lua, q)) + " }" for q in parts)), ("@FIRST@", "2")):
        t = t.replace(key, val)
    (mod / "script/start.lua").write_text(t, encoding="utf-8", newline="\n")
    (mod / "map.xml").write_text(new, encoding="utf-8", newline="\n")
    src.write_text('<scene version="2.2.0" shadowVolume="20 10 20">\n\t<environment template="sunny"/>\n\t<spawnpoint pos="0 0.2 0"/>\n'
                   '\t<script file="MOD/script/start.lua"/>\n\t<voxbox pos="-3 -0.2 -3" size="60 2 60" material="rock" color="0.2 0.2 0.2"/>\n</scene>\n', encoding="utf-8", newline="\n")
    return n


if __name__ == "__main__":
    print(make(sys.argv[1]))
