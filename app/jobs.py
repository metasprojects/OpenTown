"""Long jobs behind the buttons: check an area's data, build a map, send a build to the gaming PC for an in-game test.

One job at a time. Every step writes to logs/job.log; the page polls /api/status.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from . import paths
import sources                          # gen/sources.py (paths puts gen on the path)

STATE = {"busy": False, "kind": "", "step": "", "started": 0, "done": 0, "error": "", "result": None}
_LOCK = threading.Lock()
_NOW = {"proc": None, "stop": False}                    # the program that runs at the moment, and: the user pressed stop
LOG = paths.LOGS / "job.log"


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")


class Stopped(BaseException):                           # not an Exception: no "carry on without this step" may catch it
    pass


def _kill(p):
    """The program and whatever it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        p.kill()


def cancel():
    if not STATE["busy"]:
        return False
    _NOW["stop"] = True
    STATE["step"] = "stopping"
    if _NOW["proc"]:
        _kill(_NOW["proc"])
    return True


def run(cmd, timeout=1800, cwd=None):
    if _NOW["stop"]:
        raise Stopped()
    log("$ " + " ".join(str(c) for c in cmd)[:300])
    r = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                         cwd=cwd, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    _NOW["proc"] = r
    try:
        out, err = r.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(r)
        raise RuntimeError(f"This step took longer than {timeout // 60} minutes and was stopped.") from None
    finally:
        _NOW["proc"] = None
    if _NOW["stop"]:
        raise Stopped()
    out = (out or "") + (err or "")
    for line in out.splitlines()[-25:]:
        if not re.search(r"^\s*\*|To make this error|Unless 'geometry|In DuckDB v2", line):
            log("  " + line)
    if r.returncode != 0:
        raise RuntimeError(out.strip().splitlines()[-1] if out.strip() else f"exit {r.returncode}")
    return out


def start(kind, fn, *args):
    with _LOCK:
        if STATE["busy"]:
            return False
        _NOW["stop"] = False
        STATE.update(busy=True, kind=kind, step="starting", started=time.time(), done=0, error="", result=None)
    if LOG.exists():                                      # keep one job back for "report a problem"
        LOG.replace(LOG.with_name("job-before.log"))
    LOG.write_text("", encoding="utf-8")

    def wrap():
        try:
            STATE["result"] = fn(*args)
        except Stopped:
            STATE["error"] = "stopped by you, what was downloaded is kept"
            log("STOPPED by the stop button")
        except Exception as e:  # noqa: BLE001 - shown on the page
            STATE["error"] = str(e)[:400]
            log("FAILED " + str(e))
        finally:
            STATE.update(busy=False, done=time.time(), step="done")
    threading.Thread(target=wrap, daemon=True).start()
    return True


def slug(lat, lon, half):
    return f"{lat:.5f}_{lon:.5f}_{int(half)}".replace("-", "m").replace(".", "p")


# ------------------------------------------------------------------------------------------ check
def check_area(lat, lon, half):
    STATE["step"] = "downloading buildings and roads"
    d = paths.DATA / slug(lat, lon, half)
    if not (d / "meta.json").exists() or not (d / "buildings.json").exists():     # a half-finished download is retried
        run([paths.PY, "-I", paths.GEN / "fetch.py", lat, lon, half, d], timeout=1200)
    STATE["step"] = "downloading streets, trees and ground heights"
    if not (d / "osm.json").exists() or not (d / "dem.tif").exists() or not (d / "parts.json").exists():
        run([paths.PY, "-I", paths.GEN / "fetch_more.py", lat, lon, half, d], timeout=2400)
    if not (d / "horizon.npz").exists():                    # the hills around the place; a map without them is fine too
        STATE["step"] = "downloading the hills on the horizon"
        try:
            run([paths.PY, "-I", paths.GEN / "horizon.py", d], timeout=600)
        except RuntimeError as e:
            log("no skyline: " + str(e)[:200])
    STATE["step"] = "checking the data"
    return {"slug": d.name, **area_stats(d, half)}


