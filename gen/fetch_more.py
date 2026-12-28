"""Extra data streams for one map area (v2): OSM with geometry (Overpass), USGS 3DEP 1 m elevation,
Overture building parts, water and infrastructure.

Usage: python -I fetch_more.py <lat> <lon> <half_m> <out_dir> [--ring 1500]
Writes osm.json, dem.tif + dem.json, parts.json, water.json, infra.json, and with
--ring a wider ring of Overture buildings (ring.json) for the skyline backdrop. Sources: OSM/Overture (ODbL, credit
"(c) OpenStreetMap contributors, Overture Maps Foundation"), USGS 3DEP (public domain).
"""
import json
import math
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))   # gen/overture.py (from Open Skies, MIT, Meta)
import product  # noqa: E402
import sources  # noqa: E402

UA = product.UA


def bbox(lat, lon, half):
    dlat = half / 111320.0
    dlon = half / (111320.0 * math.cos(math.radians(lat)))
    return lat - dlat, lon - dlon, lat + dlat, lon + dlon        # s, w, n, e


def _overpass(s, w, n, e):
    q = f"[out:json][timeout:180];(nwr({s},{w},{n},{e}););out geom qt;"
    urls = []                                               # {region}: one address per continent, empty for the others
    for u in product.service("overpass"):
        urls += [u.replace("{region}", k) for k in product.regions((s + n) / 2, (w + e) / 2)] if "{region}" in u else [u]
    for rnd_ in range(3):                                   # three rounds over the public servers, backing off
        empty = 0
        for url in urls:
            try:
                r = requests.post(url, data={"data": q}, headers=UA, timeout=240)
                if r.status_code == 200:
                    a = r.json()
                    if "error" in str(a.get("remark", "")).lower():     # it gave up half way: what came is not everything
                        print("overpass", url, str(a["remark"])[:120], flush=True)
                    elif a["elements"]:
                        return a["elements"]
                    else:
                        empty += 1
                else:
                    print("overpass", url, r.status_code, flush=True)
            except (requests.RequestException, ValueError, KeyError) as ex:
                print("overpass", url, ex.__class__.__name__, flush=True)
            time.sleep(1)
        if empty == len(urls) or empty and rnd_ == 2:       # nothing is mapped here (or nobody knows better)
            return []
        time.sleep(20 * (rnd_ + 1))
    raise RuntimeError("The free OpenStreetMap server is not answering right now. Try again in a few minutes.")


def get_osm(s, w, n, e, out):
    """OSM for the box; big boxes are fetched in tiles of about 1 km and merged (one element per type and id)."""
    side_m = max((n - s) * 111320.0, (e - w) * 111320.0 * math.cos(math.radians((s + n) / 2)))
    k = max(1, math.ceil(side_m / 1000.0))
    if k * k > 64:                                   # 8 km of real ground; past that the public servers would get thousands of queries
        raise RuntimeError(f"Area too big for the OpenStreetMap download ({side_m / 1000:.0f} km of real ground, the limit is 8 km). "
                           "Pick a smaller area or a larger scale with a smaller map.")
    seen, els = set(), []
    for i in range(k):
        for j in range(k):
            ts, tn = s + (n - s) * i / k, s + (n - s) * (i + 1) / k
            tw, te = w + (e - w) * j / k, w + (e - w) * (j + 1) / k
            for el in _overpass(ts, tw, tn, te):
                key = (el["type"], el["id"])
                if key not in seen:
                    seen.add(key)
                    els.append(el)
            if k > 1:
                print(f"osm tile {i * k + j + 1}/{k * k}: {len(els)} elements so far", flush=True)
    (out / "osm.json").write_text(json.dumps({"elements": els}), encoding="utf-8")
    print("osm", len(els), "elements", flush=True)


def get_image(url, s, w, n, e, px, py, fmt, extra, dest):
    params = {"bbox": f"{w},{s},{e},{n}", "bboxSR": 4326, "imageSR": 4326, "size": f"{px},{py}", "format": fmt, "f": "image"}
    params.update(extra)
    last = None
    for attempt in range(4):                          # the USGS servers time out now and then: retry with a back-off
        try:
            r = requests.get(url, params=params, headers=UA, timeout=240)
            r.raise_for_status()
            if r.headers.get("content-type", "").startswith("text") or r.content[:1] == b"{":
                raise RuntimeError(f"{url} answered {r.text[:200]}")
            dest.write_bytes(r.content)
            return
        except (requests.RequestException, RuntimeError) as ex:
            last = ex
            print(f"retry {attempt + 1} after {ex.__class__.__name__}", flush=True)
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"Download failed after 4 tries ({last}).")


