"""What hangs on house fronts and stands on roofs, by what is usual in that part of the world (2026-12-24): balconies with
bars or panels, flower boxes, washing, roller shutters half down, ivy, old aerials, dishes, stair huts, skylights, a big sign on
a roof; and two things the free data really knows: the name of the street at its corners and the numbers beside the doors.

Few models, used again and again, all in the game's own 10 cm voxels. Only on sides that look at open air, near the start."""
import math
import random
import re
import unicodedata

import numpy as np
from shapely.geometry import LineString, Point

import street
from street import GLASS, METAL, PLAST, PLASTER, WOOD

LEAF = 9                                                   # palette row of the game's foliage

# region: share of house fronts with balconies, their looks, share with flower boxes, with washing on a balcony, roller shutters, aerials
#          balconies                         boxes  wash  shut  aerial
USUAL = {
    "portugal": (0.55, {"french": 3, "bars": 2}, 0.10, 0.22, 0.10, 0.7),
    "mediterranean": (0.55, {"bars": 3, "french": 2}, 0.14, 0.18, 0.14, 0.7),
    "france": (0.50, {"french": 5, "bars": 1}, 0.12, 0.00, 0.10, 0.4),
    "alps": (0.65, {"wood": 1}, 0.60, 0.02, 0.02, 0.3),
    "central europe": (0.25, {"bars": 2, "panel": 1}, 0.18, 0.02, 0.06, 0.4),
    "low countries": (0.10, {"french": 1, "bars": 1}, 0.12, 0.00, 0.06, 0.4),
    "britain": (0.05, {"bars": 1}, 0.12, 0.00, 0.10, 0.6),
    "nordic": (0.15, {"bars": 2, "wood": 1}, 0.12, 0.00, 0.02, 0.3),
    "japan": (0.60, {"panel": 3, "bars": 1}, 0.03, 0.30, 0.12, 0.6),
    "asia": (0.55, {"bars": 2, "panel": 2}, 0.05, 0.25, 0.16, 0.6),
    "north africa, middle east": (0.40, {"bars": 2, "panel": 1}, 0.03, 0.20, 0.16, 0.9),
    "latin america": (0.35, {"bars": 3, "french": 1}, 0.08, 0.15, 0.18, 0.8),
    "sub-saharan africa": (0.25, {"bars": 2, "panel": 1}, 0.02, 0.20, 0.16, 0.7),
    "australia, new zealand": (0.20, {"bars": 2, "panel": 1}, 0.04, 0.02, 0.06, 0.5),
}
HERE = (0.12, {"bars": 1}, 0.05, 0.00, 0.08, 0.35)          # United States, Canada and wherever nothing is known


def fine(a):
    """A model drawn in 10 cm voxels for street.Kit, which takes 5 cm ones."""
    return a.repeat(2, 0).repeat(2, 1).repeat(2, 2)


# ------------------------------------------------------------------------------------------------ models
def balcony(k, look, w, tint, wash):
    """w: width in 10 cm steps. Its back is the wall, its floor lies at height 0."""
    d = {"french": 4, "wood": 12, "panel": 12}.get(look, 11)
    d += d % 2
    a = np.zeros((w, d, 12 if look != "french" else 11), np.uint8)
    a[:, :, 0:2] = WOOD if look == "wood" else 73
    top = a.shape[2] - 1
    rail = WOOD + 1 if look == "wood" else METAL
    if look == "panel":
        a[:, d - 1, 2:top] = a[0, 1:, 2:top] = a[-1, 1:, 2:top] = PLASTER
    else:
        step = 3 if look == "wood" else 2
        a[::step, d - 1, 2:top] = rail
        a[0, 1::2, 2:top] = a[-1, 1::2, 2:top] = rail
        if look == "wood":                                 # boards with narrow gaps, not bars
            a[1::3, d - 1, 3:top] = rail
    a[:, d - 1, top] = a[0, :, top] = a[-1, :, top] = rail
    pal = {73: (188, 184, 174), WOOD: (112, 78, 50), WOOD + 1: (128, 88, 56), METAL: (44, 46, 48), PLASTER: tint}
    if wash and d > 6:                                     # a line inside the rail with a few things on it
        cols = [(222, 224, 226), (176, 62, 54), (62, 92, 142), (206, 178, 92), (92, 132, 98)]
        for i, x in enumerate(range(2, w - 3, 4)):
            a[x:x + 3, d - 1, 4 + i % 3:11] = PLAST + i % 5
            pal[PLAST + i % 5] = cols[i % 5]
    name = f"balcony_{look}_{w}" + (f"_w{tint[0]}" if wash else f"_{tint[0]}" if look == "panel" else "")
    return k.add(name, fine(a), pal)


