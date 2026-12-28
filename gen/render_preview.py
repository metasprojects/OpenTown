"""Deck-side preview of a generated level (no game needed): replays every building voxscript's ops into voxels,
adds the ground tiles, simple trees/cars/lamps, and draws an aerial view with a z-buffer.

Usage: python -I render_preview.py <mod_dir> <out.png> [res_m=0.2] [view=se|sw|ne|nw] [focus_x focus_z radius]
Built-in windows, doors and furniture are not drawn (they are game assets); openings show as holes.
"""
import math
import re
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from PIL import Image

WALL_COL = {"brick.vox": (150, 72, 56), "brick_aged.vox": (138, 78, 62), "brick_aged_dirty.vox": (118, 72, 58),
            "stone_gray_light.vox": (172, 170, 164), "plaster_cracked_white.vox": (214, 208, 198),
            "concrete_white_cinderblocks.vox": (192, 190, 182)}


def brush_color(entry):
    if entry.startswith("mat:"):
        r, g, b = entry.split(":")[2:5]
        return tuple(int(float(v) * 255) for v in (r, g, b))
    name = entry.split("/")[-1].split(":")[0]
    if "outerwall" in entry:
        return WALL_COL.get(name, (160, 90, 70))
    if "innerwall" in entry:
        return (222, 218, 205)
    if "floor" in entry:
        return (150, 108, 70) if "wood" in name else (205, 205, 200) if "ceramic" in name else (128, 128, 124)
    if "roof" in entry:
        return (120, 120, 118)
    return (140, 140, 140)


def ry_apply(ry, x, z):
    a = math.radians(ry)
    return x * math.cos(a) + z * math.sin(a), -x * math.sin(a) + z * math.cos(a)


def run_ops(brushes, ops, res):
    cols = [brush_color(b) for b in brushes.split(";")]
    boxes = []                          # (x0,y0,z0,x1,y1,z1, color or None) in building-local voxels
    tok = ops.split()
    i, org, ry, col = 0, (0, 0, 0), 0, None
    while i < len(tok):
        c = tok[i]
        if c == "V":
            org = tuple(float(v) for v in tok[i + 1:i + 4]); ry = float(tok[i + 4]); i += 5
        elif c == "M":
            k = int(tok[i + 1]); col = None if k == 0 else cols[k - 1]; i += 2
        elif c == "B":
            x0, y0, z0, x1, y1, z1 = (float(v) for v in tok[i + 1:i + 7]); i += 7
            pts = [ry_apply(ry, x, z) for x in (x0, x1) for z in (z0, z1)]
            xs = [org[0] + p[0] for p in pts]; zs = [org[2] + p[1] for p in pts]
            boxes.append((min(xs), org[1] + y0, min(zs), max(xs), org[1] + y1, max(zs), col))
        else:
            i += 1
    if not boxes:
        return None
    s = res / 0.1
    mx = max(b[3] for b in boxes); my = max(b[4] for b in boxes); mz = max(b[5] for b in boxes)
    nx, ny, nz = int(math.ceil(mx / s)) + 1, int(math.ceil(my / s)) + 1, int(math.ceil(mz / s)) + 1
    grid = np.zeros((nx, ny, nz), np.int32)
    palette = [None]
    for (x0, y0, z0, x1, y1, z1, col) in boxes:
        a0, b0, c0 = int(round(x0 / s)), int(round(y0 / s)), int(round(z0 / s))
        a1, b1, c1 = max(a0 + 1, int(round(x1 / s))), max(b0 + 1, int(round(y1 / s))), max(c0 + 1, int(round(z1 / s)))
        if col is None:
            grid[a0:a1, b0:b1, c0:c1] = 0
        else:
            if col not in palette:
                palette.append(col)
            grid[a0:a1, b0:b1, c0:c1] = palette.index(col)
    return grid, palette, s


def read_vox_points(path):
    buf = Path(path).read_bytes()
    p, out_size, pts, pal = 20, None, None, None
    while p + 12 <= len(buf):
        cid = buf[p:p + 4]; n, m = struct.unpack_from("<ii", buf, p + 4); q = p + 12
        if cid == b"SIZE":
            out_size = struct.unpack_from("<iii", buf, q)
        elif cid == b"XYZI":
            k = struct.unpack_from("<i", buf, q)[0]
            pts = np.frombuffer(buf, np.uint8, k * 4, q + 4).reshape(-1, 4)
        elif cid == b"RGBA":
            pal = np.frombuffer(buf, np.uint8, 1024, q).reshape(256, 4)[:, :3]
        p = q + n + m
    return out_size, pts, pal