TERRAIN_CREDIT = ("Elevation: Terrain Tiles (Mapzen, on AWS Open Data); source credits: "
                  "https://github.com/tilezen/joerd/blob/master/docs/attribution.md")


def get_dem_terrain_tiles(s, w, n, e, px, py, dest, z=15):
    """Worldwide elevation where USGS 3DEP has none: the open Terrain Tiles (terrarium PNGs, about 3-5 m a pixel at
    z15; the sources underneath are 1-30 m). Resampled onto the same lat/lon grid as the USGS export."""
    import io
    import numpy as np
    from PIL import Image

    def tx(lon_):
        return (lon_ + 180.0) / 360.0 * 2 ** z

    def ty(lat_):
        r = math.radians(lat_)
        return (1.0 - math.log(math.tan(r) + 1.0 / math.cos(r)) / math.pi) / 2.0 * 2 ** z
    x0, x1 = int(tx(w)), int(tx(e))
    y0, y1 = int(ty(n)), int(ty(s))
    if (x1 - x0 + 1) * (y1 - y0 + 1) > 400:
        raise RuntimeError("Area too big for the worldwide elevation tiles.")
    mos = np.zeros(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256), np.float32)
    for yy in range(y0, y1 + 1):
        for xx in range(x0, x1 + 1):
            url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{xx}/{yy}.png"
            last = None
            for attempt in range(4):
                try:
                    r = requests.get(url, headers=UA, timeout=60)
                    r.raise_for_status()
                    a = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"), dtype=np.float64)
                    break
                except (requests.RequestException, OSError) as ex:
                    last = ex
                    time.sleep(5 * (attempt + 1))
            else:
                raise RuntimeError(f"elevation tile {z}/{xx}/{yy} failed: {last}")
            mos[(yy - y0) * 256:(yy - y0 + 1) * 256, (xx - x0) * 256:(xx - x0 + 1) * 256] =                 a[:, :, 0] * 256 + a[:, :, 1] + a[:, :, 2] / 256 - 32768
    lons = np.linspace(w, e, px)
    lats = np.linspace(n, s, py)
    u = np.array([tx(v) for v in lons]) * 256 - x0 * 256 - 0.5          # mosaic pixel coordinates (centres)
    v = np.array([ty(v) for v in lats]) * 256 - y0 * 256 - 0.5
    u = np.clip(u, 0, mos.shape[1] - 1.001)
    v = np.clip(v, 0, mos.shape[0] - 1.001)
    i0, j0 = np.floor(u).astype(int), np.floor(v).astype(int)
    fu, fv = (u - i0)[None, :], (v - j0)[:, None]
    J, I = j0[:, None], i0[None, :]
    out = (mos[J, I] * (1 - fu) * (1 - fv) + mos[J, I + 1] * fu * (1 - fv) + mos[J + 1, I] * (1 - fu) * fv
           + mos[J + 1, I + 1] * fu * fv).astype(np.float32)
    Image.fromarray(out, mode="F").save(dest)


