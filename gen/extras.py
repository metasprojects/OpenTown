"""Street things that are in no map data but in every town: gas bottles behind the restaurants, benches and bollards on the
squares, a clock, flags at the public buildings, rental scooters. Placed only where such things stand in a real street."""
from __future__ import annotations

import math

import numpy as np
from shapely.geometry import Point

from street import METAL, PLAST, PLASTER, WOOD, shade

SHELL = 122                                               # weak metal like the game's own bottles; heavy metal (137-152) never breaks, so it never blew up (tested)


def _fine(a):
    return a.repeat(2, 0).repeat(2, 1).repeat(2, 2)


def tank(k, i, small=False):
    """A propane bottle. life.lua lets it hiss and blow up when it breaks (tag tdtank)."""
    n = 6 if small else 13
    a = np.zeros((4, 4, n), np.uint8)
    a[:, :, 0:n - 2] = SHELL
    a[[0, 0, 3, 3], [0, 3, 0, 3], :] = 0
    a[1:3, 1:3, n - 2] = SHELL + 1
    a[1, 1, n - 1] = METAL
    if not small:
        a[:, :, 8][a[:, :, 8] > 0] = PLASTER
    c = [(188, 52, 40), (206, 116, 36), (92, 124, 104)][i % 3]
    return k.add(f"tank{'_s' if small else ''}{i % 3}", _fine(a), {SHELL: c, SHELL + 1: shade(c, 0.7), METAL: (176, 178, 176), PLASTER: (226, 222, 210)})


def bench(k, i):
    a = np.zeros((16, 6, 8), np.uint8)
    a[[1, 14], 1:5, 0:4] = METAL
    a[:, 1:5, 4] = WOOD
    a[:, 3, 4] = WOOD + 1
    a[[1, 14], 0, 4:8] = METAL
    a[:, 0, 6:8] = WOOD
    w = [(128, 88, 54), (92, 104, 78), (112, 74, 50)][i % 3]
    return k.add(f"bench{i % 3}", _fine(a), {WOOD: w, WOOD + 1: shade(w, 0.85), METAL: (46, 50, 50)})


def bollard(k, i):
    a = np.zeros((2, 2, 10), np.uint8)
    a[:, :, :] = METAL
    a[:, :, 7] = PLASTER
    return k.add(f"post{i % 2}", _fine(a), {METAL: [(38, 42, 44), (74, 70, 64)][i % 2], PLASTER: (226, 224, 216)})


def scooter(k, i, lying):
    """A rental scooter, standing or thrown over."""
    a = np.zeros((4, 12, 12), np.uint8)
    a[1:3, 1:3, 0:2] = METAL
    a[1:3, 9:11, 0:2] = METAL
    a[1:3, 1:11, 2] = PLAST
    a[1:3, 9:11, 2:11] = PLAST
    a[0:4, 9, 10] = METAL
    if lying:
        a = np.swapaxes(a, 0, 2)
    c = [(68, 176, 150), (226, 122, 40), (236, 236, 230)][i % 3]
    return k.add(f"scooter{i % 3}{'_l' if lying else ''}", _fine(a), {PLAST: c, METAL: (40, 42, 44)})


def pigeon(k, i, pecks=False):
    """Stands or pecks; birds.lua lets it fly (tag tdbird=<flock>)."""
    a = np.zeros((2, 5, 4), np.uint8)
    a[:, 1:4, 1] = PLAST                                   # body
    a[:, 0, 1] = PLAST + 1                                 # tail
    a[:, 1:3, 2] = PLAST + 1                               # folded wings
    a[0, 2, 0] = a[1, 1, 0] = WOOD                         # legs
    a[:, 4, 0 if pecks else 2] = PLAST + 2                 # head
    a[:, 3, 1 if pecks else 2] = PLAST + 2
    c = [((132, 138, 148), (86, 92, 104), (70, 96, 92)), ((108, 112, 122), (72, 76, 88), (84, 78, 104)), ((214, 212, 206), (150, 150, 152), (206, 204, 198))][i % 3]
    return k.add(f"pigeon{i % 3}{'p' if pecks else ''}", _fine(a), {PLAST: c[0], PLAST + 1: c[1], PLAST + 2: c[2], WOOD: (190, 104, 84)})


def flocks(k, G, st, put, squares, lines, along, rnd, most, near):
    """How many flocks of pigeons stand on the squares and the wide pavements."""
    n, spots = 0, []
    for X, Z, edge, _ax in squares:
        j = np.nonzero(edge > 2.0)[0]
        spots += [Point(float(X[i]), float(Z[i])) for i in rnd.sample([int(q) for q in j], min(60, len(j)))]
    walk = []
    for r in lines:
        for _s, p, dx, dz in along(r, 17.0, rnd):
            side, o = rnd.choice([1, -1]), r["w"] / 2 + rnd.uniform(1.2, 2.2)
            walk.append(Point(p.x - dz * o * side, p.y + dx * o * side))
    rnd.shuffle(walk)
    got = []
    for p in spots[:80] + walk:
        if n >= most:
            break
        if not 9 < st.start.distance(p) < near or any(p.distance(q) < 28 for q in got) or not st.free(p, 0.7, 0.3, 0.2, (3, 5, 8), 0.0, 0.2):
            continue
        birds = 0
        for _ in range(26):
            q = Point(p.x + rnd.gauss(0, 0.9), p.y + rnd.gauss(0, 0.9))
            if birds < 7 and st.free(q, 0.2, 0.2, 0.1, (3, 5, 8), 0.0, 0.05) and put(pigeon(k, rnd.choice([0, 0, 1, 1, 2]), rnd.random() < 0.4), q, rnd.uniform(0, 360), 0.2, "pigeons", prop=True, tags=f"tdbird={n}"):
                birds += 1
        if birds:
            got.append(p)
            n += 1
    return n


