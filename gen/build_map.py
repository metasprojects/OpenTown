"""Teardown maps (Meta) phase 0 generator: one real block -> a Teardown content mod.

Real data (Overture/OSM footprints, heights, roads) -> layout decided here -> level XML that uses:
  - our ground .vox tiles (asphalt, sidewalks, curbs, centre lines, crosswalks, plazas) on an unbreakable rock base,
  - our voxscript MOD/script/bldg.lua per building unit (walls, slabs, openings, stairs, partitions) drawn with the
    game's own brushes at load,
  - the game's built-in windows, doors, furniture, lights, trees, street props and cars (BUILT-IN/..., never copied).

Usage: python -I build_map.py <config.json>
World frame: x east, z south, y up, metres; the map centre is (0, 0). Teardown rot "0 a 0" turns local x to
(cos a, 0, -sin a) and local z to (sin a, 0, cos a).
"""
import json
import math
import random
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import library as lib  # noqa: E402  (CC0 props: assets/library)
import life  # noqa: E402
import rooms  # noqa: E402
from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box, shape
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parent))
import voxio  # noqa: E402

HERE = Path(__file__).resolve().parent
# Teardown's own parts: scanned from the player's install by kit_scan.py (data/kit_catalog.json); the dev copy is the fallback
_CATF = HERE.parent / "data" / "kit_catalog.json"
CAT = json.loads((_CATF if _CATF.exists() else HERE / "kit_catalog.json").read_text(encoding="utf-8"))
PROFILES = {   # performance budgets (2026-12-01: smooth on mid-range PCs, plus a Lite version)
    "full": {"interior_floors": 4, "interior_sparse": 8, "slab_floors": None, "lights_total": 1500, "furniture_total": 40000, "cars": 140, "trees": 1.0},
    "lite": {"interior_floors": 1, "interior_sparse": 3, "slab_floors": 3, "lights_total": 300, "furniture_total": 8000, "cars": 50, "trees": 0.6},
}
ROAD_W = {"motorway": 18, "trunk": 16, "primary": 15, "secondary": 13, "tertiary": 12, "residential": 10,
          "unclassified": 9, "living_street": 8, "service": 5}
VOX = 0.1


def kit_size(path, obj=""):
    """MV size (sx, sy, sz) of a built-in model, or None."""
    d = CAT.get(path.replace("BUILT-IN/", ""))
    if not d:
        return None
    s = d.get(obj) if obj else (d.get("") or next(iter(d.values())))
    return tuple(s) if s else None


# ----------------------------------------------------------------------------------------------- data
def load(cfg):
    d = Path(cfg["data_dir"])
    meta = json.loads((d / "meta.json").read_text())
    lat0, lon0 = meta["lat"], meta["lon"]
    kx, kz = 111320 * math.cos(math.radians(lat0)), 110540.0
    ox, oz = cfg.get("center_offset", [0, 0])

    def proj(c):
        return ((c[0] - lon0) * kx - ox, -(c[1] - lat0) * kz - oz)

    def geom(g):
        if g["type"] == "Polygon":
            return Polygon([proj(c) for c in g["coordinates"][0]], [[proj(c) for c in r] for r in g["coordinates"][1:]])
        if g["type"] == "MultiPolygon":
            return MultiPolygon([Polygon([proj(c) for c in p[0]]) for p in g["coordinates"]])
        if g["type"] == "LineString":
            return LineString([proj(c) for c in g["coordinates"]])
        if g["type"] == "MultiLineString":
            return [LineString([proj(c) for c in ln]) for ln in g["coordinates"]]
        return None

    bld = []
    for b in json.loads((d / "buildings.json").read_text()):
        g = geom(b["g"])
        if g is not None and g.is_valid and not g.is_empty:
            bld.append((g, b))
    roads = []
    for r in json.loads((d / "roads.json").read_text()):
        if r["class"] not in ROAD_W:
            continue
        g = geom(r["g"])
        for ln in (g if isinstance(g, list) else [g]):
            if ln is not None and ln.length > 1:
                roads.append((ln, r))
    parks = []
    for u in json.loads((d / "land_use.json").read_text()):
        if u.get("class") in ("park", "grass", "garden", "plaza", "pedestrian", "village_green", "recreation_ground"):
            g = geom(u["g"])
            if g is not None and not g.is_empty:
                parks.append((g, u))
    return bld, roads, parks


