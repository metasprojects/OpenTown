"""Map size vs detail: as big as the engine allows, and the bigger the map, the less detail.

A map is built in square rings around its centre. Each ring has a detail tier; the inner rings get the most detail.
The planner picks ring sizes so the whole map fits a target PC's memory, from the real buildings of the place
(Overture footprints and heights), so a farm valley can go much bigger than a downtown.

Cost constants live in engine_limits.json next to this file and are recalibrated from PC benchmarks.
"""
from __future__ import annotations

import functools
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIMITS = json.loads((HERE / "engine_limits.json").read_text(encoding="utf-8"))

# innermost first: what the player gets in each ring, and how fine the ground is there
TIERS = [
    {"id": "full", "label": "Full interiors", "short": "full", "ground_cell": 0.1, "weight": 1.0,
     "what": "furnished, lit floors; real windows and doors"},
    {"id": "light", "label": "Light interiors", "short": "light", "ground_cell": 0.1, "weight": 0.6,
     "what": "ground floors furnished, a few rooms upstairs"},
    {"id": "shell", "label": "Shells", "short": "shells", "ground_cell": 0.2, "weight": 0.3,
     "what": "hollow buildings, painted windows, 20 cm ground"},
    {"id": "block", "label": "Thin shells", "short": "thin", "ground_cell": 0.2, "weight": 0.15,
     "what": "one-voxel walls, painted windows, 20 cm ground"},
    {"id": "far", "label": "Far blocks", "short": "far", "ground_cell": 0.25, "weight": 0.05,
     "what": "50 cm block buildings on 25 cm ground (walkable steps), for the horizon"},
    {"id": "mini", "label": "Miniature blocks", "short": "mini", "ground_cell": 0.1, "weight": 0.2,
     "what": "scale model: painted windows and roofs, no interiors"},
]
SCALES = [1, 2, 4, 8, 16, 32]


def tiers_for(scale):
    """Tiers offered at a scale: everything at 1:1; below it the player can't fit inside, so models and far blocks."""
    return ["full", "light", "shell", "block", "far"] if scale <= 1 else ["mini", "far"]
TIER_IDS = [t["id"] for t in TIERS]
GROUND_CELL = {t["id"]: t["ground_cell"] for t in TIERS}
WEIGHT = {t["id"]: t["weight"] for t in TIERS}
TIER_PROF = {   # overrides on top of the profile (build_map.PROFILES + the user's custom values)
    "full": {},
    "light": {"interior_floors": 1, "interior_sparse": 2, "tower_slab_every": 6, "shell_lights": 0.10},
    "shell": {"interior_floors": 0, "interior_sparse": 0, "slab_floors": 1, "kit_windows": False, "doors": False,
              "shell_lights": 0.0},
    "block": {"interior_floors": 0, "interior_sparse": 0, "slab_floors": 1, "kit_windows": False, "doors": False,
              "shell_lights": 0.0, "wall_vox": 1},
    "far": {"far": True},
    "mini": {"mini": True},
}
DEFAULT_PROF = {"interior_floors": 4, "interior_sparse": 8, "slab_floors": None, "tower_slab_every": 4, "wall_vox": 2}


BOX_MAX = (408.0, 100.0)                               # the game cuts the box at 2048 cells of 20 cm (its own log, 2026-12-24)
BOX_GB = {"lite": 0.7, "mid": 1.3, "high": 2.4}        # graphics memory this box may take on such a card


def shadow_volume(half, hmax, target="mid"):
    """The scene's shadowVolume (x, y, z) in game metres: the map plus a margin, up to the tallest roof. The box stands on
    the ground and is centred on the map; above and beyond it the sun shines without shadows (bench/shadow_map.py, seen in
    the game 2026-12-24). It was the largest single thing on the card: 408 x 100 x 408 m took 2.3 GB, and the map that had
    it ran out of memory. So its height ends where the memory for it does."""
    # 141 bytes a cubic metre: 700 x 71 x 700 m took 4.9 GB of an 8 GB card. The big city maps on the Workshop light the
    # middle 400 x 50-80 x 400 m of a 480-570 m map, so this stops there too.
    w = min(2 * half + max(4.0, min(20.0, half * 0.06)), BOX_MAX[0])
    most = BOX_GB.get(target, BOX_GB["mid"]) * 1e9 / (LIMITS["shadow_bytes_per_m3"] * w * w)
    return (w, min(BOX_MAX[1], most, hmax + max(4.0, min(30.0, hmax * 0.25))), w)


