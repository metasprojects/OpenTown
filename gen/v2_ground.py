"""v2 ground: real terrain, Elliott Bay water + seawall, OSM streets at lane width, curbs, sidewalks, plazas, parks,
parking lots, streetcar rails, lane markings, crosswalks at OSM crossings. Writes vox tiles and returns geometry
for the later stages."""
import json
import math
import re

import numpy as np
from PIL import Image, ImageDraw
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box
from shapely.ops import unary_union

import railway
import voxio
from v2_common import aoi_of, BASE_ELEV, VOX, geojson_shape, many as how_many, osm_elements, relation_polygon, way_geom

LANE_W = 3.2
CLASS_LANES = {"motorway": 4, "trunk": 4, "primary": 4, "secondary": 3, "tertiary": 2, "residential": 2,
               "unclassified": 2, "living_street": 2, "service": 1, "trunk_link": 1, "primary_link": 1,
               "secondary_link": 1, "tertiary_link": 1}
# palette (material comes from the index range): dirt 25-28, rock 41-44, masonry 73-104, metal 121-136
PAL = {95: (74, 70, 58), 25: (74, 96, 56), 26: (68, 90, 52), 27: (80, 102, 60), 28: (66, 84, 50),
       41: (72, 70, 66), 42: (66, 64, 60), 43: (78, 75, 70), 44: (74, 70, 58),      # rock: 44 is the sea bed
       73: (53, 54, 57), 74: (56, 57, 60), 75: (51, 52, 55), 76: (58, 59, 62), 77: (49, 50, 53),
       78: (70, 70, 72), 79: (76, 76, 78), 80: (66, 66, 69),
       81: (160, 157, 150), 82: (156, 153, 146), 83: (164, 161, 154), 84: (152, 149, 142), 85: (178, 176, 170),
       86: (214, 214, 208), 87: (206, 166, 42), 88: (124, 84, 70), 89: (116, 77, 64), 90: (133, 92, 77),
       91: (108, 72, 61), 92: (96, 90, 82), 93: (88, 82, 76), 121: (62, 60, 58), 122: (90, 88, 86)}
PAL[94] = (38, 36, 34)          # scorch (war-torn)
PAL.update({81: (150, 147, 141), 82: (146, 143, 137), 83: (154, 151, 145), 84: (142, 139, 133), 85: (170, 168, 162),
            # worn yard concrete/asphalt, poured paths, bare earth, sand
            96: (112, 110, 106), 97: (118, 116, 111), 98: (106, 104, 101), 99: (123, 120, 115),
            100: (138, 134, 127), 101: (133, 129, 122), 102: (143, 139, 132), 103: (129, 125, 119),
            29: (112, 96, 74), 30: (105, 90, 69), 31: (119, 102, 79), 32: (99, 85, 65),
            33: (196, 180, 142), 34: (188, 172, 134), 35: (203, 187, 149), 36: (181, 165, 128),
            37: (132, 124, 112), 38: (124, 116, 105), 39: (140, 132, 120), 40: (116, 109, 99),       # gravel beaches
            177: (84, 82, 80), 178: (93, 91, 88), 179: (102, 99, 95), 180: (112, 108, 103),            # stone setts (hard masonry)
            181: (126, 88, 50), 182: (158, 124, 58), 183: (206, 204, 196)})                                # leaves in the gutter, paper
SETT, SETTS = 177, ("sett", "cobblestone", "unhewn_cobblestone", "paving_stones", "pebblestone")
NONE, ROAD, PARK_LOT, SIDEWALK, CURB, PLAZA, GRASS, WATER, YARD, PATH, DIRT, SAND = range(12)
SOFT = (GRASS, DIRT, SAND)
SEASON_PAL = {
    "winter": {25: (232, 236, 240), 26: (224, 229, 234), 27: (238, 241, 244), 28: (218, 223, 229),
               81: (206, 208, 211), 82: (198, 200, 204), 83: (212, 214, 217), 84: (192, 195, 199), 85: (220, 222, 225),
               88: (196, 186, 184), 89: (188, 178, 176), 90: (204, 194, 190), 91: (182, 172, 170),
               96: (176, 178, 181), 97: (184, 186, 189), 98: (168, 170, 174), 99: (190, 192, 195),
               100: (190, 192, 195), 101: (184, 186, 189), 102: (196, 198, 201), 103: (178, 180, 184),
               177: (120, 121, 123), 178: (132, 133, 135), 179: (144, 145, 147), 180: (156, 157, 159),
               29: (206, 206, 206), 30: (198, 198, 198), 31: (212, 212, 212), 32: (190, 190, 190),
               73: (64, 66, 70), 74: (70, 72, 76), 75: (60, 62, 66), 76: (76, 78, 82), 77: (56, 58, 62)},
    "autumn": {25: (122, 106, 60), 26: (112, 98, 54), 27: (132, 112, 62), 28: (104, 92, 50)},
}



def _speed(v):
    """The number on the sign, from "25 mph", "50" or nothing."""
    m = re.match(r"\s*(\d{1,3})\s*(mph|km/h)?\s*$", v or "")
    return int(m[1]) if m and 5 <= int(m[1]) <= 130 else None


def outline(pts):
    """Corners in the order the game needs: the other way round it shows no water at all (the empty bay of 12-02)."""
    return pts if voxio.ring_area(pts) > 0 else pts[::-1]


def _erode(mask, iterations=1):
    from scipy.ndimage import binary_erosion
    return binary_erosion(mask, structure=np.ones((3, 3), bool), iterations=iterations, border_value=1)


def _edt(mask):
    from scipy.ndimage import distance_transform_edt
    return distance_transform_edt(mask)


def surface_y(y, c, raised):
    """Top of the ground at game height y in cells of c metres. The 10 cm grid puts the road one voxel over y and the
    sidewalk one more; coarse rings land on the same height (within their own cell) instead of half a cell higher."""
    return (round((y + VOX) / c) + (1 if raised else 0)) * c


def sorted_pal(pal):
    """Shade groups in brightness order, so neighbouring indices are neighbouring shades (no speckle)."""
    pal = dict(pal)
    for grp in ((25, 26, 27, 28), (73, 74, 75, 76, 77), (78, 79, 80), (81, 82, 83, 84), (88, 89, 90, 91),
                (96, 97, 98, 99), (100, 101, 102, 103), (29, 30, 31, 32), (33, 34, 35, 36), (37, 38, 39, 40), (177, 178, 179, 180)):
        cols = sorted((pal[i] for i in grp if i in pal), key=lambda c: 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2])
        for i, c in zip([i for i in grp if i in pal], cols):
            pal[i] = c
    return pal

def season_pal(season):
    p = dict(PAL)
    p.update(SEASON_PAL.get(season or "", {}))
    return p


def parse(area):
    roads, peds, parks, lots, rails, crossings, piers, signals = [], [], [], [], [], [], [], []
    bridges = []                               # bridge=yes ways: built as decks by v2_build (never drawn on the ground)
    paths, trails, sand, yards, lawns, grade = [], [], [], [], [], []
    gravel, trees, islands, mixed, works, ports = [], [], [], [], [], []
    gauges = {}
    crossing_tags = []                         # of each point in `crossings`
    from region import look_at
    # a park called "square" or "plaza" is paved (in France a "square" is a garden)
    france = (look_at(area.lat0, area.lon0) or {}).get("name") == "france"
    paved_ = re.compile(r"\b(plaza|piazza|platz|pra[cç]a|pla[cç]a|place)\b" if france else
                        r"\b(plaza|piazza|platz|pra[cç]a|pla[cç]a|square)\b", re.I)
    BRICK, LOOSE = ("brick", "bricks"), ("ground", "dirt", "earth", "gravel", "fine_gravel", "compacted", "unpaved", "sand",
                                         "grass", "mud", "pebblestone", "woodchips", "wood_chips")

    def walk(t):                               # brick only where the map says brick; it used to be every path on Earth
        s = t.get("surface", "").split(":")[0]
        return peds if s in BRICK else trails if s in LOOSE or (not s and t.get("highway") == "path") else paths
    for el in osm_elements(area):
        t = el.get("tags", {})
        if el["type"] == "node":
            if t.get("highway") == "crossing" or t.get("crossing"):
                crossings.append(Point(area.P(el["lon"], el["lat"])))
                crossing_tags.append(t)
            if t.get("highway") == "traffic_signals":
                signals.append(Point(area.P(el["lon"], el["lat"])))
            if t.get("natural") == "tree":
                trees.append(Point(area.P(el["lon"], el["lat"])))
            continue
        geo = relation_polygon(area, el) if el["type"] == "relation" else way_geom(area, el)
        if geo is None or geo.is_empty:
            continue
        hw = t.get("highway")
        if t.get("tunnel") in ("yes", "building_passage") or t.get("layer", "0").startswith("-"):
            continue
        if t.get("bridge") not in (None, "no") and geo.geom_type == "LineString" and (
                hw in CLASS_LANES or hw in ("footway", "path", "cycleway", "pedestrian", "steps")
                or t.get("railway") in railway.KINDS):
            if hw in CLASS_LANES:
                try:
                    n = int(float(t.get("lanes", "").split(";")[0])) if t.get("lanes") else CLASS_LANES[hw]
                except ValueError:
                    n = CLASS_LANES[hw]
                # as wide as the street it carries: the lanes and a sidewalk either side
                d_ = {"g": geo, "w": area.m(max(1, min(8, n)) * LANE_W + 4.0), "kind": "road", "cls": hw, "walk": area.m(2.0),
                      "lanes": max(1, min(8, n)), "oneway": t.get("oneway") == "yes"}
                # freeway viaducts and very long spans: nobody maps how high they stand, and guessed ones were the giant
                # decks over the city. They run on the ground instead (never on water): a road, not a hole in the map.
                if hw.startswith(("motorway", "trunk")) or hw.endswith("_link") or geo.length * area.scale > 150.0:
                    grade.append(dict(d_))
                else:
                    bridges.append(d_)
            elif hw:
                bridges.append({"g": geo, "w": area.m(3.0), "kind": "foot", "cls": hw})
            else:
                bridges.append({"g": geo, "w": area.m(4.5), "kind": "rail", "cls": "rail"})
            continue
        if hw in CLASS_LANES and geo.geom_type == "LineString" and t.get("bridge") != "yes":
            lanes = t.get("lanes")
            try:
                n = int(float(lanes.split(";")[0])) if lanes else CLASS_LANES[hw]
            except ValueError:
                n = CLASS_LANES[hw]
            n = max(1, min(8, n))
            park = 2.4 * (2 if hw in ("secondary", "tertiary", "residential", "unclassified") else 0)
            top_ = t.get("surface", "").split(":")[0]
            roads.append({"g": geo, "cls": hw, "lanes": n, "w": area.m(n * LANE_W + park), "oneway": t.get("oneway") == "yes", "name": t.get("name:en") or t.get("name"), "speed": _speed(t.get("maxspeed")),
                          "top": "sett" if top_ in SETTS else "brick" if top_ in BRICK else top_, "plain": t.get("lane_markings") == "no"})
        elif hw == "pedestrian" or (t.get("area") == "yes" and hw in ("footway", "pedestrian")):
            walk(t).append(geo if geo.geom_type != "LineString" else geo.buffer(area.m(2.5)))
        elif hw in ("footway", "path", "steps", "cycleway") and geo.geom_type == "LineString" \
                and t.get("footway") not in ("sidewalk", "crossing", "traffic_island") and t.get("cycleway") != "crossing":
            walk(t).append(geo.buffer(area.m(1.5 if hw == "cycleway" else 1.2)))
        if t.get("leisure") in ("park", "garden", "playground", "pitch", "golf_course", "nature_reserve", "dog_park") \
                or t.get("landuse") in ("grass", "recreation_ground", "forest", "meadow", "cemetery", "village_green", "orchard",
                                        "vineyard", "flowerbed", "allotments", "greenery") \
                or t.get("natural") in ("scrub", "grassland", "wood", "heath", "shrubbery", "wetland"):
            if geo.geom_type != "LineString":
                if t.get("leisure") == "park" and paved_.search(t.get("name") or "") and geo.area < area.m(100.0) ** 2:
                    peds.append(geo)
                else:
                    parks.append(geo)
        elif t.get("natural") in ("sand", "beach", "dune", "shingle") and geo.geom_type != "LineString":
            sand.append(geo)
            if t.get("natural") == "shingle" or t.get("surface") in ("gravel", "fine_gravel", "pebbles", "pebblestone", "shingle", "stones", "rock"):
                gravel.append(geo)
        if (t.get("area:highway") == "traffic_island" or t.get("traffic_calming") == "island") and geo.geom_type != "LineString":
            islands.append(geo)
        if t.get("landuse") in ("industrial", "port", "harbour", "railway") and geo.geom_type != "LineString":
            works.append(geo)
            if t["landuse"] in ("port", "harbour") or t.get("industrial") in ("port", "harbour", "container_terminal", "depot"):
                ports.append(geo)
        if t.get("amenity") == "parking" and geo.geom_type != "LineString" and t.get("parking") not in ("underground", "multi-storey"):
            lots.append(geo)
        if t.get("railway") in railway.KINDS and geo.geom_type == "LineString":
            rails.append(geo)
            gauges[geo.wkb] = railway.gauge(t) / 2
        if t.get("man_made") == "pier":
            piers.append(geo if geo.geom_type != "LineString" else geo.buffer(area.m(4)))
    water = []
    for f in area.water_features():
        s = geojson_shape(area, f["g"])
        if s is not None and s.geom_type in ("Polygon", "MultiPolygon"):
            water.append(s.buffer(0))
    wet = unary_union(water).buffer(area.m(1.0)) if water else None
    for d_ in grade:
        g = d_["g"] if wet is None else d_["g"].difference(wet)
        roads += [dict(d_, g=q) for q in getattr(g, "geoms", [g]) if q.geom_type == "LineString" and q.length > area.m(8.0)]
    small = [r_ for r_ in roads if r_["cls"] in ("residential", "living_street", "service", "unclassified")]
    said = [r_ for r_ in small if r_.get("top")]
    if len(said) >= 8 and sum(r_["top"] == "sett" for r_ in said) > 0.6 * len(said):      # an old town: the lanes nobody described too
        for r_ in small:
            r_["top"] = r_.get("top") or "sett"
    lf = area.d / "land_use.json"
    for f in (json.loads(lf.read_text(encoding="utf-8")) if lf.exists() else []):
        sub, cls = f.get("subtype"), f.get("class")
        if sub in ("developed", "medical", "education") and cls not in ("industrial", "port", "quarry", "railway", "construction") \
                and (s0 := geojson_shape(area, f["g"])) is not None and s0.geom_type in ("Polygon", "MultiPolygon"):
            mixed.append(s0.buffer(0))                          # paved in a town, gardens and grass in a village
            continue
        dst = (yards if sub in ("developed", "construction", "transportation", "military", "medical", "education", "resource_extraction",
                                "landfill", "aerodrome") or cls in ("stadium", "marina")
               else lawns if sub in ("residential", "agriculture", "religious", "managed", "golf", "campground", "protected") else None)
        if dst is None:
            continue
        s = geojson_shape(area, f["g"])
        if s is not None and s.geom_type in ("Polygon", "MultiPolygon"):
            dst.append(s.buffer(0))
            if cls in ("industrial", "port", "railway"):
                works.append(s.buffer(0))
            if cls == "port":
                ports.append(s.buffer(0))
    return dict(gauges=gauges, crossing_tags=crossing_tags, works=works, ports=ports, mixed=mixed, gravel=gravel, trees=trees, islands=islands, roads=roads, peds=peds, parks=parks, lots=lots, rails=rails, crossings=crossings, piers=piers,
                paths=paths, trails=trails, sand=sand, yards=yards, lawns=lawns, signals=signals, water=unary_union(water) if water else None, bridges=bridges)