def flowerbox(k, w, i):
    a = np.zeros((w, 2, 5), np.uint8)
    a[:, :, 0:2] = WOOD
    rnd = np.random.default_rng(i * 31 + w)
    for x in range(w):
        for z in range(2):
            h = 3 + int(rnd.integers(0, 3))
            a[x, z, 2:min(5, h)] = LEAF
            if rnd.random() < 0.55:
                a[x, z, min(4, h - 1)] = LEAF + 1 + int(rnd.integers(0, 2))
    bloom = [((206, 48, 52), (232, 120, 134)), ((226, 176, 60), (240, 238, 228)), ((160, 74, 156), (236, 226, 236))][i % 3]
    return k.add(f"flowerbox_{w}_{i % 3}", fine(a), {WOOD: (104, 74, 50), LEAF: (72, 104, 52), LEAF + 1: bloom[0], LEAF + 2: bloom[1]})


def shutter(k, w, h, low, i):
    """A roller shutter in its box over a shop window, `low` of the way down."""
    a = np.zeros((w, 2, h + 3), np.uint8)
    a[:, :, h:] = METAL + 1
    z0 = int(round(h * (1 - low)))
    a[:, 0, z0:h] = METAL
    a[:, 0, z0 + 1:h:3] = METAL + 2
    a[:, 0, z0] = METAL + 1
    pal = {METAL: (150, 154, 156), METAL + 1: (98, 102, 106), METAL + 2: (126, 130, 133)}
    if i % 3 == 0 and low > 0.6:                           # somebody was here with a spray can
        rnd = np.random.default_rng(i + w)
        x, z, v = w * 0.2, z0 + h * 0.3, 0.0
        for _ in range(int(w * 1.6)):
            v += rnd.normal(0, 0.7)
            x, z = min(w - 2, max(1, x + rnd.uniform(0, 1.0))), min(h - 3, max(z0 + 2, z + math.sin(v) * 1.6))
            a[int(x):int(x) + 2, 0, int(z):int(z) + 2] = METAL + 3 + i % 2
        pal.update({METAL + 3: (58, 96, 168), METAL + 4: (176, 52, 92)})
    return k.add(f"shutter_{w}_{h}_{int(low * 10)}_{i % 6}", fine(a), pal)


def ivy(k, w, h, i):
    rnd = np.random.default_rng(900 + i)
    a = np.zeros((w, 2, h), np.uint8)
    for x in range(w):
        up = int(h * (0.45 + 0.55 * math.sin(math.pi * (x + 1) / (w + 1)) * rnd.uniform(0.7, 1.0)))
        for z in range(up):
            if rnd.random() < 0.94 - 0.45 * (z / h) ** 2:
                a[x, 0, z] = LEAF + int(rnd.integers(0, 3))
                if rnd.random() < 0.3:
                    a[x, 1, z] = LEAF + int(rnd.integers(0, 3))
    return k.add(f"ivy_{w}_{h}_{i % 4}", fine(a), {LEAF: (54, 86, 42), LEAF + 1: (68, 104, 50), LEAF + 2: (84, 120, 58)})


def aerial(k, i):
    a = np.zeros((16, 8, 26), np.uint8)
    a[8, 4, :] = METAL
    if i == 0:
        for z, r in ((25, 7), (22, 5), (19, 3)):
            a[8 - r:8 + r + 1, 4, z] = METAL
    else:
        a[1:15, 4, 24] = METAL
        for x in range(2, 15, 3):
            a[x, 1:8, 24] = METAL
    return k.add(f"aerial{i}", fine(a), {METAL: (146, 150, 154)})


