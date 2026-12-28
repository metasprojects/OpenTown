"""Block buildings: hollow shells with real facades, on the exact footprint.

Two uses:
- far blocks: the outer ring of big 1:1 maps, at 50 cm voxels (vox scale 5); ~25x fewer voxels than a thin shell.
- miniatures (scale 1:2 to 1:32): every building, at 10 cm voxels, floors scaled (a 3.5 m floor at 1:4 = 9 voxels).

2026-12-22 rewrite (the old ones were boxes with a black window grid): the footprint is rasterised as mapped (courtyards,
curves and L shapes included), windows sit in centred bays one voxel deep, shopfronts at street level, a cornice and a
parapet on top, pitched roofs on houses, plant rooms, vents and water tanks on flat ones; walls, glass and roofs come in
many tones, and a painted colour or a building date from the map wins. Same size in memory: walls are cut into strips.
"""
from __future__ import annotations

import math
import random

import numpy as np
import shapely
from scipy import ndimage
from shapely import affinity
from shapely.ops import unary_union

import build_map as bm
from voxio import write_vox_array

# palette slots, all in the masonry range (73-104): breakable, and never see-through
W0, W1, W2, TRIM, BASE, G0, G1, G2, G3, SHOP, FRAME, SIGN, ROOF, ROOF2, SLAB, MECH, MECH2, SPAN, WOOD, SIGN2 = range(73, 93)
WALLS = {
    "brick": [(136, 82, 66), (122, 70, 56), (150, 98, 78), (108, 66, 54), (164, 124, 98), (118, 86, 72), (172, 146, 116), (142, 92, 80)],
    "stone": [(168, 160, 146), (152, 148, 140), (184, 174, 156), (142, 136, 128), (176, 168, 158)],
    "plaster": [(196, 188, 172), (208, 200, 184), (184, 170, 148), (172, 178, 178), (200, 182, 152), (186, 192, 186), (190, 168, 150)],
    "wood": [(206, 204, 198), (206, 204, 198), (188, 170, 132), (150, 148, 142), (74, 94, 138), (128, 56, 48), (96, 72, 54)],
    "concrete": [(152, 152, 148), (166, 164, 158), (136, 138, 138), (178, 174, 164), (146, 142, 134)],
    "glass": [(92, 104, 112), (74, 84, 92), (108, 116, 120), (66, 74, 82), (122, 126, 126)],
}
GLASS = [[(48, 60, 72), (70, 88, 102), (108, 130, 146)], [(44, 52, 58), (62, 74, 80), (98, 112, 118)],
         [(52, 56, 58), (78, 82, 82), (120, 124, 122)], [(40, 56, 66), (58, 80, 94), (94, 122, 138)]]
TOWER = [[(62, 88, 110), (84, 112, 136), (118, 146, 168)], [(58, 84, 86), (78, 108, 110), (112, 142, 142)],
         [(78, 74, 66), (100, 94, 84), (132, 126, 114)], [(56, 66, 78), (76, 88, 102), (112, 126, 140)]]
ROOFS = [(96, 95, 92), (120, 118, 113), (140, 137, 130), (84, 84, 84), (128, 120, 108), (108, 106, 104)]
PITCHED = [(92, 78, 70), (78, 76, 76), (110, 84, 70), (98, 92, 86), (86, 72, 64)]
TILED = [(156, 92, 66), (144, 84, 60), (166, 104, 76)]
SIGNS = [(120, 52, 46), (52, 78, 62), (56, 70, 96), (150, 120, 60), (70, 62, 58), (132, 128, 120)]


def _tone(c, f):
    return tuple(int(max(0, min(255, v * f))) for v in c)


def _hash(*a):
    """Repeatable 0..1 noise from integer arrays."""
    h = np.uint32(2166136261)
    with np.errstate(over="ignore"):
        for v in a:
            h = (h ^ np.asarray(v, dtype=np.int64).astype(np.uint32)) * np.uint32(16777619)
            h = h ^ (h >> np.uint32(13))
        h = h * np.uint32(1274126177)
        h = h ^ (h >> np.uint32(16))
    return (h & np.uint32(0xFFFF)).astype(np.float32) / 65536.0


