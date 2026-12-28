"""MagicaVoxel .vox reading (sizes and named objects) and writing (single-model files with a Teardown palette).

Teardown reads .vox at 10 cm per voxel. MagicaVoxel is z-up; in Teardown a model's MV (x, y, z) maps to world
(x, z, -y): MV +y points to world -z.

Where the game hangs a <vox> (measured 2026-12-23 on research/bench/tdmaps_probe_far: 5 px off, "bottom" 193 px off;
the floating tower tops of 2026-12-03 and a published map's files say the same):
- a file WITHOUT a scene (no nTRN chunk: everything written here) hangs by its MIDDLE, in height too;
- a file with a scene (the game's own models, MagicaVoxel saves) by its bottom centre.
The generator thinks in bottom centres everywhere; hang() turns them into what the game wants, once, just before main.xml
is written. The game does not trim empty layers, so odd sizes are made even and rounding never matters.
"""
import math
import re
import struct
from pathlib import Path


def _chunks(buf, pos, end):
    while pos + 12 <= end:
        cid = buf[pos:pos + 4].decode("ascii", "replace")
        n, m = struct.unpack_from("<ii", buf, pos + 4)
        yield cid, pos + 12, n, m
        pos += 12 + n + m


def _dict(buf, p):
    (k,) = struct.unpack_from("<i", buf, p)
    p += 4
    d = {}
    for _ in range(k):
        (a,) = struct.unpack_from("<i", buf, p); p += 4
        key = buf[p:p + a].decode("utf-8", "replace"); p += a
        (b,) = struct.unpack_from("<i", buf, p); p += 4
        d[key] = buf[p:p + b].decode("utf-8", "replace"); p += b
    return d, p


def _turned(size, r):
    """The size of a model after the rotation stored with it (a turned shelf was listed 1.0 x 3.1 m, stood 3.1 x 1.0 m
    and poked through the walls)."""
    if r is None:
        return size
    a, b = int(r) & 3, (int(r) >> 2) & 3
    return (size[a], size[b], size[3 - a - b]) if a != b and a < 3 and b < 3 else size


def read_objects(path):
    """{object name: (sx, sy, sz)} for a .vox file. Unnamed models get 'model<i>'. Single-model files also get ''."""
    buf = Path(path).read_bytes()
    if buf[:4] != b"VOX ":
        return {}
    main = 8
    _, n, m = struct.unpack_from("<4sii", buf, main)
    sizes, trn, shp, rot = [], {}, {}, {}
    for cid, p, n, m in _chunks(buf, main + 12, len(buf)):
        if cid == "SIZE":
            sizes.append(struct.unpack_from("<iii", buf, p))
        elif cid == "nTRN":
            (nid,) = struct.unpack_from("<i", buf, p)
            attrs, q = _dict(buf, p + 4)
            (child,) = struct.unpack_from("<i", buf, q)
            trn[child] = attrs.get("_name", "")
            nf = struct.unpack_from("<i", buf, q + 12)[0]                 # child, reserved, layer, frames
            rot[child] = _dict(buf, q + 16)[0].get("_r") if nf else None
        elif cid == "nSHP":
            (nid,) = struct.unpack_from("<i", buf, p)
            _, q = _dict(buf, p + 4)
            (nmod,) = struct.unpack_from("<i", buf, q)
            if nmod:
                (mid,) = struct.unpack_from("<i", buf, q + 4)
                shp[nid] = mid
    out = {}
    for nid, mid in shp.items():
        name = trn.get(nid, "") or f"model{mid}"
        if mid < len(sizes):
            out[name] = _turned(sizes[mid], rot.get(nid))
    if len(sizes) == 1:
        out.setdefault("", sizes[0])
    if not out:
        out = {f"model{i}": s for i, s in enumerate(sizes)}
    return out