def dish(k):
    a = np.zeros((8, 6, 14), np.uint8)
    a[4, 1, 0:8] = METAL
    for x in range(8):
        for z in range(8):
            r = math.hypot(x - 3.5, z - 3.5)
            if r < 4.1:
                a[x, 2 if r < 2.4 else 3, 6 + z] = METAL + 1
    a[4, 3:6, 9] = METAL
    return k.add("dish", fine(a), {METAL: (110, 114, 118), METAL + 1: (206, 206, 200)})


def roofhut(k, look):
    """The top of the stairs: a small house with a door and a flat lid."""
    row, col = {"brick": (89, (132, 72, 56)), "stone": (73, (150, 146, 138))}.get(look, (PLASTER, (196, 192, 182)))
    a = np.zeros((26, 32, 26), np.uint8)
    a[:, :, 0:24] = row
    a[2:-2, 2:-2, 0:24] = 0
    a[:, :, 24:26] = 74
    a[8:18, 30:, 0:21] = METAL
    a[15, 31, 10] = METAL + 1
    a[2:6, 31, 14:20] = 0
    return k.add(f"roofhut_{'brick' if look == 'brick' else 'stone' if look == 'stone' else 'plain'}", fine(a),
                 {row: col, 74: (96, 96, 94), METAL: (92, 100, 96), METAL + 1: (190, 170, 90)})


def skylight(k):
    a = np.zeros((18, 12, 5), np.uint8)
    a[:, :, 0:3] = METAL
    a[1:-1, 1:-1, 0:3] = 0
    a[1:-1, 1:-1, 3] = GLASS
    a[:, 0, 3] = a[:, -1, 3] = a[0, :, 3] = a[-1, :, 3] = a[9, :, 3] = METAL
    return k.add("skylight", fine(a), {METAL: (112, 116, 118), GLASS: (168, 190, 196)})


def roofsign(k, word, col):
    """Letters of 1.5 m on a steel frame."""
    m = street.text_mask(word).repeat(3, 0).repeat(3, 1)
    w = m.shape[0] + 4
    w += w % 2
    a = np.zeros((w, 8, 26), np.uint8)
    for x in [*range(1, w - 1, 9), w - 2]:
        a[x, 3, 0:26] = METAL
        a[x, 0:4, 8] = a[x, 0, 0:9] = METAL
    a[:, 3, 8] = a[:, 3, 25] = METAL
    a[2:2 + m.shape[0], 4, 9:9 + m.shape[1]][m] = PLAST
    a[2:2 + m.shape[0], 5, 9:9 + m.shape[1]][m] = PLAST
    return k.add(f"roofsign_{word.lower().replace(' ', '_')}", fine(a), {METAL: (72, 74, 76), PLAST: col})


# ------------------------------------------------------------------------------------------------ names from the data
SHORT = [(r"\bSTREET\b", "ST"), (r"\bAVENUE\b", "AVE"), (r"\bBOULEVARD\b", "BLVD"), (r"\bROAD\b", "RD"), (r"\bDRIVE\b", "DR"), (r"\bLANE\b", "LN"),
         (r"\bPLACE\b", "PL"), (r"\bSQUARE\b", "SQ"), (r"\bNORTH\b", "N"), (r"\bSOUTH\b", "S"), (r"\bEAST\b", "E"), (r"\bWEST\b", "W"), (r"\bCOURT\b", "CT")]


def plain(name):
    """The name in the letters our font has, or None (a name in another script)."""
    t = unicodedata.normalize("NFKD", (name or "").split(";")[0]).upper().replace("\u00df", "SS").replace("\u00d8", "O").replace("\u0141", "L")
    t = "".join(c for c in t if not unicodedata.combining(c)).replace(".", "").replace("\u2019", "'")
    t = re.sub(r"\s+", " ", t).strip()
    return t if t and all(c in street.FONT for c in t) else None


