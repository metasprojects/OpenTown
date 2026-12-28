"""Everything the map data places outside the houses, drawn where it really is. Walls, fences, hedges, gates, tanks, pipelines, towers, cranes, statues, fountains, murals, boards,
machines, playgrounds, goals, signs, crossings of the railway, what grows in woods and fields, what lies on a beach.

draw() reads the raw map elements of any place; nothing here knows a city. Real positions first. Only three things are
filled in: what stands inside a mapped playground, wood, field or beach, because the data gives the area and not the things.
COVERS says which tags are drawn here or elsewhere in the generator: tools/census.py checks the data of ten places against it."""
import math

import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

import mapped_models as mm
from v2_common import relation_polygon, way_geom

FOOT_OF = mm.FOOT
LINES = ("wall", "retaining_wall", "city_wall", "fence", "hedge", "guard_rail", "jersey_barrier", "handrail", "railing")
GATES = ("gate", "swing_gate", "lift_gate", "entrance", "kissing_gate", "sally_port", "stile", "sliding_gate", "opening", "toll_booth")
WALKS = ("footway", "path", "steps", "pedestrian", "cycleway", "service", "residential", "living_street", "unclassified", "tertiary", "secondary", "primary", "track", "corridor")
POINTS = {                                                # (key, value) -> what
    ("man_made", "surveillance"): "camera", ("tourism", "artwork"): "art", ("historic", "memorial"): "memorial", ("historic", "monument"): "memorial",
    ("man_made", "obelisk"): "memorial", ("historic", "wayside_cross"): "cross", ("historic", "wayside_shrine"): "cross", ("man_made", "cross"): "cross",
    ("amenity", "fountain"): "fountain", ("amenity", "drinking_water"): "tap", ("man_made", "water_tap"): "tap", ("man_made", "water_well"): "tap",
    ("amenity", "vending_machine"): "vending", ("amenity", "recycling"): "recycling", ("tourism", "information"): "info", ("tourism", "viewpoint"): "binocular",
    ("man_made", "flagpole"): "flag", ("amenity", "clock"): "clock", ("amenity", "charging_station"): "charger", ("man_made", "charge_point"): "charger",
    ("amenity", "telephone"): "phone", ("emergency", "phone"): "phone", ("amenity", "atm"): "atm", ("amenity", "toilets"): "toilet", ("amenity", "shelter"): "hut",
    ("leisure", "picnic_table"): "picnic", ("tourism", "picnic_site"): "picnic", ("leisure", "firepit"): "firepit", ("amenity", "bbq"): "firepit",
    ("man_made", "storage_tank"): "tank", ("man_made", "silo"): "silo", ("man_made", "water_tower"): "watertower", ("man_made", "chimney"): "chimney",
    ("man_made", "mast"): "mast", ("man_made", "tower"): "mast", ("man_made", "communications_tower"): "mast", ("man_made", "antenna"): "mast",
    ("man_made", "crane"): "crane", ("man_made", "gantry"): "gantry", ("man_made", "street_cabinet"): "cabinet", ("power", "tower"): "pylon", ("power", "pole"): "pole",
    ("man_made", "utility_pole"): "pole", ("power", "substation"): "substation", ("power", "transformer"): "substation",
    ("railway", "subway_entrance"): "metro", ("highway", "elevator"): "lift", ("railway", "buffer_stop"): "buffer", ("railway", "signal"): "railsignal",
    ("railway", "level_crossing"): "crossbuck", ("highway", "stop"): "stop", ("highway", "give_way"): "yield", ("barrier", "lift_gate"): "liftgate",
    ("barrier", "swing_gate"): "liftgate", ("amenity", "parking_entrance"): "liftgate", ("amenity", "fuel"): "fuel", ("advertising", "billboard"): "billboard",
    ("advertising", "board"): "billboard", ("leisure", "playground"): "playground", ("leisure", "pitch"): "pitch", ("leisure", "swimming_pool"): "pool",
    ("natural", "rock"): "rock", ("natural", "stone"): "rock", ("natural", "shrub"): "shrub", ("emergency", "lifeguard"): "lifeguard",
    ("amenity", "hunting_stand"): "hide", ("man_made", "mooring"): "mooring", ("barrier", "block"): "block", ("barrier", "jersey_barrier"): "block"}
AREAS = {("natural", "wood"): "wood", ("landuse", "forest"): "wood", ("natural", "scrub"): "scrub", ("natural", "shrubbery"): "scrub", ("landuse", "shrubs"): "scrub",
         ("natural", "heath"): "scrub", ("landuse", "orchard"): "orchard", ("landuse", "vineyard"): "vineyard", ("landuse", "farmland"): "field",
         ("landuse", "meadow"): "field", ("natural", "beach"): "beach", ("landuse", "flowerbed"): "scrub"}
# drawn by the other parts of the generator (ground, houses, street, bridges)
ELSEWHERE = {"highway": ("*",), "natural": ("tree", "tree_row", "water", "coastline", "sand", "grassland", "wetland", "bay", "shingle"), "building": ("*",),
             "amenity": ("waste_basket", "bench", "post_box", "bicycle_parking", "parking", "parking_space", "restaurant", "cafe", "bar", "pub", "fast_food", "bank", "nightclub",
                         "pharmacy", "school", "place_of_worship"), "emergency": ("fire_hydrant",), "barrier": ("kerb", "bollard"), "leisure": ("park", "garden", "dog_park", "nature_reserve", "golf_course"),
             "landuse": ("grass", "industrial", "commercial", "retail", "residential", "construction", "village_green", "recreation_ground", "greenery", "cemetery", "allotments", "railway", "port"),
             "railway": ("rail", "light_rail", "tram", "narrow_gauge", "funicular", "preserved", "platform", "platform_edge", "tram_level_crossing", "tram_crossing", "crossing"), "man_made": ("pier", "bridge"), "waterway": ("river", "stream", "canal"),
             "footway": ("*",), "crossing": ("*",), "surface": ("*",), "tourism": ("hotel", "museum", "gallery")}
COVERS = {**{k: "real" for k in POINTS}, **{k: "filled" for k in AREAS}, **{("barrier", v): "real" for v in (*LINES, *GATES)}, ("man_made", "pipeline"): "real",
          ("man_made", "breakwater"): "real", ("man_made", "groyne"): "real"}


def covered(k, v):
    return COVERS.get((k, v)) or ("real" if v in ELSEWHERE.get(k, ()) or "*" in ELSEWHERE.get(k, ()) else None)


def num(t, *keys, lo=0.0, hi=1e9):
    for q in keys:
        try:
            v = float(str(t[q]).replace(",", ".").split()[0].rstrip("m'"))
            if lo <= v <= hi:
                return v
        except (KeyError, ValueError, IndexError):
            pass
    return None


