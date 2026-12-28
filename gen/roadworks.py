"""Roadworks (2026-12-24): somebody is always digging up a street. An open trench in the kerb lane with the pipe showing, the earth
beside it, barriers, cones and a warning sign. The trench is a real hole in the ground (v2_ground), the rest stands round it."""
import math

import numpy as np
from shapely.geometry import LineString, Point, Polygon

from street import METAL, PLAST, PLASTER

DIRT, STONE = 25, 73
LONG, WIDE, DEEP = 3.8, 1.2, 0.5                     # metres


def _box(x, z, dx, dz, a, b):
    return Polygon([(x + dx * i * a - dz * j * b, z + dz * i * a + dx * j * b) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))])


def houses(area):
    """The footprints of all buildings, to look up (None: none known)."""
    import json
    from shapely import STRtree
    from v2_common import geojson_shape
    try:
        g = [geojson_shape(area, b["g"]) for b in json.loads((area.d / "buildings.json").read_text())]
    except (OSError, ValueError, KeyError):
        return None
    g = [q for q in g if q is not None and not q.is_empty]
    return STRtree(g) if g else None


def spots(roads, crossings, junctions, inside, start, left=False, most=2, built=None):
    """Where: straight kerb lanes 35 m and more from the start, wide enough that a car still gets past.
    [{x, z, dx, dz (unit along the street, the way that lane drives), out (unit towards the kerb), hole, zone}]"""
    found = []
    for r in roads:
        if r["cls"] not in ("primary", "secondary", "tertiary", "residential", "unclassified") or r["w"] < 6.8 or r["g"].length < 30:
            continue
        for s in np.arange(15, r["g"].length - 14, 5.0):
            a, m, b = (r["g"].interpolate(v) for v in (s - 9, s, s + 9))
            if math.dist((a.x, a.y), (b.x, b.y)) < 17.9:
                continue
            ux, uz = (b.x - a.x) / 18, (b.y - a.y) / 18
            side = -1 if left else 1
            if (len(found) + int(s)) % 2 and not r["oneway"]:
                ux, uz = -ux, -uz
            ox, oz = -uz * side, ux * side
            off = r["w"] / 2 - 1.35
            x, z = m.x + ox * off, m.y + oz * off
            zone = _box(x, z, ux, uz, 9.0, 1.6)
            if not inside.buffer(-4).contains(zone) or any(zone.distance(c) < 5 for c in crossings) or (junctions is not None and junctions.distance(zone) < 2):
                continue
            if any(o is not r and o["g"].distance(zone) < o["w"] / 2 for o in roads):
                continue
            d = math.hypot(x - start.x, z - start.y)
            if built is not None and len(built.query(zone, predicate="intersects")):          # the street runs under or through a house
                continue
            if 32 < d < 150:
                found.append((abs(d - 48), dict(x=x, z=z, dx=ux, dz=uz, ox=ox, oz=oz, hole=_box(x, z, ux, uz, LONG / 2, WIDE / 2), zone=zone)))
    out = []
    for _, f in sorted(found, key=lambda q: q[0]):
        if len(out) < most and all(math.hypot(f["x"] - o["x"], f["z"] - o["z"]) > 90 for o in out):
            out.append(f)
    return out


def _fine(a):
    return a.repeat(2, 0).repeat(2, 1).repeat(2, 2)


def cone(k):
    a = np.zeros((4, 4, 8), np.uint8)
    a[:, :, 0] = PLAST + 1
    a[1:3, 1:3, 1:7] = PLAST
    a[1:3, 1:3, 4] = PLASTER
    return k.add("cone", _fine(a), {PLAST: (226, 92, 26), PLAST + 1: (40, 40, 42), PLASTER: (236, 236, 230)})


