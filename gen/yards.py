"""What stands on big paved areas: shipping containers on docks and quays, marked bays with parked cars on parking lots,
and the rim around a miniature. Real metres are turned into game metres by the caller's scale."""
import math
import re

import numpy as np
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union
from shapely.strtree import STRtree

import voxio
import v2_ground

METAL = {121: (150, 52, 40), 122: (128, 42, 34), 123: (44, 84, 128), 124: (36, 70, 108), 125: (58, 104, 74), 126: (48, 88, 62),
         127: (176, 116, 44), 128: (150, 98, 36), 129: (150, 152, 150), 130: (126, 128, 126), 131: (92, 54, 44), 132: (76, 44, 36),
         133: (60, 62, 64)}


def _axis(poly):
    """Direction of the longest side of the smallest box around it."""
    c = list(poly.minimum_rotated_rectangle.exterior.coords)
    a, b = max(zip(c, c[1:]), key=lambda s: math.dist(*s))
    n = math.dist(a, b) or 1.0
    return (b[0] - a[0]) / n, (b[1] - a[1]) / n


def _polys(g):
    return [p for p in (getattr(g, "geoms", None) or [g]) if p.geom_type == "Polygon" and not p.is_empty]


def _slots(poly, ux, uz, nu, nv):
    """(u, v) -> world for a grid laid over the polygon along (ux, uz): yields its extent and the turning function."""
    pts = [(x * ux + z * uz, -x * uz + z * ux) for x, z in poly.exterior.coords]
    us, vs = [p[0] for p in pts], [p[1] for p in pts]
    return min(us), max(us), min(vs), max(vs), lambda u, v: (u * ux - v * uz, u * uz + v * ux)


def bays(lots, blocked, m):
    """Parking bays: (lines to paint [(p, q)], places [(Point, yaw)]). blocked: buildings and roads; m: real m -> game m."""
    lines, spots = [], []
    for lot in lots:
        free = lot.buffer(-m(0.8)) if blocked is None else lot.buffer(-m(0.8)).difference(blocked)
        for p in _polys(free):
            if p.area < m(1) ** 2 * 350:
                continue
            ux, uz = _axis(p)
            u0, u1, v0, v1, w = _slots(p, ux, uz, 0, 0)
            dep, aisle, wide = m(5.0), m(6.2), m(2.7)
            v, side = v0 + m(0.3), 1
            while v + dep <= v1:
                run = np.arange(u0 + m(0.5), u1 - wide, wide)
                ok = [p.contains(Polygon([w(u, v), w(u + wide, v), w(u + wide, v + dep), w(u, v + dep)])) for u in run]
                for k, u in enumerate(run):
                    if ok[k]:
                        lines.append((w(u, v), w(u, v + dep)))
                        if k + 1 == len(run) or not ok[k + 1]:
                            lines.append((w(u + wide, v), w(u + wide, v + dep)))
                        c = w(u + wide / 2, v + dep / 2)
                        # a car's front is its -z: nose to the end of the bay
                        dx, dz = (-uz * -side, ux * -side)
                        spots.append((Point(c), math.degrees(math.atan2(-dx, -dz))))
                v += dep + (aisle if side == 1 else 0.0)
                side = -side
    return lines, spots


def type_at(G):
    """Ground type under a point, from the finest layer that covers it."""
    def at(x, z):
        for L in G["layer_maps"]:
            if max(abs(x), abs(z)) < L["outer"]:
                n = L["typ"].shape[0]
                return int(L["typ"][min(n - 1, int((z + L["outer"]) / L["c"])), min(n - 1, int((x + L["outer"]) / L["c"]))])
        return 0
    return at