class Place:
    """The questions every thing asks before it stands somewhere."""

    def __init__(self, G, aoi, bpolys, water, gy_at, kerb, start, doors):
        self.G, self.inner, self.b, self.water, self.gy, self.kerb, self.start = G, aoi.buffer(-2.5), bpolys, water, gy_at, kerb, start
        self.road, self.bt = G["road_poly"], STRtree(bpolys) if bpolys else None
        self.lines = [r["g"] for r in G["roads"]]
        self.lt = STRtree(self.lines) if self.lines else None
        self.doors = STRtree(doors) if doors else None
        self.used, self.cells = [], {}

    def wall(self, p):
        """(distance to the nearest house wall, negative inside, the point on it) or None."""
        if self.bt is None:
            return None
        i = self.bt.nearest(p)
        b = self.b[int(i)]
        e = b.boundary
        q = e.interpolate(e.project(p))
        d = q.distance(p)
        return (-d if b.contains(p) else d), q

    def street(self, p):
        """(distance to the nearest street axis, the point on it, its direction, the road) or None."""
        if self.lt is None:
            return None
        i = int(self.lt.nearest(p))
        g = self.lines[i]
        s = g.project(p)
        a, b, q = g.interpolate(max(0, s - 1)), g.interpolate(min(g.length, s + 1)), g.interpolate(s)
        n = math.hypot(b.x - a.x, b.y - a.y) or 1
        return p.distance(q), q, ((b.x - a.x) / n, (b.y - a.y) / n), self.G["roads"][i]

    def clear(self, p, r, wall=0.0, gap=0.2, wet=False):
        if not self.inner.contains(p) or self.start.distance(p) < r + 2.5 or self.road.distance(p) < r * 0.6:
            return False
        w = self.wall(p)
        if w and w[0] < r + wall:
            return False
        if not wet and self.water is not None and self.water.distance(p) < r:
            return False
        if self.doors is not None and len(self.doors.query(p.buffer(r + 1.2), predicate="intersects")):
            return False
        c = (int(p.x // 8), int(p.y // 8))
        return all(math.hypot(p.x - x, p.y - z) > r + q + gap for i in (-1, 0, 1) for j in (-1, 0, 1) for x, z, q in self.cells.get((c[0] + i, c[1] + j), ()))

    def take(self, p, r):
        self.cells.setdefault((int(p.x // 8), int(p.y // 8)), []).append((p.x, p.y, r))
        n = max(1, int(math.ceil(r / 1.5)))                # as points for the parts that come later: a big thing is many points
        self.used += [Point(p.x + (i - (n - 1) / 2) * 1.5, p.y + (j - (n - 1) / 2) * 1.5) for i in range(n) for j in range(n)] if r > 1.2 else [p]


def yaw_to(p, q):
    return math.degrees(math.atan2(q.x - p.x, q.y - p.y))


def _look(pl, p):
    """Which way a thing at p shows its front: away from a wall it leans on, else to the street."""
    w = pl.wall(p)
    if w and 0 <= w[0] < 1.6:
        return yaw_to(w[1], p)
    s = pl.street(p)
    return yaw_to(p, s[1]) if s and s[0] < 40 else 0.0


def _style(t, kind, spot, region, works):
    """(look, height) of a wall or fence nobody described further."""
    h = num(t, "height", lo=0.3, hi=12)
    said = " ".join(str(t.get(q, "")) for q in ("wall", "material", "fence_type")).lower()
    if kind == "wall":
        look = ("brick" if "brick" in said else "concrete" if "concrete" in said or "block" in said else "plaster" if "plaster" in said or "stucco" in said else
                "stone" if "stone" in said else "plaster" if region in ("mediterranean", "latin america", "middle east") else "concrete" if works(spot) else "stone")
        return look, h or (1.9 if look != "stone" else 1.5)
    look = ("mesh" if any(q in said for q in ("chain", "wire", "mesh", "net")) else "wood" if any(q in said for q in ("wood", "board", "panel")) else
            "picket" if "picket" in said else "rail" if any(q in said for q in ("rail_", "split", "pole", "electric")) else "bars" if any(q in said for q in ("railing", "metal", "bars", "steel")) else None)
    if kind in ("handrail", "railing"):
        look = "bars"
    if look is None:
        look = "mesh" if works(spot) else "bars"
    return look, h or {"mesh": 2.0, "wood": 1.7, "picket": 1.0, "rail": 1.2, "bars": 1.1}[look]


def lay(pl, line, sizes=(12.0, 8.0, 4.0, 2.0, 1.0), step=0.3):
    """(middle, direction, length, lowest, highest ground) of straight pieces along a line: long ones where the ground is
    even, short ones on a slope, so a wall steps down a hill the way a real one does. The last one ends where the line ends."""
    c = list(line.simplify(0.12).coords)
    for (x0, z0), (x1, z1) in zip(c, c[1:]):
        L = math.hypot(x1 - x0, z1 - z0)
        if L < 0.4:
            continue
        ux, uz, s = (x1 - x0) / L, (z1 - z0) / L, 0.0
        while s < L - 0.3:
            fit = [q for q in sizes if s + q <= L + 0.3] or [2.0 if L - s > 1.0 and L >= 2.0 else 1.0]
            for n in fit:
                m = min(s + n / 2, max(L - n / 2, n / 2)) if L > n else L / 2
                ys = [pl.gy(Point(x0 + ux * (m + (j / max(2, round(n / 2)) - 0.5) * n), z0 + uz * (m + (j / max(2, round(n / 2)) - 0.5) * n))) for j in range(max(2, round(n / 2)) + 1)]
                if max(ys) - min(ys) <= step or n == fit[-1] or n <= 2.0:
                    break
            yield Point(x0 + ux * m, z0 + uz * m), (ux, uz), n, min(ys), max(ys)
            s += n


def lines(k, pl, els, area, most, region, works, put):
    cut, walls = [], []
    for el, t in els:
        if el["type"] == "node" and t.get("barrier") in GATES:
            cut.append(Point(area.P(el["lon"], el["lat"])).buffer(area.m(1.7)))
        elif el["type"] == "way" and t.get("highway") in WALKS and t.get("bridge") in (None, "no") and not t.get("layer", "0").startswith("-"):
            g = way_geom(area, el, closed_as_polygon=False)
            if g is not None:
                cut.append(("way", g))
        elif el["type"] != "node" and (t.get("barrier") in LINES or t.get("historic") == "citywalls") and not t.get("layer", "0").startswith("-"):
            g = way_geom(area, el, closed_as_polygon=False)
            if g is not None and g.intersects(pl.inner):
                walls.append((t.get("barrier") if t.get("barrier") in LINES else "city_wall", g, t))
    if not walls:
        return 0, 0
    ways = [g for q in cut if isinstance(q, tuple) for g in [q[1]]]
    wt = STRtree(ways) if ways else None
    holes = [q for q in cut if not isinstance(q, tuple)]
    if pl.doors is not None:
        holes += [d.buffer(1.4) for d in pl.doors.geometries]
    ht = STRtree(holes) if holes else None
    walls.sort(key=lambda q: q[1].distance(pl.start))
    drawn = left = 0
    for kind, g, t in walls:
        g = g.intersection(pl.inner)
        box = g.buffer(1.0)
        off = [pl.b[int(i)].buffer(0.12) for i in pl.bt.query(box)] if pl.bt is not None else []
        off += [holes[int(i)] for i in ht.query(box)] if ht is not None else []
        if wt is not None:                                 # a path that crosses it goes through; one that runs along it does not count
            for i in wt.query(g, predicate="intersects"):
                x = ways[int(i)].intersection(g)
                off += [q.centroid.buffer(1.3) for q in getattr(x, "geoms", [x]) if q.length < 2.0]
        off.append(pl.road.intersection(box).buffer(0.1))
        g = g.difference(unary_union(off))
        parts = [q for q in getattr(g, "geoms", [g]) if q.geom_type == "LineString" and q.length > 0.7]
        drew = 0
        for q in parts:
            look, high = _style(t, kind, q.interpolate(0.5, normalized=True), region, works) if kind in ("wall", "fence", "handrail", "railing") else (kind, num(t, "height", lo=0.3, hi=14))
            for m, (ux, uz), n, lo, hi in lay(pl, q):
                if len(put.xml) >= most:
                    left += 1
                    break
                yaw, i = math.degrees(math.atan2(-uz, ux)), int(abs(m.x * 3 + m.y * 5)) % 2
                if kind == "wall":
                    name, y = mm.wall(k, look, round(high * 2) / 2, n, i), lo - mm.FOOT
                elif kind in ("fence", "handrail", "railing"):
                    name, y = mm.fence(k, look, round(high * 5) / 5, n), lo - mm.FOOT
                elif kind == "hedge":
                    name, y = mm.hedge(k, round((high or 1.4) * 2) / 2, n, i), lo - 0.2
                elif kind == "guard_rail":
                    name, y = mm.guard(k, "steel", n), lo - mm.FOOT
                elif kind == "jersey_barrier":
                    name, y = mm.guard(k, "concrete", n), lo - 0.02
                elif kind == "city_wall":
                    name, y = mm.citywall(k, 6.0, n), lo - 1.0
                else:                                      # a retaining wall: from the low side up to the high side
                    a, b = (pl.gy(Point(m.x - uz * 1.1 * s, m.y + ux * 1.1 * s)) for s in (1, -1))
                    top = max(a, b, hi) + 0.35
                    tall = max(0.8, math.ceil((top - min(a, b, lo) + 0.4) * 2) / 2)
                    name, y = mm.retaining(k, min(tall, 12.0), n, i), top - min(tall, 12.0)
                    yaw += 180 if a > b else 0             # the smooth side looks downhill
                put.add(name, m, yaw, y=y, r=0.35)
                for j in range(max(1, int(n / 2))):
                    pl.take(Point(m.x + ux * (j * 2 + 1 - n / 2), m.y + uz * (j * 2 + 1 - n / 2)) if n >= 2 else m, 0.3)
                drew += 1
        drawn += bool(drew)
        put.count(kind.replace("_", " ") + "s", drew)
    return drawn, len(walls)


def runs(k, pl, els, area, put, most):
    """Pipelines on their racks, and the stones of breakwaters and groynes."""
    drawn = total = 0
    for el, t in els:
        kind = t.get("man_made")
        if el["type"] != "way" or kind not in ("pipeline", "breakwater", "groyne") or t.get("location") in ("underground", "underwater") or t.get("layer", "0").startswith("-"):
            continue
        g = way_geom(area, el, closed_as_polygon=False)
        if g is None or not g.intersects(pl.inner):
            continue
        total += 1
        g = g.intersection(pl.inner)
        if kind == "pipeline":
            box = g.buffer(2)
            g = g.difference(unary_union([pl.b[int(i)].buffer(0.9) for i in pl.bt.query(box)] + [pl.road.intersection(box).buffer(0.9)]) if pl.bt is not None else pl.road.buffer(0.9))
        n = 0
        for q in getattr(g, "geoms", [g]):
            if q.geom_type != "LineString" or q.length < 3 or len(put.xml) >= most:
                continue
            if kind == "pipeline":
                for m, (ux, uz), ln, _lo, _hi in lay(pl, q, (4.0,), 9.0):
                    if ln < 4 or not all(math.hypot(m.x - x, m.y - z) > 2.0 for x, z, _r in pl.cells.get((int(m.x // 8), int(m.y // 8)), ())):
                        continue
                    y = max(pl.gy(Point(m.x + ux * v, m.y + uz * v)) for v in (-1.8, 0, 1.8))
                    n += put.add(mm.pipes(k, 4.0), m, math.degrees(math.atan2(-uz, ux)), y=y, r=1.0, what="pipelines")
                    pl.take(m, 0.9)
            else:
                for j in range(int(q.length / 2.4) + 1):
                    m = q.interpolate(j * 2.4)
                    h = int(m.x * 7 + m.y * 3)
                    put.raw(mm.rocks_of()[h % 4], Point(m.x + h % 5 * 0.2 - 0.4, m.y + h % 3 * 0.3 - 0.3), h * 37, pl.gy(m) - 0.3, 1.0, "breakwater stones")
                    n += 1
        drawn += n > 0
    return drawn, total


class Put:
    def __init__(self, k, pl):
        self.k, self.pl, self.xml, self.n, self.cells = k, pl, [], {}, 0

    def add(self, name, p, yaw, y=None, r=0.5, what=None, tags="", take=False):
        self.xml.append(self.k.xml(name, p.x, self.pl.gy(p) if y is None else y, p.y, yaw, tags))
        self.cells += self.k.cells[name]
        if take:
            self.pl.take(p, r)
        if what:
            self.count(what)
        return True

    def raw(self, file, p, yaw, y, r, what):
        self.xml.append(f'<vox pos="{p.x:.2f} {y:.2f} {p.y:.2f}" rot="0 {yaw % 360:.0f} 0" file="{file}"/>')
        self.pl.take(p, r)
        self.count(what)

    def count(self, what, n=1):
        if n:
            self.n[what] = self.n.get(what, 0) + n


def draw(out, G, aoi, els, area, bpolys, water, water_y, gy_at, kerb, start, doors, walls, openings, rnd, region="", us=False, most=700, season="summer", lat=45.0):
    """[xml], {what: how many}, [taken points], (real things drawn, real things in the data)."""
    k = mm.Models(out)
    pl = Place(G, aoi, bpolys, water if water is not None and not water.is_empty else None, gy_at, kerb, start, doors)
    put = Put(k, pl)
    put.openings = openings
    wt = unary_union(G.get("works") or []) if G.get("works") else None
    works = lambda p: wt is not None and wt.contains(p)  # noqa: E731
    els = [(el, el.get("tags") or {}) for el in els]
    things, areas = [], []
    for el, t in els:
        if t.get("layer", "0").startswith("-") or t.get("location") in ("underground", "indoor") or t.get("indoor") in ("yes", "room", "area") or t.get("tunnel") == "yes":
            continue
        for key, v in t.items():
            what, grows = POINTS.get((key, v)), AREAS.get((key, v))
            if not what and not grows:
                continue
            if el["type"] == "node":
                g = Point(area.P(el["lon"], el["lat"]))
            else:
                g = relation_polygon(area, el) if el["type"] == "relation" else way_geom(area, el, closed_as_polygon=what != "gantry")
            if g is None or g.is_empty or not g.intersects(pl.inner):
                continue
            if grows and g.geom_type in ("Polygon", "MultiPolygon"):
                areas.append((grows, g.intersection(pl.inner), t))
            elif what:
                things.append((what, g, t, el["id"]))
            break
    drawn, total = lines(k, pl, els, area, most * 0.6, region, works, put)
    things.sort(key=lambda q: q[1].distance(start))
    # big things first: they need the room
    big = ("tank", "silo", "crane", "watertower", "chimney", "gantry", "pylon", "pitch", "playground", "pool", "metro", "toilet", "hut", "substation", "fuel", "fountain")
    seen = {}
    for what, g, t, i in sorted(things, key=lambda q: q[0] not in big):
        if len(put.xml) >= most:
            break
        c = g if g.geom_type == "Point" else g.representative_point() if g.geom_type != "LineString" else g.interpolate(0.5, normalized=True)
        near = seen.setdefault(what, [])
        if any(c.distance(q) < (0.8 if what not in ("metro", "crossbuck", "liftgate") else 5) for q in near):
            total += 0                                     # the same thing mapped twice (a node on its own outline)
            continue
        total += 1
        if one(k, pl, put, what, g, c, t, i, works, walls, water_y, rnd, us):
            near.append(c)
            drawn += 1
    a, b = runs(k, pl, els, area, put, most)
    drawn, total = drawn + a, total + b
    power(k, pl, put, els, area)
    fill(k, pl, put, areas, rnd, region, season, lat, most)
    return put.xml, put.n, pl.used, (drawn, total), put.cells


SMALL = {"tap": (mm.tap, 0.3), "phone": (mm.phone, 0.6), "picnic": (mm.picnic, 1.1), "firepit": (mm.firepit, 0.7), "cross": (mm.cross, 0.6), "binocular": (mm.binocular, 0.35),
         "charger": (mm.charger, 0.35), "clock": (mm.clock, 0.5), "hut": (mm.shelter, 2.0), "substation": (mm.substation, 1.7), "mooring": (mm.mooring, 0.35), "railsignal": (mm.railsignal, 0.3),
         "toilet": (mm.toilet, 1.5), "watertower": (mm.watertower, 4.2), "hide": (mm.hide, 1.5), "lift": (mm.lift, 1.4), "lifeguard": (mm.lifeguard, 2.2)}
NAMES = {"camera": "cameras", "art": "artworks", "tap": "drinking fountains", "info": "boards and guideposts", "hut": "shelters", "toilet": "toilets", "firepit": "fire pits", "cross": "crosses"}


def mural(k, put, c, walls, i):
    """The nearest piece of blank wall: never over a window or a door."""
    best = None
    for w in walls:
        ln = LineString([(w[0], w[1]), (w[2], w[3])])
        if ln.length < 3 or ln.distance(c) > 14:
            continue
        for wide, tall in ((8.0, 4.0), (6.0, 4.0), (6.0, 3.0), (4.0, 3.0), (3.0, 2.5)):
            if wide > ln.length - 0.3 or tall > w[6] - w[5] - 0.6:
                continue
            for j in range(int((ln.length - wide) / 0.5) + 1):
                s = wide / 2 + 0.15 + j * 0.5
                q = ln.interpolate(min(s, ln.length - wide / 2 - 0.1))
                near = [(ln.project(Point(o[0], o[2])), o) for o in put.openings if ln.distance(Point(o[0], o[2])) < 0.6]
                for y in (0.4, 3.0, 5.0):
                    y0 = w[5] + y
                    if y0 + tall > w[6] - 0.2 or any(abs(u - ln.project(q)) < (wide + o[4]) / 2 + 0.05 and o[1] < y0 + tall + 0.05 and o[1] + o[5] > y0 - 0.05 for u, o in near):
                        continue
                    v = wide * tall - 2.5 * q.distance(c) - y
                    if best is None or v > best[0]:
                        best = (v, q, w[4], y0, wide, tall)
    if best is None:
        return False
    _, q, yaw, y0, wide, tall = best
    a = math.radians(yaw)
    return put.add(mm.mural(k, wide, tall, i), Point(q.x + math.sin(a) * 0.07, q.y + math.cos(a) * 0.07), yaw, y=y0, what="murals")


def one(k, pl, put, what, g, c, t, i, works, walls, water_y, rnd, us):
    name = NAMES.get(what, what.replace("_", " ") + "s")
    if not pl.inner.contains(c):
        return False
    if what == "camera" or what == "atm":
        w = pl.wall(c)
        if w and abs(w[0]) < (4.0 if what == "camera" else 2.5):
            q, p0 = w[1], c                                # on the wall, looking out
            n = math.hypot(p0.x - q.x, p0.y - q.y)
            s = 1 if w[0] >= 0 else -1
            if n < 0.05:
                st = pl.street(q)
                yaw = yaw_to(q, st[1]) if st else 0.0
            else:
                yaw = yaw_to(q, p0) if s > 0 else yaw_to(p0, q)
            a = math.radians(yaw)
            o = Point(q.x + math.sin(a) * (0.32 if what == "camera" else 0.2), q.y + math.cos(a) * (0.32 if what == "camera" else 0.2))
            out = Point(q.x + math.sin(a) * 0.6, q.y + math.cos(a) * 0.6)
            if pl.wall(out)[0] < 0.2 or (what == "atm" and pl.doors is not None and pl.doors.geometries[int(pl.doors.nearest(o))].distance(o) < 1.3):
                return False
            y = pl.gy(out) + (3.4 if what == "camera" else 0.0)
            return put.add(mm.camera(k, False) if what == "camera" else mm.atm(k), o, yaw, y=y, r=0.4, what=name, take=what == "atm")
        if what == "atm":
            return False
        p = pl.kerb(c, 0.5)
        return p is not None and pl.clear(p, 0.25) and put.add(mm.camera(k, True), p, _look(pl, p), r=0.25, what=name, take=True)
    if what in ("art", "memorial"):
        kind = " ".join(str(t.get(q, "")) for q in ("artwork_type", "memorial", "material")).lower()
        if any(q in kind for q in ("mural", "graffiti", "mosaic", "street_art", "painting", "tilework", "azulejo")):
            return mural(k, put, c, walls, i)
        if "plaque" in kind or "bench" in kind or "building" in kind:
            return False
        if "stone" in kind and "statue" not in kind and "stele" not in kind:
            what = "rock"
        elif "fountain" in kind:
            what = "fountain"
        else:
            p = pl.kerb(c, 0.9)
            v = 0 if any(q in kind for q in ("statue", "bust", "figure")) else 3 if what == "memorial" else (1, 2, 1, 2, 0)[i % 5]
            return p is not None and pl.clear(p, 0.65, 0.1) and put.add(mm.statue(k, v), p, _look(pl, p), r=0.75, what=name, take=True)
    if what == "rock":
        return pl.clear(c, 0.8) and (put.raw(rnd.choice(mm.rocks_of()), c, rnd.uniform(0, 360), pl.gy(c) - 0.1, 1.0, "rocks") or True)
    if what == "shrub":
        return pl.clear(c, 0.5) and (put.raw(f"BUILT-IN/vox/nature/bush/bush{1 + i % 7}.vox", c, rnd.uniform(0, 360), pl.gy(c), 0.6, "bushes") or True)
    if what == "fountain":
        r = min(6.0, max(1.2, math.sqrt(g.area / math.pi))) if g.geom_type != "Point" else 1.6
        while r >= 1.2 and not pl.clear(c, r + 0.2):
            r -= 0.4
        return r >= 1.2 and put.add(mm.fountain(k, round(r * 5) / 5), c, 0, r=r + 0.3, what=name, take=True)
    if what in ("tank", "silo"):
        r = math.sqrt(g.area / math.pi) if g.geom_type != "Point" else num(t, "diameter", lo=1, hi=100) and num(t, "diameter") / 2 or (4.0 if what == "tank" else 2.2)
        r = round(max(1.0, min(r, 40.0)) * 2) / 2
        if g.geom_type != "Point":
            c = g.centroid
        h = num(t, "height", "est_height", lo=1.5, hi=60) or (min(16.0, max(3.0, r * 1.1)) if what == "tank" else max(8.0, r * 4.5))
        if any(b.contains(c) for b in (pl.b[int(q)] for q in pl.bt.query(c))) if pl.bt is not None else False:
            return True                                    # also mapped as a building: that one is drawn
        return pl.clear(c, r * 0.9, 0.0, 0.0) and put.add((mm.tank if what == "tank" else mm.silo)(k, r, round(h)), c, rnd.randrange(4) * 90, r=r + 0.4, what=name, take=True)
    if what == "chimney":
        h = min(50.0, num(t, "height", "est_height", lo=4, hi=300) or 30.0)
        return pl.clear(c, 1.2) and put.add(mm.chimney(k, round(h / 5) * 5), c, 0, r=2.2, what=name, take=True)
    if what in ("mast", "pylon"):
        if t.get("building") or t.get("tower:type") in ("bell_tower", "minaret", "defensive", "watchtower", "observation") or (g.geom_type != "Point" and g.area > 60):
            return False                                   # a tower people build with stone is a house of the map
        flood = t.get("tower:type") == "lighting"
        h = min(50.0, num(t, "height", lo=4, hi=400) or (28.0 if what == "pylon" else 14.0 if flood else 24.0))
        s = pl.street(c)
        return what == "mast" and pl.clear(c, 1.1) and put.add(mm.lattice(k, round(h / 4) * 4, "flood" if flood else "mast"), c, yaw_to(c, s[1]) if s else 0, r=1.6, what="towers", take=True)
    if what == "crane":
        if put.n.get("cranes", 0) >= 8:
            return False
        yaw = rnd.uniform(0, 360)
        if pl.water is not None:
            e = pl.water.boundary
            q = e.interpolate(e.project(c))
            if q.distance(c) > 90:
                return False
            yaw = yaw_to(c, q) + (180 if pl.water.contains(c) else 0)
            if pl.water.distance(c) < 16:                  # on the quay, legs on land
                a = math.radians(yaw + 180)
                c = Point(q.x + math.sin(a) * 17, q.y + math.cos(a) * 17)
        if g.geom_type != "Point" and max(g.minimum_rotated_rectangle.exterior.length / 4, 1) < 5:
            return False
        a = math.radians(yaw)
        feet = [Point(c.x + math.cos(a) * u + math.sin(a) * v, c.y - math.sin(a) * u + math.cos(a) * v) for u in (-6, 6) for v in (-2, -17)]
        if not all(pl.clear(q, 0.8, gap=0.0) for q in feet):
            return False
        put.add(mm.crane(k), c, yaw, y=min(pl.gy(q) for q in feet), r=1.0, what=name)
        for q in feet:
            pl.take(q, 1.0)
        return True
    if what == "gantry":
        ln = g if g.geom_type == "LineString" else None
        if ln is None or not 5 < ln.length < 26:
            s = pl.street(c)
            if s is None or s[0] > 3:
                return False
            w = s[3]["w"] / 2 + 0.8
            ln = LineString([(s[1].x - s[2][1] * w, s[1].y + s[2][0] * w), (s[1].x + s[2][1] * w, s[1].y - s[2][0] * w)])
        a, b = Point(ln.coords[0]), Point(ln.coords[-1])
        w = round(a.distance(b) * 2) / 2
        if not 5 < w < 25:
            return False
        m = Point((a.x + b.x) / 2, (a.y + b.y) / 2)
        return put.add(mm.gantry(k, w), m, math.degrees(math.atan2(-(b.y - a.y), b.x - a.x)), y=min(pl.gy(a), pl.gy(b)), r=1.0, what="sign gantries")
    if what == "crossbuck":
        s = pl.street(c)
        if s is None or s[0] > 4:
            return False
        w, (ux, uz) = s[3]["w"] / 2 + 0.7, s[2]
        real, n = s[3]["cls"] != "service", 0
        for v in (1, -1):                                  # one on each side of the rails, on the right of whoever comes
            p = Point(c.x + ux * 4.2 * v - uz * w * v, c.y + uz * 4.2 * v + ux * w * v)
            if pl.clear(p, 0.35):
                n += put.add(mm.crossbuck(k, real), p, math.degrees(math.atan2(ux * v, uz * v)), r=0.5, what="level crossing signs", take=True)
        return n > 0
    if what in ("stop", "yield"):
        s = pl.street(c)
        if s is None or s[0] > 3:
            return False
        (ux, uz), ends = s[2], (Point(g_) for g_ in (s_ for s_ in ((pl.lines[int(pl.lt.nearest(c))].coords[0]), (pl.lines[int(pl.lt.nearest(c))].coords[-1]))))
        e = min(ends, key=lambda q: q.distance(c))         # the junction is the near end of the road: the sign looks away from it
        v = 1 if (e.x - c.x) * ux + (e.y - c.y) * uz > 0 else -1
        w = s[3]["w"] / 2 + 0.55
        p = Point(c.x - uz * w * v, c.y + ux * w * v)
        return pl.clear(p, 0.2) and put.add(mm.stopsign(k, "stop" if what == "stop" else "yield"), p, math.degrees(math.atan2(-ux * v, -uz * v)), r=0.3, what="stop signs" if what == "stop" else "give way signs", take=True)
    if what == "liftgate":
        s = pl.street(c)
        p = c
        if s and s[0] < s[3]["w"] / 2 + 1:
            w = s[3]["w"] / 2 + 0.5
            p = Point(s[1].x - s[2][1] * w, s[1].y + s[2][0] * w)
            return pl.clear(p, 0.3) and put.add(mm.liftgate(k), p, yaw_to(p, s[1]) - 90, r=0.4, what="barrier arms", take=True)
        return False
    if what == "buffer":
        r = min(G_rails(pl), key=lambda q: q.distance(c), default=None)
        if r is None or r.distance(c) > 3:
            return False
        s = r.project(c)
        q = r.interpolate(s + 3 if s < r.length / 2 else s - 3)
        return put.add(mm.buffer(k), c, yaw_to(c, q), r=1.3, what="buffer stops", take=True)
    if what == "metro":
        s = pl.street(c)
        w = pl.wall(c)
        if w and w[0] < 0:
            return False                                   # inside a building: its door is the way in
        yaw = math.degrees(math.atan2(s[2][0], s[2][1])) if s else 0.0
        for d in ((0, 0), (0, 1.2), (0, -1.2), (1.2, 0), (-1.2, 0), (2, 2), (-2, -2), (2, -2), (-2, 2)):
            p = Point(c.x + d[0], c.y + d[1])
            for y_ in (yaw, yaw + 180, yaw + 90, yaw + 270):
                a = math.radians(y_)
                rect = [Point(p.x + math.cos(a) * u + math.sin(a) * v, p.y - math.sin(a) * u + math.cos(a) * v) for u in (-1.1, 0, 1.1) for v in (-2.0, -0.7, 0.7, 2.0)]
                if all(pl.clear(q, 0.3) for q in rect) and max(pl.gy(q) for q in rect) - min(pl.gy(q) for q in rect) < 0.4:
                    return put.add(mm.metro(k, "METRO"), p, y_, r=2.4, what="metro entrances", take=True)
        return False
    if what == "playground":
        spots = [g] if g.geom_type == "Point" else [g.buffer(-1.5)]
        x0, z0, x1, z1 = (c.x - 6, c.y - 6, c.x + 6, c.y + 6) if g.geom_type == "Point" else spots[0].bounds if not spots[0].is_empty else g.bounds
        n = 0
        for kind, r in (("swing", 1.9), ("slide", 2.0), ("frame", 1.3), ("sand", 1.8), ("seesaw", 1.7)):
            for _ in range(30):
                p = Point(rnd.uniform(x0, x1), rnd.uniform(z0, z1))
                if (g.geom_type == "Point" or g.contains(p)) and pl.clear(p, r, gap=0.4):
                    n += put.add(mm.play(k, kind), p, rnd.uniform(0, 360), r=r, what="playground pieces", take=True)
                    break
        return n > 0
    if what == "pitch":
        sport = t.get("sport", "")
        if "table_tennis" in sport:
            return pl.clear(c, 1.5) and put.add(mm.tabletennis(k), c, rnd.uniform(0, 360), r=1.6, what="table tennis", take=True)
        if g.geom_type == "Point" or g.area < 80:
            return False
        rect = list(g.minimum_rotated_rectangle.exterior.coords)[:4]
        a, b, d = (Point(rect[q]) for q in (0, 1, 2))
        mid = [Point((Point(u).x + Point(v).x) / 2, (Point(u).y + Point(v).y) / 2) for u, v in ((rect[0], rect[1]), (rect[2], rect[3]))] if a.distance(b) < b.distance(d) else \
              [Point((Point(u).x + Point(v).x) / 2, (Point(u).y + Point(v).y) / 2) for u, v in ((rect[1], rect[2]), (rect[3], rect[0]))]
        if "tennis" in sport or "volleyball" in sport:
            return put.add(mm.goal(k, "net"), c, yaw_to(mid[0], mid[1]), r=1.0, what="nets", take=True)
        look = "hoop" if "basketball" in sport or g.area < 500 else "soccer"
        n = 0
        for q, o in ((mid[0], mid[1]), (mid[1], mid[0])):
            L = q.distance(o) or 1
            p = Point(q.x + (o.x - q.x) / L * 1.4, q.y + (o.y - q.y) / L * 1.4)
            if pl.inner.contains(p) and pl.road.distance(p) > 0.5 and pl.wall(p)[0] > 1.0:
                n += put.add(mm.goal(k, look), p, yaw_to(p, o), r=1.5, what="hoops" if look == "hoop" else "goals", take=True)
        return n > 0
    if what == "pool":
        if g.geom_type == "Point" or t.get("access") == "indoor" or pl.wall(c)[0] < 0:
            return False
        rect = list(g.minimum_rotated_rectangle.exterior.coords)[:4]
        a, b, d = (Point(q) for q in rect[:3])
        w, l = a.distance(b), b.distance(d)
        if not (2 < w < 25 and 2 < l < 25):
            return False
        m = g.minimum_rotated_rectangle.centroid
        return put.add(mm.pool(k, w, l), m, math.degrees(math.atan2(-(b.y - a.y), b.x - a.x)), y=max(pl.gy(Point(q)) for q in rect) - 0.55, r=max(w, l) / 2, what=name, take=True)
    if what == "fuel":                                            # pumps under the station's own roof, along it; they hiss and blow up (life.lua)
        n = 0
        over = min((q for q in pl.G.get("canopies") or [] if q.distance(c) < 30 and q.area > 40), key=lambda q: q.distance(c), default=None)
        if over is not None:
            r = list(over.minimum_rotated_rectangle.exterior.coords)[:3]
            u, v = sorted([(r[1][0] - r[0][0], r[1][1] - r[0][1]), (r[2][0] - r[1][0], r[2][1] - r[1][1])], key=lambda q: -math.hypot(*q))
            m, long_, wide = over.minimum_rotated_rectangle.centroid, math.hypot(*u), math.hypot(*v)
            rows, cols = max(1, min(3, int(wide // 6.5))), max(1, min(4, int((long_ - 2) // 5.5)))
            at = [Point(m.x + u[0] * ((i + 0.5) / cols - 0.5) + v[0] * ((j + 0.5) / rows - 0.5), m.y + u[1] * ((i + 0.5) / cols - 0.5) + v[1] * ((j + 0.5) / rows - 0.5))
                  for i in range(cols) for j in range(rows)]
            yaw = math.degrees(math.atan2(u[0], u[1])) + 90
        else:
            s = pl.street(c)
            a = math.atan2(s[2][0], s[2][1]) if s else 0.0
            at, yaw = [Point(c.x + math.sin(a) * u, c.y + math.cos(a) * u) for u in (-3.5, 0, 3.5)], math.degrees(a) + 90
        for p in at:
            free = all(pl.b[int(i)] is over or pl.b[int(i)].distance(p) > 0.6 for i in pl.bt.query(p.buffer(1.0))) if pl.bt is not None else True
            if pl.inner.contains(p) and free and pl.road.distance(p) > 0.8:
                n += put.add(mm.pump(k), p, yaw, r=1.0, what="fuel pumps", tags="tdtank", take=True)
        return n > 0
    if what == "billboard":
        p = pl.kerb(c, 2.0)
        return p is not None and pl.clear(p, 1.2) and put.add(mm.billboard(k, i), p, _look(pl, p), r=2.0, what=name, take=True)
    if what == "recycling":
        p = pl.kerb(c, 0.6)
        if p is None:
            return False
        if not us and t.get("recycling_type") != "centre":
            n = 0
            yaw = _look(pl, p)
            a = math.radians(yaw)
            for j in (0, 1, -1):
                q = Point(p.x + math.cos(a) * 1.6 * j, p.y - math.sin(a) * 1.6 * j)
                if pl.clear(q, 0.72, 0.05, 0.05):
                    n += put.add(mm.igloo(k, j % 3), q, yaw, r=0.75, what="bottle banks", take=True)
            return n > 0
        return pl.clear(p, 0.3, gap=0.05) and put.add(mm.sortbin(k, i), p, _look(pl, p), r=0.32, what="recycling bins", take=True)
    if what in ("info", "vending", "flag", "block", "cabinet", "pole"):
        if what == "info" and (t.get("information") in ("office", "audioguide", "route_marker", "trail_blaze", "tactile_model")):
            return False
        p = c
        w = pl.wall(p)
        if w and w[0] < 0.45:                              # on or just inside the wall: in front of it
            if w[0] < -1.8:
                return False
            n = math.hypot(w[1].x - p.x, w[1].y - p.y)
            if n < 0.05:
                return False
            s = 1 if w[0] < 0 else -1
            p = Point(w[1].x + (w[1].x - p.x) / n * 0.55 * s, w[1].y + (w[1].y - p.y) / n * 0.55 * s)
        p = pl.kerb(p, 0.6)
        if p is None:
            return False
        name_, r, label = {"info": (mm.guidepost(k) if t.get("information") == "guidepost" else mm.infoboard(k), 0.5, name),
                           "vending": (mm.paystation(k) if "ticket" in t.get("vending", "") else mm.vending(k, i), 0.45, "ticket machines" if "ticket" in t.get("vending", "") else "vending machines"),
                           "flag": (mm.flagpole(k, i), 0.3, "flagpoles"), "block": (mm.guard(k, "concrete", 2.0), 0.9, "concrete blocks"), "cabinet": (mm.substation(k), 1.4, "cabinets"),
                           "pole": (mm.pole(k), 0.3, "power poles")}[what]
        if what == "cabinet":
            import street
            name_, r = street.cabinet(_AsKit(k), i % 2), 0.6
        return pl.clear(p, r * 0.8, 0.0, 0.1) and put.add(name_, p, _look(pl, p), r=r, what=label, take=True)
    if what in SMALL:
        model, r = SMALL[what]
        p = pl.kerb(c, r + 0.3)
        w = pl.wall(c)
        if p is None or (w and w[0] < 0 and what in ("toilet", "phone", "charger", "tap", "clock", "lift", "substation", "hut")):
            return False
        if what == "clock" and t.get("support") not in ("pole", "ground", None, "post", "pedestal"):
            return False
        yaw = _look(pl, p)
        return pl.clear(p, r * 0.85, 0.05) and put.add(model(k), p, yaw, r=r, what=name, take=True)
    return False


class _AsKit:
    """Lets a model of street.py go into this part's list."""

    def __init__(self, k):
        self.k = k

    def add(self, name, arr, pal, emit=None):
        return self.k.add(name, arr, pal, 0.05, emit)


def G_rails(pl):
    return [q for g in pl.G.get("rails") or [] for q in getattr(g, "geoms", [g])]


def power(k, pl, put, els, area):
    """Overland lines: a tower or a pole at every corner of the mapped line, wires between them."""
    n = 0
    for el, t in els:
        if el["type"] != "way" or t.get("power") not in ("line", "minor_line") or t.get("location") == "underground":
            continue
        big = t["power"] == "line"
        prev = None
        for q in el.get("geometry") or []:
            p = Point(area.P(q["lon"], q["lat"])) if q else None
            if p is None or not pl.inner.contains(p):
                prev = None
                continue
            q = pl.kerb(p, 1.4)
            if q is None or not pl.clear(q, 1.0 if big else 0.2):
                prev = None
                continue
            here = (q, pl.gy(q))
            yaw = 90 + yaw_to(prev[0], q) - 90 if prev else 0.0
            h = 28.0
            put.add(mm.lattice(k, h, "pylon") if big else mm.pole(k), q, yaw, r=2.0 if big else 0.3, what="pylons" if big else "power poles", take=True)
            if prev and n < 60 and prev[0].distance(q) < 160:
                a = math.radians(yaw)
                for o, u in (((-3.0, h * 0.66), (3.0, h * 0.66), (0.0, h * 0.9)) if big else ((-1.0, 8.6), (0.0, 8.6), (1.0, 8.6))):
                    x0, y0, z0 = prev[0].x + math.cos(a) * o, prev[1] + u, prev[0].y - math.sin(a) * o
                    x1, y1, z1 = q.x + math.cos(a) * o, here[1] + u, q.y - math.sin(a) * o
                    put.xml.append(f'<rope pos="{x0:.2f} {y0:.2f} {z0:.2f}" slack="0.6" strength="30" color="0.08 0.08 0.08"><location pos="0 0 0"/><location pos="{x1 - x0:.2f} {y1 - y0:.2f} {z1 - z0:.2f}"/></rope>')
                    n += 1
            prev = here


def grid(g, step, rnd, start, most, jitter=0.35, along=None):
    """Points inside g, about `step` apart, the nearest to the start first. along: rows in this direction."""
    x0, z0, x1, z1 = g.bounds
    if along is None:
        P = [(x0 + (i + 0.5 + rnd.uniform(-jitter, jitter)) * step, z0 + (j + 0.5 + rnd.uniform(-jitter, jitter)) * step)
             for i in range(int((x1 - x0) / step) + 1) for j in range(int((z1 - z0) / step) + 1)]
    else:
        a, (u, v) = along, step
        cx, cz, R = (x0 + x1) / 2, (z0 + z1) / 2, math.hypot(x1 - x0, z1 - z0) / 2
        P = [(cx + math.cos(a) * i * u - math.sin(a) * j * v, cz + math.sin(a) * i * u + math.cos(a) * j * v)
             for i in range(-int(R / u), int(R / u) + 1) for j in range(-int(R / v), int(R / v) + 1)]
    if not P:
        return []
    shapely.prepare(g)
    ok = shapely.contains_xy(g, [p[0] for p in P], [p[1] for p in P])
    P = sorted((p for p, o in zip(P, ok) if o), key=lambda p: math.hypot(p[0] - start.x, p[1] - start.y))
    return [Point(p) for p in P[:most]]


def side(g):
    c = list(g.minimum_rotated_rectangle.exterior.coords)
    a, b, d = c[0], c[1], c[2]
    return math.atan2(b[1] - a[1], b[0] - a[0]) if math.dist(a, b) > math.dist(b, d) else math.atan2(d[1] - b[1], d[0] - b[0])


def fill(k, pl, put, areas, rnd, region, season, lat, most):
    """What stands in a wood, a thicket, an orchard, a field or on a beach: the data has the outline only."""
    room = lambda: max(0, most - len(put.xml))  # noqa: E731
    cold = season == "winter"
    for what, g, t in sorted(areas, key=lambda q: q[1].distance(pl.start)):
        g = max(getattr(g, "geoms", [g]), key=lambda q: q.area, default=None)
        if g is None or g.geom_type != "Polygon" or g.area < 12:
            continue
        if what == "wood":
            pine = "needle" in t.get("leaf_type", "") or abs(lat) > 58
            leaf = ["tree_pine_small", "tree_pine2_small", "tree_pine2", "tree_scotspine"] if pine else ["tree_small", "tree_medium", "tree_birch", "tree4", "tree6"]
            for p in grid(g, 5.5, rnd, pl.start, min(140, room())):
                if pl.clear(p, 0.6, 1.2):
                    f = rnd.choice(leaf)
                    f += "_winter" if cold and f in ("tree_small", "tree_medium", "tree_birch", "tree4", "tree6") else ""
                    put.raw(f"BUILT-IN/vox/nature/tree/{f}.vox", p, rnd.uniform(0, 360), pl.gy(p), 0.7, "trees in woods")
            for p in grid(g, 7.0, rnd, pl.start, min(40, room())):
                if pl.clear(p, 0.6, 0.4):
                    put.raw(f"BUILT-IN/vox/nature/bush/bush{rnd.randint(1, 7)}.vox", p, rnd.uniform(0, 360), pl.gy(p), 0.6, "bushes")
        elif what == "scrub":
            for p in grid(g, 2.6 if g.area < 300 else 4.0, rnd, pl.start, min(26, room())):
                if pl.clear(p, 0.45, 0.2):
                    put.raw(f"BUILT-IN/vox/nature/bush/bush{rnd.randint(1, 7)}.vox", p, rnd.uniform(0, 360), pl.gy(p), 0.5, "bushes")
        elif what == "orchard":
            for p in grid(g, (4.5, 5.5), rnd, pl.start, min(110, room()), along=side(g)):
                if pl.clear(p, 0.6, 0.8):
                    put.raw("BUILT-IN/vox/nature/tree/tree_small" + ("_winter" if cold else "") + ".vox", p, rnd.uniform(0, 360), pl.gy(p), 0.7, "orchard trees")
        elif what == "vineyard":
            a = side(g)
            for p in grid(g, (4.1, 2.4), rnd, pl.start, min(150, room()), along=a):
                if pl.clear(p, 0.5, 0.5, 0.0):
                    put.add(mm.hedge(k, 1.5, 4.0, rnd.randrange(2)), p, -math.degrees(a), y=pl.gy(p) - 0.2, r=0.5, what="vines")
        elif what == "field":
            if g.area > 1500:
                a = side(g)
                for p in grid(g, 24.0, rnd, pl.start, min(16, room())):
                    if pl.clear(p, 0.9, 1.0):
                        put.add(mm.bale(k), p, -math.degrees(a) + rnd.uniform(-20, 20), r=1.0, what="hay bales", take=True)
        elif what == "beach" and g.buffer(-6).area > 700 and abs(lat) < 46 and not cold and t.get("surface") not in ("rock", "stones", "pebbles", "shingle"):
            for p in grid(g.buffer(-3), 6.0, rnd, pl.start, min(46, room()), 0.22):
                ys = [pl.gy(Point(p.x + a * 1.3, p.y + b * 1.3)) for a in (-1, 1) for b in (-1, 1)]
                if rnd.random() < 0.75 and max(ys) - min(ys) < 0.5 and pl.clear(p, 1.6):
                    put.add(mm.parasol(k, rnd.randrange(3)), p, _sea(pl, p) + rnd.uniform(-12, 12), r=1.7, what="parasols", take=True)
            if not put.n.get("lifeguards"):
                for p in grid(g.buffer(-4), 30.0, rnd, pl.start, 4):
                    if pl.clear(p, 2.2):
                        put.add(mm.lifeguard(k), p, _sea(pl, p), r=2.4, what="lifeguards", take=True)
                        break


def _sea(pl, p):
    if pl.water is None:
        return 0.0
    e = pl.water.boundary
    return yaw_to(p, e.interpolate(e.project(p)))