def main(lat, lon, half, out, ring=0):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    s, w, n, e = bbox(lat, lon, half + 60)
    meta = {"lat": lat, "lon": lon, "half": half, "s": s, "w": w, "n": n, "e": e}
    if not (out / "osm.json").exists():
        get_osm(s, w, n, e, out)
    # 3DEP 1 m DEM as float32 GeoTIFF on a lat/lon grid of about 1 m
    side = 2 * (half + 60)
    if not (out / "dem.tif").exists():
        in_us = 18.0 <= lat <= 72.0 and -180.0 <= lon <= -64.0      # USGS 3DEP (1 m in most of the US), else worldwide tiles
        try:
            if not in_us:
                raise RuntimeError("outside the US")
            get_image("https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage",
                      s, w, n, e, int(side / math.cos(math.radians(lat))), int(side), "tiff",     # square pixels in degrees
                      {"pixelType": "F32", "noDataInterpretation": "esriNoDataMatchAny", "interpolation": "RSP_BilinearInterpolation",
                       "compression": "None"}, out / "dem.tif")
            meta["dem_source"] = "usgs"
        except RuntimeError as ex:
            print(f"USGS elevation: {ex}; using the worldwide Terrain Tiles", flush=True)
            get_dem_terrain_tiles(s, w, n, e, int(side), int(side), out / "dem.tif")
            meta["dem_source"] = "terrain_tiles"
        print("dem ok", meta.get("dem_source"), flush=True)
    elif (out / "grids.json").exists():
        meta["dem_source"] = json.loads((out / "grids.json").read_text()).get("dem_source", "usgs")
    # (no aerial imagery: no map uses it, so it isn't downloaded)
    (out / "grids.json").write_text(json.dumps(meta, indent=1))
    # Overture: building parts, water, infrastructure, what kind of business is where (+ the wider ring of buildings)
    import overture
    c = overture.connect("1500MB")
    c.execute("SET geometry_always_xy = true")
    where = f"bbox.xmin < {e} AND bbox.xmax > {w} AND bbox.ymin < {n} AND bbox.ymax > {s}"
    base = overture.BASE
    jobs = {
        "parts": f"SELECT id, building_id, height, min_height, num_floors, min_floor, roof_shape, roof_height, facade_material, "
                 f"facade_color, roof_color, roof_material, [x.dataset for x in sources] AS made_by, ST_AsGeoJSON(geometry) AS g FROM read_parquet('{base}/theme=buildings/type=building_part/*', hive_partitioning=0) WHERE {where}",
        "water": f"SELECT id, class, subtype, [x.dataset for x in sources] AS made_by, ST_AsGeoJSON(geometry) AS g FROM {overture.src('water')} WHERE {where}",
        "infra": f"SELECT id, class, subtype, [x.dataset for x in sources] AS made_by, ST_AsGeoJSON(geometry) AS g FROM {overture.src('infrastructure')} WHERE {where}",
        # the kind of business only (it decides the ground-floor room). Names, phones and addresses are never asked for
        "places": f"SELECT basic_category AS kind, confidence AS conf, operating_status AS status, [x.dataset for x in sources] AS made_by, ST_AsGeoJSON(geometry) AS g "
                  f"FROM {overture.src('places')} WHERE {where}",
    }
    if ring:
        s2, w2, n2, e2 = bbox(lat, lon, ring)
        jobs["ring"] = (f"SELECT height, num_floors, [x.dataset for x in sources] AS made_by, ST_AsGeoJSON(geometry) AS g FROM {overture.src('buildings')} "
                        f"WHERE bbox.xmin < {e2} AND bbox.xmax > {w2} AND bbox.ymin < {n2} AND bbox.ymax > {s2}")
    for k, sql in jobs.items():
        if (out / f"{k}.json").exists():
            continue
        try:
            for attempt in range(4):                   # retry flaky S3 / DNS
                try:
                    rows = c.execute(sql).fetchall()
                    break
                except Exception as ex:  # noqa: BLE001
                    if attempt == 3:
                        raise
                    print(f"{k}: retry {attempt + 1} after {ex.__class__.__name__}", flush=True)
                    time.sleep(20 * (attempt + 1))
            cols = [d[0] for d in c.description]
        except Exception as ex:  # noqa: BLE001 - report and continue with the other streams
            print(k, "failed:", str(ex)[:200], flush=True)
            continue
        feats, who = [], set()
        for row in rows:
            d = dict(zip(cols, row))
            d["g"] = json.loads(d["g"])
            who |= set(d.pop("made_by") or [])
            feats.append(d)
        (out / f"{k}.json").write_text(json.dumps(feats, default=str), encoding="utf-8")
        sources.note(out, who)                         # whose records these are: the map's credits name them
        print(k, len(feats), flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    ring = 0
    if "--ring" in a:
        i = a.index("--ring")
        ring = float(a[i + 1])
        a = a[:i] + a[i + 2:]
    main(float(a[0]), float(a[1]), float(a[2]), a[3], ring)
