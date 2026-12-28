"""The railway as the data has it (2026-12-24). Until then only the rails of three kinds were drawn: the whole narrow gauge
line of a Swiss valley was missing, and no place had a platform.

ground: a bed of gravel with sleepers under every open track that does not run in a street (gen/v2_ground.py paints it).
draw: platforms at their real place and shape, the masts and the wire where the data says the line has one, and one or two
trains or trams standing on a straight piece of track. Real positions only; nothing here knows a city."""
import math

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

import voxio
from v2_common import relation_polygon, way_geom

KINDS = ("rail", "light_rail", "tram", "narrow_gauge", "funicular", "preserved")
STREETCAR = ("tram",)
C = 0.1
# platform heights over the rails' ground: what is usual there (metres)
HIGH = {"japan": 1.1, "britain": 0.9, "united states, canada": 0.3, "southern united states": 0.3}
STONE, JOINT, EDGE, LINE, YELLOW = 82, 80, 85, 86, 87                    # concrete voxels of the ground's own palette
BODY, FRAME, GLASS, DARK, TYRE, LAMP, BACK, SEAT, TRIM, ROOF = 121, 137, 3, 122, 138, 154, 155, 156, 157, 123
MAST, ARM = 139, 140
PAINT = [((176, 44, 38), (232, 230, 222)), ((44, 92, 68), (232, 226, 204)), ((38, 66, 116), (226, 228, 230)), ((206, 160, 52), (238, 234, 220)), ((196, 200, 204), (62, 74, 92))]


def under(t):
    """Not at street level: a tunnel, a cellar, a station below the ground."""
    low = lambda v: str(t.get(v, "0")).split(";")[0].strip().startswith("-")      # noqa: E731
    return t.get("tunnel", "no") != "no" or t.get("location") in ("underground", "indoor") or t.get("indoor", "no") != "no" or low("layer") or low("level")


def gauge(t):
    """Between the rails, in metres."""
    try:
        g = float(str(t.get("gauge", "")).split(";")[0]) / 1000.0
        if 0.38 <= g <= 1.7:
            return g
    except ValueError:
        pass
    return {"narrow_gauge": 1.0, "funicular": 1.0}.get(t.get("railway"), 1.435)


def tracks(area, els):
    """Every open track: its line, gauge, kind, whether a wire hangs over it, whether it runs over a bridge."""
    out = []
    for el in els:
        t = el.get("tags") or {}
        if t.get("railway") not in KINDS or el["type"] != "way" or under(t) or t.get("covered", "no") == "yes":
            continue
        g = way_geom(area, el, False)
        if g is None or g.geom_type != "LineString" or g.length < 1:
            continue
        out.append({"g": g, "gauge": gauge(t), "kind": t["railway"], "wire": t.get("electrified") == "contact_line", "deck": t.get("bridge", "no") != "no",
                    "side": bool(t.get("service"))})
    return out


def bed(D, road_poly):
    """What v2_ground paints: (gravel under the tracks beside the streets, their sleepers as short lines)."""
    lines = [r for r in D["tracks"] if r["kind"] not in STREETCAR and not r["deck"]]
    if not lines:
        return None, []
    open_ = unary_union([r["g"].buffer(r["gauge"] / 2 + 0.85, cap_style=2) for r in lines]).difference(road_poly)
    ties = []
    for r in lines:
        half = r["gauge"] / 2 + 0.45
        s = np.arange(0.3, r["g"].length, 0.7)
        p, q = shapely.line_interpolate_point(r["g"], s), shapely.line_interpolate_point(r["g"], np.minimum(s + 0.2, r["g"].length))
        x, z, x1, z1 = shapely.get_x(p), shapely.get_y(p), shapely.get_x(q), shapely.get_y(q)
        n = np.maximum(np.hypot(x1 - x, z1 - z), 1e-6)
        dx, dz = (x1 - x) / n, (z1 - z) / n
        ties += [LineString([(a - d * half, b + c * half), (a + d * half, b - c * half)]) for a, b, c, d, w in zip(x, z, dx, dz, n) if w > 0.02]
    return open_, ties