def main():
    mod, out = Path(sys.argv[1]), sys.argv[2]
    res = float(sys.argv[3]) if len(sys.argv) > 3 else 0.2
    view = sys.argv[4] if len(sys.argv) > 4 else "se"
    focus = tuple(float(v) for v in sys.argv[5:8]) if len(sys.argv) > 7 else None
    root = ET.parse(mod / "main.xml").getroot()
    P, C = [], []                                       # world points (x, y, z) and colours
    BP, BC = [], []                                     # building points as numpy chunks
    # ground: top voxel of each column, sampled at the preview resolution
    for el in root.iter("vox"):
        f = el.get("file", "")
        if f.startswith(("MOD/vox/ground_", "MOD/vox/g_", "MOD/vox/s_", "MOD/vox/pier_")):   # s_ = road strips
            (sx, sy, sz), pts, pal = read_vox_points(mod / f[4:])
            cx, py, cz = (float(v) for v in el.get("pos").split())
            vs = 0.1 * float(el.get("scale", 1))             # coarse ground rings use scale 2 or 5
            st = max(1, int(round(res / vs)))
            pts = pts[(pts[:, 0] % st == 0) & (pts[:, 1] % st == 0)]
            top = {}
            for x, y, z, c in pts:
                if (x, y) not in top or z > top[(x, y)][0]:
                    top[(x, y)] = (z, c)
            for (x, y), (z, c) in top.items():
                wx = cx - sx / 2 * vs + (x + 0.5) * vs
                wz = cz + sy / 2 * vs - (y + 0.5) * vs
                P.append((wx, py + (z + 1) * vs, wz)); C.append(tuple(int(v) for v in pal[c - 1]))
    # buildings
    for el in root.iter("voxscript"):
        pr = el.find("parameters")
        r = run_ops(pr.get("brushes"), pr.get("ops"), res)
        if not r:
            continue
        grid, palette, s = r
        ox, oy, oz = (float(v) for v in el.get("pos").split())
        a = float(el.get("rot").split()[1])
        xs, ys, zs = np.nonzero(grid)
        lx, lz = (xs + 0.5) * s * 0.1, (zs + 0.5) * s * 0.1
        ar = math.radians(a)
        wx = ox + lx * math.cos(ar) + lz * math.sin(ar)
        wz = oz - lx * math.sin(ar) + lz * math.cos(ar)
        wy = oy + (ys + 0.5) * s * 0.1
        cols = np.array(palette[1:], np.int32)[grid[xs, ys, zs] - 1]
        if focus:
            k = (np.abs(wx - focus[0]) < focus[2]) & (np.abs(wz - focus[1]) < focus[2])
            wx, wy, wz, cols = wx[k], wy[k], wz[k], cols[k]
        BP.append(np.stack([wx, wy, wz], 1).astype(np.float32)); BC.append(cols.astype(np.uint8))
    # far blocks: 50 cm voxel models (vox scale 5), pivot at the bottom centre, MV y = local -z
    for el in root.iter("vox"):
        f = el.get("file", "")
        if not f.startswith(("MOD/vox/far_", "MOD/vox/mini_", "MOD/vox/lib/", "MOD/vox/rubble_", "MOD/vox/bridge_",
                             "MOD/vox/pillar_", "MOD/vox/nar")):
            continue
        (sx, sy, sz), pts, pal = read_vox_points(mod / f[4:])
        vs = 0.1 * float(el.get("scale", 1))
        st = max(1, int(round(res / vs)))                 # thin out to the preview resolution (big maps)
        if st > 1 and pts is not None and len(pts):
            pts = pts[(pts[:, 0] % st == 0) & (pts[:, 1] % st == 0) & (pts[:, 2] % st == 0)]
            if not len(pts):
                continue
        cx, py, cz = (float(v) for v in el.get("pos").split())
        ar = math.radians(float((el.get("rot") or "0 0 0").split()[1]))
        x = pts[:, 0].astype(np.float32); y = pts[:, 1].astype(np.float32); z = pts[:, 2].astype(np.float32)
        lx = (x + 0.5 - sx / 2) * vs
        lz = -(y + 0.5 - sy / 2) * vs
        wx = cx + lx * math.cos(ar) + lz * math.sin(ar)
        wz = cz - lx * math.sin(ar) + lz * math.cos(ar)
        wy = py + (z + 0.5) * vs
        BP.append(np.stack([wx, wy, wz], 1).astype(np.float32)); BC.append(pal[pts[:, 3].astype(np.int32) - 1].astype(np.uint8))
    # simple stand-ins: trees (green blobs), cars (boxes), lamps (poles)
    rng = np.random.default_rng(0)
    for el in root.iter():
        f = el.get("file", "")
        if "nature/tree" in f or "prefab/vehicle" in f or "floor_lamppost" in f:
            x, y, z = (float(v) for v in el.get("pos").split())
            if "tree" in f:
                for _ in range(500):
                    d = rng.normal(0, 1.1, 3)
                    P.append((x + d[0], y + 4.2 + d[1] * 0.8, z + d[2])); C.append((70 + int(rng.integers(0, 30)), 115, 55))
                for k in range(15):
                    P.append((x, y + k * 0.2, z)); C.append((90, 70, 50))
            elif "vehicle" in f:
                a = math.radians(float(el.get("rot").split()[1]))
                col = tuple(int(v) for v in rng.integers(60, 220, 3))
                for u in np.arange(-2.1, 2.1, res):
                    for w in np.arange(-0.9, 0.9, res):
                        for h in np.arange(0.2, 1.5, res):
                            P.append((x + u * math.cos(a) + w * math.sin(a), y + h, z - u * math.sin(a) + w * math.cos(a))); C.append(col)
            else:
                for k in range(20):
                    P.append((x, y + k * 0.2, z)); C.append((40, 40, 45))
    P = np.concatenate([np.array(P, np.float32).reshape(-1, 3)] + BP); C = np.concatenate([np.array(C, np.uint8).reshape(-1, 3)] + BC)
    if focus:
        fx, fz, fr = focus
        keep = (np.abs(P[:, 0] - fx) < fr) & (np.abs(P[:, 2] - fz) < fr)
        P, C = P[keep], C[keep]
    # camera: from the chosen corner, 35 degrees down
    sxs = {"se": (1, 1), "sw": (-1, 1), "ne": (1, -1), "nw": (-1, -1)}[view]
    d = np.array([-sxs[0], -0.85, -sxs[1]], np.float32); d /= np.linalg.norm(d)
    up = np.array([0, 1, 0], np.float32)
    right = np.cross(d, up); right /= np.linalg.norm(right)
    up2 = np.cross(right, d)
    u = P @ right; v = P @ up2; depth = P @ d
    span = max(u.max() - u.min(), v.max() - v.min())
    W = 1800
    scale = W / span
    px = ((u - u.min()) * scale).astype(np.int32)
    py = ((v.max() - v) * scale).astype(np.int32)
    Hh = py.max() + 3
    img = np.full((Hh, W + 3, 3), (205, 214, 222), np.uint8)
    zb = np.full((Hh, W + 3), np.inf, np.float32)
    rad = max(1, int(math.ceil(res * scale * 0.75)))
    # exact z-buffer: for every splat offset keep the nearest point per pixel, then merge passes by depth
    shade = np.clip(1.0 - 0.0035 * (P[:, 1].max() - P[:, 1]), 0.7, 1.0)
    cols = (C * shade[:, None]).astype(np.uint8)
    Wd = W + 3
    for dy in range(rad):
        for dx in range(rad):
            idx = (py + dy) * Wd + (px + dx)
            o = np.lexsort((depth, idx))
            first = np.ones(len(o), bool)
            first[1:] = idx[o][1:] != idx[o][:-1]
            sel = o[first]
            pi = idx[sel]
            yy, xx = pi // Wd, pi % Wd
            closer = depth[sel] < zb[yy, xx]
            zb[yy[closer], xx[closer]] = depth[sel][closer]
            img[yy[closer], xx[closer]] = cols[sel][closer]
    Image.fromarray(img).save(out)
    print(out, img.shape, len(P), "points")


if __name__ == "__main__":
    main()