def nameplate(k, name, us):
    t = name
    if us:
        for a_, b_ in SHORT:
            t = re.sub(a_, b_, t)
    if len(t) > 22:
        return None
    m = street.text_mask(t)
    w = m.shape[0] + 4
    w += w % 2
    a = np.zeros((w, 2 if us else 1, 9), np.uint8)
    a[:] = PLAST
    a[2:2 + m.shape[0], -1, 2:7][m] = PLASTER
    if us:
        a[2:2 + m.shape[0], 0, 2:7][m[::-1]] = PLASTER
    return k.add("street_" + re.sub(r"[^a-z0-9]+", "_", t.lower()), a, {PLAST: (24, 92, 62) if us else (38, 60, 112), PLASTER: (238, 238, 232)}, face=(PLASTER,))


def number(k, n):
    m = street.text_mask(n)
    w = m.shape[0] + 4
    w += w % 2
    a = np.zeros((w, 1, 9), np.uint8)
    a[:] = PLAST
    a[2:2 + m.shape[0], 0, 2:7][m] = PLASTER
    return k.add(f"number_{n.lower()}", a, {PLAST: (40, 44, 52), PLASTER: (236, 234, 224)}, face=(PLASTER,))


# ------------------------------------------------------------------------------------------------ where
CLOTH = [(196, 186, 164), (150, 60, 52), (74, 96, 126), (188, 160, 92), (108, 128, 98), (214, 210, 202), (132, 100, 120)]


