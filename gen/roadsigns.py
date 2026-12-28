"""Road signs the way the place has them (2026-12-24): speed limits (from the map data where it says so, else what is usual for that kind
of street), one way and no entry where the data has a one-way street, crossings, no parking. North America has its own set."""
import math

import numpy as np
from shapely.geometry import Point

from street import METAL, PLAST, PLASTER, text_mask

RED, BLUE, YELLOW, BLACK, WHITE = PLAST, PLAST + 1, PLAST + 2, PLAST + 3, PLASTER
PAL = {METAL: (150, 153, 156), RED: (190, 34, 36), BLUE: (30, 76, 156), YELLOW: (232, 186, 36), BLACK: (28, 28, 30), WHITE: (238, 238, 234)}
AMERICA = {"residential": 25, "living_street": 20, "unclassified": 25, "tertiary": 30, "secondary": 35, "primary": 35}       # mph
WORLD = {"residential": 30, "living_street": 20, "unclassified": 50, "tertiary": 50, "secondary": 50, "primary": 50}         # km/h
BRITAIN = {"residential": 20, "living_street": 20, "unclassified": 30, "tertiary": 30, "secondary": 30, "primary": 40}


def _disc(n):
    u = np.arange(n) - (n - 1) / 2
    return np.hypot(u[:, None], u[None, :])


def _big(t):
    """Letters twice as tall as wide: readable from a car."""
    return text_mask(t).repeat(2, 1)


def _put(p, m, x, y, c):
    p[x:x + m.shape[0], y:y + m.shape[1]][m] = c