def _yaw(p, q):
    """A model that looks along +z, turned to look from p to q."""
    return math.degrees(math.atan2(q.x - p.x, q.y - p.y))


class Out:
    def __init__(self, folder):
        self.dir, self.xml, self.cells, self.done = folder / "vox", [], 0, {}

    def model(self, name, arr, pal):
        """arr[x, z, up] in 10 cm voxels."""
        if name not in self.done:
            voxio.write_vox_array(self.dir / f"rw_{name}.vox", arr[:, ::-1, :].copy(), {q: pal[q] for q in np.unique(arr).tolist() if q})
            self.done[name] = int((arr > 0).sum())
        return name

    def put(self, name, x, y, z, rot="0 0 0", more=""):
        self.cells += self.done[name]
        self.xml.append(f'<vox pos="{x:.2f} {y:.2f} {z:.2f}" rot="{rot}" file="MOD/vox/rw_{name}.vox"{more}/>')


def platforms(k, area, els, pal, play, solid, road, tr, gy, region, most):
    """The real shapes, as high over the ground as platforms are in that part of the world."""
    near = STRtree([r["g"] for r in tr]) if tr else None
    if near is None:
        return []
    rails = unary_union([r["g"].buffer(r["gauge"] / 2 + 0.75, cap_style=2) for r in tr])
    out = []
    for el in els:
        t = el.get("tags") or {}
        if el["type"] == "node" or under(t) or not (t.get("railway") == "platform" or t.get("public_transport") == "platform" and any(t.get(q) == "yes" for q in ("train", "tram", "light_rail"))):
            continue
        g = relation_polygon(area, el) if el["type"] == "relation" else way_geom(area, el)
        if g is None or g.is_empty:
            continue
        if g.geom_type not in ("Polygon", "MultiPolygon"):
            g = g.buffer(1.5, cap_style=2)
        r = tr[int(near.nearest(g))]
        if r["g"].distance(g) > 8 or r["deck"]:                        # its track runs on a bridge or somewhere else
            continue
        tram = r["kind"] in STREETCAR
        g = g.buffer(0).intersection(play.buffer(-1.0)).difference(unary_union([rails, road] + [b.buffer(0.15) for b in solid(g)]))
        try:
            h = min(1.4, max(0.1, float(str(t["height"]).split()[0])))
        except (KeyError, ValueError, IndexError):
            h = 0.2 if tram else HIGH.get(region, 0.55)
        for p in sorted(getattr(g, "geoms", [g]), key=lambda q: -q.area):
            if p.geom_type == "Polygon" and p.area > 12 and p.buffer(-0.6).area > 3 and sum(q["poly"].area for q in out) + p.area < most:
                _platform(k, p, h, pal, gy, r["g"], len(out))
                out.append({"poly": p, "high": h, "tram": tram, "track": r["g"], "name": t.get("name") or t.get("ref") or ""})
    return out