def room_gb(target):
    """What a map may take of such a graphics card: Windows and the desktop hold about 1 GB of it, a tenth stays free."""
    return 0.9 * (LIMITS["targets"][target]["vram_gb"] - 1.0)


def slimmer_box(box, over_gb):
    """The light box for a map that is over_gb too heavy: narrower, down to 70% of its width. Beyond it the sun shines
    without shadows, and out there stand the simple houses."""
    w, h, _d = box
    gb = LIMITS["shadow_bytes_per_m3"] * 1e-9 * w * w * h
    w_ = max(0.7 * w, w * math.sqrt(max(0.0, gb - over_gb) / gb))
    return (math.floor(w_), h, math.floor(w_))


def ground_voxels(half, rings):
    """Surface voxels of the ground: about one voxel per cell (plus slope columns), cell size set by each ring."""
    tot, prev = 0.0, 0.0
    frac = max(0.02, min(1.0, SHAPE["frac"]))
    for tid, to in rings:
        e = min(half, to)
        if e <= prev:
            continue
        cell = GROUND_CELL[tid]
        strip = {0.2: 0.1, 0.5: 0.25}.get(round(cell, 2))     # roads there are drawn finer (about 30% of the ground)
        k = 1.0 + (0.3 * ((cell / strip) ** 2 - 1) if strip else 0.0)
        tot += ((2 * e) ** 2 - (2 * prev) ** 2) * LIMITS["ground"]["box_per_m2"] * (0.1 / cell) ** 2 * k
        prev = e
    return tot * frac


def rings_of(cfg):
    """[(tier, outer edge m)] from cfg["rings"]; no rings = one full-detail ring (the old behaviour)."""
    half = float(cfg["half"])
    r = [(tid, float(to)) for tid, to in (cfg.get("rings") or []) if tid in TIER_PROF]
    if not r:
        return [("full", half + 1)]
    r.sort(key=lambda x: TIER_IDS.index(x[0]))
    r[-1] = (r[-1][0], max(r[-1][1], half + 1))      # the last ring always reaches the edge
    return r


SOLID_M2 = {"lite": 200000.0, "mid": 340000.0, "high": 640000.0}      # square metres of solid ground a map may have


@functools.lru_cache(maxsize=32)
def _shape_reach(data_dir, half, pts, most, least):
    from shapely.geometry import box
    from v2_common import Area, aoi_of
    try:
        g = aoi_of(Area(data_dir, half), {"aoi_lonlat": json.loads(pts)})
    except Exception:  # noqa: BLE001
        return least
    r = half
    while r > least and g.intersection(box(-r, -r, r, r)).area > most:
        r = max(least, r - 4.0)
    return r


def reach_of(cfg):
    """How far from the middle (game metres) a player gets. The game gives a body to 10 cm voxels only, so up to here all
    ground, walls and things are drawn in those; further out everything is scenery behind the border of the map."""
    half = float(cfg["half"])
    if cfg.get("scale", 1) > 1:                                      # a scale model: 10 cm all over but for the far blocks
        return half
    most = SOLID_M2.get(cfg.get("target", "mid"), SOLID_M2["mid"])
    top = math.floor(math.sqrt(most) / 2 / 4) * 4.0
    if cfg.get("aoi_lonlat") and cfg.get("data_dir") and top < half:                   # a drawn shape: only its own ground counts
        top = _shape_reach(str(cfg["data_dir"]), half, json.dumps(cfg["aoi_lonlat"]), most, top)
    seen = 0.0                                                       # the ring of far blocks is the view behind the border
    for tid, to in rings_of(cfg):
        if tid == "far":
            top = min(top, max(seen, 60.0))
            break
        seen = to
    return min(half, top)