def _runs(poly):
    """Edges of a footprint (voxel units), corners under 28 degrees merged into one facade (curves and bays).
    Returns arrays ax, az, bx, bz, start distance along the facade, facade length, facade id."""
    out, rid = [], 0
    for ring in [poly.exterior] + list(poly.interiors):
        c = np.array(ring.coords)[:-1, :2]
        d = np.roll(c, -1, 0) - c
        ln = np.hypot(d[:, 0], d[:, 1])
        c, d, ln = c[ln > 1e-6], d[ln > 1e-6], ln[ln > 1e-6]
        n = len(c)
        if n < 3:
            continue
        ang = np.arctan2(d[:, 1], d[:, 0])
        turn = np.abs((ang - np.roll(ang, 1) + math.pi) % (2 * math.pi) - math.pi)
        sharp = np.nonzero(turn > math.radians(28))[0]
        s0 = int(sharp[0]) if len(sharp) else 0
        run, pos = [], 0.0
        for q in range(n):
            e = (s0 + q) % n
            if run and turn[e] > math.radians(28):
                out += [r + (pos, rid) for r in run]
                run, pos, rid = [], 0.0, rid + 1
            run.append((c[e, 0], c[e, 1], c[e, 0] + d[e, 0], c[e, 1] + d[e, 1], pos))
            pos += ln[e]
        out += [r + (pos, rid) for r in run]
        rid += 1
    return np.array(out, dtype=np.float64)


def _leaves(ci, cj, rid, h):
    """Cut wall cells into boxes that waste little: a shape costs its whole bounding box in memory. One group per facade,
    halved while its box is mostly air (skewed and curved walls), then small neighbours joined again."""
    pen = 9_000 / h                                          # what one more shape is worth, in cells

    def bb(i, j):
        return int(i.min()), int(i.max()) + 1, int(j.min()), int(j.max()) + 1

    def ar(q):
        return (q[1] - q[0]) * (q[3] - q[2])
    todo, out = [(ci[rid == r], cj[rid == r]) for r in np.unique(rid)], []
    while todo:
        i, j = todo.pop()
        q = bb(i, j)
        if len(i) >= 0.6 * ar(q) or ar(q) <= 3 * pen:
            out.append((i, j, q))
            continue
        best = None
        for f in (0.5, 0.25, 0.75, 0.1, 0.9):
            for g in (i < q[0] + f * (q[1] - q[0]), j < q[2] + f * (q[3] - q[2])):
                if g.any() and not g.all():
                    c = ar(bb(i[g], j[g])) + ar(bb(i[~g], j[~g])) + pen
                    if best is None or c < best[0]:
                        best = (c, g)
        if best is None or best[0] > 0.93 * ar(q):
            out.append((i, j, q))
        else:
            g = best[1]
            todo += [(i[g], j[g]), (i[~g], j[~g])]
    merged = len(out) < 200
    while merged:
        merged = False
        out.sort(key=lambda t: ar(t[2]))
        for x in range(len(out)):
            for y in range(x + 1, len(out)):
                a, b = out[x][2], out[y][2]
                u = (min(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), max(a[3], b[3]))
                if ar(u) <= ar(a) + ar(b) + pen:
                    out[y] = (np.concatenate([out[x][0], out[y][0]]), np.concatenate([out[x][1], out[y][1]]), u)
                    out.pop(x)
                    merged = True
                    break
            if merged:
                break
    return [(i, j) for i, j, _ in out]


class _Out:
    """Writes models of one building piece (local voxel boxes) and their scene lines."""
    def __init__(self, bi, tag, out_vox, stats, cell, m):
        self.bi, self.tag, self.dir, self.stats, self.cell, self.m, self.xml = bi, tag, out_vox, stats, cell, m, []

    def emit(self, arr, i0, j0, y0, O, a, pal):
        c = self.cell
        sa = f' scale="{c / 0.1:g}"' if abs(c - 0.1) > 1e-6 else ""
        for x in range(0, arr.shape[0], 256):
            for z in range(0, arr.shape[1], 256):
                for k in range(0, arr.shape[2], 256):
                    s = arr[x:x + 256, z:z + 256, k:k + 256]
                    if not s.any():
                        continue
                    if s.shape[0] % 2 or s.shape[1] % 2:         # even footprint: odd models sit half a voxel off
                        s = np.pad(s, ((0, s.shape[0] % 2), (0, s.shape[1] % 2), (0, 0)))
                    name = f"{self.tag}_{self.bi}_{self.m}.vox"
                    self.m += 1
                    write_vox_array(self.dir / name, s[:, ::-1, :].copy(), pal)      # MV y = local -z
                    cx, cz = bm.rot_pt(O, a, (i0 + x + s.shape[0] / 2) * c, (j0 + z + s.shape[1] / 2) * c)
                    self.xml.append(f'<vox pos="{cx:.2f} {y0 + k * c:.2f} {cz:.2f}" rot="0 {a:.1f} 0" file="MOD/vox/{name}"{sa}/>')
                    self.stats["voxels"] += int(math.prod(s.shape))
                    self.stats["shapes"] += 1


