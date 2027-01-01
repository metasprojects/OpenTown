"""Fetch real-world data for one map area: Overture buildings (with parts) and road segments, as GeoJSON-ish JSON.

Usage: python -I fetch.py <lat> <lon> <half_size_m> <out_dir>
Uses the Open Skies Overture reader (DuckDB, anonymous S3). Credit on any release:
"(c) OpenStreetMap contributors, Overture Maps Foundation".
"""
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # gen/overture.py (from Open Skies, MIT, Meta)
import overture  # noqa: E402
import sources  # noqa: E402


def main(lat, lon, half, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    dlat = (half + 60) / 111320.0
    dlon = (half + 60) / (111320.0 * math.cos(math.radians(lat)))
    w, e, s, n = lon - dlon, lon + dlon, lat - dlat, lat + dlat
    where = f"bbox.xmin < {e} AND bbox.xmax > {w} AND bbox.ymin < {n} AND bbox.ymax > {s}"
    c = overture.connect("1500MB")
    q = {
        "buildings": f"SELECT id, names.primary AS name, height, num_floors, roof_shape, class, subtype, facade_material, "
                     f"roof_material, [x.dataset for x in sources] AS made_by, {overture.GEOM} FROM {overture.src('buildings')} WHERE {where}",
        "roads": f"SELECT id, class, subtype, names.primary AS name, [x.dataset for x in sources] AS made_by, {overture.GEOM} FROM {overture.src('roads')} "
                 f"WHERE {where} AND subtype = 'road'",
        "land_use": f"SELECT id, class, subtype, [x.dataset for x in sources] AS made_by, {overture.GEOM} FROM {overture.src('land_use')} WHERE {where}",
    }
    meta = {"lat": lat, "lon": lon, "half": half, "release": overture.RELEASE}
    for k, sql in q.items():
        for attempt in range(4):                       # whole-query retries on top of DuckDB's own
            try:
                rows = c.execute(sql).fetchall()
                break
            except Exception as ex:  # noqa: BLE001
                if attempt == 3:
                    print(f"{k}: {ex}", flush=True)
                    sys.exit(overture.duck_ext.NO_DATA)
                print(f"{k}: retry {attempt + 1} after {ex.__class__.__name__}", flush=True)
                time.sleep(20 * (attempt + 1))
        cols = [d[0] for d in c.description]
        feats, who = [], set()
        for r in rows:
            d = dict(zip(cols, r))
            d["g"] = overture.geojson(d["g"])
            who |= set(d.pop("made_by") or [])
            feats.append(d)
        (out / f"{k}.json").write_text(json.dumps(feats, default=str), encoding="utf-8")
        meta[k] = len(feats)
        sources.note(out, who)                             # whose records these are: the map's credits name them
        print(k, len(feats), flush=True)
    (out / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(float(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3]), sys.argv[4])
