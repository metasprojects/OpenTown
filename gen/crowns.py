"""No tree or bush may touch a house: in the game one touching leaf holds a whole house up when its ground floor is gone
(seen in Seattle on 2026-12-24: a house hung in the air on the crown of a street tree).

    measure(<Teardown's data/built-in>) -> {file: [[x, z], ...]}      outline of each tree and bush from above, in voxels; kit_scan.py
                                                                       writes it to data/kit_trees.json on the player's computer
    off_walls([xml], [house outlines], seed) -> [xml], {"turned", "smaller", "gone"}
"""
import json
import math
import random
import re
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import MultiPoint, Point, Polygon
from shapely.strtree import STRtree

HERE = Path(__file__).resolve().parent
AIR = 0.4                                                    # m between a leaf and the wall: cornices and window sills stick out
LINE = re.compile(r'<vox pos="(-?[\d.]+) (-?[\d.]+) (-?[\d.]+)" rot="0 (-?[\d.]+) 0" file="(BUILT-IN/vox/nature/(tree|bush)/(\w+)\.vox)"/>')
SMALLER = {"tree": ("tree_medium", "tree_birch", "tree_small", "tree1", "tree6"), "bush": tuple(f"bush{i}" for i in range(1, 8))}


def measure(builtin):
    import kit_front
    out = {}
    for f in sorted(Path(builtin).glob("vox/nature/tree/*.vox")) + sorted(Path(builtin).glob("vox/nature/bush/*.vox")):
        pts = []
        try:
            models = kit_front.read_vox(f)
        except Exception:  # noqa: BLE001
            continue
        for _, g, t in models:
            sx, _, sz = g.shape
            t = t if t is not None and len(models) > 1 else (0, 0, 0)
            p = np.argwhere(g.any(1)) - np.array([sx // 2 - t[0], sz - sz // 2 + t[1]])
            pts += [tuple(int(v) for v in q + d) for q in p for d in ((0, 0), (1, 0), (0, 1), (1, 1))]
        if pts:
            h = MultiPoint(pts).convex_hull
            if h.geom_type == "Polygon":
                out[f"BUILT-IN/vox/nature/{f.parent.name}/{f.name}"] = [[int(x), int(z)] for x, z in list(h.exterior.coords)[:-1]]
    return out


def outlines():
    for f in (HERE.parent / "data" / "kit_trees.json", HERE / "kit_trees.json"):
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
    return {}


def _round(kind):
    r = 34 if kind == "tree" else 11                          # not measured yet: as wide as the usual ones
    return [[r * math.cos(a), r * math.sin(a)] for a in np.linspace(0, 2 * math.pi, 16, endpoint=False)]


def off_walls(xml, houses, seed=0):
    known, tree, rnd = outlines(), STRtree(houses) if houses else None, random.Random(seed)
    n = {"turned": 0, "smaller": 0, "gone": 0}
    if tree is None:
        return xml, n

    def free(file, kind, x, z, yaw):
        a, p = math.radians(yaw), np.array(known.get(file) or _round(kind), float) * 0.1
        g = Polygon(np.c_[x + p[:, 0] * math.cos(a) + p[:, 1] * math.sin(a), z - p[:, 0] * math.sin(a) + p[:, 1] * math.cos(a)])
        return not len(tree.query(g, predicate="dwithin", distance=AIR))

    def one(m):
        x, y, z, yaw, file, kind, name = float(m[1]), m[2], float(m[3]), float(m[4]), m[5], m[6], m[7]
        if "stump" in name or free(file, kind, x, z, yaw):
            return m[0]
        turns = [rnd.uniform(0, 360) for _ in range(12)]
        cold = "_winter" if name.endswith("_winter") else ""
        others = [f"BUILT-IN/vox/nature/{kind}/{s}{cold}.vox" for s in SMALLER[kind]]
        others = sorted((f for f in others if f in known or not known), key=lambda f: -max((math.hypot(*q) for q in known.get(f, [[0, 0]]))))
        for what, files in (("turned", [file]), ("smaller", others)):
            for f in files:
                for t in turns:
                    if free(f, kind, x, z, t):
                        n[what] += 1
                        return f'<vox pos="{m[1]} {y} {m[3]}" rot="0 {t:.0f} 0" file="{f}"/>'
        n["gone"] += 1
        return ""

    out = [LINE.sub(one, s) for s in xml]
    return [s for s in out if s.strip()], n