def beside(g, d, side):
    """Lines d metres to one side of g (a line, or the pieces of one)."""
    out = []
    for p in getattr(g, "geoms", [g]):
        if p.geom_type == "LineString" and p.length > 0.5:
            o = p.parallel_offset(d, side, join_style=2)
            out += [q for q in getattr(o, "geoms", [o]) if not q.is_empty]
    return MultiLineString(out)


def deck_profile(area, br, ln, roads, rails, water, top, end_y):
    """Heights of a bridge deck along ln: street level at both ends, clear of what truly crosses under its middle.
    Returns (s, points, ground, deck, gap): gap = the smallest clear height under the deck, None if nothing is under it."""
    from scipy.ndimage import gaussian_filter1d
    Lb = ln.length
    ssb = np.linspace(0.0, Lb, max(2, int(Lb / 0.5) + 1))
    Pb = [ln.interpolate(s) for s in ssb]
    gnd = np.array([top(p.x, p.y) for p in Pb], dtype=float)
    y0, y1 = end_y(Pb[0], ln.interpolate(min(Lb, 1.0))), end_y(Pb[-1], ln.interpolate(max(0.0, Lb - 1.0)))
    ends = min(area.m(6.0), Lb / 4)

    def crossing(lines):
        """Buffers of the lines that cross the middle of the span (not the streets the bridge itself runs into)."""
        out = []
        for g, w in lines:
            if g.intersects(ln):
                x = g.intersection(ln)
                if any(ends < ln.project(q if q.geom_type == "Point" else q.centroid) < Lb - ends for q in getattr(x, "geoms", [x])):
                    out.append(g.buffer(w / 2, cap_style=2))
        return unary_union(out) if out else None
    ru, tu = crossing([(r["g"], r["w"]) for r in roads]), crossing([(g, area.m(3.0)) for g in rails])
    inside = (ssb > ends) & (ssb < Lb - ends)
    has = lambda u: np.array([u.contains(p) for p in Pb]) & inside if u is not None else np.zeros(len(Pb), bool)  # noqa: E731
    on_r, on_t = has(ru), has(tu)
    on_w = has(water) if water is not None and not water.is_empty else np.zeros(len(Pb), bool)
    wl = float(area.water_y(water)) if on_w.any() else 0.0
    req = gnd + 0.3
    req = np.where(on_r, gnd + area.m(4.8), np.where(on_t, gnd + area.m(5.5), req))
    req = np.where(on_w, np.maximum(req, wl + area.m(3.0)), req)
    lin = y0 + (y1 - y0) * ssb / max(Lb, 1e-6)
    thick = 5 if area.scale < 2.5 else 2                    # deck, in voxels: half a metre is two metres in a 1:4 map
    under = on_r | on_t
    for climb in ((0.10, 0.16, 0.22) if br["kind"] != "foot" else (0.10, 0.18, 0.30)):
        ramp = np.minimum(y0 + climb * ssb, y1 + climb * (Lb - ssb))        # a gentle climb from either end first
        yd = np.maximum(lin, np.minimum(req, ramp))
        if len(yd) > 5:                                     # one smooth arch, not a ramp, a kink and a shelf
            wt_ = np.minimum(1.0, np.minimum(ssb, Lb - ssb) / max(1e-6, min(4.0, Lb / 3)))
            yd = lin + gaussian_filter1d(yd - lin, max(1.0, min(len(yd) / 7, 8.0)), mode="nearest") * wt_
        yd[0], yd[-1] = y0, y1
        gap = float((yd - gnd)[under].min()) - thick * VOX if under.any() else None
        if gap is None or gap >= area.m(3.2):
            break
    if gap is None and on_w.any():
        gap = float((yd - wl)[on_w].min()) - thick * VOX + area.m(2.3)      # over water any dry deck will do
    return ssb, Pb, gnd, yd, gap


def plan_bridges(area, D, aoi, water):
    """Which mapped bridges become decks. A bridge drawn in several pieces is one bridge (each piece used to come down to
    the street in mid-air), and one that crosses nothing, or cannot get high enough for traffic under it, is an ordinary
    street on the ground: never a slab across the lanes, never a hole in the road."""
    from shapely.ops import linemerge
    out, n = [], dict(decks=0, flat=0)
    top = lambda x, z: float(area.world_y(np.array([x]), np.array([z]), road=True)[0]) + VOX  # noqa: E731
    for kind in ("road", "foot", "rail"):
        ways = [b for b in D["bridges"] if b["kind"] == kind]
        if not ways:
            continue
        m = linemerge(MultiLineString([b["g"] for b in ways])) if len(ways) > 1 else ways[0]["g"]
        for ln in getattr(m, "geoms", [m]):
            own = max(ways, key=lambda b: b["g"].intersection(ln.buffer(0.01)).length)
            br = dict(own, g=ln)
            c = ln.intersection(aoi.buffer(-2))
            c = max(getattr(c, "geoms", [c]), key=lambda q: q.length)
            ok = False
            if c.geom_type == "LineString" and c.length > area.m(3.0) and ln.length * area.scale <= (260.0 if kind == "road" else 420.0):
                s, P, gnd, yd, gap = deck_profile(area, br, c, D["roads"], D["rails"], water, top, lambda p, q: top(p.x, p.y))
                lin = yd[0] + (yd[-1] - yd[0]) * s / max(c.length, 1e-6)
                ok = gap is not None and gap >= area.m(2.3) and float((yd - np.maximum(gnd, lin)).max()) <= area.m(7.5) + 0.5
            if ok:
                n["decks"] += 1
                out.append(br)
                continue
            n["flat"] += 1
            g = ln if water is None else ln.difference(water.buffer(area.m(1.0)))
            for q in getattr(g, "geoms", [g]):
                if q.geom_type != "LineString" or q.length < area.m(2.0):
                    continue
                if kind == "road":
                    D["roads"].append({"g": q, "cls": br["cls"], "lanes": br["lanes"], "w": br["w"] - 2 * br["walk"], "oneway": br["oneway"]})
                elif kind == "foot":
                    D["paths"].append(q.buffer(area.m(1.2)))
                else:
                    D["rails"].append(q)
    D["bridges"] = out
    return n


def fit_streets(area, roads, bpolys):
    """Lanes and parking are guesses from the class of a street; the houses along it are not. A guessed 11 m street in an
    old town ran from wall to wall, under the houses, with no sidewalk left."""
    from shapely.strtree import STRtree
    t = STRtree(bpolys)
    for r in roads:
        g = r["g"]
        if r["cls"].startswith(("motorway", "trunk")) or g.length < area.m(4.0):
            continue
        d = [float(bpolys[int(t.nearest(p))].distance(p)) for p in
             (g.interpolate(s) for s in np.linspace(0.08, 0.92, max(3, min(24, int(g.length / area.m(6.0))))) * g.length)]
        room = 2 * (float(np.percentile(d, 30)) - area.m(1.3))
        if room < r["w"]:
            r["w"] = max(area.m(3.0), min(r["w"], room))


def medians(area, D):
    """Planted strips in the middle of a street. A street mapped as two one-way halves was paved over from kerb to kerb,
    and its trees dropped for standing on the road: a tree-lined avenue became one bare sheet of asphalt."""
    from shapely.strtree import STRtree
    lines = [r["g"] for r in D["roads"]]
    if not lines:
        return None
    tree = STRtree(lines)
    keep = area.m(2.3)                                 # half a lane and a bit: clear of every centre line
    dist = lambda g: float(lines[int(tree.nearest(g))].distance(g))  # noqa: E731
    near = [p for p in D["trees"] if area.m(3.0) <= dist(p) and any(lines[int(k)].distance(p) < D["roads"][int(k)]["w"] / 2
                                                                    for k in tree.query(p.buffer(area.m(12.0))))]
    # only trees with road on two sides: the ones at the outer kerb stay where they are
    between = []
    for p in near:
        a_ = []
        for k in tree.query(p.buffer(area.m(9.0))):
            g = lines[int(k)]
            if g.distance(p) < area.m(9.0):
                q = g.interpolate(g.project(p))
                a_.append(math.atan2(q.y - p.y, q.x - p.x))
        if any(math.cos(u - v) < -0.6 for i, u in enumerate(a_) for v in a_[i + 1:]):
            between.append(p)
    parts = [p.buffer(area.m(1.3)) for p in between]
    for i, p in enumerate(between):
        for q in between[i + 1:]:
            if p.distance(q) <= area.m(17.0):
                ln = LineString([p, q])
                if dist(ln) >= keep:
                    parts.append(ln.buffer(area.m(1.2)))
    parts += [g for g in D["islands"] if g.area > area.m(1.0) ** 2]
    out = unary_union(parts) if parts else None
    return None if out is None or out.is_empty else out


def heal(poly, r):
    """Two street pieces that meet at a slight angle leave a thin wedge open between their square ends. It was drawn as
    a strip of sidewalk with its own kerb: a bar lying across the lane. Close every gap under 2 r and every tiny hole."""
    q = poly.buffer(r, join_style=2, mitre_limit=2.0).buffer(-r, join_style=2, mitre_limit=2.0).union(poly)
    out = [Polygon(g.exterior, [h for h in g.interiors if Polygon(h).area > (2.5 * r) ** 2]) for g in getattr(q, "geoms", [q]) if g.geom_type == "Polygon"]
    return unary_union(out) if out else poly


def kerb_bars(typ, c):
    """Kerb cells with asphalt close by on two opposite sides: a loose kerb lying in the road (square metres)."""
    road, k = typ == ROAD, max(1, int(round(0.5 / c)))
    bar = np.zeros_like(road)
    for ax in (0, 1):
        a, b = np.zeros_like(road), np.zeros_like(road)
        for d in range(1, k + 1):
            a |= np.roll(road, d, ax)
            b |= np.roll(road, -d, ax)
        bar |= a & b
    return float((bar & (typ == CURB)).sum()) * c * c


