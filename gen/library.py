"""The tool's own CC0 voxel library (assets/library, built by voxelize.py from Kenney + Quaternius packs).

Generators ask for an item by category; every item used is copied into the map (MOD/vox/lib/...), so players need
nothing else. A model's pivot is its bottom centre; its long side runs along local x, its front faces local +z
(the glTF front, -z in glTF = +y in MagicaVoxel = local -z... see FRONT_FLIP)."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "assets" / "library"
_DATA = None
USED = {}                      # library file -> map path


def data():
    global _DATA
    if _DATA is None:
        f = ROOT / "library.json"
        _DATA = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"items": [], "packs": {}}
    return _DATA


def items(category):
    return [it for it in data()["items"] if it["category"] == category]


def pick(category, rnd, contains=None):
    c = items(category)
    if contains:
        c = [it for it in c if contains in it["file"]] or c
    return rnd.choice(c) if c else None


def use(item):
    """Register an item for copying into the map; returns its MOD path."""
    p = "MOD/vox/lib/" + item["file"].replace("/", "__")
    USED[item["file"]] = p
    return p


COARSE = {}                    # (library file, factor) -> map path of a coarsened copy
CREDITED = set()               # library files used only as coarse copies (still credited)
COARSE_DIR = Path(__file__).resolve().parents[1] / "data" / "_lib_coarse"


def _read_vox(path):
    """(array [MV x, MV y, MV z] of palette indices, palette {i: (r, g, b)}) of a single-model .vox."""
    import struct
    import numpy as np
    b = Path(path).read_bytes()
    size = xyz = None
    pal = {}
    stack = [(8, len(b))]
    while stack:
        i, end = stack.pop()
        while i + 12 <= end:
            cid = b[i:i + 4]
            n, m = struct.unpack("<ii", b[i + 4:i + 12])
            body = i + 12
            if cid == b"MAIN":
                stack.append((body + n, body + n + m))
            elif cid == b"SIZE" and size is None:
                size = struct.unpack("<iii", b[body:body + 12])
            elif cid == b"XYZI" and xyz is None:
                k = struct.unpack("<i", b[body:body + 4])[0]
                xyz = np.frombuffer(b[body + 4:body + 4 + 4 * k], np.uint8).reshape(-1, 4)
            elif cid == b"RGBA":
                for j in range(255):
                    r, g, bb, _ = b[body + 4 * j:body + 4 * j + 4]
                    pal[j + 1] = (r, g, bb)
            i = body + n + m
    arr = np.zeros(size, np.uint8)
    arr[xyz[:, 0], xyz[:, 1], xyz[:, 2]] = xyz[:, 3]
    return arr, pal


def solid_copy(item, f):
    """A copy of the item f times its size, in 10 cm voxels again: the game gives no body to a model drawn with a scale (cars in
    miniatures and small bushes were pictures you could walk through). Kept for the next build."""
    import numpy as np
    import voxio
    f = round(f * 40) / 40 if f > 0.3 else round(f, 2)
    key = (item["file"], f)
    if key in COARSE:
        return COARSE[key]
    COARSE_DIR.mkdir(parents=True, exist_ok=True)
    name = item["file"].replace("/", "__").replace(".vox", f"__s{round(f * 1000)}.vox")
    if not (COARSE_DIR / name).exists():
        arr, pal = _read_vox(ROOT / item["file"])
        at = np.argwhere(arr)
        lo = at.min(0)
        arr = arr[tuple(slice(l_, h_ + 1) for l_, h_ in zip(lo, at.max(0)))]
        n = np.maximum(1, np.ceil(np.array(arr.shape) * f - 1e-6).astype(int))
        if f > 1:
            q = [np.minimum(((np.arange(m) + 0.5) / f).astype(int), k - 1) for m, k in zip(n, arr.shape)]
            out = arr[np.ix_(*q)]
        else:
            q = [np.minimum(((np.arange(k) + 0.5) * f).astype(int), m - 1) for m, k in zip(n, arr.shape)]
            room = np.einsum("i,j,k->ijk", *(np.bincount(v, minlength=m) for v, m in zip(q, n)))
            on = np.argwhere(arr)
            cell = np.ravel_multi_index([q[ax][on[:, ax]] for ax in range(3)], n)
            got = np.bincount(cell, minlength=int(n.prod())).reshape(n)
            keep = got * 4 >= room                                        # a quarter full or more
            keep[:, :, 0] |= got[:, :, 0] > 0                             # never lose the wheels or the trunk's foot
            pair, many = np.unique(cell * 256 + arr[tuple(on.T)], return_counts=True)
            order = np.argsort(many, kind="stable")                       # the commonest colour of each cell is written last
            out = np.zeros(int(n.prod()), np.uint8)
            out[pair[order] // 256] = pair[order] % 256
            out = np.where(keep, out.reshape(n), 0).astype(np.uint8)
        if out.shape[0] % 2 or out.shape[1] % 2:          # even footprint: an odd model's centre is half a voxel off
            out = np.pad(out, ((0, out.shape[0] % 2), (0, out.shape[1] % 2), (0, 0)))
        voxio.write_vox_array(COARSE_DIR / name, out, pal)
    COARSE[key] = "MOD/vox/lib/" + name
    CREDITED.add(item["file"])
    return COARSE[key]


def long_yaw(item, dx, dz):
    """Yaw that lays the item's long side along the direction (dx, dz). Library models don't record a front, so
    cars, buses and barricades go by the footprint's long side."""
    import math
    sx, sy = (item.get("size_m") or [1, 1, 1])[:2]
    yaw = math.degrees(math.atan2(dx, dz))           # local +z along the direction
    return yaw + (90.0 if sx > sy * 1.15 else 0.0)   # long side is local x: turn it onto the direction