def write_vox(path, vox, palette, glass=()):
    """Write one model. vox: dict {(x, y, z): index 1..255} in MV coordinates; palette: {index: (r, g, b)}.
    glass: palette indices that get a MATL _glass entry. Sizes are padded to even numbers so the bottom-centre
    pivot lands exactly on the model centre."""
    if not vox:
        raise ValueError("empty model")
    sx = max(k[0] for k in vox) + 1
    sy = max(k[1] for k in vox) + 1
    sz = max(k[2] for k in vox) + 1
    sx += sx % 2
    sy += sy % 2
    if max(sx, sy, sz) > 256:
        raise ValueError(f"model too big {sx}x{sy}x{sz}")
    body = bytearray(b"SIZE" + struct.pack("<ii", 12, 0) + struct.pack("<iii", sx, sy, sz))
    xyzi = bytearray(struct.pack("<i", len(vox)))
    for (x, y, z), c in vox.items():
        xyzi += struct.pack("<BBBB", x, y, z, c)
    body += b"XYZI" + struct.pack("<ii", len(xyzi), 0) + xyzi
    rgba = bytearray()
    for i in range(1, 256):
        r, g, b = palette.get(i, (128, 128, 128))
        rgba += struct.pack("<BBBB", r, g, b, 255)
    rgba += struct.pack("<BBBB", 0, 0, 0, 255)
    body += b"RGBA" + struct.pack("<ii", len(rgba), 0) + rgba
    for i in glass:
        d = {"_type": "_glass", "_rough": "0.1", "_alpha": "0.5"}
        mat = bytearray(struct.pack("<ii", i, len(d)))
        for k, v in d.items():
            mat += struct.pack("<i", len(k)) + k.encode() + struct.pack("<i", len(v)) + v.encode()
        body += b"MATL" + struct.pack("<ii", len(mat), 0) + mat
    out = b"VOX " + struct.pack("<i", 200) + b"MAIN" + struct.pack("<ii", 0, len(body)) + bytes(body)
    Path(path).write_bytes(out)
    return sx, sy, sz


HIGH = {}                                             # file written here -> its height in voxels, so hang() need not read it back


def write_vox_array(path, arr, palette, glass=(), emit=None):
    """Write one model from a numpy uint8 array indexed [MV x, MV y, MV z] (0 = empty). Odd sizes get an empty layer: on
    top, and on the low side in x / y (its bottom centre stays where it was). emit: {index: (how much, power 1 to 4)} for
    colours that glow, written the way the game's own lamps are."""
    import numpy as np
    sx, sy, sz = arr.shape
    if max(sx, sy, sz) > 256:
        raise ValueError(f"model too big {sx}x{sy}x{sz}")
    xs, ys, zs = np.nonzero(arr)
    data = np.stack([xs + sx % 2, ys + sy % 2, zs, arr[xs, ys, zs]], axis=1).astype(np.uint8).tobytes()
    body = bytearray(b"SIZE" + struct.pack("<ii", 12, 0) + struct.pack("<iii", sx + sx % 2, sy + sy % 2, sz + sz % 2))
    HIGH[str(Path(path))] = sz + sz % 2
    xyzi = struct.pack("<i", len(xs)) + data
    body += b"XYZI" + struct.pack("<ii", len(xyzi), 0) + xyzi
    rgba = bytearray()
    for i in range(1, 256):
        r, g, b = palette.get(i, (128, 128, 128))
        rgba += struct.pack("<BBBB", r, g, b, 255)
    rgba += struct.pack("<BBBB", 0, 0, 0, 255)
    body += b"RGBA" + struct.pack("<ii", len(rgba), 0) + rgba
    for i in glass:
        d = {"_type": "_glass", "_rough": "0.1", "_alpha": "0.5"}
        mat = bytearray(struct.pack("<ii", i, len(d)))
        for k, v in d.items():
            mat += struct.pack("<i", len(k)) + k.encode() + struct.pack("<i", len(v)) + v.encode()
        body += b"MATL" + struct.pack("<ii", len(mat), 0) + mat
    for i, (much, flux) in (emit or {}).items():
        d = {"_type": "_emit", "_emit": f"{much:g}", "_rough": "0.1", "_ior": "0.3", "_flux": str(flux)}
        mat = bytearray(struct.pack("<ii", i, len(d)))
        for k, v in d.items():
            mat += struct.pack("<i", len(k)) + k.encode() + struct.pack("<i", len(v)) + v.encode()
        body += b"MATL" + struct.pack("<ii", len(mat), 0) + mat
    Path(path).write_bytes(b"VOX " + struct.pack("<i", 200) + b"MAIN" + struct.pack("<ii", 0, len(body)) + bytes(body))
    return sx, sy, sz


_VOX = re.compile(r'<vox [^>]*?file="MOD/vox/([^"]+)"[^>]*>')


