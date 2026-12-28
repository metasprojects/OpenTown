"""Rooms: how a floor is divided, what each room is, and how it is furnished. Each kind of room is a small set of groups that belong together (a sofa facing a television, chairs at
a table, a desk with its chair and screen, a row of kitchen units), placed with their backs to a wall, clear of doorways
and stairs, and with nothing tall in front of a window. Before 12-23 furniture was dropped at random spots.

    plan(kind, room, ways, wins, rnd, lod, holes) -> [Item(path, obj, x, y, z, rot, prop)]     building voxels, y above the floor

Sizes and fronts come from data/kit_front.json (kit_front.py measures them on the models themselves).
prop=True: a loose thing that can be knocked over or carried (the game's own prefabs mark those prop="true")."""
import json
import random
from collections import namedtuple
from pathlib import Path

import numpy as np

_KFF = Path(__file__).resolve().parents[1] / "data" / "kit_front.json"             # measured on the player's own copy (kit_scan.py)
KF = json.loads((_KFF if _KFF.exists() else Path(__file__).with_name("kit_front.json")).read_text(encoding="utf-8"))
KF["MOD/vox/jukebox.vox"] = {"": [-4, 5, -3, 3, 15, "n", 0]}      # ours (gen/life.py): it plays when you use it
F = "BUILT-IN/vox/furniture/"
P = "BUILT-IN/vox/prop/"
Item = namedtuple("Item", "path obj x y z rot prop")
N, W, S, E = 0, 1, 2, 3                              # walls: z0, x0, z1, x1. A turn of +90 brings a back from n to w to s to e
BACK = {"n": N, "w": W, "s": S, "e": E}
LOOSE = ("chair", "stool", "armchair", "plant", "lamp", "monitor", "keyboard", "computer", "tv", "cash_register", "crate", "box", "table_2",
         "small_table", "sofatable", "table_glass", "beside", "round_table", "microwave", "printer", "phone", "espresso", "beer_", "bottle",
         "leaf", "round_", "tiny", "vase", "couch_pink_single", "cafetable")


def _ref(short, obj):
    path = (P if short.startswith(("tv_", "crate", "potted", "plant", "rug")) else F) + short + ".vox"
    return path, obj


