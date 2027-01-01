"""The map tool's local web server (127.0.0.1 only): page, map tiles, place search, and the job API."""
from __future__ import annotations

import json
import math
import re
import sys
import threading
import time

from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file

from . import gpu, jobs, paths, report

sys.path.insert(0, str(paths.GEN))
import detail  # noqa: E402  (the generator's size-vs-detail planner)

app = Flask(__name__, template_folder=str(paths.BASE / "templates"), static_folder=str(paths.BASE / "static"))
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}


@app.before_request
def _only_local():
    host = request.host or ""
    host = host.split("]")[0] + "]" if host.startswith("[") else host.rsplit(":", 1)[0]
    if host not in LOCAL_HOSTS:
        return ("This tool only answers requests from this computer.", 403)


@app.route("/")
def index():
    return render_template("index.html", version=paths.APP_VERSION, product=paths.product)


# map tiles from openstreetmap.org, cached a week, our own User-Agent (the OSM tile policy)
TILE_CACHE = paths.CACHE / "tiles"
TILE_FETCHES = threading.BoundedSemaphore(2)


@app.route("/tiles/<int:z>/<int:x>/<int:y>.png")
def tile(z, x, y):
    import requests
    if not (0 <= z <= 19 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        return ("", 404)
    p = TILE_CACHE / str(z) / str(x) / f"{y}.png"
    if not p.exists() or time.time() - p.stat().st_mtime > 7 * 86400:
        try:
            with TILE_FETCHES:
                r = requests.get(paths.product.service("tiles").format(z=z, x=x, y=y), headers=paths.product.UA, timeout=20)
            if r.status_code == 200:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(r.content)
            elif not p.exists():
                return ("", r.status_code)
        except requests.RequestException:
            if not p.exists():
                return ("", 502)
    resp = send_file(p, mimetype="image/png")
    resp.headers["Cache-Control"] = "max-age=604800"
    return resp


_SEARCH, _LAST = {}, [0.0]
_SLOCK = threading.Lock()


@app.route("/api/search")
def search():
    import requests
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify({"results": []})
    if q.lower() in _SEARCH:
        return jsonify({"results": _SEARCH[q.lower()]})
    with _SLOCK:
        wait = 1.1 - (time.time() - _LAST[0])
        if wait > 0:
            time.sleep(wait)
        try:
            r = requests.get(paths.product.service("search"), params={"q": q, "format": "jsonv2", "limit": 8},
                             headers=paths.product.UA, timeout=20)
            r.raise_for_status()
            rows = r.json()
        except Exception as e:  # noqa: BLE001
            return jsonify({"error": f"Search isn't answering ({e.__class__.__name__}). Try again or move the map by hand."}), 502
        finally:
            _LAST[0] = time.time()
    res = [{"name": x.get("display_name", ""), "lat": float(x["lat"]), "lon": float(x["lon"])} for x in rows]
    _SEARCH[q.lower()] = res
    return jsonify({"results": res})


def _scale(js):
    s = int(js.get("scale") or 1)
    return s if s in detail.SCALES else 1


def _area(js):
    lat, lon, half = float(js["lat"]), float(js["lon"]), float(js["half"])
    if not (-80 < lat < 80 and -180 <= lon <= 180):
        raise ValueError("That spot is off the map.")
    top = detail.LIMITS["max_half_m"]
    if not (50 <= half <= top):
        raise ValueError(f"Map size must be between 100 m and {2 * top:.0f} m across.")
    return lat, lon, half


_BCACHE = {}


def _buildings(lat, lon, half, aoi=None):
    d = paths.DATA / jobs.slug(lat, lon, half)
    if (d / "buildings.json").exists():
        key = (str(d), (d / "buildings.json").stat().st_mtime, json.dumps(aoi))
        if key not in _BCACHE:
            _BCACHE[key] = detail.buildings_of(str(d), half, aoi)
        return _BCACHE[key], "real"
    return detail.rough_buildings(half), "rough"


@app.route("/api/footprints", methods=["POST"])
def footprints():
    """Building outlines of a checked area (lon/lat), for pinning. Empty until the area is checked."""
    js = request.get_json() or {}
    try:
        lat, lon, half = _area(js)
    except (KeyError, ValueError) as e:
        return jsonify({"error": str(e)}), 400
    d = paths.DATA / jobs.slug(lat, lon, half * _scale(js))
    f = d / "buildings.json"
    if not f.exists():
        return jsonify({"features": []})
    import ast
    out = []
    for b in json.loads(f.read_text())[:20000]:
        g = b.get("g")
        if isinstance(g, str):
            try:
                g = json.loads(g)
            except ValueError:
                g = ast.literal_eval(g)
        out.append({"type": "Feature", "geometry": g, "properties": {"id": b.get("id"), "h": b.get("height")}})
    return jsonify({"type": "FeatureCollection", "features": out})


@app.route("/api/about")
def about():
    f = paths.BASE / "CREDITS.md"
    t = f.read_text(encoding="utf-8").replace("@NAME@", paths.product.NAME).replace("@SHORT@", paths.product.SHORT) if f.exists() else ""
    t = re.sub(r"^# .*\n+", "", t)                                      # the sheet has its own headline
    t = re.sub(r"(?m)^#+ (.*)$", lambda m: m[1].upper(), t).replace("**", "").replace("`", "")
    t = re.sub(r"\n {2}(?=\S)", " ", t)                                 # each entry runs on, the page breaks its lines
    return jsonify({"text": t, "home": paths.product.HOME})


@app.route("/api/report", methods=["POST"])
def make_report():
    r = report.make(str((request.get_json() or {}).get("text") or ""))
    report.show(r["file"])
    return jsonify(r)


def _documents():
    """Where Windows really keeps this user's Documents (it can be moved to another drive)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            import os
            return Path(os.path.expandvars(winreg.QueryValueEx(k, "Personal")[0]))
    except (ImportError, OSError):
        return None


def _mods_dir():
    """The player's local mods folder (Documents/Teardown/mods), or None when Teardown isn't on this computer. TDMAPS_MODS: another one."""
    import os
    if os.environ.get("TDMAPS_MODS"):
        return Path(os.environ["TDMAPS_MODS"])
    docs_ = _documents()
    if docs_ and (docs_ / "Teardown").is_dir():
        return docs_ / "Teardown" / "mods"
    for base in (os.environ.get("USERPROFILE", ""), os.path.expanduser("~")):
        for docs in ("Documents", "OneDrive/Documents"):
            d = Path(base) / docs / "Teardown"
            if d.is_dir():
                return d / "mods"
    return None


REPAIRED = []                             # towns that got the spawn menu at this start


def repair_towns():
    """Towns made with 0.1.0 lack the game's spawn menu: put it in, in the player's mods folder and in this tool's own copies."""
    import spawnmenu
    REPAIRED[:] = dict.fromkeys(spawnmenu.repair([_mods_dir(), paths.BASE / "exports", *paths.BUILDS.glob("*")]))


@app.route("/api/setup")
def setup_status():
    import kit_scan
    import library
    cat = kit_scan.OUT
    n = len([k for k in json.loads(cat.read_text(encoding="utf-8")) if k != "_files"]) if cat.exists() else 0
    found = kit_scan.find_builtin()
    md = _mods_dir()
    return jsonify({"catalog": n, "teardown": str(found) if found else None, "mods_dir": str(md) if md else None, "repaired": REPAIRED,
                    "library": len(library.data()["items"]), "pc_test": paths.PC_TEST})


@app.route("/api/setup/scan", methods=["POST"])
def setup_scan():
    import kit_scan
    hint = (request.get_json() or {}).get("path") or None
    b = kit_scan.find_builtin(hint)
    if b is None:
        return jsonify({"error": "Teardown's built-in parts weren't found there. Pick the Teardown folder (the one with teardown.exe)."}), 400
    cat = kit_scan.scan(b)
    kit_scan.write(b, cat)
    return jsonify({"catalog": len(cat), "teardown": str(b)})


NAME_RE = re.compile(r"^tdmaps_[a-z0-9_]{1,40}$")


def _safe_name(name):
    """A build name from the page, or None. Only tdmaps_ + lower-case letters, digits and _ ever reach a path or a
    remote command (a name like tdmaps_../.. used to copy or delete outside its folder)."""
    return name if isinstance(name, str) and NAME_RE.match(name) else None


def _inside(p, root):
    try:
        return Path(p).resolve().parent == Path(root).resolve()
    except OSError:
        return False



@app.route("/api/install", methods=["POST"])
def install():
    """Copy an exported map into this computer's Teardown mods folder (Teardown > Mod Manager > Local files)."""
    import shutil
    name = _safe_name((request.get_json() or {}).get("name", ""))
    src = paths.BASE / "exports" / (name or "_")
    md = _mods_dir()
    if not name or not src.is_dir() or not _inside(src, paths.BASE / "exports"):
        return jsonify({"error": "Export the map first."}), 400
    if md is None:
        return jsonify({"error": "Teardown isn't on this computer (no Documents/Teardown folder)."}), 400
    dst = md / name
    if not _inside(dst, md):
        return jsonify({"error": "Unknown build."}), 400
    md.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, dirs_exist_ok=True)
    return jsonify({"installed": str(dst)})