def _style(kind, look, rnd, tall):
    yr = look.get("year")
    old = yr < 1945 if yr else kind in ("brick", "stone")
    wall = look.get("rgb") or rnd.choice(WALLS.get(kind, WALLS["concrete"]))
    if kind == "glass":
        wall = rnd.choice(WALLS["glass"])
    glass = rnd.choice(TOWER if kind == "glass" else GLASS)
    light = sum(wall) > 450
    trim = _tone(wall, 0.72) if light and rnd.random() < 0.5 else rnd.choice([(188, 180, 164), (172, 166, 154), (200, 194, 180)])
    roof = look.get("roof_rgb") or (rnd.choice(TILED if look.get("tiled") else PITCHED) if look.get("roof") in ("gabled", "hipped") else rnd.choice(ROOFS))
    sg = rnd.sample(SIGNS, 2)
    pal = {W0: wall, W1: _tone(wall, 0.94), W2: _tone(wall, 1.05), TRIM: trim, BASE: rnd.choice([(112, 108, 102), (126, 120, 112), (98, 96, 94)]),
           G0: glass[0], G1: glass[1], G2: glass[2], G3: (168, 160, 142), SHOP: _tone(glass[0], 1.12), FRAME: rnd.choice([(48, 46, 44), (72, 64, 56), (150, 146, 138)]),
           SIGN: sg[0], SIGN2: sg[1], ROOF: roof, ROOF2: _tone(roof, 0.92), SLAB: (118, 116, 110), MECH: (164, 166, 164), MECH2: (112, 116, 118),
           SPAN: _tone(wall, 0.86) if kind == "glass" else _tone(wall, 0.9), WOOD: (112, 84, 62)}
    mode = "curtain" if kind == "glass" else "ribbon" if kind == "concrete" and tall and rnd.random() < 0.55 else "punched"
    return pal, mode, old