def _box(ref, rot):
    """x0, x1, z0, z1, height of a model turned by rot, around its origin."""
    x0, x1, z0, z1, h = KF[ref[0]][ref[1]][:5]
    k = (rot // 90) % 4
    for _ in range(k):                               # +90: (x, z) -> (z, -x)
        x0, x1, z0, z1 = z0, z1, -x1, -x0
    return x0, x1, z0, z1, h


def _turn(ref, wall):
    """Rotation that puts the back of the model against a wall."""
    return 90 * ((wall - BACK[KF[ref[0]][ref[1]][5]]) % 4)


class Room:
    def __init__(self, room, keep, wins, rnd, lod):
        self.x0, self.z0, self.x1, self.z1 = room
        self.w, self.d = self.x1 - self.x0, self.z1 - self.z0
        self.keep, self.wins, self.rnd, self.lod = list(keep), list(wins), rnd, lod
        self.taken, self.out = [], []
        self.ways, self.holes, self.open = [], [], set()   # open: sides of a zone in a big room that are not walls

    # ---- basics
    def free(self, r, gap=1):
        if r[0] < self.x0 or r[1] < self.z0 or r[2] > self.x1 or r[3] > self.z1:
            return False
        for t in self.keep:
            if r[0] < t[2] and t[0] < r[2] and r[1] < t[3] and t[1] < r[3]:
                return False
        for t in self.taken:
            if r[0] < t[2] + gap and t[0] < r[2] + gap and r[1] < t[3] + gap and t[1] < r[3] + gap:
                return False
        return True

    def windowed(self, wall, a0, a1, h, y=0):
        """Would a thing this tall stand in front of a window of that wall?"""
        return any(k == wall and a0 < b1 and b0 < a1 and y + h > sill + 1 for k, b0, b1, sill in self.wins)

    def add(self, ref, x, z, rot, y=0, prop=None, solid=True):
        b = _box(ref, rot)
        r = (x + b[0], z + b[2], x + b[1], z + b[3])
        if solid:
            self.taken.append(r)
        if prop is None:
            prop = any(t in ref[1] for t in LOOSE) and "long" not in ref[1] or "crate" in ref[0]
        self.out.append(Item(ref[0], ref[1], x, y, z, rot % 360, bool(prop)))
        return r

    def at(self, ref, x, z, rot, y=0, prop=None, gap=0):
        """Put it there if there is room, else not at all."""
        b = _box(ref, rot)
        r = (x + b[0], z + b[2], x + b[1], z + b[3])
        return self.add(ref, x, z, rot, y, prop) if self.free(r, gap) else None

    def spot(self, ref, wall, a, off=0):
        """Origin and turn of a model with its back on a wall, its middle at a (along the wall), off cells from the wall."""
        rot = _turn(ref, wall)
        b = _box(ref, rot)
        if wall in (N, S):
            x = int(round(a - (b[0] + b[1]) / 2))
            z = self.z0 + off - b[2] if wall == N else self.z1 - off - b[3]
        else:
            z = int(round(a - (b[2] + b[3]) / 2))
            x = self.x0 + off - b[0] if wall == W else self.x1 - off - b[1]
        return x, z, rot, b

    def span(self, wall):
        return (self.x0, self.x1) if wall in (N, S) else (self.z0, self.z1)

    def wall(self, ref, walls=None, where="any", y=0, off=0, prop=None, solid=True, gap=1):
        """Back against one of these walls. where: mid, corner or any. Returns (wall, middle, rect) or None."""
        walls = list(walls) if walls is not None else self.rnd.sample([N, W, S, E], 4)
        for wl in walls:
            if wl in self.open:
                continue
            s0, s1 = self.span(wl)
            _, _, _, b = self.spot(ref, wl, 0)
            half = ((b[1] - b[0]) if wl in (N, S) else (b[3] - b[2])) / 2
            lo, hi = s0 + half, s1 - half
            if hi < lo:
                continue
            mid = (lo + hi) / 2
            steps = [lo + 2 * i for i in range(int((hi - lo) // 2) + 1)] + [hi]
            if where == "mid":
                steps.sort(key=lambda a: abs(a - mid))
            elif where == "corner":
                steps.sort(key=lambda a: -abs(a - mid))
                if self.rnd.random() < 0.5:
                    steps = sorted(steps, key=lambda a: a)
            else:
                self.rnd.shuffle(steps)
            for a in steps:
                x, z, rot, b = self.spot(ref, wl, a, off)
                r = (x + b[0], z + b[2], x + b[1], z + b[3])
                if self.windowed(wl, a - half, a + half, b[4], y):
                    continue
                if (not solid and r[0] >= self.x0 and r[1] >= self.z0 and r[2] <= self.x1 and r[3] <= self.z1
                        and not any(r[0] < t[2] and t[0] < r[2] and r[1] < t[3] and t[1] < r[3] for t in self.keep)) or (solid and self.free(r, gap)):
                    self.add(ref, x, z, rot, y, prop, solid)
                    return wl, a, r
        return None

    def front(self, wall, a, rect, dist):
        """The point dist cells in front of a rect that stands with its back to a wall."""
        if wall == N:
            return a, rect[3] + dist
        if wall == S:
            return a, rect[1] - dist
        if wall == W:
            return rect[2] + dist, a
        return rect[0] - dist, a

    def table_with_chairs(self, table, chair, x, z, rot, n=4, y=0, check=True):
        """A table and chairs around it, their backs turned away from it. Placed whole or not at all."""
        b = _box(table, rot)
        hx, hz = (b[1] - b[0]) / 2, (b[3] - b[2]) / 2
        cx, cz = x + (b[0] + b[1]) / 2, z + (b[2] + b[3]) / 2
        cb = _box(chair, 0)
        cd = max(cb[1] - cb[0], cb[3] - cb[2])
        r = (cx - hx - cd, cz - hz - cd, cx + hx + cd, cz + hz + cd)
        if check and not self.free(r, 2):
            return False
        self.add(table, x, z, rot, y)
        longx = hx >= hz
        seats = []
        L = hx if longx else hz
        off = [0] if L < 7 else [-L / 2, L / 2]
        for sgn in (-1, 1):
            for o in off:
                seats.append((cx + o, cz + sgn * (hz + cd / 2 - 1), N if sgn < 0 else S) if longx else (cx + sgn * (hx + cd / 2 - 1), cz + o, W if sgn < 0 else E))
        if len(seats) < n:
            seats += [(cx - hx - cd / 2 + 1, cz, W), (cx + hx + cd / 2 - 1, cz, E)] if longx else [(cx, cz - hz - cd / 2 + 1, N), (cx, cz + hz + cd / 2 - 1, S)]
        for sx, sz, bk in seats[:n]:
            rt = _turn(chair, bk)
            q = _box(chair, rt)
            self.add(chair, int(round(sx - (q[0] + q[1]) / 2)), int(round(sz - (q[2] + q[3]) / 2)), rt, y, True, solid=False)
        self.taken.append((r[0] + 2, r[1] + 2, r[2] - 2, r[3] - 2))
        return True

    def grid(self, sx, sz, margin=6):
        """Middle points of a grid of cells of about this size inside the room."""
        nx, nz = max(1, int((self.w - 2 * margin) // sx)), max(1, int((self.d - 2 * margin) // sz))
        ox, oz = self.x0 + (self.w - nx * sx) / 2 + sx / 2, self.z0 + (self.d - nz * sz) / 2 + sz / 2
        return [(int(ox + i * sx), int(oz + j * sz)) for j in range(nz) for i in range(nx)]

    def fill(self, put, cells, n):
        """Call put(x, z) on these cells, then on any free spot, until n things stand."""
        done = 0
        spots = self.grid(7, 7, 4)
        self.rnd.shuffle(spots)
        for x, z in list(cells) + spots:
            if done >= n:
                break
            done += bool(put(x, z))
        return done

    def corner(self, ref, **kw):
        return self.wall(ref, where="corner", **kw)

    def plants(self, n=1):
        for _ in range(n):
            self.corner(_ref("potted_plants_set", self.rnd.choice(["small_white", "small_black", "long_round_white", "long_round_black", "big_leaf_white", "big_leaf_black"])))

    def art(self, n=1):
        for _ in range(n):
            self.wall(_ref("livingroom/livingroom_cosy_set", "painting_1"), y=14, solid=False, where="mid", prop=True)


# ---- the kinds of room
def living(R):
    r = R.rnd
    big = min(R.w, R.d) >= 48
    st = r.choice(["modern", "modern", "old", "lounge"])
    m, o, l_ = "livingroom/livingroom_modern_set", "livingroom/livingroom_oldie_set", "livingroom/livingroom_lounge_dark"
    sofa, arm, tab = {"modern": (_ref(m, "couch_2"), _ref(m, "armchair"), _ref(m, "table_2")),
                      "old": (_ref(o, "couch"), _ref(o, "armchair"), _ref(o, "table_2")),
                      "lounge": (_ref(l_, "couch_pink_three"), _ref(l_, "couch_pink_single"), _ref(l_, "table_glass"))}[st]
    # the television wall first, the sofa opposite, looking at it
    walls = r.sample([N, W, S, E], 4)
    walls.sort(key=lambda w: sum(1 for k in R.wins if k[0] == w))
    tv = None
    for w in walls:
        if st == "old" and r.random() < 0.6:
            tv = R.wall(_ref(o, "fireplace"), [w], "mid", prop=False)
        else:
            tv = R.wall(_ref(m, "shelf_1"), [w], "mid", prop=False)
            if tv:
                x, z = (tv[2][0] + tv[2][2]) / 2, (tv[2][1] + tv[2][3]) / 2
                t = _ref("tv_flatscreen", "black_large")
                rt = _turn(t, w)
                b = _box(t, rt)
                R.add(t, int(round(x - (b[0] + b[1]) / 2)), int(round(z - (b[2] + b[3]) / 2)), rt, 6, True, solid=False)
        if tv:
            break
    seat = None
    if tv:
        w, a, rect = tv
        opp = (w + 2) % 4
        depth = R.d if w in (N, S) else R.w
        far = max(0, depth - 50)                                   # a big room: the sofa stands free, 3 m from the screen
        for off in (far, 0):
            x, z, rot, b = R.spot(sofa, opp, a, off)
            for da in (0, -6, 6, -12, 12):
                xx, zz = (x + da, z) if opp in (N, S) else (x, z + da)
                if R.free((xx + b[0], zz + b[2], xx + b[1], zz + b[3])):
                    seat = (opp, a + da, R.add(sofa, xx, zz, rot, 0, False))
                    break
            if seat:
                break
    if not seat:
        seat = R.wall(sofa, where="mid", prop=False)
    if seat:
        w, a, rect = seat
        tb = _box(tab, 0)
        rot = 0 if w in (N, S) else 90
        q = _box(tab, rot)
        dep = (q[3] - q[2] if w in (N, S) else q[1] - q[0]) / 2
        px, pz = R.front(w, a, rect, 4 + dep)
        rug = _ref("rug_basic_light" if st != "old" else "rug_fancy_brown_light", "38x24_rectangle")
        rq = _box(rug, rot)
        rx, rz = R.front(w, a, rect, (rq[3] - rq[2] if w in (N, S) else rq[1] - rq[0]) / 2 + 1)
        rr = (rx + rq[0], rz + rq[2], rx + rq[1], rz + rq[3])
        on = 0
        if R.lod < 2 and rr[0] >= R.x0 and rr[1] >= R.z0 and rr[2] <= R.x1 and rr[3] <= R.z1 and not any(
                rr[0] < t[2] and t[0] < rr[2] and rr[1] < t[3] and t[1] < rr[3] for t in R.taken + R.holes):
            R.add(rug, int(rx), int(rz), rot, 0, False, solid=False)
            on = 1
        R.at(tab, int(px), int(pz), rot, on)
        for sg in ((-1, 1) if big else (r.choice((-1, 1)),)):              # armchairs at the ends of the table
            L = (tb[1] - tb[0]) / 2 + 9
            if w in (N, S):
                R.at(arm, int(px + sg * L), int(pz), _turn(arm, W if sg < 0 else E), on, True)
            else:
                R.at(arm, int(px), int(pz + sg * L), _turn(arm, N if sg < 0 else S), on, True)
    R.wall(r.choice([_ref(l_, "shelving"), _ref("office/office_1_set", "shelf_1"), _ref("diningroom/diningroom_light_set", "large_display_unit")]), prop=False)
    if R.lod < 2:
        R.corner(_ref(m, "lamp_2_lit"), prop=True)
        R.plants(2 if big else 1)
        R.art(2)
    if min(R.w, R.d) >= 60:                                               # room for a dining corner
        for x, z in r.sample(R.grid(34, 30), len(R.grid(34, 30))):
            if R.table_with_chairs(_ref("diningroom/diningroom_light_set", "large_table"), _ref("diningroom/diningroom_light_set", "chair_1"), x, z, 0, 4):
                break


def bedroom(R):
    r = R.rnd
    s = r.choice(["bedroom/bedroom_light_set", "bedroom/bedroom_modern_light_set", "bedroom/bedroom_hotel"])
    bed = _ref(s, "bed" if "hotel" not in s else "bed_double")
    if min(R.w, R.d) < 34:
        bed = _ref("bedroom/bedroom_hotel", "bed_sinlge")
    walls = sorted(r.sample([N, W, S, E], 4), key=lambda w: sum(1 for k in R.wins if k[0] == w))
    keep, R.wins = R.wins, []                                             # a headboard may stand under a window
    got = R.wall(bed, walls, "mid", prop=False)
    R.wins = keep
    if got:
        w, a, rect = got
        t = _ref(s, "beside_table")
        half = ((rect[2] - rect[0]) if w in (N, S) else (rect[3] - rect[1])) / 2
        for sg in (-1, 1):
            x, z, rot, b = R.spot(t, w, a + sg * (half + 5))
            if R.at(t, x, z, rot) and (sg < 0 or R.lod < 1):
                R.add(_ref("bedroom/bedroom_oldie_set", "lamp_lit"), x, z, rot, b[4], True, solid=False)
    R.wall(_ref(s, "wardrobe"), where="corner", prop=False)
    dr = R.wall(_ref("bedroom/bedroom_light_set" if "hotel" in s else s, "drawer_1"), prop=False)
    if dr and R.lod < 2:
        x, z = int((dr[2][0] + dr[2][2]) / 2), int((dr[2][1] + dr[2][3]) / 2)
        t = _ref("tv_flatscreen", "black_medium")
        R.add(t, x, z, _turn(t, dr[0]), KF[F + ("bedroom/bedroom_light_set" if "hotel" in s else s) + ".vox"]["drawer_1"][4], True, solid=False)
    if R.lod < 2:
        d = R.wall(_ref(s, "dressing_table"), prop=False) if min(R.w, R.d) > 38 else None
        if d:
            x, z = R.front(d[0], d[1], d[2], 4)
            R.at(_ref(s, "bedroom_stool"), int(x), int(z), _turn(_ref(s, "bedroom_stool"), (d[0] + 2) % 4), 0, True)
        R.plants(1)
        R.art(1)


def kitchen(R):
    r = R.rnd
    c = "kitchen/kitchen_counter_wood_" + r.choice(["light", "white", "dark"])
    base, door = _ref(c, "counter"), _ref(c, "door")
    walls = sorted(r.sample([N, W, S, E], 4), key=lambda w: -min(90, R.span(w)[1] - R.span(w)[0]))
    best = None
    for w in walls:                                                        # the longest free stretch of wall
        if w in R.open:
            continue
        s0, s1 = R.span(w)
        run, start = 0, s0
        for a in range(int(s0), int(s1) + 1):
            p = {N: (a, R.z0, a + 1, R.z0 + 14), S: (a, R.z1 - 14, a + 1, R.z1), W: (R.x0, a, R.x0 + 14, a + 1), E: (R.x1 - 14, a, R.x1, a + 1)}[w]
            if a < s1 and R.free(p, 0):
                run += 1
            else:
                if best is None or run > best[1] + 6:
                    best = (w, run, start)
                run, start = 0, a + 1
    if best and best[1] >= 40:
        w, run, start = best
        n = min(7, run // 10)
        row = ["fridge", "c", "sink", "c", "stove", "c", "c"][:n] if n >= 5 else ["fridge", "sink", "c", "stove"][:n]
        a = start + (run - 10 * len(row)) / 2 + 5
        for i, k in enumerate(row):
            m = a + 10 * i
            if k == "fridge":
                ref = _ref("kitchen/kitchen3_set", "fridge")
                x, z, rot, b = R.spot(ref, w, m)
                if R.windowed(w, m - 5, m + 5, b[4]):
                    ref, k = base, "c"
            if k in ("fridge", "stove"):
                ref = _ref("kitchen/kitchen3_set", k)
                x, z, rot, b = R.spot(ref, w, m)
                R.add(ref, x, z, rot, 0, False)
                continue
            x, z, rot, b = R.spot(base, w, m)
            if k == "sink":
                R.add(base, x, z, rot, 0, False)
                R.add(_ref("kitchen/sink", "counter"), x, z, rot, 0, False, solid=False)
            else:
                R.add(base, x, z, rot, 0, False)
                if R.lod < 1 and i == len(row) - 1:
                    mw = _ref("kitchen/kitchen2_set", "microwave")
                    R.add(mw, x, z, _turn(mw, w), 10, True, solid=False)
            if R.lod < 2:
                R.add(door, x, z, rot, 0, False, solid=False)
            sh = _ref(c.replace("counter_wood", "counter_shelf_wood"), "shelf")
            if R.lod < 2 and k != "sink" and not R.windowed(w, m - 5, m + 5, 10, 14):
                x, z, rot, b = R.spot(sh, w, m)
                R.add(sh, x, z, rot, 15, False, solid=False)
    st = "diningroom/diningroom_light_set" if "dark" not in c else "diningroom/diningroom_dark_set"
    opts = [(_ref(st, "large_table"), 4), (_ref(st, "round_table"), 4), (_ref(st, "small_table"), 2)]
    done = False
    for tab, n in opts:
        cells = sorted(R.grid(8, 8), key=lambda p: abs(p[0] - (R.x0 + R.x1) / 2) + abs(p[1] - (R.z0 + R.z1) / 2))
        for x, z in cells:
            for rot in (0, 90):
                if R.table_with_chairs(tab, _ref(st, "chair_1"), x, z, rot, n):
                    done = True
                    break
            if done:
                break
        if done:
            break
    if R.lod < 2:
        R.wall(_ref(st, "large_display_unit"), prop=False)
        R.plants(1)


def bath(R):
    r = R.rnd
    b = "bathroom/bathroom_simple_set"
    if max(R.w, R.d) > 26 and r.random() < 0.6:
        R.wall(_ref("bathroom/bathroom_light_set", "bathtub"), where="corner", prop=False)
    else:
        R.corner(_ref(b, "shower"), prop=False)
    k = R.wall(_ref(b, "sink"), where="mid", prop=False)
    if k and not R.windowed(k[0], k[1] - 5, k[1] + 5, 12, 15):
        m = _ref(b, "mirror")
        x, z, rot, _ = R.spot(m, k[0], k[1])
        R.add(m, x, z, rot, 16, False, solid=False)
    R.wall(_ref(b, "toilet"), prop=False)
    if R.lod < 2:
        R.plants(1)


def _desk(R, desk, x, z, rot_wall, chair, screen=True):
    """A desk whose back is turned to rot_wall, with a screen, a keyboard and a chair in front."""
    rot = _turn(desk, rot_wall)
    b = _box(desk, rot)
    fx, fz = {N: (0, 1), S: (0, -1), W: (1, 0), E: (-1, 0)}[rot_wall]
    cb = _box(chair, 0)
    cd = max(cb[1] - cb[0], cb[3] - cb[2])
    ext = (x + b[0] - (fx < 0) * (cd + 1), z + b[2] - (fz < 0) * (cd + 1), x + b[1] + (fx > 0) * (cd + 1), z + b[3] + (fz > 0) * (cd + 1))
    if not R.free(ext, 1):
        return False
    R.add(desk, x, z, rot, 0, False)
    mx, mz = x + (b[0] + b[1]) / 2, z + (b[2] + b[3]) / 2
    half = (b[3] - b[2]) / 2 if fz else (b[1] - b[0]) / 2
    if screen:
        o = "office/office_1_set"
        m, k = _ref(o, "monitor_1"), _ref(o, "keyboard_mouse1")
        side = R.rnd.choice((-3, 0, 3))
        for ref, d in ((m, -half + 2), (k, half - 3))[:2 if R.lod < 1 else 1]:
            rt = _turn(ref, rot_wall)
            q = _box(ref, rt)
            R.add(ref, int(round(mx + fx * d + (side if fz else 0) - (q[0] + q[1]) / 2)), int(round(mz + fz * d + (side if fx else 0) - (q[2] + q[3]) / 2)), rt, b[4], True, solid=False)
    rt = _turn(chair, (rot_wall + 2) % 4)
    q = _box(chair, rt)
    R.add(chair, int(round(mx + fx * (half + cd / 2) - (q[0] + q[1]) / 2)), int(round(mz + fz * (half + cd / 2) - (q[2] + q[3]) / 2)), rt, 0, True, solid=False)
    R.taken.append(ext)
    return True


def office(R, kind=None):
    r = R.rnd
    o, m = "office/office_1_set", "office/office_murky_set"
    chair = r.choice([_ref("office/office_warnout", "officechair_blue"), _ref("office/office_warnout", "officechair_black"), _ref(o, "chair_1")])
    small = min(R.w, R.d) < 46
    kind = kind or ("team" if not small else r.choices(["team", "boss"], [4, 1])[0])
    cx, cz = (R.x0 + R.x1) // 2, (R.z0 + R.z1) // 2
    if kind == "meeting":
        big = _ref("office/office_2_set", "big_table")
        if not R.table_with_chairs(big, chair, cx, cz, 0, 6):
            kind = "team"
        else:
            R.wall(_ref("office/office_supplies_set", "whiteboard"), y=9, where="mid", solid=False, prop=False)
            m2 = R.w * R.d / 100.0                                         # one table alone in a hall looks abandoned
            left = int(m2 // 45)
            for x, z in sorted(R.grid(44, 40, 14), key=lambda q: abs(q[0] - cx) + abs(q[1] - cz)):
                if left <= 0:
                    break
                left -= bool(R.table_with_chairs(big, chair, x, z, 0, 6))
            if m2 > 32:
                lounge(R, 1 + (m2 > 70))
                R.wall(_ref(m, "bookshelf"), prop=False)
                R.art(2)
    if kind == "boss":
        w = r.choice([N, W, S, E])
        ok = False
        for wl in (w, (w + 1) % 4, (w + 2) % 4, (w + 3) % 4):
            fx, fz = {N: (0, 1), S: (0, -1), W: (1, 0), E: (-1, 0)}[wl]
            bx, bz = {N: (cx, R.z0 + 21), S: (cx, R.z1 - 21), W: (R.x0 + 21, cz), E: (R.x1 - 21, cz)}[wl]
            # the boss sits behind the desk with the wall at his back
            if _desk(R, _ref(m, "desk_boss"), bx, bz, (wl + 2) % 4, _ref(m, "chair_boss"), screen=False):
                for sg in (-6, 6):
                    ch = _ref(m, "chair")
                    x, z = bx + fx * 13 + (sg if fz else 0), bz + fz * 13 + (sg if fx else 0)
                    R.at(ch, int(x), int(z), _turn(ch, (wl + 2) % 4), 0, True)
                ok = True
                break
        if not ok:
            kind = "team"
        big_ = R.w * R.d                                                   # in cells of 10 cm: 3000 is 30 m2
        for _ in range(2 + (big_ > 3000) + (big_ > 5000)):
            R.wall(_ref(m, "bookshelf"), prop=False)
        if ok and big_ > 3000:                                             # a big corner office has a place to sit and one to meet
            lounge(R, 2 if big_ > 7000 else 1)
            if big_ > 4500:
                for x, z in sorted(R.grid(34, 34, 10), key=lambda q: abs(q[0] - cx) + abs(q[1] - cz)):
                    if R.table_with_chairs(_ref("office/office_2_set", "big_table"), chair, x, z, 0, 6):
                        break
            R.plants(2)
            R.art(3)
    if kind == "team":
        desk = _ref(o, r.choice(["table_1", "table_2"]))
        n = 0
        if min(R.w, R.d) >= 60:                                            # islands of four, face to face
            for x, z in R.grid(48, 44):
                for dx in (-10, 10):
                    n += _desk(R, desk, x + dx, z - 5, S, chair) + _desk(R, desk, x + dx, z + 4, N, chair)
        top = 3 if R.lod else 5
        if n < 2:
            for wl in r.sample([N, W, S, E], 4):
                if wl in R.open:
                    continue
                s0, s1 = R.span(wl)
                k = int((s1 - s0 - 6) // 22)
                for i in range(k):
                    if n >= top:
                        break
                    a = s0 + (s1 - s0 - k * 22) / 2 + 11 + 22 * i
                    x, z, rot, b = R.spot(desk, wl, a, 1)
                    n += _desk(R, desk, x, z, wl, chair)
    R.wall(_ref(o, "shelf_1"), prop=False)
    if R.lod < 2:
        R.wall(_ref(o, "shelf_1"), prop=False)
        d = R.wall(_ref("bedroom/bedroom_modern_light_set", "drawer_1"), prop=False)
        if d:
            p = _ref("office/office_2_set", "printer")
            R.add(p, int((d[2][0] + d[2][2]) / 2), int((d[2][1] + d[2][3]) / 2), _turn(p, d[0]), 8, True, solid=False)
        R.plants(2)
        if kind != "meeting":
            R.wall(_ref("office/office_supplies_set", "whiteboard"), y=10, solid=False, prop=False)


def _counter_desk(R, extra):
    """A counter with its shop side to the room and somebody's place behind it."""
    d = _ref("other/reception_murky_set", "frontdesk")
    for w in R.rnd.sample([N, W, S, E], 4):
        # its panel side is the model's front: the back (staff side) looks at the wall, a metre away
        for a in (sum(R.span(w)) / 2, R.span(w)[0] + 16, R.span(w)[1] - 16):
            x, z, rot, b = R.spot(d, w, a, 11)
            r_ = (x + b[0], z + b[2], x + b[1], z + b[3])
            if R.free(r_, 2):
                R.add(d, x, z, rot, 0, False)
                R.taken.append({N: (r_[0], R.z0, r_[2], r_[3]), S: (r_[0], r_[1], r_[2], R.z1), W: (R.x0, r_[1], r_[2], r_[3]), E: (r_[0], r_[1], R.x1, r_[3])}[w])
                for i, ref in enumerate(extra):
                    o = (i - (len(extra) - 1) / 2) * 11
                    rt = _turn(ref, w)
                    q = _box(ref, rt)
                    mx, mz = (r_[0] + r_[2]) / 2, (r_[1] + r_[3]) / 2
                    R.add(ref, int(round(mx + (o if w in (N, S) else 0) - (q[0] + q[1]) / 2)), int(round(mz + (o if w in (W, E) else 0) - (q[2] + q[3]) / 2)), rt, b[4], True, solid=False)
                return w, a, r_
    return None


def shop(R):
    r = R.rnd
    s = "store/convenience-store_small"
    _counter_desk(R, [_ref(s, "cash_register"), _ref(s, "slushie_machine")] if min(R.w, R.d) > 50 else [_ref(s, "cash_register")])
    # stocked double shelves in rows with aisles between them
    dbl = [_ref(s, "shelf_double_bread"), _ref(s, "shelf_double_candy")]
    along = R.d >= R.w                                                     # rows run along the longer side
    R.fill(lambda x, z: R.at(r.choice(dbl), x, z, 0 if along else 90, 0, False, gap=0 if min(R.w, R.d) > 60 else 9),
           R.grid(*((27, 25) if along else (25, 27)), margin=13), max(1, int(R.w * R.d / 1100)))
    for _ in range(7 if R.lod < 1 else 3):
        R.wall(_ref(s, r.choice(["shelf_bread", "shelf_bluepop", "freezer_shelf_full", "shelf_pizza", "freezer_shelf_bluepop"])), prop=False, gap=0)
    R.wall(_ref(s, "freezer"), prop=False)
    d = R.wall(_ref(s, "soda_machine"), prop=False)
    R.plants(1)


def _small_tables(R, n):
    """The game's own little cafe tables (0.8 m) with stools, then one alone at a wall: for rooms no table for four fits in."""
    c = "store/cafe_interior"
    done = R.fill(lambda x, z: R.table_with_chairs(_ref(c, "cafetable"), _ref(c, "cafestool"), x, z, 0, 2), R.grid(21, 21, 2), n)
    if not done:
        got = R.wall(_ref(c, "cafetablelong"), prop=False) or R.wall(_ref(c, "cafetable"), prop=False)
        if got:                                                            # stools along it
            w, a, rect = got
            for o in ((-8, 0, 8) if max(rect[2] - rect[0], rect[3] - rect[1]) > 16 else (0,)):
                x, z = R.front(w, a + o, rect, 3)
                R.at(_ref(c, "cafestool"), int(x), int(z), _turn(_ref(c, "cafestool"), w), 0, True)
            done += 1
    return done


def cafe(R):
    r = R.rnd
    c = "store/cafe_interior"
    if max(R.w, R.d) >= 78 and min(R.w, R.d) >= 58:                       # 6.6 m long, 2.5 m from the wall: tables need the rest
        R.wall(_ref("store/cafe_counter", "frame"), where="mid", off=10, prop=False)
    else:
        if min(R.w, R.d) >= 45:
            _counter_desk(R, [_ref(c, "espressomachine"), _ref("store/convenience-store_small", "cash_register")])
    tab, st = _ref("diningroom/diningroom_dark_set", "round_table"), _ref("diningroom/diningroom_dark_set", "chair_1")
    want = max(1, int(R.w * R.d / 900))
    got = R.fill(lambda x, z: R.table_with_chairs(tab, st, x, z, 0, r.choice((2, 4, 4))), R.grid(27, 27, 3), want)
    if got < want:
        _small_tables(R, want - got + 1)
    if R.lod < 1 and r.random() < 0.4:
        R.wall(("MOD/vox/jukebox.vox", ""), prop=False)
    if min(R.w, R.d) < 45 or got < 1:                                      # no counter in here: something to buy from
        R.wall(_ref("store/convenience-store_small", r.choice(["freezer_shelf_bluepop", "freezer_shelf_full"])), prop=False)
        R.wall(_ref("store/convenience-store_small", "shelf_bread"), prop=False)
    R.plants(3)
    R.art(2)


def dining(R):
    r = R.rnd
    s = r.choice(["diningroom/diningroom_dark_set", "diningroom/diningroom_light_set"])
    if min(R.w, R.d) >= 58:
        _counter_desk(R, [_ref("store/convenience-store_small", "cash_register")])

    def table(x, z):
        tab = _ref(s, r.choice(["large_table", "round_table", "small_table"]))
        return R.table_with_chairs(tab, _ref(s, "chair_1"), x, z, 0, 4 if "small" not in tab[1] else 2)
    if not R.fill(table, R.grid(34, 27, 3), max(2, int(R.w * R.d / 1100))):
        _small_tables(R, 2)
    R.wall(_ref(s, "large_display_unit"), prop=False)
    R.plants(3)
    R.art(3)


def bar(R):
    r = R.rnd
    b = "other/bar_set"
    stool = _ref(b, "barstool")
    got = None
    if max(R.w, R.d) >= 100:
        got = R.wall(_ref(b, "bar"), where="mid", off=12, prop=False)
    if not got:
        got = _counter_desk(R, [_ref(b, "beer_tap"), _ref("store/convenience-store_small", "cash_register")])
    if R.lod < 1:
        R.wall(("MOD/vox/jukebox.vox", ""), prop=False)
    if got:
        w, a, rect = got
        L = (rect[2] - rect[0]) if w in (N, S) else (rect[3] - rect[1])
        for i in range(int(L // 9)):
            o = (i + 0.5) * 9 - (L // 9) * 4.5
            x, z = R.front(w, a + o, rect, 5)
            R.at(stool, int(x), int(z), 0, 0, True)
        sh = _ref(b, "shelf_25")
        for y in (14, 20):
            x, z, rot, q = R.spot(sh, w, a)
            if not R.windowed(w, a - 13, a + 13, 8, y):
                R.add(sh, x, z, rot, y, False, solid=False)
                for i in range(5):
                    bt = _ref(b, f"bottle_{r.randint(1, 4)}")
                    bx, bz = (x - 10 + 5 * i, z) if w in (N, S) else (x, z - 10 + 5 * i)
                    R.add(bt, bx, bz, 0, y + 1, True, solid=False)
    pt = _ref(b, "pooltable")
    if min(R.w, R.d) >= 55:
        for rot in (0, 90):
            q = _box(pt, rot)
            for x, z in R.grid(12, 12, 24):
                if R.free((x + q[0] - 8, z + q[2] - 8, x + q[1] + 8, z + q[3] + 8), 0):
                    R.add(pt, x, z, rot, 0, False)
                    R.taken.append((x + q[0] - 6, z + q[2] - 6, x + q[1] + 6, z + q[3] + 6))
                    break
            else:
                continue
            break
    for x, z in R.grid(30, 27, 3):
        R.table_with_chairs(_ref("diningroom/diningroom_dark_set", "round_table"), _ref("diningroom/diningroom_dark_set", "chair_1"), x, z, 0, 4)
    R.wall(_ref(b, "dartboard"), y=14, solid=False, prop=False, where="mid")
    R.plants(1)


def lounge(R, n=1):
    """A sofa against the wall with a low table and two armchairs, n times."""
    s = "other/reception_murky_set"
    for _ in range(n):
        g = R.wall(_ref(s, "sofa"), where="mid", prop=False)
        if g:
            x, z = R.front(g[0], g[1], g[2], 8)
            rot = 0 if g[0] in (N, S) else 90
            if R.at(_ref(s, "sofatable"), int(x), int(z), rot):
                for sg in (-1, 1):
                    ar = _ref(s, "armchair")
                    if g[0] in (N, S):
                        R.at(ar, int(x + sg * 14), int(z), _turn(ar, W if sg < 0 else E), 0, True)
                    else:
                        R.at(ar, int(x), int(z + sg * 14), _turn(ar, N if sg < 0 else S), 0, True)


def lobby(R):
    _counter_desk(R, [_ref("office/office_1_set", "monitor_1"), _ref("office/office_2_set", "phone")])
    lounge(R, 2 if min(R.w, R.d) > 55 else 1)
    R.wall(_ref("other/reception_murky_set", "cupboard"), prop=False)
    R.plants(4)
    R.art(2)


def gallery(R):
    r = R.rnd
    s = "other/reception_murky_set"
    _counter_desk(R, [_ref("office/office_2_set", "phone")])
    for x, z in R.grid(30, 30, 6):                                         # plinths with something on them, a bench now and then
        if r.random() < 0.6:
            q = R.at(_ref("bedroom/bedroom_modern_light_set", "beside_table"), x, z, 0, 0, False, gap=5)
            if q:
                R.add(_ref("livingroom/livingroom_cosy_set", "vase_2") if r.random() < 0.6 else _ref("potted_plants_set", "small_white"), x, z, 0, 6, True, solid=False)
        else:
            R.at(_ref(s, "sofatable"), x, z, 0, gap=5)
    R.art(6)
    R.plants(3)


def storage(R):
    r = R.rnd
    g, i = "other/storage_generic_set", "other/storage_industrial_set"
    for _ in range(min(9, int(R.w * R.d / 900) + 2) if R.lod < 1 else 2):
        R.wall(r.choice([_ref(g, "shelf_medium"), _ref(g, "shelf_tall"), _ref(i, "shelf"), _ref(i, "cabinet")]), prop=False)
    cells = R.grid(26, 24, 12)
    for x, z in r.sample(cells, min(len(cells), 4 if R.lod < 1 else 2)):
        c = "crate_set"
        big = R.at(_ref(c, "large"), x, z, r.choice((0, 90)), 0, True)
        if big and r.random() < 0.6:
            R.add(_ref(c, "small"), x + r.randint(-4, 4), z, 0, 14, True, solid=False)
        if big:
            R.at(_ref(c, "medium"), x + 17, z + r.randint(-2, 2), 90, 0, True)


def hall(R):
    """A landing or corridor in the middle of the building: a bench, a plant, a picture."""
    big = R.w * R.d
    if big > 2000 and min(R.w, R.d) > 34:                                  # a wide landing is a place to wait
        lounge(R, 1 + (big > 4500) + (big > 8000))
        for _ in range(1 + (big > 3500) + (big > 6000)):
            R.wall(_ref("other/reception_murky_set", "cupboard"), prop=False)
    else:
        R.wall(_ref("other/reception_murky_set", "sofa"), where="mid", prop=False)
    R.plants(1 if R.lod else 2 + (big > 2500) + (big > 5000))
    if R.lod < 2:
        R.art(2 + (big > 2500))


KINDS = {"hall": hall, "living": living, "bedroom": bedroom, "kitchen": kitchen, "bath": bath, "office": office, "shop": shop, "cafe": cafe, "dining": dining,
         "bar": bar, "lobby": lobby, "gallery": gallery, "storage": storage, "meeting": lambda R: office(R, "meeting"), "boss": lambda R: office(R, "boss")}


def furnish(R, kind):
    """A room over 42 m2 in a home is a loft: zones for living, cooking, sleeping and working, each done as its own room."""
    if kind not in ("living", "kitchen", "bedroom") or R.w * R.d < 4200 or max(R.w, R.d) < 76:
        KINDS.get(kind, living)(R)
        return
    order = {"living": ["living", "kitchen", "office", "living"], "kitchen": ["kitchen", "living", "living", "bedroom"], "bedroom": ["bedroom", "living", "office", "bedroom"]}[kind]
    nx, nz = max(1, round(R.w / 60)), max(1, round(R.d / 60))
    for k in range(nx * nz):
        i, j = k % nx, k // nx
        q = (R.x0 + R.w * i // nx, R.z0 + R.d * j // nz, R.x0 + R.w * (i + 1) // nx, R.z0 + R.d * (j + 1) // nz)
        Z = Room(q, R.keep, R.wins, R.rnd, max(R.lod, 1) if k > 1 else R.lod)
        Z.holes = R.holes
        Z.open = {s for s, inner in ((N, j > 0), (W, i > 0), (S, j < nz - 1), (E, i < nx - 1)) if inner}
        KINDS[order[k % 4]](Z)
        R.out += Z.out
        R.taken += Z.taken


def reachable(R):
    """Can somebody walk between all doorways and the stairs of the room? A person is 5 voxels wide here."""
    w, d = R.w, R.d
    free = np.ones((w, d), bool)
    for t in R.out:
        b = _box((t.path, t.obj), t.rot)
        if t.y > 18 or t.y + b[4] <= 4:                                    # over the head, or a rug
            continue
        x0, x1, z0, z1 = t.x + b[0] - R.x0, t.x + b[1] - R.x0, t.z + b[2] - R.z0, t.z + b[3] - R.z0
        free[max(0, x0 - 2):max(0, x1 + 2), max(0, z0 - 2):max(0, z1 + 2)] = False
    marks = []
    for k in R.ways:
        x0, z0, x1, z1 = max(0, k[0] - R.x0), max(0, k[1] - R.z0), min(w, k[2] - R.x0), min(d, k[3] - R.z0)
        if x1 > x0 and z1 > z0 and free[x0:x1, z0:z1].any():
            marks.append((x0, z0, x1, z1))
    if not marks:
        return True
    seen = np.zeros_like(free)
    x0, z0, x1, z1 = marks[0]
    seen[x0:x1, z0:z1] = free[x0:x1, z0:z1]
    n = 0
    while n != seen.sum():
        n = seen.sum()
        for _ in range(8):
            g = seen.copy()
            g[1:] |= seen[:-1]; g[:-1] |= seen[1:]; g[:, 1:] |= seen[:, :-1]; g[:, :-1] |= seen[:, 1:]
            seen = g & free
    return all(seen[a:c, b:e].any() for a, b, c, e in marks[1:]) and n > 0.2 * free.sum()


def plan(kind, room, ways, wins, rnd, lod=0, holes=()):
    """ways: doorways and landings to keep clear; holes: stairs (no floor there, so no rug either).
    lod 0: everything, 1: fewer small things, 2: only the main pieces."""
    room = tuple(int(v) for v in room)
    if room[2] - room[0] < 14 or room[3] - room[1] < 14:
        return []
    for _ in range(6):
        R = Room(room, list(ways) + list(holes), wins, random.Random(rnd.random()), lod)
        R.ways, R.holes = list(ways), list(holes)
        furnish(R, kind)
        if kind == "kitchen":                                              # what must survive the thinning first: units, then the table
            R.out.sort(key=lambda t: 0 if t.obj in ("counter", "fridge", "stove") else 1 if "table" in t.obj or "chair" in t.obj else 2)
        elif kind in ("cafe", "dining"):                                   # a table with its chairs before the things on the counter
            R.out.sort(key=lambda t: 0 if "table" in t.obj or "chair" in t.obj else 1)
        if not R.out:                                                      # a tiny or awkward room: something small, never nothing
            for ref in (_ref("other/storage_generic_set", "shelf_medium"), _ref("other/reception_murky_set", "cupboard"), _ref("potted_plants_set", "small_white")):
                if R.wall(ref, prop=False) or R.corner(ref, prop=False):
                    break
        if reachable(R):
            return R.out
    # still blocked: one thing after the other (a table with its chairs is one), leaving out only what stands in the way
    lots, keep = [], []
    for t in R.out:
        if lots and ("chair" in t.obj or t.y > 0):
            lots[-1].append(t)
        else:
            lots.append([t])
    for lot in lots:
        R.out = keep + lot
        if reachable(R):
            keep = R.out
    if len(keep) >= 3:
        return keep
    return _sliver(room, ways, holes, wins, rnd, lod) or keep


def _sliver(room, ways, holes, wins, rnd, lod):
    """A stairwell or a strip between doorways: up to three small things wherever a wall is free, and a picture."""
    R = Room(room, list(ways) + list(holes), wins, random.Random(rnd.random()), lod)
    R.ways, R.holes = list(ways), list(holes)
    refs = [_ref("other/storage_generic_set", "shelf_medium"), _ref("other/reception_murky_set", "cupboard"), _ref("potted_plants_set", "small_white")]
    for ref in refs:
        spots = [(w, q) for w in (N, W, S, E) for q in range(int(R.span(w)[0]) + 3, int(R.span(w)[1]) - 2, 3)]
        R.rnd.shuffle(spots)
        for w, q in spots:
            x, z, rot, b = R.spot(ref, w, q)
            k, taken = len(R.out), len(R.taken)
            if R.at(ref, x, z, rot, 0, False):
                if reachable(R) or not k and ref is refs[-1]:              # (a plant can always be stepped round)
                    break
                del R.out[k:], R.taken[taken:]
    R.art(2)
    return R.out


# ---- the floor of a building: rooms, walls between them, doorways, what each room is
def layout(Wv, Dv, T, stair, rnd, limit=85, bad_x=(), bad_z=(), baths=False, most=10):
    """The rooms of a floor (see _layout), with bigger rooms where a deep building would get more than `most` of them."""
    seed = rnd.random()
    while True:
        got = _layout(Wv, Dv, T, stair, random.Random(seed), limit, bad_x, bad_z, baths)
        if len(got[0]) <= most or limit > 150:
            return got
        limit += 12


def _layout(Wv, Dv, T, stair, rnd, limit, bad_x, bad_z, baths):
    """Split the inside of a floor into rooms. bad_x / bad_z: stretches (windows) a dividing wall must not run into:
    (from, to) or (from, to, the outer wall they are in: 0 to 3), which only counts for a room that reaches that wall.
    Returns rooms [(x0, z0, x1, z1)], walls [(axis, c, s0, s1, doorway or None)] and the numbers of the bathrooms."""
    rooms, walls, bath = [(T, T, Wv - T, Dv - T)], [], set()

    def cut_at(r, ax, want, lo=26):
        """The wall position nearest to want that hits no window and leaves the stairs in one piece."""
        a, b = (r[0], r[2]) if ax == "z" else (r[1], r[3])
        touch = {0: r[1] <= T, 1: r[2] >= Wv - T, 2: r[3] >= Dv - T, 3: r[0] <= T}
        bad = [q for q in (bad_x if ax == "z" else bad_z) if len(q) < 3 or touch[q[2]]]
        best = None
        for c in range(a + lo, b - lo):
            if any(q[0] - 1 <= c <= q[1] for q in bad):
                continue
            if stair:
                s0, s1, t0, t1 = (stair[0], stair[2], stair[1], stair[3]) if ax == "z" else (stair[1], stair[3], stair[0], stair[2])
                u0, u1 = (r[1], r[3]) if ax == "z" else (r[0], r[2])
                if s0 - 10 < c < s1 + 11 and t0 < u1 and u0 < t1:
                    continue
            if best is None or abs(c - want) < abs(best - want):
                best = c
        return best

    def split(i, ax, c):
        x0, z0, x1, z1 = rooms[i]
        if ax == "z":
            rooms[i:i + 1] = [(x0, z0, c, z1), (c + 1, z0, x1, z1)]
            walls.append(("z", c, z0, z1))
        else:
            rooms[i:i + 1] = [(x0, z0, x1, c), (x0, c + 1, x1, z1)]
            walls.append(("x", c, x0, x1))

    i = 0
    while i < len(rooms):
        x0, z0, x1, z1 = r = rooms[i]
        w, d = x1 - x0, z1 - z0
        if max(w, d) > limit and min(w, d) >= 30:
            ax = "z" if w >= d else "x"
            a, L = (x0, w) if ax == "z" else (z0, d)
            c = cut_at(r, ax, a + L * rnd.uniform(0.42, 0.58))
            if c is not None:
                split(i, ax, c)
                continue
            other = "x" if ax == "z" else "z"                             # windows all along: the short way, if there is room for it
            a, L = (z0, d) if other == "x" else (x0, w)
            c = cut_at(r, other, a + L * 0.5) if L > max(60, 0.75 * limit) else None
            if c is not None:
                split(i, other, c)
                continue
        i += 1
    if baths:                                                              # cut a bathroom off a big room for every four rooms
        for _ in range(max(1, len(rooms) // 4)):
            order = sorted((k for k in range(len(rooms)) if k not in bath), key=lambda k: abs(max(rooms[k][2] - rooms[k][0], rooms[k][3] - rooms[k][1]) - 66))
            for k in order:
                x0, z0, x1, z1 = r = rooms[k]
                w, d = x1 - x0, z1 - z0
                if max(w, d) < 56 or min(w, d) < 20 or min(w, d) > 64:
                    continue
                ax = "z" if w >= d else "x"
                end = rnd.random() < 0.5
                a, b = (x0, x1) if ax == "z" else (z0, z1)
                c = cut_at(r, ax, b - 27 if end else a + 26, 22)
                if c is None or min(c - a, b - c) > 36:
                    continue
                small = k + 1 if b - c < c - a else k
                if stair:
                    q = (r[0], r[1], c, r[3]) if small == k and ax == "z" else (r[0], r[1], r[2], c) if small == k else (c, r[1], r[2], r[3]) if ax == "z" else (r[0], c, r[2], r[3])
                    if q[0] < stair[2] and stair[0] < q[2] and q[1] < stair[3] and stair[1] < q[3]:
                        continue
                split(k, ax, c)
                bath = {j + (j > k) for j in bath} | {small}
                break
    out = []
    for n, (ax, c, s0, s1) in enumerate(walls):                            # one doorway in every wall, clear of the other walls
        no = [(q[1] - 2, q[1] + 3) for m, q in enumerate(walls) if m != n and q[0] != ax and q[2] <= c + 1 and q[3] >= c - 1]
        if stair:
            u0, u1, t0, t1 = (stair[1], stair[3], stair[0], stair[2]) if ax == "z" else (stair[0], stair[2], stair[1], stair[3])
            if t0 - 9 < c < t1 + 9:
                no.append((u0 - 1, u1 + 1))
        ok = [g for g in range(s0 + 3, s1 - 12) if not any(g < b and a < g + 10 for a, b in no)]
        out.append((ax, c, s0, s1, rnd.choice(ok) if ok else None))
    return rooms, out, bath


def ways_of(rooms, walls):
    """Doorway zones to keep clear, on both sides of every wall."""
    z = []
    for ax, c, s0, s1, g in walls:
        if g is not None:
            z.append((c - 9, g - 1, c + 10, g + 11) if ax == "z" else (g - 1, c - 9, g + 11, c + 10))
    return z


def kinds_for(rooms, bath, floor_use, ground, outside, front, rnd, real=None):
    """What every room of a floor is. ground: the business of the street floor or None; outside / front: which rooms have
    a facade, a street front. real: every business known to be in the house, the rooms on the street take them in turn."""
    area = lambda r: (r[2] - r[0]) * (r[3] - r[1]) / 100.0  # noqa: E731
    order = sorted(range(len(rooms)), key=lambda i: (-(i in front), -area(rooms[i])))
    kinds = ["living"] * len(rooms)
    flat = ["living", "kitchen", "bedroom", "bedroom"]
    back = {"dining": ["kitchen", "storage"], "cafe": ["kitchen", "storage"], "bar": ["storage", "kitchen"], "lobby": ["office", "storage"]}
    n = b = 0
    for i in order:
        if i in bath or area(rooms[i]) < 7:
            kinds[i] = "bath"
        elif ground:
            if n == 0 or i in front:
                kinds[i] = real[n] if real and n < len(real) else ground if n == 0 or rnd.random() < 0.4 else rnd.choice(["shop", "cafe", "dining", "office"] if ground != "lobby" else ["office", "cafe", "lobby"])
            else:
                kinds[i] = back.get(ground, ["storage", "office"])[b % 2]
                b += 1
            n += 1
        elif floor_use == "office":
            kinds[i] = "office" if i in outside else rnd.choice(["storage", "meeting", "hall", "hall"])
            if kinds[i] == "office" and n and rnd.random() < 0.18:
                kinds[i] = rnd.choice(["meeting", "kitchen", "boss"])
            n += 1
        else:
            kinds[i] = flat[n % 4] if i in outside else rnd.choice(["storage", "hall", "hall"])
            n += i in outside
    return kinds


def wall_of(k, Wv, Dv, T, u0, u1):
    """A stretch u0..u1 of outer wall k of a building, as (wall, from, to) in building voxels."""
    return [(N, u0, u1), (E, T + u0, T + u1), (S, Wv - u1, Wv - u0), (W, Dv - T - u1, Dv - T - u0)][k]