PUBLIC = ("townhall", "courthouse", "police", "fire_station", "library", "community_centre", "embassy", "museum", "school", "university", "public_building")


def place(k, G, st, put, real, doors, squares, lines, along, busy_corner, rnd, cap, small):
    """Called by street.dress, after what the map data knows is in place."""
    import mapped_models as mm
    n = {}

    def add(name, p, yaw, r, what, most, **kw):
        if n.get(what, 0) >= most or not put(name, p, yaw, r, what, **kw):
            return False
        n[what] = n.get(what, 0) + 1
        return True

    def out_of(d, side, dist):
        t = math.radians(d[4])
        ox, oz = math.sin(t), math.cos(t)
        return Point(d[1] + oz * side + ox * dist, d[3] - ox * side + oz * dist)
    # -- the paved squares: a clock, benches that look at the middle, posts that keep the cars out
    for X, Z, edge, ax in squares[:cap(1, 3)]:
        cx, cz = float(X.mean()), float(Z.mean())
        j = [int(q) for q in np.nonzero((edge > 2.4) & (edge < 4.0))[0][::9]]
        rnd.shuffle(j)
        for i in j[:80]:
            p = Point(float(X[i]), float(Z[i]))
            if not n.get("clocks") and not real.get("clock") and st.free(p, 0.5, 1.5, 1.0, (5,), 0.0):
                add(mm.clock(k), p, math.degrees(ax), 0.5, "clocks", 1)
                continue
            yaw = round((math.degrees(math.atan2(cx - p.x, cz - p.y)) + math.degrees(ax)) / 90) * 90 - math.degrees(ax)
            if st.free(p, 0.9, 0.5, 1.0, (5,), 0.0, 0.8):
                add(bench(k, i), p, yaw, 0.9, "benches", cap(4, 12))
        road = G["road_poly"]
        for i in np.nonzero(edge < 0.75)[0][::3]:
            p = Point(float(X[i]), float(Z[i]))
            if 0.35 < road.distance(p) < 1.1 and st.free(p, 0.12, 0.4, 0.2, (3, 5, 8), 0.0, 1.5):
                add(bollard(k, 0), p, math.degrees(ax), 0.12, "bollards", cap(12, 40))
    # -- benches with their back to the wall where the pavement is wide, scooters where people get off them
    for r in lines:
        if r["w"] < 5.5:
            continue
        for s, p, dx, dz in along(r, 13.0, rnd):
            side = rnd.choice([1, -1])
            o = r["w"] / 2
            at = lambda d: Point(p.x - dz * (o + d) * side, p.y + dx * (o + d) * side)  # noqa: E731,B023
            yaw = math.degrees(math.atan2(dz * side, -dx * side))                 # looks at the street
            if rnd.random() < 0.35 * (0.4 + st.busy(p)) and st.free(at(0.75), 0.9, 2.0, -0.3, (3, 5), 3.0):
                add(bench(k, len(n)), at(0.75), yaw + 180, 0.9, "benches", cap(8, 26))
            elif busy_corner(p, 40.0) and rnd.random() < 0.25 and st.free(at(1.0), 0.6, 0.9, -0.2, (3, 5), 3.0):
                lying = rnd.random() < 0.4
                add(scooter(k, rnd.randrange(3), lying), at(1.0), yaw + rnd.choice([0, 90]) + rnd.uniform(-20, 20), 0.6, "scooters", cap(4, 14), prop=True)
    # -- gas bottles: beside the doors of places that cook, and wherever people work outside
    for d in doors:
        if d[0] in ("dining", "bar", "cafe", "kitchen_shop") and rnd.random() < (0.25 if small else 0.4):
            p = out_of(d, rnd.choice([-2.4, 2.4, 3.2, -3.2]), 0.35)
            if st.free(p, 0.24, -0.3, 0.3, (3, 5, 8, 9, 10), 0.0, 0.1):
                add(tank(k, rnd.randrange(3)), p, d[4], 0.25, "gas bottles", cap(6, 22), prop=True, tags="tdtank")
    # -- flags at the public buildings
    for q in sorted(real.get("public", []), key=lambda q: q.distance(st.start))[:cap(2, 6)]:
        d = min(doors, key=lambda d: q.distance(Point(d[1], d[3])), default=None)
        if d is None or q.distance(Point(d[1], d[3])) > 45:
            continue
        for side in (3.0, -3.0, 4.2, -4.2):
            p = out_of(d, side, 1.3)
            if st.free(p, 0.3, 0.4, 0.3, (3, 5, 8), 0.0):
                add(mm.flagpole(k, 0), p, d[4], 0.3, "flagpoles", cap(2, 10))
    return n