def face_yaw(item, p, q):
    """Yaw that shows the item's broad side to q. A sign plate is thin along local x, so turning +z to q (as for
    most props) showed it edge-on."""
    import math
    sx, sy = (item.get("size_m") or [1, 1, 1])[:2]
    yaw = math.degrees(math.atan2(q.x - p.x, q.y - p.y))
    return yaw - 90.0 if sx < sy * 0.6 else yaw


def xml(item, x, y, z, yaw=0.0, scale=1.0, extra=""):
    path = use(item) if abs(scale - 1.0) < 0.02 else solid_copy(item, scale)
    return f'<vox pos="{x:.2f} {y:.2f} {z:.2f}" rot="0 {yaw % 360:.1f} 0" file="{path}"{extra}/>'


def _calm(path):
    """Tree models from the free packs are toy-bright (lime crowns, orange trunks): deepen and mute them in the copy."""
    b = bytearray(path.read_bytes())
    i = b.find(b"RGBA")
    if i < 0:
        return
    for k in range(i + 12, i + 12 + 1020, 4):
        r, g, bl = b[k], b[k + 1], b[k + 2]
        m = (r + g + bl) / 3
        if g > 1.15 * max(r, bl):                               # leaves
            r, g, bl = (0.78 * (m + 0.62 * (v - m)) for v in (r, g, bl))
            r *= 1.12
        elif r > 1.25 * bl and r > g:                           # trunk
            r, g, bl = (0.72 * (m + 0.55 * (v - m)) for v in (r, g, bl))
        b[k], b[k + 1], b[k + 2] = (max(0, min(255, int(v))) for v in (r, g, bl))
    path.write_bytes(bytes(b))


def copy_used(out_vox_dir):
    d = Path(out_vox_dir) / "lib"
    d.mkdir(parents=True, exist_ok=True)
    trees = {it["file"] for it in data()["items"] if it["category"].startswith("tree")}
    for f, mp in USED.items():
        shutil.copyfile(ROOT / f, d / mp.split("/")[-1])
        if f in trees:
            _calm(d / mp.split("/")[-1])
    for (f, _k), mp in COARSE.items():
        shutil.copyfile(COARSE_DIR / mp.split("/")[-1], d / mp.split("/")[-1])
        if f in trees:
            _calm(d / mp.split("/")[-1])
    return len(USED) + len(COARSE)


def credits():
    """Credit line for info.txt / the Workshop description (CC0 needs none, Meta gives it anyway)."""
    packs = {it["pack"] for it in data()["items"] if it["file"] in USED or it["file"] in CREDITED}
    authors = sorted({data()["packs"][p]["author"].split(" (")[0] for p in packs if p in data()["packs"]})
    return ("Props from CC0 packs by " + " and ".join(authors) + ".") if authors else ""