def refit(cfg):
    """The rings to build with. When the asked ones are too heavy for the target PC (load over 100%), the planner's own
    rings for this place are used instead, unless the config says "allow_heavy". Returns (rings, load asked, load built)."""
    asked = rings_of(cfg)
    o = cfg.get("opts") or {}
    s = cfg.get("scale", 1)
    try:
        SHAPE["frac"] = shape_frac(cfg["data_dir"], cfg["half"] * s, cfg.get("aoi_lonlat"))
        RELIEF["m"] = terrain_relief(cfg["data_dir"], cfg["half"] * s, o.get("hills", "gentle") if cfg.get("vexag", 1) <= 1 else "real", scale=s)
        bs = buildings_of(cfg["data_dir"], cfg["half"] * s, cfg.get("aoi_lonlat"))
        kw = dict(target=cfg.get("target", "mid"), height_cap=float(o.get("height_cap", 0) or 0), scale=s, vexag=cfg.get("vexag", 1.0))
        p = evaluate(bs, cfg["half"], asked, **kw)
        if p["load_pct"] <= 100 or cfg.get("allow_heavy"):
            return asked, p["load_pct"], p["load_pct"]
        q = plan(bs, cfg["half"], **kw)
        if q["load_pct"] >= p["load_pct"]:
            return asked, p["load_pct"], p["load_pct"]
        return rings_of(dict(cfg, rings=q["rings"])), p["load_pct"], q["load_pct"]
    except (OSError, ValueError, KeyError):                       # no building data yet: build what was asked
        return asked, None, None


def tier_at(rings, d):
    for tid, to in rings:
        if d <= to:
            return tid
    return rings[-1][0]


# ------------------------------------------------------------------ cost model (calibrated from builds + PC tests)
VOX = 0.1


FURN_PER_M2 = 0.14                # pieces of furniture kept per m2 of furnished floor, over the whole map


def _floors(H):
    if H < 5.5:
        return 1
    return 1 + max(0, int(round((H / VOX - 42 - 9) / 34)))


def building_cost(foot_m2, perim_m, H, tier, prof=None):
    """Rough voxels and objects (shapes + windows + furniture + lights) of one building at a tier, in GAME metres.
    Matches build_map.build_unit (voxel count checked: 246M estimated vs 249.5M built for Seattle 680 m)."""
    p = dict(prof or DEFAULT_PROF, **TIER_PROF[tier])
    if p.get("far") or p.get("mini"):                  # far.py: facades, roofs and roof gear, cut into tight boxes
        c = float(p.get("cell") or (0.5 if p.get("far") else 0.1))
        vox = 2.4 * (perim_m / c) * (H / c) + 6.9 * foot_m2 / (c * c)     # fitted to 192 built Seattle buildings
        return vox, 1.6 + 0.21 * vox / 1e4 + 1.6 * perim_m / (100 * c)
    nf = _floors(H)
    T = min(2, int(p.get("wall_vox", 2)))
    walls = (perim_m / VOX) * (H / VOX) * T
    foot_v = foot_m2 / (VOX * VOX)
    every = max(1, int(p.get("tower_slab_every", 4)))
    sparse = int(p.get("interior_sparse", 0))
    top_slab = nf if p.get("slab_floors") is None else max(1, int(p["slab_floors"]))
    slabs = sum(1 for f in range(min(nf, top_slab)) if f < sparse or f % every == 0)
    full_f = min(nf, int(p.get("interior_floors", 0)))
    side = math.sqrt(max(foot_m2, 1.0))
    rooms_f = min(nf, max(sparse, full_f))                            # floors with rooms: ceilings and dividing walls
    parts = rooms_f * (3.1 * side / VOX) * 34
    vox = walls + foot_v * (slabs + 2 + rooms_f) + parts
    shapes = (perim_m / 20 + 1) * nf + 2                              # wall chunks per floor + roof/slab chunks
    if p.get("kit_windows", True):
        shapes += perim_m / 8.0 * nf
    shapes += rooms_f * foot_m2 * (FURN_PER_M2 + 0.03)               # furniture, dividing walls and ceilings
    return vox, shapes


_RCACHE = {}


SHAPE = {"frac": 1.0}          # share of the square a drawn shape covers (ground is only built inside it); set by callers
RELIEF = {"m": 0.0}          # terrain relief (real m) of the map being planned; set by plan()/evaluate() callers


