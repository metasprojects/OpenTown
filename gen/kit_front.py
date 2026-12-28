"""Measure the game's furniture on the models of the player's OWN copy: the true box of each around its origin (cm: voxels) and
which side is its back. The catalogue's sizes are the raw model sizes, wrong for each model its file stores turned round.

    scan(<Teardown's data/built-in>, catalogue) -> {file: {object: [x0, x1, z0, z1, height, back, floor]}}
back: n/s/w/e = -z/+z/-x/+x. Seats and beds: the side of the tall part. Cabinets: the plain side opposite the busy one.
kit_scan.py calls it and writes data/kit_front.json; nothing of the game is in the download.
"""
from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

SEATS = ("couch", "chair", "sofa", "bed_", "bed", "throne", "toilet", "sink", "shower", "stove", "tv")


def _dict(b, p):
    k, = struct.unpack_from("<i", b, p); p += 4
    d = {}
    for _ in range(k):
        a, = struct.unpack_from("<i", b, p); p += 4
        key = b[p:p + a].decode("utf-8", "replace"); p += a
        n, = struct.unpack_from("<i", b, p); p += 4
        d[key] = b[p:p + n].decode("utf-8", "replace"); p += n
    return d, p


def read_vox(path):
    """[(name, grid [x, y up, z] of palette indices, (cx, cy, cz) scene centre in MagicaVoxel's axes or None)]."""
    b = Path(path).read_bytes()
    _, n, m = struct.unpack_from("<4sii", b, 8)
    p, end = 20 + n, len(b)
    sizes, data, trn, shp = [], [], {}, {}
    while p + 12 <= end:
        cid = b[p:p + 4]
        n, m = struct.unpack_from("<ii", b, p + 4)
        q = p + 12
        if cid == b"SIZE":
            sizes.append(struct.unpack_from("<iii", b, q))
        elif cid == b"XYZI":
            k, = struct.unpack_from("<i", b, q)
            data.append(np.frombuffer(b, np.uint8, 4 * k, q + 4).reshape(-1, 4))
        elif cid == b"nTRN":
            a, r = _dict(b, q + 4)
            child, _, _, nf = struct.unpack_from("<iiii", b, r)
            fr = _dict(b, r + 16)[0] if nf else {}
            trn[child] = (a.get("_name", ""), fr)
        elif cid == b"nSHP":
            nid, = struct.unpack_from("<i", b, q)
            _, r = _dict(b, q + 4)
            nm, mid = struct.unpack_from("<ii", b, r)
            shp[mid] = nid
        p = q + n + m
    out = []
    for i, (s, d) in enumerate(zip(sizes, data)):
        name, fr = trn.get(shp.get(i, -1), ("", {}))
        g = np.zeros((s[0], s[2], s[1]), np.uint8)         # [x, up, z] with z = -MV y
        x, y, z, c = d[:, 0].astype(int), d[:, 1].astype(int), d[:, 2].astype(int), d[:, 3]
        g[x, z, s[1] - 1 - y] = c
        r = int(fr.get("_r", 4))
        if r != 4:                                         # MV rotation byte; only yaw turns matter for the kit
            g = _mv_rot(g, r)
        t = tuple(int(v) for v in fr["_t"].split()) if "_t" in fr else None
        out.append((name or f"model{i}", g, t))
    return out


def _mv_rot(g, r):
    """Apply a MagicaVoxel rotation byte to a [x, up, -y] grid."""
    a = np.flip(np.transpose(g, (0, 2, 1)), 1)             # -> [mvx, mvy, mvz]
    i0, i1 = r & 3, (r >> 2) & 3
    i2 = 3 - i0 - i1
    if sorted((i0, i1, i2)) != [0, 1, 2]:
        return g
    a = np.transpose(a, (i0, i1, i2))
    for ax, bit in ((0, 16), (1, 32), (2, 64)):
        if r & bit:
            a = np.flip(a, ax)
    return np.transpose(np.flip(a, 1), (0, 2, 1)).copy()


def _busy(B):
    """How much relief and colour a side shows; B: depth first, looking along +axis 0."""
    first, hit = (B > 0).argmax(0), (B > 0).any(0)
    col = np.take_along_axis(B, first[None], 0)[0]
    return float(first[hit].std()) + 0.6 * len(np.unique(col[hit])) + 2.0 * float((~hit).mean()) if hit.any() else 0.0


def _measure(name, g, t, several):
    sx, sy, sz = g.shape
    if t is None:
        piv = (sx // 2, sy // 2, sz - sz // 2)
    elif not several:                              # bottom centre
        piv = (sx // 2, 0, sz - sz // 2)
    else:                                          # several models of one name: their places in the file's scene
        piv = (sx // 2 - t[0], sy // 2 - t[2], sz - sz // 2 + t[1])
    p = np.argwhere(g > 0)
    if not len(p):
        return None
    v = p - np.array(piv)
    lo, hi = v.min(0), v.max(0) + 1
    A = np.zeros(hi - lo, np.uint8)
    A[tuple((v - lo).T)] = g[p[:, 0], p[:, 1], p[:, 2]]
    X, Y, Z = A.shape
    b = {"w": _busy(A), "e": _busy(A[::-1]), "n": _busy(np.moveaxis(A, 2, 0)), "s": _busy(np.moveaxis(A, 2, 0)[::-1])}
    top = np.argwhere(A[:, int(Y * 0.72):, :] > 0)
    d = (top[:, [0, 2]].mean(0) + 0.5 - np.array([X / 2, Z / 2])) / np.array([X, Z]) if len(top) else np.zeros(2)
    n = name.lower()
    if any(s in n for s in SEATS) and "table" not in name and "beside" not in name and np.abs(d).max() > 0.08:
        back = ("e" if d[0] > 0 else "w") if abs(d[0]) > abs(d[1]) else ("s" if d[1] > 0 else "n")
    elif X >= Z:                                   # long sides are front or back
        back = "n" if b["s"] >= b["n"] else "s"
    else:
        back = "w" if b["e"] >= b["w"] else "e"
    return [int(lo[0]), int(hi[0]), int(lo[2]), int(hi[2]), int(hi[1]), back, int(lo[1])]


def scan(builtin, cat):
    out = {}
    for f in cat:
        if not ("/furniture/" in f or "/prop/tv" in f or "/prop/potted" in f or "/prop/plant" in f or "/prop/crate" in f or "/prop/rug" in f):
            continue
        want = [n for n, s in cat[f].items() if n and max(s) <= 120 and min(s) > 0]
        if not want:
            continue
        try:
            models = read_vox(Path(builtin) / f)
        except (OSError, ValueError, struct.error, IndexError):
            continue
        for n in want:
            pick = [m for m in models if m[0] == n]
            for name, g, t in pick:
                r = _measure(name, g, t, len(pick) > 1)
                if r:
                    out.setdefault("BUILT-IN/" + f, {})[n] = r
    return out