def _platform(k, p, h, pal, gy, track, i):
    x0, z0, x1, z1 = (math.floor(v / C) * C for v in p.bounds)
    # one flat plane through the ground under it: a platform does not follow every bump
    gx, gz = np.meshgrid(np.linspace(x0, x1, max(3, int((x1 - x0) / 2))), np.linspace(z0, z1, max(3, int((z1 - z0) / 2))))
    at = np.column_stack([gx.ravel(), gz.ravel()])
    at = at[shapely.contains_xy(p.buffer(0.5), at[:, 0], at[:, 1])]
    if len(at) < 4:
        at = np.array([(q.x, q.y) for q in (p.exterior.interpolate(s, True) for s in np.linspace(0, 1, 12))])
    y = np.array([gy(Point(*q)) for q in at])
    A = np.column_stack([at - at.mean(0), np.ones(len(at))])
    a, b, c = np.linalg.lstsq(A, y, rcond=None)[0] if np.ptp(y) > 0.12 else (0.0, 0.0, float(np.median(y)))
    top = lambda x, z: a * (x - at[:, 0].mean()) + b * (z - at[:, 1].mean()) + c + h      # noqa: E731
    low = float((y - (top(at[:, 0], at[:, 1]) - h)).min())                                     # the ground's deepest dip under the plane
    n = 240
    rim = p.boundary
    for ix in range(0, int(math.ceil((x1 - x0) / C)) + 1, n):
        for iz in range(0, int(math.ceil((z1 - z0) / C)) + 1, n):
            w, d = min(n, int(math.ceil((x1 - x0) / C)) + 1 - ix), min(n, int(math.ceil((z1 - z0) / C)) + 1 - iz)
            w, d = w + w % 2, d + d % 2
            X, Z = np.meshgrid(x0 + (ix + np.arange(w) + 0.5) * C, z0 + (iz + np.arange(d) + 0.5) * C, indexing="ij")
            on = shapely.contains_xy(p, X, Z)
            if not on.any():
                continue
            pts = shapely.points(X[on], Z[on])
            edge, far = np.full(X.shape, 9.0), np.full(X.shape, 99.0)
            edge[on], far[on] = shapely.distance(rim, pts), shapely.distance(track, pts)
            T = top(X, Z)
            base = math.floor((float(T[on].min()) - h + min(0.0, low) - 0.2) / C) * C
            up = np.round((T - base) / C).astype(int)
            arr = np.zeros((w, d, int(up[on].max()) + 2), np.uint8)
            top_ = np.where((np.round(X / C).astype(int) % 24 == 0) | (np.round(Z / C).astype(int) % 24 == 0), JOINT, STONE)
            top_ = np.where(edge < 0.25, EDGE, top_)
            side = far - edge < 2.6                                          # the edge the trains stop at
            top_ = np.where(side & (edge >= 0.55) & (edge < 0.85), YELLOW, top_)
            top_ = np.where(side & (edge < 0.12), LINE, top_)
            for q in range(arr.shape[2]):
                arr[:, :, q] = np.where(on & (q < up) & ((q >= up - 3) | (edge < 0.4)), STONE, 0)      # hollow under a thick slab
            ii, jj = np.nonzero(on)
            arr[ii, jj, up[ii, jj] - 1] = top_[ii, jj]
            name = k.model(f"platform_{i}_{ix // n}_{iz // n}", arr, pal)
            k.put(name, x0 + (ix + w / 2) * C, base, z0 + (iz + d / 2) * C)


def mast(k, reach):
    """A steel mast with an arm that holds the wire `reach` metres in front of it (+z), 5.6 m up."""
    r = max(12, int(round(reach / C)))
    a = np.zeros((4, 2 * r + 8, 68), np.uint8)
    m = r + 4
    a[1:3, m - 1:m + 1, :68] = MAST
    a[0:4, m - 2:m + 2, 0:3] = MAST
    a[1:3, m:m + r + 1, 58] = ARM
    for q in range(r):                                                     # the brace up to the top of the mast
        a[1, m + q, 58 + int(round((1 - q / r) * 8))] = ARM
    a[1:3, m + r - 1:m + r + 1, 56:59] = ARM
    return k.model(f"mast_{r}", a, {MAST: (118, 124, 124), ARM: (92, 96, 98)})