def _rows(buildings, prof, height_cap, scale=1, vexag=1.0):
    """Buildings in REAL metres [(d, foot, perim, H[, weight])] -> numpy cost table in game metres (divided by the
    scale; heights exaggerated). Cached per building list, so dragging a slider only redoes the cheap part."""
    key = (hash(tuple(tuple(b) for b in buildings)), len(buildings), scale, vexag, SHAPE["frac"], height_cap, RELIEF["m"], json.dumps(prof, sort_keys=True) if prof else "")
    if key in _RCACHE:
        return _RCACHE[key]
    import numpy as np
    s = float(scale)
    ids = tiers_for(scale)
    n = len(buildings)
    d = np.zeros(n); w = np.ones(n); hh = np.zeros(n); pin = np.zeros(n, dtype=bool)
    cv = {tid: np.zeros(n) for tid in ids}
    cs = {tid: np.zeros(n) for tid in ids}
    for i, b in enumerate(buildings):
        dd, a, pm, H = b[:4]
        if height_cap:
            H = min(H, height_cap)
        dd, a, pm, H = dd / s, a / (s * s), pm / s, H * vexag / s
        d[i], hh[i] = dd, H
        if len(b) > 4:
            w[i] = b[4]
        if len(b) > 5 and b[5] and s == 1:            # pinned: always built at full detail
            pin[i] = True
        for tid in ids:
            cv[tid][i], cs[tid][i] = building_cost(a, pm, H, tid, prof)
    R = {"d": d, "w": w, "h": hh, "v": cv, "s": cs, "ids": ids, "relief": RELIEF["m"] * vexag / s, "pin": pin, "scale": s}
    if len(_RCACHE) > 64:
        _RCACHE.clear()
    _RCACHE[key] = R
    return R


def _summary(R, half, rings, target):
    """Totals under rings [(tier, edge)]; half and edges in game metres."""
    import numpy as np
    T = LIMITS["targets"][target]
    edges = np.array([e for _, e in rings], dtype=float)
    k = np.minimum(np.searchsorted(edges, R["d"], side="left"), len(rings) - 1)
    v, s = ground_voxels(half, rings), 0.0
    v_ground, v_full = v, 0.0
    per = {tid: [0, 0.0] for tid in TIER_IDS}
    for j, (tid, _e) in enumerate(rings):
        m = k == j
        if not m.any():
            continue
        pm_ = m & R["pin"] if "full" in R["v"] else m & False
        mm = m & ~pm_
        vv = float((R["v"][tid][mm] * R["w"][mm]).sum()) + float((R["v"]["full"][pm_] * R["w"][pm_]).sum() if pm_.any() else 0.0)
        v += vv
        v_full += vv if tid == "full" else 0.0
        s += float((R["s"][tid][mm] * R["w"][mm]).sum()) + float((R["s"]["full"][pm_] * R["w"][pm_]).sum() if pm_.any() else 0.0)
        per[tid][0] += int(round(R["w"][m].sum()))
        per[tid][1] += vv
    n = max(1.0, float(R["w"].sum()))
    sc_ = float(R.get("scale", 1))
    if sc_ > 1:                                       # miniatures: library cars and trees along the streets
        f_ = 4 if sc_ >= 8 else (2 if sc_ >= 4 else 1)
        v += (2 * half) ** 2 * SHAPE["frac"] * min(200.0, 49.0 * sc_ ** 2 / f_ ** 3)   # 1:4 mini: 25.6M on 512 m
    # graphics memory: the lighting volume over the whole map (ground to the tallest roof) + voxels + the game itself
    hmax = max(float(R["h"].max()) if len(R["h"]) else 0.0, 8.0) + R.get("relief", 0.0) + 3.0 / R.get("scale", 1.0)     # + roof gear
    sv = shadow_volume(half, hmax, target)
    shadow_gb = sv[0] * sv[1] * sv[2] * LIMITS["shadow_bytes_per_m3"] / 1e9
    G_, H_ = LIMITS["ground"], LIMITS["house"]
    m2 = v_ground / G_["box_per_m2"]                  # square metres of 10 cm ground
    objects = s * H_["pieces"] + m2 * G_["things_per_km2"] / 1e6
    pieces = objects + m2 * G_["pieces_per_km2"] / 1e6
    kept = m2 * G_["stored_per_m2"] + v_full * H_["stored_full"] + (v - v_ground - v_full) * H_["stored_other"] + objects * H_["stored_per_piece"]
    if sc_ > 1:                                       # a model: few thin walls, its houses are blocks
        kept = 2.0 * v + objects * H_["stored_per_piece"]
    box_v = v_ground + (v - v_ground) * (H_["box"] if sc_ <= 1 else 1.0) + objects * H_["box_per_piece"]
    vram = LIMITS["base_gb"] + shadow_gb + kept * LIMITS["bytes_per_stored_voxel"] / 1e9 + pieces * LIMITS["kb_per_piece"] / 1e6
    cap = T["vram_gb"] * LIMITS["vram_use"]
    # system RAM: the lighting volume costs about as much RAM as VRAM (measured), plus the voxels, the pieces and the game
    ram = LIMITS["ram_base_gb"] + shadow_gb * LIMITS["ram_bytes_per_m3"] / LIMITS["shadow_bytes_per_m3"] \
        + box_v * LIMITS["ram_bytes_per_voxel"] / 1e9 + pieces * LIMITS["ram_kb_per_piece"] / 1e6
    ram_cap = T.get("ram_gb", {"lite": 8, "mid": 16, "high": 32}.get(target, 16)) * 0.8
    fits = vram <= cap and pieces <= T["shapes_k"] * 1e3 and ram <= ram_cap
    return {"half": half, "target": target, "rings": [[t, round(min(e, half), 1)] for t, e in rings], "fits": fits,
            "vram_gb": round(vram, 1), "vram_cap_gb": round(cap, 1), "shadow_gb": round(shadow_gb, 1),
            "shadow_volume": [round(x) for x in sv],
            "voxels_m": round(box_v / 1e6), "objects_k": round(pieces / 1e3, 1), "ground_m": round(ground_voxels(half, rings) / 1e6),
            "budget_voxels_m": T["voxels_m"], "budget_objects_k": T["shapes_k"],
            "load_pct": round(100 * max(vram / cap, pieces / (T["shapes_k"] * 1e3), ram / ram_cap)),
            "ram_gb": round(ram, 1), "ram_cap_gb": round(ram_cap, 1),
            "estimate": "Costs measured in the game on an 8 GB card; the size of a map before it is built is an estimate.",
            "tiers": {tid: {"buildings": per[tid][0], "voxels_m": round(per[tid][1] / 1e6, 1)} for tid in TIER_IDS},
            "detail_pct": round(100 * sum(per[t][0] * WEIGHT[t] for t in TIER_IDS) / n) if len(R["d"]) else 100}