def _facade(ci, cj, d1, runs, ny, kz, top, st, rv, mode, old, shop, rnd, gk, seed):
    """Colours of the wall cells [cell, k] below the roof row: 0 = open (a recessed window on the outer layer)."""
    px, pz = ci + 0.5, cj + 0.5
    ax, az, bx, bz, s0, L, rid = (runs[:, q] for q in range(7))
    ux, uz = bx - ax, bz - az
    l2 = ux * ux + uz * uz
    t = np.clip(((px[:, None] - ax) * ux + (pz[:, None] - az) * uz) / l2, 0, 1)
    dist = (px[:, None] - ax - t * ux) ** 2 + (pz[:, None] - az - t * uz) ** 2
    e = dist.argmin(1)
    s = s0[e] + t[np.arange(len(e)), e] * np.sqrt(l2[e])
    L, rid = L[e], rid[e].astype(int)
    k = np.arange(top)
    kk = k - kz
    n = _hash(ci[:, None], cj[:, None], k[None, :] // (1 if rv < 0.6 else 2), seed)
    col = np.where(n < 0.2, W1, np.where(n > 0.84, W2, W0)).astype(np.uint8)
    hw = top - kz                                                # wall height over the street
    gf = 1.5 if mode == "curtain" else 1.25 if shop else 1.0
    g0 = max(1, int(round(st * gf)))
    if hw < g0 + 0.6 * st:
        g0, nup = hw, 0
    else:
        nup = int((hw - g0) // st)
        g0 += min(int(hw - g0 - nup * st) // 2, max(0, st // 3))
    # how many storeys each wall's street lies under the building's own ground line: shops go there, not above it
    dn, shw = np.zeros(len(ci), int), np.full(len(ci), bool(shop))
    if shop and (gk > -10**5).all() and (gk < 10**5).all():
        for q in np.unique(rid):
            w_ = rid == q
            lo_g, hi_g = int(gk[w_].min()), int(gk[w_].max())
            dn[w_] = max(0, int(round((kz - hi_g) / st)))
            shw[w_] = hi_g - lo_g <= 0.8 * st                      # a wall down a steep street has no shopfront
    fl = np.where(kk < 0, np.floor_divide(kk, st), np.where(kk < g0, 0, 1 + np.floor_divide(kk - g0, st)))
    r = np.where(kk < 0, np.mod(kk, st), np.where(kk < g0, kk, np.mod(kk - g0, st)))
    col[:, kk < 0] = BASE

    def bays(w, p):
        m = max(1, round(0.7 / rv))
        nb = np.floor((L - 2 * m + p) / (w + p))
        o = (L - (nb * (w + p) - p)) / 2
        q = s - o
        b = np.floor(q / (w + p))
        inside = (nb >= 1) & (q >= 0) & (b < nb) & (q - b * (w + p) < w)
        return b.astype(int), inside, q - b * (w + p)
    vx = lambda real, lo=1: max(lo, int(round(real / rv)))          # noqa: E731  real metres -> voxels
    recess = st >= 6 and mode != "curtain"
    # ---- upper floors
    up = (fl >= 1) & (fl <= nup)
    if mode == "curtain":
        w = vx(rnd.uniform(1.4, 2.6), 2)
        b = np.floor(s / (w + 1)).astype(int)
        mull = (s - b * (w + 1) < 1) & (rv < 1.1)
        span = r < (1 if st < 8 else 2)
        gl = up | ((fl == 0) & (kk >= 1))
        sky = np.clip(kk / max(1, hw), 0, 1)
        nn = _hash(rid[:, None], b[:, None] // 2, fl[None, :], seed) * 0.6 + sky[None, :] * 0.5
        c = np.where(nn < 0.42, G0, np.where(nn < 0.82, G1, G2)).astype(np.uint8)
        c = np.where((span & (fl > 0))[None, :], SPAN, c)
        c = np.where(mull[:, None], W1, c)
        c = np.where(((fl == 0) & (kk >= g0 - max(1, st // 5)))[None, :], TRIM, c)
        col = np.where(gl[None, :], c, col)
        col[:, kk == 0] = BASE
        return np.where(d1[:, None], 0, col).astype(np.uint8), g0, nup, rid
    if st >= 2:
        sill = 1 if st <= 5 else int(round(st * rnd.uniform(0.2, 0.32)))
        head = st if st <= 3 else st - max(1, int(round(st * rnd.uniform(0.1, 0.18))))
        if mode == "ribbon":
            sill = max(1, int(round(st * 0.36))) if st > 3 else 1
            b = np.floor(s / vx(1.6, 2)).astype(int)
            inw = (s > vx(1.2)) & (s < L - vx(1.2))
        else:
            tight = 0.85 if old else 1.0
            w = vx(rnd.uniform(1.1, 1.9) if st > 4 else 1.6)
            b, inw, _ = bays(w, vx(rnd.uniform(0.9, 1.8) * tight if st > 4 else 1.6))
        rows = (r >= sill) & (r < head)
        low = (k - r + sill)[None, :] >= (gk[:, None] + vx(0.8))      # a cellar window only where the street is lower
        win = inw[:, None] & rows[None, :] & (up[None, :] | ((fl == 0)[None, :] & ~(shw & (dn == 0))[:, None]) | ((fl < 0)[None, :] & low))
        nn = _hash(rid[:, None], b[:, None], fl[None, :], seed)
        g = np.where(nn < 0.55, G0, np.where(nn < 0.82, G1, np.where(nn < 0.93, G2, G3)))
        if st >= 6 and mode == "punched":
            line = inw[:, None] & (r == sill - 1)[None, :] & (fl != 0)[None, :] & (fl > -1)[None, :]
            col = np.where(line, TRIM, col)
            if old:
                col = np.where(inw[:, None] & (r == head)[None, :] & up[None, :], TRIM, col)
        col = np.where(win, 0 if recess else g, col)
        gcol = np.where(win, g, col)
    else:
        gcol = col.copy()
    # ---- street level: shopfronts, a sign band, a belt course
    if shop and g0 >= 3:
        w = vx(rnd.uniform(2.6, 4.6), 2)
        b, inw, q = bays(w, vx(rnd.uniform(0.6, 1.0)))
        kw = kk[None, :] + dn[:, None] * st                       # rows over the street in front of this wall
        top_ = np.where(dn > 0, min(g0, st), g0)[:, None]
        lo_, hi_ = vx(0.45), np.maximum(top_ - vx(0.95), 1)
        band = shw[:, None] & (dn > 0)[:, None] & (kw >= 0) & (kw < top_)
        col = np.where(band, W0, col).astype(np.uint8)             # no cellar windows behind a shopfront
        gcol = np.where(band, W0, gcol)
        inw = inw & shw
        sh = inw[:, None] & (kw >= lo_) & (kw < hi_)
        sg = inw[:, None] & (kw >= hi_) & (kw < hi_ + vx(0.55))
        nn = _hash(rid, b, 77, seed)
        frame = (np.floor(q) % vx(1.5, 3) == 0) & (rv < 0.6)
        g = np.where(frame, FRAME, np.where(nn > 0.85, G3, SHOP))[:, None]
        door = (inw & (nn < 0.3) & (np.floor(q) >= w // 2) & (np.floor(q) < w // 2 + vx(1.0)))[:, None] & (kw >= 0) & (kw < vx(2.3))
        col = np.where(sg, np.where(nn < 0.33, SIGN, np.where(nn < 0.62, SIGN2, FRAME))[:, None], col)
        gcol = np.where(sg, FRAME, gcol)
        col = np.where(sh, 0 if recess else g, col)
        gcol = np.where(sh, g, gcol)
        col = np.where(door, 0 if recess else FRAME, col)
        gcol = np.where(door, FRAME, gcol)
        if nup and st >= 5:
            col[:, kk == g0 - 1] = TRIM
    elif st >= 6:
        nn = _hash(rid, 5, seed)
        door = (np.abs(s - L * (0.25 + 0.5 * nn)) < vx(0.55)) & (L > vx(5))
        dr = door[:, None] & ((kk >= 0) & (kk < vx(2.2)))[None, :]
        col = np.where(dr, 0 if recess else WOOD, col)
        gcol = np.where(dr, WOOD, gcol)
    plinth = (kk >= 0) & (kk < (vx(0.45) if st >= 6 else 0))
    col = np.where((col >= W0) & (col <= W2) & plinth[None, :], BASE, col)
    if not recess:
        return np.where(d1[:, None], 0, col).astype(np.uint8), g0, nup, rid
    return np.where(d1[:, None], gcol, col).astype(np.uint8), g0, nup, rid


def _roof_gear(free, rv, kind, old, hreal, rnd, roof_y, put):
    """Plant room, vents and a water tank on a flat roof; `free` = roof cells away from the edge and from taller parts."""
    nx, nz = free.shape

    def place(w, d):
        if w >= nx or d >= nz:
            return None
        c = np.pad(free.astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        full = (c[w:, d:] - c[:-w, d:] - c[w:, :-d] + c[:-w, :-d]) == w * d
        pts = np.argwhere(full)
        if not len(pts):
            return None
        i, j = pts[rnd.randrange(len(pts))]
        free[max(0, i - 2):i + w + 2, max(0, j - 2):j + d + 2] = False
        return int(i), int(j)
    vx = lambda real, lo=1: max(lo, int(round(real / rv)))          # noqa: E731
    area = free.sum() * rv * rv
    if area < 40:
        return
    if hreal > 9 or area > 500:                                  # plant room / stair head
        side = math.sqrt(area)
        f = 0.45 if kind == "glass" else 0.24
        w, d = vx(min(18, max(3, side * rnd.uniform(f * 0.7, f * 1.3))), 2), vx(min(14, max(3, side * rnd.uniform(f * 0.6, f))), 2)
        p = place(w, d)
        if p:
            h = vx(rnd.uniform(2.6, 4.2), 2)
            a = np.zeros((w, d, h), np.uint8)
            a[:] = W1 if rnd.random() < 0.5 else MECH
            a[1:-1, 1:-1, :-1] = 0
            a[:, :, -1] = ROOF2
            if h >= 5:
                a[0, 1:-1:2, 1:-2] = a[-1, 1:-1:2, 1:-2] = MECH2      # louvres
            put(a, p[0], p[1], roof_y)
    if rv > 0.9:
        return
    for _ in range(min(3, int(area / 260) + (rnd.random() < 0.5))):    # rows of vents
        n, w, d, h = rnd.randint(1, 3), vx(1.6, 2), vx(1.6, 2), vx(1.3, 2)
        p = place(n * (w + 1) - 1, d)
        if p:
            a = np.zeros((n * (w + 1) - 1, d, h), np.uint8)
            for q in range(n):
                a[q * (w + 1):q * (w + 1) + w, :, :] = MECH
                a[q * (w + 1) + w // 2, d // 2, h - 1] = MECH2
            put(a, p[0], p[1], roof_y)
    if old and 14 < hreal < 70 and rnd.random() < 0.22 and rv <= 0.55:     # wooden water tank on legs
        D, leg, h = vx(3.6, 5), vx(2.0, 2), vx(3.6, 4)
        p = place(D, D)
        if p:
            a = np.zeros((D, D, leg + h + 2), np.uint8)
            g = np.hypot(*np.meshgrid(np.arange(D) - (D - 1) / 2, np.arange(D) - (D - 1) / 2, indexing="ij"))
            a[g <= D / 2, leg:leg + h] = WOOD
            a[g <= D / 2 - 0.8, leg + h] = MECH2
            a[g <= D / 4, leg + h + 1] = MECH2
            for i in (1, D - 2):
                for j in (1, D - 2):
                    a[i, j, :leg] = MECH2
            put(a, p[0], p[1], roof_y)


def part_of(parts, pg, ph):
    """What the map data says about this piece of a building: dict(rgb, glass, roof, roof_h, roof_rgb) or {}."""
    p = pg.representative_point()
    hit = [(abs(h - ph), k) for k, (g, h, _) in enumerate(parts or []) if g.distance(p) < 0.01 and abs(g.area - pg.area) < 0.06 * g.area]
    return parts[min(hit)[1]][2] if hit and min(hit)[0] < 5.0 else {}


def build(bi, pieces, kind, base_y, out_vox, stats, cell=0.5, storey_m=3.5, tag=None, look=None, ground=None):
    """pieces: [(polygon, min_h, max_h)] in GAME metres; returns xml lines. cell = voxel size in metres.
    look: rgb, roof_rgb, year, roof (flat/gabled/hipped), tiled, shop; ground(xs, zs) -> street height (game metres)."""
    look = dict(look or {})
    rnd = random.Random(bi * 7919 + 13)
    tag = tag or ("far" if cell > 0.1 else "mini")
    st = max(1, int(round(storey_m / cell)))
    rv = 3.5 / max(storey_m, 1e-6) * cell                         # real metres per voxel
    htop = max(ph for _, _, ph in pieces)
    pal0, mode0, old = _style(kind, look, rnd, htop / cell * rv > 14)
    xml, m = [], 0
    for pi, (pg, pm, ph) in enumerate(pieces):
        for poly in getattr(pg, "geoms", [pg]):
            if poly.geom_type != "Polygon" or poly.is_empty or poly.area < cell * cell:
                continue
            O, a, ex, ez, W, D = bm.frame_from_rect(poly.minimum_rotated_rectangle)
            to_local = [ex[0] / cell, ex[1] / cell, ez[0] / cell, ez[1] / cell, -(O @ ex) / cell, -(O @ ez) / cell]
            loc = affinity.affine_transform(poly, to_local).simplify(0.7).buffer(0)
            loc = max(getattr(loc, "geoms", [loc]), key=lambda g: g.area)
            nx, nz = max(2, int(round(W / cell))), max(2, int(round(D / cell)))
            X, Z = np.meshgrid(np.arange(nx) + 0.5, np.arange(nz) + 0.5, indexing="ij")
            mask = shapely.contains_xy(loc, X.ravel(), Z.ravel()).reshape(nx, nz) if loc.area < 0.97 * nx * nz else np.ones((nx, nz), bool)
            if mask.sum() < 4:
                mask[:] = True
            upper = pm > 0.01
            info = part_of(look.get("parts"), pg, ph)
            spire = info.get("roof") if info.get("roof") in ("pyramidal", "dome", "cone", "onion", "round") and min(nx, nz) >= 4 else None
            if spire == "round" and min(nx, nz) * cell * 2 > (ph - pm):          # a barrel roof on a hall is the pitched kind
                spire = None
            pal, mode = pal0, mode0
            if info.get("rgb") or info.get("glass"):
                pal = dict(pal0)
                c_ = info.get("rgb")
                if info.get("glass"):
                    mode = "curtain"
                    tint = c_ or rnd.choice(TOWER)[0]
                    pal.update({G0: _tone(tint, 0.86), G1: tint, G2: _tone(tint, 1.18), W0: _tone(tint, 0.8), W1: _tone(tint, 0.7), W2: _tone(tint, 0.9),
                                SPAN: _tone(tint, 0.74), TRIM: _tone(tint, 0.95)})
                elif c_:
                    pal.update({W0: c_, W1: _tone(c_, 0.94), W2: _tone(c_, 1.05), SPAN: _tone(c_, 0.9), TRIM: _tone(c_, 0.82)})
            if info.get("roof_rgb"):
                pal = {**pal, ROOF: info["roof_rgb"], ROOF2: _tone(info["roof_rgb"], 0.92)}
            flat = not spire and (look.get("roof", "flat") not in ("gabled", "hipped") or len(pieces) > 1 or mode == "curtain" or st < 3 or min(nx, nz) < 6)
            par = max(1, int(round((1.0 if htop / cell * rv > 9 else 0.6) / rv))) if flat else 0
            # an upper part reaches down through the parapet to the roof it stands on
            low = pm - (par + 1) * cell if upper else pm
            ny = max(2, int(round((ph - low) / cell)))
            kz = int(round(((pm if upper else 0.0) - low) / cell))
            if flat:
                par = min(par, max(0, ny - kz - 2))
                top, rh = ny - par - 1, None                        # row of the roof plate
            else:
                if spire:                                       # pyramid, dome or cone on top of a tower part
                    rh = ndimage.distance_transform_edt(np.pad(mask, 1))[1:-1, 1:-1] - 0.5
                    q_ = np.clip(rh / max(1e-6, rh.max()), 0, 1)
                    want = info.get("roof_h") or (0.5 if spire in ("dome", "round", "onion") else 0.9) * min(nx, nz) * cell
                    want = max(1.0, min(want / cell, 0.85 * (ny - kz)))
                    rh = want * (np.sqrt(np.maximum(0.0, 1 - (1 - q_) ** 2)) if spire in ("dome", "round", "onion") else q_)
                elif look["roof"] == "gabled":
                    along_x = nx >= nz
                    c_ = np.minimum(np.arange(nz) + 0.5, nz - np.arange(nz) - 0.5) if along_x else np.minimum(np.arange(nx) + 0.5, nx - np.arange(nx) - 0.5)
                    rh = np.broadcast_to(c_[None, :] if along_x else c_[:, None], (nx, nz)).copy()
                else:
                    rh = ndimage.distance_transform_edt(np.pad(mask, 1))[1:-1, 1:-1] - 0.5
                if not spire:
                    rh = rh * rnd.uniform(0.6, 0.95)
                rh = np.floor(rh * min(1.0, max(1, ny - kz - (0.8 * st if not spire else 1)) / max(1e-6, rh.max()))).astype(int)
                top = max(1, ny - int(rh.max()) - 1)
            s3 = np.ones((3, 3), bool)
            er1 = ndimage.binary_erosion(mask, s3)
            er2 = ndimage.binary_erosion(er1, s3)
            ring = mask & ~er2
            ci, cj = np.nonzero(ring)
            d1 = er1[ci, cj]
            gk = np.full(len(ci), -10**6)
            if ground is not None and kz > st and not upper:        # a tall foundation on a slope: cellar windows
                wx, wz = bm.rot_pt(O, a, (ci + 0.5) * cell, (cj + 0.5) * cell)
                gk = np.round((ground(np.asarray(wx), np.asarray(wz)) - (base_y + low)) / cell).astype(int)
            elif not upper:
                gk = np.full(len(ci), 10**6)
            shop = bool(look.get("shop")) and not upper and flat
            col, g0, nup, rid = _facade(ci, cj, d1, _runs(loc), ny, kz, top, st, rv, mode, old, shop, rnd, gk, bi + 31 * pi)
            keep = col.any(1)
            ci, cj, col, rid = ci[keep], cj[keep], col[keep], rid[keep]
            o = _Out(bi, tag, out_vox, stats, cell, m)
            y_ = base_y + low
            corn = flat and mode == "punched" and not (upper and ph < htop - 0.1) and st >= 6
            e_ = 1 if corn or (not flat and st >= 6) else 0
            # ---- roof: plate + parapet + cornice, or a pitched solid
            mp = np.pad(mask, e_)
            if flat:
                cap = np.zeros(mp.shape + (par + 1,), np.uint8)
                tone = _hash(*np.meshgrid(np.arange(mp.shape[0]) // 3, np.arange(mp.shape[1]) // 3, indexing="ij"), bi)
                cap[..., 0][mp] = np.where(tone < 0.3, ROOF2, ROOF)[mp]
                edge = np.pad(mask & ~er1, e_)
                if par:
                    cap[edge, 1:] = W0
                    cap[edge, par] = TRIM if mode != "curtain" else SPAN
                if corn:
                    lip = ndimage.binary_dilation(mp, s3) & ~mp
                    cap[lip, 0] = TRIM
                    if par >= 2:
                        cap[lip, 1] = TRIM
            else:
                R = int(rh.max()) + 1
                cap = np.zeros(mp.shape + (R,), np.uint8)
                hp = np.pad(rh, e_, constant_values=-1)
                hp[~mp] = -1
                kr = np.arange(R)
                solid = kr[None, None, :] <= hp[..., None]
                shell = kr[None, None, :] > hp[..., None] - 2
                cap[solid] = W0
                cap[solid & shell] = ROOF
                nr = _hash(*np.meshgrid(np.arange(mp.shape[0]), np.arange(mp.shape[1]), indexing="ij"), bi)
                cap[(solid & shell) & (nr < 0.25)[..., None]] = ROOF2
                if e_:
                    cap[ndimage.binary_dilation(mp, s3) & ~mp, 0] = ROOF2
            small = nx * nz * ny <= 24_000
            if small:
                arr = np.zeros(mp.shape + (top + cap.shape[2],), np.uint8)
                arr[ci + e_, cj + e_, :top] = col
                arr[..., top:] = cap
                if upper:
                    arr[..., 0][mp] = SLAB
                o.emit(arr, -e_, -e_, y_, O, a, pal)
            else:
                for li, lj in _leaves(ci, cj, rid, top):
                    i0, j0 = int(li.min()), int(lj.min())
                    arr = np.zeros((int(li.max()) - i0 + 1, int(lj.max()) - j0 + 1, top), np.uint8)
                    sel = np.zeros((nx, nz), bool)
                    sel[li, lj] = True
                    q = sel[ci, cj]
                    arr[ci[q] - i0, cj[q] - j0] = col[q]
                    o.emit(arr, i0, j0, y_, O, a, pal)
                o.emit(cap, -e_, -e_, y_ + top * cell, O, a, pal)
                if upper:                                          # its underside, where it hangs over the part below
                    under = [q for j, (q, m2, h2) in enumerate(pieces) if j != pi and m2 < pm and h2 >= pm - 0.5]
                    if not under or poly.difference(unary_union(under)).area > 0.05 * poly.area:
                        plate = np.zeros((nx, nz, 1), np.uint8)
                        plate[mask & er1] = SLAB
                        o.emit(plate, 0, 0, y_ + kz * cell, O, a, pal)
            # ---- things on the roof
            if flat and min(nx, nz) >= 10 and htop / cell * rv > 5:
                free = ndimage.binary_erosion(mask, s3, iterations=max(2, int(round(1.6 / rv))))
                over = [affinity.affine_transform(q, to_local) for j, (q, m2, h2) in enumerate(pieces) if j != pi and h2 > ph + 0.2 and q.intersects(poly)]
                if over:
                    free &= ~shapely.contains_xy(unary_union(over).buffer(2), X.ravel(), Z.ravel()).reshape(nx, nz)
                _roof_gear(free, rv, kind, old, ph / cell * rv, rnd, y_ + (top + 1) * cell,
                           lambda ar, i, j, y: o.emit(ar, i, j, y, O, a, pal))
            elif not flat and not spire and st >= 6 and rnd.random() < 0.7:     # a chimney through the ridge
                ij = np.argwhere(rh >= max(1, int(rh.max() * 0.6)))
                if len(ij):
                    i, j = ij[rnd.randrange(len(ij))]
                    n_ = max(2, int(round(0.8 / rv)))
                    if i + n_ <= nx and j + n_ <= nz:
                        ch = np.full((n_, n_, int(rh.max()) - int(rh[i, j]) + max(2, int(round(1.2 / rv)))), BASE, np.uint8)
                        o.emit(ch, int(i), int(j), y_ + (top + int(rh[i, j])) * cell, O, a, pal)
            xml += o.xml
            m = o.m
            stats["units"] += 1
            stats["floors"] += 1 + nup
    return xml