def build(area, cfg, out_vox, bpolys, rnd):
    half = area.half
    n = int(round(2 * half / VOX))
    aoi = aoi_of(area, cfg)
    D = parse(area)
    all_water = D["water"]
    planned = plan_bridges(area, D, aoi, all_water.intersection(aoi.buffer(2)) if all_water is not None else None)
    bf = area.d / "buildings.json"
    houses = bpolys or [geojson_shape(area, b["g"]) for b in (json.loads(bf.read_text(encoding="utf-8")) if bf.exists() else [])]
    houses = [q for p in houses if p is not None for q in getattr(p, "geoms", [p]) if q.geom_type == "Polygon" and not q.is_empty]
    if houses:
        fit_streets(area, D["roads"], houses)
    piers = unary_union(D["piers"]) if D["piers"] else None
    water = D["water"].intersection(aoi.buffer(2)) if (D["water"] is not None and cfg.get("opts", {}).get("water", True)) else None
    road_poly = unary_union([r["g"].buffer(r["w"] / 2, cap_style=2, join_style=2) for r in D["roads"]]).intersection(aoi.buffer(5))
    road_poly = heal(road_poly, area.m(0.8))
    if water is not None:
        road_poly = road_poly.difference(water)
    med = medians(area, D)
    if med is not None:
        road_poly = road_poly.difference(med)
    D["bed"], D["ties"] = None, []
    if D["rails"] and area.scale <= 1:
        D["tracks"] = railway.tracks(area, osm_elements(area))
        D["bed"], D["ties"] = railway.bed(D, road_poly)

    O = cfg.get("opts", {})
    tiny = area.scale > 1                      # markings, crosswalks and rails are thinner than a voxel below 1:1
    war = max(0.0, min(1.0, float(O.get("war", 0) or 0)))
    pal = sorted_pal(season_pal(O.get("season")))
    out_vox.mkdir(parents=True, exist_ok=True)
    tiles, stats = [], {"ground_voxels": 0, "ground_layers": [], "bridges_flat": planned["flat"]}
    # one sea, one level: small pieces of a bay cut off by a pier read a few decimetres higher in the height data
    bodies = [p for p in getattr(water, "geoms", [water]) if p.geom_type == "Polygon" and p.area > 1.0] if water is not None else []
    sea_lvl = float(area.water_y(max(bodies, key=lambda p: p.area))) if bodies else 0.0

    def level(p):
        v = float(area.water_y(p))
        return sea_lvl if abs(v - sea_lvl) < area.m(1.6) else v
    layer_maps = []                            # (cell, outer, inner, ground type per cell): props read the exact cell

    # what open land is made of: how built-up the 40 m around it is (share under buildings), on a 2 m grid
    gm, gc = half + 10, max(1.0, 2.0 / area.scale)
    gn = int(math.ceil(2 * gm / gc))
    Bd = Image.new("L", (gn, gn), 0)
    bd = ImageDraw.Draw(Bd)
    Bb = Image.new("L", (gn, gn), 0)
    bb_ = ImageDraw.Draw(Bb)
    bf = area.d / "buildings.json"
    for p_ in bpolys or [geojson_shape(area, b["g"]) for b in (json.loads(bf.read_text(encoding="utf-8")) if bf.exists() else [])]:
        for p in getattr(p_, "geoms", [p_]) if p_ is not None else []:
            if p.geom_type == "Polygon" and not p.is_empty:
                xy_ = [((x + gm) / gc, (z + gm) / gc) for x, z in p.exterior.coords]
                bd.polygon(xy_, fill=255)
                if p.area * area.scale ** 2 > 350:
                    bb_.polygon(xy_, fill=255)
    from scipy.ndimage import gaussian_filter as _gauss
    built = _gauss(np.array(Bd, dtype=np.float32) / 255.0, area.m(28.0) / gc, mode="nearest")
    # big buildings only, over a wider area: downtowns and docks, where unmapped land is a yard and not a lawn
    town = _gauss(np.array(Bb, dtype=np.float32) / 255.0, area.m(130.0) / gc, mode="nearest")
    big_roads = [r["g"].buffer(r["w"] / 2 + area.m(4.0), cap_style=2, join_style=2) for r in D["roads"]
                 if r["cls"] not in ("service", "motorway", "trunk", "motorway_link", "trunk_link")]
    # beaches slope down to the water instead of ending in a wall (they keep their height where they meet other land)
    beach_, shallow, near_sand, pier_near, SHALLOW = None, None, None, None, max(4.0, area.m(18.0))      # sea floor drawn as a slope this far out from a beach
    if water is not None and any(not g.is_empty for g in D["sand"]):
        Bw, Bs = Image.new("1", (gn, gn), 0), Image.new("1", (gn, gn), 0)
        for im_, geoms in ((Bs, D["sand"]), (Bw, [water])):
            dr_ = ImageDraw.Draw(im_)
            for g in geoms:
                for p in (g.geoms if hasattr(g, "geoms") else [g]):
                    if p.geom_type == "Polygon" and not p.is_empty:
                        dr_.polygon([((x + gm) / gc, (z + gm) / gc) for x, z in p.exterior.coords], fill=1)
                        for h_ in p.interiors:
                            dr_.polygon([((x + gm) / gc, (z + gm) / gc) for x, z in h_.coords], fill=0)
        wet_ = np.array(Bw, dtype=bool)
        if wet_.any():
            from scipy.ndimage import binary_closing, binary_dilation as ndi_dilate, distance_transform_edt
            sand_ = np.array(Bs, dtype=bool)
            Bp = Image.new("1", (gn, gn), 0)                     # a beach need not climb up to the quay or pier beside it
            for g in D["piers"]:
                for p in getattr(g, "geoms", [g]):
                    if p.geom_type == "Polygon" and not p.is_empty:
                        ImageDraw.Draw(Bp).polygon([((x + gm) / gc, (z + gm) / gc) for x, z in p.exterior.coords], fill=1)
            soft = binary_closing(np.pad(wet_ | sand_ | np.array(Bp, dtype=bool), 3), np.ones((3, 3), bool), iterations=2)[3:-3, 3:-3]
            dw_, (nj, ni) = distance_transform_edt(~wet_, return_indices=True)      # (outlines of sand and sea rarely touch)
            # the level the water is DRAWN at, per water body (the height map next to it can be metres off)
            Lw = Image.new("F", (gn, gn), 0.0)
            dl_ = ImageDraw.Draw(Lw)
            for p in (water.geoms if hasattr(water, "geoms") else [water]):
                if p.geom_type == "Polygon" and not p.is_empty:
                    dl_.polygon([((x + gm) / gc, (z + gm) / gc) for x, z in p.exterior.coords], fill=level(p))
            lev = np.array(Lw, dtype=np.float32)[nj, ni]
            ds_ = (_edt(~sand_) if sand_.any() else np.full(wet_.shape, 1e6)) * gc
            pier_near = ndi_dilate(np.array(Bp, dtype=bool), np.ones((3, 3), bool), iterations=2)
            beach_ = (dw_.astype(np.float32) * gc, _edt(soft).astype(np.float32) * gc, lev, np.minimum(ds_, 1e4).astype(np.float32))
            shallow = wet_ & (ds_ < SHALLOW)
            near_sand = ndi_dilate(sand_ | shallow, np.ones((3, 3), bool))

    def shore_y(X, Z, y, m=None, sea=None, land=None, c=None):
        """Height y with the beaches lowered: 1 in 10 up from the water, about 1 in 4 down from the land behind (steeper
        on a narrow beach: it always reaches the water), and on under the surface at 1 in 5. m: the cells of sand and
        shallow sea floor (without it: everything within 2 m of them, for the rock under the ground).
        land: the other land on the drawing grid of c metres; a beach begins at its height (on the 2 m grid alone a steep, narrow
        beach began up to 1 m lower)"""
        if beach_ is None:
            return y
        from scipy.ndimage import map_coordinates
        at = [(np.asarray(Z) + gm) / gc - 0.5, (np.asarray(X) + gm) / gc - 0.5]
        if m is None:
            m = near_sand[tuple(np.clip(np.round(v).astype(int), 0, gn - 1) for v in at)]
        if not np.any(m):
            return y
        dw, dl, lv, ds = (map_coordinates(f, at, order=1, mode="nearest") for f in beach_)
        if land is not None and land.any():
            by_pier = pier_near[tuple(np.clip(np.round(v).astype(int), 0, gn - 1) for v in at)]
            df = _edt(~(land & ~by_pier)) * c if (land & ~by_pier).any() else np.full(dl.shape, 1e3)
            t_ = np.clip(df / 3.0, 0.0, 1.0)
            dl = np.where(df < 3.0, df * (1 - t_) + np.maximum(dl, df) * t_, dl)
        edge = lv - 0.25                                       # just under the surface, which reaches 0.5 m over the sand
        out = np.maximum(np.minimum(y, edge + 0.10 * dw), y - 0.25 * dl)
        r = dl / np.maximum(dl + dw, 1e-3)
        out = np.where(dl > 0.01, np.minimum(out, y + (edge - y) * r * r), out)
        low = (dw < 0.5) & (dl > 0.01)
        if sea is not None:                                    # sea floor against a quay wall stays sea floor (it climbed the wall)
            low = low | sea
        return np.where(m, np.where(low, np.minimum(out, edge - 0.2 * ds), out), y)

    # banks and verges along freeways are green, also in the middle of a city
    verges = [r["g"].buffer(r["w"] / 2 + area.m(26.0), cap_style=2, join_style=2) for r in D["roads"]
              if r["cls"] in ("motorway", "motorway_link")]

    junc = {}

    def junctions(roads):
        """Where streets cross: discs over the crossing area. The two halves of one street running side by side don't count."""
        from shapely.strtree import STRtree
        rs = [r for r in roads if r["cls"] != "service"]
        if not rs:
            return None
        t_, out = STRtree([r["g"] for r in rs]), []

        def way(g, p):
            s = g.project(p)
            a, b = g.interpolate(max(0.0, s - 3)), g.interpolate(min(g.length, s + 3))
            return math.atan2(b.y - a.y, b.x - a.x)
        for i, r in enumerate(rs):
            for k in t_.query(r["g"]):
                k = int(k)
                if k <= i:
                    continue
                x = r["g"].intersection(rs[k]["g"])
                for p in getattr(x, "geoms", [x]):
                    if p.geom_type != "Point" or p.is_empty:
                        continue
                    if abs(math.sin(way(r["g"], p) - way(rs[k]["g"], p))) > 0.35:        # a real crossing, not a way split in two
                        out.append(p.buffer(max(r["w"], rs[k]["w"]) / 2 + area.m(2.5)))
        return unary_union(out) if out else None

    def zebras():
        """Crosswalks as lists of bars, painted the way the map data says (stripes, pairs of stripes, two lines, nothing at all),
        with ribbed paving for the blind and refuge islands where they are mapped. OSM marks a crossing with one point, often in the middle of a junction or on its
        corner: the crosswalk slides along its street until it is clear of every street that runs across, stays on the
        asphalt, and never lies over another one."""
        from shapely.strtree import STRtree
        rs = [r for r in D["roads"] if r["w"] >= 3]
        if not rs or not D["crossings"]:
            return [], None
        polys = [r["g"].buffer(r["w"] / 2, cap_style=2) for r in rs]
        lines, areas, done, out = STRtree([r["g"] for r in rs]), STRtree(polys), [], []

        def way(g, s):
            a, b = g.interpolate(max(0.0, s - 1.5)), g.interpolate(min(g.length, s + 1.5))
            n_ = math.hypot(b.x - a.x, b.y - a.y) or 1.0
            return (b.x - a.x) / n_, (b.y - a.y) / n_

        def lay(k, s):
            g, w = rs[k]["g"], rs[k]["w"]
            p, (ux, uz) = g.interpolate(s), way(g, s)
            hw = w / 2 - 0.2
            q = Polygon([(p.x + ux * a - uz * b, p.y + uz * a + ux * b) for a, b in ((-1.5, -hw), (1.5, -hw), (1.5, hw), (-1.5, hw))])
            return q, p, ux, uz, hw
        yellow = (area.lon0 < -30 and area.lat0 > 14) or area.lon0 > 60
        for cr, tags in zip(D["crossings"], D["crossing_tags"]):
            near_ = sorted((rs[int(k)]["g"].distance(cr) + (3.0 if rs[int(k)]["cls"] == "service" else 0.0), int(k)) for k in lines.query(cr.buffer(6)))
            if not near_ or near_[0][0] > 6:
                continue
            k = near_[0][1]
            g = rs[k]["g"]
            s0 = g.project(cr)
            for d in sorted(np.arange(-12.0, 12.1, 0.5), key=abs):
                s = s0 + float(d)
                if not 1.6 <= s <= g.length - 1.6:
                    continue
                q, p, ux, uz, hw = lay(k, s)
                bad = 0.0
                for m in areas.query(q):
                    m = int(m)
                    if m == k:
                        continue
                    vx, vz = way(rs[m]["g"], rs[m]["g"].project(p))
                    if abs(ux * vz - uz * vx) > 0.35:                   # that street runs across, not alongside
                        bad += q.intersection(polys[m]).area
                if bad > 0.03 * q.area:
                    continue
                if any(q.distance(o) < 1.0 for o in done):              # there is one already: a second point of the same
                    break
                done.append(q)
                bars = []
                how = tags.get("crossing:markings") or ("no" if tags.get("crossing") in ("unmarked", "informal", "no") else "zebra")

                def bar(a0, a1, b0, b1):
                    if road_poly.contains(Point(p.x + ux * (a0 + a1) / 2 - uz * (b0 + b1) / 2, p.y + uz * (a0 + a1) / 2 + ux * (b0 + b1) / 2)):
                        bars.append([(p.x + ux * a - uz * e, p.y + uz * a + ux * e) for a, e in ((a0, b0), (a1, b0), (a1, b1), (a0, b1))])
                if how in ("lines", "ladder", "ladder:skewed", "ladder:paired", "dashes", "dots", "lines:paired"):          # across the street, at both edges
                    for b in np.arange(-hw, hw - 0.4, 1.0):
                        for a in (-1.6, 1.4):
                            bar(a, a + 0.2, b, min(hw, b + (0.5 if how in ("dashes", "dots") else 1.0)))
                if how not in ("no", "surface", "lines", "lines:paired", "dashes", "dots"):
                    for b in np.arange(-hw, hw - 0.45, 1.4 if "paired" in how else 1.0):
                        for a0, a1 in (((-1.5, -0.25), (0.25, 1.5)) if "double" in how else ((-1.5, 1.5),)):
                            if "paired" in how:
                                bar(a0, a1, b, b + 0.2)
                                bar(a0, a1, b + 0.55, b + 0.75)
                            else:
                                bar(a0, a1, b, b + 0.5)
                out.append(bars)
                at = lambda a, b: (p.x + ux * a - uz * b, p.y + uz * a + ux * b)  # noqa: E731,B023
                if tags.get("tactile_paving") == "yes" or (yellow and area.lon0 > 60 and tags.get("tactile_paving") != "no"):
                    for v_ in (1, -1):
                        b0, b1 = (hw + 0.45) * v_, (hw + 1.15) * v_
                        junc.setdefault("tactile", []).append(([at(-1.3, b0), at(1.3, b0), at(1.3, b1), at(-1.3, b1)], 5 if yellow else 6))
                if tags.get("crossing:island") == "yes" and hw >= 4.0 and not rs[k]["oneway"]:
                    for a0, a1 in ((2.0, 4.6), (-4.6, -2.0)):
                        q_ = Polygon([at(a0, -0.6), at(a1, -0.6), at(a1, 0.6), at(a0, 0.6)])
                        if 5.0 < s < g.length - 5.0 and road_poly.contains(q_.buffer(1.5)) and not any(q_.intersects(o) for o in done):
                            junc.setdefault("refuges", []).append(q_)
                break
        stats["crosswalks"], stats["tactile"], stats["refuges"] = sum(bool(b) for b in out), len(junc.get("tactile") or []), len(junc.get("refuges") or [])
        return out, (unary_union([q.buffer(0.8) for q in done]) if done else None)

    def paint_types(c, outer, n):
        """What the ground is made of and what is painted on it, on a grid of c metre cells: (types, shallows, marks, raster)."""
        def px(x, z):
            return ((x + outer) / c, (z + outer) / c)

        def raster(geoms, img, val, line_w=None):
            """Paint val where the shapes are. Holes keep what was under them: the road network's holes are the city
            blocks, and painting them 0 used to wipe out every park, lot, plaza and kerb inside a block."""
            mk = Image.new("1", img.size, 0)
            dr = ImageDraw.Draw(mk)
            for g in geoms:
                for p in (g.geoms if hasattr(g, "geoms") else [g]):
                    if p.is_empty:
                        continue
                    if p.geom_type == "Polygon":
                        dr.polygon([px(*q) for q in p.exterior.coords], fill=1)
                        for h in p.interiors:
                            dr.polygon([px(*q) for q in h.coords], fill=0)
                    elif p.geom_type == "LineString":
                        dr.line([px(*q) for q in p.coords], fill=1, width=line_w or 2)
            img.paste(val, mask=mk)

        ii_ = np.clip(((np.arange(n) + 0.5) * c - outer + gm) / gc, 0, gn - 1).astype(np.int32)
        dense = built[np.ix_(ii_, ii_)]                    # sampled per cell: 0 open country .. 1 solid roof
        # open land is not one endless sidewalk: grass outside towns and round houses, worn concrete in dense blocks and
        # yards; sidewalks run along the streets of built-up places only
        T = Image.new("L", (n, n), GRASS)
        raster(D["lawns"], T, GRASS)
        raster(D["yards"], T, YARD)
        if D["mixed"]:
            Mx = Image.new("L", (n, n), 0)
            raster(D["mixed"], Mx, 1)
            T.paste(YARD, mask=Image.fromarray((np.array(Mx) > 0) & ((dense > 0.14) | (town[np.ix_(ii_, ii_)] > 0.02))))
            del Mx
        T.paste(YARD, mask=Image.fromarray((dense > 0.28) | (town[np.ix_(ii_, ii_)] > 0.05)))
        raster(verges, T, GRASS)
        raster(D["piers"], T, YARD)                        # a pier is never a lawn
        W_ = Image.new("L", (n, n), 0)
        raster(big_roads, W_, 1)
        T.paste(SIDEWALK, mask=Image.fromarray((np.array(W_) > 0) & (dense > 0.03)))
        del W_
        raster(D["parks"], T, GRASS)
        raster(D["sand"], T, SAND)
        raster(D["lots"], T, PARK_LOT)
        raster(D["trails"], T, DIRT)
        raster(D["paths"], T, PATH)
        raster(D["peds"], T, PLAZA)
        raster([road_poly], T, ROAD)
        if med is not None:
            raster([med], T, GRASS)
        if water is not None:
            raster([water], T, WATER)
        typ = np.array(T, dtype=np.uint8)
        shal = (typ == WATER) & shallow[np.ix_(ii_, ii_)] if shallow is not None else None
        road = typ == ROAD
        near = np.zeros_like(road)
        rr = 2 if c <= 0.2 else 1
        for dz in range(-rr, rr + 1):
            for dx in range(-rr, rr + 1):
                near |= np.roll(np.roll(road, dz, 0), dx, 1)
        # a kerb on every town road edge, a strip of bare earth beside country roads
        edge_ = near & np.isin(typ, (SIDEWALK, GRASS, PLAZA, YARD, PATH, DIRT, SAND))
        typ = np.where(edge_, np.where(dense > 0.03, CURB, np.where(typ == GRASS, DIRT, typ)), typ).astype(np.uint8)
        del dense, edge_
        # markings: 2 = white, 3 = yellow, 4 = rail (none in 50 cm rings, too coarse)
        M = Image.new("L", (n, n), 0)
        md = ImageDraw.Draw(M)
        fine = c <= 0.2 and not tiny
        if "clear" not in junc:
            junc["clear"] = junctions(D["roads"])
        if "zebras" not in junc and fine:
            junc["zebras"], junc["zebra_area"] = zebras() if O.get("crosswalks", True) else ([], None)
        clear_ = unary_union([q for q in (junc.get("clear"), junc.get("zebra_area")) if q is not None]) if fine else junc.get("clear")
        clear_ = None if clear_ is None or clear_.is_empty else clear_          # lane lines stop short of a crosswalk
        lanes_ = O.get("markings", True) and (fine or (tiny and c <= 0.1 and area.scale <= 6))
        for r in (D["roads"] if lanes_ else []):
            if tiny and not r["cls"].startswith(("motorway", "trunk", "primary")):
                continue                                                     # a voxel is 40 cm there: only the big roads
            g, w = r["g"], r["w"]
            if r["cls"] in ("service",) or r.get("plain") or r.get("top") in ("sett", "brick"):      # nobody paints lines on setts
                continue
            g = g if clear_ is None else g.difference(clear_)       # no lines across a junction
            if g.is_empty:
                continue
            if not r["oneway"] and w < 5.2:
                continue                                                     # one lane wide: nobody paints a line there
            if not r["oneway"] and r["lanes"] >= 2 and O.get("white_centre"):      # most of the world: one dashed white line
                for part in ((g.geoms if hasattr(g, "geoms") else [g]) if w >= 5.5 else []):
                    for s in np.arange(1.0, part.length - 1.0, 6.0):
                        a, b = part.interpolate(s), part.interpolate(min(part.length, s + 3))
                        md.line([px(a.x, a.y), px(b.x, b.y)], fill=2, width=1)
            elif not r["oneway"] and r["lanes"] >= 2:                              # the Americas: a double yellow line
                for off in ((-0.15, 0.15) if not tiny else (0.0,)):
                    o = g if off == 0 else beside(g, abs(off), "left" if off < 0 else "right")
                    for part in (o.geoms if hasattr(o, "geoms") else [o]):
                        if part.length > 1:
                            md.line([px(*q) for q in part.coords], fill=3, width=1)
            per_dir = r["lanes"] if r["oneway"] else r["lanes"] // 2
            for k in range(1, per_dir):
                for side in (["right"] if r["oneway"] else ["left", "right"]):
                    off = area.m(k * LANE_W - (r["lanes"] * LANE_W / 2 if r["oneway"] else 0))
                    o = g if abs(off) < 0.05 else beside(g, abs(off), side if off > 0 else ("left" if side == "right" else "right"))
                    for part in (o.geoms if hasattr(o, "geoms") else [o]):
                        s = 0.0
                        while s < part.length:
                            a, b = part.interpolate(s), part.interpolate(min(part.length, s + area.m(3)))
                            md.line([px(a.x, a.y), px(b.x, b.y)], fill=2, width=1)
                            s += area.m(9)
        if "bay_lines" not in junc and fine:
            import yards
            junc["bay_lines"], junc["bays"] = yards.bays(D["lots"], unary_union([road_poly] + [h_.buffer(area.m(0.6)) for h_ in houses if h_ is not None]), area.m) if O.get("markings", True) else ([], [])
        for a, b in (junc.get("bay_lines") or [] if fine else []):
            md.line([px(*a), px(*b)], fill=2, width=1)
        for bars in (junc.get("zebras") or [] if fine else []):
            for bar in bars:
                md.polygon([px(*q) for q in bar], fill=2)
        for poly, m_ in (junc.get("tactile") or [] if c <= 0.1 else []):
            md.polygon([px(*q) for q in poly], fill=m_)
        if fine and junc.get("refuges"):                       # a raised island in the middle of the street, a gap to walk through
            Rf = Image.new("1", (n, n), 0)
            rd_ = ImageDraw.Draw(Rf)
            for q_ in junc["refuges"]:
                rd_.polygon([px(*q) for q in q_.exterior.coords], fill=1)
            typ = np.where(np.array(Rf) & (typ == ROAD), CURB, typ).astype(np.uint8)
            del Rf
        for g in (D["rails"] if fine else []):
            half_ = D["gauges"].get(g.wkb, 0.72)
            for off in (half_, -half_):
                o = g.parallel_offset(abs(off), "left" if off > 0 else "right", join_style=2)
                for part in (o.geoms if hasattr(o, "geoms") else [o]):
                    if part.length > 1:
                        md.line([px(*q) for q in part.coords], fill=4, width=1)
        mk = np.array(M, dtype=np.uint8)
        # a thin line at an angle touches itself only at the corners and came out as a checkerboard: fill those corners
        for m_ in (2, 3):
            on = mk == m_
            p_, q_, r_, s_ = on[:-1, :-1], on[:-1, 1:], on[1:, :-1], on[1:, 1:]
            mk[:-1, 1:][p_ & s_ & ~q_ & ~r_] = m_
            mk[:-1, :-1][q_ & r_ & ~p_ & ~s_] = m_
        return typ, shal, mk, raster

    import detail
    rings = detail.rings_of(cfg)
    reach = detail.reach_of(cfg)                          # nobody gets further than this: the border of the map stands there
    DIG = (3, 1) if cfg.get("target") == "lite" else (5, 2)      # dirt over the rock in voxels: in the middle, and in the rings of shells
    nb5 = int(math.ceil(2 * half / 0.5))
    rnd_u = np.random.default_rng(41)                     # its own dice: the rest of the map stays as it was

    boxes = []                                            # the ground under the street: ready <voxbox> lines
    HB = 0.5                                              # rock heights on a grid of half metres, for sea bed, curtains and check
    rock_y = np.full((nb5, nb5), np.nan, np.float32)

    def add_box(at, turn, size, material, color):
        """A box of 10 cm voxels standing on its lower corner. Only 10 cm voxels have a body in the game."""
        r = f' rot="{turn[0]:.4f} 0 {turn[1]:.4f}"' if turn[0] or turn[1] else ""
        boxes.append(f'<voxbox tags="under" pos="{at[0]:.3f} {at[1]:.3f} {at[2]:.3f}"{r} size="{size[0]} {size[1]} {size[2]}" material="{material}" color="{color}"/>')
        n_ = size[0] * size[1] * size[2]
        stats["dig_voxels"] = stats.get("dig_voxels", 0) + n_
        return n_

    ROCK_, DIRT_ = "0.30 0.29 0.27", ("0.36 0.29 0.21", "0.33 0.27 0.20", "0.38 0.31 0.23")

    def fill_under(top, s, x0, write):
        """What lies under the street (without it the street is a skin over air, and rock in 50 cm voxels
        is only drawn by the game, not solid): a box of dirt and under it a box of rock nobody can break, both in
        10 cm voxels and leaning like the street above them.
        top: height it may reach per cell of s metres (inf: none, -inf: a sea wall), x0: west and north edge."""
        from scipy.ndimage import binary_dilation, minimum_filter
        nr = 2
        wall = np.isneginf(top)
        none = binary_dilation(wall, iterations=2) | np.isinf(top)       # clear of a sea wall's face
        y = minimum_filter(np.where(wall, np.inf, top), size=3, mode="nearest")
        m, done, step_ = top.shape[0], 0, int(round(24.0 / s))

        def tile(i0, i1, j0, j1):
            use = ~none[j0:j1, i0:i1]
            if not use.any():
                return 0
            big = min(i1 - i0, j1 - j0) * s
            hi, hj = i0 + (i1 - i0 + 1) // 2, j0 + (j1 - j0 + 1) // 2
            quarter = lambda: sum(tile(*q_) for q_ in ((i0, hi, j0, hj), (hi, i1, j0, hj), (i0, hi, hj, j1), (hi, i1, hj, j1)))  # noqa: E731
            whole = bool(use.all())
            if not whole and big > 12.5:
                return quarter()
            X, Z = np.meshgrid(x0 + (np.arange(i0, i1) + 0.5) * s, x0 + (np.arange(j0, j1) + 0.5) * s)
            xc, zc = x0 + (i0 + i1) / 2 * s, x0 + (j0 + j1) / 2 * s
            Y = y[j0:j1, i0:i1]
            dirt = DIG[detail.tier_at(rings, max(abs(xc), abs(zc))) not in ("full", "light", "mini") and area.scale <= 1]
            a = b = 0.0
            if O.get("tilt_ground", True) and use.sum() > 8:
                M = np.stack([np.ones(int(use.sum())), X[use] - xc, Z[use] - zc], 1)
                q = np.linalg.lstsq(M.T @ M + np.diag([0, 1e-6, 1e-6]), M.T @ Y[use], rcond=None)[0]
                a, b = (float(max(-0.55, min(0.55, v_))) for v_ in q[1:])
                if max(abs(a) * (i1 - i0), abs(b) * (j1 - j0)) * s < 0.04:
                    a = b = 0.0
            res = (Y - a * (X - xc) - b * (Z - zc))[use]
            lo = float(res.min())
            if big > 4.0 and (float(np.median(res)) - lo > 0.3 or float(np.percentile(res, 98)) - lo > 0.55):
                return quarter()
            rz = math.atan(a); rx = math.atan(-b * math.cos(rz))
            crz, srz, crx, srx = math.cos(rz), math.sin(rz), math.cos(rx), math.sin(rx)
            N = math.sqrt(1 + a * a + b * b)
            if whole:
                w, d = (int(math.ceil(q_ * s / k_ / VOX - 1e-6)) + 2 for q_, k_ in ((i1 - i0, crz), (j1 - j0, crx)))
                w += int(math.ceil(abs(srz * srx) * d - 1e-6))        # leaning both ways its outline is skewed
                nv, h = 0, 0.0
                for thick, mat_, col_ in ((dirt, "dirt", DIRT_[len(boxes) % 3]), (nr, "rock", ROCK_)):
                    if not thick:
                        continue
                    h -= thick * VOX                       # the lower corner, turned with the box round the middle of its plane
                    lx, lz = -w * VOX / 2, -d * VOX / 2
                    at = (xc + crz * lx - srz * crx * h + srz * srx * lz, lo + srz * lx + crz * crx * h - crz * srx * lz, zc + srx * h + crx * lz)
                    nv += add_box(at, (math.degrees(rx), math.degrees(rz)), (w, thick, d), mat_, col_)
            else:                                          # beside water: the same layers, cut along the shore
                def sample(Xs, Zs, hx, hz):
                    q_ = (np.clip(np.floor((Zs - x0) / s).astype(np.int32), j0, j1 - 1), np.clip(np.floor((Xs - x0) / s).astype(np.int32), i0, i1 - 1))
                    on = ~none[q_]
                    return np.zeros(on.shape, np.int32), np.full(on.shape, 1 - dirt - nr, np.int32), on.astype(np.uint8)

                def layered(dd, c2):
                    shade = rnd_u.integers(0, 3, dd.shape)
                    return np.where(dd >= dirt, 41 + shade, 29 + shade).astype(np.uint8)
                nv = write((xc, zc, lo, a, b), ((i1 - i0) * s, (j1 - j0) * s), VOX, sample, f"u_{len(tiles)}", layered)
            stats["dig_tiles"] = stats.get("dig_tiles", 0) + 1
            # where the rock is now, per half metre
            g0, g1 = (max(0, int(math.floor((v_ + half) / HB + 0.499))) for v_ in (x0 + i0 * s, x0 + j0 * s))
            g2, g3 = (min(nb5, int(math.floor((v_ + half) / HB + 0.499))) for v_ in (x0 + i1 * s, x0 + j1 * s))
            if g2 > g0 and g3 > g1:
                gx, gz = -half + (np.arange(g0, g2) + 0.5) * HB, -half + (np.arange(g1, g3) + 0.5) * HB
                GX, GZ = np.meshgrid(gx, gz)
                r_ = lo + a * (GX - xc) + b * (GZ - zc) - dirt * VOX * N
                ok = ~none[np.ix_(np.clip(((gz - x0) / s).astype(int), 0, m - 1), np.clip(((gx - x0) / s).astype(int), 0, m - 1))]
                rock_y[g1:g3, g0:g2] = np.where(ok, r_, rock_y[g1:g3, g0:g2])
            return nv
        for j0 in range(0, m, step_):
            for i0 in range(0, m, step_):
                done += tile(i0, min(m, i0 + step_), j0, min(m, j0 + step_))
        return done

    def layer(c, outer, inner_cut, tag):
        """Ground for the square ring inner_cut < max(|x|, |z|) <= outer, in cells of c metres (vox scale c / 0.1).
        Inner rings use 10 cm cells; the outer rings of big maps 20 or 50 cm, so a 2 km map stays buildable."""
        # the ring knows what lies 3 m past its own edge: without it the two sides of a seam eased lawns differently (0.4 m steps)
        lim, a0 = outer, max(4, int(math.ceil(3.0 / c)))
        n, outer = int(math.ceil(2 * outer / c)) + 2 * a0, outer + a0 * c
        strip_c = {0.2: 0.1, 0.25: 0.125, 0.5: 0.25}.get(round(c, 2)) if O.get("road_strips", True) else None
        typ, shal, marks, raster = paint_types(c, outer, n)
        if c <= 0.2:
            stats["kerb_bars_m2"] = round(stats.get("kerb_bars_m2", 0.0) + kerb_bars(typ, c), 2)
        # the fine strips look up road, kerb and paint on their own grid (on the coarse one, kerbs and lines came in 25 cm steps)
        f_ = int(round(c / strip_c)) if strip_c else 1
        typ_f = marks_f = None
        if strip_c and c < 0.5 and n * f_ <= 9000:
            typ_f, _s, marks_f, _r = paint_types(strip_c, outer, n * f_)
            del _s, _r

        # colour indices per cell
        noise = rnd.integers(0, 256, (n, n), dtype=np.uint8)  # 8-bit: a 5 km map's layers must fit a 16 GB PC
        blk = max(2, int(round(1.5 / c)))                     # smooth patches ~1.5 m across, light speckle on top
        coarse_ = (rnd.random((n // blk + 2, n // blk + 2)) * 255).astype(np.uint8)
        lowf = np.array(Image.fromarray(coarse_, "L").resize((n, n), Image.BILINEAR), dtype=np.uint8)
        mix = lowf.astype(np.int16) * 24 + noise                 # 96% patches, 4% speckle (0..6375)
        del lowf
        v = np.clip((mix.astype(np.float32) / 6375.0 - 0.5) * 7.998 + 2.5, 0, 4.999).astype(np.uint8)
        del mix
        col = np.full((n, n), 81, np.uint8) + np.minimum(v, 3)
        col = np.where(typ == ROAD, 73 + v, col)
        sett = None                                            # streets of stone setts or brick, as the map data says
        if any(r_.get("top") in ("sett", "brick") for r_ in D["roads"]) and area.scale <= 1:
            Sm = Image.new("L", (n, n), 0)
            for tops_, k_ in ((("sett",), 1), (("brick",), 2)):
                raster([r_["g"].buffer(r_["w"] / 2 + 0.3) for r_ in D["roads"] if r_.get("top") in tops_], Sm, k_)
            raster([r_["g"].buffer(r_["w"] / 2 + 0.3) for r_ in D["roads"] if r_.get("top") not in ("sett", "brick")], Sm, 0)
            sett = np.array(Sm, dtype=np.uint8)
            del Sm
            stone = np.clip(v.astype(np.int16) // 2 + noise // 86, 0, 3).astype(np.uint8)      # every stone its own shade
            col = np.where((typ == ROAD) & (sett == 1), SETT + stone, np.where((typ == ROAD) & (sett == 2), 88 + stone, col))
            sett = np.where(sett == 1, SETT + stone, np.where(sett == 2, 88 + stone, 0)).astype(np.uint8)
            del stone
        col = np.where(typ == PARK_LOT, 78 + np.minimum(v, 2), col)
        col = np.where(typ == CURB, 85, col)
        col = np.where(typ == PLAZA, 88 + np.minimum(v, 3), col)
        col = np.where(typ == GRASS, 25 + np.minimum(v, 3), col)
        for t_, base_ in ((YARD, 96), (PATH, 100), (DIRT, 29), (SAND, 33)):
            col = np.where(typ == t_, base_ + np.minimum(v, 3), col)
        if D["works"]:                                         # docks and industry stand on tarmac, not on pale concrete
            Wk = Image.new("L", (n, n), 0)
            raster(D["works"], Wk, 1)
            col = np.where((np.array(Wk) > 0) & (typ == YARD), 78 + np.minimum(v, 2), col)
            del Wk
        if D.get("bed") is not None and c <= 0.25:              # gravel and sleepers under the tracks beside the streets
            Bd = Image.new("L", (n, n), 0)
            raster([D["bed"]], Bd, 1)
            raster(D["ties"], Bd, 2, max(1, round(0.24 / c)))
            bd = np.array(Bd)
            open_ = np.isin(typ, (GRASS, DIRT, YARD, SAND))
            col = np.where(open_ & (bd == 1), np.where(noise < 96, 80, 92 + (noise & 1)), col)      # the dark stones of a real bed
            col = np.where(open_ & (bd == 2), 84, col)
            del Bd, bd, open_
        if shal is not None:
            col = np.where(shal, 33 + np.minimum(v, 3), col)
            if D["gravel"]:
                Gv = Image.new("L", (n, n), 0)
                raster([g.buffer(SHALLOW) for g in D["gravel"]], Gv, 1)
                col = np.where((np.array(Gv) > 0) & (shal | (typ == SAND)), 37 + np.minimum(v, 3), col)
        paint = (typ == ROAD) | (typ == PARK_LOT)
        col = np.where(paint & (marks == 2), 86, col)
        col = np.where(paint & (marks == 3), 87, col)
        col = np.where(marks == 4, 121, col)
        if (marks >= 5).any():                                 # ribbed paving at the crossings: rows of dots
            dots = ((np.arange(n)[None, :] + np.arange(n)[:, None]) % 2 == 0)
            walk_ = (typ == SIDEWALK) | (typ == PLAZA)
            col = np.where(walk_ & (marks == 5), np.where(dots, 87, 182), col)
            col = np.where(walk_ & (marks == 6), np.where(dots, 86, 84), col)
        if war:                                                # scorch marks: soft, irregular blotches on hard ground
            coarse = rnd.random((n // 40 + 2, n // 40 + 2)).astype(np.float32)
            blot = np.array(Image.fromarray(coarse, "F").resize((n, n), Image.BICUBIC))
            blot = blot + (noise.astype(np.float32) / 255.0 - 0.5) * 0.12
            hard = np.isin(typ, (ROAD, SIDEWALK, PLAZA, PARK_LOT, CURB, YARD, PATH))
            col = np.where(hard & (blot > 1 - 0.16 * war), 94, col)
            del blot, hard
        if c <= 0.1 and area.scale <= 1 and O.get("wear", True) and O.get("season") != "winter":
            import street
            col = street.wear(typ, col, c, outer, D["roads"], aoi, (ROAD, PARK_LOT, SIDEWALK, GRASS))
        dug = None
        if c <= 0.1 and area.scale <= 1 and O.get("roadworks", True) and not cfg.get("shape_only"):
            import roadworks
            if "digs" not in junc:
                junc["digs"] = roadworks.spots(D["roads"], D["crossings"], junc.get("clear"), aoi, Point(*(float(q) for q in (cfg.get("spawn") or (0, 0))[:2])),
                                               getattr(area, "left", False), how_many(cfg, 1, 2, 4), roadworks.houses(area))
            if junc["digs"]:                                    # an open trench in the kerb lane
                Dg = Image.new("L", (n, n), 0)
                raster([f_["hole"] for f_ in junc["digs"]], Dg, 1)
                dug = (np.array(Dg) > 0) & (typ == ROAD)
                col = np.where(dug, 25 + np.minimum(v, 3), col)
                del Dg
        del noise
        col = np.where((typ == WATER) & (~shal if shal is not None else True), 0, col)
        # only this layer's ring (and only inside a drawn shape). One extra cell reaches under the finer ring inside it,
        # one voxel lower, so tilted tiles never leave a slit where two rings meet.
        idx = (np.arange(n) + 0.5) * c - outer
        cheb = np.maximum(np.abs(idx)[None, :], np.abs(idx)[:, None])
        low = (cheb <= inner_cut) if inner_cut > 0 else None
        ring = (cheb > inner_cut - (c if inner_cut > 0 else 0)) & (cheb <= lim + 1e-6)
        if aoi.area < (2 * half) ** 2 - 1:
            Mk = Image.new("L", (n, n), 0)
            raster([aoi], Mk, 1)
            ring &= np.array(Mk, dtype=bool)
        col = np.where(ring, col, 0)
        del cheb, ring
        raise_ = np.where((typ == ROAD) | (typ == PARK_LOT) | (typ == WATER) | (c >= 0.5), 0, 1).astype(np.int8)
        rise_m = raise_.astype(np.float32) * VOX              # kerb height in metres; the lap under the finer ring a cell lower
        if dug is not None:
            rise_m = np.where(dug, rise_m - np.float32(roadworks.DEEP), rise_m)
        if low is not None:
            rise_m = np.where(low, rise_m - c, rise_m)
            raise_ = np.where(low, raise_ - 1, raise_)

        # Hills without stairs (2026-12-22): every tile is TILTED to the slope of the street surface under it, so 10 cm
        # voxel steps show only where the ground curves, not every 2 m up a hill. Level tiles made whole streets into
        # staircases. A tile that still bends too much is cut in four, down to about 6 m.
        # roads in 20 cm rings are drawn at 10 cm, in 50 cm rings at 25 cm (finer strips over the same tilted plane)
        step = strip_c or c
        assert not strip_c or abs(f_ * strip_c - c) < 1e-6, (c, strip_c)      # strips must tile the coarse cell exactly
        TS = 126 if strip_c else 250                      # even, like every cut below: an odd tile sits half a cell off its grid
        tilt = bool(O.get("tilt_ground", True))
        sea_y = -max(1.0, 12 / area.scale)
        kmap = np.zeros((n, n), np.int16)                 # voxel level over the tile's plane, per cell (props stand on it)
        leaves = {}
        nvox = 0
        ns = (n - 2 * a0 + 1) // 2                        # the ground under the street: cells twice as big
        under_y = np.full((ns, ns), np.inf, np.float32)   # it may reach this height (world y), inf: no fill here
        soft_u = np.zeros((ns, ns), bool)                 # a lawn or bare earth on top: no gravel under it

        def write(plane, size, cell, sample, name, layered=None):
            """One model on a plane (xc, zc, y0, a, b): sample(X, Z) gives (top level, bottom level, colour) per voxel.
            layered(depth under the top, colour): the colours of a model with layers."""
            xc, zc, y0, a, b = plane
            rz = math.atan(a); rx = math.atan(-b * math.cos(rz))
            crz, srz, crx, srx = math.cos(rz), math.sin(rz), math.cos(rx), math.sin(rx)
            grow = 2 if (a or b) else 0                   # one voxel of overlap a side closes the wedge between tilts
            nx, nz = (int(math.ceil(v / cell / q - 1e-6)) + grow for v, q in ((size[0], crz), (size[1], crx)))
            nx, nz = min(256, nx + nx % 2), min(256, nz + nz % 2)      # even: an odd model's centre is half a voxel off
            lx = (np.arange(nx) + 0.5 - nx / 2) * cell
            lz = (np.arange(nz) + 0.5 - nz / 2) * cell
            LX, LZ = np.meshgrid(lx, lz)
            X, Z = xc + crz * LX + srz * srx * LZ, zc + crx * LZ
            top, bot, cc = sample(X, Z, nx * cell / 2, nz * cell / 2)
            land = cc > 0
            if not land.any():
                return 0
            kmin, kmax = int(bot[land].min()), int(top[land].max())
            kmin = max(kmin, kmax - 255)
            depth = kmax - kmin + 1
            arr = np.zeros((nx, nz, depth), np.uint8)
            t2, b2, c2 = (top - kmin).T[:, ::-1], np.maximum(bot - kmin, 0).T[:, ::-1], cc.T[:, ::-1]
            fill = np.where(c2 >= 81, 92, np.where(c2 >= 73, 93, np.where(c2 >= 37, 38, np.where(c2 >= 33, 34, np.where(c2 >= 29, 30, np.where(c2 >= 25, 26, c2)))))).astype(np.uint8)
            fill = np.where(c2 == 0, 0, np.where(t2 - b2 >= 12, 92, fill))     # sea walls are stone, not turf
            for k in range(depth):
                if layered:
                    arr[:, :, k] = np.where((k >= b2) & (k <= t2) & (c2 > 0), layered(t2 - k, c2), 0)
                    continue
                arr[:, :, k] = np.where((k == t2) & (c2 > 0), c2, np.where((k >= b2) & (k < t2) & (c2 > 0), fill, 0))
            voxio.write_vox_array(out_vox / f"{name}.vox", arr, pal)
            h = (kmin - 1) * cell                         # level 0 has its top face on the plane
            tiles.append((f"{name}.vox", xc - srz * crx * h, y0 + crz * crx * h, zc + srx * h, cell / 0.1,
                          math.degrees(rx), math.degrees(rz)))
            stats["ground_tiles"] = stats.get("ground_tiles", 0) + 1
            stats["ground_tilted"] = stats.get("ground_tilted", 0) + bool(a or b)
            return int(np.count_nonzero(arr))

        for tz in range(a0, n - a0, TS):
            for tx in range(a0, n - a0, TS):
                i1, j1 = min(n - a0, tx + TS), min(n - a0, tz + TS)
                if not (col[tz:j1, tx:i1] > 0).any():
                    continue
                mg_ = max(4, int(math.ceil(3.0 / c)))           # 3 m around: the park-edge ramp needs it
                ia, ja = max(0, tx - mg_), max(0, tz - mg_)
                ib, jb = min(n, i1 + mg_), min(n, j1 + mg_)
                xs = -outer + (np.arange(ia, ib) + 0.5) * c
                zs = -outer + (np.arange(ja, jb) + 0.5) * c
                X_, Z_ = np.meshgrid(xs, zs)
                # heights: road profile everywhere (flat across streets), natural ground in parks
                yr = area.world_y(X_, Z_, road=True)
                sub_t = typ[ja:jb, ia:ib]
                # parks follow the natural ground, eased back to the street height over 3 m from their edge
                grass = sub_t == GRASS
                if grass.any():
                    yn = area.world_y(X_, Z_, road=False)
                    w_ = np.clip(_edt(grass) * c / 3.0, 0.0, 1.0)
                    yr = np.where(grass, yr + np.clip(yn - yr, -0.5, 0.3) * w_, yr)
                bm_ = (sub_t == SAND) | (shal[ja:jb, ia:ib] if shal is not None else False)
                yr = shore_y(X_, Z_, yr, bm_, shal[ja:jb, ia:ib] if shal is not None else None, ~bm_ & (sub_t != WATER), c)
                S_ = yr + VOX                                    # the road's top is one voxel over the profile
                C_, R_, Rm = col[ja:jb, ia:ib], raise_[ja:jb, ia:ib], rise_m[ja:jb, ia:ib]
                wat = sub_t == WATER
                if shal is not None:
                    wat &= ~shal[ja:jb, ia:ib]
                softm = np.isin(sub_t, SOFT) & ~wat
                hard = (C_ > 0) & ~softm & ~wat

                def cut(i0, i1, j0, j1, name, level_=False, only=None):
                    """One tile (or four smaller ones, or two: a bank beside a street does not lean like the street, so
                    the lawn gets a plane of its own. only: None, "hard" or "soft")."""
                    si, sj = slice(i0 - ia, i1 - ia), slice(j0 - ja, j1 - ja)
                    sel = np.ones(C_.shape, bool) if only is None else softm if only == "soft" else ~softm
                    if not ((C_[sj, si] > 0) & sel[sj, si]).any():
                        return 0
                    xc, zc = -outer + (i0 + i1) / 2 * c, -outer + (j0 + j1) / 2 * c
                    sub = max(1, max(i1 - i0, j1 - j0) // 40)
                    sj_, si_ = slice(j0 - ja, j1 - ja, sub), slice(i0 - ia, i1 - ia, sub)
                    Xs, Zs, Ss, Hs = X_[sj_, si_] - xc, Z_[sj_, si_] - zc, S_[sj_, si_], hard[sj_, si_]
                    if only == "soft":
                        Hs = np.zeros(Hs.shape, bool)
                        w = np.where(softm[sj_, si_], 1.0, 0.0)
                    else:
                        w = np.where(Hs, 1.0, np.where(wat[sj_, si_] | (only == "hard"), 0.0, 0.08))
                    if w.sum() < 1:
                        w = np.ones_like(w)
                    a = b = 0.0
                    if tilt and not level_:
                        A = np.stack([np.ones(Xs.size), Xs.ravel(), Zs.ravel()], 1) * np.sqrt(w.ravel())[:, None]
                        q = np.linalg.lstsq(A.T @ A + np.diag([0, 1e-6, 1e-6]), A.T @ (Ss.ravel() * np.sqrt(w.ravel())), rcond=None)[0]
                        y0, a, b = float(q[0]), float(q[1]), float(q[2])
                        # steep tiles lean; one with a quay wall down to the sea floor must not (the wall would swing away)
                        lim = 0.12 if wat[max(0, j0 - ja - 3):j1 - ja + 3, max(0, i0 - ia - 3):i1 - ia + 3].any() else 0.55      # 0.35 left a lane of over 35% in Alfama with 14 cm steps
                        if max(abs(a), abs(b)) > lim:
                            a, b = max(-lim, min(lim, a)), max(-lim, min(lim, b))
                            y0 = float(((Ss - a * Xs - b * Zs) * w).sum() / w.sum())
                        if max(abs(a) * (i1 - i0), abs(b) * (j1 - j0)) * c < 0.03:       # flat to 3 cm: leave it level
                            a = b = 0.0
                            y0 = float((Ss * w).sum() / w.sum())
                    else:
                        y0 = round(float((Ss * w).sum() / w.sum()) / c) * c
                    res = Ss - (y0 + a * Xs + b * Zs)
                    bent = float((np.abs(res[Hs]) > step * 0.3).mean()) if Hs.any() else 0.0
                    soft_ = softm[sj_, si_] & (C_[sj_, si_] > 0) & (only != "hard")       # lawns and slopes: fewer contour ledges
                    lumpy = float((np.abs(res[soft_]) > step * 0.7).mean()) if soft_.any() else 0.0
                    big = min(i1 - i0, j1 - j0)
                    if tilt and not level_ and only is None and lumpy > 0.10 and soft_.sum() * (sub * c) ** 2 > 2.0 and Hs.any():
                        return cut(i0, i1, j0, j1, name, False, "hard") + cut(i0, i1, j0, j1, f"{name}g", False, "soft")
                    # levels over the plane on the cell grid, two cells wider than the tile (a tilted voxel may reach over)
                    A0, A1 = max(ia, i0 - 3), min(ib, i1 + 3)
                    B0, B1 = max(ja, j0 - 3), min(jb, j1 + 3)
                    wj, wi = slice(B0 - ja, B1 - ja), slice(A0 - ia, A1 - ia)
                    N = math.sqrt(1 + a * a + b * b)
                    if strip_c and c < 0.5:
                        # yards and lawns stand 10 cm over the street: with the plane at street height that was exactly half
                        # a 20 cm cell, and every millimetre of slope flipped them between 0 and 20 cm (ledges in every yard)
                        y0 += step * N                 # a whole road step (10 cm on a 12.5 cm grid put every road on the edge of rounding)
                    P = y0 + a * (X_[wj, wi] - xc) + b * (Z_[wj, wi] - zc)
                    # kerb height is 10 cm on any grid (it was one cell: 20 cm sidewalks beside 10 cm kerbs in the outer rings)
                    K = np.round((S_[wj, wi] + Rm[wj, wi] - P) / (c * N)).astype(np.int32)
                    K = np.where(wat[wj, wi], np.round((sea_y - P) / c).astype(np.int32), K)
                    e = np.pad(K, 1, mode="edge")
                    B = np.minimum.reduce([K, e[2:, 1:-1], e[:-2, 1:-1], e[1:-1, 2:], e[1:-1, :-2],
                                           e[2:, 2:], e[2:, :-2], e[:-2, 2:], e[:-2, :-2]])     # corners too: no slits in a sea wall
                    rim = np.ones(K.shape, bool)               # the tile's rim is one voxel thicker: no slits at the seams
                    rim[max(0, j0 + 2 - B0):j1 - 2 - B0, max(0, i0 + 2 - A0):i1 - 2 - A0] = False
                    B = np.where(rim & ~wat[wj, wi], B - 1, B)
                    selw = sel[wj, wi]
                    lnd = (C_[wj, wi] > 0) & selw
                    under = None
                    if only == "soft":                         # it runs on one cell under its neighbour, one voxel lower: no slits
                        under = ~_erode(~selw) & ~selw & ~wat[wj, wi] & (C_[wj, wi] > 0)
                        B = np.where(under, np.minimum(B, K - 2), B)
                    Kd = K if under is None else np.where(under, K - 1, K)
                    depth = int(K[lnd].max() - B[lnd].min()) + 1
                    if (tilt and bent > 0.004 and big * c > max(7.0, 62 * step)) or (
                            tilt and lumpy > 0.12 and big * c > (max(4.5, 40 * step) if only == "soft" else max(6.5, 62 * step))) or (big >= 48 and (
                            depth > 8 or max((i1 - i0) * math.hypot(1, a), (j1 - j0) * math.hypot(1, b)) * f_ > 252)):
                        hi, hj = i0 + (i1 - i0 + 2) // 4 * 2, j0 + (j1 - j0 + 2) // 4 * 2
                        return sum(cut(*q, f"{name}q{k}", level_, only) for k, q in enumerate(((i0, hi, j0, hj), (hi, i1, j0, hj),
                                                                                 (i0, hi, hj, j1), (hi, i1, hj, j1))))
                    # a voxel h over a leaning plane sits h * slope to the side: tall quays swung open at the tile seams
                    lean = max(abs(a), abs(b)) * c
                    if lean and not level_ and float(np.abs(K[lnd]).max()) * lean > 0.12 and not (sub_t[sj, si] == ROAD).any():
                        return cut(i0, i1, j0, j1, name, True, only)
                    B_, tall = B, lnd & (K - B > 12)
                    tall = tall if lean and tall.any() else None
                    if tall is not None:                       # the top of the wall leans with its tile, the wall itself stands
                        B = np.where(tall, K - 12, B)
                    own_ = selw[j0 - B0:j1 - B0, i0 - A0:i1 - A0]
                    kmap[j0:j1, i0:i1] = np.where(own_, K[j0 - B0:j1 - B0, i0 - A0:i1 - A0], kmap[j0:j1, i0:i1])
                    ow_ = (slice(j0 - B0, j1 - B0), slice(i0 - A0, i1 - A0))
                    top_ = np.minimum(P + K * c * N, S_[wj, wi] + Rm[wj, wi] - step / 2)[ow_] - 0.03
                    top_ = np.where(own_ & (C_[wj, wi][ow_] > 0), np.where((K - B)[ow_] > 12 if tall is None else tall[ow_], -np.inf, top_), np.inf)
                    pad_ = ((0, top_.shape[0] % 2), (0, top_.shape[1] % 2))
                    top_ = np.pad(top_, pad_, constant_values=np.inf)
                    q_ = (slice((j0 - a0) // 2, (j0 - a0 + top_.shape[0]) // 2), slice((i0 - a0) // 2, (i0 - a0 + top_.shape[1]) // 2))
                    under_y[q_] = np.minimum(under_y[q_], top_.reshape(top_.shape[0] // 2, 2, -1, 2).min(axis=(1, 3)))
                    so_ = np.pad(own_ & softm[sj, si], pad_).reshape(top_.shape[0] // 2, 2, -1, 2)
                    soft_u[q_] |= so_.any(axis=(1, 3))
                    plane = (xc, zc, y0, a, b)
                    leaves.setdefault(((tx - a0) // TS, (tz - a0) // TS), []).append((i0, i1, j0, j1) + plane + (only,))
                    Cf, Tw = C_[wj, wi], sub_t[wj, wi]
                    Cw = np.where(selw, Cf, 0)
                    if under is not None:
                        Cw = np.where(under, 26, Cw)
                    roadish = ((Tw == ROAD) | (((Tw == CURB) | (Tw == SIDEWALK) | (Tw == PARK_LOT)) & (c < 0.5))) if strip_c else None
                    # the fine strip and the coarse ground are two voxel grids: along a road edge they left slits, so the
                    # strip runs on one coarse cell under the kerb, one fine step lower
                    lip = ~_erode(~roadish) & ~roadish & ~wat[wj, wi] if strip_c else None

                    def near(X, Z):
                        ii = np.clip(np.floor((X + outer) / c).astype(np.int32), A0, A1 - 1) - A0
                        jj = np.clip(np.floor((Z + outer) / c).astype(np.int32), B0, B1 - 1) - B0
                        return jj, ii

                    def sample(X, Z, hx, hz):
                        q = near(X, Z)
                        cc = Cw[q]
                        return Kd[q], B[q], (np.where(roadish[q] & selw[q], 0, cc) if strip_c else cc)

                    def sample_road(X, Z, hx, hz):
                        q = near(X, Z)
                        k = np.round((area.world_y(X, Z, road=True) + VOX - (y0 + a * (X - xc) + b * (Z - zc))) / (step * N)).astype(np.int32)
                        cc, up = Cw[q], R_[wj, wi][q]
                        if typ_f is not None:
                            m_ = typ_f.shape[0] - 1
                            qf = (np.clip(np.floor((Z + outer) / strip_c).astype(np.int32), 0, m_), np.clip(np.floor((X + outer) / strip_c).astype(np.int32), 0, m_))
                            tf, mf, sh = typ_f[qf], marks_f[qf], v[B0:B1, A0:A1][q]
                            own = np.isin(tf, (ROAD, PARK_LOT, CURB, SIDEWALK)) & (cc != 94) & (Cf[q] > 0)      # only in this ring: strips lay under the streets of the finer one
                            low_ = (tf == ROAD) | (tf == PARK_LOT)
                            fc = np.where(tf == ROAD, 73 + sh if sett is None else np.where(sett[B0:B1, A0:A1][q] > 0, sett[B0:B1, A0:A1][q], 73 + sh), np.where(tf == PARK_LOT, 78 + np.minimum(sh, 2),
                                          np.where(tf == CURB, 85, 81 + np.minimum(sh, 3))))
                            fc = np.where(low_ & (mf == 2), 86, np.where(low_ & (mf == 3), 87, np.where(mf == 4, 121, fc)))
                            cc, up = np.where(own, fc, cc), np.where(own, (~low_).astype(np.int8), up)
                        k = k + up
                        k = np.where(lip[q], K[q] * f_ - 1, k)
                        return k, k - 1, np.where(lip[q], Cf[q], np.where(roadish[q], cc, 0))
                    size = ((i1 - i0) * c, (j1 - j0) * c)
                    nv = write(plane, size, c, sample, f"g_{tag}{name}")
                    if tall is not None:
                        yt = np.floor((P + (K - 4) * c * N) / c).astype(np.int32)
                        yb_ = np.floor((P + B_ * c * N) / c).astype(np.int32)

                        def sample_wall(X, Z, hx, hz):
                            q = near(X, Z)
                            return yt[q], np.minimum(yb_[q], yt[q]), np.where(tall[q], 92, 0)
                        nv += write((xc, zc, 0.0, 0.0, 0.0), size, c, sample_wall, f"w_{tag}{name}")
                    if strip_c and only != "soft" and (roadish & (Cw > 0)).any():
                        nv += write(plane, size, strip_c, sample_road, f"s_{tag}{name}")
                    return nv
                nvox += cut(tx, i1, tz, j1, f"{(tx - a0) // TS}_{(tz - a0) // TS}")
        if lim <= reach + 0.01:                            # further out nobody gets: scenery on a skin
            nvox += fill_under(under_y, 2 * c, a0 * c - outer, write)
        stats["ground_voxels"] += nvox
        stats["ground_layers"].append({"cell_m": c, "from_m": round(inner_cut, 1), "to_m": round(lim, 1), "voxels": nvox})
        layer_maps.append(dict(c=c, lim=lim, a0=a0, outer=outer, inner=inner_cut, typ=typ, typ_f=typ_f, strip=strip_c, kmap=kmap, leaves=leaves, TS=TS,
                               deep=((typ == WATER) & (~shal if shal is not None else True)) if (typ == WATER).any() else None))
        return typ[a0:n - a0, a0:n - a0]

    # one layer per run of rings with the same ground cell: 10 cm as far as anybody can get, coarser scenery outside
    layers, prev = [], 0.0
    for tid, edge in rings:
        e = min(edge, half)
        for to, cell in ((min(e, reach), VOX), (e, O.get("ground_cell", {}).get(tid) or detail.GROUND_CELL.get(tid, VOX))):
            if to <= prev:
                continue
            if layers and abs(layers[-1][0] - cell) < 1e-9:
                layers[-1][2] = to
            else:
                layers.append([cell, prev, to])
            prev = to
        if prev >= half:
            break
    if not layers or layers[-1][2] < half:
        layers.append([layers[-1][0] if layers else VOX, prev, half])
    for li in range(len(layers) - 1, 0, -1):            # outside in: snap each inner edge to the outer ring's grid
        cell, inner, outer = layers[li]
        snapped = outer - round((outer - inner) / cell) * cell
        layers[li][1] = snapped
        layers[li - 1][2] = snapped
    typ = None
    for li, (cell, inner, outer) in enumerate(layers):
        t_ = layer(cell, outer, inner if li else -1.0, "" if li == 0 else f"L{li}_")
        if typ is None:
            typ = t_
    # pier decks over the water: planks at the shore's height, pilings down to the sea floor
    pier_y = 0.0
    pier_tiles = 0
    pier_decks = []                                    # (deck polygon over the water, deck y) per pier
    from shapely import vectorized
    for pg_ in ([] if (piers is None or water is None or piers.is_empty) else
                (piers.geoms if hasattr(piers, "geoms") else [piers])):
        # planks only where the pier really stands over water. A solid quay drawn as land used to get a loose plank rim.
        over = pg_.intersection(water).buffer(-area.m(0.6)).buffer(area.m(0.6) + 0.3)
        deck_poly = pg_.intersection(over).intersection(aoi)
        if deck_poly.is_empty or deck_poly.area < 4.0:
            continue
        if True:
            # this pier's own landing: ground where its outline leaves the water (median, not the max of every pier)
            ring = pg_.exterior
            pts_ = [ring.interpolate(d) for d in np.arange(0, ring.length, 1.0)]
            shore = [p_ for p_ in pts_ if not water.contains(p_) and water.distance(p_) < 6.0]
            if shore:
                sy = area.world_y(np.array([p_.x for p_ in shore]), np.array([p_.y for p_ in shore]), road=True)
                pier_y = float(np.median(sy)) + 0.1
            else:
                pier_y = level(deck_poly) + max(0.4, area.m(1.2))      # a float, off the shore
            pier_decks.append((deck_poly, pier_y))
            minx, minz, maxx, maxz = deck_poly.bounds
            dk = int(round(pier_y / VOX))
            sea = int(round(-max(1.0, 12 / area.scale) / VOX))
            for x0 in np.arange(minx, maxx, 25.0):
                for z0 in np.arange(minz, maxz, 25.0):
                    xs = x0 + (np.arange(250) + 0.5) * VOX
                    zs = z0 + (np.arange(250) + 0.5) * VOX
                    X, Z = np.meshgrid(xs, zs)
                    on = vectorized.contains(deck_poly, X, Z)
                    if not on.any():
                        continue
                    plank = (np.floor(X / 0.3).astype(int) + np.floor(Z / 2.4).astype(int)) % 4
                    arr = np.zeros((250, 250, 3), np.uint8)
                    t2 = on.T[:, ::-1]
                    c2 = (57 + plank).T[:, ::-1].astype(np.uint8)
                    for k in range(3):
                        arr[:, :, k] = np.where(t2, c2 if k == 2 else 60, 0)
                    name = f"pier_{len(tiles)}.vox"  # one deck height per pier
                    voxio.write_vox_array(out_vox / name, arr, {57: (112, 86, 60), 58: (104, 80, 56), 59: (120, 92, 64),
                                                                60: (96, 74, 52)})
                    tiles.append((name, x0 + 12.5, (dk - 3) * VOX, z0 + 12.5, 1.0))
                    stats["ground_voxels"] += int(np.count_nonzero(arr))
                    pier_tiles += 1
            # pilings: one 0.4 m post model reused every 4 m inside the deck
            plen = max(2, dk - 3 - sea)
            pt_ = 4 if area.scale <= 2 else 2                   # one model per length: they all shared one file, and the last
            pname = f"pile_{min(256, plen)}.vox"                # pier's posts left the others hanging in the air
            pile = np.full((pt_, pt_, min(256, plen)), 60, np.uint8)
            voxio.write_vox_array(out_vox / pname, pile, {60: (82, 64, 46)})
            for x in np.arange(minx + 2, maxx, 4.0):
                for z in np.arange(minz + 2, maxz, 4.0):
                    if deck_poly.contains(Point(x, z)):
                        tiles.append((pname, float(x), (dk - 3) * VOX - min(256, plen) * VOX, float(z), 1.0))
    stats["pier_tiles"] = pier_tiles

    # the rest of the floor: the sea bed, whatever has no ground of its own, and upright rock where the floor steps down,
    # so nobody slips under a street from the side. All in 10 cm voxels.
    from scipy.ndimage import distance_transform_edt, label
    from shapely import vectorized
    mid5 = -half + (np.arange(nb5) + 0.5) * HB
    X, Z = np.meshgrid(mid5, mid5)
    ins = vectorized.contains(aoi.buffer(0.6), X, Z) & (np.maximum(np.abs(X), np.abs(Z)) < reach + 0.6)
    bare = ins & np.isnan(rock_y)
    bed = -max(1.0, 12 / area.scale) - 0.5
    if bare.any():
        part, many = label(bare, np.ones((3, 3)))
        wet = np.zeros_like(bare) if water is None else vectorized.contains(water, X, Z)
        sea = np.isin(part, np.unique(part[bare & wet])) & bare
        if (~np.isnan(rock_y)).any():
            near_ = distance_transform_edt(np.isnan(rock_y), return_distances=False, return_indices=True)
            flat = np.floor(rock_y[near_[0], near_[1]] / 0.5) * 0.5 - 0.2
        else:
            flat = np.full_like(rock_y, bed)
        lvl = np.where(sea, np.minimum(bed, np.nan_to_num(flat, nan=bed)) if area.scale > 1 else bed, flat)
        rock_y = np.where(bare, lvl, rock_y).astype(np.float32)
        todo, grown = bare.copy(), int(round(24.0 / HB))
        for j in range(nb5):                               # biggest rectangles of one height, row by row
            i = 0
            while i < nb5:
                if not todo[j, i]:
                    i += 1
                    continue
                y_, i1 = lvl[j, i], i + 1
                while i1 < nb5 and i1 - i < grown and todo[j, i1] and lvl[j, i1] == y_:
                    i1 += 1
                j1 = j + 1
                while j1 < nb5 and j1 - j < grown and todo[j1, i:i1].all() and (lvl[j1, i:i1] == y_).all():
                    j1 += 1
                todo[j:j1, i:i1] = False
                lap = 4                                    # it reaches half a metre under its neighbours
                add_box((-half + i * HB - lap * VOX, float(y_) - 2 * VOX, -half + j * HB - lap * VOX), (0, 0),
                        (int((i1 - i) * HB / VOX) + 2 * lap, 2, int((j1 - j) * HB / VOX) + 2 * lap), "rock", "0.20 0.22 0.22" if sea[j, i] else ROCK_)
                stats["bed_tiles"] = stats.get("bed_tiles", 0) + 1
                i = i1
    H = np.where(ins, rock_y, np.nan)
    curtain, G4 = 0, 4                                     # pieces of 2 m
    for ax in (0, 1):                                      # 0: neighbours east and west, 1: north and south
        A = H if ax == 0 else H.T
        d = A[:, 1:] - A[:, :-1]
        step_ = np.nan_to_num(np.abs(d)) > 0.4
        for i in np.flatnonzero(step_.any(0)):
            col_ = np.flatnonzero(step_[:, i])
            k = 0
            while k < len(col_):
                j0 = j1 = int(col_[k])
                up = d[j0, i] > 0
                lo_, hi_ = (A[j0, i], A[j0, i + 1]) if up else (A[j0, i + 1], A[j0, i])
                low_ = hi_                                 # it may not stand out over the lower end of the floor it closes
                k += 1
                while k < len(col_) and col_[k] - j1 <= G4 and (d[col_[k], i] > 0) == up and col_[k] - j0 < 48:
                    q = int(col_[k])
                    l2, h2 = (A[q, i], A[q, i + 1]) if up else (A[q, i + 1], A[q, i])
                    if max(hi_, h2) - min(hi_, h2, low_) > 0.3 or abs(l2 - lo_) > 1.5:
                        break
                    lo_, hi_, low_, j1, k = min(lo_, l2), max(hi_, h2), min(low_, h2), q, k + 1
                x_, z0_, long_ = -half + (i + 1) * HB - (0 if up else 2 * VOX), -half + j0 * HB, int((j1 - j0 + 1) * HB / VOX)
                high = int(math.ceil((hi_ - lo_ + 0.1) / VOX))
                for y_ in range(0, high, 250):
                    t_ = min(250, high - y_)
                    at = (x_, float(lo_) - 0.2 + y_ * VOX, z0_) if ax == 0 else (z0_, float(lo_) - 0.2 + y_ * VOX, x_)
                    add_box(at, (0, 0), (2, t_, long_) if ax == 0 else (long_, t_, 2), "rock", ROCK_)
                    curtain += 1
    stats["rock_curtains"] = curtain
    net_s = max(16.0, 2 * half / 64)
    net_n = int(math.ceil(2 * half / net_s))
    net_y = np.full((net_n, net_n), np.inf, np.float32)     # lowest rock per square, for the script that catches a fall
    ok = ~np.isnan(H)
    ni = np.clip(((X[ok] + half) / net_s).astype(int), 0, net_n - 1), np.clip(((Z[ok] + half) / net_s).astype(int), 0, net_n - 1)
    np.minimum.at(net_y, (ni[1], ni[0]), H[ok] - 0.3)
    if np.isfinite(net_y).any():
        net_y = np.where(np.isfinite(net_y), net_y, net_y[np.isfinite(net_y)].min())
    water_xml = []
    stats["water_pieces"] = 0
    if water is not None:
        depth_ = max(1.5, 14 / area.scale)

        def pieces(poly, x0, z0, x1, z1, out_, lvl=0):
            """Water as small simple polygons (a square of the grid at most, no holes, <= 40 corners)."""
            part = poly.intersection(box(x0, z0, x1, z1))
            for q in (getattr(part, "geoms", None) or [part]):
                if q.is_empty or q.geom_type != "Polygon" or q.area < 0.5:
                    continue
                if (q.interiors or len(q.exterior.coords) > 41) and lvl < 6 and (x1 - x0) > 4:
                    hx, hz = (x0 + x1) / 2, (z0 + z1) / 2
                    for bx in ((x0, z0, hx, hz), (hx, z0, x1, hz), (x0, hz, hx, z1), (hx, hz, x1, z1)):
                        pieces(q, *bx, out_, lvl + 1)
                    continue
                out_.append(q)
        for p in (water.geoms if hasattr(water, "geoms") else [water]):
            if p.geom_type != "Polygon" or p.area < 2:           # small ponds too: their cells get no ground either
                continue
            wy = level(p)                                         # one level for the whole water body
            p = p.simplify(0.3)                                   # once, before cutting: shared edges stay shared
            # then grow it 0.5 m under the shore: the ground stops at the unsimplified edge, and the simplified surface
            # alone left open slits up to 0.3 m wide along every shore (many along piers). Under the ground it is hidden.
            p = p.buffer(0.5, join_style=2, mitre_limit=2.0).intersection(aoi.buffer(2))
            parts_ = []
            for p in ([] if p.is_empty else getattr(p, "geoms", [p])):   # the AOI clip may split a body
                if p.geom_type != "Polygon" or p.area < 0.5:
                    continue
                minx, minz, maxx, maxz = p.bounds
                S = 40.0
                for gx in np.arange(minx, maxx, S):
                    for gz in np.arange(minz, maxz, S):
                        pieces(p, gx, gz, min(maxx, gx + S), min(maxz, gz + S), parts_)
            for q in parts_:
                verts = "".join(f'<vertex pos="{x:.2f} {z:.2f}"/>' for x, z in outline(list(q.exterior.coords)[:-1]))
                water_xml.append(f'<water pos="0 {wy:.2f} 0" type="polygon" depth="{depth_:.1f}" wave="0.5" ripple="1" motion="1" '
                                 f'foam="5" color="0.03 0.06 0.07">{verts}</water>')
                stats["water_pieces"] += 1
        # the sea does not end at the edge of the map: big plain rectangles outside the border, where a wide stretch of
        # it touches the edge (nothing else is out there)
        x0_, z0_, x1_, z1_ = aoi.bounds
        if O.get("sea_beyond", True) and aoi.area > 0.98 * (x1_ - x0_) * (z1_ - z0_):
            far_, tile_ = 900.0, 300.0
            sides = ((x0_, 0, -1), (x1_, 0, 1), (z0_, 1, -1), (z1_, 1, 1))
            stats["sea_sides"] = []
            # what the map data calls each water: a river or canal that leaves the map is no sea (an Alpine village had an
            # ocean behind its last houses), and water without a sea name must be really wide where it meets the edge
            kinds_, flow_ = set(), []
            for ft in area.water_features():
                kinds_ |= {str(ft.get("subtype")), str(ft.get("class"))}
                if {ft.get("subtype"), ft.get("class")} & {"river", "stream", "canal", "ditch", "drain"} and ft["g"]["type"] in ("Polygon", "MultiPolygon"):
                    flow_.append(geojson_shape(area, ft["g"]))
            salty_ = bool(kinds_ & {"ocean", "sea", "bay", "strait", "lagoon", "fjord", "sound"})
            flow_ = [f for f in flow_ if f is not None and not f.is_empty]
            wide_ = 8 if salty_ else max(8, int(area.m(120.0) / 2.0))
            for si_, (at_, ax_, sg_) in enumerate(sides):
                lo_, hi_ = (z0_, z1_) if ax_ == 0 else (x0_, x1_)
                ts = np.arange(lo_ + 1.0, hi_, 2.0)
                def body(t):
                    """The water at this point of the border: just inside it, or (map data reaches further) just outside."""
                    p_ = Point(at_ - 1.5 * sg_, t) if ax_ == 0 else Point(t, at_ - 1.5 * sg_)
                    if any(f.contains(p_) for f in flow_):
                        return None
                    b_ = next((p for p in bodies if p.contains(p_)), None)
                    q_ = Point(at_ + area.m(25.0) * sg_, t) if ax_ == 0 else Point(t, at_ + area.m(25.0) * sg_)
                    return max(bodies, key=lambda p: p.area) if b_ is None and all_water.contains(q_) else b_
                hit = [body(t) for t in ts]
                wet_n = sum(h is not None for h in hit)
                hit = [h if h is None or abs(level(h) - sea_lvl) > 0.01 else 1 for h in hit]
                # it also goes on behind a pier or a beach that reaches the border
                last = None
                for i, h in enumerate(hit):
                    if h == 1:
                        if last is not None and 0 < i - last - 1 <= 30:
                            hit[last + 1:i] = [1] * (i - last - 1)
                        last = i
                i = 0 if wet_n * 2.0 >= 15.0 else len(ts)
                while i < len(ts):
                    j = i
                    while j < len(ts) and hit[i] is not None and hit[j] is hit[i]:
                        j += 1
                    if j - i >= wide_ and hit[i] == 1:          # 16 m of open water (120 real metres where nothing says sea)
                        a0_, a1_ = ts[i] - 1.0, ts[j - 1] + 1.0
                        stats["sea_sides"].append((si_, round(a0_, 1), round(a1_, 1)))
                        first = not any(s_[0] == si_ for s_ in stats["sea_sides"][:-1])
                        if ax_ == 0:                            # east and west take the corners; north and south stop at them
                            a0_ -= 40.0 if i == 0 else 0.0
                            a1_ += 40.0 if j == len(ts) else 0.0
                            lo2, hi2 = lo_ - far_, hi_ + far_
                        else:
                            lo2, hi2 = (e_ + g_ * (40.0 if any(s_[0] == k_ for s_ in stats["sea_sides"]) else far_)
                                        for e_, g_, k_ in ((lo_, -1, 0), (hi_, 1, 1)))
                        # near the border as wide as the open water there, from 40 m out right across (its ends were bare edges)
                        cells_ = [(u_, min(a1_, u_ + tile_), 0.0, 40.0) for u_ in np.arange(a0_, a1_, tile_)]
                        if first:
                            cells_ += [(u_, u_ + tile_, v_, v_ + tile_) for v_ in np.arange(40.0, far_, tile_)
                                       for u_ in np.arange(lo2, hi2, tile_)]
                        for u0, u1, v0, v1 in cells_:
                            u1 = min(u1, hi2)
                            if u1 > u0:
                                if u1 - u0 < 1.0:
                                    continue
                                p0, p1 = sorted((at_ + sg_ * (v0 + 2.0), at_ + sg_ * (v1 + 2.0)))
                                q = [(p0, u0), (p1, u0), (p1, u1), (p0, u1)] if ax_ == 0 else [(u0, p0), (u1, p0), (u1, p1), (u0, p1)]
                                verts = "".join(f'<vertex pos="{x:.2f} {z:.2f}"/>' for x, z in outline(q))
                                water_xml.append(f'<water pos="0 {sea_lvl:.2f} 0" type="polygon" depth="{depth_:.1f}" wave="0.5" ripple="1" '
                                                 f'motion="1" foam="0" color="0.03 0.06 0.07">{verts}</water>')
                                stats["water_beyond"] = stats.get("water_beyond", 0) + 1
                    i = max(j, i + 1)
    stats.update(roads=len(D["roads"]), crossings=len(D["crossings"]), rails=len(D["rails"]), parks=len(D["parks"]),
                 lots=len(D["lots"]), piers=len(D["piers"]), water_polys=len(water_xml))
    return dict(tiles=tiles, boxes=boxes, reach=reach, net=(net_s, net_y), water_xml=water_xml, road_poly=road_poly, roads=D["roads"], piers=piers, water=water, pier_y=pier_y,
                layer_maps=layer_maps,
                pier_decks=pier_decks, bridges=D["bridges"], rails=D["rails"], tracks=D.get("tracks") or [],
                junctions=junc.get("clear"), signals=D["signals"], refuges=junc.get("refuges") or [], crossings=D["crossings"], typ=typ, works=D["works"], ports=D["ports"], lots=D["lots"], bays=junc.get("bays") or [], digs=junc.get("digs") or [], stats=stats, parks=D["parks"], peds=D["peds"])


def sea_bed(G, area, x, z):
    """Height of the ground under water at (x, z), None where the water is deep and no ground is drawn. (ground_top gives the
    height of the land survey there, which is about the surface: to a boat every bay looked dry.)"""
    d = max(abs(x), abs(z))
    for L in G.get("layer_maps", []):
        if not (L["inner"] < d <= L["lim"] + 1e-6):
            continue
        n = L["typ"].shape[0]
        i, j = (min(n - 1, max(0, int((v + L["outer"]) / L["c"]))) for v in (x, z))
        if L["deep"] is None or int(L["typ"][j, i]) != WATER:
            return ground_top(G, area, x, z)
        lf = next((q for q in L["leaves"].get(((i - L["a0"]) // L["TS"], (j - L["a0"]) // L["TS"]), ()) if q[0] <= i < q[1] and q[2] <= j < q[3]
                   and (q[9] is None or (q[9] == "soft") == (WATER in SOFT))), None)
        if lf is None or L["deep"][j, i]:
            return None
        xc, zc, y0, a, b = lf[4:9]
        return y0 + a * (x - xc) + b * (z - zc) + int(L["kmap"][j, i]) * L["c"] * math.sqrt(1 + a * a + b * b)
    return None


def ground_top(G, area, x, z):
    """Top of the ground the generator drew at (x, z): reads the tile's own plane and voxel level, so a prop stands
    exactly on road, kerb strip, sidewalk or park (guessing from the road outline floated props by up to 0.27 m)."""
    d = max(abs(x), abs(z))
    for L in G.get("layer_maps", []):
        c, outer, typ, strip = L["c"], L["outer"], L["typ"], L["strip"]
        if not (L["inner"] < d <= L["lim"] + 1e-6):
            continue
        n = typ.shape[0]
        i = min(n - 1, max(0, int((x + outer) / c)))
        j = min(n - 1, max(0, int((z + outer) / c)))
        ty = int(typ[j, i])
        lf = next((q for q in L["leaves"].get(((i - L["a0"]) // L["TS"], (j - L["a0"]) // L["TS"]), ()) if q[0] <= i < q[1] and q[2] <= j < q[3]
                   and (q[9] is None or (q[9] == "soft") == (ty in SOFT))), None)
        if lf is None or ty == WATER:
            return surface_y(float(area.world_y(np.array([x]), np.array([z]), road=True)[0]), c, False)
        xc, zc, y0, a, b = lf[4:9]
        N = math.sqrt(1 + a * a + b * b)
        plane = lambda X, Z: y0 + a * (X - xc) + b * (Z - zc)  # noqa: E731
        if strip and (ty == ROAD or (ty in (CURB, SIDEWALK, PARK_LOT) and c < 0.5)):
            cx, cz = (-outer + (int((v + outer) / strip) + 0.5) * strip for v in (x, z))
            y = float(area.world_y(np.array([cx]), np.array([cz]), road=True)[0]) + VOX
            if L.get("typ_f") is not None:
                m_ = L["typ_f"].shape[0] - 1
                tf = int(L["typ_f"][min(m_, max(0, int((z + outer) / strip))), min(m_, max(0, int((x + outer) / strip)))])
                ty = tf if tf in (ROAD, PARK_LOT, CURB, SIDEWALK) else ty
            return plane(x, z) + (round((y - plane(cx, cz)) / (strip * N)) + (ty not in (ROAD, PARK_LOT))) * strip * N
        return plane(x, z) + int(L["kmap"][j, i]) * c * N
    return None
