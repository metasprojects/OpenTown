"""3D models (glTF / GLB / OBJ) -> Teardown .vox props, for the tool's own CC0 asset library.

Each model is scaled to a real size (its category's target), sampled densely on its surface (colours from its
texture or material), binned into 10 cm voxels, filled solid when closed, and coloured with Teardown's material
palette ranges, so every voxel breaks like what it is (glass, wood, metal, masonry, plastic, foliage...).
Axes: glTF is y-up with -z forward; MagicaVoxel is z-up with +y = world -z.

    voxelize.py MANIFEST OUT_DIR     (see assets/manifest.json)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import trimesh
from scipy import ndimage
from scipy.cluster.vq import kmeans2

sys.path.insert(0, str(Path(__file__).resolve().parent))
from voxio import write_vox_array  # noqa: E402

# Teardown palette index ranges per material (first index, size)
MAT_RANGE = {"glass": (1, 8), "foliage": (9, 16), "dirt": (25, 16), "rock": (41, 16), "wood": (57, 16),
             "masonry": (73, 32), "plaster": (105, 16), "metal": (121, 16), "heavymetal": (137, 16),
             "plastic": (153, 16), "hardmetal": (169, 8), "hardmasonry": (177, 8)}
NAME_MAT = [(r"glass|window|windshield|lens|screen", "glass"), (r"leaf|leaves|foliage|grass|bush|hedge", "foliage"),
            (r"wood|plank|bark|trunk|log|pallet|crate", "wood"), (r"tire|tyre|rubber|plastic|cushion|fabric|seat", "plastic"),
            (r"brick|concrete|stone|cement|mortar|plaster|tile", "masonry"),
            (r"metal|steel|iron|chrome|rim|alu|pipe|rail", "metal")]


def material_for(name, default):
    n = (name or "").lower()
    for pat, mat in NAME_MAT:
        if re.search(pat, n):
            return mat
    return default


def load(path):
    s = trimesh.load(str(path), force="scene")
    meshes = []
    for node in s.graph.nodes_geometry:
        T, gname = s.graph[node]
        g = s.geometry[gname]
        if not isinstance(g, trimesh.Trimesh) or len(g.faces) == 0:
            continue
        m = g.copy()
        m.apply_transform(T)
        try:                                              # texture sampled at each vertex, averaged per face
            vc = np.asarray(m.visual.to_color().vertex_colors)[:, :3].astype(np.float32)
            fc = vc[m.faces].mean(1)
        except Exception:  # noqa: BLE001                 OBJ/MTL: one plain colour per material
            c = None
            mt = getattr(m.visual, "material", None)
            for attr in ("main_color", "diffuse", "baseColorFactor"):
                v = getattr(mt, attr, None)
                if v is not None:
                    c = np.array(list(v)[:3], np.float32)
                    if c.max() <= 1.0:
                        c = c * 255
                    break
            fc = np.tile((c if c is not None else np.array([160, 160, 160], np.float32)).reshape(1, 3), (len(m.faces), 1))
        mname = ""
        mat = getattr(m.visual, "material", None)
        if mat is not None:
            mname = getattr(mat, "name", "") or ""
            # plain coloured materials: use the base colour when there is no texture
            if getattr(mat, "baseColorTexture", None) is None and getattr(mat, "baseColorFactor", None) is not None:
                fc = np.tile(np.array(mat.baseColorFactor[:3], np.float32).reshape(1, 3) * (255 if max(mat.baseColorFactor[:3]) <= 1.0 else 1), (len(m.faces), 1))
        meshes.append((m, fc, mname + " " + gname))
    return meshes


def voxelize(path, size_m=None, fit="height", default_mat="masonry", fill=True, pitch=0.1, max_dim=256, darken=1.0, scale=None,
             hue=0.0, paint=None):
    meshes = load(path)
    if not meshes:
        raise ValueError("no geometry")
    allv = np.concatenate([m.vertices for m, _, _ in meshes])
    lo, hi = allv.min(0), allv.max(0)
    ext = hi - lo
    # scale to the real size: fit = height (y) | length (longest horizontal) | none
    k = float(scale) if scale else 1.0
    if size_m and not scale:
        ref = ext[1] if fit == "height" else max(ext[0], ext[2])
        k = float(size_m) / max(ref, 1e-6)
    ext_m = ext * k
    dims = np.maximum(1, np.ceil(ext_m / pitch).astype(int))
    if dims.max() > max_dim:
        raise ValueError(f"too big at {pitch} m: {ext_m.round(2)}")
    occ = np.zeros(dims, bool)
    csum = np.zeros(tuple(dims) + (3,), np.float32)
    cnt = np.zeros(dims, np.float32)
    matg = np.full(dims, -1, np.int16)
    mats = list(MAT_RANGE)
    for m, fc, nm in meshes:
        mat = material_for(nm, default_mat)
        if paint:                                          # grey exports: colour by part name
            n_ = nm.lower()
            c = None
            if re.search(r"window|glass|windshield", n_):
                c, mat = (38, 48, 58), "glass"
            elif re.search(r"wheel|tire|tyre|rubber", n_):
                c, mat = (26, 26, 28), "plastic"
            elif re.search(r"light|lamp", n_):
                c = (235, 225, 170)
            elif re.search(r"bottom|bumper|grill|under|frame|rim|metal|black", n_):
                c = (72, 72, 76)
            elif re.search(r"seat|interior|inside", n_):
                c = (60, 52, 48)
            else:
                c = tuple(paint)
            fc = np.tile(np.array(c, np.float32).reshape(1, 3), (len(m.faces), 1))
        area = m.area * k * k
        n = int(min(4_000_000, max(2000, area / (pitch * pitch) * 12)))
        pts, fi = trimesh.sample.sample_surface(m, n)
        p = (pts - lo) * k
        idx = np.clip((p / pitch).astype(int), 0, dims - 1)
        ix, iy, iz = idx[:, 0], idx[:, 1], idx[:, 2]
        occ[ix, iy, iz] = True
        np.add.at(csum, (ix, iy, iz), fc[fi])
        np.add.at(cnt, (ix, iy, iz), 1)
        matg[ix, iy, iz] = mats.index(mat)
    if fill:
        solid = ndimage.binary_fill_holes(occ)
        inner = solid & ~occ
        if inner.any():                                   # interior voxels take the nearest surface colour/material
            _, ind = ndimage.distance_transform_edt(~occ, return_indices=True)
            ii = tuple(ind[d][inner] for d in range(3))
            csum[inner] = csum[ii] / np.maximum(cnt[ii], 1)[:, None]
            cnt[inner] = 1
            matg[inner] = matg[ii]
        occ = solid
    col = csum / np.maximum(cnt, 1)[..., None] * darken
    if hue:                                               # natural greens for stylised (teal) foliage
        import colorsys
        fol = occ & (matg == mats.index("foliage"))
        if fol.any():
            c = col[fol] / 255.0
            out_ = np.array([colorsys.hsv_to_rgb((colorsys.rgb_to_hsv(*v)[0] + hue / 360.0) % 1.0,
                                                 colorsys.rgb_to_hsv(*v)[1] * 0.85, colorsys.rgb_to_hsv(*v)[2] * 0.8) for v in c])
            col[fol] = out_ * 255.0
    # palette: per material, quantise its colours into that material's index range
    arr = np.zeros(dims, np.uint8)
    pal = {}
    for gi, mat in enumerate(mats):
        sel = occ & (matg == gi)
        if not sel.any():
            continue
        first, size = MAT_RANGE[mat]
        c = col[sel]
        kk = min(size, len(np.unique(c.astype(np.uint8), axis=0)))
        if kk <= 1:
            cent, lab = c.mean(0, keepdims=True), np.zeros(len(c), int)
        else:
            cent, lab = kmeans2(c, kk, minit="++", seed=1)
        arr[sel] = (first + lab).astype(np.uint8)
        for j, cc in enumerate(cent):
            pal[first + j] = tuple(int(max(0, min(255, v))) for v in cc)
    # glTF (x, y up, z) -> MagicaVoxel (x, -z, y up)
    mv = np.transpose(arr, (0, 2, 1))[:, ::-1, :].copy()
    glass = [i for i in range(1, 9) if i in pal]
    return mv, pal, glass, ext_m


def main(manifest, out_dir):
    M = json.loads(Path(manifest).read_text(encoding="utf-8"))
    base = Path(manifest).parent
    out = Path(out_dir)
    lib = []
    for e in M["items"]:
        src = base / e["src"]
        files = sorted(src.parent.glob(src.name)) if any(c in src.name for c in "*?[") else [src]
        for f in files:
            if not f.exists():
                print("missing", f)
                continue
            name = e.get("name") or f.stem
            cat = e["category"]
            dst = out / cat / f"{e['pack'].replace('/', '_')}__{re.sub(r'[^A-Za-z0-9_-]', '_', name)}.vox"
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                mv, pal, glass, ext_m = voxelize(f, e.get("size"), e.get("fit", "height"), e.get("mat", "masonry"),
                                                 e.get("fill", True), darken=e.get("darken", 1.0), scale=e.get("scale"),
                                                 hue=e.get("hue", 0.0), paint=e.get("paint"))
            except Exception as ex:  # noqa: BLE001
                print("skip", f.name, ex)
                continue
            write_vox_array(dst, mv, pal, glass=glass)
            lib.append({"file": str(dst.relative_to(out)).replace("\\", "/"), "category": cat, "tags": e.get("tags", []),
                        "size_m": [round(float(v), 2) for v in (ext_m[0], ext_m[2], ext_m[1])],   # x, z(depth), y(height)
                        "voxels": int(np.count_nonzero(mv)), "pack": e["pack"], "source": f.name,
                        "license": M["packs"][e["pack"]]["license"]})
            print(f"{cat:14s} {f.stem:36s} {lib[-1]['size_m']} {lib[-1]['voxels']} vox")
    (out / "library.json").write_text(json.dumps({"packs": M["packs"], "items": lib}, indent=1), encoding="utf-8")
    print(len(lib), "items")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