@app.route("/api/limits")
def limits():
    L = detail.LIMITS
    return jsonify({"max_side_m": 2 * L["max_half_m"], "tiers": detail.TIERS,
                    "targets": {k: v["label"] for k, v in L["targets"].items()}, "card": gpu.pick(gpu.cards())})


@app.route("/api/plan", methods=["POST"])
def plan():
    js = request.get_json() or {}
    try:
        lat, lon, half = _area(js)
    except (KeyError, ValueError) as e:
        return jsonify({"error": str(e)}), 400
    target = js.get("target") if js.get("target") in detail.LIMITS["targets"] else "mid"
    cap = float(js.get("height_cap") or 0)
    s = _scale(js)
    vx = min(3.0, max(1.0, float(js.get("vexag") or 1)))
    B, src = _buildings(lat, lon, half * s, js.get("aoi"))       # buildings of the REAL area this map covers
    dd = paths.DATA / jobs.slug(lat, lon, half * s)
    hills = js.get("hills") if js.get("hills") in ("gentle", "real", "flat") else "gentle"
    detail.RELIEF["m"] = detail.terrain_relief(str(dd), half * s, hills if vx <= 1 else "real", scale=s) if src == "real" else 0.0
    detail.SHAPE["frac"] = detail.shape_frac(str(dd), half * s, js.get("aoi")) if src == "real" else 1.0
    if src == "rough" and js.get("aoi") and len(js["aoi"]) >= 3:
        # a drawn shape before Check: scale the stand-in city by the share of the square the shape covers
        pts = [(float(x) * 111320 * math.cos(math.radians(lat)), float(y) * 110540) for x, y in js["aoi"]]
        area_m2 = abs(sum(pts[i][0] * pts[i - 1][1] - pts[i - 1][0] * pts[i][1] for i in range(len(pts)))) / 2
        frac = max(0.02, min(1.0, area_m2 / (2 * half * s) ** 2))
        B = [(b[0], b[1], b[2], b[3], (b[4] if len(b) > 4 else 1) * frac) for b in B]
        detail.SHAPE["frac"] = frac
    o_ = js.get("opts") or {}
    prof_ = dict(detail.DEFAULT_PROF, **{k: int(o_[k]) for k in detail.DEFAULT_PROF if k in o_ and o_[k] is not None})
    pins = set(js.get("pins") or o_.get("pins") or [])
    if pins and src == "real":
        B = detail.buildings_of(str(dd), half * s, js.get("aoi"), pins=pins)    # pinned ones cost full detail
    if js.get("rings"):
        p = detail.evaluate(B, half, js["rings"], target, prof=prof_, height_cap=cap, scale=s, vexag=vx)
    else:
        p = detail.plan(B, half, target, prof=prof_, height_cap=cap, scale=s, vexag=vx)
    p.update({"source": src, "n_buildings": len(B), "scale": s})
    return jsonify(p)


