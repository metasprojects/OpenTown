"""v2 map build: real terrain + streets (v2_ground), every building with its real parts, heights, OSM materials and
levels, ground floors from real business types, foundations on slopes, OSM street furniture, parked cars, rain,
multiplayer spawns. Usage: python -I v2_build.py <config.json>"""
import json
import math
import random
import re
import sys
import time
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import nearest_points, unary_union
from shapely.strtree import STRtree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backdrop  # noqa: E402
import build_map as bm  # noqa: E402
import crowns
import detail
import extras
import far
import library as lib
import fronts
import life
import mood
import pattern
import region
import sources
import spawnmenu
import street
import trades
import v2_ground  # noqa: E402
import voxio  # noqa: E402
import yards  # noqa: E402
from v2_common import VOX, Area, many, richness, aoi_of, geojson_shape, osm_elements, street_grade, way_geom  # noqa: E402

USE_OF = {"restaurant": "dining", "fast_food": "dining", "food_court": "dining", "cafe": "cafe", "ice_cream": "cafe",
          "bar": "bar", "pub": "bar", "nightclub": "bar", "biergarten": "bar", "bank": "lobby", "hotel": "lobby",
          "arts_centre": "gallery", "gallery": "gallery", "art": "gallery", "museum": "gallery"}
# Overture's kinds of places (2026-12-24): what the ground floor is. First match counts; offices only fill what is left.
USE_OF_KIND = [("dining", r"restaurant|eatery|food_court"), ("cafe", r"coffee|cafe|bakery|ice_cream|dessert|tea_room|non_alcoholic"),
               ("bar", r"\bbar\b|^bar|pub|lounge|dance_club|nightlife|brewery|winery|music_venue|beverage_venue"),
               ("gallery", r"gallery|museum"), ("lobby", r"hotel|hostel|lodging|bank_or"),
               ("shop", r"store|shopping|pharmacy|market|beauty|salon|barber"),
               ("office", r"service|office|law|agency|business|clinic|health|organization|education|school|fitness")]


def places_of(area):
    """(point, use, confidence) for every open business Overture knows here; [] for maps fetched before 2026-12-24."""
    f = area.d / "places.json"
    out = []
    for p in json.loads(f.read_text(encoding="utf-8")) if f.exists() else []:
        use = next((u for u, r in USE_OF_KIND if re.search(r, p.get("kind") or "")), None)
        if use and (p.get("conf") or 0) >= 0.6 and p.get("status") != "permanently_closed":
            out.append((Point(area.P(*p["g"]["coordinates"][:2])), use, float(p["conf"])))
    return out


WALLS = {"brick": [bm.WALLS[0], bm.WALLS[1], bm.WALLS[2]], "stone": [bm.WALLS[3]], "marble": [bm.WALLS[3]],
         "concrete": [bm.WALLS[5]], "cement_block": [bm.WALLS[5]], "plaster": [bm.WALLS[4]]}
GLASS = ("mat:glass:0.36:0.46:0.52:0.55", 2, "glass")
# How far the eye may adapt (min max), as in the game's own levels. We had a top of 1.1 to 1.4: streets fine, but rooms stayed nearly black by day.
EXPOSURE = bm.EXPOSURE
ENV = {   # weather presets
    "rain": '<environment template="rain" fogColor="0.72 0.74 0.76" fogParams="60 420 0.9 4" sunBrightness="2.5" ambient="1.1" '
            f'exposure="{EXPOSURE}" brightness="1.05" puddleamount="0.5" puddlesize="0.6" wetness="0.6"/>',
    "overcast": f'<environment template="sunny" sunBrightness="2" fogColor="0.78 0.8 0.82" fogParams="80 500 0.8 4" ambient="1.2" exposure="{EXPOSURE}"/>',
    "sunny": f'<environment template="sunny" sunBrightness="6" fogParams="300 800 0 1" ambient="1.1" exposure="{EXPOSURE}"/>',
    "sunset": '<environment template="sunset"/>',
    "night": '<environment template="night"/>',
    "fog": '<environment template="sunny" sunBrightness="1.5" fogColor="0.8 0.82 0.84" fogParams="10 160 1 2" ambient="1.2"/>',
}


def peak_gb():
    """The most memory this build has reserved so far (Windows), to keep the budget honest."""
    try:
        import ctypes
        class C(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong)] + [(f"v{i}", ctypes.c_size_t) for i in range(8)]
        c = C(); c.cb = ctypes.sizeof(C)
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.K32GetProcessMemoryInfo(ctypes.c_void_p(k.GetCurrentProcess()), ctypes.byref(c), c.cb)
        return round(c.v7 / 2 ** 30, 2)                                    # PeakPagefileUsage
    except (AttributeError, OSError):
        return None


def shift_y(line, dy):
    def f(m):
        x, y, z = (float(v) for v in m.group(1).split())
        return f'pos="{x:.2f} {y + dy:.2f} {z:.2f}"'
    return re.sub(r'pos="([-\d.]+ [-\d.]+ [-\d.]+)"', f, line, count=1)


def sun_at(lat, hour, season):
    """Where the sun really stands over the place, as (east, up, south): the shadows fall the way they do there."""
    dec = math.radians({"summer": 21, "winter": -21}.get(season, 2) * (1 if lat >= 0 else -1))
    la, h = math.radians(lat), math.radians((hour - 12) * 15)
    up = math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(h)
    east, north = -math.cos(dec) * math.sin(h), math.sin(dec) * math.cos(la) - math.cos(dec) * math.sin(la) * math.cos(h)
    low = math.sin(math.radians(16))                       # never so low that whole streets lie in the dark
    f = math.sqrt(max(1e-6, 1 - max(up, low) ** 2) / max(1e-6, east ** 2 + north ** 2))
    return east * f, max(up, low), -north * f


def env_mood(env, war, season, lat=None, hour=15.5):
    """Tint a weather preset: ash haze for war-torn maps, cold air in winter, the place's own sun on clear days."""
    def put(e, attr, val):
        return re.sub(rf'{attr}="[^"]*"', f'{attr}="{val}"', e) if f'{attr}=' in e else e.replace("<environment", f'<environment {attr}="{val}"', 1)
    if lat is not None and 'template="sunny"' in env and 'sunBrightness="6"' in env:
        x, y, z = sun_at(lat, hour, season)
        warm = max(0.0, min(1.0, (0.85 - y) / 0.6))        # 0 high at noon, 1 low in the evening
        env = put(put(env, "sunDir", f"{x:.2f} {y:.2f} {z:.2f}"), "sunColorTint", f"1 {0.97 - 0.13 * warm:.2f} {0.9 - 0.26 * warm:.2f}")
        env = put(put(env, "fogColor", "0.78 0.84 0.9"), "fogParams", "90 700 0.6 2")
    if season == "winter":
        env = put(env, "fogColor", "0.82 0.86 0.9")
    if war:
        env = put(env, "fogColor", f"{0.72 - 0.2 * war:.2f} {0.70 - 0.22 * war:.2f} {0.68 - 0.24 * war:.2f}")
        env = put(env, "fogParams", f"{int(60 - 30 * war)} {int(520 - 220 * war)} {0.6 + 0.35 * war:.2f} 4")
    return env


_NAMED = {"white": (0.88, 0.87, 0.84), "grey": (0.6, 0.6, 0.6), "gray": (0.6, 0.6, 0.6), "lightgrey": (0.75, 0.75, 0.74),
          "lightgray": (0.75, 0.75, 0.74), "darkgrey": (0.38, 0.38, 0.38), "darkgray": (0.38, 0.38, 0.38),
          "beige": (0.84, 0.78, 0.64), "cream": (0.9, 0.86, 0.74), "tan": (0.78, 0.68, 0.52), "brown": (0.5, 0.36, 0.26),
          "red": (0.62, 0.24, 0.2), "maroon": (0.45, 0.18, 0.16), "yellow": (0.86, 0.78, 0.42), "orange": (0.82, 0.54, 0.3),
          "green": (0.4, 0.52, 0.38), "blue": (0.38, 0.48, 0.62), "black": (0.16, 0.16, 0.17), "pink": (0.86, 0.66, 0.66),
          "sand": (0.82, 0.74, 0.58), "ivory": (0.9, 0.88, 0.8), "silver": (0.72, 0.72, 0.74)}


def _colour(v):
    """OSM/Overture facade colour (#rrggbb or a colour name) as 0-1 RGB, softened toward grey (paint, not neon)."""
    if not v:
        return None
    v = str(v).strip().lower().replace(" ", "")
    rgb = None
    if v.startswith("#") and len(v) in (4, 7):
        h = v[1:] if len(v) == 7 else "".join(ch * 2 for ch in v[1:])
        try:
            rgb = tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
        except ValueError:
            return None
    else:
        rgb = _NAMED.get(v)
    if rgb is None:
        return None
    return tuple(0.8 * c + 0.2 * 0.6 for c in rgb)


def snap_parts(pieces, stats):
    """Upper parts stand on the roof the generator actually built under them (whole storeys), not at the data height:
    at 1:1 that left 0.3-2.4 m gaps over podiums. pieces: [(polygon, min, max)] in game metres, changed in place."""
    if len(pieces) < 2:
        return
    done = {}
    for i in sorted(range(len(pieces)), key=lambda i: pieces[i][1]):
        pg, pm, ph = pieces[i]
        if pm > 1.0:
            tops = [tp for j, (pmj, tp) in done.items()
                    if pieces[j][0].intersection(pg).area > 0.1 * pg.area and abs(tp - pm) < 3.0]
            if tops:
                pm = max(tops)
                stats["parts_snapped"] = stats.get("parts_snapped", 0) + 1
        ph = max(ph, pm + 3.0)
        pieces[i] = (pg, pm, ph)
        done[i] = (pm, pm + bm.unit_top(ph - pm, pm > 1.0))


def map_credit(cfg):
    """The short credit line of a map (its description and the credits panel); CREDITS.txt has the long one."""
    return sources.short(cfg["data_dir"], float(cfg.get("lat") or 0), float(cfg.get("lon") or 0), (cfg.get("opts") or {}).get("skyline", True))