def plate(kind, value=""):
    """[x, up] picture of a sign in 5 cm cells, 0 where there is none."""
    if kind == "speed_us":
        p = np.full((12, 16), WHITE, np.uint8)
        p[1:-1, 13:14] = p[2:-2, 11:12] = BLACK
        _put(p, _big(value), (12 - len(value) * 4 + 1) // 2, 1 if len(value) > 2 else 0, BLACK)
        return p
    if kind in ("speed", "noentry", "nopark", "oneway"):
        d = _disc(14)
        p = np.where(d <= 7.0, {"speed": RED, "noentry": RED, "nopark": RED, "oneway": BLUE}[kind], 0).astype(np.uint8)
        if kind == "speed":
            p[d <= 5.4] = WHITE
            _put(p, _big(value), (14 - len(value) * 4 + 1) // 2, 2, BLACK)
        elif kind == "noentry":
            p[2:-2, 6:8] = WHITE
        elif kind == "nopark":
            p[d <= 5.4] = BLUE
            for i in range(14):
                p[i, 13 - i] = RED if p[i, 13 - i] else 0
        else:
            p[6:8, 2:9] = WHITE
            for i in range(4):
                p[3 + i:11 - i, 8 + i] = WHITE
        return p
    if kind == "oneway_us":
        p = np.full((20, 8), BLACK, np.uint8)
        p[3:13, 3:5] = WHITE
        for i in range(3):
            p[13 + i, 1 + i:7 - i] = WHITE
        return p
    if kind == "noentry_us":
        p = np.full((14, 14), WHITE, np.uint8)
        p[_disc(14) <= 6.4] = RED
        p[3:-3, 6:8] = WHITE
        return p
    if kind == "nopark_us":
        p = np.full((8, 14), WHITE, np.uint8)
        d = _disc(8)
        ring = np.zeros((8, 14), bool)
        ring[:, 6:14] = (d <= 4) & (d > 2.7)
        p[ring] = RED
        p[3:5, 8:12] = BLACK
        p[1:-1, 3:4] = p[2:-2, 1:2] = RED
        return p
    if kind == "crossing_us":
        n = 15
        u = np.abs(np.arange(n) - 7)
        p = np.where(u[:, None] + u[None, :] <= 7, YELLOW, 0).astype(np.uint8)
        _walker(p, 5, 3, BLACK)
        return p
    p = np.full((14, 14), BLUE, np.uint8)                    # crossing: a white triangle on blue
    for i in range(10):
        p[2 + i // 2:12 - i // 2, 2 + i] = WHITE
    _walker(p, 5, 2, BLACK)
    return p


def _walker(p, x, y, c):
    for i, j in ((2, 8), (2, 7), (1, 6), (2, 6), (3, 6), (2, 5), (2, 4), (1, 3), (3, 3), (0, 2), (4, 2)):
        if p[x + i, y + j]:
            p[x + i, y + j] = c


def sign(k, kind, value="", high=2.1):
    q = plate(kind, value)
    w, h = q.shape
    w += w % 2
    y0 = int(high / 0.05)
    a = np.zeros((w, 4, y0 + h + h % 2), np.uint8)
    a[w // 2 - 1:w // 2 + 1, 0:2, :y0 + h - 2] = METAL
    a[:q.shape[0], 2, y0:y0 + h] = np.where(q > 0, METAL, 0)
    a[:q.shape[0], 3, y0:y0 + h] = q
    used = set(np.unique(a).tolist())
    main = METAL
    return k.add(f"roadsign_{kind}{value}", a, {c: v for c, v in sorted(PAL.items()) if c in used}, face=tuple(c for c in used if c not in (0, main)))


def limit(r, america, britain):
    v = r.get("speed")
    if v:
        return v
    return (AMERICA if america else BRITAIN if britain else WORLD).get(r["cls"])


def dress(k, roads, crossings, signals, st, gy_at, start, near, america, britain, left, rnd, light):
    """[xml], how many. st: the free places along the street (street.Street)."""
    xml, n = [], 0
    most = 40 if light else 110
    us = america

    def stand(p, kind, value, yaw, gap=0.45):
        nonlocal n
        if n >= most or start.distance(p) > near or not st.free(p, 0.2, 0.3, 0.3, corner=0.0, gap=gap):
            return False
        st.take(p, 0.2)
        xml.append(k.xml(sign(k, kind, value), p.x, gy_at(p), p.y, yaw))
        n += 1
        return True

    def beside(r, s, ahead, off):
        """The kerb on the driver's side at s metres, for traffic going along the line (ahead=1) or against it; and the yaw that faces it."""
        g = r["g"]
        a, b = g.interpolate(max(0, s - 0.5)), g.interpolate(min(g.length, s + 0.5))
        d = math.hypot(b.x - a.x, b.y - a.y) or 1.0
        ux, uz = (b.x - a.x) / d * ahead, (b.y - a.y) / d * ahead
        side = -1 if left else 1
        m = g.interpolate(s)
        return Point(m.x - uz * off * side, m.y + ux * off * side), math.degrees(math.atan2(-ux, -uz))
    walks = [r for r in roads if r["cls"] in ("primary", "secondary", "tertiary", "residential", "unclassified", "living_street") and r["g"].length > 18]
    for r in sorted(walks, key=lambda r: r["g"].distance(start)):
        L, off = r["g"].length, r["w"] / 2 + 0.55
        ways = (1,) if r["oneway"] else (1, -1)
        for way in ways:
            s0 = 9.0 if way == 1 else L - 9.0
            v = limit(r, america, britain)
            if v and L > 45:
                for e in (0, 2.5, 5, 9):
                    p, yaw = beside(r, s0 + e * way, way, off)
                    if stand(p, "speed_us" if us else "speed", str(v), yaw):
                        break
        if r["oneway"]:
            for e in (3.0, 5.0, 7.0):
                p, yaw = beside(r, e, 1, off)
                if us:                                       # the arrow stands along the street, seen from the side street
                    yaw += 90
                if stand(p, "oneway_us" if us else "oneway", "", yaw):
                    break
            for e in (3.0, 5.0, 7.0):                       # who comes from the wrong end
                p, yaw = beside(r, L - e, -1, off)
                if stand(p, "noentry_us" if us else "noentry", "", yaw):
                    break
        s = rnd.uniform(18, 40)
        while s < L - 12:
            way = rnd.choice([1, -1])
            p, yaw = beside(r, s, way, off)
            stand(p, "nopark_us" if us else "nopark", "", yaw + (rnd.choice([-35, 35]) if us else 0))
            s += rnd.uniform(38, 70)
    for c in sorted(crossings, key=start.distance):
        if any(c.distance(q) < 22 for q in signals):
            continue
        r = min(walks, key=lambda r: r["g"].distance(c), default=None)
        if r is None or r["g"].distance(c) > 3:
            continue
        s = r["g"].project(c)
        for way in ((1,) if r["oneway"] else (1, -1)):
            p, yaw = beside(r, s - 2.4 * way, way, r["w"] / 2 + 0.55)
            stand(p, "crossing_us" if us else "crossing", "", yaw)
    return xml, n