@app.route("/api/check", methods=["POST"])
def check():
    try:
        lat, lon, half = _area(request.get_json())
    except (KeyError, ValueError) as e:
        return jsonify({"error": str(e)}), 400
    ok = jobs.start("check", jobs.check_area, lat, lon, half * _scale(request.get_json()))
    return jsonify({"started": ok, "busy": not ok})


@app.route("/api/build", methods=["POST"])
def build():
    js = request.get_json()
    try:
        lat, lon, half = _area(js)
    except (KeyError, ValueError) as e:
        return jsonify({"error": str(e)}), 400
    ok = jobs.start("build", jobs.build_map, lat, lon, half, js.get("opts", {}))
    return jsonify({"started": ok, "busy": not ok})


@app.route("/api/series", methods=["POST"])
def series():
    js = request.get_json() or {}
    items = js.get("items") or []
    if not items or len(items) > 30:
        return jsonify({"error": "Add 1 to 30 maps to the series."}), 400
    try:
        for it in items:
            _area({**it, "scale": it.get("opts", {}).get("scale", 1)})
    except (KeyError, ValueError) as e:
        return jsonify({"error": str(e)}), 400
    ok = jobs.start("series", jobs.build_series, js.get("name") or "series", items)
    return jsonify({"started": ok, "busy": not ok})


