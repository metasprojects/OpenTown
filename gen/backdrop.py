"""What stands behind the fence: the real streets and buildings just outside the map, in coarse 50 cm blocks nobody can reach
or break. Without it every street ended at a fence with bare sky over it. Cheap on purpose: a few dozen ground slabs and one
small model per building, no rooms, no lights."""
from __future__ import annotations

import math
import random
from collections import Counter

import numpy as np
import shapely
from PIL import Image, ImageDraw
from scipy.ndimage import minimum_filter
from shapely.geometry import box
from shapely.ops import unary_union

import build_map as bm
import far
import voxio
from v2_common import geojson_shape

C = 0.5
SEA, TAGS = 104, 'tags="unbreakable" '


def reach(area, half, more=90.0):
    """How far the scenery goes (m from the middle): as far as the height data does, at most `more` past the edge."""
    dg = area.dg
    data = min((dg["e"] - dg["w"]) * area.kx, (dg["n"] - dg["s"]) * area.kz) / 2 - 3.0
    return math.floor(min(data, half + more) / C) * C


def _slabs(half, R):
    """The ring half..R as rectangles of at most 128 m."""
    out = []
    for x0, z0, x1, z1 in ((-R, -R, R, -half), (-R, half, R, R), (-R, -half, -half, half), (half, -half, R, half)):
        nx, nz = max(1, math.ceil((x1 - x0) / 127.0)), max(1, math.ceil((z1 - z0) / 127.0))
        xs = [round((x0 + (x1 - x0) * i / nx) / C) * C for i in range(nx + 1)]
        zs = [round((z0 + (z1 - z0) * i / nz) / C) * C for i in range(nz + 1)]
        out += [(a, c, b, d) for a, b in zip(xs, xs[1:]) for c, d in zip(zs, zs[1:])]
    return out