def area_stats(d, half):
    from shapely.geometry import box, shape
    from PIL import Image, ImageDraw
    meta = json.loads((d / "meta.json").read_text())
    lat0, lon0 = meta["lat"], meta["lon"]
    kx, kz = 111320 * math.cos(math.radians(lat0)), 110540.0

    def P(c):
        return ((c[0] - lon0) * kx, -(c[1] - lat0) * kz)
    area = box(-half, -half, half, half)
    bl = json.loads((d / "buildings.json").read_text())
    rd = json.loads((d / "roads.json").read_text())
    inside, heights, big, areas = 0, 0, 0, []
    S = 700 / (2 * (half + 40))
    img = Image.new("RGB", (700, 700), (236, 236, 230))
    dr = ImageDraw.Draw(img)

    def px(p):
        return (350 + p[0] * S, 350 + p[1] * S)
    for r in rd:
        g = r["g"]
        lines = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
        w = 3 if r["class"] in ("footway", "path", "cycleway", "steps", "pedestrian") else 7
        for ln in lines:
            dr.line([px(P(c)) for c in ln], fill=(95, 95, 100), width=w)
    for b in bl:
        g = b["g"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        for poly in polys:
            pts = [P(c) for c in poly[0]]
            try:
                sh = shape({"type": "Polygon", "coordinates": [pts]})
            except Exception:  # noqa: BLE001
                continue
            if area.contains(sh.centroid):
                inside += 1
                areas.append(sh.area)
                heights += 1 if b.get("height") else 0
                big += 1 if sh.area > 2500 else 0
            h = b.get("height") or 0
            dr.polygon([px(p) for p in pts], fill=(min(255, 160 + int(h * 3)), 110, 80) if h else (160, 160, 160), outline=(70, 35, 25))
    dr.rectangle([px((-half, -half)), px((half, half))], outline=(255, 90, 20), width=3)
    img.save(d / "plan.png")
    med = sorted(areas)[len(areas) // 2] if areas else 0
    verdict, why = "good", "Buildings are mapped one by one with heights."
    if inside < 5:
        verdict, why = "poor", (f"Only {inside} building{'s' if inside > 1 else ''} in this area." if inside else "No buildings are mapped here.")
    elif big / max(inside, 1) > 0.35 or med > 1500:
        verdict, why = "coarse", "Many buildings are whole-block outlines, so streets of shops would come out as one big box."
    elif heights / max(inside, 1) < 0.5:
        verdict, why = "ok", "Footprints are fine but most heights are missing (they'd be estimated)."
    return {"buildings": inside, "with_height": heights, "big_outlines": big, "median_m2": round(med),
            "roads": len(rd), "verdict": verdict, "why": why}


# ------------------------------------------------------------------------------------------ build
PRESETS = {
    "full": {"interior_floors": 4, "interior_sparse": 8, "wall_vox": 2, "tower_slab_every": 4, "furniture_total": 40000,
             "lights_total": 1500, "cars": 140},
    "lite": {"interior_floors": 1, "interior_sparse": 3, "wall_vox": 2, "tower_slab_every": 6, "furniture_total": 8000,
             "lights_total": 300, "cars": 50},
}


def estimate(stats):
    """Weight of a finished map: what gen/voxio.py weigh() read from it (graphics memory of the map itself, loading time)."""
    w = stats.get("weight") or {}
    if not w:                                                        # a scale model of an older kind, or a build before 2026-12-24
        return {"voxels_m": round((stats.get("voxels", 0) + stats.get("ground_voxels", 0)) / 1e6)}
    level = "green" if w["vram_gb"] <= 3 else "amber" if w["vram_gb"] <= 5.8 else "red"
    return {"voxels_m": w["box_m"], "pieces_k": round(w["pieces"] / 1e3, 1), "vram_gb": w["vram_gb"], "load_s": w["load_s"], "level": level}


def build_map(lat, lon, half, opts):
    if not (paths.DATA / "kit_catalog.json").exists() and not (paths.GEN / "kit_catalog.json").exists():
        raise RuntimeError("Scan your Teardown install first (Setup: pick the Teardown folder, the one with teardown.exe).")
    prof = opts.get("profile", "full")
    if prof not in ("full", "lite", "custom"):
        prof = "full"
    base_ = re.sub(r"[^a-z0-9_]", "", ("tdmaps_" + opts.get("name", "map")).lower().replace(" ", "_"))[:34]
    name = base_ + ("_lite" if prof == "lite" else "")          # cut the base, never the _lite (it overwrote the full map)
    scale = int(opts.get("scale") or 1)
    vexag = min(3.0, max(1.0, float(opts.get("vexag") or 1)))
    check_area(lat, lon, half * scale)                      # data for the REAL area the map covers
    d = paths.DATA / slug(lat, lon, half * scale)
    out_root = paths.BUILDS / name
    out_root.mkdir(parents=True, exist_ok=True)
    budget = dict(PRESETS["lite" if prof == "lite" else "full"])
    if prof == "custom":
        for k in budget:
            if k in opts:
                budget[k] = int(opts[k])
    toggles = {k: bool(opts.get(k, True)) for k in ("lamps", "trees", "props", "markings", "crosswalks", "water", "terrain",
                                                     "real_materials", "business_interiors", "street_life", "gardens", "roadworks",
                                                     "sounds", "backdrop", "skyline", "railway")}
    if opts.get("richness") in ("light", "normal", "rich"):
        toggles["richness"] = opts["richness"]
    toggles["height_cap"] = float(opts.get("height_cap", 0) or 0)
    toggles["weather"] = opts.get("weather", "sunny")
    toggles["war"] = max(0.0, min(1.0, float(opts.get("war", 0) or 0)))
    toggles["season"] = opts.get("season") if opts.get("season") in ("summer", "autumn", "winter") else "summer"
    toggles["hills"] = opts.get("hills") if opts.get("hills") in ("gentle", "real", "flat") else "gentle"
    toggles["terrain"] = toggles["hills"] != "flat"
    budget["cars"] = int(opts.get("cars", budget["cars"]))
    import sys
    sys.path.insert(0, str(paths.GEN))
    import detail
    target = opts.get("target") if opts.get("target") in detail.LIMITS["targets"] else "mid"
    aoi = opts.get("aoi") or None
    B = detail.buildings_of(str(d), half * scale, aoi, pins=set(opts.get("pins") or []))
    detail.SHAPE["frac"] = detail.shape_frac(str(d), half * scale, aoi)
    detail.RELIEF["m"] = detail.terrain_relief(str(d), half * scale, toggles["hills"] if vexag <= 1 else "real", scale=scale)
    hc = float(opts.get("height_cap", 0) or 0)
    prof_ = dict(detail.DEFAULT_PROF, **{k: v for k, v in budget.items() if k in detail.DEFAULT_PROF})   # custom floors count
    rings = opts.get("rings") or detail.plan(B, half, target, prof=prof_, height_cap=hc, scale=scale, vexag=vexag)["rings"]
    planned = detail.evaluate(B, half, rings, target, prof=prof_, height_cap=hc, scale=scale, vexag=vexag)
    rings = planned["rings"]
    if not planned.get("fits", True) and not opts.get("force_heavy"):
        raise RuntimeError(f"Too heavy for the chosen PC: about {planned['vram_gb']} of {planned['vram_cap_gb']} GB graphics memory, "
                           f"{planned.get('ram_gb')} of {planned.get('ram_cap_gb')} GB RAM, {planned['objects_k']}k objects "
                           f"(load {planned['load_pct']}%). Pick a smaller area, lower detail rings or a height cap. "
                           f"({planned.get('estimate', '')})")
    log(f"rings {rings} -> ~{planned['voxels_m']}M voxels, {planned['objects_k']}k objects (budget {planned['budget_voxels_m']}M)")
    cfg = {"data_dir": str(d), "half": half, "out_dir": str(out_root / name), "seed": int(opts.get("seed", 7)),
           "rings": rings, "target": target, "scale": scale, "vexag": vexag, "pins": list(opts.get("pins") or [])[:500], "aoi_lonlat": aoi,
           "profile": "lite" if prof == "lite" else "full", "budget": budget, "opts": toggles,
           "title": opts.get("title") or name, "description": "Local build. Never upload.", "lights_per_building": 40,
           "author": re.sub(r"[\r\n=]", " ", str(opts.get("author") or paths.AUTHOR or "Unknown"))[:40].strip() or "Unknown",
           "lat": lat, "lon": lon}
    (out_root / "config.json").write_text(json.dumps(cfg, indent=1))
    STATE["step"] = "generating the map (terrain, streets, buildings, interiors, street life)"
    out = run([paths.PY, "-I", paths.GEN / "v2_build.py", out_root / "config.json"], timeout=3600)
    stats = json.loads(out.strip().splitlines()[-1])
    STATE["step"] = "checking every part"
    lint = run([paths.PY, "-I", paths.GEN / "lint_level.py", out_root / name], timeout=900)
    STATE["step"] = "drawing the preview"
    try:
        run([paths.PY, "-I", paths.GEN / "render_preview.py", out_root / name, out_root / "aerial.png", "0.5" if half > 150 else "0.2", "se"], timeout=2400)
    except RuntimeError as e:
        log("preview failed: " + str(e))
    info = {"name": name, "built": time.strftime("%Y-%m-%d %H:%M"), "stats": stats, "lint": lint.strip().splitlines()[-2:],
            "lat": lat, "lon": lon, "half": half, "settings": {"profile": prof, **budget, **toggles}, "weight": estimate(stats),
            "rings": rings, "target": target, "plan": planned, "scale": scale}
    (out_root / "build.json").write_text(json.dumps(info, indent=1))
    return info


def build_series(series, items):
    """Several maps in a row with matching names (<series>_01, _02 ...). One failure doesn't stop the rest."""
    base = re.sub(r"[^a-z0-9_]", "", series.lower().replace(" ", "_"))[:24] or "series"
    done, failed = [], []
    used = {d.name for d in paths.BUILDS.glob(f"tdmaps_{base}_*")}   # never overwrite an earlier series of the same name
    start = 1
    while any(n_.startswith(f"tdmaps_{base}_{start:02d}") for n_ in used):
        start += 1
    for k, it in enumerate(items, start):
        opts = dict(it.get("opts") or {})
        opts["name"] = f"{base}_{k:02d}"
        STATE["step"] = f"series {k}/{len(items)}: {opts.get('title', opts['name'])}"
        log(STATE["step"])
        try:
            build_map(float(it["lat"]), float(it["lon"]), float(it["half"]), opts)
            done.append(opts["name"])
        except Exception as e:  # noqa: BLE001
            log(f"series {k} failed: {e}")
            failed.append({"name": opts["name"], "error": str(e)[:200]})
    return {"series": base, "built": done, "failed": failed}


# Workshop rules: no real brands, logos or trademarked landmark names in what we publish. Names from the map data never
# reach the map files; the title is typed by the user, so it is checked here. Extend the list as new cases come up.
BRANDS = re.compile(r"starbucks|mcdonald|coca[- ]?cola|pepsi|nike|adidas|amazon|google|microsoft|apple|walmart|target\b|"
                    r"costco|t-?mobile|lumen field|space needle|safeco|climate pledge|chase center|disney|marvel|nintendo|"
                    r"sony|tesla|boeing|ford\b|toyota|honda|shell\b|chevron|7-?eleven|subway\b|burger king|kfc|"
                    r"empire state|eiffel|statue of liberty|golden gate|hollywood sign", re.I)


def export_workshop(name):
    if not re.match(r"^tdmaps_[a-z0-9_]{1,40}$", str(name)):
        raise ValueError("bad build name")
    """A Workshop-ready copy: our files only, info.txt with the credit, preview.jpg <= 1 MB, publishing steps.
    Never uploads; the author publishes from Teardown's Mod Manager."""
    import shutil
    from PIL import Image
    root = paths.BUILDS / name
    src = root / name
    info = json.loads((root / "build.json").read_text())
    dst = paths.BASE / "exports" / name
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("*.tar", "_lint*"))
    title = info.get("settings", {}).get("title") or json.loads((root / "config.json").read_text()).get("title", name)
    hit = BRANDS.search(title or "")
    if hit:
        raise RuntimeError(f"The title names a brand or landmark ('{hit.group(0)}'). Workshop rules: no real brands or "
                           "trademarked landmark names. Rename the map and export again.")
    cfg = json.loads((root / "config.json").read_text())
    credit = sources.short(cfg["data_dir"], float(cfg.get("lat") or 0), float(cfg.get("lon") or 0), (cfg.get("opts") or {}).get("skyline", True))
    author = json.loads((root / "config.json").read_text()).get("author") or paths.AUTHOR or "Unknown"
    (dst / "info.txt").write_text(f"name = {title}\nauthor = {author}\ndescription = Real streets, buildings and terrain. {credit}\n"
                                  f"tags = Map\nversion = 2\n", encoding="utf-8")
    if (root / "aerial.png").exists():
        im = Image.open(root / "aerial.png").convert("RGB")
        im.thumbnail((1280, 720))
        q = 88
        while True:
            im.save(dst / "preview.jpg", quality=q)
            if (dst / "preview.jpg").stat().st_size <= 1_000_000 or q < 40:
                break
            q -= 8
    (dst / "PUBLISH-STEPS.txt").write_text(
        "1. Press 'install into teardown' in the tool, or copy this folder to Documents\\Teardown\\mods.\n"
        "2. Play it once from start to end before you show it to anybody.\n"
        "3. Look at it with the Workshop's rules in mind: no real brand, shop or company names, no logos, no famous protected\n"
        "   landmarks in the title, the pictures or the text; leave out schools, places of worship, hospitals and places where people died.\n"
        "4. Keep the credit for the map data in the description (it is in info.txt already) and CREDITS.txt in the folder.\n"
        "5. Teardown > Mod Manager > Local files > this map > Publish. Tag: Map.\n", encoding="utf-8")
    mb = round(sum(f.stat().st_size for f in dst.rglob("*") if f.is_file()) / 1e6, 1)
    return {"exported": str(dst), "mb": mb}


def list_builds():
    out = []
    for b in sorted(paths.BUILDS.glob("*/build.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        info = json.loads(b.read_text())
        info["tests"] = test_results(info["name"])
        out.append(info)
    return out


# ------------------------------------------------------------------------------------------ PC test
try:                                    # developer-only (copy to the gaming PC + bench); not in the public copy
    from .pc_private import test_on_pc
except ImportError:
    def test_on_pc(name):
        raise RuntimeError("In-game PC tests are a developer feature.")


def test_results(name):
    res = []
    for d in sorted(paths.RESULTS.glob(f"{name}-*"), reverse=True):
        r = {"run": d.name, "shots": sorted(p.name for p in d.glob("vp*.jpg"))}
        bj = d / "bench.json"
        if bj.exists():
            r.update({k: v for k, v in json.loads(bj.read_text(encoding="utf-8-sig")).items() if k != "run"})
        nx = d / "numbers.xml"
        if nx.exists() and nx.stat().st_size > 10:
            try:
                txt = nx.read_text(encoding="utf-8-sig")
                root = ET.fromstring("<r>" + re.sub(r"<\?xml[^>]*>", "", txt) + "</r>")
                vps = []
                for i in range(1, 7):
                    el = root.find(f".//vp{i}")
                    if el is None:
                        continue
                    g = {c.tag: c.get("value") for c in el}
                    vps.append({"name": g.get("name"), "fps": int(g.get("fps_x10", 0)) / 10, "worst_ms": int(g.get("worst_ms", 0)),
                                "slow_pct": int(g.get("slow_pct", 0))})
                r["viewpoints"] = vps
            except ET.ParseError:
                r["viewpoints"] = []
        log_ = d / "run.log"
        if log_.exists():
            r["log_tail"] = log_.read_text(encoding="utf-8-sig", errors="ignore").splitlines()[-4:]
        res.append(r)
    return res