def wires(k, tr, gy, clear, water, most):
    """Masts beside the track, as far apart as the bends allow, and the wire from arm to arm."""
    n = masts = 0
    others = STRtree([r["g"] for r in tr])
    for r in sorted(tr, key=lambda r: r["near"]):
        if not r["wire"] or r["deck"]:
            continue
        g, s, prev = r["g"], 2.0, None
        while s < g.length and n < most:
            c, q = g.interpolate(s), g.interpolate(min(g.length, s + 0.5))
            b = g.interpolate(max(0, s - 0.5))
            w = math.hypot(q.x - b.x, q.y - b.y) or 1
            dx, dz = (q.x - b.x) / w, (q.y - b.y) / w
            spot = None
            for off in np.arange(r["gauge"] / 2 + 1.7, 6.6, 0.5):
                for sd in (1, -1):
                    p = Point(c.x - dz * off * sd, c.y + dx * off * sd)
                    if clear(p) and (water is None or not water.contains(p)) and all(tr[int(i)]["g"].distance(p) > 1.6 for i in others.query(p.buffer(1.7))):
                        spot = p, off
                        break
                if spot:
                    break
            if spot:
                p, off = spot
                y = gy(p)
                name = mast(k, off)
                off = max(12, round(off / C)) * C
                k.put(name, p.x, y, p.y, f"0 {_yaw(p, c):.1f} 0")
                masts += 1
                u = ((c.x - p.x) / p.distance(c), (c.y - p.y) / p.distance(c))
                tip = (p.x + u[0] * off, y + 5.65, p.y + u[1] * off)
                if prev:
                    d = [tip[i] - prev[i] for i in range(3)]
                    k.xml.append(f'<rope pos="{prev[0]:.2f} {prev[1]:.2f} {prev[2]:.2f}" slack="0.05" strength="30" color="0.08 0.08 0.08"><location pos="0 0 0"/>'
                                 f'<location pos="{d[0]:.2f} {d[1]:.2f} {d[2]:.2f}"/></rope>')
                    n += 1
                prev = tip
            else:
                prev = None
            step = next((v for v in (34.0, 28.0, 22.0, 17.0, 13.0) if s + v < g.length and _bow(g, s, s + v) < 0.6), 10.0)
            s += step
    return masts, n


def _bow(g, s0, s1):
    """How far the track leaves the straight line between two of its points."""
    a, b = g.interpolate(s0), g.interpolate(s1)
    ln = LineString([a, b])
    return max(ln.distance(g.interpolate(s0 + (s1 - s0) * f)) for f in (0.25, 0.5, 0.75))