def main(cfg_path):
    t0 = time.time()
    cfg = json.loads(Path(cfg_path).read_text())
    cfg["prof"] = dict(bm.PROFILES[cfg.get("profile", "full")], **cfg.get("budget", {}))
    lib.USED.clear()
    lib.COARSE.clear()
    lib.CREDITED.clear()
    rings, load_asked, load_built = detail.refit(cfg)  # [(tier id, outer edge in m from the centre)], innermost first
    tier_cfg = {tid: dict(cfg, prof=dict(cfg["prof"], **detail.TIER_PROF[tid])) for tid in detail.TIER_PROF}
    pins = set(cfg.get("pins") or [])                  # buildings the user pinned to full detail (1:1 only)
    rnd = random.Random(cfg.get("seed", 1))
    area = Area(cfg["data_dir"], cfg["half"], scale=cfg.get("scale", 1), vexag=cfg.get("vexag", 1.0))
    sc = area.scale
    place = region.look_at(area.lat0, area.lon0) if (cfg.get("opts") or {}).get("regional_look", True) else None
    speaks = street.speak(sorted({r_["name"] for r_ in json.loads((Path(cfg["data_dir"]) / "roads.json").read_text(encoding="utf-8")) if r_.get("name")}),
                          (region.look_at(area.lat0, area.lon0) or {}).get("name", "united states, canada" if area.lon0 < -50 and area.lat0 > 24 else ""),
                          (area.lat0, area.lon0)) or "any"
    houses_like = region.homes_at(area.lat0, area.lon0) if (cfg.get("opts") or {}).get("regional_look", True) else None
    kh = area.vexag / sc                                # real height -> game height
    mini = sc > 1                                       # below 1:1: models only, no built-in props (they can't shrink)
    O = cfg.setdefault("opts", {})
    O.setdefault("white_centre", bool(place) and place["name"] != "latin america")
    area.flat = not O.get("terrain", True)
    hills = O.get("hills") or ("gentle" if O.get("terrain", True) else "flat")
    if hills == "gentle" and area.vexag > 1.0:          # exaggeration asked for: don't squash it flat again
        hills = "real"
    road_lines = []
    half = area.half
    out = Path(cfg["out_dir"])
    # a rebuild starts clean: old tiles and models left from the last build would ship with the map
    if (out / "vox").is_dir() and (out / "main.xml").exists() and out.name.startswith("tdmaps_"):
        for f in (out / "vox").rglob("*.vox"):
            f.unlink()
    (out / "script").mkdir(parents=True, exist_ok=True)
    aoi = aoi_of(area, cfg)                             # the square, or the shape drawn on the map
    # OSM building tags and POIs
    osm_b, pois, addr_ = [], [], []                     # addr_: house numbers of the map data
    furn = {"lamp": [], "tree": [], "bin": [], "hydrant": [], "bench": [], "signal": []}
    real = {"bus_stop": [], "post_box": [], "bicycle_parking": [], "bollard": [], "clock": [], "public": []}
    for el in osm_elements(area):
        t = el.get("tags", {})
        if el["type"] == "node":
            p = Point(area.P(el["lon"], el["lat"]))
            if t.get("addr:housenumber"):
                addr_.append((p.x, p.y, t["addr:housenumber"]))
            kind = t.get("amenity") or t.get("shop") and "shop" or t.get("tourism")
            if kind:
                pois.append((p, USE_OF.get(t.get("amenity") or t.get("tourism") or "", "shop" if t.get("shop") else None)))
            for v_ in (t.get("highway"), t.get("amenity"), t.get("barrier")):
                if v_ in real:
                    real[v_].append(p)
            if t.get("amenity") in extras.PUBLIC or t.get("tourism") in extras.PUBLIC:
                real["public"].append(p)
            if t.get("highway") == "street_lamp":
                furn["lamp"].append(p)
            elif t.get("natural") == "tree":
                furn["tree"].append(p)
            elif t.get("amenity") == "waste_basket":
                furn["bin"].append(p)
            elif t.get("emergency") == "fire_hydrant":
                furn["hydrant"].append(p)
            elif t.get("amenity") == "bench":
                furn["bench"].append(p)
            elif t.get("highway") == "traffic_signals":
                furn["signal"].append(p)
            continue
        if t.get("natural") == "tree_row":
            g = way_geom(area, el, closed_as_polygon=False)
            if g is not None:
                d = 0.0
                while d < g.length:
                    furn["tree"].append(g.interpolate(d))
                    d += 8.0
        if t.get("highway") in ("motorway", "trunk", "primary", "secondary", "tertiary", "residential",
                                "unclassified", "living_street", "service") and el["type"] == "way":
            rl = way_geom(area, el, closed_as_polygon=False)
            if rl is not None and rl.geom_type == "LineString" and t.get("bridge") != "yes":
                road_lines.append(rl.intersection(aoi) if not aoi.contains(rl) else rl)
        if "building" in t and el["type"] == "way":
            g = way_geom(area, el)
            if g is not None and g.geom_type == "Polygon":
                osm_b.append((g, t))
                if t.get("amenity") in extras.PUBLIC or t.get("tourism") in extras.PUBLIC or t.get("building") in ("school", "civic", "government", "townhall"):
                    real["public"].append(g.centroid)
                if t.get("addr:housenumber"):
                    addr_.append((g.centroid.x, g.centroid.y, t["addr:housenumber"]))
    osm_tree = STRtree([g for g, _ in osm_b]) if osm_b else None
    known = places_of(area)
    real["trade"] = trades.known(area, osm_elements(area), way_geom)
    pois = [(p, u, 1.0) for p, u in pois if u] + [q for q in known if q[1] != "office"] + [q for q in known if q[1] == "office"]
    poi_tree = STRtree([p for p, _u, _c in pois]) if pois else None
    # hills: after kh (buildings keep their real heights), before anything samples the ground
    road_lines = [ln for ln in road_lines if ln.geom_type == "LineString" and not ln.is_empty]
    hills_factor = area.apply_hills(hills, target=street_grade(sc, hills), lines=road_lines)
    # ground
    area.left = bool(place and place.get("drive_left"))
    G = v2_ground.build(area, cfg, out / "vox", [], np.random.default_rng(cfg.get("seed", 1)))
    # the part players get to: everything in it is drawn in 10 cm voxels, the only ones the game gives a body
    solid_to = G["reach"]
    play = aoi if solid_to >= half else aoi.intersection(box(-solid_to, -solid_to, solid_to, solid_to))

    def near_reach(g_):
        x0_, z0_, x1_, z1_ = g_.bounds
        return max(x0_, -x1_, z0_, -z1_) < solid_to
    from shapely.geometry import LineString
    road_edge = G["road_poly"].boundary if not G["road_poly"].is_empty else None
    road_edge = road_edge if road_edge is not None else LineString()      # a map with no roads must still build
    water = G["water"]
    # Overture buildings + parts
    blds = json.loads((area.d / "buildings.json").read_text())
    parts = json.loads((area.d / "parts.json").read_text()) if (area.d / "parts.json").exists() else []
    parts_by = {}
    for pt in parts:
        parts_by.setdefault(pt.get("building_id"), []).append(pt)
    stats = {k: 0 for k in ("units", "floors", "voxels", "shapes", "max_shape", "windows", "doors", "furniture",
                            "furniture_skipped", "lights", "lamps", "trees", "cars", "props", "parts_used", "osm_matched",
                            "poi_uses", "foundations")}
    stats["language"] = speaks
    stats["richness"] = richness(cfg)
    if O.get("street_life", True) and O.get("pavement", True) and not O.get("war") and sc == 1:
        stats["roof_kit"] = {"k": fronts.models_for_roofs(out), "region": (place or {}).get("name", ""), "aerials": fronts.USUAL.get((place or {}).get("name", ""), fronts.HERE)[5]}
    stats["rings"], stats["load_pct"], stats["load_asked_pct"] = [list(r) for r in rings], load_built, load_asked
    stats["tiers"] = {tid: {"to_m": to, "buildings": 0, "voxels": 0, "shapes": 0} for tid, to in rings}
    groups, bpolys = [], []
    roof_of = {}
    HOUSES = {"house", "detached", "residential", "semidetached_house", "terrace", "bungalow", "cabin", "farm", "hut",
              "shed", "garage", "static_caravan"}
    pier_items, part_info, canopies = {}, {}, []
    roof_top = 8.0                                     # highest roof in world y (terrain + building)
    pier_decks = G.get("pier_decks") or []
    shops_in = {}                                      # per building: the businesses that are really in it
    items = []
    for b in blds:
        g = geojson_shape(area, b["g"])
        if g is None or g.is_empty or not aoi.buffer(-2).contains(g.centroid):
            continue
        g = g.intersection(aoi.buffer(-1)).buffer(0)
        if g.area < 12 / (sc * sc):
            continue
        # on a pier only when the footprint stands over the water on that pier's deck (not on land next to it)
        on_pier = None
        if water is not None and water.contains(g.centroid):
            for dp_, dy_ in pier_decks:
                if dp_.contains(g.centroid) and dp_.intersection(g).area > 0.6 * g.area:
                    on_pier = dy_
                    break
            if on_pier is None:
                continue                               # in the water and not on a pier deck
            pier_items[len(items)] = on_pier
        # OSM tags of the matching building
        tags = {}
        if osm_tree is not None:
            for i in osm_tree.query(g.centroid):
                og, ot = osm_b[i]
                if og.contains(g.centroid):
                    tags = ot
                    stats["osm_matched"] += 1
                    break
        cls_ = (b.get("class") or tags.get("building") or "").lower()
        if cls_ in ("roof", "carport", "canopy", "shelter") or tags.get("building") in ("roof", "carport", "canopy") or tags.get("leisure") == "park":
            canopies.append((g, pier_items.pop(len(items), None), b.get("height")))      # a roof on posts, not a house
            continue
        H = b.get("height") or 0
        lv = tags.get("building:levels") or b.get("num_floors")
        try:
            lv = float(str(lv).split(";")[0]) if lv else 0
        except ValueError:
            lv = 0
        if not H:
            H = lv * 3.5 if lv else 8.0
        if O.get("height_cap", 0):
            H = min(H, float(O["height_cap"]))
        mat = (tags.get("building:material") or (b.get("facade_material") or "")).lower() if O.get("real_materials", True) else ""
        use, here = None, []                           # every business in the house; the map's own data first, offices last
        if poi_tree is not None:
            here = [pois[i] for i in sorted(poi_tree.query(g)) if g.contains(pois[i][0])]
            use = here[0][1] if here else None
        if not O.get("business_interiors", True):
            use, here = None, []
        if use:
            stats["poi_uses"] += 1
        cls = (b.get("class") or tags.get("building") or "").lower()
        upper_use = "office" if (H > 30 or cls in ("office", "commercial")) else "apartments"
        if use is None and H <= 22 and (cls in HOUSES or cls in ("apartments", "dormitory") or cls in ("", "yes") and g.area * sc * sc < 220 and H <= 9.5 * kh):
            use = "living"                                 # people live here: a front door and windows (every house had been a shop)
            stats["homes"] = stats.get("homes", 0) + 1
        plist = parts_by.get(b.get("id")) or []
        pieces = []
        if plist:
            raw = []                                        # (polygon, min, max) in REAL metres
            for pt in plist:
                pg = geojson_shape(area, pt["g"])
                if pg is None or pg.is_empty:
                    continue
                pg = pg.intersection(aoi.buffer(-1)).buffer(0)
                if pg.is_empty:
                    continue
                m0, h0 = float(pt.get("min_height") or 0), float(pt.get("height") or H)
                if O.get("height_cap", 0):                 # the height cap applies to parts too (the planner caps them)
                    if m0 >= float(O["height_cap"]) - 2.5:
                        continue
                    h0 = min(h0, float(O["height_cap"]))
                raw.append((pg, m0, h0))
                prgb, rrgb = _colour(pt.get("facade_color")), _colour(pt.get("roof_color"))
                pglass = (pt.get("facade_material") or "") == "glass"
                if prgb or rrgb or pglass or (pt.get("roof_shape") or "flat") != "flat":
                    part_info.setdefault(len(items), []).append((pg, h0 * kh, {
                        "rgb": tuple(int(255 * c_) for c_ in prgb) if prgb else None, "glass": pglass,
                        "roof": (pt.get("roof_shape") or "").lower(), "roof_h": float(pt.get("roof_height") or 0) * kh,
                        "roof_rgb": tuple(int(255 * c_) for c_ in rrgb) if rrgb else None}))
            if raw:
                # the body where the parts don't cover the footprint (data often maps only the tower or the crown)
                grounded = [q for q, m_, _ in raw if m_ <= 1.0]
                rest = g.difference(unary_union(grounded)).buffer(0) if grounded else g
                if rest.area > max(0.05 * g.area, 8 / (sc * sc)):
                    raw.append((rest, 0.0, float(H)))
                    stats["bodies_added"] = stats.get("bodies_added", 0) + 1
                # parts with nothing under them stand on the ground instead of hanging in the sky
                fixed = []
                for q, m_, h_ in sorted(raw, key=lambda r_: r_[1]):    # bottom up: support only from parts KEPT
                    if m_ > 1.0:
                        sup = [q2 for q2, m2, h2 in fixed if m2 < m_ and h2 >= m_ - 0.5 and q2.intersects(q)]
                        un = q.difference(unary_union(sup)) if sup else q
                        if un.area > 0.3 * q.area:
                            if q.area < 0.25 * g.area:         # a thin crown or spire tip: drop, not a pillar
                                stats["parts_dropped"] = stats.get("parts_dropped", 0) + 1
                                continue
                            m_ = 0.0
                            stats["parts_grounded"] = stats.get("parts_grounded", 0) + 1
                    fixed.append((q, m_, h_))
                for q, m_, h_ in fixed:
                    if q.area >= 8 / (sc * sc) and h_ - m_ > 2.5:
                        pieces.append((q, m_ * kh, h_ * kh))
            stats["parts_used"] += len(pieces)
        if not pieces:
            pieces = [(g, 0.0, H * kh)]
        rs = (tags.get("roof:shape") or b.get("roof_shape") or "").lower()
        roof_of[len(items)] = ("hipped" if rs in ("hipped", "pyramidal", "half-hipped", "mansard") else
                               "gabled" if rs in ("gabled", "gambrel", "saltbox") else
                               "flat" if rs else ("house" if cls in HOUSES else ("small" if H <= 9 and g.area <= 200 else "flat")))
        if here:
            shops_in[len(items)] = here
        items.append((b, g, pieces, mat, use, upper_use, H, tags))
        bpolys.append(g)
    # low-rise neighbourhoods: small low buildings there get pitched roofs (downtown keeps flat ones)
    if items:
        _tr = STRtree([it[1].centroid for it in items])
        _hs = np.array([it[6] for it in items])
        for bi_, kind_ in list(roof_of.items()):
            if kind_ == "small":
                near_ = _tr.query(items[bi_][1].centroid.buffer(60))
                roof_of[bi_] = "house" if len(near_) and float(np.median(_hs[near_])) < 10 else "flat"
            it_ = items[bi_]
            if place and roof_of[bi_] == "flat" and it_[6] <= place["pitched"][0] and it_[1].area * sc * sc <= place["pitched"][1] and not (
                    it_[7].get("roof:shape") or it_[0].get("roof_shape")):
                roof_of[bi_] = "house"
            if roof_of[bi_] == "house":
                roof_of[bi_] = "gabled" if place and place["name"] in ("france", "alps") else rnd.choice(["gabled", "gabled", "hipped"])
    tops_w = [float(np.max(area.world_y(*(np.array(v_) for v_ in zip(*(it_[1].exterior.coords if it_[1].geom_type == "Polygon" else it_[1].centroid.coords))), road=True)))
              + max(ph for _, _, ph in it_[2]) for it_ in items]                    # roof heights: what stands above a lower neighbour has windows
    spires = []                                        # pyramids and domes on 1:1 towers: (building, rect, y, height, info, style)
    dice = rnd
    for bi, (b, g, pieces, mat, use, upper_use, H, tags) in enumerate(items):
        rnd = random.Random(f"{cfg.get('seed', 1)} {b.get('id') or bi}")          # each house its own dice: a change in one leaves the others as they are
        # base: highest street-profile ground under the footprint (+ sidewalk), foundations down to the lowest
        pts = list(g.exterior.coords) if g.geom_type == "Polygon" else [g.centroid.coords[0]]
        xs = np.array([p[0] for p in pts]); zs = np.array([p[1] for p in pts])
        gy = area.world_y(xs, zs, road=True)
        top_k = int(np.round(gy.max() / VOX)) + 2
        low_k = int(np.round(gy.min() / VOX)) + 1
        if bi in pier_items:                           # standing on the pier deck
            top_k = low_k = int(np.round(pier_items[bi] / VOX))
            stats["pier_buildings"] = stats.get("pier_buildings", 0) + 1
        base = top_k * VOX
        roof_top = max(roof_top, base + max(ph for _, _, ph in pieces))
        found = top_k - low_k
        # wall: the mapped material first, else the building's era (OSM start_date), else its height
        sd = str(tags.get("start_date") or "")[:4]
        yr = int(sd) if sd.isdigit() and 1700 < int(sd) < 2100 else None
        paint = None
        if mat in WALLS:
            wall = rnd.choice(WALLS[mat])
        elif mat == "glass" or (H > 50 and (yr is None or yr >= 1960) and rnd.random() < 0.5):
            wall = GLASS
        elif houses_like and use == "living" and H <= 12 * kh and cls != "apartments":      # a wooden house
            wall = rnd.choices([w_[0] for w_ in houses_like[0]], [w_[1] for w_ in houses_like[0]])[0]
            if isinstance(wall, tuple):
                paint = wall
            else:
                wall = (f"BUILT-IN/brush/outerwall/wood_planks_{wall}.vox", 2, "wood") if isinstance(wall, str) else bm.WALLS[wall]
        elif place and H <= 40 and (yr is None or yr < 1960 or H <= 25):   # what buildings look like in this part of the world
            wall = rnd.choices([w_[0] for w_ in place["walls"]], [w_[1] for w_ in place["walls"]])[0]
            if isinstance(wall, tuple):
                f_ = rnd.uniform(0.93, 1.05)
                paint = tuple(min(1.0, c_ * f_) for c_ in wall)
            else:
                wall = bm.WALLS[wall]
        elif O.get("brick") and H <= 60 and (yr is None or yr < 1945):      # a district known for its brick: this share of it
            br_ = 1.0 if yr else O["brick"]                # known to be old: brick for sure
            wall = rnd.choices(bm.WALLS[:4], [3 * br_, 3 * br_, 2 * br_, 8 * (1 - br_) * (H <= 25)])[0]      # nobody built towers of field stone
        elif O.get("brick") and H <= 60:                   # newer infill in such a district: brick or stone, no glass towers
            wall = rnd.choices([bm.WALLS[0], bm.WALLS[1], bm.WALLS[3]], [4, 3, H <= 25])[0]
        elif yr is not None and yr < 1945:                 # pre-war: brick and stone
            wall = rnd.choices([bm.WALLS[0], bm.WALLS[1], bm.WALLS[2], bm.WALLS[3]], [3, 3, 2, 2])[0]
        elif yr is not None and yr < 1980:                 # mid-century: concrete, plaster, some stone
            wall = rnd.choices([bm.WALLS[5], bm.WALLS[4], bm.WALLS[3]], [3, 2, 1])[0]
        elif yr is not None and H > 30:                    # modern towers: mostly glass
            wall = GLASS if rnd.random() < 0.6 else bm.WALLS[5]
        elif H > 40:
            wall = rnd.choice([bm.WALLS[5], bm.WALLS[3], bm.WALLS[4]])
        else:
            wall = rnd.choices([bm.WALLS[0], bm.WALLS[1], bm.WALLS[2], bm.WALLS[3], bm.WALLS[4]], [3, 3, 2, 2, 1])[0]
        rgb = _colour(tags.get("building:colour") or b.get("facade_color")) if O.get("real_materials", True) else None
        if paint:
            rgb, wall = rgb or paint, bm.WALLS[4]
        if rgb and wall is not GLASS and wall[2] in ("plaster", "concrete", "stone"):   # painted / rendered walls
            wall = (f"mat:masonry:{rgb[0]:.2f}:{rgb[1]:.2f}:{rgb[2]:.2f}", 3, "plaster")
            stats["coloured_walls"] = stats.get("coloured_walls", 0) + 1
        style = {"wall": wall, "winset": rnd.choice(bm.WIN_SETS), "floor": rnd.choice(bm.FLOORS),
                 "inner": rnd.choice(bm.INNER), "glass": wall is GLASS, "base": place and place["base"]}
        roof_c = _colour(tags.get("roof:colour")) if O.get("real_materials", True) else None
        if not roof_c and place and place["roofs"] and roof_of.get(bi) in ("gabled", "hipped"):
            roof_c = rnd.choice(place["roofs"])
        if not roof_c and houses_like and use == "living" and roof_of.get(bi) in ("gabled", "hipped"):
            roof_c = rnd.choice(houses_like[1])
        if roof_c:
            style["roof_mat"] = f"mat:masonry:{roof_c[0]:.2f}:{roof_c[1]:.2f}:{roof_c[2]:.2f}"
        c = g.centroid
        tid = detail.tier_at(rings, max(abs(c.x), abs(c.y)))
        if b.get("id") in pins and sc == 1:
            tid = "full"
            stats["pinned"] = stats.get("pinned", 0) + 1
        if tid == "far" and near_reach(g) and sc == 1:      # it stands across the border: real walls, a far block is only a picture
            tid = "shell"
        ts = stats["tiers"].setdefault(tid, {"to_m": 0, "buildings": 0, "voxels": 0, "shapes": 0})
        v0, s0 = stats["voxels"], stats["shapes"]
        nb_ = [j for j, p in enumerate(bpolys) if j != bi and p.distance(g) < 3]
        others = [bpolys[j] for j in nb_]
        xml = []
        if tid in ("far", "mini"):                         # block buildings: 50 cm far ring, or 10 cm miniatures
            # ground-floor pieces reach down to the lowest ground under the footprint (no gap on the downhill side)
            home = (b.get("class") or tags.get("building") or "").lower() in HOUSES
            look = {"year": yr, "roof": roof_of.get(bi, "flat"), "tiled": "tile" in str(tags.get("roof:material") or ""),
                    "parts": part_info.get(bi),
                    "shop": use not in (None, "apartments", "living") or (not home and g.area * sc * sc > 90),
                    "rgb": tuple(int(255 * c_) for c_ in rgb) if rgb else None,
                    "roof_rgb": tuple(int(255 * c_) for c_ in roof_c) if roof_c else None}
            xml = far.build(bi, [(pg, (pm - found * VOX) if pm <= 0.01 else pm, ph) for pg, pm, ph in pieces],
                            "glass" if wall is GLASS else wall[2], base, out / "vox", stats,
                            # next to a street you can drive up to these: finer blocks there
                            cell=0.1 if tid != "far" or near_reach(g) else 0.25 if G["road_poly"].distance(g) < 30.0 else 0.5, storey_m=3.5 * kh, look=look,
                            ground=lambda x_, z_: area.world_y(x_, z_, road=True))
            pieces = []
        snap_parts(pieces, stats)
        for pi, (pg, pm, ph) in enumerate(pieces):
            rects = bm.decompose(pg)
            narrow = []
            for r_ in rects:                               # under 3 m wide: a plain block instead of nothing
                _, _, _, _, W_, D_ = bm.frame_from_rect(r_)
                if min(W_, D_) < 3.0:
                    narrow.append(r_)
            if narrow:
                rects = [r_ for r_ in rects if r_ not in narrow]
                big = [r_ for r_ in narrow if min(bm.frame_from_rect(r_)[4:]) >= 0.8]
                if big:
                    xml += far.build(bi, [(r_, (pm - found * VOX) if pm <= 0.01 else pm, ph) for r_ in big], wall[2], base,
                                     out / "vox", stats, cell=0.1, storey_m=3.4, tag=f"nar{pi}")
                    stats["narrow_blocks"] = stats.get("narrow_blocks", 0) + len(big)
            for ri, rect in enumerate(rects):
                oth = others + [r2 for k2, r2 in enumerate(rects) if k2 != ri]
                up_ = [(tops_w[j] - base - pm) / VOX if j < len(tops_w) else 1e9 for j in nb_] + [1e9] * (len(rects) - 1)
                for p2, (g2, m2, h2) in enumerate(pieces):             # the other wings of the same house
                    if p2 != pi and m2 <= pm + 1.0 and not g2.buffer(0.3).contains(rect.centroid):
                        oth.append(g2); up_.append((h2 - pm) / VOX)
                hu = ph - pm
                if place and hu > 9 and pi == len(pieces) - 1 and roof_of.get(bi) in ("gabled", "hipped"):
                    hu -= min(0.3 * hu, 0.35 * min(bm.frame_from_rect(rect)[4:]))        # mapped heights include the roof
                pinf = far.part_of(part_info.get(bi), pg, ph)
                style_ = style
                if pinf.get("glass"):
                    style_ = dict(style, wall=GLASS, glass=True)
                elif pinf.get("rgb"):
                    c3 = [v_ / 255 for v_ in pinf["rgb"]]
                    style_ = dict(style, glass=False, wall=(f"mat:masonry:{c3[0]:.2f}:{c3[1]:.2f}:{c3[2]:.2f}", 3, "concrete" if hu > 30 else "plaster"))
                if pinf.get("roof") in ("pyramidal", "cone", "dome") and len(rects) == 1:
                    rf_ = min(0.8 * hu, pinf.get("roof_h") or 0.5 * min(bm.frame_from_rect(rect)[4:]))
                    hu = max(3.0, hu - rf_)
                    spires.append((bi, rect, base + pm + bm.unit_top(hu, pm > 1.0) + 0.3, rf_, pinf, style_))
                unit = {"rect": rect, "H": hu, "style": style_, "use": use or ("lobby" if H > 30 else "shop"),
                        "upper": pm > 1.0, "tops": up_, "upper_use": upper_use, "found": found if pm <= 1.0 else 0,
                        "ground": lambda x_, z_, y_=base + pm: (float(area.world_y(np.array([x_]), np.array([z_]), road=True)[0]) + VOX - y_) / VOX,
                        "roof": roof_of.get(bi, "flat") if pi == len(pieces) - 1 and not pinf.get("roof") else "flat"}
                if bi in pier_items:
                    unit["ground"] = None
                if shops_in.get(bi) and not unit["upper"]:      # a long house has several: each part gets the ones in it
                    in_ = [q for q in shops_in[bi] if rect.buffer(0.5).contains(q[0])] or sorted(shops_in[bi], key=lambda q: rect.distance(q[0]))[:1]
                    unit["uses"] = [q[1] for q in in_ if q[1] != "office"]
                    unit["use"] = (unit["uses"] or ["office"])[0]
                uxml = []
                nr_, nd_, ns_, na_, no_, nw_, nu_, nt_, np_, ne_ = (len(stats.get(k_, [])) for k_ in ("room_list", "front_doors", "switches", "awnings_at", "openings_at", "walls_at", "upper_at", "tops_at", "panes_at", "neon_at"))
                bm.build_unit(bi, unit, oth, road_edge, rnd, tier_cfg[tid], uxml, stats)
                dy = base + pm
                for q_ in stats.get("room_list", [])[nr_:]:
                    q_[4] = round(q_[4] + dy, 2)
                for q_ in stats.get("front_doors", [])[nd_:] + stats.get("switches", [])[ns_:]:
                    q_[2] = round(q_[2] + dy, 2)
                for q_ in stats.get("awnings_at", [])[na_:] + stats.get("openings_at", [])[no_:] + stats.get("panes_at", [])[np_:] + stats.get("neon_at", [])[ne_:]:
                    q_[1] += dy
                for q_ in stats.get("upper_at", [])[nu_:]:
                    q_[1] += dy; q_[6] += dy
                for q_ in stats.get("tops_at", [])[nt_:]:
                    q_[4] += dy
                for q_ in stats.get("walls_at", [])[nw_:]:
                    q_[5] += dy; q_[6] += dy
                xml += [shift_y(x, dy) for x in uxml]
                if found >= 3 and pm <= 1.0:
                    stats["foundations"] += 1
        ts["buildings"] += 1
        ts["voxels"] += stats["voxels"] - v0
        ts["shapes"] += stats["shapes"] - s0
        if xml:
            groups.append((f"b{bi}", xml))
    rnd = dice
    # tower tops: stepped pyramids and domes
    for si, (bi, rect, y_, h_, inf, st_) in enumerate(spires):
        Or, ar_, _ex, _ez, Wr, Dr = bm.frame_from_rect(rect)
        # 10 cm where a player gets (nothing else is solid), coarser for the skyline behind the border
        cs = 0.1 if near_reach(rect) else 0.2 if max(Wr, Dr) < 50 else 0.4
        nx, nz, nh = (max(2, int(round(v_ / cs))) // 2 * 2 for v_ in (Wr, Dr, h_))
        q_ = np.minimum(1.0, np.minimum(np.minimum(np.arange(nx)[:, None], nx - 1 - np.arange(nx)[:, None]) / (nx / 2 - 0.5),
                                        np.minimum(np.arange(nz)[None, :], nz - 1 - np.arange(nz)[None, :]) / (nz / 2 - 0.5)))
        hh = (np.sqrt(np.maximum(0, 1 - (1 - q_) ** 2)) if inf["roof"] == "dome" else q_) * (nh - 1)
        thick = max(3.0, 2.0 * nh / min(nx, nz) + 1.5)
        rgb_ = inf.get("roof_rgb") or inf.get("rgb") or (150, 146, 138)
        parts_ = []
        for i0, j0, k0 in ((i, j, k) for i in range(0, nx, 250) for j in range(0, nz, 250) for k in range(0, nh, 250)):
            h1 = hh[i0:i0 + 250, j0:j0 + 250, None]
            k_ = np.arange(k0, min(nh, k0 + 250))[None, None, :]
            arr = np.where((k_ <= h1) & (k_ > h1 - thick), 73, 0).astype(np.uint8)
            if not arr.any():
                continue
            if any(v_ % 2 for v_ in arr.shape[:2]):
                arr = np.pad(arr, ((0, arr.shape[0] % 2), (0, arr.shape[1] % 2), (0, 0)))
            name = f"spire_{si}_{len(parts_)}.vox"
            voxio.write_vox_array(out / "vox" / name, arr[:, ::-1, :].copy(), {73: rgb_})
            cx, cz = bm.rot_pt(Or, ar_, i0 * cs + arr.shape[0] * cs / 2 + (Wr - nx * cs) / 2, j0 * cs + arr.shape[1] * cs / 2 + (Dr - nz * cs) / 2)
            sc_ = f' scale="{cs / 0.1:g}"' if cs != 0.1 else ""
            parts_.append(f'<vox pos="{cx:.2f} {y_ + k0 * cs:.2f} {cz:.2f}" rot="0 {ar_:.1f} 0" file="MOD/vox/{name}"{sc_}/>')
        groups.append((f"spire{si}", parts_))
        roof_top = max(roof_top, y_ + h_)
        stats["shapes"] += len(parts_)
    # roofs on posts: ferry floats, petrol stations, market halls (they were drawn as brick houses)
    cxml = []
    G["canopies"] = [q_[0] for q_ in canopies]
    for ci_, (g, deck_y, ch_) in enumerate(canopies):
        rect = g.minimum_rotated_rectangle
        if rect.geom_type != "Polygon" or min(bm.frame_from_rect(rect)[4:]) < 1.0:
            continue
        Or, ar_, _ex, _ez, Wr, Dr = bm.frame_from_rect(rect)
        cs = VOX                                           # coarser voxels have no body in the game
        nx, nz = (int(round(v_ / cs)) // 2 * 2 for v_ in (Wr, Dr))
        c4 = [Point(*bm.rot_pt(Or, ar_, u_ * Wr, v_ * Dr)) for u_ in (0.02, 0.5, 0.98) for v_ in (0.02, 0.5, 0.98)]
        gs_ = [deck_y] if deck_y is not None else [v_ for v_ in (v2_ground.ground_top(G, area, p_.x, p_.y) for p_ in c4) if v_ is not None]
        if not gs_:
            continue
        lo_y, hi_y = min(gs_) - 0.1, max(gs_)
        clear_h = min(6.0, max(3.0, float(ch_ or 3.6))) * kh
        nh = max(4, min(250, int(round((hi_y - lo_y + clear_h) / cs)) + max(1, round(0.3 * kh / cs))))
        slab_ = max(1, round(0.3 * kh / cs))
        inside_ = np.ones((nx, nz), bool)
        if g.area < 0.93 * rect.area:
            ux, uz = np.meshgrid((np.arange(nx) + 0.5) * cs, (np.arange(nz) + 0.5) * cs, indexing="ij")
            wx_, wz_ = bm.rot_pt(Or, ar_, ux, uz)
            inside_ = shapely.contains_xy(g, wx_, wz_)
        arr = np.zeros((nx, nz, slab_), np.uint8)
        arr[inside_] = 74
        arr[:, :, slab_ - 1][inside_] = 73
        for k_, (x_, z_) in enumerate((x_, z_) for x_ in range(0, nx, 256) for z_ in range(0, nz, 256)):
            part = arr[x_:x_ + 256, z_:z_ + 256]
            if not part.any():
                continue
            name = f"canopy_{ci_}_{k_}.vox"
            voxio.write_vox_array(out / "vox" / name, part[:, ::-1, :].copy(), {73: (150, 152, 150), 74: (196, 196, 190)})
            cx, cz = bm.rot_pt(Or, ar_, (x_ + part.shape[0] / 2) * cs, (z_ + part.shape[1] / 2) * cs)
            cxml.append(f'<vox pos="{cx:.2f} {lo_y + (nh - slab_) * cs:.2f} {cz:.2f}" rot="0 {ar_:.1f} 0" file="MOD/vox/{name}"/>')
        pt_ = max(1, round(0.25 * kh / cs))
        step_ = max(pt_ + 2, int(round(6.0 * kh / cs)))
        for i_ in sorted({min(nx - pt_ - 1, v_) for v_ in list(range(1, nx - pt_, step_)) + [nx - pt_ - 1]}):
            for j_ in sorted({min(nz - pt_ - 1, v_) for v_ in list(range(1, nz - pt_, step_)) + [nz - pt_ - 1]}):
                if i_ >= 0 and j_ >= 0 and inside_[i_, j_]:
                    px_, pz_ = bm.rot_pt(Or, ar_, i_ * cs, j_ * cs)
                    cxml.append(f'<voxbox pos="{px_:.2f} {lo_y:.2f} {pz_:.2f}" rot="0 {ar_:.1f} 0" size="{pt_} {nh - slab_} {pt_}" material="metal" color="0.27 0.29 0.31"/>')
        bpolys.append(g)
        stats["canopies"] = stats.get("canopies", 0) + 1
    if cxml:
        groups.append(("canopies", cxml))
    # houses are drawn as blocks with straight walls, which can stand a little over the outline in the data: from here on a house
    # is both together, or fences, signs and washing lines run through its rooms (2026-12-24: 374 pieces of wall in Lisbon)
    blocks_ = {}
    for q_ in stats.get("blocks_at", []):
        blocks_.setdefault(q_[0], []).append(Polygon(list(zip(q_[1::2], q_[2::2]))))
    for i_, more_ in blocks_.items():
        if isinstance(i_, int) and i_ < len(items):
            whole_ = unary_union([bpolys[i_], *more_]).buffer(0)
            whole_ = max(getattr(whole_, "geoms", [whole_]), key=lambda q: q.area)
            if whole_.geom_type == "Polygon" and whole_.area >= bpolys[i_].area * 0.98:
                bpolys[i_] = whole_
                items[i_] = (items[i_][0], whole_, *items[i_][2:])
    # street furniture at OSM positions (y on the ground there)
    sxml = []
    road = G["road_poly"]

    def gy_at(p, lift=0.0, natural=False):
        """The top of the ground voxels at p (road, or the sidewalk one voxel up), plus a hair for instances.
        natural: on park grass the ground eases toward the natural height; stand on the lower of the two (a trunk a
        little in the ground, never a tree in the air)."""
        # the lowest ground under the prop's footprint corners: on a step edge it stands on the low side, never overhangs
        gs = [v2_ground.ground_top(G, area, p.x + dx, p.y + dz) for dx, dz in ((-0.15, -0.15), (0.15, -0.15), (-0.15, 0.15), (0.15, 0.15))]
        gs = [v for v in gs if v is not None]
        g = min(gs) if gs else None
        if g is None:                                   # outside every ground layer (should not happen)
            g = v2_ground.surface_y(float(area.world_y(np.array([p.x]), np.array([p.y]), road=True)[0]), VOX, False)
        return g + (0.02 if lift > 0 else 0.0)          # a hair over the voxels, not 5 cm

    def ok_spot(p, clear=0.5):
        return play.buffer(-2).contains(p) and not any(bp.buffer(clear).contains(p) for bp in bpolys if bp.distance(p) < 2)

    def to_kerb(p, off=0.7):
        """p itself, or its spot on the sidewalk when it falls on our (estimated) road; None if there is none."""
        if not road.contains(p):
            return p
        q = nearest_points(road_edge, p)[0]
        dx, dz = q.x - p.x, q.y - p.y
        L_ = math.hypot(dx, dz) or 1.0
        p = Point(q.x + dx / L_ * off, q.y + dz / L_ * off)
        return None if L_ > area.m(6.0) or road.contains(p) or road.distance(p) < min(0.4, off * 0.6) else p
    if O.get("lamps", True) and not mini:
        street_m = sum(r["g"].intersection(aoi).length for r in G["roads"] if r["cls"] != "service")
        if sum(aoi.contains(p) for p in furn["lamp"]) < street_m / 250:      # hardly any in the map data: a street has lamps all the same
            furn["lamp"] += yards.lamps(G, aoi, bpolys, STRtree(bpolys) if bpolys else None, furn["tree"] + furn["lamp"])
    if O.get("trees", True) and O.get("fill_trees", True) and not mini and sc == 1:      # and trees: hardly any place has them mapped
        mapped_ = [p for p in furn["tree"] if aoi.contains(p)]
        st_ = Point(*(float(v_) for v_ in cfg["spawn"][:2])) if cfg.get("spawn") else Point(0, 0)
        more_, isles_ = yards.trees(G, play, bpolys, STRtree(bpolys) if bpolys else None, mapped_, st_, (place or {}).get("name", ""), rnd, many(cfg, 70, 170))
        furn["tree"] += more_ + [p for p, _ in isles_]
        for p, a_ in isles_:                             # a bed of soil with a kerb in a parking bay
            y_ = gy_at(p, 0.0)
            t_ = math.radians(a_)
            for w_, l_, h_, m_, c_ in ((2.4, 4.6, 0.2, "concrete", "0.56 0.55 0.52"), (2.0, 4.2, 0.3, "dirt", "0.30 0.24 0.17")):
                sxml.append(f'<voxbox pos="{p.x - w_ / 2 * math.cos(t_) - l_ / 2 * math.sin(t_):.2f} {y_ - 0.1:.2f} {p.y + w_ / 2 * math.sin(t_) - l_ / 2 * math.cos(t_):.2f}" rot="0 {a_:.1f} 0" '
                            f'size="{round(w_ * 10)} {round(h_ * 10) + 1} {round(l_ * 10)}" material="{m_}" color="{c_}"/>')
        isle_ = unary_union([p.buffer(2.7) for p, _ in isles_]) if isles_ else None
        G["bays"] = [q_ for q_ in G["bays"] if isle_ is None or not isle_.contains(q_[0])]
        stats["trees_filled"] = [len(more_), len(isles_)]
    else:
        isles_ = []
    lamps_at = []
    for p in (furn["lamp"] if O.get("lamps", True) and not mini else []):
        p = to_kerb(p)
        if p is None:
            continue
        if ok_spot(p) and (water is None or not water.contains(p)):
            sxml.append(f'<instance pos="{p.x:.2f} {gy_at(p, 0.2):.2f} {p.y:.2f}" rot="0 {rnd.uniform(0, 360):.0f} 0" file="BUILT-IN/prefab/light/floor_lamppost.xml"/>')
            stats["lamps"] += 1
            lamps_at.append(p)
    war = max(0.0, min(1.0, float(O.get("war", 0) or 0)))
    season = O.get("season", "summer")
    treed = []
    for p in (furn["tree"] if O.get("trees", True) and not mini else []):
        p0_, p = p, to_kerb(p, 1.0)
        if p is None or (p is not p0_ and any(p.distance(q) < 3.0 for q in treed)):
            continue
        if ok_spot(p, 1.0) and (water is None or not water.contains(p)):
            treed.append(p)
            t = rnd.choice(["tree_small", "tree_medium", "tree_small", "tree_birch"])
            if season == "winter":
                t += "_winter"
            elif season == "autumn" and rnd.random() < 0.6:
                t = "tree7_autumn"
            if war and rnd.random() < war * 0.6:
                t = rnd.choice(["tree3_stump", "tree7_stump", "tree7_torn"])
            sxml.append(f'<vox pos="{p.x:.2f} {gy_at(p, 0.2, True):.2f} {p.y:.2f}" rot="0 {rnd.uniform(0, 360):.0f} 0" file="BUILT-IN/vox/nature/tree/{t}.vox"/>')
            stats["trees"] += 1
    # hydrants where nobody mapped them: in North America one stands about every 100 m, on one side of the street
    here_us_ = place is None and 25 < area.lat0 < 62 and -170 < area.lon0 < -52
    if here_us_ and not mini and sc == 1:
        for r_ in G["roads"]:
            if r_["cls"] in ("residential", "unclassified", "tertiary", "secondary", "primary") and O.get("props", True):
                for s_ in np.arange(16.0, r_["g"].length - 10, 100.0):
                    a_, b_ = r_["g"].interpolate(s_), r_["g"].interpolate(s_ + 1)
                    q_ = Point(a_.x - (b_.y - a_.y) * (r_["w"] / 2 + 0.6), a_.y + (b_.x - a_.x) * (r_["w"] / 2 + 0.6))
                    if play.contains(q_) and all(q_.distance(o_) > 75 for o_ in furn["hydrant"]):
                        furn["hydrant"].append(q_)
    for kind, f in (("bin", "BUILT-IN/vox/prop/trashcan.vox"), ("hydrant", "BUILT-IN/vox/prop/firehydrant.vox")):
        for p in (furn[kind] if O.get("props", True) and not mini else []):
            p = to_kerb(p, 0.5)
            if p is not None and ok_spot(p):
                sxml.append(f'<vox pos="{p.x:.2f} {gy_at(p, 0.2):.2f} {p.y:.2f}" rot="0 {rnd.uniform(0, 360):.0f} 0" file="{f}"' + (' tags="tdwater"/>' if kind == "hydrant" else "/>"))
                stats["props"] += 1
                stats[kind + "s"] = stats.get(kind + "s", 0) + 1
    # everything else the map data places: walls, fences, gates, tanks, statues, boards, playgrounds ... at its real position
    if O.get("mapped", True) and O.get("props", True) and sc == 1 and not mini:
        import mapped
        st_ = Point(*(float(v_) for v_ in cfg["spawn"][:2])) if cfg.get("spawn") else Point(0, 0)
        more_, stats["mapped"], used_, stats["mapped_real"], cells_ = mapped.draw(
            out, G, play, osm_elements(area), area, bpolys, water, float(area.water_y(water)) if water is not None and not water.is_empty else 0.0, gy_at, to_kerb, st_,
            [Point(d_[1], d_[3]) for d_ in stats.get("front_doors", [])], stats.get("walls_at", []), stats.get("openings_at", []), rnd, (place or {}).get("name", ""),
            street.language(cfg.get("place") or "") == "en", many(cfg, 260, 900), season, area.lat0)
        sxml += more_
        treed += used_
        stats["voxels"] += cells_
        stats["shapes"] += len(more_)
        if O.get("gardens", True):
            import plots
            small_ = [q_[1].geom_type == "Polygon" and q_[6] < 11.5 and 35 < q_[1].area < 330 and q_[4] in (None, "apartments", "living") and i_ not in pier_items
                      and ((q_[0].get("class") or q_[7].get("building") or "").lower() in HOUSES or (q_[7].get("building") or q_[0].get("class") or "yes") == "yes" and q_[1].area < 200)
                      for i_, q_ in enumerate(items)]
            more_, stats["gardens"], cells_, stats["gardens_n"] = plots.draw(
                out, G, play, [q_[1] for q_, s_ in zip(items, small_) if s_], [q_[1] for q_, s_ in zip(items, small_) if not s_ and q_[1].geom_type == "Polygon"], used_, water, gy_at, to_kerb, st_,
                [Point(d_[1], d_[3]) for d_ in stats.get("front_doors", [])], yards.ground_kind, rnd, lib, (place or {}).get("name", ""), many(cfg, 220, 1100))
            sxml += more_
            stats["voxels"] += cells_
            stats["shapes"] += len(more_)
    # parked cars along streets with parking lanes (both sides), clear of junctions
    cars = ["generic_sedan_red", "generic_small_blue", "suv_silver", "van_white", "pickup_red", "generic_stationwagon_blue_dark",
            "classic_blue", "generic_sedan_white_stripes", "suv_silver_dirty", "pickup_black", "generic_taxi_yellow", "van_lts_beige"]
    placed = []
    left = bool(place and place.get("drive_left"))
    junc = G.get("junctions")
    btree = STRtree(bpolys) if bpolys else None
    deck_u = unary_union([b_["g"].buffer(b_["w"] / 2 + area.m(1.0)) for b_ in G.get("bridges") or []]) if G.get("bridges") else None

    def car_fits(c, dx, dz, hw=1.1, hl=2.5):
        """A car's footprint at c along (dx, dz): all on the road, clear of buildings, junctions and bridges."""
        f_ = Polygon([(c.x + dx * a - dz * b, c.y + dz * a + dx * b) for a, b in ((-hl, -hw), (hl, -hw), (hl, hw), (-hl, hw))])
        if not road.contains(f_) or (junc is not None and junc.intersects(f_)) or (deck_u is not None and deck_u.intersects(f_)):
            return False
        return btree is None or not any(bpolys[int(i)].distance(f_) < hw * 0.35 for i in btree.query(f_.buffer(hw * 0.5)))
    parked = []                                        # the ground the big machines stand on
    if O.get("machines", True) and O.get("props", True) and not mini:
        st_ = Point(*(float(v_) for v_ in cfg["spawn"][:2])) if cfg.get("spawn") else Point(0, 0)
        sea_y = float(area.water_y(water)) if water is not None and not water.is_empty else 0.0
        def bed_at(p):
            g = v2_ground.sea_bed(G, area, p.x, p.y)
            return sea_y - 8.0 if g is None else g
        big, parked = yards.machines(G, play, bpolys, btree, treed, st_, gy_at, water, sea_y, left, rnd, bed=bed_at,
                                    homes=sum(d_[0] in street.HOMES for d_ in stats.get("front_doors", [])) > 0.85 * max(1, len(stats.get("front_doors", []))))
        sxml += [f'<instance pos="{x_:.2f} {y_:.2f} {z_:.2f}" rot="0 {a_:.1f} 0" file="BUILT-IN/prefab/vehicle/{v_}.xml"/>' for v_, x_, y_, z_, a_ in big]
        stats["machines"] = [v_.split("/")[1] for v_, *_ in big]
    if O.get("railway", True) and sc == 1 and not mini and G.get("tracks"):      # platforms, the wire over the tracks, a train that stands there
        import railway
        more_, stats["railway"], stand_, cells_ = railway.draw(
            out, G, play, osm_elements(area), area, bpolys, water, gy_at, Point(*(float(v_) for v_ in cfg["spawn"][:2])) if cfg.get("spawn") else Point(0, 0),
            random.Random(5), (place or {}).get("name", ""), v2_ground.PAL, lambda a_, b_: many(cfg, a_, b_))
        sxml += more_
        parked = list(parked) + stand_
        stats["voxels"] += cells_
        stats["shapes"] += len(more_)
    for r in G["roads"]:
        if r["cls"] not in ("primary", "secondary", "tertiary", "residential", "unclassified") or r["w"] < 6.5:
            continue
        gl = r["g"]
        for side in (-1, 1):
            s = rnd.uniform(4, 8)
            while s < gl.length - 6:
                p0, p1 = gl.interpolate(s), gl.interpolate(min(gl.length, s + 0.5))
                dx, dz = p1.x - p0.x, p1.y - p0.y
                n_ = math.hypot(dx, dz) or 1
                off = r["w"] / 2 - 1.3
                c = Point(p0.x - dz / n_ * off * side, p0.y + dx / n_ * off * side)
                # along the kerb, nose with the traffic of its side (a car's front is its -z; they all stood across the street)
                rev = (side < 0) != left and not r["oneway"]
                yaw = math.degrees(math.atan2(dx, dz) if rev else math.atan2(-dx, -dz))
                busy = btree is None or any(bpolys[int(i)].distance(c) < 14 for i in btree.query(c.buffer(14)))
                if (play.buffer(-4).contains(c) and rnd.random() < (0.6 if busy else 0.12)
                        and road_edge.distance(c) < 2.2 and car_fits(c, dx / n_, dz / n_) and all(c.distance(q) > 6.0 for q, _ in placed[-40:])
                        and not any(c.distance(x) < 12 for x in G["crossings"] if abs(x.x - c.x) < 12)):
                    placed.append((c, yaw))
                s += 6.6
    mid_ = Point(*(float(v_) for v_ in cfg["spawn"][:2])) if cfg.get("spawn") else Point(0, 0)
    placed.sort(key=lambda q_: q_[0].distance(mid_) * rnd.uniform(0.45, 1.0))          # most of them where people walk
    lots_ = [b_ for b_ in G["bays"] if play.buffer(-4).contains(b_[0]) and rnd.random() < 0.4]
    rnd.shuffle(lots_)                                 # parked in marked bays, on top of the cars along the streets
    if parked:
        clear_ = unary_union([f_.buffer(3.6) for f_ in parked])                # a car is up to 5 m long: no bumper in a digger's track
        placed, lots_ = [q for q in placed if not clear_.contains(q[0])], [q for q in lots_ if not clear_.contains(q[0])]
    if G["digs"]:                                      # nobody parks in a trench
        import roadworks
        dug_ = unary_union([f_["zone"].buffer(2.6) for f_ in G["digs"]])
        placed, lots_ = [q for q in placed if not dug_.contains(q[0])], [q for q in lots_ if not dug_.contains(q[0])]
        sxml += roadworks.dress(street.Kit(out), G["digs"], gy_at, here_us_)
        stats["roadworks"] = len(G["digs"])
    real_ = int(cfg["prof"]["cars"] * (1 - 0.6 * war))
    rest_ = placed[real_:]                             # the kerbs further on: cars of one piece (gen/cars.py)
    placed = placed[:real_] + lots_[:int(40 * (1 - 0.6 * war))]
    if O.get("light_cars", True) and not mini and sc == 1 and not war:
        import cars as light_cars
        k_ = street.Kit(out)
        rest_ += [q for q in G["bays"] if play.buffer(-4).contains(q[0]) and rnd.random() < 0.5 and not any(q[0].distance(o_[0]) < 2.2 for o_ in placed)
                  and (not parked or not clear_.contains(q[0]))]
        rest_.sort(key=lambda q: q[0].distance(mid_) * rnd.uniform(0.6, 1.0))
        for c, yaw in rest_[:many(cfg, 60, 190)]:
            if any(math.hypot(c.x - o_[0].x, c.y - o_[0].y) < 2.4 for o_ in placed):
                continue
            sxml.append(k_.xml(light_cars.car(k_, *light_cars.pick(rnd)), c.x, gy_at(c, 0.0), c.y, yaw + 180 + rnd.uniform(-1.5, 1.5), prop=True))
            stats["light_cars"] = stats.get("light_cars", 0) + 1
    for c, yaw in (placed if not mini else []):
        sxml.append(f'<instance pos="{c.x:.2f} {gy_at(c, 0.1):.2f} {c.y:.2f}" rot="0 {yaw:.0f} 0" file="BUILT-IN/prefab/vehicle/land/{rnd.choice(cars)}.xml"/>')
        stats["cars"] += 1
    # rubble piles against damaged buildings (war-torn)
    if war and not mini:
        rub = []
        for k in range(6):
            r = np.zeros((34, 34, 14), np.uint8)
            xx, yy = np.meshgrid(np.arange(34) - 16.5, np.arange(34) - 16.5, indexing="ij")
            hgt = np.clip(13 * (1 - np.hypot(xx, yy) / (12 + 4 * rnd.random())) + np.random.default_rng(k).normal(0, 1.6, (34, 34)), 0, 13)
            for zz in range(14):
                r[:, :, zz] = np.where(hgt > zz, np.random.default_rng(100 + k * 14 + zz).choice([92, 93, 76, 80, 94], (34, 34)), 0)
            name = f"rubble_{k}.vox"
            voxio.write_vox_array(out / "vox" / name, r, v2_ground.PAL)
            rub.append(name)
        for _ in range(int(war * len(bpolys) * 1.2)):
            bp = rnd.choice(bpolys)
            ext = bp.exterior if bp.geom_type == "Polygon" else bp.convex_hull.exterior
            q = ext.interpolate(rnd.uniform(0, ext.length))
            c = bp.centroid
            dx, dz = q.x - c.x, q.y - c.y
            L_ = math.hypot(dx, dz) or 1
            p = Point(q.x + dx / L_ * 1.6, q.y + dz / L_ * 1.6)
            if play.buffer(-2).contains(p) and not any(b2.contains(p) for b2 in bpolys if b2.distance(p) < 1):
                sxml.append(f'<vox pos="{p.x:.2f} {gy_at(p, 0.0):.2f} {p.y:.2f}" rot="0 {rnd.uniform(0, 360):.0f} 0" file="MOD/vox/{rnd.choice(rub)}"/>')
                stats["props"] += 1
    if O.get("props", True):
        box_xml, stats["containers"] = yards.containers(out, G, play, bpolys, area.m, sc, gy_at, rnd, limit=160 if not mini else 600)
        sxml += box_xml
    if mini and O.get("rim", True):
        rim_xml, stats["rim"] = yards.rim(out, play.buffer(-0.3, join_style=2).simplify(0.3), water, gy_at)
        sxml += rim_xml
    # ---------------------------------------------------------------- CC0 library: street life
    def face(p, q):                                     # yaw that turns a model's front (+z) from p towards q
        return math.degrees(math.atan2(q.x - p.x, q.y - p.y))

    def free(p, clear=0.6):
        return ok_spot(p, clear) and not road.contains(p) and (water is None or not water.contains(p))

    if not mini and O.get("props", True):
        # traffic lights on the sidewalk corners of real signals: our own mast-arm signal, arm over the road
        tl = np.zeros((4, 64, 47), np.uint8)              # [x, z (arm along +z), up]; pole at the middle of z
        tl[1:3, 31:33, 0:46] = 121                         # pole 20 cm square, 4.6 m
        tl[1:3, 33:60, 43:45] = 121                        # arm 2.7 m
        tl[0:4, 55:59, 30:43] = 122                        # signal head hanging under the arm end
        for k0, on_, off_ in ((39, 123, 127), (35, 128, 128), (31, 129, 125)):
            # red over amber over green. One lamp lit a side: the arm's own street has red, the cross street green
            for y_, z_, colr in ((slice(1, 3), 55, on_), (slice(1, 3), 58, on_), (0, slice(56, 58), off_), (3, slice(56, 58), off_)):
                tl[y_, z_, k0:k0 + 2] = colr
        tl[0:4, 30:34, 22:27] = 122                        # pedestrian signal box on the pole
        tl[0, 31:33, 23:25] = 126
        tl[3, 31:33, 23:25] = 126
        voxio.write_vox_array(out / "vox" / "signal.vox", tl[:, ::-1, :].copy(),
                              {121: (38, 44, 40), 122: (22, 22, 24), 123: (210, 36, 28), 124: (230, 150, 30),
                               125: (40, 200, 96), 126: (236, 236, 228), 127: (62, 16, 14), 128: (66, 46, 14), 129: (14, 52, 28)})
        done = []
        for sgl in furn["signal"] + list(G.get("signals") or []):
            if any(sgl.distance(q) < 18 for q in done) or not play.buffer(-3).contains(sgl):
                continue
            done.append(sgl)
            placed_here = 0
            for k in range(8):
                ang = math.radians(45 + 90 * (k % 4) + (0 if k < 4 else 20))
                for dist in (6, 8, 10, 12):
                    q = Point(sgl.x + math.cos(ang) * dist, sgl.y + math.sin(ang) * dist)
                    if free(q, 0.4):
                        sxml.append(f'<vox pos="{q.x:.2f} {gy_at(q):.2f} {q.y:.2f}" rot="0 {face(q, sgl) % 360:.1f} 0" '
                                    f'file="MOD/vox/signal.vox"/>')
                        stats["traffic_lights"] = stats.get("traffic_lights", 0) + 1
                        placed_here += 1
                        break
                if placed_here >= 2:
                    break
        # benches where OSM has benches
        for p in furn["bench"]:
            it = lib.pick("bench", rnd)
            if it and free(p, 0.5):
                sxml.append(lib.xml(it, p.x, gy_at(p, 0.1), p.y, rnd.choice([0, 90, 180, 270]) + rnd.uniform(-8, 8)))
                stats["benches"] = stats.get("benches", 0) + 1
        # dumpsters along service alleys
        for r in G["roads"]:
            if r["cls"] != "service":
                continue
            gl, s_ = r["g"], rnd.uniform(5, 20)
            while s_ < gl.length - 3:
                p0, p1 = gl.interpolate(s_), gl.interpolate(min(gl.length, s_ + 0.5))
                dx, dz = p1.x - p0.x, p1.y - p0.y
                n_ = math.hypot(dx, dz) or 1
                side = rnd.choice([-1, 1])
                off = r["w"] / 2 + 1.1
                q = Point(p0.x - dz / n_ * off * side, p0.y + dx / n_ * off * side)
                it = lib.pick("dumpster", rnd)
                if it and rnd.random() < 0.55 and free(q, 0.3):
                    sxml.append(lib.xml(it, q.x, gy_at(q, 0.1), q.y, math.degrees(math.atan2(-dz, dx))))
                    stats["dumpsters"] = stats.get("dumpsters", 0) + 1
                s_ += rnd.uniform(30, 60)
        # a construction zone or two: cones, barriers and a work light on the sidewalk in front of a building
        for _ in range(1 + int(half * half / 60000)):
            if not bpolys or road_edge.is_empty:
                break
            bp = rnd.choice(bpolys)
            q_b, q_r = nearest_points(bp.exterior if bp.geom_type == "Polygon" else bp.convex_hull.exterior, road_edge)
            ox_, oz_ = q_r.x - q_b.x, q_r.y - q_b.y
            n_ = math.hypot(ox_, oz_) or 1
            ux, uz = -oz_ / n_, ox_ / n_
            for j, cat in enumerate(["construction", "cone", "cone", "construction", "cone"]):
                t_ = (j - 2) * 1.8
                q = Point(q_b.x + ox_ / n_ * 1.6 + ux * t_, q_b.y + oz_ / n_ * 1.6 + uz * t_)
                it = lib.pick(cat, rnd)
                if it and play.buffer(-2).contains(q):
                    sxml.append(lib.xml(it, q.x, gy_at(q, 0.05), q.y, math.degrees(math.atan2(ux, uz)) + 90))
                    stats["construction"] = stats.get("construction", 0) + 1

    if not mini and O.get("props", True):
        # road signs near some crossings, bikes against building fronts
        for c in (G["crossings"] if not (O.get("street_life", True) and sc == 1) else []):      # gen/roadsigns.py puts up the real ones
            if rnd.random() > 0.12:
                continue
            for _ in range(6):
                q = Point(c.x + rnd.uniform(-7, 7), c.y + rnd.uniform(-7, 7))
                if free(q, 0.3):
                    it = lib.pick("sign", rnd)
                    if it:
                        sxml.append(lib.xml(it, q.x, gy_at(q, 0.05), q.y, lib.face_yaw(it, q, c)))
                        stats["signs"] = stats.get("signs", 0) + 1
                    break
        from shapely.ops import nearest_points as _np
        for _ in range(int(len(bpolys) * 0.25)):
            bp = rnd.choice(bpolys)
            ext = bp.exterior if bp.geom_type == "Polygon" else bp.convex_hull.exterior
            q0 = ext.interpolate(rnd.uniform(0, ext.length))
            cc = bp.centroid
            dx, dz = q0.x - cc.x, q0.y - cc.y
            n_ = math.hypot(dx, dz) or 1
            q = Point(q0.x + dx / n_ * 0.9, q0.y + dz / n_ * 0.9)
            it = lib.pick("bike", rnd)
            if it and free(q, 0.2):
                sxml.append(lib.xml(it, q.x, gy_at(q, 0.02), q.y, math.degrees(math.atan2(dx, dz)) + 90))
                stats["bikes"] = stats.get("bikes", 0) + 1

    if not mini and O.get("props", True) and O.get("pavement", True) and not war:
        there = yards.standing(sxml, gy_at)
        st_ = Point(*(float(v_) for v_ in cfg["spawn"][:2])) if cfg.get("spawn") else Point(0, 0)
        light_ = richness(cfg) == "light"
        green_, seats_ = yards.pavement(G, play, bpolys, btree, treed + there, parked, st_, rnd, many(cfg, 130.0, 170.0, 240.0),
                                       planters=many(cfg, 36, 70, 130), cafes=many(cfg, 14, 26, 50))
        shops_ = [Point(d_[1], d_[3]) for d_ in stats.get("front_doors", []) if d_[0] not in street.HOMES]
        shops_ = STRtree(shops_) if shops_ else None      # stone planters stand where shops are, not along family homes
        green_ = [q_ for q_ in green_ if shops_ is not None and len(shops_.query(Point(q_[0], q_[1]).buffer(35.0), predicate="contains")) >= 2]
        for x_, z_, a_ in green_:
            pl_, bu_ = lib.pick("planter", rnd), lib.pick("bush", rnd)
            sxml.append(lib.xml(pl_, x_, gy_at(Point(x_, z_), 0.0), z_, a_, 0.8))
            sxml.append(lib.xml(bu_, x_, gy_at(Point(x_, z_), 0.35), z_, rnd.uniform(0, 360), rnd.uniform(0.5, 0.62)))
        tops_ = yards.parasol_table(out) if seats_ else []
        for x_, z_, a_ in seats_:
            sxml.append(f'<vox pos="{x_:.2f} {gy_at(Point(x_, z_), 0.0):.2f} {z_:.2f}" rot="0 {a_ % 360:.1f} 0" file="MOD/vox/{rnd.choice(tops_)}"/>')
            ch_ = lib.pick("furniture", rnd, "chairRounded")
            for k_ in (1, -1):                                 # two chairs, facing the table
                q = Point(x_ + 0.85 * k_ * math.cos(math.radians(a_)), z_ - 0.85 * k_ * math.sin(math.radians(a_)))
                sxml.append(lib.xml(ch_, q.x, gy_at(q, 0.0), q.y, face(q, Point(x_, z_)) + rnd.uniform(-15, 15)))
        stats["planters"], stats["cafe_tables"] = len(green_), len(seats_)
        if O.get("street_life", True) and sc == 1:
            hung_ = stats.setdefault("openings_at", [])
            if stats.get("roof_kit"):
                air_ = lambda p: play.contains(p) and not any(bpolys[int(j)].contains(p) for j in btree.query(p))  # noqa: E731
                more_, stats["fronts"] = fronts.dress(stats["roof_kit"]["k"], stats["roof_kit"]["region"], stats.get("upper_at", []), hung_, stats.get("walls_at", []),
                                                      stats.get("tops_at", []), stats.get("front_doors", []), air_, many(cfg, 110.0, 170.0, 240.0), st_, rnd, light_,
                                                      street.big_words(cfg.get("place") or ""), many(cfg, 520, 520, 1100))
                cloth_ = fronts.curtains(stats["roof_kit"]["k"], stats.get("panes_at", []), st_, many(cfg, 0.0, 120.0, 170.0), many(cfg, 0, 700, 1300))
                neon_ = fronts.neons(stats["roof_kit"]["k"], stats.get("neon_at", []), st_, many(cfg, 60.0, 130.0, 190.0), many(cfg, 8, 50, 90), street.LANG[0] or "en")
                stats["fronts"]["curtains and blinds"], stats["fronts"]["neon signs"] = len(cloth_), len(neon_)
                sxml += more_ + cloth_ + neon_
            more_, stats["street"] = street.dress(out, G, play, bpolys, btree, yards.standing(sxml, gy_at) + parked, st_, gy_at, yards.ground_kind, rnd,
                                                  real, stats.get("front_doors", []), lib, cfg.get("place") or "", many(cfg, 420, 1100, 2400), many(cfg, 130.0, 190.0, 260.0),
                                                  stats.get("walls_at", []), hung_, stats.get("awnings_at", []), lamps_at, addr_,
                                                  fronts.USUAL.get((stats.get("roof_kit") or {}).get("region"), fronts.HERE)[3] >= 0.15,
                                                  {"america": here_us_, "britain": bool(place) and place["name"] == "britain", "left": left})
            sxml += more_
    for k_ in ("walls_at", "openings_at", "awnings_at", "upper_at", "panes_at", "neon_at", "tops_at", "roof_kit"):
        stats.pop(k_, None)

    if not mini and O.get("props", True) and O.get("poles", place is None or place["poles"]):
        # power poles: wood pole 9 m, crossarm at 8.3 m, three wires per span (Teardown ropes, they drop with the pole)
        pole = np.zeros((22, 4, 92), np.uint8)
        pole[9:13, 1:3, :90] = 57                          # wood pole 0.4 m
        pole[0:22, 1:3, 82:84] = 58                        # crossarm 2.2 m
        for xi in (1, 11, 20):
            pole[xi, 1:3, 84:87] = 121                     # insulators (metal range)
        voxio.write_vox_array(out / "vox" / "power_pole.vox", pole, {57: (88, 66, 46), 58: (98, 74, 52), 121: (150, 150, 155)})
        tall_near = STRtree([bp for bp, it in zip(bpolys, items) if it[6] > 15]) if bpolys else None
        for r in G["roads"]:
            if r["cls"] not in ("residential", "unclassified", "tertiary") or r["g"].length < 60:
                continue
            gl = r["g"]
            side = rnd.choice([-1, 1])
            poles_ = []
            s_ = rnd.uniform(5, 15)
            while s_ < gl.length - 5:
                p0, p1 = gl.interpolate(s_), gl.interpolate(min(gl.length, s_ + 0.5))
                dx, dz = p1.x - p0.x, p1.y - p0.y
                n_ = math.hypot(dx, dz) or 1
                off = r["w"] / 2 + 0.7
                q = Point(p0.x - dz / n_ * off * side, p0.y + dx / n_ * off * side)
                downtown = tall_near is not None and len(tall_near.query(q.buffer(25))) > 0
                if not downtown and free(q, 0.3):
                    poles_.append((q, math.degrees(math.atan2(dx, dz)), gy_at(q, 0.0)))
                else:
                    poles_.append(None)
                s_ += 34
            prev = None
            for pp in poles_:
                if pp is None:
                    prev = None
                    continue
                q, yaw, gy = pp
                sxml.append(f'<vox pos="{q.x:.2f} {gy:.2f} {q.y:.2f}" rot="0 {yaw:.1f} 0" file="MOD/vox/power_pole.vox"/>')
                stats["power_poles"] = stats.get("power_poles", 0) + 1
                if prev is not None:
                    pq, pyaw, pgy = prev
                    for k_ in (-1.0, 0.0, 1.0):                   # left, middle, right insulators
                        ax, az = math.radians(yaw), math.radians(pyaw)
                        a1 = (pq.x + math.cos(az) * k_, pgy + 8.6, pq.y - math.sin(az) * k_)
                        b1 = (q.x + math.cos(ax) * k_, gy + 8.6, q.y - math.sin(ax) * k_)
                        sxml.append(f'<rope pos="{a1[0]:.2f} {a1[1]:.2f} {a1[2]:.2f}" slack="0.6" strength="30" color="0.08 0.08 0.08">'
                                    f'<location pos="0 0 0"/><location pos="{b1[0] - a1[0]:.2f} {b1[1] - a1[1]:.2f} {b1[2] - a1[2]:.2f}"/></rope>')
                        stats["wires"] = stats.get("wires", 0) + 1
                prev = pp

    if not mini and war:
        # burnt-out wrecks where cars would park, scattered debris around them
        spare = placed[int(cfg["prof"]["cars"] * (1 - 0.6 * war)):]
        for c, yaw in spare[:int(len(spare) * war * 0.6)]:
            it = lib.pick("wreck", rnd)
            if not it:
                break
            sxml.append(lib.xml(it, c.x, gy_at(c, 0.05), c.y, yaw + 90 + rnd.uniform(-35, 35)))
            stats["wrecks"] = stats.get("wrecks", 0) + 1
            for _ in range(rnd.randint(1, 3)):
                d_ = lib.pick("war_debris", rnd)
                q = Point(c.x + rnd.uniform(-3, 3), c.y + rnd.uniform(-3, 3))
                if d_ and play.buffer(-2).contains(q):
                    sxml.append(lib.xml(d_, q.x, gy_at(q, 0.02), q.y, rnd.uniform(0, 360)))
        # barricades across some streets at crossings
        for c in G["crossings"]:
            if rnd.random() > war * 0.18 or not play.buffer(-6).contains(c):
                continue
            best = min(G["roads"], key=lambda rr: rr["g"].distance(c), default=None)
            if best is None or best["g"].distance(c) > 5:
                continue
            s_ = best["g"].project(c)
            a_, b_ = best["g"].interpolate(max(0, s_ - 1)), best["g"].interpolate(min(best["g"].length, s_ + 1))
            tx, tz = b_.x - a_.x, b_.y - a_.y
            n_ = math.hypot(tx, tz) or 1
            vx, vz = -tz / n_, tx / n_
            w_ = best["w"]
            k_ = -w_ / 2 + 1.0
            while k_ < w_ / 2 - 0.5:
                q = Point(c.x + vx * k_, c.y + vz * k_)
                it = lib.pick(rnd.choice(["war_barricade", "war_barricade", "war_barrier", "barrel"]), rnd)
                if it:
                    sxml.append(lib.xml(it, q.x, gy_at(q, 0.02), q.y, lib.long_yaw(it, vx, vz) + rnd.uniform(-8, 8)))
                    stats["barricades"] = stats.get("barricades", 0) + 1
                k_ += rnd.uniform(1.6, 2.4)
        # camps in parks: tents, barrels, crates
        for pk in (G.get("parks") or [])[:int(6 * war) + 1]:
            if pk.is_empty or pk.area < 80:
                continue
            c = pk.representative_point()
            for cat in ["war_camp", "barrel", "barrel", "crate", "war_camp"][:int(2 + 3 * war)]:
                q = Point(c.x + rnd.uniform(-6, 6), c.y + rnd.uniform(-6, 6))
                it = lib.pick(cat, rnd)
                if it and pk.contains(q):
                    sxml.append(lib.xml(it, q.x, gy_at(q, 0.02), q.y, rnd.uniform(0, 360)))
                    stats["war_props"] = stats.get("war_props", 0) + 1

    if mini and O.get("props", True):
        # miniatures: tiny cars along the streets and trees at OSM tree spots (the library models scaled down)
        k_ = 1.0 / sc
        grid_, wide = {}, unary_union([r["g"].buffer(r["w"] / 2) for r in G["roads"] if r["cls"].startswith(("motorway", "trunk"))])
        for r in G["roads"]:
            if r["cls"] in ("service", "footway"):
                continue
            gl, s_ = r["g"], rnd.uniform(1, 4) * k_ * 4
            fast = r["cls"].startswith(("motorway", "trunk"))
            while s_ < gl.length - 1:
                p0, p1 = gl.interpolate(s_), gl.interpolate(min(gl.length, s_ + 0.2))
                dx, dz = p1.x - p0.x, p1.y - p0.y
                n_ = math.hypot(dx, dz) or 1
                side = rnd.choice([-1, 1])
                lane_ = rnd.randrange(max(1, int(r["lanes"])))
                off = ((lane_ + 0.5) * v2_ground.LANE_W * k_ - r["lanes"] * v2_ground.LANE_W * k_ / 2) if fast and r["oneway"] else \
                    max(r["w"] / 2 - 1.3 * k_, r["w"] * 0.25)
                side = 1 if fast and r["oneway"] else side
                q = Point(p0.x - dz / n_ * off * side, p0.y + dx / n_ * off * side)
                it = lib.pick(rnd.choices(["car", "car_big", "bus"], (94, 4, 2))[0], rnd)
                sz_ = it["size_m"] if it else [2, 4.5, 2]
                kw_ = k_ * min(1.0, (2.7 if max(sz_[:2]) > 6 else 2.1) / min(sz_[:2]))      # toy packs are wider than a lane
                hl_ = max(sz_[:2]) * kw_ / 2
                cell_ = (int(q.x // 3), int(q.y // 3))
                clear_ = all(math.hypot(q.x - x2, q.y - z2) > hl_ + h2 + 0.15 for i2 in (-1, 0, 1) for j2 in (-1, 0, 1)
                             for x2, z2, h2 in grid_.get((cell_[0] + i2, cell_[1] + j2), ()))
                # none under or in a bridge, none from a side street in the middle of the freeway
                if (it and rnd.random() < 0.5 and aoi.buffer(-1).contains(q) and clear_ and (deck_u is None or not deck_u.contains(q))
                        and (junc is None or not junc.contains(q)) and (fast or not wide.contains(q))):
                    grid_.setdefault(cell_, []).append((q.x, q.y, hl_))
                    turn = 180 if (side < 0) != left and not r["oneway"] else 0
                    sxml.append(lib.xml(it, q.x, gy_at(q, 0.0), q.y, lib.long_yaw(it, dx, dz) + turn, round(kw_, 4)))
                    stats["mini_cars"] = stats.get("mini_cars", 0) + 1
                s_ += rnd.uniform(9, 22) * k_
        for p in furn["tree"]:
            it = lib.pick("tree_fall" if season == "autumn" else "tree", rnd)
            if it and aoi.buffer(-1).contains(p) and not road.contains(p):
                sxml.append(lib.xml(it, p.x, gy_at(p, 0.0, True), p.y, rnd.uniform(0, 360), k_ * rnd.uniform(0.85, 1.15)))
                stats["mini_trees"] = stats.get("mini_trees", 0) + 1

    # ---------------------------------------------------------------- bridges and overpasses (OSM bridge=yes)
    # A deck that meets the street at both ends and clears what runs under it (traffic, rail, water), with parapets or
    # railings and pillars. Before this, bridge ways were simply missing: holes where streets crossed ang rail cut.
    from shapely.ops import substring
    bxml = []
    rail_u = unary_union(G.get("rails") or []) if G.get("rails") else None
    water_lvl = float(area.water_y(water)) if water is not None and not water.is_empty else 0.0
    carry = [b_ for b_ in G.get("bridges") or [] if b_["kind"] == "road"]
    for bi_, br in enumerate(G.get("bridges") or []):
        # a sidewalk mapped as its own way beside the road deck: the deck carries it (it had its own railings: double fences)
        if br["kind"] == "foot" and any(
                br["g"].intersection(b_["g"].buffer(b_["w"] / 2 + area.m(4.0))).length > 0.7 * br["g"].length for b_ in carry):
            continue
        ln = br["g"].intersection(aoi.buffer(-2))
        if ln.is_empty:
            continue
        if ln.geom_type != "LineString":
            ln = max(getattr(ln, "geoms", [ln]), key=lambda qb: qb.length)
            if ln.geom_type != "LineString":
                continue
        Lb = ln.length
        if Lb < area.m(3.0):
            continue
        wb = min(br["w"], 25.0)
        def end_y(a_, b_):                                  # the street surface just past the end
            dx, dz = a_.x - b_.x, a_.y - b_.y
            n_ = math.hypot(dx, dz) or 1.0
            qb = Point(a_.x + dx / n_ * 0.8, a_.y + dz / n_ * 0.8)
            v = v2_ground.ground_top(G, area, qb.x, qb.y)
            return v if v is not None else float(area.world_y(np.array([qb.x]), np.array([qb.y]), road=True)[0])
        top_ = lambda x, z: v2_ground.ground_top(G, area, x, z) or 0.0  # noqa: E731
        ssb, Pb, gnd, yd, gap = v2_ground.deck_profile(area, br, ln, G["roads"], G.get("rails") or [], water, top_, end_y)
        thick = 5 if sc < 2.5 else 2                        # deck, in voxels: half a metre is two metres in a 1:4 map
        if gap is not None and gap < area.m(2.3):
            stats["bridges_too_low"] = stats.get("bridges_too_low", 0) + 1
        stats["bridges"] = stats.get("bridges", 0) + 1
        surf = {"road": 74, "foot": 82, "rail": 93}[br["kind"]]
        edge = 92 if br["kind"] == "road" else 121
        cb = VOX
        # the deck is laid on the slope like the ground (it used to climb in 10 cm steps): short pieces where it bends
        bend = float(np.abs(np.diff(yd, 2)).max()) / 0.25 if len(yd) > 4 else 0.0
        seg_len = 14.0 if bend < 0.004 else 8.0 if bend < 0.012 else 5.0
        for sib, sab in enumerate(np.arange(0.0, Lb, seg_len)):
            sbb = min(Lb, sab + seg_len)
            sub = substring(ln, max(0.0, sab - cb), min(Lb, sbb + cb))
            if sub.length < cb:
                continue
            rect = sub.buffer(wb / 2, cap_style=2, join_style=2).minimum_rotated_rectangle
            Ob, ang, ex, ez, Wb, Db = bm.frame_from_rect(rect)
            nx, nz = int(math.ceil(Wb / cb)), int(math.ceil(Db / cb))
            nx, nz = min(256, nx + nx % 2), min(256, nz + nz % 2)
            ar = math.radians(ang)
            Ib, Jb = np.meshgrid((np.arange(nx) + 0.5) * cb, (np.arange(nz) + 0.5) * cb, indexing="ij")
            WX = Ob[0] + Ib * math.cos(ar) + Jb * math.sin(ar)
            WZ = Ob[1] - Ib * math.sin(ar) + Jb * math.cos(ar)
            pts = shapely.points(WX.ravel(), WZ.ravel())
            s_ = shapely.line_locate_point(ln, pts).reshape(nx, nz)
            d_ = shapely.distance(pts, sub).reshape(nx, nz)
            on = (d_ <= wb / 2) & (s_ >= sab - 1e-6) & (s_ <= sbb + 1e-6)
            if not on.any():
                continue
            ytop = np.interp(s_, ssb, yd)
            LX, LZ = Ib - nx * cb / 2, Jb - nz * cb / 2
            c_, *_r = np.linalg.lstsq(np.stack([np.ones(on.sum()), LX[on], LZ[on]], 1), ytop[on], rcond=None)
            cx_, cz_ = max(-0.3, min(0.3, float(c_[1]))), max(-0.3, min(0.3, float(c_[2])))
            flat_ = ytop - cx_ * LX - cz_ * LZ                 # height over the leaning plane, at the model's centre
            yb = float(flat_[on].min()) - 0.6
            kt = np.round((flat_ - yb) / cb).astype(int) - 1    # the deck voxel's TOP is the road surface
            rail_ = on & (d_ > wb / 2 - max(0.11, area.m(0.25))) & (s_ > 0.6) & (s_ < Lb - 0.6)
            # no wall across a lane: where the deck runs into a street or another deck, its edge stays open
            other = [o_["g"].buffer(o_["w"] / 2) for k_, o_ in enumerate(G["bridges"]) if k_ != bi_ and o_["g"].distance(sub) < o_["w"] / 2 + wb]
            low_ = (ytop - np.interp(s_, ssb, gnd)) < area.m(0.9) + 0.25
            for blk_, m_ in ((unary_union(other) if other else None, True), (road, low_)):
                if blk_ is not None and not blk_.is_empty and rail_.any():
                    rail_ = rail_ & ~(shapely.contains(blk_, pts).reshape(nx, nz) & m_)
            hp_, hr_ = max(2, round(area.m(0.8) / VOX)), max(2, round(area.m(1.0) / VOX))      # parapet and railing, in voxels
            depth = min(256, int(kt[on].max()) + hr_ + 1)
            arr = np.zeros((nx, nz, depth), np.uint8)
            kk = np.arange(depth)[None, None, :]
            Kb = kt[:, :, None]
            arr[(kk <= Kb) & (kk > Kb - thick) & on[:, :, None]] = 92
            arr[(kk == Kb) & on[:, :, None] & ~rail_[:, :, None]] = surf
            if br["kind"] == "road" and br.get("walk"):     # sidewalks either side of the lanes
                arr[(kk == Kb) & (on & ~rail_ & (d_ > wb / 2 - br["walk"]))[:, :, None]] = 82
            if br["kind"] == "road":
                arr[(kk > Kb) & (kk <= Kb + hp_) & rail_[:, :, None]] = edge
            else:                                          # an open railing: posts, a mid rail and a top rail
                post = np.mod(np.floor(s_ / cb).astype(int), 12)[:, :, None] < 1
                thin = rail_ & (d_ > wb / 2 - 0.13)
                arr[(kk > Kb) & (kk <= Kb + hr_) & thin[:, :, None] & (post | (kk == Kb + hr_) | ((kk == Kb + 5) & (hr_ > 6)))] = edge
            name = f"bridge_{bi_}_{sib}.vox"
            voxio.write_vox_array(out / "vox" / name, arr[:, ::-1, :].copy(), v2_ground.PAL)   # MV yd = local -z
            cx, cz = bm.rot_pt(Ob, ang, nx * cb / 2, nz * cb / 2)
            rz_ = math.atan(cx_)
            rx_ = math.atan(-cz_ * math.cos(rz_))
            bxml.append(f'<vox pos="{cx:.3f} {yb:.3f} {cz:.3f}" rot="{math.degrees(rx_):.3f} {ang:.2f} {math.degrees(rz_):.3f}" file="MOD/vox/{name}"/>')
            stats["voxels"] += int(arr.size)
            stats["shapes"] += 1
        # pillars every 12 m where the deck is well above the ground, never in ang traffic lane or on the rails
        for sb_ in np.arange(6.0, Lb - 3.0, 12.0):
            kb = int(np.argmin(np.abs(ssb - sb_)))
            pb = Pb[kb]
            hgt = yd[kb] - 0.6 - gnd[kb]
            if hgt < 1.5 or road.contains(pb) or (rail_u is not None and rail_u.distance(pb) < area.m(2.0)):
                continue
            nh = int(hgt / cb)
            for k_, h_ in enumerate(range(0, nh, 250)):
                pil = np.full((6, 6, min(250, nh - h_)), 92, np.uint8)
                pname = f"pillar_{bi_}_{kb}_{k_}.vox"
                voxio.write_vox_array(out / "vox" / pname, pil, v2_ground.PAL)
                bxml.append(f'<vox pos="{pb.x:.2f} {gnd[kb] + h_ * cb:.2f} {pb.y:.2f}" file="MOD/vox/{pname}"/>')
    if bxml:
        groups.append(("bridges", bxml))

    # the edge of a 1:1 map: a board fence round the land (streets used to run out into bare sky)
    if not mini and O.get("edge_fence", True):
        ring_ = play.buffer(-0.7).exterior
        fxml, Lf = [], 6.0
        bt_ = STRtree(bpolys) if bpolys else None
        for v_, rgb_ in enumerate(((92, 104, 88), (120, 98, 72), (104, 110, 116))):
            arr = np.zeros((62, 2, 36), np.uint8)
            arr[:, 1, :34] = 57
            arr[::20, 0, :36] = 58
            arr[:, 0, 12:14] = arr[:, 0, 30:32] = 58
            arr[:, 1, 34] = 58
            arr[19::20, 1, :34] = 59
            voxio.write_vox_array(out / "vox" / f"hoard_{v_}.vox", arr, {57: rgb_, 58: (96, 76, 54), 59: tuple(int(0.8 * c_) for c_ in rgb_)})
        for k_ in range(int(ring_.length / Lf)):
            p0_, p1_ = ring_.interpolate(k_ * Lf), ring_.interpolate((k_ + 1) * Lf)
            mid = Point((p0_.x + p1_.x) / 2, (p0_.y + p1_.y) / 2)
            if any(a_ <= (mid.y if s_ < 2 else mid.x) <= b_ and abs((mid.x if s_ < 2 else mid.y) - aoi.bounds[(0, 2, 1, 3)[s_]]) < 3.0 for s_, a_, b_ in G["stats"].get("sea_sides", [])):
                continue                                   # the sea goes on there: a fence on a beach looked daft
            if (water is not None and water.distance(mid) < 1.0) or (bt_ is not None and any(bpolys[int(q_)].distance(mid) < 1.0 for q_ in bt_.query(mid.buffer(4.0)))):
                continue
            ys_ = [v2_ground.ground_top(G, area, p_.x, p_.y) for p_ in (p0_, mid, p1_)]
            if any(v_ is None for v_ in ys_) or max(ys_) - min(ys_) > 3.0:
                continue
            dx, dz = p1_.x - p0_.x, p1_.y - p0_.y
            fxml.append(f'<vox pos="{mid.x:.2f} {min(ys_[1], (ys_[0] + ys_[2]) / 2) - 0.9:.2f} {mid.y:.2f}" rot="0 {math.degrees(math.atan2(-dz, dx)):.1f} '
                        f'{math.degrees(math.atan2(ys_[2] - ys_[0], Lf)):.2f}" file="MOD/vox/hoard_{(k_ // 9) % 3}.vox"/>')
        if fxml:
            groups.append(("edge", fxml))
            stats["edge_panels"] = len(fxml)

    # behind the fence: the real neighbourhood as coarse scenery, as far as the data goes
    if not mini and O.get("backdrop", True) and aoi.area >= (2 * half) ** 2 - 1:
        R_ = backdrop.reach(area, half)
        if R_ >= half + 12:
            wide = [geojson_shape(area, f_["g"]) for f_ in area.water_features()]
            wide = unary_union([w_.buffer(0) for w_ in wide if w_ is not None and w_.geom_type in ("Polygon", "MultiPolygon")] or [Polygon()])
            wide = None if wide.is_empty else wide

            def tags_of(p_):
                for i_ in (osm_tree.query(p_) if osm_tree is not None else ()):
                    if osm_b[i_][0].contains(p_):
                        return osm_b[i_][1]
                return {}
            pal_ = {**v2_ground.sorted_pal(v2_ground.season_pal(season)), backdrop.SEA: (38, 54, 64)}
            wet_y = float(area.water_y(water)) if water is not None and not water.is_empty else 0.0
            bx_ = backdrop.ground(area, half, R_, G, wide, wet_y, pal_, out / "vox", stats)
            bx_ += backdrop.buildings(area, aoi, R_, blds, tags_of, wide, place, O, out / "vox", stats,
                                        *((150, 6_000_000) if cfg.get("target") == "lite" else ()))
            # and behind that the hills and mountains one really sees there (gen/horizon.py); in rain and fog nobody sees them
            if O.get("skyline", True) and area.scale <= 1 and O.get("weather", "rain") not in ("rain", "fog") and not war:
                import horizon
                up_ = sun_at(area.lat0, float(O.get("hour", 15.5)), season)
                share_ = sum(p_.area for p_ in bpolys) / max(1.0, aoi.area)
                hx_ = horizon.build(area, area.d, half, R_, [it[6] for it in items], share_, wide, season, up_, out / "vox", stats,
                                    power=5.0 if O.get("weather") == "sunny" else 1.5)
                if hx_:
                    groups.append(("skyline", hx_))

    # spawns on sidewalks
    # start on a pavement near the middle, looking down the longest open view; the other players stand around the first
    things_ = yards.standing(sxml, gy_at) if not mini else []                      # nobody starts inside a market stall
    things_ = STRtree(things_) if things_ else None
    clear = lambda p, r: things_ is None or not any(things_.geometries[int(i_)].distance(p) < r for i_ in things_.query(p.buffer(r)))    # noqa: E731
    dry = lambda p: not road.contains(p) and (water is None or not water.contains(p)) and ok_spot(p, 1.0) and clear(p, 2.3)      # noqa: E731
    reach = min(half * 0.6, rings[0][1] * 0.9)

    def view(p):
        best = (0.0, 0.0)
        for a_ in range(0, 360, 15):
            ux, uz = -math.sin(math.radians(a_)), -math.cos(math.radians(a_))          # yaw 0 looks along -z
            ray = LineString([(p.x, p.y), (p.x + ux * 160, p.y + uz * 160)])
            hit_ = [bpolys[int(i)].distance(p) for i in btree.query(ray) if bpolys[int(i)].intersects(ray)] if btree is not None else []
            on = ray.intersection(road).length / 160                                  # along a street, not over back yards
            best = max(best, (min([160.0] + hit_) * (0.35 + on), float(a_)))
        return best
    spawn, spawn_yaw = [], 0.0
    if cfg.get("spawn"):
        x_, z_, spawn_yaw = (float(v_) for v_ in cfg["spawn"])
        spawn = [Point(x_, z_)]
    else:
        cand = []
        for _ in range(1500):
            p = Point(rnd.uniform(-reach, reach), rnd.uniform(-reach, reach))
            if dry(p) and road.distance(p) < 3.0:
                cand.append((view(p), p))
                if len(cand) >= 40:
                    break
        if cand:
            (_v, spawn_yaw), p = max(cand, key=lambda q_: q_[0])
            spawn = [p]
    if spawn:
        for rad in (25.0, 45.0, 90.0, half):
            for _ in range(400):
                if len(spawn) >= 16:
                    break
                p = Point(spawn[0].x + rnd.uniform(-rad, rad), spawn[0].y + rnd.uniform(-rad, rad))
                if dry(p) and min(p.distance(q_) for q_ in spawn) > 2.0:
                    spawn.append(p)
    if not spawn:                                       # water-only or tiny shapes: any dry spot, else the centre
        for _ in range(3000):
            p = Point(rnd.uniform(-half + 2, half - 2), rnd.uniform(-half + 2, half - 2))
            if play.contains(p) and (water is None or not water.contains(p)):
                spawn.append(p)
                break
        if not spawn:
            spawn.append((play if not play.is_empty else aoi).representative_point())
    while len(spawn) < 2:
        spawn.append(spawn[0])
    sxml, stats["trees_off_walls"] = crowns.off_walls(sxml, bpolys, 7)        # one leaf on a wall would hold the house up
    env = ENV.get(O.get("weather", "rain")) or cfg.get("env", '<environment template="rain" fogColor="0.72 0.74 0.76" fogParams="60 420 0.9 4" sunBrightness="2.5" '
                         f'ambient="1.1" exposure="{EXPOSURE}" brightness="1.05" puddleamount="0.5" puddlesize="0.6" wetness="0.6"/>')
    # furniture: what the planner reckoned with for these floors, best pieces first
    room_m2 = sum(q_[5] * q_[6] for q_ in stats.get("room_list", []))
    stats["furniture_made"] = stats["furniture"]
    keep_ = int(room_m2 * detail.FURN_PER_M2)
    # a light map (small houses, no towers) has room for more: up to 60% more pieces while the whole map stays under 85% of its objects
    n_obj = sum(len(re.findall(r"<(?:vox|instance|voxbox) |(?:^|[ \"])V ", x_)) for _n, gx in groups for x_ in gx) - stats["furniture_made"]
    n_max = 1000 * detail.LIMITS["targets"].get(cfg.get("target") or "mid", detail.LIMITS["targets"]["mid"])["furnish_k"]
    keep_ += int(max(0, min(0.6 * keep_, 0.85 * n_max - n_obj - keep_)))
    stats["objects_but_furniture"], stats["furniture_budget"] = n_obj, keep_
    groups, stats["furniture"] = bm.thin_furniture(groups, min(int(cfg["prof"].get("furniture_kept", 10 ** 9)), keep_))
    # lights: rooms on the street first, then up (they went out in build order: one house fully lit, the next one dark)
    # a script lets only the nearest 40 shine (life.lua), so what counts is one small object a lamp (16 KB). Every room gets one before any gets
    # a second: with one limit for all, two rooms in three had no lamp at all in Seattle and were black by day (pictures of 2026-12-24)
    lite_ = cfg.get("target") == "lite"
    more_l = int(cfg["prof"].get("lights_kept", 400) * (0.4 if lite_ else 0.9))
    lamps_, seen_l = [], set()
    for gi_, (gname, gx) in enumerate(groups):
        if gname.startswith("b"):
            for li_, line in enumerate(gx):
                if "MOD/vox/lamp_" in line:
                    m_ = re.search(r'pos="([-\d.]+) ([-\d.]+) ([-\d.]+)"', line)
                    x_, y_, z_ = (float(v_) for v_ in m_.groups())
                    room_ = re.search(r'tdl=(\d+)', line)[1]
                    lamps_.append((room_ in seen_l, max(0.0, y_ - float(area.world_y(np.array([x_]), np.array([z_]), road=True)[0]) - 5.0) * 12 + math.hypot(x_, z_), gi_, li_))
                    seen_l.add(room_)
    lamps_.sort()
    keep_l = min(len(seen_l), 2600 if lite_ else 4000)
    drop_ = {}
    for _r, _q, gi_, li_ in lamps_[keep_l:len(seen_l)] + lamps_[len(seen_l) + more_l:]:
        drop_.setdefault(gi_, set()).add(li_)
    for gi_, ls_ in drop_.items():
        groups[gi_] = (groups[gi_][0], [ln_ for li_, ln_ in enumerate(groups[gi_][1]) if li_ not in ls_])
    stats["lights"] = len(lamps_) - sum(map(len, drop_.values()))
    life.models(out)
    if not mini:
        kept_ = {int(m_) for _n, gx in groups for ln_ in gx for m_ in re.findall(r'<light tags="tdl=(\d+)', ln_)}
        stats["switches"], stats["lights_off"] = life.write(out, stats.get("switches", []), kept_, stats.get("room_list", []), O.get("weather") == "night")
        stats["fuse_boxes"] = len(stats.get("fuse_boxes", []))
        stats["to_use"] = {k_: sum(ln_.count(k_ + " ") + ln_.count(k_ + '"') for _n, gx in groups for ln_ in gx) for k_ in ("tdtill", "tdsoda", "tdmusic")}
    hmax = max(roof_top, max([it[6] * kh for it in items] + [8.0]))
    sv = detail.shadow_volume(half, hmax, cfg.get("target", "mid"))               # graphics memory grows with this box (141 B per m3)
    stats["light_box"] = [round(v_) for v_ in sv] + [round(hmax)]                 # and the height it would need
    env = env_mood(env, war, season, area.lat0 if O.get("real_sun", True) else None, float(O.get("hour", 15.5)))
    if stats.get("skyline_deg"):                                                 # the mountains carry their own haze
        env = env.replace('fogParams="90 700 0.6 2"', 'fogParams="90 900 0.35 2"')
    L = [f'<scene version="2.2.0" shadowVolume="{sv[0]:.0f} {sv[1]:.0f} {sv[2]:.0f}">', "\t" + env]
    L.append(f'\t<spawnpoint pos="{spawn[0].x:.1f} {gy_at(spawn[0], 1.0):.1f} {spawn[0].y:.1f}" rot="0 {spawn_yaw:.0f} 0"/>')
    L.append(spawnmenu.LINE)
    L.append('\t<script file="MOD/script/info.lua"/>')
    L.append('\t<script file="MOD/script/net.lua"/>')
    L.append('\t<script file="MOD/script/homes.lua"/>')
    if not mini:
        L.append('\t<script file="MOD/script/life.lua"/>')
        if isinstance(stats.get("street"), dict) and stats["street"].get("flocks"):
            life.birds(out)
            L.append('\t<script file="MOD/script/birds.lua"/>')
        if O.get("sounds", True) and sc == 1:           # what the place sounds like, steam over roofs and manholes
            wet_ = [(q, bool(G["stats"].get("sea_sides")) and q.area > 4000) for q in (water if isinstance(water, (list, tuple)) else [water]) if q is not None and not q.is_empty]
            shore_ = []
            for q, sea_ in wet_:
                ln_ = q.boundary.intersection(play)
                for h_ in (ln_.geoms if hasattr(ln_, "geoms") else [ln_]):
                    if h_.geom_type == "LineString":
                        shore_ += [(p_.x, gy_at(p_, 0.0), p_.y, sea_) for p_ in (h_.interpolate(s_) for s_ in np.arange(0, h_.length + 1, 12.0))]
            built_ = sum(it[1].intersection(play).area * it[6] / 3.4 for it in items) / max(1.0, play.area)
            stats["sounds"] = mood.write(out, [ln_ for _n, gx in groups for ln_ in gx] + sxml, shore_, street.MANHOLES,
                                         lambda x_, z_: gy_at(Point(x_, z_), 0.0), (spawn[0].x, spawn[0].y), O.get("weather") or "sunny", season, min(1.0, 0.6 * math.sqrt(built_)))
            L.append('\t<script file="MOD/script/mood.lua"/>')
    stats["reach_m"] = solid_to
    stats["spawn"] = [round(spawn[0].x, 1), round(spawn[0].y, 1), spawn_yaw]
    L.append('\t<group name="ground">')
    for name, cx, y, cz, tile_sc, *tl in G["tiles"]:     # tile_sc, not sc: sc is the scale of the map, read again below
        s = f' scale="{tile_sc:g}"' if tile_sc != 1.0 else ""   # scale multiplies the 10 cm voxel (stock levels: 0.4, 0.5)
        r = f' rot="{tl[0]:.4f} 0 {tl[1]:.4f}"' if tl and (tl[0] or tl[1]) else ""      # ground tiles lie on the slope
        L.append(f'\t\t<vox pos="{cx:.3f} {y:.3f} {cz:.3f}"{r} file="MOD/vox/{name}"{s}/>')
    L += ["\t\t" + w for w in G["boxes"]]               # dirt and rock under it
    L += ["\t\t" + w for w in G["water_xml"]]
    L.append('\t</group>')
    for name, xml in groups:
        L.append(f'\t<group name="{name}">')
        L += ["\t\t" + x for x in xml]
        L.append('\t</group>')
    L.append('\t<group name="street">')
    L += ["\t\t" + x for x in sxml]
    L.append('\t</group>')
    L.append('\t<group name="multiplayer">')
    for i, p in enumerate(spawn[1:]):
        tags = "playerspawn" if i < 10 else f"teamspawn={1 + (i % 2)}"
        L.append(f'\t\t<location tags="{tags}" pos="{p.x:.1f} {gy_at(p, 0.5):.1f} {p.y:.1f}" rot="0 {spawn_yaw:.0f} 0"/>')
    L.append('\t</group>')
    edge = play.buffer(-1.5, join_style=2).simplify(0.5)    # inside the ground: no void strip at the edge
    if edge.is_empty or edge.geom_type != "Polygon":
        edge = play.buffer(0, join_style=2).simplify(0.5)
    L.append('\t<boundary>')
    ring_ = list(edge.exterior.coords)[:-1]
    L += [f'\t\t<vertex pos="{x:.1f} {z:.1f}"/>' for x, z in (ring_ if voxio.ring_area(ring_) > 0 else ring_[::-1])]
    L.append('\t</boundary>')
    L.append('</scene>')
    stats["library_items"] = lib.copy_used(out / "vox")
    # everything above thinks in bottom centres; the game hangs our models by their middle
    text_ = "\n".join(L) + "\n"
    if sc == 1 and not mini:
        text_, (stats["empty_cut"], more_) = voxio.tighten(out, text_)
        stats["shapes"] += more_
    text_ = voxio.hang(out, text_)
    if O.get("patterns", True):
        text_, stats["patterns"] = pattern.apply(out, text_)
    walls_ = stats.pop("walls", [0, 0.0, 0.0])
    stats["boxes"] = dict(voxio.boxes(out, text_, bm.CAT), walls=walls_)                                  # read from the finished map
    room_ = detail.room_gb(cfg.get("target", "mid"))
    over_ = voxio.weigh(stats["boxes"], sv)["vram_gb"] + 0.01 - room_
    if over_ > 0:                                                                # too heavy for the chosen card: the light box gives way first
        slim_ = detail.slimmer_box(sv, over_ + 0.02)
        text_ = text_.replace(f'shadowVolume="{sv[0]:.0f} {sv[1]:.0f} {sv[2]:.0f}"', f'shadowVolume="{slim_[0]:.0f} {slim_[1]:.0f} {slim_[2]:.0f}"', 1)
        sv, stats["light_box"] = slim_, [round(v_) for v_ in slim_] + [round(hmax)]
        over_ = voxio.weigh(stats["boxes"], sv)["vram_gb"] + 0.01 - room_        # then the small things on the highest, farthest floors
    text_, stats["furniture_too_heavy"] = bm.lighten(text_, math.ceil(over_ / 16.3e-6) if over_ > 0 else 0)
    if stats["furniture_too_heavy"]:
        stats["furniture"] -= stats["furniture_too_heavy"]
        stats["boxes"] = dict(voxio.boxes(out, text_, bm.CAT), walls=walls_)
    text_, stats["homes"], loose_ = voxio.housed(text_)                                                    # quick to load, and still falls
    (out / "script" / "homes.lua").write_text((Path(__file__).parent / "homes.lua").read_text(encoding="utf-8"), encoding="utf-8")
    stats["weight"] = voxio.weigh(stats["boxes"], sv, loose_)
    (out / "main.xml").write_text(text_, encoding="utf-8")
    (out / "script" / "bldg.lua").write_text((Path(__file__).parent / "bldg.lua").read_text(encoding="utf-8"), encoding="utf-8")
    credit = map_credit(cfg)
    lua = (Path(__file__).parent / "info.lua").read_text(encoding="utf-8")
    big_ = stats["weight"]["pieces"] >= 3000                                     # the game draws in blocks of 4096: see info.lua
    lua = lua.replace("@FROM@", f"{half - 5:.0f}" if big_ else "0").replace(
        "@HIGH@", f"{max(0.0, float(np.nan_to_num(gy_at(Point(-half + 2, -half + 2), 1.0)))) + half * 0.43:.0f}")
    for key_, val_ in (("@TITLE@", cfg.get("map_name") or cfg["title"]), ("@PLACE@", cfg.get("place") or ""), ("@CREDIT@", credit)):
        lua = lua.replace(key_, json.dumps(val_, ensure_ascii=True) if val_.isascii() else '"' + re.sub(r'[\\"\n]', " ", val_) + '"')
    (out / "script" / "info.lua").write_text(lua, encoding="utf-8")
    net_s, net_y = G["net"]                             # catches whoever falls under the rock
    lua = (Path(__file__).parent / "net.lua").read_text(encoding="utf-8")
    for key_, val_ in (("@X0@", f"{-half:g}"), ("@STEP@", f"{net_s:g}"), ("@N@", str(net_y.shape[0])),
                       ("@START@", f"{spawn[0].x:.1f}, {gy_at(spawn[0], 0.5):.1f}, {spawn[0].y:.1f}"),
                       ("@LOW@", ", ".join(f"{v:g}" for v in net_y.ravel()))):
        lua = lua.replace(key_, val_)
    (out / "script" / "net.lua").write_text(lua, encoding="utf-8")
    (out / "info.txt").write_text(f"name = {cfg['title']}" + chr(10) + f"author = {cfg.get('author') or 'Unknown'}" + chr(10)
                                  + f"description = {cfg['description']} {credit}" + chr(10) + "tags = Map" + chr(10)
                                  + "version = 2" + chr(10), encoding="utf-8")
    (out / "CREDITS.txt").write_text(sources.full(cfg["data_dir"], float(cfg.get("lat") or 0), float(cfg.get("lon") or 0), cfg["title"],
                                                  (cfg.get("opts") or {}).get("skyline", True)), encoding="utf-8")
    stats.update(G["stats"])
    stats["buildings"] = len(groups)
    stats["xml_kb"] = round((out / "main.xml").stat().st_size / 1024)
    stats["vox_mb"] = round(sum(f.stat().st_size for f in (out / "vox").glob("*.vox")) / 1e6, 1)
    stats["hills"] = {"mode": hills, "factor": round(hills_factor, 3)}
    stats["seconds"] = round(time.time() - t0)
    stats["peak_gb"] = peak_gb()
    # the walls as they stand, for the automatic check (tools/regress.py: nothing of the street may stick into a house)
    foot_ = [q_[1:] for q_ in stats.pop("blocks_at", [])] if sc == 1 else []
    (out.parent / f"{out.name}.footprints.json").write_text(json.dumps(foot_))
    (out.parent / f"{out.name}.stats.json").write_text(json.dumps(stats, indent=1))
    print(json.dumps(stats))


if __name__ == "__main__":
    main(sys.argv[1])