def _rings_from_edges(edges, half, ids=None):
    ids = ids or TIER_IDS[:5]
    out, prev = [], 0.0
    for k, tid in enumerate(ids):
        to = edges[k] if k < len(edges) else half
        to = min(to, half)
        if to > prev or (k == len(ids) - 1 and prev < half):
            out.append((tid, half + 1 if to >= half else to))
            prev = to
            if to >= half:
                break
    return out


def plan(buildings, half, target="mid", prof=None, height_cap=0.0, scale=1, vexag=1.0):
    """buildings: [(d_m, foot_m2, perim_m, H)] in real metres, d = Chebyshev distance from the centre; half in game
    metres. Grows the most detailed ring first, then the next, while the whole map fits the target PC."""
    rows = _rows(buildings, prof, height_cap, scale, vexag)
    ids = tiers_for(scale)
    n_e = len(ids) - 1
    edges = [0.0] * n_e
    step = max(10.0, half / 40)

    def fits(e):
        return _summary(rows, half, _rings_from_edges(e, half, ids), target)["fits"]

    for k in range(n_e):
        while edges[k] < half:
            trial = edges[:k] + [min(half, edges[k] + step)] + [max(x, min(half, edges[k] + step)) for x in edges[k + 1:]]
            if not fits(trial):
                break
            edges = trial
        for j in range(k + 1, n_e):
            edges[j] = max(edges[j], edges[k])
    return _summary(rows, half, _rings_from_edges(edges, half, ids), target)


def evaluate(buildings, half, rings, target="mid", prof=None, height_cap=0.0, scale=1, vexag=1.0):
    """Cost of a fixed ring plan [[tier, edge m], ...] (the user's own rings), edges in game metres."""
    ok = tiers_for(scale)
    rings = [r for r in rings if r[0] in ok] or [[ok[0], half]]
    return _summary(_rows(buildings, prof, height_cap, scale, vexag), half, rings_of({"half": half, "rings": rings}), target)


