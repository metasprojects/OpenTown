"""The ground that belongs to a house: fences and walls between neighbours, a gate, and what stands in a yard. The map data
has the houses and, almost everywhere, nothing at all between them (American suburbs: next to no mapped things
outside). So this part is filled in, by what is usual in that part of the world, and only where the data is empty: a mapped
fence, path, car park or park always wins. Works for any place: a row house without a garden simply gets nothing."""
import math

import shapely
from shapely.geometry import LineString, MultiPoint, Point
from shapely.ops import linemerge, unary_union
from shapely.strtree import STRtree

import mapped_models as mm
from mapped import FOOT_OF, Place, Put, lay, yaw_to

# per region: (front: look and height or None, sides and back: look and height, share of houses with a back fence, things in the yard)
US = (None, ("wood", 1.8), 0.72, "shed grill picnic trampoline hoop wheelie wheelie bed play garage tree tree bush bush")
STYLE = {
    "britain": (("brick", 1.0), ("wood", 1.8), 0.95, "shed shed washing bed picnic wheelie wheelie trampoline tree bush bush"),
    "low countries": (("hedge", 1.0), ("wood", 1.8), 0.95, "shed shed bed picnic trampoline wheelie tree bush bush"),
    "central europe": (("picket", 1.0), ("hedge", 1.5), 0.8, "shed bed bed woodpile garage picnic trampoline tree tree bush"),
    "alps": (("rail", 1.2), ("rail", 1.2), 0.45, "woodpile woodpile bed shed picnic tree tree bush"),
    "nordic": (("picket", 1.0), ("hedge", 1.5), 0.45, "shed woodpile garage bed trampoline tree tree bush"),
    "france": (("plaster", 1.0), ("hedge", 1.5), 0.85, "shed bed picnic parasol garage tree tree bush bush"),
    "portugal": (("plaster", 1.5), ("plaster", 2.0), 0.9, "parasol washing picnic bed tree bush"),
    "mediterranean": (("plaster", 1.5), ("plaster", 2.0), 0.9, "parasol washing picnic bed tree bush"),
    "north africa, middle east": (("plaster", 2.0), ("plaster", 2.0), 0.95, "washing tree"),
    "japan": (("concrete", 1.5), ("concrete", 1.5), 0.95, "washing shed bush bush bush tree"),
    "asia": (("concrete", 1.5), ("concrete", 2.0), 0.8, "washing shed bush tree"),
    "latin america": (("plaster", 2.0), ("plaster", 2.0), 0.9, "washing picnic tree bush"),
    "sub-saharan africa": (("concrete", 2.0), ("concrete", 2.0), 0.7, "washing tree tree"),
    "australia, new zealand": (None, ("wood", 1.7), 0.9, "shed washing grill trampoline picnic wheelie garage tree tree bush")}
SIZE = {"shed": 1.7, "grill": 0.7, "picnic": 1.1, "trampoline": 1.9, "hoop": 1.0, "wheelie": 0.4, "bed": 1.2, "washing": 2.3, "woodpile": 1.2, "parasol": 1.8, "play": 2.0, "garage": 3.4, "tree": 1.0, "bush": 0.6}


def cells(homes, others, aoi):
    """The land nearest to every home: [Polygon], half-way to whatever stands next to it."""
    P, who = [], []
    for i, g in enumerate(homes + others):
        e = g.exterior if g.geom_type == "Polygon" else g.convex_hull.exterior
        n = max(4, int(e.length / 2.0))
        P += [e.interpolate(j / n, normalized=True) for j in range(n)]
        who += [i] * n
    if len(P) < 4:
        return []
    P = [Point(round(q.x, 2), round(q.y, 2)) for q in P]      # points of touching houses a hair apart give broken cells
    V = [q if q.is_valid else q.buffer(0) for q in shapely.voronoi_polygons(MultiPoint(P), extend_to=aoi).geoms]
    t = STRtree(V)
    mine = [[] for _ in homes]
    for j, vi in zip(*t.query(P, predicate="within")):
        if who[j] < len(homes):
            mine[who[j]].append(V[vi])
    return [shapely.union_all(q, grid_size=0.01).buffer(0) if q else None for q in mine]