def _attr(tag, name, default):
    m = re.search(rf'\b{name}="([^"]*)"', tag)
    return m[1] if m else default


def solid(arr, s, bright=()):
    """A model drawn finer than 10 cm, redrawn in the game's own voxels: it gives a body to nothing else, a lamp in 5 cm
    voxels could be shot for ever (tested 2026-12-24). arr[x, z, up] at s metres a voxel. Nothing thin gets lost: a voxel is
    there when any of the old ones was, on the grid that thickens it least. bright: colours that win (lamps, letters).
    Returns (array, x, z): x, z = how far its middle moved, in metres along the model's own axes."""
    import numpy as np
    f = s / 0.1
    if f >= 1 - 1e-6:
        return arr, 0.0, 0.0
    at = np.argwhere(arr)
    val = arr[tuple(at.T)]
    if not len(at):
        return np.zeros((2, 2, 2), np.uint8), 0.0, 0.0
    best = None
    tries = [q / 2 / f for q in range(2)] if f <= 0.5 else [0.0, 0.3 / f, 0.6 / f]         # shifts of the grid, in old voxels
    for ox in tries:
        for oz in tries:
            g = np.floor((at + 0.5 + (ox, oz, 0)) * f).astype(np.int64)
            n = len(np.unique(g @ (1 << 40, 1 << 20, 1)))
            if best is None or n < best[0]:
                best = (n, ox, oz, g)
    _, ox, oz, g = best
    size = g.max(0) + 1
    size += size % 2                                       # even: the middle of the file is the middle of the model
    vote = np.zeros((*size, 256), np.uint16) if size.prod() < 40000 else None
    seen = np.pad(arr, ((0, 0), (0, 1), (0, 0)))[at[:, 0], at[:, 1] + 1, at[:, 2]] == 0       # what looks to the front counts most
    w = np.where(np.isin(val, list(bright)), 9, np.where(seen, 4, 1))
    if vote is not None:
        np.add.at(vote, (*g.T, val), w)
        new = vote.argmax(-1).astype(np.uint8)
    else:                                                  # too big for a ballot: the last one drawn wins
        new = np.zeros(size, np.uint8)
        new[tuple(g.T)] = val
    nx, nz = arr.shape[:2]                                 # where the old one's edges were, seen from the point it hung by
    x0, z0 = -(nx // 2) * s, -((nz + 1) // 2) * s
    return new, x0 - ox * s + size[0] * 0.05, z0 - oz * s + size[1] * 0.05


def moved(x, z, yaw, dx, dz):
    """A point of a turned model moved along the model's own axes."""
    a = math.radians(yaw)
    return x + dx * math.cos(a) + dz * math.sin(a), z - dx * math.sin(a) + dz * math.cos(a)


def make_even(path):
    """Make the sizes of a file without a scene even, in place, so that its bottom centre stays where it was: an empty
    layer on top, and in x / y on the low side. Returns the height in voxels, or None for a file with a scene."""
    b = bytearray(Path(path).read_bytes())
    if b"nTRN" in b:
        return None
    i = b.index(b"SIZE") + 12
    s = struct.unpack_from("<iii", b, i)
    odd = [v % 2 for v in s]
    if any(odd):
        struct.pack_into("<iii", b, i, *(v + o for v, o in zip(s, odd)))
        j = b.index(b"XYZI", i) + 12
        n = struct.unpack_from("<i", b, j)[0]
        for ax in (0, 1):
            if odd[ax]:
                k = slice(j + 4 + ax, j + 4 + 4 * n, 4)
                b[k] = bytes(v + 1 for v in b[k])
        Path(path).write_bytes(b)
    return s[2] + odd[2]


def turned(v, rot):
    """A step (x, y, z) along a model's own axes, in the world, for rot = (x, y, z) in degrees: Ry Rz Rx, as hang() has it."""
    (x, y, z), (rx, ry, rz) = v, (math.radians(float(q)) for q in rot)
    y, z = y * math.cos(rx) - z * math.sin(rx), y * math.sin(rx) + z * math.cos(rx)
    x, y = x * math.cos(rz) - y * math.sin(rz), x * math.sin(rz) + y * math.cos(rz)
    return x * math.cos(ry) + z * math.sin(ry), y, z * math.cos(ry) - x * math.sin(ry)


def _halves(v, least=30000, deep=3):
    """Voxels (n x 4) cut along even planes into parts whose boxes together are clearly smaller than the one box: [part, ...]."""
    import numpy as np
    lo, hi = v[:, :3].min(0) // 2 * 2, v[:, :3].max(0) // 2 * 2 + 2
    size = hi - lo
    whole = int(np.prod(size))
    if deep == 0 or whole < least or len(v) > 0.6 * whole:
        return [v]
    q = (v[:, :3] - lo) // 2                                                 # in pairs of voxels: cuts fall on even planes
    n = size // 2
    best, at = 0.85 * whole, None
    for ax in range(3):
        area = [1, 1]                                                         # boxes before and after every plane, grown side by side
        for o in range(3):
            if o == ax:
                continue
            seen = np.zeros((n[ax], n[o]), bool)
            seen[q[:, ax], q[:, o]] = True
            some = seen.any(1)
            first = np.where(some, seen.argmax(1), n[o])
            last = np.where(some, n[o] - seen[:, ::-1].argmax(1), 0)
            low = np.maximum.accumulate(last) - np.minimum.accumulate(first)
            high = np.maximum.accumulate(last[::-1])[::-1] - np.minimum.accumulate(first[::-1])[::-1]
            area = [area[0] * low[:-1], area[1] * high[1:]]
        if n[ax] > 1:
            k = np.arange(1, n[ax])
            s = 8 * (area[0] * k + area[1] * (n[ax] - k))
            i = int(s.argmin())
            if s[i] < best:
                best, at = s[i], (ax, lo[ax] + 2 * (i + 1))
    if at is None:
        return [v]
    low = v[:, at[0]] < at[1]
    return [w for h in (v[low], v[~low]) for w in _halves(h, least, deep - 1)]


def tighten(mod, xml, least=30000):
    """The game keeps a whole box in the graphics card for every shape, empty space included: a tile on a slope, a pointed
    roof or a thin bent wall costs many times what it holds. Here such models are trimmed and cut into a few parts with tight
    boxes that stand exactly where the whole stood. Only for standing models of ours that are used once, carry no tags and
    belong to no moving body. Text in bottom centres (before hang). Returns text and (voxels of box saved, parts more)."""
    import numpy as np
    used = {}
    for f in _VOX.findall(xml):
        used[f] = used.get(f, 0) + 1
    saved, more, inside, lines = 0, 0, 0, []
    for line in xml.split("\n"):
        opens = line.count("<body")
        m = None if inside or opens else re.fullmatch(r'(\s*)(<vox [^>]*?file="MOD/vox/([^"]+)"[^>]*/>)', line)
        inside += opens - line.count("</body>")
        path = m and Path(mod) / "vox" / m[3]
        rot = m and _attr(m[2], "rot", "0 0 0").split()
        if not m or used[m[3]] != 1 or "tags=" in m[2] or "prop=" in m[2]:
            lines.append(line)
            continue
        b = path.read_bytes()
        if b"nTRN" in b or HIGH.get(str(path)) is None and make_even(path) is None:
            lines.append(line)
            continue
        i, j = b.index(b"SIZE") + 12, b.index(b"XYZI") + 12
        size = struct.unpack_from("<iii", b, i)
        if any(q % 2 for q in size):                                          # make_even has just written it anew
            b = path.read_bytes()
            size = struct.unpack_from("<iii", b, i)
        n = struct.unpack_from("<i", b, j)[0]
        HIGH[str(path)] = size[2]
        whole = size[0] * size[1] * size[2]
        if whole < 4000 or not n:
            lines.append(line)
            continue
        v = np.frombuffer(b, np.uint8, 4 * n, j + 4).reshape(-1, 4).astype(np.int32)
        parts = _halves(v, least)
        bounds = [(q[:, :3].min(0) // 2 * 2, q[:, :3].max(0) // 2 * 2 + 2) for q in parts]
        now = sum(int(np.prod(hi - lo)) for lo, hi in bounds)
        if now > (0.97 if len(parts) == 1 else 0.85) * whole:                  # trimming alone costs nothing
            lines.append(line)
            continue
        s = 0.1 * float(_attr(m[2], "scale", "1"))
        at = [float(q) for q in _attr(m[2], "pos", "0 0 0").split()]
        for k, (q, (lo, hi)) in enumerate(zip(parts, bounds)):
            name = m[3] if k == 0 else f"{m[3][:-4]}_{'abcdefgh'[k]}.vox"
            c = [(lo[ax] + hi[ax] - size[ax]) / 2 * s for ax in (0, 1)]
            here = [u + w for u, w in zip(at, turned((c[0], lo[2] * s, -c[1]), rot))]            # MV +y is the model's own -z
            xyzi = struct.pack("<i", len(q)) + (q - np.array([*lo, 0])).astype(np.uint8).tobytes()
            rest = b"SIZE" + struct.pack("<ii", 12, 0) + struct.pack("<iii", *(int(u) for u in hi - lo)) + b"XYZI" + struct.pack("<ii", len(xyzi), 0) + xyzi + b[j + 4 + 4 * n:]
            (path.parent / name).write_bytes(b[:12] + struct.pack("<ii", 0, len(rest)) + rest)
            HIGH[str(path.parent / name)] = int(hi[2] - lo[2])
            tag = re.sub(r'\bpos="[^"]*"', "", m[2]).replace(f"MOD/vox/{m[3]}", f"MOD/vox/{name}")
            lines.append(m[1] + tag.replace("<vox ", f'<vox pos="{here[0]:.3f} {here[1]:.3f} {here[2]:.3f}" ', 1))
        saved, more = saved + whole - now, more + len(parts) - 1
    return "\n".join(lines), (saved, more)


def housed(xml, cell=24.0):
    """Every house, and every square of street, gets a standing <body> of its own for its pieces. All pieces
    without one hang on the world as a single body, and loading that gets slower with the square of their number: the big
    Seattle map took 160 s, in 938 bodies 25 s (in the game, 2026-12-24, bench/variants.py). But only what hangs on the world
    falls when it loses its hold, and only while the ground it stands on hangs there too (bench/fall_map.py: with the ground in
    a body, whole houses float). So the ground stays on the world, and gen/homes.lua hands it the pieces of a "tdhome" as soon
    as somebody is near. Loose things stay out. The bodies stand at 0, so no position changes.
    Returns the text, the number of bodies and the pieces still on the world."""
    out, group, held, depth, whole, n, loose = [], "", {}, 0, None, 0, 0
    for line in xml.split("\n"):
        if whole is not None:                                                 # a voxscript over several lines
            whole.append(line)
            if "</voxscript>" in line:
                held.setdefault("house", []).extend(whole)
                whole = None
            continue
        s = line.strip()
        if s.startswith("<group ") and not depth:
            group = _attr(s, "name", "-")
        if group and not depth and group != "ground":
            house = re.match(r"b\d", group)
            if s.startswith(("<vox ", "<voxbox ")) and s.endswith(("/>", "</vox>", "</voxbox>")) and 'prop="true"' not in s:
                x, _y, z = (float(v) for v in _attr(s, "pos", "0 0 0").split())
                held.setdefault("house" if house else (x // cell, z // cell), []).append(line)
                continue
            if house and s.startswith("<voxscript "):
                if "</voxscript>" in s:
                    held.setdefault("house", []).append(line)
                else:
                    whole = [line]
                continue
        loose += not depth and s.startswith(("<vox ", "<voxbox ")) and 'prop="true"' not in s
        depth += line.count("<body") - line.count("</body>")
        if s.startswith("</group>") and not depth:
            for k in held.values():
                out += ["\t\t<body>" if group in STAYS else '\t\t<body tags="tdhome">', *k, "\t\t</body>"]
                n += 1
            held, group = {}, ""
        out.append(line)
    return "\n".join(out), n, loose


STAYS = ("edge", "skyline")                                                   # what never has to fall


def stored(size):
    """Voxels the graphics card keeps for a shape of this size: blocks of 8 x 8 x 8, empty ones and thin plates included."""
    x, y, z = (-(-int(v) // 8) for v in size)
    return x * y * z * 512


def boxes(mod, xml, kit=None):
    """Pieces of a finished map and their volume. kit: the catalogue of the game's own models.
    Returns {part: [shapes, million voxels of box, million voxels stored]}; walls a voxscript draws are not in it."""
    size, out = {}, {}

    def put(part, s):
        q = out.setdefault(part, [0, 0.0, 0.0])
        q[0] += 1
        q[1] += s[0] * s[1] * s[2] / 1e6
        q[2] += stored(s) / 1e6
    for tag in re.findall(r"<vox [^>]*>", xml):
        f, obj = _attr(tag, "file", ""), _attr(tag, "object", "")
        if f.startswith("MOD/"):
            if f not in size:
                b = (Path(mod) / f[4:]).read_bytes()
                size[f] = [struct.unpack_from("<iii", b, m.end() + 8) for m in re.finditer(b"SIZE", b)]
            for s in (size[f][:1] if obj else size[f]):
                put("ground" if "/g_" in f else "own", s)
        else:
            put("game's own", ((kit or {}).get(f.replace("BUILT-IN/", "")) or {}).get(obj) or [8, 8, 8])
    for tag in re.findall(r"<voxbox [^>]*>", xml):
        put("under the ground" if "under" in _attr(tag, "tags", "") else "own", [float(v) for v in _attr(tag, "size", "1 1 1").split()])
    return {k: [q[0], round(q[1], 1), round(q[2], 1)] for k, q in out.items()}


def weigh(parts, light_box, loose=None):
    """Graphics memory (GB) and loading time (s) of a map from its parts {part: [shapes, M voxels of box, M stored]}.
    Fitted to sixteen maps in the game on an RTX 3060 Ti (2026-12-24, bench/mem_map.py and variants.py), 0.6 to 6.1 GB, off by
    at most 0.05 GB. loose: pieces that hang on the world itself; loading grows with their square."""
    n, box, kept = (sum(q[i] for q in parts.values()) for i in range(3))
    light = light_box[0] * light_box[1] * light_box[2] * 141e-9
    loose = n if loose is None else loose
    return {"pieces": n, "box_m": round(box), "stored_m": round(kept), "light_gb": round(light, 2),
            "vram_gb": round(0.58 + light + n * 16.3e-6 + kept * 1.31e-3, 2), "load_s": round(0.6 + 4.14e-8 * loose ** 2 + 0.05 * box)}


def hang(mod, xml, sign=1):
    """main.xml text with every model of ours moved by half its height along its own up axis: from bottom centre to the
    point the game hangs it by (sign -1: back again, for the checks). Files get even sizes on the way (sign 1 only)."""
    high = {}

    def one(m):
        tag, f = m[0], m[1]
        if f not in high:
            p = Path(mod) / "vox" / f
            if sign > 0:
                high[f] = HIGH.get(str(p)) or make_even(p)
            else:
                b = p.read_bytes()
                high[f] = None if b"nTRN" in b else struct.unpack_from("<i", b, b.index(b"SIZE") + 20)[0]
        if high[f] is None:
            return tag
        h = sign * (high[f] // 2) * 0.1 * float(_attr(tag, "scale", "1"))
        rx, ry, rz = (math.radians(float(v)) for v in _attr(tag, "rot", "0 0 0").split())
        up = (-math.sin(rz) * math.cos(rx), math.cos(rz) * math.cos(rx), math.sin(rx))          # Rz Rx (0, 1, 0)
        up = (up[0] * math.cos(ry) + up[2] * math.sin(ry), up[1], up[2] * math.cos(ry) - up[0] * math.sin(ry))
        pos = [float(v) + h * u for v, u in zip(_attr(tag, "pos", "0 0 0").split(), up)]
        new = 'pos="' + " ".join(f"{v + 0.0:.3f}" for v in pos) + '"'
        return re.sub(r'\bpos="[^"]*"', new, tag, count=1) if ' pos="' in tag else tag.replace("<vox ", f"<vox {new} ", 1)
    return _VOX.sub(one, xml)


def ring_area(pts):
    """Signed area of an outline (x, z). The game only shows water whose outline is positive (x to z): every outline in the
    builds of 2026-12-01..03 was negative and the bay was an open hole; a published map with a sea has positive ones."""
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1])) / 2


if __name__ == "__main__":
    import json, sys
    root = Path(sys.argv[1])
    cat = {}
    for p in sorted(root.rglob("*.vox")):
        rel = p.relative_to(root).as_posix()
        try:
            cat[rel] = {k: list(v) for k, v in read_objects(p).items()}
        except Exception as e:  # noqa: BLE001 - report and keep going
            cat[rel] = {"_error": str(e)}
    Path(sys.argv[2]).write_text(json.dumps(cat, indent=0), encoding="utf-8")
    print(len(cat), "vox files catalogued")