def barrier(k, us):
    a = np.zeros((20, 6, 10), np.uint8)
    for x in (2, 16):
        a[x:x + 2, :, 0] = METAL
        a[x:x + 2, 2:4, 1:10] = METAL
    for z0 in (4, 8):
        for x in range(20):
            a[x, 3, z0:z0 + 2] = PLAST if (x // 3) % 2 else PLASTER
    return k.add("barrier_us" if us else "barrier", _fine(a), {METAL: (120, 122, 124), PLAST: (226, 100, 28) if us else (196, 40, 36), PLASTER: (236, 236, 230)})


def heap(k):
    n, m = 24, 14
    x, z = np.meshgrid(np.arange(n) - 11.5, np.arange(m) - 6.5, indexing="ij")
    rng = np.random.default_rng(5)
    h = np.clip(7.2 * (1 - (x / 12.5) ** 2 - (z / 7.5) ** 2) + rng.normal(0, 0.45, (n, m)), 0, 7).round().astype(int)
    a = np.zeros((n, m, 8), np.uint8)
    for i in range(8):
        a[:, :, i] = np.where(h > i, DIRT + rng.integers(0, 3, (n, m)), 0)
    q = rng.random((n, m, 8)) < 0.05
    a[q & (a > 0)] = STONE
    return k.add("earthheap", _fine(a), {DIRT: (104, 80, 56), DIRT + 1: (92, 70, 48), DIRT + 2: (118, 92, 64), STONE: (132, 130, 126)})


def pipe(k):
    a = np.zeros((4, int(LONG * 10) + 4, 4), np.uint8)
    a[1:3] = METAL
    a[:, :, 1:3] = METAL
    for z in (10, 28):
        a[:, z:z + 2] = METAL + 1
    return k.add("waterpipe", _fine(a), {METAL: (74, 104, 132), METAL + 1: (58, 60, 64)})


def warning(k, us):
    """Orange diamond in North America, a red-edged triangle elsewhere, on a low stand."""
    n = 18
    a = np.zeros((n, 6, 30), np.uint8)
    a[8:10, :, 0:2] = METAL
    a[8:10, 2:4, 0:12] = METAL
    u = np.arange(n) - 8.5
    for i in range(n):
        for j in range(n):
            if us:
                on, edge = abs(u[i]) + abs(u[j]) <= 9, abs(u[i]) + abs(u[j]) > 7.5
            else:
                half = (n - 1 - j) * 0.53
                on, edge = abs(u[i]) <= half and j < 16, abs(u[i]) > half - 2 or j < 2
            if on:
                a[i, 3, 11 + j] = METAL
                a[i, 4, 11 + j] = (PLAST + 1 if edge else PLAST) if us else (PLAST if edge else PLASTER)
    for i, j in ((7, 5), (8, 4), (8, 5), (9, 5), (9, 6), (10, 4), (11, 3), (12, 3), (10, 7), (9, 8)):      # somebody with a shovel
        if a[i, 4, 11 + j]:
            a[i, 4, 11 + j] = PLAST + 1
    return k.add("workssign_us" if us else "workssign", a, {METAL: (120, 122, 124), PLAST: (232, 128, 30) if us else (190, 34, 36), PLAST + 1: (28, 28, 30), PLASTER: (240, 240, 234)},
                 face=(PLAST, PLAST + 1, PLASTER))


def dress(k, places, gy_at, us):
    """[xml] of everything round the trenches."""
    xml = []
    for f in places:
        at = lambda s, o: Point(f["x"] + f["dx"] * s + f["ox"] * o, f["z"] + f["dz"] * s + f["oz"] * o)  # noqa: E731
        along = math.degrees(math.atan2(f["dx"], f["dz"]))            # yaw that turns a model's +z the way the lane drives
        def put(name, s, o, yaw=0.0, prop=True, y=None, tags=""):
            p = at(s, o)
            xml.append(k.xml(name, p.x, gy_at(p) if y is None else y, p.y, along + yaw, tags, prop))
        c = at(0, 0)
        put(pipe(k), 0, 0.1, prop=False, y=gy_at(c) - 0.02, tags="tdwater")
        put(heap(k), 3.9, -0.1, 90, prop=False)
        put(barrier(k, us), -3.0, 0, 180)
        put(barrier(k, us), 5.8, 0)
        for s in (-1.5, 0.7, 2.9):
            put(barrier(k, us), s, -1.15, 90)
        for i in range(5):
            put(cone(k), -8.4 + i * 1.25, 1.0 - i * 0.5)
        for s in (7.0, 8.2):
            put(cone(k), s, -0.6 + (s - 7.0) * 0.9)
        put(warning(k, us), -8.9, 0.6, 180)
    return xml


def line(f):
    return LineString([(f["x"] - f["dx"] * 9, f["z"] - f["dz"] * 9), (f["x"] + f["dx"] * 9, f["z"] + f["dz"] * 9)])