def draw(out, G, aoi, homes, others, taken, water, gy_at, kerb, start, doors, kind, rnd, lib, region="", most=600, drawn_lines=()):
    """[xml], {what: how many}, voxels. homes: outlines of the houses, the ones with a garden are found here."""
    k = mm.Models(out)
    pl = Place(G, aoi, homes + others, water if water is not None and not water.is_empty else None, gy_at, kerb, start, doors)
    put = Put(k, pl)
    for p in taken:
        pl.cells.setdefault((int(p.x // 8), int(p.y // 8)), []).append((p.x, p.y, 0.6))
    front, back, share, things = STYLE.get(region, US)
    road = G["road_poly"]
    no = [q for q in list(G.get("parks") or []) + list(G.get("lots") or []) + list(G.get("peds") or []) if not q.is_empty]
    no += [q.buffer(3) for q in G.get("rails") or []]
    nt = STRtree(no) if no else None
    order = sorted(range(len(homes)), key=lambda i: homes[i].distance(start))
    land = cells(homes, others, aoi)
    done, gardens = list(drawn_lines), 0
    for i in order:
        h = homes[i]
        if land[i] is None or len(put.xml) >= most or not pl.inner.contains(h.centroid):
            continue
        d0 = road.distance(h)
        if d0 > 45:
            continue
        near = h.buffer(17)
        g = land[i].intersection(h.buffer(15, join_style=2)).difference(road.intersection(near).buffer(2.4))
        if nt is not None:
            g = g.difference(unary_union([no[int(j)] for j in nt.query(near)]))
        if pl.water is not None:
            g = g.difference(pl.water.intersection(near).buffer(1.5))
        g = max(getattr(g, "geoms", [g]), key=lambda q: q.area if q.distance(h) < 0.5 else 0, default=None)
        if g is None or g.is_empty or g.geom_type != "Polygon" or g.area - h.area < 45:
            continue
        g = g.simplify(0.9).buffer(-0.12).buffer(0)
        if g.geom_type != "Polygon" or g.is_empty:
            continue
        gardens += 1
        face = road.intersection(h.buffer(d0 + 30)).buffer(d0 + 1.3)          # the strip between the street and the front of the house
        behind = g.difference(face)
        behind = max(getattr(behind, "geoms", [behind]), key=lambda q: q.area, default=None)
        house, i7 = h.buffer(0.15), int(abs(h.centroid.x * 7 + h.centroid.y))
        door = min(doors, key=lambda q: q.distance(h), default=None)
        door = door if door is not None and door.distance(h) < 1.5 else h.exterior.interpolate(h.exterior.project(road.boundary.interpolate(road.boundary.project(h.centroid)))) if h.geom_type == "Polygon" else h.centroid
        gate = road.boundary.interpolate(road.boundary.project(door))
        way = LineString([door, gate]).buffer(1.5, cap_style=2) if door.distance(gate) > 0.1 else door.buffer(1.5)      # nothing between the door and the street
        plans = []
        if behind is not None and not behind.is_empty and behind.geom_type == "Polygon" and behind.area > 30 and rnd.random() < share:
            plans.append((back, behind.exterior, True))
        if front is not None:
            plans.append((front, g.exterior.intersection(face), False))
        next_door = [pl.b[int(j)].buffer(0.15) for j in pl.bt.query(near)] if pl.bt is not None else []
        for (look, high), ln, is_back in plans:
            cut = [house, way, *next_door]
            if is_back:                                    # a way into the back yard, on the side of the house
                e = ln.intersection(face.buffer(0.4)).difference(house)
                e = max(getattr(e, "geoms", [e]), key=lambda q: q.length, default=None)
                if e is not None and not e.is_empty:
                    cut.append(e.interpolate(0.5, normalized=True).buffer(0.75))
            cut += [q.buffer(0.8) for q in done if q.distance(ln) < 1.0]      # the neighbour has put one up here
            ln = ln.difference(unary_union(cut))
            ln = linemerge(ln) if ln.geom_type == "MultiLineString" else ln
            for q in getattr(ln, "geoms", [ln]):
                if q.geom_type != "LineString" or q.length < 1.2:
                    continue
                done.append(q)
                for m, (ux, uz), n, lo, hi in lay(pl, q.simplify(0.25)):
                    if len(put.xml) >= most or kind(G, m.x, m.y) in (0, 1, 2, 3, 4, 5, 7):      # never on a road, a pavement, a car park or in water
                        continue
                    if any(math.hypot(m.x - x, m.y - z) < 0.5 + r for x, z, r in pl.cells.get((int(m.x // 8), int(m.y // 8)), ()) if r > 0.35):
                        continue
                    yaw = math.degrees(math.atan2(-uz, ux))
                    if look == "hedge":
                        name, y = mm.hedge(k, high, n, i7 % 2), lo - 0.2
                    elif look in ("brick", "plaster", "concrete", "stone"):
                        name, y = mm.wall(k, look, high, n, i7 % 2), lo - FOOT_OF
                    else:
                        name, y = mm.fence(k, look, high, n), lo - FOOT_OF
                    put.add(name, m, yaw, y=y, what="garden hedges" if look == "hedge" else "garden walls" if look in ("brick", "plaster", "concrete", "stone") else "garden fences")
                    for s in range(max(1, int(n / 2))):
                        t = -n / 2 + 1 + 2 * s if n >= 2 else 0
                        pl.cells.setdefault((int((m.x + ux * t) // 8), int((m.y + uz * t) // 8)), []).append((m.x + ux * t, m.y + uz * t, 0.3))
        # what stands in the yard: a few things, most of them near the start
        yard = behind if behind is not None and not behind.is_empty and behind.area > 25 else g
        yard = yard.difference(house.buffer(0.3)).buffer(-0.3)
        if region in ("", "united states, canada") and front is None and rnd.random() < 0.7:
            q = gate
            u = (door.x - gate.x, door.y - gate.y)
            L = math.hypot(*u) or 1
            for side in (2.2, -2.2, 3.4, -3.4):
                p = Point(q.x + u[0] / L * 0.5 - u[1] / L * side, q.y + u[1] / L * 0.5 + u[0] / L * side)
                if pl.clear(p, 0.2, gap=0.1):
                    put.add(mm.mailbox(k, i7), p, yaw_to(Point(0, 0), Point(-u[0], -u[1])), r=0.25, what="letter boxes at the kerb", take=True)
                    break
        if yard.is_empty:
            continue
        n_things = max(2, min(6, int(yard.area / 38)))
        pick = [q for q in rnd.sample(things.split(), len(things.split()))][:n_things]
        x0, z0, x1, z1 = yard.bounds
        for what in pick:
            if len(put.xml) >= most:
                break
            r = SIZE[what]
            for _ in range(14):
                p = Point(rnd.uniform(x0, x1), rnd.uniform(z0, z1))
                w = pl.wall(p)
                if not yard.contains(p) or yard.boundary.distance(p) < r * 0.8 or (what in ("tree", "trampoline") and w and w[0] < 3) or way.distance(p) < r or not pl.clear(p, r, 0.1):
                    continue
                e = yard.exterior.interpolate(yard.exterior.project(p)) if yard.geom_type == "Polygon" else p
                thing(k, pl, put, lib, what, p, yaw_to(e, p) if p.distance(e) > 0.05 else 0.0, r, rnd, i7)
                break
    return put.xml, put.n, put.cells, gardens


def thing(k, pl, put, lib, what, p, yaw, r, rnd, i):
    if what == "tree":
        put.raw("BUILT-IN/vox/nature/tree/" + rnd.choice(("tree_small", "tree_birch", "tree_medium", "tree_blossom")) + ".vox", p, rnd.uniform(0, 360), pl.gy(p), 1.0, "garden trees")
    elif what == "bush":
        put.raw(f"BUILT-IN/vox/nature/bush/bush{rnd.randint(1, 7)}.vox", p, rnd.uniform(0, 360), pl.gy(p), 0.6, "bushes")
    elif what == "wheelie":
        import street
        from mapped import _AsKit
        put.add(street.wheelie(_AsKit(k), i % 3), p, yaw, r=r, what="wheelie bins", take=True)
    elif what == "play":
        put.add(mm.play(k, rnd.choice(("swing", "slide", "sand"))), p, yaw, r=r, what="play things", take=True)
    else:
        make = {"shed": lambda: mm.shed(k, i), "grill": lambda: mm.grill(k), "picnic": lambda: mm.picnic(k), "trampoline": lambda: mm.trampoline(k), "hoop": lambda: mm.goal(k, "hoop"), "bed": lambda: mm.bed(k, i),
                "washing": lambda: mm.washing(k), "woodpile": lambda: mm.woodpile(k), "parasol": lambda: mm.parasol(k, i), "garage": lambda: mm.garage(k, i)}[what]
        ys = [pl.gy(Point(p.x + a * r * 0.7, p.y + b * r * 0.7)) for a in (-1, 1) for b in (-1, 1)]
        if max(ys) - min(ys) > 0.5:
            return
        put.add(make(), p, yaw + rnd.uniform(-6, 6), y=min(ys), r=r, what={"hoop": "hoops", "bed": "raised beds", "washing": "washing lines", "woodpile": "wood piles", "picnic": "picnic tables"}.get(what, what + "s"), take=True)