def coach(k, kind, gauge_, colours, wire):
    """A streetcar or a railcar of 14 or 18 m, hollow, with seats; its nose points to +z. Not the train of any real company."""
    tram = kind in STREETCAR
    W, L, H = (24, 140, 32) if tram else (26 if gauge_ < 1.2 else 28, 180, 38)
    f = 4 if tram else 9                                                    # the floor over the rail
    a = np.zeros((W, L, H + (20 if wire else 2)), np.uint8)
    a[:, :, f:H] = BODY
    for q in range(3):                                                     # a rounded roof and nose
        a[:3 - q, :, H - 1 - q] = a[W - 3 + q:, :, H - 1 - q] = 0
        a[:3 - q, [q, L - 1 - q]] = a[W - 3 + q:, [q, L - 1 - q]] = 0
    a[:, :, H - 3:H][a[:, :, H - 3:H] > 0] = ROOF
    full = np.pad(a > 0, 1)                                                # hollow: whatever has a neighbour on every side
    core = full[1:-1, 1:-1, 1:-1].copy()
    for ax in range(3):
        for d in (-1, 1):
            core &= np.roll(full, d, ax)[1:-1, 1:-1, 1:-1]
    a[core] = 0
    belt, head = f + 10, H - 8
    skin = a > 0
    for z in range(8, L - 12, 12):                                         # windows with posts between them
        for x in (0, W - 1):
            a[x, z:z + 10, belt:head][skin[x, z:z + 10, belt:head]] = GLASS
    doors = (L // 4, 3 * L // 4 - 12)
    for z in doors:
        for x in (0, W - 1):
            a[x, z:z + 14, f + 1:head + 1] = DARK
            a[x, z + 1:z + 13, belt - 4:head] = GLASS
            a[x, z + 6:z + 8, f + 1:head] = DARK
    for z in (0, 1, L - 2, L - 1):                                         # windscreens
        a[4:-4, z, belt:head][skin[4:-4, z, belt:head]] = GLASS
    a[:, :, belt - 2:belt - 1][(a[:, :, belt - 2:belt - 1] == BODY)] = TRIM     # a stripe under the windows
    a[:, :, f + 1:f + 4][a[:, :, f + 1:f + 4] == BODY] = TRIM
    for x in (slice(3, 6), slice(W - 6, W - 3)):
        a[x, L - 1, f + 4:f + 6] = LAMP
        a[x, 0, f + 4:f + 6] = BACK
    a[5:-5, L - 1, head:head + 2] = LAMP                                     # the board that says where it goes
    a[1:-1, 1:-1, f] = FRAME
    for z in range(16, L - 20, 10):
        if any(d - 6 < z < d + 14 for d in doors):
            continue
        for x in (slice(2, 9), slice(W - 9, W - 2)):
            a[x, z:z + 4, f + 4] = SEAT
            a[x, z, f + 4:f + 10] = SEAT
            a[x, z + 1, f + 1:f + 4] = FRAME
    g = int(round(gauge_ / C / 2))
    r = 3 if tram else 4
    for c in (L // 6, L - L // 6):                                          # two bogies
        a[W // 2 - g - 1:W // 2 + g + 1, c - 9:c + 9, r - 1:f] = FRAME
        for w in (c - 7, c + 7):
            Z, U = np.meshgrid(np.arange(w - r, w + r + 1), np.arange(0, 2 * r + 1), indexing="ij")
            wheel = np.hypot(Z - w, U - r) <= r + 0.3
            for x in (W // 2 - g - 1, W // 2 - g, W // 2 + g - 1, W // 2 + g):
                part = a[x, w - r:w + r + 1, 0:2 * r + 1]
                part[wheel & (part == 0) | wheel & (np.arange(2 * r + 1)[None, :] < f)] = TYRE
    a[W // 2 - 4:W // 2 + 4, L // 2 - 14:L // 2 + 14, 2:f] = FRAME
    a[4:-4, L // 2 - 30:L // 2 - 12, H:H + 2] = ROOF                          # what sits on the roof
    if wire:                                                               # the bow that takes the current from the wire
        z, top = L // 2 + 10, a.shape[2] - 2
        for q in range(top - H + 1):
            zz = z + int(round(9 * math.sin(math.pi * q / max(1, top - H))))
            a[[W // 2 - 3, W // 2 + 2], zz, H + q] = ARM
            a[[W // 2 - 3, W // 2 + 2], min(L - 1, zz + 1), H + q] = ARM
        a[W // 2 - 7:W // 2 + 7, z:z + 2, top] = ARM
        a[W // 2 - 4:W // 2 + 4, z - 3:z + 5, H] = FRAME
    body, trim = colours
    pal = {BODY: body, TRIM: trim, ROOF: (142, 146, 148), FRAME: (52, 54, 58), GLASS: (52, 62, 70), DARK: tuple(int(v * 0.7) for v in body), TYRE: (74, 72, 70), LAMP: (238, 234, 214),
           BACK: (170, 34, 30), SEAT: (52, 78, 116), ARM: (92, 96, 98)}
    return k.model(f"{'tram' if tram else 'railcar'}_{'%02x%02x%02x' % body}_{int(gauge_ * 100)}{'w' if wire else ''}", a, pal), L * C, W * C


def trains(k, tr, plats, gy, solid, road, junc, decks, play, start, rnd, most):
    """On straight, nearly level pieces of track, most of all beside a platform, never across a street."""
    out = []
    spots = []
    for r in tr:
        L = 14.0 if r["kind"] in STREETCAR else 18.0
        if r["deck"] or r["kind"] == "funicular" or r["g"].length < L + 4:
            continue
        for s in np.arange(1.0, r["g"].length - L - 1.0, 5.0):
            a, b = r["g"].interpolate(s), r["g"].interpolate(s + L)
            m = r["g"].interpolate(s + L / 2)
            d = start.distance(m)
            if not 12 < d < 230 or _bow(r["g"], s, s + L) > 0.25:
                continue
            stop = min([p["poly"].distance(m) for p in plats] or [99])
            spots.append((d + (0 if stop < 4 else 70) + rnd.uniform(0, 12), r, a, b, m, L))
    for _, r, a, b, m, L in sorted(spots, key=lambda q: q[0]):
        if len(out) >= most:
            break
        W = 2.4 if r["kind"] in STREETCAR else 2.8
        foot = LineString([a, b]).buffer(W / 2 + 0.1, cap_style=2)
        if not play.buffer(-3).contains(foot) or any(q.intersects(foot) for q in solid(foot)) or any(q["poly"].distance(foot) < 0.02 for q in plats):
            continue
        if r["kind"] not in STREETCAR and road.intersects(foot) or junc is not None and junc.intersects(foot) or decks is not None and decks.intersects(foot):
            continue
        if any(o["foot"].distance(foot) < (25 if len(out) else 0) for o in out) or any(q["g"] is not r["g"] and 0 < q["g"].distance(foot) < 0.9 for q in tr):
            continue
        y = [gy(q) for q in (a, m, b)]
        steep = abs(y[2] - y[0]) > 0.9                                          # a loose carriage would roll away: only rack railways, and there it is fixed
        if steep and (r["kind"] != "narrow_gauge" or abs(y[2] - y[0]) > 4.5) or abs((y[0] + y[2]) / 2 - y[1]) > 0.16:
            continue
        name, l_, _ = coach(k, r["kind"], r["gauge"], PAINT[rnd.randrange(len(PAINT))], r["wire"])
        pitch = -math.degrees(math.atan2(y[2] - y[0], L))                       # nose up when the track climbs
        k.put(name, m.x, max(y[1], (y[0] + y[2]) / 2) + 0.03, m.y, f"{pitch:.2f} {_yaw(a, b):.2f} 0", "" if steep else ' prop="true"')
        out.append({"foot": foot, "kind": r["kind"]})
    return out


def draw(folder, G, play, els, area, bpolys, water, gy_at, start, rnd, region, pal, density):
    """(xml, counts, ground the trains stand on, voxels). density: gen/v2_common.many of this map."""
    tr = [dict(r, g=q, near=q.distance(start)) for r in G.get("tracks") or [] for h in [r["g"].intersection(play.buffer(-1.5))]
          for q in getattr(h, "geoms", [h]) if q.geom_type == "LineString" and q.length > 3]
    if not tr:
        return [], {}, [], 0
    k = Out(folder)
    bt = STRtree(bpolys) if bpolys else None
    solid = lambda g: [bpolys[int(i)] for i in bt.query(g.buffer(1.0))] if bt is not None else []      # noqa: E731
    road = G["road_poly"]
    gy = lambda p: gy_at(p, 0.0)      # noqa: E731
    decks = unary_union([b["g"].buffer(b["w"] / 2 + 1.0) for b in G["bridges"]]) if G.get("bridges") else None
    roofs = {id(q) for q in G.get("canopies") or []}                       # a station's roof stands over its platform, not in its place
    plats = platforms(k, area, els, pal, play, lambda g: [b for b in solid(g) if id(b) not in roofs], road, tr, gy, region, density(700, 2600))
    taken = STRtree([q["poly"] for q in plats]) if plats else None

    def clear(p):
        spot = p.buffer(0.35)
        return (play.buffer(-1).contains(p) and not road.intersects(spot) and not any(b.distance(p) < 0.5 for b in solid(spot)) and start.distance(p) > 3
                and (taken is None or not len(taken.query(spot, predicate="intersects"))) and (decks is None or not decks.intersects(spot)))
    masts, wire = wires(k, tr, gy, clear, water, density(16, 60))
    stand = trains(k, tr, plats, gy, solid, road, G.get("junctions"), decks, play, start, rnd, density(1, 3))
    return k.xml, {"platforms": len(plats), "masts": masts, "contact_wires": wire, "trains": len(stand)}, [q["foot"] for q in stand], k.cells