# ----------------------------------------------------------------------------------------------- ground
def build_ground(cfg, area, roads, bpolys, parks, out_vox, rnd):
    half = cfg["half"]
    n = int(round(2 * half / VOX))
    road_geoms = []
    for ln, r in roads:
        w = ROAD_W[r["class"]]
        road_geoms.append(ln.buffer(w / 2, cap_style=2, join_style=2))
    road_poly = unary_union(road_geoms) if road_geoms else Polygon()
    keep_out = unary_union([p.buffer(cfg.get("min_sidewalk", 2.0)) for p in bpolys]) if bpolys else Polygon()
    road_poly = road_poly.difference(keep_out).intersection(area.buffer(5))

    def mask_of(geom, width_px=None):
        img = Image.new("L", (n, n), 0)
        dr = ImageDraw.Draw(img)
        gs = [geom] if not hasattr(geom, "geoms") else list(geom.geoms)
        for g in gs:
            if g.is_empty:
                continue
            if g.geom_type == "Polygon":
                dr.polygon([((x + half) / VOX, (z + half) / VOX) for x, z in g.exterior.coords], fill=255)
                for h in g.interiors:
                    dr.polygon([((x + half) / VOX, (z + half) / VOX) for x, z in h.coords], fill=0)
            elif g.geom_type == "LineString":
                dr.line([((x + half) / VOX, (z + half) / VOX) for x, z in g.coords], fill=255, width=width_px or 2)
        return np.array(img, dtype=bool)  # [z, x]

    road = mask_of(road_poly)
    park = mask_of(unary_union([g for g, _ in parks]).difference(road_poly)) if parks else np.zeros((n, n), bool)
    near = np.zeros_like(road)
    for dz in (-2, -1, 0, 1, 2):
        for dx in (-2, -1, 0, 1, 2):
            near |= np.roll(np.roll(road, dz, 0), dx, 1)
    curb = near & ~road
    # centre lines (dashed yellow) on wide roads, crosswalks at junctions
    marks = Image.new("L", (n, n), 0)
    md = ImageDraw.Draw(marks)
    ends = {}
    for ln, r in roads:
        w = ROAD_W[r["class"]]
        if w >= 10:
            L = ln.length
            s = 0.0
            while s < L:
                a, b = ln.interpolate(s), ln.interpolate(min(L, s + 3.0))
                md.line([((a.x + half) / VOX, (a.y + half) / VOX), ((b.x + half) / VOX, (b.y + half) / VOX)], fill=2, width=2)
                s += 6.0
        for p, q in ((ln.coords[0], ln.coords[1]), (ln.coords[-1], ln.coords[-2])):
            key = (round(p[0] * 2) / 2, round(p[1] * 2) / 2)
            ends.setdefault(key, []).append((p, q, w))
    for key, arms in ends.items():
        if len(arms) < 3:
            continue
        for p, q, w in arms:
            dx, dz = q[0] - p[0], q[1] - p[1]
            L = math.hypot(dx, dz) or 1
            ux, uz = dx / L, dz / L                       # along the road, away from the junction
            vx, vz = -uz, ux                              # across
            d0 = w / 2 + 2.0
            for k in range(int(w - 1)):                   # stripes 0.5 m wide every 1 m across the road
                o = -w / 2 + 0.5 + k
                cx, cz = p[0] + ux * d0 + vx * o, p[1] + uz * d0 + vz * o
                poly = [(cx + ux * a + vx * b, cz + uz * a + vz * b) for a, b in ((0, 0), (3, 0), (3, 0.5), (0, 0.5))]
                md.polygon([((x + half) / VOX, (z + half) / VOX) for x, z in poly], fill=3)
    marks = np.array(marks)
    # palette: rock 41-44, asphalt 73-77, sidewalk 81-84, curb 85, line 86 (white) 87 (yellow), grass(dirt) 25-28
    pal = {41: (70, 68, 64), 42: (64, 62, 58), 25: (78, 98, 58), 26: (72, 92, 54), 27: (84, 104, 60), 28: (70, 86, 50),
           73: (58, 58, 61), 74: (63, 63, 66), 75: (54, 54, 57), 76: (68, 68, 70), 77: (50, 50, 53),
           81: (168, 165, 158), 82: (160, 157, 151), 83: (174, 171, 164), 84: (152, 150, 144), 85: (186, 184, 179),
           86: (216, 216, 210), 87: (212, 170, 44)}
    noise = rnd.random((n, n))
    lowf = np.kron(rnd.random((n // 10 + 1, n // 10 + 1)), np.ones((10, 10)))[:n, :n]
    v = np.clip((noise * 0.6 + lowf * 0.4) * 4.999, 0, 4.999).astype(np.uint8)
    top = np.where(road, 73 + v, 81 + np.minimum(v, 3)).astype(np.uint8)
    top = np.where(park & ~road, 25 + np.minimum(v, 3), top)
    top = np.where(curb, 85, top)
    top = np.where(road & (marks == 2), 87, top)
    top = np.where(road & (marks == 3), 86, top)
    T = 250
    tiles = []
    out_vox.mkdir(parents=True, exist_ok=True)
    for tz in range(0, n, T):
        for tx in range(0, n, T):
            sub_top = top[tz:tz + T, tx:tx + T]
            sub_road = road[tz:tz + T, tx:tx + T]
            sz_, sx_ = sub_top.shape
            arr = np.zeros((sx_, sz_, 2), np.uint8)           # MV x, MV y, MV z (bottom at y -0.2)
            t = sub_top.T[:, ::-1]                            # [x, mvy] with mvy = (sz_-1-k)
            r = sub_road.T[:, ::-1]
            arr[:, :, 0] = t
            arr[:, :, 1] = np.where(r, 0, t)                  # roads one voxel lower than sidewalks
            name = f"ground_{tx // T}_{tz // T}.vox"
            voxio.write_vox_array(out_vox / name, arr, pal)
            cx = -half + (tx + sx_ / 2) * VOX
            cz = -half + (tz + sz_ / 2) * VOX
            tiles.append((name, cx, cz, -0.2, 1.0))
    # unbreakable rock base under everything at 0.5 m per voxel (1/125 of the voxels of a 10 cm base)
    nb = int(math.ceil((2 * half + 20) / 0.5 / 2) * 2)
    for bz in range(0, nb, 256):
        for bx in range(0, nb, 256):
            sx_, sz_ = min(256, nb - bx), min(256, nb - bz)
            arr = np.full((sx_, sz_, 1), 41, np.uint8)
            name = f"base_{bx // 256}_{bz // 256}.vox"
            voxio.write_vox_array(out_vox / name, arr, pal)
            tiles.append((name, -half - 10 + (bx + sx_ / 2) * 0.5, -half - 10 + (bz + sz_ / 2) * 0.5, -0.7, 5.0))
    return road_poly, tiles, {"road_cells": int(road.sum()), "cells": n * n}


# ----------------------------------------------------------------------------------------------- buildings
def frame_from_rect(rect):
    """Local frame of a rectangle: origin corner O, yaw a (deg), width W along local x, depth D along local z."""
    c = list(rect.exterior.coords)[:4]
    edges = [(c[i], c[(i + 1) % 4]) for i in range(4)]
    p, q = max(edges, key=lambda e: math.dist(e[0], e[1]))
    ex = np.array([q[0] - p[0], q[1] - p[1]]) / math.dist(p, q)
    a = math.degrees(math.atan2(-ex[1], ex[0]))
    snap = round(a / 90) * 90
    if abs(a - snap) < 1.5:                                  # flush with the street grid and the ground tiles
        a = snap
    ar = math.radians(a)
    ex = np.array([math.cos(ar), -math.sin(ar)])
    ez = np.array([math.sin(ar), math.cos(ar)])
    pts = np.array(c)
    u, v = pts @ ex, pts @ ez
    O = ex * u.min() + ez * v.min()
    return O, a, ex, ez, u.max() - u.min(), v.max() - v.min()


def decompose(poly, max_parts=5):
    """Rectangles covering a footprint: the min rotated rectangle if it fits well, else a greedy cover."""
    rect = poly.minimum_rotated_rectangle
    if poly.area / max(rect.area, 1e-6) >= 0.82:
        return [rect]
    O, a, ex, ez, W, D = frame_from_rect(rect)
    cx, cz = O
    # into the rect frame (u, v), rasterise at 0.5 m
    local = affinity.affine_transform(poly, [ex[0], ex[1], ez[0], ez[1], -(O @ ex), -(O @ ez)])
    res = 0.5
    nu, nv = int(math.ceil(W / res)), int(math.ceil(D / res))
    grid = np.zeros((nv, nu), bool)
    for j in range(nv):
        for i in range(nu):
            grid[j, i] = local.contains(Point((i + 0.5) * res, (j + 0.5) * res))
    parts, covered = [], np.zeros_like(grid)
    total = grid.sum()
    while len(parts) < max_parts and (covered.sum() < 0.88 * total):
        best = None
        free = grid & ~covered
        h = np.zeros(nu, int)
        for j in range(nv):
            h = np.where(free[j], h + 1, 0)
            stack = []
            for i in range(nu + 1):
                hi = h[i] if i < nu else 0
                start = i
                while stack and stack[-1][1] >= hi:
                    s, sh = stack.pop()
                    area = sh * (i - s)
                    if (best is None or area > best[0]) and sh * res >= 3 and (i - s) * res >= 3:
                        best = (area, s, j - sh + 1, i, j + 1)
                    start = s
                stack.append((start, hi))
        if best is None:
            break
        _, i0, j0, i1, j1 = best
        covered[j0:j1, i0:i1] = True
        loc = box(i0 * res, j0 * res, i1 * res, j1 * res)
        parts.append(affinity.affine_transform(loc, [ex[0], ez[0], ex[1], ez[1], O[0], O[1]]))
    return parts or [rect]


class Ops:
    def __init__(self):
        self.t = []
        self.shapes = []
        self.vox = 0

    def V(self, x, y, z, ry=0, dims=(0, 0, 0)):
        self.t.append(f"V {x} {y} {z} {ry}")
        self.shapes.append(dims)

    def M(self, k):
        self.t.append(f"M {k}")
        self._m = k

    def B(self, x0, y0, z0, x1, y1, z1):
        x0, y0, z0, x1, y1, z1 = (int(round(v)) for v in (x0, y0, z0, x1, y1, z1))
        if x1 <= x0 or y1 <= y0 or z1 <= z0:
            return
        self.t.append(f"B {x0} {y0} {z0} {x1} {y1} {z1}")
        vol = (x1 - x0) * (y1 - y0) * (z1 - z0)
        self.vox += -vol if getattr(self, "_m", 1) == 0 else vol

    def text(self):
        return " ".join(self.t)


EXPOSURE = "1 5"        # how far the eye may adapt (min max), the value of the game's own levels
WALLS = [  # outer wall brush, thickness (vox), window set
    ("BUILT-IN/brush/outerwall/brick.vox:wall", 4, "brick"),
    ("BUILT-IN/brush/outerwall/brick_aged.vox", 4, "brick"),
    ("BUILT-IN/brush/outerwall/brick_aged_dirty.vox", 4, "brick"),
    ("BUILT-IN/brush/outerwall/stone_gray_light.vox:5 wide", 4, "stone"),
    ("BUILT-IN/brush/outerwall/plaster_cracked_white.vox", 3, "plaster"),
    ("BUILT-IN/brush/outerwall/concrete_white_cinderblocks.vox:wall", 4, "concrete"),
]
WIN_SETS = ["BUILT-IN/vox/building/window/wood_neutral_dark_set.vox", "BUILT-IN/vox/building/window/metal_white_neutral_set.vox"]
FLOORS = ["BUILT-IN/brush/floor/wood_" + n + ".vox" for n in ("hardwood", "hardwood_dark", "hardwood_light", "parquet")]
# inner walls. Most of the game's are two voxels deep: skirting and trim in front (layer 0), the solid paper behind it. One
# voxel of them alone is a fence.
PLAIN = ["BUILT-IN/brush/innerwall/" + n + ".vox" for n in ("plaster_off-white_blank", "wallpaper_white_blank", "wainscot_full_filled_white")]
INNER = ["BUILT-IN/brush/innerwall/" + n + ".vox" for n in (
    "wallpaper_white_blank", "wallpaper_stripes_green-cream", "wallpaper_stripes_blue_mid_light", "wallpaper_white_cross_70tall",
    "wallpaper_flower_orange", "wainscot_flower_blue_light", "wainscot_stripes_white", "wainscot_diamond_green")]
TILES = ["BUILT-IN/brush/floor/ceramic_tiles_square_" + n + ".vox" for n in ("white", "white", "gray")]


def rot_pt(O, a, x, z):
    """Building-local metres -> world (x, z)."""
    ar = math.radians(a)
    return (O[0] + x * math.cos(ar) + z * math.sin(ar), O[1] - x * math.sin(ar) + z * math.cos(ar))


DECOR = re.compile("plant|painting|monitor|keyboard|lamp|whiteboard|printer|phone|cup|bottle|book|rug|poster|clock|bin|trash|bag|basket")
RANK = re.compile(r"<!--q(-?[\d.]+)-->")


def rank_mark(it, n, floor, dist, m2=20.0, first=False):
    """How dispensable a piece of furniture is, as a note on its line: thin_furniture() drops the highest first.
    A room keeps its first pieces, more of them in a bigger room (one for every 9 m2, at least 3). n: how many pieces that
    are not decoration came before this one; first: the room's very first piece stays even if it is a plant."""
    if first or n < max(3, m2 / 9) and not DECOR.search(it.path + it.obj):
        return f"<!--q{-100 + floor + dist / 60:.1f}-->"                  # the pieces that make the room what it is
    # after that every room gives up its last pieces first, so no room is emptied for a full one
    return f"<!--q{floor + dist / 60 + 0.04 * n + (2.5 if DECOR.search(it.path + it.obj) else 0):.2f}-->"


def thin_furniture(groups, keep):
    """Drop furniture over the map's budget: decoration on high far floors first, a room's main pieces last. Takes and
    returns [(name, lines)]; the rank notes stay on the lines until the map is weighed (lighten); also returns how many are left."""
    # the exact set that stays: equal ranks used to go to whoever came first in the file, and the last building got nothing
    q = sorted((float(m.group(1)), (i * 7919) % 104729, i, j) for i, (_n, ls) in enumerate(groups) for j, l in enumerate(ls) if (m := RANK.search(l)))
    stay = {(i, j) for _r, _s, i, j in q[:keep]}
    left, out = len(stay), []
    for i, (name, ls) in enumerate(groups):
        new = []
        for j, l in enumerate(ls):
            m = RANK.search(l)
            if m and (i, j) not in stay:
                continue
            new.append(l)
        out.append((name, new))
    return out, left


def lighten(text, n):
    """The finished map text without its n most dispensable pieces of furniture and without the rank notes. A room's main pieces
    (rank below 0) never go. Returns the text and how many went."""
    lines = text.split("\n")
    q = sorted(((float(m.group(1)), i) for i, l in enumerate(lines) if (m := RANK.search(l)) and "<body" not in l), reverse=True)
    go = {i for r_, i in q[:max(0, n)] if r_ >= 0}
    return "\n".join(RANK.sub("", l) for i, l in enumerate(lines) if i not in go), len(go)


def window_row(L, ww, wkind):
    """Where the windows of a wall of length L start: evenly spaced, centred."""
    pier = 10 if wkind == "brick" else 14
    cnt = max(0, (L - 2 * 10 + pier) // (ww + pier))
    u0 = (L - (cnt * ww + (cnt - 1) * pier)) // 2
    return [u0 + i * (ww + pier) for i in range(cnt)]


def span_on(k, r, Wv, Dv, T):
    """The stretch of outer wall k that belongs to room r, as (k, from, to) along that wall, or None."""
    x0, z0, x1, z1 = r
    if k == 0 and z0 <= T:
        return k, x0, x1
    if k == 1 and x1 >= Wv - T:
        return k, z0 - T, z1 - T
    if k == 2 and z1 >= Dv - T:
        return k, Wv - x1, Wv - x0
    if k == 3 and x0 <= T:
        return k, Dv - T - z1, Dv - T - z0
    return None


def on_wall(O, a, sx, sz, ry, uc, d):
    """World (x, z) of a point uc voxels along a wall and d voxels OUT from its outer face; and the yaw that turns a
    library model's front (+z) away from the wall."""
    ar = math.radians(ry)
    lx = sx + uc * math.cos(ar) - d * math.sin(ar)
    lz = sz - uc * math.sin(ar) - d * math.cos(ar)
    wx, wz = rot_pt(O, a, lx * VOX, lz * VOX)
    return wx, wz, (a + ry + 180) % 360


def roof_dress(O, a, Wv, Dv, top_y, H, wkind, rnd, xml, stats, unit=None):
    """Rooftop clutter from the library: AC units everywhere, chimneys on brick/stone, a water tower on tall brick
    blocks (the Seattle/New York look), tanks on concrete, solar on glass/modern."""
    W, D = Wv * VOX, Dv * VOX
    taken = []

    def spot(fw, fd, margin=1.2):
        for _ in range(12):
            x = rnd.uniform(margin + fw / 2, W - margin - fw / 2) if W > 2 * margin + fw else W / 2
            z = rnd.uniform(margin + fd / 2, D - margin - fd / 2) if D > 2 * margin + fd else D / 2
            if all(abs(x - tx) > (fw + tw) / 2 + 0.3 or abs(z - tz) > (fd + td) / 2 + 0.3 for tx, tz, tw, td in taken):
                taken.append((x, z, fw, fd))
                return x, z
        return None

    def put(item, yaw_extra=0.0):
        if not item:
            return
        fw, fd = item["size_m"][0], item["size_m"][1]
        s = spot(max(fw, fd), max(fw, fd))
        if s:
            wx, wz = rot_pt(O, a, s[0], s[1])
            xml.append(lib.xml(item, wx, top_y, wz, a + yaw_extra + rnd.choice([0, 90, 180, 270])))
            stats["roof_props"] = stats.get("roof_props", 0) + 1

    if W < 4 or D < 4:
        return
    kit = stats.get("roof_kit")                            # our own pieces (gen/fronts.py): the top of the stairs, skylights, aerials
    if kit:
        def own(name, fw, fd, what, yaws=(0, 90, 180, 270)):
            s = spot(max(fw, fd), max(fw, fd), 0.6)
            if s:
                wx, wz = rot_pt(O, a, s[0], s[1])
                xml.append(kit["k"].xml(name, wx, top_y, wz, a + rnd.choice(yaws)))
                stats[what] = stats.get(what, 0) + 1
        if H >= 8 and W >= 8 and D >= 8 and not (unit or {}).get("upper") and rnd.random() < 0.75:
            own(f"roofhut_{wkind if wkind in ('brick', 'stone') else 'plain'}", 2.7, 3.3, "roof_huts")
        if W * D > 110 and rnd.random() < 0.5:
            for _ in range(rnd.randint(1, 3)):
                own("skylight", 1.8, 1.2, "skylights", (0, 180))
        here_ = random.Random(f"terrace{O}")
        if 5 < H < 45 and W * D > 60 and min(W, D) > 6 and here_.random() < 0.3:
            own(f"terrace{here_.randrange(4)}", 3.8, 3.0, "roof_terraces")
        if H < 32 and wkind != "glass" and rnd.random() < kit["aerials"]:
            for _ in range(rnd.randint(1, 3)):
                own(rnd.choice(("aerial0", "aerial1", "dish")), 1.0, 1.0, "aerials")
    if wkind == "brick" and H >= 18 and W >= 10 and D >= 10 and rnd.random() < 0.4:
        put(lib.pick("roof_tower", rnd))
    for _ in range(min(6, 1 + int(W * D / 160))):
        put(lib.pick("roof_ac", rnd))
    if wkind in ("brick", "stone") and rnd.random() < 0.55:
        for _ in range(rnd.randint(1, 2)):
            put(lib.pick("roof_chimney", rnd))
    if wkind == "concrete" and rnd.random() < 0.3:
        put(lib.pick("roof_tank", rnd))
    if wkind in ("glass", "plaster", "concrete") and rnd.random() < 0.3:
        for _ in range(rnd.randint(2, 6)):
            put(lib.pick("roof_solar", rnd))


def unit_top(H, upper):
    """Height (m) of the roof slab build_unit gives a unit of height H: floors are whole storeys (ground 4.2 m,
    upper 3.4 m), so a part standing on it must start here, not at its data height."""
    g0 = 34 if upper else 42
    if H < 5.5:
        return max(28, int(round(H / VOX)) - 6) * VOX
    return (g0 + 34 * max(0, int(round((H / VOX - g0 - 9) / 34)))) * VOX


def doorsteps(ops, sx, sz, ry, ou, ow, dz, L):
    """Steps from a door sill (voxel 1 over the floor line) down dz voxels: straight out when low, along the wall when high
    (a straight flight would end in the traffic). Drawn in the wall's frame: x along it, outward = -z."""
    ar = math.radians(ry)
    c_, s_ = int(round(math.cos(ar))), int(round(math.sin(ar)))
    n = (dz + 1) // 2                                       # steps of 20 cm
    w0, w1 = ou - 2, ou + ow + 2
    if n <= 4:
        out = 4 + 3 * (n - 1)
        ops.V(sx + w0 * c_ - out * s_, 1 - dz - 8, sz - w0 * s_ - out * c_, ry, (w1 - w0, dz + 8, out))
        ops.M(9)
        for i in range(n):                                   # i = 0: the step at the door, one down from the sill
            ops.B(0, 0, out - (4 + 3 * i), w1 - w0, max(1, dz + 8 - 2 * i), out)
        return
    out, run = 11, 3 * (n - 1)
    left = ou > L - ou - ow                                  # down towards the longer side of the wall
    a0, a1 = (w0 - run, w1) if left else (w0, w1 + run)
    ops.V(sx + a0 * c_ - out * s_, 1 - dz - 8, sz - a0 * s_ - out * c_, ry, (a1 - a0, dz + 8, out))
    ops.M(9)
    for i in range(n):
        lo, hi = (run - 3 * i, run - 3 * i + 3) if left else (w1 - w0 + 3 * (i - 1), w1 - w0 + 3 * i)
        if i == 0:
            lo, hi = (run, a1 - a0) if left else (0, w1 - w0)
        ops.B(lo, 0, 0, hi, max(1, dz + 8 - 2 * i), out)


DEBUG_WALLS = None


def build_unit(u, unit, others, roads_union, rnd, cfg, xml, stats):
    """One rectangular building unit -> voxscript element + window/door/furniture/light elements."""
    house = u                                              # number of the building this is a part of
    O, a, ex, ez, W, D = frame_from_rect(unit["rect"])
    Wv, Dv = int(round(W / VOX)), int(round(D / VOX))
    if Wv < 30 or Dv < 30:
        return
    if not unit.get("upper"):                              # the outer walls as they stand (the automatic check reads them)
        stats.setdefault("blocks_at", []).append([house] + [round(v_, 2) for x_, z_ in ((0, 0), (W, 0), (W, D), (0, D)) for v_ in rot_pt(O, a, x_, z_)])
    H = unit["H"]
    style = unit["style"]
    wall_brush, T, wkind = style["wall"]
    T = min(T, cfg["prof"].get("wall_vox", 2))
    skin = "plaster_cracked" in wall_brush                 # one voxel of plaster with real holes in it: needs a wall behind
    if T < 2 and (skin or "/brick.vox" in wall_brush or "/stone_gray" in wall_brush):
        T = 2                                              # the outer layer of these brushes is relief, open at the joints
    # floors: ground 42 vox, upper 34 vox, parapet 9
    g0 = 34 if unit.get("upper") else 42
    if H < 5.5:
        fls = [max(28, int(round(H / VOX)) - 6)]
    else:
        nup = max(0, int(round((H / VOX - g0 - 9) / 34)))
        fls = [g0] + [34] * nup
    glass = style.get("glass", False)
    ys = [0]
    for f in fls:
        ys.append(ys[-1] + f)
    top = ys[-1]
    OPT = cfg.get("opts", {})
    war = max(0.0, min(1.0, float(OPT.get("war", 0) or 0)))
    winter = OPT.get("season") == "winter"
    night = OPT.get("weather") == "night"
    collapse = war > 0 and rnd.random() < war * 0.35       # the top floor and roof partly gone
    roof_kind = unit.get("roof", "flat")
    pitched = roof_kind in ("gabled", "hipped") and not collapse and Dv <= 200 and Wv >= 30
    par_h = 3 if pitched else 9                            # eaves instead of a parapet
    dress = OPT.get("props", True) and not cfg["prof"].get("far") and not cfg["prof"].get("mini")
    own_dress = cfg["opts"].get("street_life", True) and cfg["opts"].get("pavement", True) and not cfg["opts"].get("war") and int(cfg.get("scale", 1) or 1) == 1
    full_tier = cfg["prof"].get("interior_floors", 0) >= 1   # awnings where shopfronts are real (full, light)
    cornice = dress and wkind in ("brick", "stone") and rnd.random() < 0.8 and lib.items("cornice_brick")
    corn_item = lib.pick("cornice_brick" if wkind == "brick" else "cornice_trim", rnd) if cornice else None
    fire_esc = (dress and wkind == "brick" and unit.get("upper_use") != "office" and 9 <= H <= 40
                and rnd.random() < 0.45)
    brushes = ["mat:masonry:0.46:0.45:0.43", style["floor"], wall_brush, style["inner"], "mat:wood:0.42:0.30:0.19",
               "mat:plaster:0.90:0.91:0.93" if winter else "BUILT-IN/brush/roof/concrete_reenforced.vox",
               "BUILT-IN/brush/floor/concrete_wet_gray.vox",
               "mat:masonry:0.72:0.69:0.63", style.get("base") or "BUILT-IN/brush/outerwall/stone_gray_dark.vox:rocks",
               # 10: window pane of the shell tiers. Solid: clear ones showed an empty box with daylight through the far wall
               "mat:glass:0.12:0.15:0.18:1.0"]
    tone = rnd.choice([(0.30, 0.30, 0.30), (0.40, 0.39, 0.37), (0.50, 0.49, 0.46), (0.25, 0.25, 0.26), (0.45, 0.42, 0.37), (0.56, 0.55, 0.53)])
    if winter:
        tone = (0.88, 0.89, 0.92)
    brushes += ["mat:masonry:" + ":".join(f"{min(1.0, c * f):.2f}" for c in tone) for f in (1.0, 0.86)]
    roof_mats = (len(brushes) - 1, len(brushes))
    if glass:                                              # opaque panels at every floor edge, like real curtain walls
        brushes.append("mat:masonry:" + rnd.choice(["0.27:0.32:0.37", "0.33:0.35:0.36", "0.22:0.25:0.28", "0.40:0.42:0.42"]))
    panel = len(brushes)
    panes = []
    if glass:                                              # floors without rooms: solid panes (clear ones showed a bare frame)
        g_ = rnd.choice([(0.25, 0.35, 0.44), (0.24, 0.33, 0.35), (0.30, 0.33, 0.35), (0.22, 0.28, 0.36)])
        brushes += ["mat:plaster:" + ":".join(f"{min(1.0, c * f):.2f}" for c in g_) for f in (0.8, 1.0, 1.3)]
        panes = [len(brushes) - 2, len(brushes) - 1, len(brushes)]
    if fire_esc:                                           # painted iron
        brushes.append("mat:metal:" + rnd.choice(["0.10:0.11:0.11", "0.16:0.13:0.11", "0.12:0.17:0.15"]))
    iron = len(brushes)
    # kitchen and bathroom floors; ceilings; walls and floor of shops and offices
    brushes += [rnd.choice(TILES), "mat:plaster:0.86:0.85:0.81", rnd.choice(PLAIN), rnd.choice(TILES[1:] + FLOORS[:3])]
    tile, ceil, plain, work = (len(brushes) - q for q in (3, 2, 1, 0))
    brushes += ["mat:plaster:0.95:0.93:0.86", f"mat:glass:0.80:0.62:0.38:1.0:{1.6 if night else 0.45}"]      # light switches; a window with the light on behind it
    plate, glow = len(brushes) - 1, len(brushes)
    some = random.Random(house * 31 + 7)                      # its own dice: what the lights do must not reshuffle the houses
    ops = Ops()
    # which sides face a street / a neighbour: side k midpoint, outward normal (local), in world
    sides = [((Wv / 2, 0), (0, -1), Wv), ((Wv, Dv / 2), (1, 0), Dv), ((Wv / 2, Dv), (0, 1), Wv), ((0, Dv / 2), (-1, 0), Dv)]
    side_info = []
    for (mx, mz), (nx, nz), L in sides:
        px, pz = rot_pt(O, a, (mx + nx * 6) * VOX, (mz + nz * 6) * VOX)
        p_out = Point(px, pz)
        party = any(o.distance(p_out) < 0.4 for o in others)
        street = roads_union.distance(Point(*rot_pt(O, a, (mx + nx * 40) * VOX, (mz + nz * 40) * VOX))) if not roads_union.is_empty else 99
        side_info.append({"party": party, "street": street, "L": L})
    tops_ = unit.get("tops") or [1e9] * len(others)        # how high each neighbour reaches over this unit's floor, in voxels
    near_ = [(o.buffer(0.4), t_) for o, t_ in zip(others, tops_) if o.distance(unit["rect"]) < 1.2]
    free_ = {}

    def free_runs(k, y):
        """Where wall k stands free at height y, [(from, to)]. A wall was blind as soon as a neighbour touched its middle, up to
        the roof: bare walls as high as the house over every lower neighbour, and windows with a wall right behind them."""
        who = tuple(i_ for i_, (_, t_) in enumerate(near_) if t_ > y + 12)
        if (k, who) not in free_:
            L_ = side_info[k]["L"] - (2 * T if k % 2 else 0)
            runs = [(0, L_)]
            if who:
                p0, p1 = (rot_pt(O, a, *(q * VOX for q in [(u_, -6), (Wv + 6, T + u_), (Wv - u_, Dv + 6), (-6, Dv - T - u_)][k])) for u_ in (0, L_))
                free = LineString([p0, p1]).difference(unary_union([near_[i_][0] for i_ in who]))
                runs = []
                for q in getattr(free, "geoms", [free]):
                    if q.geom_type == "LineString" and not q.is_empty:
                        us = sorted(math.dist(p0, c_) / VOX for c_ in (q.coords[0], q.coords[-1]))
                        runs.append((int(round(us[0])), int(round(us[1]))))
            free_[(k, who)] = runs
        return free_[(k, who)]
    gfn = unit.get("ground")                              # street height at world (x, z), in voxels over this unit's floor

    def drop(k, u):
        """How far (voxels) the ground lies under a doorstep at u along side k; negative = the ground is higher."""
        if gfn is None:
            return 0
        ln = [(u, -9), (Wv + 9, T + u), (Wv - u, Dv + 9), (-9, Dv - T - u)][k]
        g_ = gfn(*rot_pt(O, a, ln[0] * VOX, ln[1] * VOX))
        return 0 if g_ is None else int(round(1 - g_))

    def step_cost(k):
        if side_info[k]["party"]:
            return 9999.0
        L_ = side_info[k]["L"]
        return side_info[k]["street"] + 0.12 * max(0, min(abs(drop(k, L_ * q)) for q in (0.15, 0.35, 0.5, 0.65, 0.85)) - 3)
    front = min(range(4), key=step_cost)
    fronts = {front} | {k for k in ((front + 1) % 4, (front + 3) % 4)
                        if not side_info[k]["party"] and side_info[k]["street"] < 7.0 and side_info[k]["L"] > 70
                        and max(abs(drop(k, side_info[k]["L"] * q)) for q in (0.1, 0.5, 0.9)) <= 12}
    win_set = style["winset"]
    small = rnd.choice(["small", "small_double"])
    wsz = kit_size(win_set, small)
    ONE = kit_size(win_set, "small") or wsz or (99, 0, 0)
    sfront = kit_size(win_set, "outer_full_wall_wide")
    door_sz = (13, 26)
    stair = None
    nf = len(fls)
    iw, idp = Wv - 2 * T, Dv - 2 * T
    steps = 21
    if nf > 1:
        run = steps * 3
        if iw >= run + 40 and idp >= 30:
            stair = (T, T, T + run, T + 13)                      # x0, z0, x1, z1 (local vox), along x
        elif idp >= run + 40 and iw >= 30:
            stair = (T, T, T + 13, T + run)                      # along z
    lights = 0
    prof = cfg["prof"]

    def windows_of(k, y):
        """[(from, width)] of the windows in wall k of the floor at height y."""
        out_ = []
        for ua, ub in free_runs(k, y):
            row_ = [(ua + u_, wsz[0]) for u_ in window_row(ub - ua, wsz[0], wkind)]
            if not row_ and ub - ua >= ONE[0] + 6:                       # a short wall: one single window
                row_ = [(ua + (ub - ua - ONE[0]) // 2, ONE[0])]
            out_ += row_
        return out_
    blinds = {"small": "small_blinds_down", "small_double": "small_double_blinds_down"} if "dark_set" in win_set else {}

    def kit_(kind):
        w_ = "small" if kind == "win1" else small
        return "outer_full_wall_wide" if kind == "store" else w_ if inside or not blinds else blinds[w_]
    top_slab = nf if prof["slab_floors"] is None else max(1, prof["slab_floors"])
    kit_windows = prof.get("kit_windows", True)        # False: windows are glass voxels in the wall (no extra shapes)
    with_doors = prof.get("doors", True)
    under = False                                      # the storey below still needs its ceiling
    for f, fh in enumerate(fls):
        y0 = ys[f]
        last = f == nf - 1
        full = f < prof["interior_floors"]
        sparse = (not full) and f < prof.get("interior_sparse", 0)
        inside = full or sparse
        lit_shell = (not inside) and rnd.random() < prof.get("shell_lights", 0.15) * (2.5 if night else 1.0) * (1 - war)
        slab = f < top_slab
        ground = None
        if f == 0 and not unit.get("upper") and unit["use"] in rooms.KINDS and unit["use"] not in ("office", "living"):
            ground = unit["use"]
        plan_, walls_, baths_, kinds_, wins_, ways_ = [], [], set(), [], [], []
        if inside:
            by_office = unit.get("upper_use") == "office" or unit["use"] == "office"
            bx, bz = [], []
            if glass:                                       # dividing walls end at a mullion
                bx = [(q + 2, q + 13) for q in range(0, Wv, 15)]
                bz = [(T + q + 2, T + q + 13) for q in range(0, Dv, 15)]
            elif wsz:
                bx = sorted({(u, u + w_, 0) for u, w_ in windows_of(0, y0)} | {(Wv - u - w_, Wv - u, 2) for u, w_ in windows_of(2, y0)})
                bz = sorted({(T + u, T + u + w_, 1) for u, w_ in windows_of(1, y0)} | {(Dv - T - u - w_, Dv - T - u, 3) for u, w_ in windows_of(3, y0)})
            floor_m2 = Wv * Dv / 100                            # a big house has more rooms, not bigger ones; high floors are kept simpler
            most_ = int(max(10, min(24, floor_m2 / 32) if not (ground or by_office) and f <= 2 else min(16, floor_m2 / 60)))
            plan_, walls_, baths_ = rooms.layout(Wv, Dv, T, stair, rnd, 85 if ground or by_office else 62, bx, bz,
                                                 baths=not ground or Wv * Dv > 22000, most=most_)
            at = [{0: r[1] <= T, 1: r[2] >= Wv - T, 2: r[3] >= Dv - T, 3: r[0] <= T} for r in plan_]
            outside_ = {i for i, q in enumerate(at) if any(q[k] and not side_info[k]["party"] for k in range(4))}
            front_ = {i for i, q in enumerate(at) if any(q[k] for k in fronts) and i not in baths_}
            kinds_ = rooms.kinds_for(plan_, baths_, "office" if by_office else "home", ground, outside_, front_, rnd, unit.get("uses"))
            ways_ = rooms.ways_of(plan_, walls_)
        run_ = (3 * (fls[f - 1] // 2)) if f else 0          # the hole over a flight is as long as the flight
        # slab (chunked so no shape passes 200 vox)
        has_slab = slab and (f < prof.get("interior_sparse", 99) or f % max(1, int(prof.get("tower_slab_every", 4))) == 0)
        # the ceiling of the storey below is the underside of this floor: the game stores a piece in blocks of 8, so two plates
        # of one voxel cost twice the graphics memory of one plate of two (bench/mem_map.py, 2026-12-24)
        u = 1 if has_slab and under else 0
        for cx in range(0, Wv, 200):
            for cz in range(0, Dv, 200):
                w_, d_ = min(200, Wv - cx), min(200, Dv - cz)
                # the walls of a storey start one voxel over its floor line: a belt course fills that line on every floor
                # (it was a dark floor edge, and on floors without a slab an open slit with the storey floating on it)
                rim = [(0, 0, w_, T)] * (cz == 0) + [(0, d_ - T, w_, d_)] * (cz + d_ >= Dv) + \
                      [(0, 0, T, d_)] * (cx == 0) + [(w_ - T, 0, w_, d_)] * (cx + w_ >= Wv)
                if not has_slab and not rim:
                    continue
                ops.V(cx, y0 - u, cz, 0, (w_, 2 + u, d_))
                if u:
                    ops.M(ceil); ops.B(max(0, T - cx), 0, max(0, T - cz), min(w_, Wv - T - cx), 1, min(d_, Dv - T - cz))
                if has_slab:
                    ops.M(7 if f == 0 and not inside else work if ground or unit.get("upper_use") == "office" else 2); ops.B(0, u, 0, w_, u + 1, d_)
                ops.M(panel if glass else 8 if skin or wkind in ("brick", "stone") else 3)
                for (rx0, rz0, rx1, rz1) in rim:
                    ops.B(rx0, u, rz0, rx1, u + 1, rz1)
                if has_slab:
                    for (rx0, rz0, rx1, rz1), kd in zip(plan_, kinds_):      # tiles where it gets wet
                        q = (max(rx0 - cx, 0), max(rz0 - cz, 0), min(rx1 - cx, w_), min(rz1 - cz, d_))
                        if kd in ("bath", "kitchen") and q[2] > q[0] and q[3] > q[1]:
                            ops.M(tile); ops.B(q[0], u, q[1], q[2], u + 1, q[3])
                if stair and f > 0 and has_slab:
                    sx0, sz0, sx1, sz1 = stair
                    if sx1 - sx0 > sz1 - sz0:
                        sx1 = sx0 + run_
                    else:
                        sz1 = sz0 + run_
                    ops.M(0); ops.B(sx0 - cx, 0, sz0 - cz, sx1 - cx, 2 + u, sz1 - cz)
        h = fh - 1 + (par_h if last else 0)
        yb = y0 + 1
        # four outer walls, each its own shape (drawn along local x, thickness inward along local z)
        wall_defs = [((0, yb, 0, 0), Wv), ((Wv, yb, T, -90), Dv - 2 * T), ((Wv, yb, Dv, 180), Wv), ((0, yb, Dv - T, 90), Dv - 2 * T)]
        sw_ = {}                                            # room -> where its light switch is: (x, y, z) in building voxels
        room_at = lambda x_, z_: next((i for i, r_ in enumerate(plan_) if r_[0] <= x_ < r_[2] and r_[1] <= z_ < r_[3]), None)  # noqa: E731
        in_from = lambda k_, u_, d_: [(u_, d_), (Wv - d_, T + u_), (Wv - u_, Dv - d_), (d_, Dv - T - u_)][k_]  # noqa: E731
        for k, ((sx, sy, sz, ry), L) in enumerate(wall_defs):
            info = side_info[k]
            openings = []                                   # (u0, y0, w, h, kind)
            open_ = free_runs(k, y0) if near_ else [(0, L)]
            if not info["party"] or open_:
                if glass:
                    pass
                elif f == 0 and k in fronts and sfront and not unit.get("upper") and unit["use"] != "living" and not info["party"]:
                    sw, sh = sfront[0], sfront[2]
                    # every room along the street is a shop of its own: windows, and its own door where the street lies
                    # nearest to the floor (the middle if it is all the same). No dividing wall ends behind a pane.
                    spans = sorted((max(q[1], 0), min(q[2], L)) for q in (span_on(k, r, Wv, Dv, T) for r in plan_) if q) or [(0, L)]
                    big_ = max(spans, key=lambda q: q[1] - q[0])
                    for (ua, ub) in spans:
                        m_ = 10 if ua < 12 or ub > L - 12 else 4
                        room_w = ub - ua - 2 * m_
                        n_sf = max(0, (room_w - door_sz[0]) // (sw + 7))
                        cost_ = [max(3, abs(drop(k, ua + m_ + i * (sw + 7) + 6))) for i in range(n_sf + 1)]
                        di = min(range(n_sf + 1), key=lambda i: (cost_[i], abs(i - n_sf // 2)))
                        door_here = room_w >= door_sz[0] and ((ua, ub) == big_ or cost_[di] <= 12)
                        if not door_here:
                            n_sf = max(0, (room_w + 7) // (sw + 7))
                        used = n_sf * (sw + 7) - 7 + (door_sz[0] + 7 if door_here else 0)
                        xs = ua + (ub - ua - used) // 2
                        for i in range(n_sf + 1):
                            if door_here and i == di:
                                openings.append((xs, 0, door_sz[0], door_sz[1], "door"))
                                xs += door_sz[0] + 7
                            if i < n_sf:
                                openings.append((xs, 3, sw, sh, "store"))
                                xs += sw + 7
                elif wsz:
                    ww, wh = wsz[0], wsz[2]
                    sill = min(9 if f > 0 else 11, fh - 4 - wh)
                    if sill >= 5:
                        row_ = windows_of(k, y0)
                        openings += [(u0, sill, w1, wh, "win" if w1 == ww else "win1") for u0, w1 in row_]
                        if info["party"] and row_:
                            stats["windows_over_neighbours"] = stats.get("windows_over_neighbours", 0) + len(row_)
                    own_ = k == front and unit["use"] == "living"      # a home: windows and one front door, no shop front
                    if f == 0 and not unit.get("upper") and not info["party"] and (own_ and L > 26 or k == (front + 2) % 4 and L > 40 and -4 <= drop(k, L // 2) <= 8):
                        d0, d1 = L // 2 - 6, L // 2 - 6 + door_sz[0]
                        openings = [op for op in openings if op[0] >= d1 + 2 or op[0] + op[2] <= d0 - 2]     # no window in the doorway
                        openings.append((d0, 0, door_sz[0], door_sz[1], "door"))
            if not with_doors:
                openings = [op for op in openings if op[4] != "door"]
            if DEBUG_WALLS is not None and f <= 1:
                q0, q1 = (rot_pt(O, a, *(v_ * VOX for v_ in [(u_, -1), (Wv + 1, T + u_), (Wv - u_, Dv + 1), (-1, Dv - T - u_)][k])) for u_ in (0, L))
                DEBUG_WALLS.append((house, f, k, [round(v_, 2) for v_ in (*q0, *q1)], L, info["party"], open_, round(info["street"], 1), len(openings), fh, nf, unit["use"], style["wall"][2]))
            if inside:
                if glass and not info["party"]:
                    wins_.append(rooms.wall_of(k, Wv, Dv, T, 0, L) + (0 if sy <= 5 else 8,))
                for (ou, oy, ow, oh, kind) in openings:
                    q = rooms.wall_of(k, Wv, Dv, T, ou, ou + ow)
                    if kind == "door":
                        ways_.append({0: (q[1] - 1, T, q[2] + 1, T + 14), 1: (Wv - T - 14, q[1] - 1, Wv - T, q[2] + 1),
                                      2: (q[1] - 1, Dv - T - 14, q[2] + 1, Dv - T), 3: (T, q[1] - 1, T + 14, q[2] + 1)}[k])
                    else:
                        wins_.append(q + (oy,))
            if last and corn_item and not info["party"] and not collapse:     # cornice band along the street walls
                cw = int(round(corn_item["size_m"][0] / VOX))
                for c_u in range(cw // 2, L - cw // 2 + 1, cw):
                    cx_, cz_, cyaw = on_wall(O, a, sx, sz, ry, c_u, corn_item["size_m"][1] / 2 / VOX)
                    xml.append(lib.xml(corn_item, cx_, (yb + h - par_h - int(corn_item["size_m"][2] / VOX)) * VOX, cz_, cyaw))
                stats["cornices"] = stats.get("cornices", 0) + 1
            if fire_esc and k == front and f >= 1 and L > 60:                 # fire escape: a landing per floor, stairs between
                wins = [op for op in openings if op[4] == "win"]
                w_e = wins[len(wins) // 3] if wins else (L // 3, 9, 14, 17)
                e0, el, ed = max(2, w_e[0] - 14), 44, 10
                e0 = min(e0, L - el - 2)
                c_, s_ = int(round(math.cos(math.radians(ry)))), int(round(math.sin(math.radians(ry))))
                hh = 12 if last else fh + 1
                ops.V(sx + e0 * c_ - ed * s_, yb + 1, sz - e0 * s_ - ed * c_, ry, (el, hh, ed))
                ops.M(iron)
                ops.B(0, 0, 0, el, 1, ed)                                   # landing, with an open railing
                for gx in range(1, el - 1, 2):
                    ops.M(0); ops.B(gx, 0, 2, gx + 1, 1, ed - 1)
                ops.M(iron)
                for rx in list(range(0, el, 6)) + [el - 1]:
                    ops.B(rx, 1, 0, rx + 1, 10, 1)
                ops.B(0, 9, 0, el, 10, 1); ops.B(0, 5, 0, el, 6, 1)
                ops.B(0, 9, 0, 1, 10, ed); ops.B(el - 1, 9, 0, el, 10, ed)
                if not last:                                                 # stair flight to the next landing
                    up_ = hh - 1
                    for i in range(up_):
                        xi = 4 + int(i * (el - 12) / up_)
                        ops.B(xi, 1 + i, 3, xi + 3, 2 + i, 7)
                stats["fire_escapes"] = stats.get("fire_escapes", 0) + 1
            for c0 in range(0, L, 200):
                cl = min(200, L - c0)
                ar = math.radians(ry)
                ox, oz = sx + c0 * math.cos(ar), sz - c0 * math.sin(ar)
                ops.V(int(round(ox)), sy, int(round(oz)), ry, (cl, h, T))
                if glass:
                    if inside or f == 0:
                        ops.M(3); ops.B(0, 0, 1, cl, h, 2)              # glass sheet
                    else:
                        ops.M(panes[1]); ops.B(0, 0, 1, cl, h, 2)
                        for mx in range(0, cl, 15):
                            tone_ = rnd.random()
                            if tone_ < 0.5:
                                ops.M(panes[0 if tone_ < 0.3 else 2]); ops.B(mx, 0, 1, min(cl, mx + 15), h, 2)
                    ops.M(8)
                    for mx in range(0, cl, 15):
                        ops.B(mx, 0, 0, mx + 1, h, 3)                 # mullions every 1.5 m
                    if sy > 5:                                       # floor band; the street floor stays open
                        ops.M(panel); ops.B(0, 0, 0, cl, 8, 2)
                    ops.M(8); ops.B(0, 0, 0, cl, 1, 3)
                else:
                    ops.M(3); ops.B(0, 0, 0, cl, h, 1 if skin else T)
                    if skin:
                        ops.M(8); ops.B(0, 0, 1, cl, h, T)
                if last:
                    ops.M(8); ops.B(0, h - 3, 0, cl, h - 1, T)        # cornice band under the parapet top
                ops.M(0)
                for (ou, oy, ow, oh, kind) in openings:
                    a0, a1 = max(ou, c0), min(ou + ow, c0 + cl)
                    if a1 > a0:
                        ops.B(a0 - c0, oy, 0, a1 - c0, oy + oh, T)
                if war and rnd.random() < war * 0.55:          # shell holes: two overlapping boxes, ragged
                    for _ in range(rnd.randint(1, 1 + int(3 * war))):
                        hx, hy = rnd.randint(0, max(0, cl - 4)), rnd.randint(0, max(0, h - 6))
                        hw, hh = rnd.randint(4, 4 + int(22 * war)), rnd.randint(4, 4 + int(16 * war))
                        ops.B(hx, hy, 0, hx + hw, hy + hh, T)
                        ops.B(hx + rnd.randint(-3, 3), hy + rnd.randint(2, 6), 0, hx + hw // 2 + rnd.randint(1, 6),
                              hy + hh + rnd.randint(1, 5), T)
                if collapse and last:                          # broken top edge
                    u = 0
                    while u < cl:
                        seg = rnd.randint(8, 24)
                        ops.B(u, rnd.randint(int(h * 0.15), h), 0, min(cl, u + seg), h, T)
                        u += seg
                if not kit_windows:                             # pane on the inner face: reads as an inset window
                    for (ou, oy, ow, oh, kind) in openings:
                        a0, a1 = max(ou, c0), min(ou + ow, c0 + cl)
                        if a1 > a0 and kind != "door":
                            ops.M(glow if some.random() < (0.4 if night else 0.13) * (1 - war) else 10)
                            ops.B(a0 - c0, oy, T - 1, a1 - c0, oy + oh, T)
                if inside and sy > 5 - 5 * (f == 0):            # a light switch beside every outer door
                    for (ou, oy, ow, oh, kind) in openings:
                        s_ = ou + ow + 2
                        if kind == "door" and c0 <= s_ < c0 + cl and s_ < L - 2:
                            rix = room_at(*in_from(k, s_ + 0.5, T + 4))
                            if rix is not None and rix not in sw_:
                                ops.M(plate); ops.B(s_ - c0, 11, T - 1, s_ - c0 + 1, 13, T)
                                qx, qz = in_from(k, s_ + 0.5, T)
                                sw_[rix] = (qx, yb + 12, qz)
            if own_dress and f <= 1 and not info["party"] and not unit.get("upper"):      # where the street may hang things on the wall
                if f == 0:
                    (wx0, wz0, wyaw), (wx1, wz1, _) = on_wall(O, a, sx, sz, ry, 0, 0), on_wall(O, a, sx, sz, ry, L, 0)
                    stats.setdefault("walls_at", []).append([wx0, wz0, wx1, wz1, wyaw, yb * VOX, H + yb * VOX])
                for (ou, oy, ow, oh, kind) in openings:
                    qx, qz, qyaw = on_wall(O, a, sx, sz, ry, ou + ow / 2, 0)
                    stats.setdefault("openings_at", []).append([qx, (yb + oy) * VOX, qz, qyaw, ow * VOX, oh * VOX, kind])
            if own_dress and f and not info["party"] and unit.get("upper_use") != "office" and not glass:     # balconies, flower boxes (gen/fronts.py)
                for (ou, oy, ow, oh, kind) in openings:
                    if kind != "door":
                        qx, qz, qyaw = on_wall(O, a, sx, sz, ry, ou + ow / 2, 0)
                        stats.setdefault("upper_at", []).append([qx, (yb + oy) * VOX, qz, qyaw, ow * VOX, oh * VOX, yb * VOX, house, k])
            # place windows / doors (world transforms)
            ar = math.radians(ry)
            for (ou, oy, ow, oh, kind) in openings:
                uc = ou + ow / 2
                in_ = T / 2
                if kind != "door" and kit_windows:          # the game's window models are 6-8 voxels deep, the wall is 2
                    ws_ = kit_size(win_set, kit_(kind))
                    in_ = max(in_, ws_[1] / 2 - 1) if ws_ else in_
                lx = sx + uc * math.cos(ar) + in_ * math.sin(ar)
                lz = sz - uc * math.sin(ar) + in_ * math.cos(ar)
                wx, wz = rot_pt(O, a, lx * VOX, lz * VOX)
                wy = (yb + oy) * VOX
                rot = (a + ry) % 360
                if own_dress and kind == "store" and f == 0 and not unit.get("upper") and not info["party"]:       # a glowing sign behind the glass (gen/fronts.py)
                    nx_, nz_, nyaw = on_wall(O, a, sx, sz, ry, uc, -(2 * in_ + 2.0))
                    stats.setdefault("neon_at", []).append([round(nx_, 2), wy, round(nz_, 2), nyaw, ow, oh, house, unit["use"]])
                if kind == "door":
                    dz_ = min(40, drop(k, uc))
                    if dz_ > 2 and not unit.get("upper"):          # stone steps from the door down to the street
                        doorsteps(ops, sx, sz, ry, ou, ow, dz_, L)
                        stats["doorsteps"] = stats.get("doorsteps", 0) + 1
                    xml.append(f'<instance pos="{wx:.2f} {wy:.2f} {wz:.2f}" rot="0 {rot:.1f} 0" file="BUILT-IN/prefab/door/outer_wood_brown_left.xml"/>')
                    stats["doors"] += 1
                    if f == 0 and k in fronts and not unit.get("upper"):          # what lies behind it: the street puts a sign over it
                        qx, qz = {0: (uc, T + 4), 1: (Wv - T - 4, T + uc), 2: (Wv - uc, Dv - T - 4), 3: (T + 4, Dv - T - uc)}[k]
                        kd = next((kd_ for r_, kd_ in zip(plan_, kinds_) if r_[0] <= qx < r_[2] and r_[1] <= qz < r_[3]), None) if inside else None
                        dx_, dz_o, dyaw = on_wall(O, a, sx, sz, ry, uc, 0)
                        stats.setdefault("front_doors", []).append([kd or unit["use"], round(dx_, 2), round(wy, 2), round(dz_o, 2), round(dyaw, 1)])
                    if inside and f == 0 and not unit.get("upper") and ou >= 8 and house not in stats.setdefault("fuse_boxes", []):
                        fx_, fz_, fyaw = on_wall(O, a, sx, sz, ry, ou - 4, -(T + 1))       # one fuse box a house, inside, beside its door
                        xml.append(f'<vox tags="tdfuse={house} interact" pos="{fx_:.2f} {(yb + 12) * VOX:.2f} {fz_:.2f}" rot="0 {(fyaw + 180) % 360:.1f} 0" file="MOD/vox/fusebox.vox"/>')
                        stats["fuse_boxes"].append(house)
                elif kind == "store" and dress and full_tier and rnd.random() < 0.6:
                    if own_dress:                                             # striped ones, drawn to the window's width (gen/street.py)
                        ax, az, ayaw = on_wall(O, a, sx, sz, ry, uc, 0)
                        stats.setdefault("awnings_at", []).append([ax, (yb + oy + oh) * VOX, az, ayaw, (ow + 2) * VOX, house])
                    aw = None if own_dress else lib.pick("awning", rnd, "wide" if ow > 35 else "small")
                    if aw:
                        ax, az, ayaw = on_wall(O, a, sx, sz, ry, uc, aw["size_m"][1] / 2 / VOX)
                        xml.append(lib.xml(aw, ax, (yb + oy + oh + 1) * VOX, az, ayaw))
                        stats["awnings"] = stats.get("awnings", 0) + 1
                    obj = "outer_full_wall_wide"
                    xml.append(f'<vox pos="{wx:.2f} {wy:.2f} {wz:.2f}" rot="0 {rot:.1f} 0" file="{win_set}" object="{obj}"/>')
                    stats["windows"] += 1
                elif kit_windows and not (war and rnd.random() < war * 0.6):   # blown-out windows stay open
                    obj = kit_(kind)
                    xml.append(f'<vox pos="{wx:.2f} {wy:.2f} {wz:.2f}" rot="0 {rot:.1f} 0" file="{win_set}" object="{obj}"/>')
                    stats["windows"] += 1
                    if own_dress and "blinds" not in obj and not info["party"]:        # curtains and blinds behind it (gen/fronts.py)
                        cx_, cz_, cyaw = on_wall(O, a, sx, sz, ry, uc, -(2 * in_ + 2.6))
                        stats.setdefault("panes_at", []).append([round(cx_, 2), wy, round(cz_, 2), cyaw, ow, oh, house, bool(ground) or unit.get("upper_use") == "office"])
        # stairs up to the next floor
        if stair and not last and f + 1 < top_slab and f + 1 < prof.get("interior_sparse", 99):
            sx0, sz0, sx1, sz1 = stair
            along_x = (sx1 - sx0) > (sz1 - sz0)
            ops.V(0, yb, 0, 0, (sx1, fh, sz1))
            ops.M(5)
            for s in range(fh // 2):                             # rise 2 vox per step: lands on the next slab
                if along_x:
                    ops.B(sx0 + s * 3, s * 2, sz0, sx0 + s * 3 + 3, s * 2 + 2, sz1)
                else:
                    ops.B(sx0, s * 2, sz0 + s * 3, sx1, s * 2 + 2, sz0 + s * 3 + 3)
        # a railing round the stairs hole, open where the next flight starts and at the landing
        if stair and inside and f and has_slab:
            sx0, sz0, sx1, sz1 = stair
            along_x = (sx1 - sx0) > (sz1 - sz0)
            r0, r1 = 13, run_ - 1
            if along_x:
                ops.V(sx0 + r0, yb, sz1, 0, (r1 - r0, 10, 1))
            else:
                ops.V(sx1, yb, sz0 + r0, 0, (1, 10, r1 - r0))
            ops.M(5)
            for q in [*range(0, r1 - r0, 5), r1 - r0 - 1]:
                ops.B(*((q, 0, 0, q + 1, 10, 1) if along_x else (0, 0, q, 1, 10, q + 1)))
            ops.B(*((0, 9, 0, r1 - r0, 10, 1) if along_x else (0, 9, 0, 1, 10, r1 - r0)))
        # white ceiling under the next floor; where that has a slab it is drawn with it, and the last one with the roof
        next_slab = f + 1 < top_slab and (f + 1 < prof.get("interior_sparse", 99) or (f + 1) % max(1, int(prof.get("tower_slab_every", 4))) == 0)
        under = inside and not collapse and (last or next_slab)
        if inside and not collapse and not under:
            for cx in range(T, Wv - T, 200):
                for cz in range(T, Dv - T, 200):
                    w_, d_ = min(200, Wv - T - cx), min(200, Dv - T - cz)
                    ops.V(cx, y0 + fh - 1, cz, 0, (w_, 1, d_)); ops.M(ceil); ops.B(0, 0, 0, w_, 1, d_)
                    if stair and not last:
                        sx0, sz0, sx1, sz1 = stair
                        run2 = 3 * (fh // 2)
                        if sx1 - sx0 > sz1 - sz0:
                            sx1 = sx0 + run2
                        else:
                            sz1 = sz0 + run2
                        ops.M(0); ops.B(sx0 - cx, 0, sz0 - cz, sx1 - cx, 1, sz1 - cz)
        for (axis, c, s0, s1, gap) in walls_:               # dividing walls, a framed doorway in each
            wb = plain if ground or unit.get("upper_use") == "office" else 4
            deep = "plaster" not in brushes[wb - 1]
            for q0 in range(s0, s1, 200):
                q1 = min(s1, q0 + 200)
                n_ = q1 - q0
                # drawn along local x like the outer walls, so the finish lies on the wall and not across it
                ops.V(*((c - 1, yb, q1, 90, (n_, fh - 2, 2)) if axis == "z" else (q0, yb, c - 1, 0, (n_, fh - 2, 2))))
                ops.M(wb); ops.B(0, 0, 0 if deep else 1, n_, fh - 2, 2)
                if gap is not None and gap + 11 > q0 and gap - 1 < q1:
                    g0, g1 = (q1 - gap - 10, q1 - gap) if axis == "z" else (gap - q0, gap + 10 - q0)
                    ops.M(5); ops.B(max(0, g0 - 1), 0, 0, min(n_, g1 + 1), 23, 2)
                    ops.M(0); ops.B(max(0, g0), 0, 0, min(n_, g1), 22, 2)
                s_ = None if gap is None else gap + 12 if gap + 14 <= s1 else gap - 3
                if s_ is not None and max(q0, s0) <= s_ < q1:               # and on both sides of every doorway
                    for side in (0, 1):
                        w_c = c - 4 if side == 0 else c + 4
                        rix = room_at(*((w_c, s_ + 0.5) if axis == "z" else (s_ + 0.5, w_c)))
                        if rix is not None and rix not in sw_:
                            u_ = q1 - s_ - 1 if axis == "z" else s_ - q0
                            ops.M(plate); ops.B(u_, 11, side, u_ + 1, 13, side + 1)
                            face_ = c - 1 if side == 0 else c + 1
                            sw_[rix] = (face_, yb + 12, s_ + 0.5) if axis == "z" else (s_ + 0.5, yb + 12, face_)
        if lit_shell and stats["lights"] < prof["lights_total"]:
            lx_, lz_ = rnd.uniform(T + 20, Wv - T - 20), rnd.uniform(T + 20, Dv - T - 20)
            wx, wz = rot_pt(O, a, lx_ * VOX, lz_ * VOX)
            xml += life.lamps("office", 0, (lx_ - 9, lz_ - 5, lx_ + 9, lz_ + 5), None, (ys[f + 1] - 1) * VOX, O, a, rot_pt, house)
            stats["lights"] += 1
        # furnish + light every room
        holes_ = []
        if stair:
            sx0, sz0, sx1, sz1 = stair
            holes_ = [(sx0, sz0, sx1 + 11, sz1 + 9) if sx1 - sx0 > sz1 - sz0 else (sx0, sz0, sx1 + 9, sz1 + 11)]
        hit = lambda q, r: q[0] < r[2] and r[0] < q[2] and q[1] < r[3] and r[1] < q[3]  # noqa: E731
        for ri, (rr, kind) in enumerate(zip(plan_, kinds_)):
            area_m2 = (rr[2] - rr[0]) * (rr[3] - rr[1]) * VOX * VOX
            face = {0: rr[1] <= T, 1: rr[0] <= T, 2: rr[3] >= Dv - T, 3: rr[2] >= Wv - T}      # n w s e
            land_ = [stair] if stair else []
            wins = [q for q in wins_ if face[q[0]] and q[1] < (rr[2] if q[0] % 2 == 0 else rr[3]) and q[2] > (rr[0] if q[0] % 2 == 0 else rr[1])]
            if stats["furniture"] < prof["furniture_total"] and rnd.random() >= war * 0.5:
                near = [q for q in ways_ if hit(q, rr)]
                land = [q for q in holes_ if hit(q, rr)]
                foot = []                                    # where a flight is stepped on and off
                for q in land:
                    sx0, sz0, sx1, sz1 = stair
                    foot = [(sx0, sz1 + 1, sx0 + 10, sz1 + 9), (sx1 + 2, sz0, sx1 + 10, sz1)] if sx1 - sx0 > sz1 - sz0 else \
                           [(sx1 + 1, sz0, sx1 + 9, sz0 + 10), (sx0, sz1 + 2, sx1, sz1 + 10)]
                lod = 2 if sparse else 0 if f < prof.get("furnished_floors", 2) else 1
                n_main = 0
                for n_it, it in enumerate(rooms.plan(kind, rr, near + [q for q in foot if hit(q, rr)], wins, rnd, lod, land)):
                    wx, wz = rot_pt(O, a, it.x * VOX, it.z * VOX)
                    loose = it.prop and f < 3 and stats.get("loose", 0) < prof.get("loose_total", 3000)
                    use_ = {"cash_register": "tdtill interact", "soda_machine": "tdsoda interact", "": f"tdmusic tdh={house} interact"}.get(it.obj)
                    mine_ = f'file="{it.path}"' + (f' object="{it.obj}"' if it.obj else "") + (f' tags="{use_}"' if use_ and f < 2 else "")
                    if it.obj == "cabinet" and it.path.endswith("storage_industrial_set.vox") and lod == 0 and stats.get("cabinets", 0) < 40 and math.hypot(wx, wz) < 90:       # the game's own one, with doors that open
                        t_ = math.radians(a + it.rot + 180)
                        cx_, cz_ = wx - 0.1 * (math.cos(t_) + math.sin(t_)), wz - 0.1 * (math.cos(t_) - math.sin(t_))
                        xml.append(f'<instance pos="{cx_:.2f} {(yb + it.y) * VOX - 0.1:.2f} {cz_:.2f}" rot="0 {math.degrees(t_) % 360:.1f} 0" file="BUILT-IN/prefab/prop/cabinet_metal_gray.xml"/>'
                                   + rank_mark(it, n_main, f, math.hypot(wx, wz), area_m2, n_it == 0))
                        n_main += 1
                        stats["furniture"] += 1
                        stats["cabinets"] = stats.get("cabinets", 0) + 1
                        continue
                    xml.append(f'<vox pos="{wx:.2f} {(yb + it.y) * VOX:.2f} {wz:.2f}" rot="0 {(a + it.rot) % 360:.1f} 0" '
                               + mine_ + (' prop="true"' if loose else "") + "/>"
                               + rank_mark(it, n_main, f, math.hypot(wx, wz), max(area_m2, 100) if kind == "kitchen" else area_m2, n_it == 0))
                    n_main += not DECOR.search(it.path + it.obj)
                    stats["furniture"] += 1
                    stats["loose"] = stats.get("loose", 0) + loose
            stats["rooms"] = stats.get("rooms", 0) + 1
            stats.setdefault("room_list", []).append([kind, f, *[round(v, 2) for v in rot_pt(O, a, (rr[0] + rr[2]) / 2 * VOX, (rr[1] + rr[3]) / 2 * VOX)],
                                                      round(yb * VOX, 2), round((rr[2] - rr[0]) * VOX, 1), round((rr[3] - rr[1]) * VOX, 1), round(a, 1)])
            if area_m2 >= 4:
                # every room gets one; v2_build keeps as many as the map may have, street floors first
                R_ = len(stats["room_list"])
                new_ = life.lamps(kind, R_, rr, stair, (ys[f + 1] - 1) * VOX, O, a, rot_pt, house)
                xml += new_
                stats["lights"] += len(new_)
                if ri not in sw_ and new_:                       # no door in this room, only stairs: a free bit of outer wall, near the steps
                    mid_ = ((stair[0] + stair[2]) / 2, (stair[1] + stair[3]) / 2) if stair else ((rr[0] + rr[2]) / 2, (rr[1] + rr[3]) / 2)
                    spots = []
                    for fc in (q for q in face if face[q]):
                        lo, hi, full_ = (rr[0], rr[2], Wv) if fc % 2 == 0 else (rr[1], rr[3], Dv)
                        for t in range(max(lo, T) + 3, min(hi, full_ - T) - 3, 2):
                            if any(q[0] == fc and q[1] - 2 < t < q[2] + 2 for q in wins_):
                                continue
                            x_, z_ = {0: (t, T), 1: (T, t), 2: (t, Dv - T - 1), 3: (Wv - T - 1, t)}[fc]
                            if not any(q[0] - 1 <= x_ <= q[2] and q[1] - 1 <= z_ <= q[3] for q in land_):
                                spots.append((math.hypot(x_ - mid_[0], z_ - mid_[1]), x_, z_))
                    if spots:
                        _, x_, z_ = min(spots)
                        ops.V(x_, yb + 11, z_, 0, (1, 2, 1)); ops.M(plate); ops.B(0, 0, 0, 1, 2, 1)
                        sw_[ri] = (x_ + 0.5, yb + 12, z_ + 0.5)
                if ri in sw_:
                    qx, qy, qz = sw_[ri]
                    wx, wz = rot_pt(O, a, qx * VOX, qz * VOX)
                    stats.setdefault("switches", []).append([R_, round(wx, 2), round(qy * VOX, 2), round(wz, 2)])
    fd = int(unit.get("found", 0))
    if fd >= 3:
        for (sx, sz, ry, L) in ((0, 0, 0, Wv), (Wv, T, -90, Dv - 2 * T), (Wv, Dv, 180, Wv), (0, Dv - T, 90, Dv - 2 * T)):
            for c0 in range(0, L, 200):
                cl = min(200, L - c0)
                ar = math.radians(ry)
                ops.V(int(round(sx + c0 * math.cos(ar))), -fd, int(round(sz - c0 * math.sin(ar))), ry, (cl, fd, T))
                ops.M(9); ops.B(0, 0, 0, cl, fd, T)
    # roof slab + rooftop kit
    for cx in range(0, Wv, 200):
        for cz in range(0, Dv, 200):
            w_, d_ = min(200, Wv - cx), min(200, Dv - cz)
            u = 1 if under and ys[nf] == top else 0
            ops.V(cx, top - u, cz, 0, (w_, 3 + u, d_))
            if u:
                ops.M(ceil); ops.B(max(0, T - cx), 0, max(0, T - cz), min(w_, Wv - T - cx), 1, min(d_, Dv - T - cz))
            ops.M(6); ops.B(0, u, 0, w_, u + 2, d_)
            # tar, membrane or gravel over the slab: the game's concrete brush ends in a layer of bare rebar
            ops.M(roof_mats[0]); ops.B(0, u + 2, 0, w_, u + 3, d_)
            for _ in range(rnd.randint(1, 3) if w_ > 60 and d_ > 60 else 0):          # patched areas
                ops.M(roof_mats[1])
                pw, pd = rnd.randint(15, max(16, w_ // 3)), rnd.randint(15, max(16, d_ // 3))
                px, pz = rnd.randint(2, w_ - pw - 2), rnd.randint(2, d_ - pd - 2)
                ops.B(px, u + 2, pz, px + pw, u + 3, pz + pd)
            if collapse:                                       # holes through the roof
                ops.M(0)
                for _ in range(rnd.randint(2, 5)):
                    rx, rz = rnd.randint(0, max(0, w_ - 10)), rnd.randint(0, max(0, d_ - 10))
                    ops.B(rx, 0, rz, rx + rnd.randint(8, 40), 3, rz + rnd.randint(8, 40))
    if pitched:                                        # 35 degree roof on top of the attic floor, hollow inside
        brushes.append("mat:plaster:0.90:0.91:0.93" if winter else style.get("roof_mat") or rnd.choice(
            ["mat:masonry:0.33:0.21:0.17", "mat:masonry:0.24:0.24:0.26", "mat:masonry:0.40:0.27:0.20", "mat:wood:0.30:0.24:0.18"]))
        RB = len(brushes)
        rh, hip = max(8, int(Dv / 2 * 0.7)), roof_kind == "hipped"
        rows = [(k, int(math.floor(k / 0.7))) for k in range(-2, rh)]          # from the eaves, 3 voxels out over the wall
        rows = [(k, ins) for k, ins in rows if 2 * ins + 2 < Dv and (not hip or 2 * ins + 2 < Wv)]
        for cx in range(0, Wv, 200):
            w_ = min(200, Wv - cx)
            first, lastc = cx == 0, cx + w_ >= Wv
            ex_ = 3 if hip else 0
            # one hollow box is mostly air, and a shape costs its whole box: big gabled roofs go up in strips
            nb = 1 if hip or w_ * rh * Dv < 150_000 else 3
            for q in range(nb):
                part = rows[q * len(rows) // nb:(q + 1) * len(rows) // nb]
                k0, i0, i1 = part[0][0], part[0][1], part[-1][1] + 3
                for side in ((0, 1) if nb > 1 else (2,)):
                    z0 = Dv - i1 if side == 1 else i0 if nb > 1 else -3
                    dz = i1 - i0 if nb > 1 else Dv + 6
                    ops.V(cx - ex_, top + 3 + k0, z0, 0, (w_ + 2 * ex_, len(part) + 1, dz))
                    ops.M(RB)
                    for k, ins in part:
                        hx0 = (ins if hip and first else 0) + ex_
                        hx1 = (w_ - ins if hip and lastc else w_) + ex_
                        y_ = k - k0
                        if side != 1:
                            ops.B(hx0, y_, ins - z0, hx1, y_ + 1, ins + 3 - z0)
                        if side != 0:
                            ops.B(hx0, y_, Dv - ins - 3 - z0, hx1, y_ + 1, Dv - ins - z0)
                        if hip and first:
                            ops.B(hx0, y_, ins - z0, hx0 + 3, y_ + 1, Dv - ins - z0)
                        if hip and lastc:
                            ops.B(hx1 - 3, y_, ins - z0, hx1, y_ + 1, Dv - ins - z0)
                    if q == nb - 1 and side != 1:              # the ridge
                        k, ins = part[-1]
                        ops.B((ins if hip and first else 0) + ex_, k - k0 + 1, ins - z0, (w_ - ins if hip and lastc else w_) + ex_,
                              k - k0 + 2, Dv - ins - z0)
        if not hip:                                    # gable ends: walls like the others (drawn sideways, the brush gave slats)
            for (gx, gz, gry) in ((Wv, 0, -90), (0, Dv, 90)):
                ops.V(gx, top + 3, gz, gry, (Dv, rh, T))
                for m_, t0, t1 in (((3, 0, 1), (8, 1, T)) if skin else ((3, 0, T),)):
                    ops.M(m_)
                    for k, ins in rows[2:]:
                        ops.B(ins + 1, k, t0, Dv - ins - 1, k + 1, t1)
        if not hip and Wv >= 60 and dress:             # a chimney beside the ridge
            ops.V(rnd.choice([int(Wv * 0.2), int(Wv * 0.75)]), top + 3, Dv // 2 - 8, 0, (7, rh + 9, 5))
            ops.M(1); ops.B(0, 0, 0, 7, rh + 8, 5); ops.M(8); ops.B(0, rh + 8, 0, 7, rh + 9, 5)
        stats["pitched_roofs"] = stats.get("pitched_roofs", 0) + 1
    if pitched:
        pass
    elif dress and not collapse and lib.items("roof_ac"):
        if own_dress and not side_info[front]["party"]:                                       # where a big sign may stand
            sx, sz, ry, L = ((0, 0, 0, Wv), (Wv, T, -90, Dv - 2 * T), (Wv, Dv, 180, Wv), (0, Dv - T, 90, Dv - 2 * T))[front]
            qx, qz, qyaw = on_wall(O, a, sx, sz, ry, L / 2, 0)
            stats.setdefault("tops_at", []).append([qx, qz, qyaw, L * VOX, (top + 3) * VOX, H, wkind])
        roof_dress(O, a, Wv, Dv, (top + 3) * VOX, H, "glass" if glass else wkind, rnd, xml, stats, unit)
    else:
        for _ in range(rnd.randint(1, 3) if Wv * Dv > 2500 else 0):
            lx, lz = rnd.uniform(20, Wv - 20), rnd.uniform(20, Dv - 20)
            wx, wz = rot_pt(O, a, lx * VOX, lz * VOX)
            obj = rnd.choice(["BUILT-IN/vox/exterior/ac_medium.vox", "BUILT-IN/vox/exterior/ac_small.vox"])
            xml.append(f'<vox pos="{wx:.2f} {(top + 3) * VOX:.2f} {wz:.2f}" rot="0 {a:.1f} 0" file="{obj}"/>')
    ox_, oz_ = O
    xml.insert(0, f'<voxscript pos="{ox_:.2f} 0.0 {oz_:.2f}" rot="0 {a:.2f} 0" file="MOD/script/bldg.lua">'
                  f'<parameters brushes="{";".join(brushes)}" ops="{ops.text()}"/></voxscript>')
    stats["voxels"] += ops.vox
    stats["shapes"] += len(ops.shapes)
    walls_ = stats.setdefault("walls", [0, 0.0, 0.0])               # drawn by the voxscript at load: pieces, million voxels of box and stored
    walls_[0] += len(ops.shapes)
    walls_[1] = round(walls_[1] + sum(s[0] * s[1] * s[2] for s in ops.shapes) / 1e6, 3)
    walls_[2] = round(walls_[2] + sum(voxio.stored(s) for s in ops.shapes) / 1e6, 3)
    stats["max_shape"] = max([stats["max_shape"]] + [max(s) for s in ops.shapes])
    stats["floors"] += nf
    stats["units"] += 1


# ----------------------------------------------------------------------------------------------- street
def street_kit(cfg, roads, road_poly, bpolys, area, rnd, xml, stats):
    bunion = unary_union(bpolys) if bpolys else Polygon()
    inner = area.buffer(-3)
    pts_lamp, pts_tree, pts_car = [], [], []
    cars = ["generic_sedan_red", "generic_small_blue", "suv_silver", "van_white", "pickup_red", "generic_stationwagon_blue_dark",
            "classic_blue", "generic_sedan_white_stripes", "suv_silver_dirty", "pickup_black"]

    def free_spot(p, min_b):
        return inner.contains(p) and not road_poly.buffer(0.3).contains(p) and bunion.distance(p) >= min_b

    for ln, r in roads:
        w = ROAD_W[r["class"]]
        if w < 8:
            continue
        L = ln.length
        for side in (-1, 1):
            for dist, step, kind in ((w / 2 + 0.8, 24.0, "lamp"), (w / 2 + 1.6, 13.0, "tree"), (w / 2 - 1.3, 7.5, "car")):
                s = rnd.uniform(3, step)
                while s < L - 3:
                    p = ln.interpolate(s)
                    q = ln.interpolate(min(L, s + 0.5))
                    dx, dz = q.x - p.x, q.y - p.y
                    n = math.hypot(dx, dz) or 1
                    nx, nz = -dz / n * side, dx / n * side
                    pt = Point(p.x + nx * dist, p.y + nz * dist)
                    yaw = math.degrees(math.atan2(-dz, dx))
                    if kind == "lamp" and free_spot(pt, 0.8):
                        pts_lamp.append((pt, yaw))
                    elif kind == "tree" and free_spot(pt, 1.8) and rnd.random() < 0.8:
                        pts_tree.append((pt, yaw))
                    elif kind == "car" and w >= 10 and road_poly.contains(pt.buffer(1.0)) and inner.contains(pt) and rnd.random() < 0.55:
                        pts_car.append((pt, yaw + (180 if side < 0 else 0)))
                    s += step

    def dedupe(pts, d):
        out = []
        for p, y in pts:
            if all(p.distance(q) >= d for q, _ in out):
                out.append((p, y))
        return out

    for p, y in dedupe(pts_lamp, 12):
        xml.append(f'<instance pos="{p.x:.2f} 0.0 {p.y:.2f}" rot="0 {y:.1f} 0" file="BUILT-IN/prefab/light/floor_lamppost.xml"/>')
        stats["lamps"] += 1
    pts_tree = [pt for pt in pts_tree if rnd.random() < cfg["prof"]["trees"]]
    for p, y in dedupe(pts_tree, 6):
        t = rnd.choice(["tree_small", "tree_medium", "tree_small"])
        xml.append(f'<vox pos="{p.x:.2f} 0.0 {p.y:.2f}" rot="0 {rnd.uniform(0, 360):.0f} 0" file="BUILT-IN/vox/nature/tree/{t}.vox"/>')
        stats["trees"] += 1
    for p, y in dedupe(pts_car, 6.5)[:min(cfg.get("max_cars", 20), cfg["prof"]["cars"])]:
        xml.append(f'<instance pos="{p.x:.2f} -0.1 {p.y:.2f}" rot="0 {y:.1f} 0" file="BUILT-IN/prefab/vehicle/land/{rnd.choice(cars)}.xml"/>')
        stats["cars"] += 1
    for _ in range(int(area.area / 900)):
        for _t in range(20):
            p = Point(rnd.uniform(-cfg["half"], cfg["half"]), rnd.uniform(-cfg["half"], cfg["half"]))
            if free_spot(p, 0.6) and road_poly.distance(p) < 1.6:
                obj = rnd.choice(["BUILT-IN/vox/prop/firehydrant.vox", "BUILT-IN/vox/prop/trashcan.vox"])
                xml.append(f'<vox pos="{p.x:.2f} 0.0 {p.y:.2f}" rot="0 {rnd.uniform(0, 360):.0f} 0" file="{obj}"/>')
                stats["props"] += 1
                break
    return pts_lamp


# ----------------------------------------------------------------------------------------------- main
def main(cfg_path):
    cfg = json.loads(Path(cfg_path).read_text())
    cfg["prof"] = dict(PROFILES[cfg.get("profile", "full")], **cfg.get("budget", {}))
    rnd = random.Random(cfg.get("seed", 1))
    nrnd = np.random.default_rng(cfg.get("seed", 1))
    half = cfg["half"]
    area = box(-half, -half, half, half)
    out = Path(cfg["out_dir"])
    (out / "script").mkdir(parents=True, exist_ok=True)
    bld, roads, parks = load(cfg)
    clipped = []
    for ln, r in roads:
        g = ln.intersection(area.buffer(30))
        for part in ([g] if g.geom_type == "LineString" else list(getattr(g, "geoms", []))):
            if part.geom_type == "LineString" and part.length > 2:
                clipped.append((part, r))
    roads = clipped
    # buildings whose centre is inside, clipped to the map
    picked = []
    for g, b in bld:
        if not area.buffer(-2).contains(g.centroid):
            continue
        g2 = g.intersection(area.buffer(-1))
        if g2.is_empty or g2.area < 12:
            continue
        polys = [g2] if g2.geom_type == "Polygon" else [p for p in getattr(g2, "geoms", []) if p.geom_type == "Polygon"]
        for p in polys:
            picked.append((p.buffer(0), b))
    bpolys = [p for p, _ in picked]
    stats = {k: 0 for k in ("units", "floors", "voxels", "shapes", "max_shape", "windows", "doors", "furniture",
                            "furniture_skipped", "lights", "lamps", "trees", "cars", "props")}
    road_poly, tiles, gstats = build_ground(cfg, area, roads, bpolys, parks, out / "vox", nrnd)
    roads_union = unary_union([ln for ln, _ in roads]) if roads else Polygon()
    groups = []
    for bi, (poly, b) in enumerate(picked):
        H = b.get("height") or ((b.get("num_floors") or 0) * 3.4) or 7.0
        H = max(3.5, min(cfg.get("height_cap", 32), H))
        wall = rnd.choice(WALLS)
        style = {"wall": wall, "winset": rnd.choice(WIN_SETS), "floor": rnd.choice(FLOORS), "inner": rnd.choice(INNER)}
        use = rnd.choices(["shop", "cafe", "office"], [0.55, 0.2, 0.25])[0]
        rects = decompose(poly)
        xml = []
        for ri, rect in enumerate(rects):
            others = [p for j, p in enumerate(bpolys) if j != bi] + [r2 for k, r2 in enumerate(rects) if k != ri]
            unit = {"rect": rect, "H": H, "style": style, "use": use}
            uxml = []
            build_unit(bi, unit, others, roads_union, rnd, cfg, uxml, stats)
            xml += uxml
        if xml:
            groups.append((f"b{bi}", b.get("height"), xml))
    sxml = []
    street_kit(cfg, roads, road_poly, bpolys, area, rnd, sxml, stats)
    # spawn + multiplayer markers on sidewalks
    spawn = []
    for _ in range(400):
        p = Point(rnd.uniform(-half + 8, half - 8), rnd.uniform(-half + 8, half - 8))
        if not road_poly.contains(p) and all(not bp.buffer(1.0).contains(p) for bp in bpolys):
            spawn.append(p)
        if len(spawn) >= 12:
            break
    sv = f'{2 * half + 20:.0f} {min(80, max(40, int(cfg.get("height_cap", 32) + 15)))} {2 * half + 20:.0f}'
    L = ['<scene version="2.2.0" shadowVolume="' + sv + '">',
         f'\t<environment template="sunny" skybox="day.dds" sunBrightness="6" exposure="{EXPOSURE}" brightness="1.1" ambient="1.1" fogParams="300 700 0 1"/>',
         f'\t<spawnpoint pos="{spawn[0].x:.1f} 0.3 {spawn[0].y:.1f}" rot="0 0 0"/>' if spawn else '\t<spawnpoint pos="0 0.3 0"/>',
         '\t<group name="ground">']
    for name, cx, cz, y, sc in tiles:
        scale = f' scale="{sc * 0.1:g}"' if sc != 1.0 else ""
        L.append(f'\t\t<vox pos="{cx:.2f} {y} {cz:.2f}" file="MOD/vox/{name}"{scale}/>')
    L.append('\t</group>')
    for name, h, xml in groups:
        L.append(f'\t<group name="{name}">')
        L += ["\t\t" + x for x in xml]
        L.append('\t</group>')
    L.append('\t<group name="street">')
    L += ["\t\t" + x for x in sxml]
    L.append('\t</group>')
    L.append('\t<group name="multiplayer">')
    for i, p in enumerate(spawn[1:]):
        tags = "playerspawn" if i < 8 else f"teamspawn={1 + (i % 2)}"
        L.append(f'\t\t<location tags="{tags}" pos="{p.x:.1f} 0.3 {p.y:.1f}"/>')
    L.append('\t</group>')
    b = half + 4
    L.append(f'\t<boundary>\n\t\t<vertex pos="{-b} {-b}"/>\n\t\t<vertex pos="{b} {-b}"/>\n\t\t<vertex pos="{b} {b}"/>\n\t\t<vertex pos="{-b} {b}"/>\n\t</boundary>')
    L.append('</scene>')
    (out / "main.xml").write_text(RANK.sub("", "\n".join(L)) + "\n", encoding="utf-8")
    (out / "script" / "bldg.lua").write_text((HERE / "bldg.lua").read_text(encoding="utf-8"), encoding="utf-8")
    (out / "info.txt").write_text(f"name = {cfg['title']}\nauthor = Meta\ndescription = {cfg['description']}\ntags = Map\nversion = 2\n", encoding="utf-8")
    stats.update(gstats)
    stats["profile"] = cfg.get("profile", "full")
    stats["buildings"] = len(groups)
    stats["xml_kb"] = round((out / "main.xml").stat().st_size / 1024)
    stats["ground_mb"] = round(sum(f.stat().st_size for f in (out / "vox").glob("*.vox")) / 1e6, 1)
    (out.parent / f"{out.name}.stats.json").write_text(json.dumps(stats, indent=1))
    print(json.dumps(stats))
    return picked, road_poly, groups, tiles


if __name__ == "__main__":
    main(sys.argv[1])