def containers(out, G, aoi, bpolys, m, scale, gy_at, rnd, limit=160):
    """Rows of container stacks in ports, a few on other bare quays by the sea (never by a river or in a village)."""
    water, at = G["water"], type_at(G)
    solid = [G["road_poly"].buffer(m(3)), *(b.buffer(m(4)) for b in bpolys), *(r.buffer(m(3)) for r in G["rails"])]
    solid += [p.buffer(m(1)) for p in list(G["parks"]) + list(G["peds"]) + list(G["lots"])]
    if water is not None:
        solid.append(water.buffer(m(4)))
    solid = unary_union(solid)
    regions = [(q, 0.75) for w in ([unary_union(G["ports"])] if G["ports"] else []) for q in _polys(w.intersection(aoi.buffer(-m(8))).difference(solid))]
    if water is not None and G["stats"].get("water_beyond"):              # the sea reaches the map: a river bank is no quay
        step, cells = m(4.0), []
        shore = water.buffer(m(70)).intersection(aoi.buffer(-m(8))).difference(solid)
        for q in _polys(shore):
            x0, z0, x1, z1 = q.bounds
            for x in np.arange(x0, x1, step):
                for z in np.arange(z0, z1, step):
                    if at(x + step / 2, z + step / 2) == v2_ground.YARD:
                        cells.append(box(x, z, x + step, z + step))
        quay = unary_union(cells).intersection(shore) if cells else None
        if quay is not None and G["works"]:
            quay = quay.difference(unary_union(G["works"]))
        regions += [(q, 0.4) for q in (_polys(quay.buffer(-m(8)).buffer(m(8))) if quay is not None else [])]
    regions = [(q, share) for q, share in regions if q.area > m(1) ** 2 * 1800]
    if not regions:
        return [], 0
    # stacks of one to three, solid colours a level, ribbed sides, doors at one end
    models = []
    vx = 0.1                                               # the only voxel that is solid in the game
    L_, W_, H_ = (max(2, int(round(m(v) / vx / 2)) * 2) for v in (12.2, 2.44, 2.6))
    for k in range(9):
        n = 1 + k % 3
        a = np.zeros((L_, W_, H_ * n), np.uint8)
        for lv in range(n):
            c = 121 + 2 * rnd.randrange(6)
            z0, z1 = lv * H_, (lv + 1) * H_
            a[:, :, z0:z1] = c
            if L_ > 60:
                a[::4, [0, -1], z0 + 2:z1 - 2] = c + 1; a[1::4, [0, -1], z0 + 2:z1 - 2] = c + 1        # ribs
                a[0, W_ // 2 - 1:W_ // 2 + 1, z0 + 1:z1 - 1] = 133                                      # door gap
                a[1:-1, 1:-1, z0 + 1:z1 - 1] = 0                                                        # hollow
        voxio.write_vox_array(out / "vox" / f"stack_{k}.vox", a, METAL)
        models.append(f"stack_{k}.vox")
    xml = []
    blocks = []                                            # every place for a block of 4 x 4, then a random pick over the whole yard
    long, wide, lane = m(12.8), m(2.7), m(11.0)
    for q, share in regions:
        ux, uz = _axis(q)
        u0, u1, v0, v1, w = _slots(q, ux, uz, 0, 0)
        yaw = -math.degrees(math.atan2(uz, ux))
        blocks += [(q, w, yaw, u, v) for v in np.arange(v0 + m(2), v1 - wide, 4 * wide + lane)
                   for u in np.arange(u0 + m(2), u1 - long, 4 * long + lane) if rnd.random() < share]
    rnd.shuffle(blocks)
    for q, w, yaw, u, v in blocks:
        for i in range(4):
            for j in range(4):
                a, b = u + i * long, v + j * wide
                if len(xml) >= limit or rnd.random() < 0.18:
                    continue
                f = Polygon([w(a, b), w(a + long, b), w(a + long, b + wide), w(a, b + wide)])
                if q.contains(f):
                    y = min(gy_at(Point(p)) for p in list(f.exterior.coords)[:4])
                    xml.append(f'<vox pos="{f.centroid.x:.2f} {y:.2f} {f.centroid.y:.2f}" rot="0 {yaw:.1f} 0" file="MOD/vox/{rnd.choice(models)}"/>')
    return xml, len(xml)


# The game's own machines and boats, by reference like the parked cars. What they cover at yaw 0, measured on the models on
# 2026-12-23 (x from, x to, z from, z to, height; the front is -z).
MACHINES = {"land/frontloader_yellow": (-1.5, 1.5, -5.2, 3.5, 5.0), "land/excavator_big_yellow": (-2.1, 2.1, -9.8, 3.2, 7.5),
            "land/crane_medium_yellow": (-1.3, 1.3, -5.6, 2.5, 8.0), "land/dumptruck_yellow": (-1.3, 1.3, -3.0, 4.1, 2.8),
            "land/semitruck_us_propane": (-1.4, 1.4, -4.7, 13.2, 3.9), "land/crane_big_yellow": (-2.4, 2.4, -7.9, 5.6, 4.2),
            "land/excavator_medium_yellow": (-1.3, 1.3, -4.3, 4.3, 4.0), "land/telehandler_blue": (-0.9, 0.9, -3.8, 1.7, 2.1),
            "land/skylift_green": (-0.9, 0.9, -3.5, 1.5, 5.2),
            "sea/fishingboat_medium_white_blue": (-2.8, 2.6, -6.2, 4.9, 4.7), "sea/speedboat_white": (-1.8, 1.9, -6.1, 6.4, 3.0),
            "sea/yacht_medium_white": (-2.4, 3.7, -10.9, 15.6, 9.2), "sea/motorboat_small_blue_light": (-1.1, 1.2, -2.7, 2.5, 1.2),
            "sea/leisureboat_wood_brown": (-1.2, 1.1, -3.8, 3.7, 1.4)}
HEAVY_HOMES = ["land/excavator_medium_yellow", "land/telehandler_blue"]                         # no fuel tanker among family homes
HEAVY = ["land/frontloader_yellow", "land/excavator_big_yellow", "land/crane_medium_yellow", "land/semitruck_us_propane",
         "land/dumptruck_yellow", "land/crane_big_yellow", "land/excavator_medium_yellow", "land/telehandler_blue", "land/skylift_green"]
BOATS = ["sea/speedboat_white", "sea/fishingboat_medium_white_blue", "sea/motorboat_small_blue_light", "sea/yacht_medium_white", "sea/leisureboat_wood_brown"]


def footprint(name, c, yaw, grow=0.0):
    """The ground a machine covers when its origin stands at c, turned by yaw."""
    x0, x1, z0, z1, _ = MACHINES[name]
    ca, sa = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    return Polygon([(c.x + x * ca + z * sa, c.y - x * sa + z * ca) for x, z in
                    ((x0 - grow, z0 - grow), (x1 + grow, z0 - grow), (x1 + grow, z1 + grow), (x0 - grow, z1 + grow))])


def machines(G, aoi, bpolys, btree, trees, start, gy_at, water, water_y, left, rnd, heavy=6, boats=4, near=150.0, bed=None, homes=False):
    """Things to break the place with: heavy machines at the kerb (or on a car park) near the start, boats off the nearest shore.
    Only where they really fit: on the street with a lane left free, level, clear of corners, crossings, houses and trees.
    Returns ([(prefab, x, y, z, yaw)], [their ground])."""
    road, junc, out, taken = G["road_poly"], G.get("junctions"), [], []
    decks = unary_union([b["g"].buffer(b["w"] / 2 + 1.0) for b in G.get("bridges") or []]) if G.get("bridges") else None
    inner = aoi.buffer(-6)

    def fits(name, c, yaw, on):
        f = footprint(name, c, yaw)
        if not on.contains(f) or not inner.contains(f) or any(f.distance(q) < 5.0 for q in taken) or any(f.distance(d["zone"]) < 2.5 for d in G.get("digs") or []):
            return None
        if any(o is not None and o.distance(f) < d for o, d in ((junc, 1.5), (decks, 1.0))) or any(f.distance(x) < 4.0 for x in G["crossings"]):
            return None
        if btree is not None and any(bpolys[int(i)].distance(f) < 1.0 for i in btree.query(f.buffer(1.5))):
            return None
        if any(f.distance(t) < 2.6 for t in trees):                        # under a crown it would start inside the branches
            return None
        ys = [gy_at(Point(q)) for q in list(f.exterior.coords)[:4]] + [gy_at(c)]
        return f if max(ys) - min(ys) < 0.45 else None

    spots = []                                                             # (how far, where, yaw, ground it may use, street or None)
    for r in G["roads"]:
        if r["cls"] not in ("primary", "secondary", "tertiary", "residential", "unclassified", "living_street", "service") or r["g"].distance(start) > near:
            continue
        for s in np.arange(3.0, r["g"].length - 3.0, 3.0):
            p, q = r["g"].interpolate(s), r["g"].interpolate(min(r["g"].length, s + 0.5))
            if p.distance(start) < near:
                spots.append((p.distance(start), p, (q.x - p.x, q.y - p.y), r))
    for lot in G["lots"]:
        if lot.distance(start) > near:
            continue
        ux, uz = _axis(lot)
        x0, z0, x1, z1 = lot.bounds
        spots += [(Point(x, z).distance(start), Point(x, z), d, lot) for x in np.arange(x0, x1, 4.0) for z in np.arange(z0, z1, 4.0)
                  if lot.contains(Point(x, z)) for d in ((ux, uz), (-uz, ux))]
    spots.sort(key=lambda t: abs(t[0] - 32.0))                             # in sight of the start, not on top of it
    for name in HEAVY_HOMES if homes else HEAVY:
        if len(out) >= heavy:
            break
        x0, x1 = MACHINES[name][:2]
        for dist, p, (dx, dz), r in spots:
            n = math.hypot(dx, dz) or 1.0
            dx, dz = dx / n, dz / n
            if dist < 14.0 or any(p.distance(q.centroid) < 16.0 for q in taken):       # spread over the streets, not one convoy
                continue
            if isinstance(r, dict):
                if r["w"] < x1 - x0 + 5.0:                                 # a lane stays free
                    continue
                for side in (1, -1):
                    off = r["w"] / 2 - 0.45 - (x1 - x0) / 2
                    c = Point(p.x - dz * off * side, p.y + dx * off * side)
                    rev = (side < 0) != left and not r["oneway"]
                    yaw = math.degrees(math.atan2(dx, dz) if rev else math.atan2(-dx, -dz))
                    f = fits(name, c, yaw, road)
                    if f is not None:
                        break
            else:
                c, yaw = p, math.degrees(math.atan2(-dx, -dz))
                f = fits(name, c, yaw, r)
            if f is not None:
                out.append((name, c.x, gy_at(c, 0.1) + 0.05, c.y, yaw)); taken.append(f)
                break
    if water is None or water.is_empty or not boats:
        return out, taken
    deep = water.intersection(inner)
    for solid in (G.get("piers"), decks):
        if solid is not None and not solid.is_empty:
            deep = deep.difference(solid.buffer(2.0))
    edges = sorted((g for q in _polys(deep) for d in (4.5, 6.0, 9.0, 14.0, 20.0) for g in _polys(q.buffer(-d))), key=lambda g: g.distance(start))
    berth = []
    for g in edges:
        ring = g.exterior
        for s in np.arange(0.0, ring.length, 6.0):
            p, q = ring.interpolate(s), ring.interpolate((s + 1.0) % ring.length)
            berth.append((p.distance(start), p, math.degrees(math.atan2(-(q.x - p.x), -(q.y - p.y)))))
    berth.sort(key=lambda t: t[0])
    n = 0
    for name in BOATS:
        if n >= boats:
            break
        for _, p, yaw in berth:
            f = footprint(name, p, yaw, 1.2)
            if (deep.contains(f) and not any(f.distance(q) < 5.0 for q in taken)
                    and all((bed or gy_at)(Point(q)) <= water_y - (0.6 if "small" in name or "leisure" in name else 0.9) for q in [*list(f.exterior.coords)[:4], (p.x, p.y)])):      # no beach under the keel
                out.append((name, p.x, water_y, p.y, yaw)); taken.append(f); n += 1
                break
    return out, taken


def standing(xml, gy_at, over=2.4):
    """Points of the placed things that stand on the ground. Roof trim, awnings and roof gear hang over the pavement in plan
    view: taken as obstacles they left no room for a single cafe table along any house."""
    out = []
    for line in xml:
        m = re.search(r'pos="([-\d.]+) ([-\d.]+) ([-\d.]+)"', line)
        if m and float(m[2]) < gy_at(Point(float(m[1]), float(m[3]))) + over:
            out.append(Point(float(m[1]), float(m[3])))
    return out


def ground_kind(G, x, z):
    """What the ground is made of at a point (v2_ground's numbers: 3 sidewalk, 5 brick or stone square, 8 paved lot), or None."""
    d = max(abs(x), abs(z))
    for L in G.get("layer_maps") or []:
        if L["inner"] < d <= L["lim"] + 1e-6:
            i, j = int((x + L["outer"]) / L["c"]), int((z + L["outer"]) / L["c"])
            return int(L["typ"][j, i]) if 0 <= j < L["typ"].shape[0] and 0 <= i < L["typ"].shape[1] else None
    return None


def parasol_table(out):
    """A round cafe table under a parasol, in four colours (our own model: one shape a table)."""
    names = []
    for k, (a, b) in enumerate((((38, 78, 60), (222, 214, 196)), ((226, 218, 200), (200, 186, 160)), ((140, 44, 36), (222, 214, 196)), ((36, 52, 86), (222, 214, 196)))):
        arr = np.zeros((24, 24, 26), np.uint8)
        X, Y = np.meshgrid(np.arange(24) - 11.5, np.arange(24) - 11.5, indexing="ij")
        r, sector = np.hypot(X, Y), np.floor((np.arctan2(Y, X) + math.pi) / (math.pi / 4)).astype(int) % 2
        arr[..., 7][r < 4.6] = 57                                                  # table top, its foot, the pole
        arr[..., 0][r < 2.6] = 121
        arr[11:13, 11:13, 0:25] = 121
        for d in range(4):                                                         # the canopy: a flat cone
            on = (r >= 12 - 3 * (d + 1)) & (r < 12 - 3 * d) if d < 3 else r < 3
            arr[..., 21 + d][on] = np.where(sector, 105, 106)[on]
        name = f"parasol_{k}.vox"
        voxio.write_vox_array(out / "vox" / name, arr, {57: (120, 84, 56), 121: (58, 60, 62), 105: a, 106: b})
        names.append(name)
    return names


def lamps(G, aoi, bpolys, btree, trees, gap=27.0, most=90):
    """Street lamps where the map data has none (all of Lisbon): in turns on both sides of the streets, 60 cm behind the kerb."""
    inner, junc, out = aoi.buffer(-3), G.get("junctions"), []
    near = STRtree(trees) if trees else None
    for r in G["roads"]:
        if r["cls"] not in ("primary", "secondary", "tertiary", "residential", "unclassified", "living_street"):
            continue
        s, side = min(8.0, r["g"].length / 2), 1
        while s < r["g"].length and len(out) < most:
            p, q = r["g"].interpolate(s), r["g"].interpolate(min(r["g"].length, s + 0.5))
            dx, dz = q.x - p.x, q.y - p.y
            n = math.hypot(dx, dz) or 1.0
            for k in (side, -side):
                c = Point(p.x - dz / n * (r["w"] / 2 + 0.6) * k, p.y + dx / n * (r["w"] / 2 + 0.6) * k)
                if (inner.contains(c) and G["road_poly"].distance(c) >= 0.4 and ground_kind(G, c.x, c.y) in (3, 5, 8) and (junc is None or junc.distance(c) > 0.8)
                        and (btree is None or not any(bpolys[int(i)].distance(c) < 0.9 for i in btree.query(c.buffer(0.9))))
                        and (near is None or not len(near.query(c.buffer(2.0)))) and all(c.distance(x) > 3.0 for x in G["crossings"])
                        and all(c.distance(o) > gap * 0.55 for o in out)):
                    out.append(c); side = -k; s += gap
                    break
            else:
                s += 3.0
    return out


# metres between street trees where nobody mapped any, and how sure one stands there: homes, shopping streets
TREES = {"japan": (30, 0.25, 0.3), "north africa, middle east": (26, 0.35, 0.3), "portugal": (18, 0.4, 0.45), "mediterranean": (16, 0.45, 0.5), "sub-saharan africa": (22, 0.5, 0.35)}


def trees(G, aoi, bpolys, btree, have, start, region, rnd, most=170):
    """Trees where the map data has none, which is most of the world: ([along streets], [islands in parking lots: (place, yaw)]).
    A street with even a few mapped trees is left as it was mapped. Narrow old lanes get none: there is no room for one."""
    inner, junc, road = aoi.buffer(-3), G.get("junctions"), G["road_poly"]
    known = STRtree(have) if have else None
    gap, home, shop = TREES.get(region, (15, 0.6, 0.45))
    spots = []
    for r in G["roads"]:
        if r["cls"] not in ("primary", "secondary", "tertiary", "residential", "unclassified", "living_street") or r["g"].length < 15:
            continue
        if known is not None and len(known.query(r["g"].buffer(r["w"] / 2 + 6), predicate="contains")) > r["g"].length / 60:
            continue
        for side in (-1, 1):
            s = rnd.uniform(4, gap)
            while s < r["g"].length - 2:
                p, q = r["g"].interpolate(s), r["g"].interpolate(min(r["g"].length, s + 0.5))
                dx, dz = q.x - p.x, q.y - p.y
                n = math.hypot(dx, dz) or 1.0
                s += gap * rnd.uniform(0.8, 1.3)
                if rnd.random() > (home if r["cls"] in ("residential", "living_street", "unclassified") else shop):
                    continue
                for off in (1.5, 2.6, 4.2):
                    c = Point(p.x - dz / n * (r["w"] / 2 + off) * side, p.y + dx / n * (r["w"] / 2 + off) * side)
                    if (inner.contains(c) and road.distance(c) >= 1.0 and ground_kind(G, c.x, c.y) in (3, 5, 6, 8) and (junc is None or junc.distance(c) > 5)
                            and (btree is None or not any(bpolys[int(i)].distance(c) < 2.9 for i in btree.query(c.buffer(2.9))))
                            and (known is None or not len(known.query(c.buffer(6.0)))) and all(c.distance(x) > 5.0 for x in G["crossings"])):
                        spots.append(c)
                        break
    out = []
    for c in sorted(spots, key=lambda c: c.distance(start)):
        if len(out) >= most:
            break
        if all(c.distance(o) > gap * 0.55 for o in out):
            out.append(c)
    isles = []
    for c, yaw in sorted(G["bays"], key=lambda q: q[0].distance(start)):
        if len(isles) >= most // 4:
            break
        if inner.contains(c) and all(c.distance(o) > 21 for o, _ in isles) and all(c.distance(o) > 7 for o in out) and (known is None or not len(known.query(c.buffer(8.0)))):
            isles.append((c, yaw))
    return out, isles


def pavement(G, aoi, bpolys, btree, trees, taken, start, rnd, near=170.0, planters=70, cafes=26):
    """Wide pavements were bare concrete. Returns ([(x, z, yaw)] for planters in a line along the kerb, [(x, z, yaw)] for
    cafe tables in front of the houses). Everywhere at least 2 m stay free to walk, corners and crossings stay open."""
    road, junc = G["road_poly"], G.get("junctions")
    inner, used, green, seats = aoi.buffer(-4), list(taken), [], []
    things = STRtree(trees) if trees else None                                     # trees, lamps, signals, hydrants, signs

    def ok(p, r, wall, kinds=(3, 5)):
        if not inner.contains(p) or road.distance(p) < r + 0.35 or (junc is not None and junc.distance(p) < r + 3.0):
            return False
        if any(ground_kind(G, p.x + dx * r, p.y + dz * r) not in kinds for dx in (-1, 0, 1) for dz in (-1, 0, 1)):
            return False
        if btree is not None and any(bpolys[int(i)].distance(p) < wall for i in btree.query(p.buffer(wall))):
            return False
        return (all(p.distance(c) > r + 3.0 for c in G["crossings"]) and (things is None or not len(things.query(p.buffer(r + 1.0))))
                and all(p.distance(u) > r + 1.5 for u in used))

    lines = sorted((r for r in G["roads"] if r["cls"] in ("primary", "secondary", "tertiary", "residential", "unclassified", "living_street")
                    and r["g"].distance(start) < near), key=lambda r: r["g"].distance(start))
    for r in lines:
        for side in (1, -1):
            s = rnd.uniform(4, 10)
            while s < r["g"].length - 3 and len(green) < planters:
                p, q = r["g"].interpolate(s), r["g"].interpolate(min(r["g"].length, s + 0.5))
                dx, dz = q.x - p.x, q.y - p.y
                n = math.hypot(dx, dz) or 1.0
                off = r["w"] / 2 + 1.75
                c = Point(p.x - dz / n * off * side, p.y + dx / n * off * side)
                if ok(c, 1.1, 3.4):
                    green.append((c.x, c.y, math.degrees(math.atan2(-dz, dx)))); used.append(c.buffer(1.0)); s += rnd.uniform(9, 15)
                else:
                    s += 2.0
    order = sorted((b for b in bpolys if b.geom_type == "Polygon" and b.distance(start) < near * 0.7), key=lambda b: b.distance(start))
    for b in order:
        ring, s, here = b.exterior, rnd.uniform(1, 5), 0
        while s < ring.length - 2 and len(seats) < cafes and here < 3:
            p, q = ring.interpolate(s), ring.interpolate(s + 0.5)
            dx, dz = q.x - p.x, q.y - p.y
            n = math.hypot(dx, dz) or 1.0
            for side in (1, -1):
                c = Point(p.x - dz / n * 2.1 * side, p.y + dx / n * 2.1 * side)
                if not b.contains(c) and 3.0 < road.distance(c) < 9.0 and ok(c, 1.0, 1.9, (3, 5, 8)):      # 8: the paved lot between sidewalk and wall
                    seats.append((c.x, c.y, math.degrees(math.atan2(-dz, dx)))); used.append(c.buffer(0.9)); here += 1; s += rnd.uniform(3.0, 6.0)
                    break
            s += 1.5
    return green, seats


def rim(out, edge, water, gy_at):
    """A miniature stands on a base: a plain dark board around its land edge, just above the ground, so the model does not
    end in a torn cut. The sea side stays open."""
    xml, n = [], 0
    pts = list(edge.exterior.coords)
    for a, b in zip(pts, pts[1:]):
        L = math.dist(a, b)
        k = max(1, int(math.ceil(L / 12.0)))
        for i in range(k):
            p, q = (tuple(a[j] + (b[j] - a[j]) * t for j in (0, 1)) for t in (i / k, (i + 1) / k))
            c = Point((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
            on = [Point(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t) for t in (0.02, 0.25, 0.5, 0.75, 0.98)]
            if water is not None and sum(water.contains(o) for o in on) >= 3:
                continue
            ys = [gy_at(o, 0.0) for o in on]
            lo, hi = min(ys) - 3.0, max(ys) + 0.6
            nx, h = max(2, int(math.ceil(math.dist(p, q) / 0.1 / 2)) * 2 + 4), min(256, int(math.ceil((hi - lo) / 0.1 / 2)) * 2)
            nx = min(256, nx)
            arr = np.full((nx, 4, h), 57, np.uint8)
            arr[:, :, -2:] = 58
            name = f"rim_{n}.vox"
            voxio.write_vox_array(out / "vox" / name, arr, {57: (46, 36, 28), 58: (74, 58, 44)})
            yaw = -math.degrees(math.atan2(q[1] - p[1], q[0] - p[0]))
            xml.append(f'<vox pos="{c.x:.2f} {hi - h * 0.1:.2f} {c.y:.2f}" rot="0 {yaw:.1f} 0" file="MOD/vox/{name}"/>')
            n += 1
    return xml, n