def curtain(k, w, h, how, i):
    """Hangs inside, behind a window of w x h (10 cm steps): drawn to the sides, half shut, shut, a blind half down or slats."""
    a = np.zeros((w, 2, h), np.uint8)
    a[:, 0, h - 1] = METAL
    if how in ("open", "half", "shut"):
        n = {"open": max(2, w // 6), "half": max(3, w // 3), "shut": w}[how]
        a[:n, 0, 0:h - 1] = WOOD
        if how != "half":
            a[w - n:, 0, 0:h - 1] = WOOD
        fold = a[1::3, 0, :]
        fold[fold == WOOD] = WOOD + 1
    elif how == "blind":
        a[:, 0, h // 2:h - 1] = WOOD
        a[:, 0, h // 2] = WOOD + 1
    else:                                                  # slats, the whole window, for offices
        a[:, 0, 1:h - 1:2] = WOOD
        a[0, 0, :] = a[w - 1, 0, :] = METAL
    c = CLOTH[i % len(CLOTH)] if how != "slats" else (204, 204, 198)
    return k.add(f"cloth_{how}_{w}x{h}_{i % len(CLOTH) if how != 'slats' else 0}", fine(a[:, :1]), {WOOD: c, WOOD + 1: tuple(int(v * 0.8) for v in c), METAL: (92, 88, 80)})


def curtains(k, panes, start, near, limit):
    """[xml]: every house has its cloth, every window its own way. The nearest and lowest first."""
    out = []
    foot = {}
    for q in panes:
        foot[q[6]] = min(foot.get(q[6], 1e9), q[1])
    for x, y, z, yaw, w, h, house, office in sorted(panes, key=lambda q: start.distance(Point(q[0], q[2])) + 5 * (q[1] - foot[q[6]])):
        if len(out) >= limit or start.distance(Point(x, z)) > near:
            continue
        r, own = random.Random(f"{house}/{x}/{y}/{z}"), random.Random(str(house))
        cols = [own.randrange(len(CLOTH)) for _ in range(2)]
        if r.random() < (0.45 if office else 0.35):                                   # nothing hangs here
            continue
        how = "slats" if office else r.choice(["open", "open", "open", "half", "shut", "blind", "blind"])
        out.append(k.xml(curtain(k, int(w), int(h), how, r.choice(cols)), x, y, z, yaw))
    return out


TERRACES = 4


def terrace(k, i):
    """A corner of a flat roof where people sit: planks, a table under a parasol or two deckchairs, plants in boxes. One piece."""
    rnd = np.random.default_rng(70 + i)
    a = np.zeros((38, 30, 26), np.uint8)
    a[:, :, 0] = WOOD
    a[::4, :, 0] = WOOD + 1                                # the gaps between the planks
    chair = METAL if i % 2 else WOOD + 2

    def seat(x, z, back):                                  # back: which side the backrest is on
        a[x:x + 5, z:z + 5, 4] = chair
        for dx in (0, 4):
            for dz in (0, 4):
                a[x + dx, z + dz, 1:4] = chair
        a[(slice(x, x + 5), z if back == "low" else z + 4, slice(5, 10)) if back in ("low", "high") else (x if back == "left" else x + 4, slice(z, z + 5), slice(5, 10))] = chair
    if i < 3:
        cx, cz = 16, 13
        X, Z = np.meshgrid(np.arange(38) - cx, np.arange(30) - cz, indexing="ij")
        r = np.hypot(X, Z)
        a[..., 7][r < 4.6] = WOOD + 2                      # the table
        a[cx:cx + 2, cz, 1:22] = METAL
        for d in range(3):
            a[..., 20 + d][(r < 12 - 3.4 * d) & (r >= 12 - 3.4 * (d + 1) if d < 2 else r < 5.3)] = PLAST
        sector = (np.floor((np.arctan2(Z, X) + math.pi) / (math.pi / 4)).astype(int) % 2 == 0)
        for d in range(3):
            lay = a[..., 20 + d]
            lay[(lay == PLAST) & sector] = PLAST + 1
        seat(5, 11, "left"), seat(24, 11, "right")
        if i:
            seat(14, 21, "high")
    else:
        for x in (6, 18):                                  # two deckchairs that look the same way, a small table between them
            for s in range(15):
                h = 4 if s < 10 else 4 + (s - 9)
                a[x:x + 7, 6 + s, h] = PLAST
            for z in (6, 15):
                a[x, 6 + z - 6, 1:4] = a[x + 6, 6 + z - 6, 1:4] = WOOD + 2
            a[x, 20, 1:9] = a[x + 6, 20, 1:9] = WOOD + 2
        a[14:17, 10:13, 4] = WOOD + 2
        a[15, 11, 1:4] = WOOD + 2
    for x0, x1, z0, z1 in ((0, 38, 26, 30), (34, 38, 0, 24)):   # boxes with plants on two sides
        a[x0:x1, z0:z1, 1:5] = WOOD + 1
        top = a[x0 + 1:x1 - 1, z0 + 1:z1 - 1]
        high = rnd.integers(1, 8, top.shape[:2])
        for q in range(8):
            top[..., 5 + q][high > q] = np.where(rnd.random(top.shape[:2]) < 0.15, 11, 9 + q % 2)[high > q]
    c = [((178, 56, 46), (232, 226, 210)), ((48, 92, 130), (232, 226, 210)), ((214, 168, 62), (236, 230, 214)), ((62, 120, 96), (232, 226, 210))][i]
    return k.add(f"terrace{i}", fine(a), {WOOD: (150, 116, 82), WOOD + 1: (112, 84, 58), WOOD + 2: (172, 138, 98), METAL: (70, 74, 78), PLAST: c[0], PLAST + 1: c[1],
                                          9: (70, 108, 52), 10: (92, 130, 62), 11: (206, 92, 110)})


# signs of glowing tube behind shop glass: what the place is, in the words of the place
OPEN = {"en": "OPEN", "fr": "OUVERT", "de": "OFFEN", "es": "ABIERTO", "it": "APERTO", "pt": "ABERTO", "nl": "OPEN", "ja": "OPEN"}
NEON = {"bar": ("BAR", "mug"), "dining": ("PIZZA", "cup"), "cafe": ("CAFE", "cup"), "kitchen_shop": ("CAFE", "cup"), "shop": ("24H", "arrow"), "gallery": ("ART",)}
TUBES = [(255, 70, 60), (70, 190, 255), (255, 170, 50), (110, 255, 130), (255, 90, 200)]
PICTURES = {"mug": ("0111110..", "1000001..", "100000111", "100000101", "100000101", "100000111", "1000001..", "1111111.."),
            "cup": ("..1..1...", "...1..1..", "..1..1...", "1111111..", "100000111", "100000101", "010001011", ".11111..."),
            "arrow": ("....1....", ".....1...", "111111111", ".....1...", "....1....")}


def neon(k, what, i):
    """A dark plate that carries the glowing line: hangs behind the glass, breaks like anything else."""
    if what in PICTURES:
        rows = PICTURES[what]
        m = np.array([[ch == "1" for ch in r] for r in rows])[::-1].T
    else:
        m = street.text_mask(what)
    a = np.zeros((m.shape[0] + 2, 1, m.shape[1] + 2), np.uint8)
    a[:] = PLAST + 1
    a[1:-1, 0, 1:-1][m] = PLAST
    c = TUBES[i % len(TUBES)]
    return k.add(f"neon_{what.lower()}_{i % len(TUBES)}", fine(a), {PLAST: c, PLAST + 1: (22, 22, 26)}, emit={PLAST: (0.9, 2)})


def neons(k, windows, start, near, limit, lang):
    """[xml]. windows: big panes on the ground floor [(x, y, z, yaw, width, height, house, what the place is)]; about half have a sign."""
    out = []
    for x, y, z, yaw, w, h, house, use in sorted(windows, key=lambda q: start.distance(Point(q[0], q[2]))):
        r = random.Random(f"neon{house}/{x}/{z}")
        if len(out) >= limit or start.distance(Point(x, z)) > near:
            break
        if use in ("living", "apartments", "office", "garage", "", None) or r.random() > 0.5:
            continue
        said = r.choice([OPEN.get(lang, "OPEN"), *NEON.get(use, ()), *(("arrow",) if r.random() < 0.2 else ())])
        wide = (len(PICTURES[said][0]) if said in PICTURES else 4 * len(said) - 1) + 2
        if wide * 0.1 > w * 0.1 - 0.4 or h < 14:
            continue
        side = r.uniform(-1, 1) * (w - wide - 3) / 20
        t = math.radians(yaw)
        out.append(k.xml(neon(k, said, r.randrange(5)), x + math.cos(t) * side, y + min(h * 0.1 - 1.0, 1.1), z - math.sin(t) * side, yaw))
    return out


def models_for_roofs(out):
    """Written before the houses: build_map.roof_dress names them."""
    k = street.Kit(out)
    for i in (0, 1):
        aerial(k, i)
    dish(k), skylight(k)
    for i in range(TERRACES):
        terrace(k, i)
    for q in ("brick", "stone", "plaster"):
        roofhut(k, q)
    return k


def dress(k, region, upper, openings, walls, tops, doors, out_free, near, start, rnd, light, words, limit=520):
    """[xml], {what: how many}. upper: windows over the ground floor [(x, y, z, yaw, width, height, floor y, house, side)];
    tops: edges of roofs on the street side [(x, z, yaw, length, y, height of the house, look)]. What it hangs up goes into `openings`,
    so nothing else is put there."""
    share, looks, boxes, wash, shut, _aer = USUAL.get(region, HERE)
    xml, n = [], {}

    def put(name, x, y, z, yaw, what, d=0.0):
        t = math.radians(yaw)
        xml.append(k.xml(name, x + math.sin(t) * d, y, z + math.cos(t) * d, yaw))
        n[what] = n.get(what, 0) + 1
    side_look = {}
    cell = {}
    for q in sorted(upper, key=lambda q: start.distance(Point(q[0], q[2]))):
        x, y, z, yaw, w, h, floor, house, side = q
        t = math.radians(yaw)
        p = Point(x + math.sin(t) * 1.6, z + math.cos(t) * 1.6)
        if start.distance(p) > near or len(xml) >= limit * (0.5 if light else 1) or not out_free(p):
            continue
        if (house, side) not in side_look:
            r = random.Random(f"{house}/{side}")
            what = "balcony" if r.random() < share else "box" if r.random() < boxes else None
            look = r.choices(list(looks), list(looks.values()))[0]
            side_look[house, side] = (what, look, r.random(), r.choice([(206, 200, 186), (186, 178, 166), (222, 218, 208)]), r.random() < 0.4)
        what, look, odd, tint, every = side_look[house, side]
        if what is None:
            continue
        wv = int(round((w + (0.7 if what == "balcony" else 0.1)) * 10))
        wv += wv % 2
        d_ = (0.4 if look == "french" else 1.2) if what == "balcony" else 0.2
        key = (int(x // 4), int(z // 4), int(round(floor * 2)))
        if any(math.hypot(x - a, z - b) < (wv * 0.1 + c) / 2 + 0.15 for i in (-1, 0, 1) for j in (-1, 0, 1) for a, b, c in cell.get((key[0] + i, key[1] + j, key[2]), ())):
            continue
        if what == "balcony":
            if not every and rnd.random() < 0.35:
                continue
            hung = look != "french" and rnd.random() < wash * 1.6
            put(balcony(k, look, wv, tint, hung), x, floor - 0.2, z, yaw, "balconies", d_ / 2 + 0.02)
            openings.append((x, floor - 0.2, z, yaw, wv * 0.1, 1.3, "balcony"))
        else:
            if rnd.random() < 0.3:
                continue
            put(flowerbox(k, wv, int(odd * 3)), x, y - 0.25, z, yaw, "flower boxes", d_ / 2 + 0.03)
        cell.setdefault(key, []).append((x, z, wv * 0.1))
    # -- shops that are shut
    for i, (x, y, z, yaw, w, h, kind) in enumerate([q for q in openings if q[6] == "store"]):
        t = math.radians(yaw)
        if rnd.random() < shut and start.distance(Point(x, z)) < near and out_free(Point(x + math.sin(t) * 1.2, z + math.cos(t) * 1.2)):
            wv, hv = int(round(w * 10)), int(round(h * 10))
            wv += wv % 2
            put(shutter(k, wv, hv, rnd.choice([1.0, 1.0, 0.8, 0.45]), i % 6), x, y, z, yaw, "roller shutters", 0.12)
    # -- ivy, on a stretch of wall without windows
    taken = {}
    for q in [*openings, *[(u[0], u[1], u[2], u[3], u[4], u[5], "") for u in upper]]:
        taken.setdefault((int(q[0] // 5), int(q[2] // 5)), []).append(q)
    most = 4 if light else 14
    for x0, z0, x1, z1, yaw, foot, top in rnd.sample(list(walls), len(walls)):
        if n.get("ivy", 0) >= most:
            break
        L, t = math.dist((x0, z0), (x1, z1)), math.radians(yaw)
        if L < 4 or top - foot < 6 or start.distance(Point(x0, z0)) > near:
            continue
        for s in (rnd.uniform(1.3, L - 1.3) for _ in range(5)):
            x, z, hv = x0 + (x1 - x0) * s / L, z0 + (z1 - z0) * s / L, rnd.choice([36, 52])
            if any(math.hypot(q[0] - x, q[2] - z) < q[4] / 2 + 1.25 and q[1] < foot + hv * 0.1 and q[1] + q[5] > foot
                   for i in (-1, 0, 1) for j in (-1, 0, 1) for q in taken.get((int(x // 5) + i, int(z // 5) + j), ())):
                continue
            p = Point(x + math.sin(t) * 0.8, z + math.cos(t) * 0.8)
            if hv * 0.1 < top - foot and out_free(p):
                put(ivy(k, 22, hv, rnd.randrange(4)), x, foot, z, yaw, "ivy", 0.11)
                openings.append((x, foot, z, yaw, 2.2, hv * 0.1, "ivy"))
                break
    # -- one or two big signs on roofs
    done = []
    for x, z, yaw, L, y, high, _look in sorted(tops, key=lambda q: start.distance(Point(q[0], q[1]))):
        if len(done) >= (1 if light else 3) or not words:
            break
        p = Point(x, z)
        if not 13 < high < 40 or start.distance(p) > near or start.distance(p) < 25 or any(p.distance(q) < 60 for q in done):
            continue
        word = next((w for w in rnd.sample(words, len(words)) if (4 * len(w) + 1) * 0.3 < L - 2 and len(w) >= 4), None)
        if word:
            put(roofsign(k, word, rnd.choice([(204, 56, 44), (232, 226, 206), (222, 164, 52), (70, 140, 170)])), x, y, z, yaw, "roof signs", -1.4)
            done.append(p)
    return xml, n


def named(k, us, roads, addresses, doors, st, wall_of, gy_at, near, start, light):
    """Street names at the corners and numbers beside the doors, both from the map data."""
    xml, n = [], {}
    drive = [r for r in roads if r.get("name") and r["cls"] not in ("motorway", "trunk", "service", "footway", "path", "steps", "cycleway")]
    seen = []
    for i, r in enumerate(drive):
        for s in drive[i + 1:]:
            if r["name"] == s["name"] or not r["g"].intersects(s["g"]):
                continue
            q = r["g"].intersection(s["g"])
            q = q if q.geom_type == "Point" else q.centroid
            if start.distance(q) > near or any(q.distance(o) < 18 for o in seen):
                continue
            seen.append(q)
            a, b = (plain(v["name"]) for v in (r, s))
            plates = [(nameplate(k, t, us), v) for t, v in ((a, r), (b, s)) if t]
            plates = [p for p in plates if p[0]]
            if not plates:
                continue

            def turned(v):
                g = v["g"]
                e0, e1 = g.interpolate(max(0, g.project(q) - 4)), g.interpolate(min(g.length, g.project(q) + 4))
                L = math.hypot(e1.x - e0.x, e1.y - e0.y) or 1.0
                return (e1.x - e0.x) / L, (e1.y - e0.y) / L

            def clear(p):                                      # a plate is up to 2 m long and must not end in a living room
                for m, v in plates[:2]:
                    (ux, uz), w = turned(v), k.size[m][0] / 2
                    ln = LineString([(p.x - ux * w, p.y - uz * w), (p.x + ux * w, p.y + uz * w)])
                    if st.btree is not None and any(st.bpolys[int(j)].intersects(ln) for j in st.btree.query(ln)):
                        return False
                return True
            for turn in range(4):
                ang = math.radians(45 + 90 * turn)
                d = (r["w"] + s["w"]) / 2 * 0.75 + 0.9
                spot = next((p for p in (Point(q.x + math.cos(ang) * (d + e), q.y + math.sin(ang) * (d + e)) for e in (0, 0.8, 1.6, 2.6)) if st.free(p, 0.2, 0.3, 0.3, corner=0.0) and clear(p)), None)
                if spot is not None:
                    break
            else:
                continue
            y = gy_at(spot)
            xml.append(k.xml(street.pole(k), spot.x, y, spot.y, 0))
            st.take(spot, 0.2)
            for j, (m, v) in enumerate(plates[:2]):
                ux, uz = turned(v)
                yaw = math.degrees(math.atan2(-uz, ux))
                xml.append(k.xml(m, spot.x, y + 2.95 + 0.5 * j, spot.y, yaw))
                n["street names"] = n.get("street names", 0) + 1
            if len(seen) >= (14 if light else 40):
                break
    used = set()
    for use, x, y, z, yaw in doors:
        p = Point(x, z)
        if start.distance(p) > near or n.get("house numbers", 0) >= (40 if light else 140):
            continue
        best = min(((p.distance(Point(a[0], a[1])), a) for a in addresses), default=None, key=lambda q: q[0])
        if best is None or best[0] > 14 or best[1][2] in used:
            continue
        t = plain(best[1][2])
        if not t or len(t) > 5 or " " in t:
            continue
        used.add(best[1][2])
        c = math.radians(yaw)
        m = number(k, t)
        off = 0.95 + k.size[m][0] / 2
        xml.append(k.xml(m, x + math.cos(c) * off + math.sin(c) * 0.03, y + 1.75, z - math.sin(c) * off + math.cos(c) * 0.03, yaw))
        n["house numbers"] = n.get("house numbers", 0) + 1
    return xml, n