@app.route("/api/delete", methods=["POST"])
def delete_build():
    """Delete one build and its Workshop export from this computer (the page asks first). Never the copy in Teardown."""
    import shutil
    name = _safe_name((request.get_json() or {}).get("name", ""))
    if not name or jobs.STATE.get("busy"):
        return jsonify({"error": "Unknown build, or a job is running."}), 400
    gone = []
    for root in (paths.BUILDS, paths.BASE / "exports"):
        d = root / name
        if d.is_dir() and _inside(d, root):
            shutil.rmtree(d)
            gone.append(str(d))
    return jsonify({"deleted": gone})


@app.route("/api/pctest", methods=["POST"])
def pctest():
    name = _safe_name((request.get_json() or {}).get("name", ""))
    if not name or not (paths.BUILDS / name).is_dir():
        return jsonify({"error": "Unknown build."}), 400
    ok = jobs.start("pctest", jobs.test_on_pc, name)
    return jsonify({"started": ok, "busy": not ok})


@app.route("/api/export", methods=["POST"])
def export():
    name = _safe_name((request.get_json() or {}).get("name", ""))
    if not name or not (paths.BUILDS / name).is_dir():
        return jsonify({"error": "Unknown build."}), 400
    ok = jobs.start("export", jobs.export_workshop, name)
    return jsonify({"started": ok, "busy": not ok})


@app.route("/api/cancel", methods=["POST"])
def cancel():
    return jsonify({"stopping": jobs.cancel()})


@app.route("/api/status")
def status():
    tail = jobs.LOG.read_text(encoding="utf-8").splitlines()[-12:] if jobs.LOG.exists() else []
    return jsonify({**jobs.STATE, "log": tail})


@app.route("/api/builds")
def builds():
    return jsonify({"builds": jobs.list_builds()})


@app.route("/img/data/<slug>/plan.png")
def plan_img(slug):
    p = paths.DATA / slug / "plan.png"
    return send_file(p) if p.exists() and p.parent.parent == paths.DATA else ("", 404)


@app.route("/img/build/<name>/aerial.png")
def aerial_img(name):
    p = paths.BUILDS / name / "aerial.png"
    return send_file(p) if _safe_name(name) and p.exists() and p.parent.parent == paths.BUILDS else ("", 404)


@app.route("/img/test/<run>/<shot>")
def shot_img(run, shot):
    p = paths.RESULTS / run / shot
    if not (p.exists() and p.parent.parent == paths.RESULTS and shot.startswith("vp") and shot.endswith(".jpg")):
        return ("", 404)
    return send_file(p)