_ROUGH = {}


def rough_buildings(half, density="city"):
    """Stand-in buildings before the real data is fetched: a regular block pattern of a typical city district, one
    weighted row per square ring of blocks (so a 30 km miniature is a few hundred rows, not a million)."""
    key = (round(half), density)
    if key in _ROUGH:
        return _ROUGH[key]
    step, foot, H = {"city": (34.0, 400.0, 16.0), "town": (45.0, 220.0, 9.0)}[density]
    out = []
    kmax = int((half - 10) // step)
    for k in range(0, kmax + 1):
        count = 1 if k == 0 else 8 * k                 # blocks on the square ring k steps out
        out.append((k * step, foot, 4 * math.sqrt(foot), H, count))
    _ROUGH[key] = out
    return out


def _road_lines(area):
    """The streets the generator measures gentle hills along (same classes, no bridges)."""
    from v2_common import osm_elements, way_geom
    out = []
    for el in osm_elements(area):
        tg = el.get("tags") or {}
        if el.get("type") == "way" and tg.get("highway") in ("motorway", "trunk", "primary", "secondary", "tertiary",
                                                             "residential", "unclassified", "living_street", "service")                 and tg.get("bridge") != "yes":
            ln = way_geom(area, el, closed_as_polygon=False)
            if ln is not None and ln.geom_type == "LineString" and not ln.is_empty:
                out.append(ln)
    return out


def terrain_relief(data_dir, half, hills="gentle", scale=1):
    """Height of the land inside the map (real metres, 98th percentile over the base): the lighting box must cover it
    too. Gentle hills squash the land the same way the generator will (it was planned 2.7x too tall)."""
    if hills == "flat":
        return 0.0
    try:
        import numpy as np
        from v2_common import Area, street_grade
        a = Area(data_dir, half)
        f = a.apply_hills(hills, target=street_grade(scale, hills), lines=_road_lines(a)) if hills in ("gentle", "steep") else 1.0
        xs = np.linspace(-half, half, 200)              # inside the map only: the height data reaches further
        return float(np.percentile(a.elev(*np.meshgrid(xs, xs)), 98) - a.base) * f
    except Exception:  # noqa: BLE001
        return 0.0


def shape_frac(data_dir, half, aoi_lonlat=None):
    """Share of the square a drawn shape covers (1.0 without a shape)."""
    if not aoi_lonlat:
        return 1.0
    try:
        from v2_common import Area, aoi_of
        return min(1.0, aoi_of(Area(data_dir, half), {"aoi_lonlat": aoi_lonlat}).area / (2 * half) ** 2)
    except Exception:  # noqa: BLE001
        return 1.0


def buildings_of(data_dir, half, aoi_lonlat=None, pins=None):
    """[(d, foot m2, perimeter m, height m)] (REAL metres) for the buildings inside the square, or inside the drawn
    shape, from the fetched Overture data."""
    from v2_common import Area, aoi_of, geojson_shape   # lazy: needs the generator's environment
    area = Area(data_dir, half)
    shape = aoi_of(area, {"aoi_lonlat": aoi_lonlat}) if aoi_lonlat else None
    out = []
    top = {}                                         # tallest part per building: towers are often only in the parts
    pf = Path(data_dir) / "parts.json"
    for pt in (json.loads(pf.read_text()) if pf.exists() else []):
        h_ = float(pt.get("height") or 0)
        top[pt.get("building_id")] = max(top.get(pt.get("building_id"), 0.0), h_)
    for b in json.loads((Path(data_dir) / "buildings.json").read_text()):
        g = geojson_shape(area, b["g"])
        if g is None or g.is_empty:
            continue
        c = g.centroid
        d = max(abs(c.x), abs(c.y))
        if d > half - 2 or g.area < 12 or (shape is not None and not shape.contains(c)):
            continue
        H = b.get("height") or ((b.get("num_floors") or 0) * 3.5) or 8.0
        H = max(float(H), top.get(b.get("id"), 0.0))
        out.append((d, g.area, g.length, float(H), 1.0, 1 if (pins and b.get("id") in pins) else 0))
    return out