def ground(area, half, R, G, water, wet_y, pal, out_vox, stats):
    xml, sett = [], [r for r in G["roads"] if r.get("top") == "sett"]
    parks = [g for g in G.get("parks") or [] if g is not None and not g.is_empty]
    for n, (x0, z0, x1, z1) in enumerate(_slabs(half, R)):
        nx, nz = int(round((x1 - x0) / C)), int(round((z1 - z0) / C))
        if nx < 2 or nz < 2:
            continue
        here = box(x0 - 2, z0 - 2, x1 + 2, z1 + 2)
        im = Image.new("L", (nx, nz), 0)
        dr = ImageDraw.Draw(im)

        def paint(geoms, val):
            for g in geoms:
                g = g.intersection(here) if g.intersects(here) else None
                for p in getattr(g, "geoms", [g]) if g is not None else []:
                    if p.geom_type == "Polygon" and not p.is_empty:
                        mk = Image.new("1", im.size, 0)
                        d2 = ImageDraw.Draw(mk)
                        d2.polygon([((x - x0) / C, (z - z0) / C) for x, z in p.exterior.coords], fill=1)
                        for h in p.interiors:
                            d2.polygon([((x - x0) / C, (z - z0) / C) for x, z in h.coords], fill=0)
                        im.paste(val, mask=mk)
        paint(parks, 1)
        paint([unary_union([r["g"].buffer(r["w"] / 2) for r in G["roads"] if r["g"].distance(here) < r["w"]])], 2)
        paint([r["g"].buffer(r["w"] / 2) for r in sett if r["g"].distance(here) < r["w"]], 3)
        if water is not None:
            paint([water], 4)
        del dr
        T = np.array(im, dtype=np.uint8).T                                     # [x, z]
        X, Z = np.meshgrid(x0 + (np.arange(nx) + 0.5) * C, z0 + (np.arange(nz) + 0.5) * C, indexing="ij")
        Y = np.asarray(area.world_y(X, Z, road=True))
        k = np.where(T == 4, math.floor((wet_y - 1.0) / C), np.floor(Y / C)).astype(int)    # a sea bed for where the game's water ends
        lowest = np.minimum(minimum_filter(k, 3), k - 1)
        k0 = int(lowest.min())
        ny = int(k.max()) - k0 + 1
        if ny > 250:                                                           # cliffs: nothing sensible to draw
            continue
        rnd = np.random.default_rng(n)
        shade = np.repeat(np.repeat(rnd.integers(0, 4, (nx // 5 + 1, nz // 5 + 1)), 5, 0), 5, 1)[:nx, :nz]
        col = np.choose(T, [81 + shade, 25 + shade, 73 + shade, 177 + shade, np.full_like(shade, SEA)]).astype(np.uint8)
        arr = np.zeros((nx, nz, ny), np.uint8)
        for d in range(ny):
            on = (d <= k - k0) & (d >= lowest - k0)
            arr[:, :, d] = np.where(on, col, 0)
        name = f"bg_g{n}.vox"
        voxio.write_vox_array(out_vox / name, arr[:, ::-1, :].copy(), pal)
        xml.append(f'<vox {TAGS}pos="{(x0 + x1) / 2:.2f} {k0 * C - 0.02:.2f} {(z0 + z1) / 2:.2f}" rot="0 0 0" file="MOD/vox/{name}" scale="{C / 0.1:g}"/>')
        stats["shapes"] += 1
        stats["voxels"] += int(np.count_nonzero(arr))
    return xml


def buildings(area, aoi, R, blds, tags_of, water, place, O, out_vox, stats, most=230, max_voxels=7_000_000):
    """The neighbours: nearest first, towers from further out too (they are the skyline)."""
    edge, todo = aoi.buffer(0.6, join_style=2), []
    dg = area.dg
    far_ = min((dg["e"] - dg["w"]) * area.kx, (dg["n"] - dg["s"]) * area.kz) / 2 - 3.0
    for bi, b in enumerate(blds):
        g = geojson_shape(area, b["g"])
        if g is None or g.is_empty or g.geom_type not in ("Polygon", "MultiPolygon") or aoi.buffer(-2).contains(g.centroid):
            continue
        g = g.buffer(0).difference(edge)
        g = max(getattr(g, "geoms", [g]), key=lambda q: q.area)
        if g.is_empty or g.area < 20:
            continue
        t = tags_of(g.representative_point())
        cls = (b.get("class") or t.get("building") or "").lower()
        if cls in ("roof", "carport", "canopy", "shelter"):
            continue
        lv = str(t.get("building:levels") or b.get("num_floors") or "").split(";")[0]
        H = float(b.get("height") or 0) or (float(lv) * 3.5 if lv.replace(".", "", 1).isdigit() else 0) or 8.0
        c = g.centroid
        d = max(abs(c.x), abs(c.y))
        if d > (far_ if H > 45 else R - 3) or (water is not None and water.contains(c)):
            continue
        todo.append((d - 3.0 * max(0.0, H - 30), bi, g, H, t, b, cls))
    xml, done, own = [], 0, Counter()                      # its own counter: these are no buildings of the map
    for _, bi, g, H, t, b, cls in sorted(todo, key=lambda q: q[0]):
        if done >= most or own["voxels"] > max_voxels:
            break
        rnd = random.Random(7001 + bi)
        kind, rgb, roof, roof_rgb = "concrete", None, "flat", None
        if place and H <= 40:
            w = rnd.choices([q[0] for q in place["walls"]], [q[1] for q in place["walls"]])[0]
            if isinstance(w, tuple):
                kind, rgb = "plaster", tuple(int(255 * min(1.0, c_ * rnd.uniform(0.93, 1.05))) for c_ in w)
            else:
                kind = bm.WALLS[w][2]
            if H <= place["pitched"][0] and g.area <= place["pitched"][1] and g.area > 0.6 * g.minimum_rotated_rectangle.area:
                roof, roof_rgb = rnd.choice(["gabled", "gabled", "hipped"]), tuple(int(255 * c_) for c_ in rnd.choice(place["roofs"]))
        elif H > 60:
            kind = rnd.choice(["glass", "glass", "concrete", "stone"])
        else:
            kind = "brick" if rnd.random() < float(O.get("brick") or 0.5) else rnd.choice(["stone", "concrete", "plaster"])
        ring = np.array(g.exterior.coords)
        gy = np.asarray(area.world_y(ring[:, 0], ring[:, 1], road=True))
        base, low = float(gy.max()), float(gy.min()) - 1.0
        look = {"year": None, "roof": roof, "tiled": roof != "flat", "parts": None, "shop": False, "rgb": rgb, "roof_rgb": roof_rgb}
        xml += far.build(bi, [(g.simplify(0.4), low - base, H)], kind, base, out_vox, own, cell=C, storey_m=3.5, tag="bg", look=look)
        done += 1
    stats["voxels"] += own["voxels"]
    stats["shapes"] += own["shapes"]
    stats["backdrop"] = {"to_m": R, "buildings": done, "of": len(todo), "voxels": own["voxels"], "shapes": own["shapes"]}
    return [x.replace("<vox ", "<vox " + TAGS, 1) for x in xml]
