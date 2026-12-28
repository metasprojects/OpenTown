"""What makes a street look lived in.

Our own small models, drawn here in 5 cm voxels (one shape each, no brands, every shop name invented) and the rules that
put them where people walk: most of them near the start and in front of shops, few at the edge of the map.
Positions come from the map data where it has them (bus stops, bike racks, letter boxes, bollards), the rest from the
streets themselves. Road wear (manholes, drains, patches, cracks, pavement joints) is painted into the ground: no objects.
"""
import math

import numpy as np
from shapely.geometry import Point, Polygon
from shapely.strtree import STRtree

import voxio

S = 0.05                                                  # metres per voxel of these models
FONT = {
    "A": "757 55", "B": "656 56", "C": "744 47", "D": "655 56", "E": "746 47", "F": "746 44", "G": "745 57", "H": "557 55",
    "I": "722 27", "J": "111 57", "K": "556 55", "L": "444 47", "M": "577 55", "N": "755 55", "O": "755 57", "P": "757 44",
    "Q": "755 71", "R": "756 55", "S": "747 17", "T": "722 22", "U": "555 57", "V": "555 52", "W": "557 75", "X": "552 55",
    "Y": "557 22", "Z": "712 47", "&": "252 53", "1": "262 27", "2": "717 47", "3": "717 17", "4": "557 11", "5": "747 17",
    "6": "747 57", "7": "711 11", "8": "757 57", "9": "757 17", "0": "755 57", "'": "220 00", "-": "007 00", " ": "000 00"}

# palette: the row decides the material in the game (see the notes on materials in STATUS.md)
WOOD, METAL, PLAST, PLASTER, GLASS = 57, 121, 153, 105, 3


def text_mask(t):
    """[x, up] mask of a line of 3 x 5 letters."""
    m = np.zeros((max(1, 4 * len(t) - 1), 5), bool)
    for i, ch in enumerate(t):
        rows = FONT.get(ch, "000 00").replace(" ", "")
        for r, v in enumerate(rows):
            for b in range(3):
                m[4 * i + b, 4 - r] = bool(int(v) >> (2 - b) & 1)
    return m


def shade(c, f):
    return tuple(int(max(0, min(255, v * f))) for v in c)


class Kit:
    """Writes each model once and remembers its name. The models are drawn in 5 cm voxels and written in 10 cm ones, the only
    ones the game gives a body. Letters stay fine: a thin layer on the solid board, which goes when the board breaks
    (gen/life.lua)."""

    def __init__(self, out):
        self.out, self.names, self.size, self.off, self.face, self.pairs = out / "vox", {}, {}, {}, {}, 0

    def add(self, name, arr, pal, emit=None, face=()):
        """arr[x, z, up], z grows to the front of the model. face: colours of the letters."""
        if name not in self.names:
            body = self._under(arr, face) if face else arr
            new, dx, dz = voxio.solid(body, S, bright=emit or ())
            voxio.write_vox_array(self.out / f"st_{name}.vox", new[:, ::-1, :].copy(), pal, emit=emit)
            self.names[name], self.off[name] = f"st_{name}.vox", (dx, dz)
            self.size[name] = (arr.shape[0] * S, arr.shape[1] * S, new.shape[2] * 0.1)
            if face:
                self._letters(name, arr, new, dx, dz, pal, emit, face)
        return name

    @staticmethod
    def _under(arr, face):
        """The board without its letters: each gets the colour left of it."""
        body = arr.copy()
        for x in range(arr.shape[0]):
            for z in range(arr.shape[1]):
                on = np.isin(body[x, z], list(face))
                if on.any():
                    under = body[x - 1, z] if arr.shape[0] > arr.shape[1] else body[1, z] if arr.shape[0] > 2 else body[x, z]
                    body[x, z][on] = under[on]
        rest = np.isin(body, list(face))
        if rest.any():
            v = arr[(arr > 0) & ~np.isin(arr, list(face))]
            body[rest] = np.bincount(v).argmax()
        return body

    def _letters(self, name, arr, new, dx, dz, pal, emit, face):
        """Each letter voxel on the outside of the solid body, on the side it was drawn on."""
        at = np.argwhere(np.isin(arr, list(face)))
        x0, z0 = -(arr.shape[0] // 2) * S, -((arr.shape[1] + 1) // 2) * S
        full = np.argwhere(new)
        lo, hi = full.min(0), full.max(0) + 1
        gx, gz = dx - new.shape[0] * 0.05, dz - new.shape[1] * 0.05                     # the solid body's low corner
        ax = 0 if np.ptp(at[:, 0]) < np.ptp(at[:, 1]) else 1                              # which way the letters look
        sides = [gx + lo[0] * 0.1, gx + hi[0] * 0.1] if ax == 0 else [gz + lo[1] * 0.1, gz + hi[1] * 0.1]
        mid = (at[:, ax].min() + at[:, ax].max()) / 2 if np.ptp(at[:, ax]) else -1
        cells = at.astype(int)
        cells[:, ax] = at[:, ax] > mid                                                    # 0: back, 1: front
        depth = int(round((sides[1] - sides[0]) / S)) + 2
        cells[:, ax] *= depth - 1
        out_ = np.zeros([depth if k == ax else arr.shape[k] + arr.shape[k] % 2 for k in range(3)], np.uint8)
        out_[tuple(cells.T)] = arr[tuple(at.T)]
        voxio.write_vox_array(self.out / f"stf_{name}.vox", out_[:, ::-1, :].copy(), pal, emit=emit)
        side = (sides[0] + sides[1]) / 2
        self.face[name] = (side, z0 + out_.shape[1] * S / 2) if ax == 0 else (x0 + out_.shape[0] * S / 2, side)

    def xml(self, name, x, y, z, yaw, tags="", prop=False):
        px, pz = voxio.moved(x, z, yaw, *self.off[name])
        rot, face = f'rot="0 {yaw % 360:.1f} 0"', ""
        if name in self.face and prop:                     # loose: board and letters are one body, they fall over together
            self.pairs += 1
            (bx, bz), (fx, fz) = self.off[name], self.face[name]
            return (f'<body pos="{x:.3f} {y:.2f} {z:.3f}" {rot} dynamic="true"><vox tags="{(tags + f" tdboard={self.pairs}").strip()}" pos="{bx:.3f} 0 {bz:.3f}" file="MOD/vox/{self.names[name]}"/>'
                    f'<vox tags="tdface={self.pairs}" pos="{fx:.3f} 0 {fz:.3f}" file="MOD/vox/stf_{name}.vox" scale="{S / 0.1:g}"/></body>')
        if name in self.face:
            self.pairs += 1
            tags = (tags + f" tdboard={self.pairs}").strip()
            fx, fz = voxio.moved(x, z, yaw, *self.face[name])
            face = f'<vox tags="tdface={self.pairs}" pos="{fx:.3f} {y:.2f} {fz:.3f}" {rot} file="MOD/vox/stf_{name}.vox" scale="{S / 0.1:g}"/>'
        t = f' tags="{tags}"' if tags else ""
        return f'<vox pos="{px:.3f} {y:.2f} {pz:.3f}" {rot} file="MOD/vox/{self.names[name]}"{t}' + (' prop="true"' if prop else "") + "/>" + face


# ------------------------------------------------------------------------------------------------ the models
def meter(k):
    a = np.zeros((6, 4, 28), np.uint8)
    a[2:4, 1:3, 0:20] = METAL
    a[1:5, 0:4, 20:26] = METAL + 1
    a[2:4, 0:4, 26:28] = METAL + 1
    a[2:4, 3, 23:25] = PLAST
    return k.add("meter", a, {METAL: (92, 96, 98), METAL + 1: (62, 70, 78), PLAST: (150, 186, 170)})


def news(k, i):
    """A row of newspaper boxes."""
    cols = [(168, 44, 36), (36, 74, 132), (206, 160, 44), (52, 104, 70), (222, 218, 208)]
    n = 2 + i % 2
    a, pal = np.zeros((9 * n, 9, 24), np.uint8), {METAL + 8: (50, 52, 54), GLASS: (150, 166, 170), PLASTER: (226, 224, 214)}
    for b in range(n):
        c = METAL + b
        pal[c] = cols[(i + b) % 5]
        x0 = 9 * b
        a[x0:x0 + 8, 0:8, 5:22] = c
        a[x0 + 1:x0 + 7, 1:8, 22:23] = c
        a[x0 + 1:x0 + 7, 8, 13:20] = PLASTER if (b + i) % 2 else GLASS
        a[x0 + 2:x0 + 6, 8, 11] = METAL + 8
        for lx, lz in ((1, 1), (6, 1), (1, 6), (6, 6)):
            a[x0 + lx, lz, 0:5] = METAL + 8
    return k.add(f"news{i}", a, pal)


def letterbox(k, red):
    a = np.zeros((12, 10, 28), np.uint8)
    a[1:11, 1:9, 3:22] = METAL
    for u, h in ((0, 22), (1, 24), (2, 25), (3, 26), (4, 26), (5, 26), (6, 25), (7, 24)):
        a[1:11, 1 + u, 20:h] = METAL
    a[3:9, 9, 19:21] = METAL + 1
    a[3:9, 9, 9:15] = PLASTER
    for x in (1, 10):
        for z in (1, 8):
            a[x, z, 0:3] = METAL + 1
    return k.add("letterbox", a, {METAL: (150, 34, 30) if red else (38, 62, 104), METAL + 1: (28, 34, 44), PLASTER: (214, 212, 200)})


def cabinet(k, i):
    a = np.zeros((24 if i else 16, 10, 26), np.uint8)
    a[:, :, 0:2] = 81
    a[1:-1, 1:9, 2:25] = METAL
    a[:, 0:10, 25] = METAL + 1
    a[a.shape[0] // 2, 9, 3:24] = METAL + 1
    a[3:7, 9, 18:23:2] = METAL + 1
    a[1:-1, 8, 2:25] = METAL
    return k.add(f"cabinet{i}", a, {81: (132, 130, 124), METAL: (86, 108, 92) if i else (150, 150, 140), METAL + 1: (62, 80, 68) if i else (112, 112, 104)})


def shelter(k):
    """A bus stop: glass on three sides, a bench, a flat roof."""
    a = np.zeros((72, 28, 50), np.uint8)
    for x in (0, 70):
        for z in (1, 25):
            a[x:x + 2, z:z + 2, 0:47] = METAL
    a[2:70, 1, 6:44] = GLASS
    a[0, 3:16, 6:44] = GLASS
    a[34:36, 1:3, 0:47] = METAL
    a[:, :, 47:49] = METAL + 1
    a[1:71, 1:27, 49] = METAL
    a[8:52, 4:11, 9:10] = WOOD
    for x in (10, 30, 50):
        a[x, 5:10, 0:9] = METAL
    a[70, 4:24, 8:42] = PLASTER                                       # the panel at the end: a plain poster
    a[71, 4:24, 8:42] = PLASTER + 1
    a[71, 7:21, 26:38] = PLASTER + 2
    return k.add("shelter", a, {METAL: (58, 62, 66), METAL + 1: (84, 90, 94), GLASS: (150, 172, 178), WOOD: (124, 90, 60),
                                PLASTER: (226, 224, 216), PLASTER + 1: (212, 140, 62), PLASTER + 2: (242, 226, 190)})


def busflag(k):
    a = np.zeros((10, 2, 56), np.uint8)
    a[4:6, 0:2, 0:56] = METAL
    a[0:10, 0:2, 42:54] = PLAST
    a[2:8, 1, 45:51] = PLAST + 1
    a[2:8, 0, 45:51] = PLAST + 1
    return k.add("busflag", a, {METAL: (120, 124, 126), PLAST: (36, 82, 128), PLAST + 1: (232, 232, 226)})


def rack(k):
    a = np.zeros((16, 2, 17), np.uint8)
    a[0:2, 0:2, 0:15] = METAL
    a[14:16, 0:2, 0:15] = METAL
    a[1:15, 0:2, 15:17] = METAL
    return k.add("rack", a, {METAL: (112, 116, 118)})


def board(k, word, i):
    """A chalk board in front of a door, written on both sides."""
    w = (max(12, 4 * len(word) + 5) + 1) // 2 * 2
    a = np.zeros((w, 4, 20), np.uint8)
    a[:, :, 2:] = WOOD
    a[2:-2, :, 4:18] = PLAST
    a[[0, 1, -2, -1], :, :2] = WOOD
    m = text_mask(word)
    x0 = (w - m.shape[0]) // 2
    a[x0:x0 + m.shape[0], 3, 11:16][m] = PLASTER
    a[x0:x0 + m.shape[0], 0, 11:16][m[::-1]] = PLASTER
    for u, q in ((8, 0.7), (6, 0.5)):                                 # chalk lines
        a[3:3 + int((w - 6) * q), 3, u] = PLASTER + 1
    return k.add(f"board_{word.replace(' ', '_').lower()}", a, {PLAST: (34, 38, 36), WOOD: (112, 78, 48), PLASTER: (236, 232, 214), PLASTER + 1: (164, 176, 160)}, face=(PLASTER, PLASTER + 1))


def bags(k, i):
    """Rubbish bags waiting for the truck."""
    r = np.random.default_rng(60 + i)
    a = np.zeros((26, 20, 14), np.uint8)
    X, Z, U = np.meshgrid(np.arange(26), np.arange(20), np.arange(14), indexing="ij")
    for _ in range(4 + i):
        x, z, q = r.uniform(5, 21), r.uniform(5, 15), r.uniform(3.6, 5.2)
        on = ((X - x) / q) ** 2 + ((Z - z) / q) ** 2 + ((U - q * 0.75) / (q * 0.85)) ** 2 < 1
        a[on] = PLAST + int(r.integers(0, 3))
        a[int(x), int(z), min(13, int(q * 1.6)):min(14, int(q * 1.6) + 2)] = PLAST
    return k.add(f"bags{i}", a, {PLAST: (30, 31, 33), PLAST + 1: (38, 39, 42), PLAST + 2: (24, 25, 27)})


def boxes(k, i):
    """Cardboard and fruit crates by a back door."""
    r = np.random.default_rng(80 + i)
    a = np.zeros((28, 18, 26), np.uint8)
    pal = {WOOD: (158, 122, 82), WOOD + 1: (142, 108, 70), WOOD + 2: (176, 140, 98), WOOD + 3: (104, 80, 52)}
    for x0, z0, h0 in ((0, 0, 0), (14, 1, 0), (1, 2, 1), (13, 0, 1)):
        if h0 and r.random() < 0.35:
            continue
        w, d, h = int(r.integers(9, 13)), int(r.integers(9, 14)), int(r.integers(7, 12))
        z = 0 if not h0 else int(max(np.nonzero(a[x0:x0 + w, z0:z0 + d].any(axis=(0, 1)))[0].max(initial=-1) + 1, 0))
        h = min(h, 26 - z)
        c = WOOD + int(r.integers(0, 3))
        a[x0:x0 + w, z0:z0 + d, z:z + h] = c
        a[x0 + w // 2, z0:z0 + d, z + h - 1] = WOOD + 3
        a[x0 + 1:x0 + w - 1, z0 + 1:z0 + d - 1, z + 1:z + h - 1] = 0
    return k.add(f"boxes{i}", a, pal)


def pallets(k, i):
    a = np.zeros((24, 24, 3 * (2 + 2 * i)), np.uint8)
    for n in range(2 + 2 * i):
        for x in (0, 11, 22):
            a[x:x + 2, :, 3 * n:3 * n + 2] = WOOD + 1
        for z in range(0, 24, 4):
            a[:, z:z + 3, 3 * n + 2] = WOOD + (n + z // 4) % 2
    return k.add(f"pallets{i}", a, {WOOD: (150, 120, 84), WOOD + 1: (128, 100, 68)})


def bricks(k):
    a = np.zeros((22, 18, 18), np.uint8)
    a[:, :, 0:3] = WOOD
    a[2:20, :, 0:2] = 0
    X, Z, U = np.meshgrid(np.arange(20), np.arange(16), np.arange(15), indexing="ij")
    a[1:21, 1:17, 3:18] = 89 + ((X // 4 + Z // 2 + U // 2) % 3)
    return k.add("bricks", a, {WOOD: (140, 110, 74), 89: (136, 70, 54), 90: (124, 62, 48), 91: (148, 82, 62)})


def sandheap(k):
    a = np.zeros((44, 40, 16), np.uint8)
    X, Z = np.meshgrid(np.arange(44) - 21.5, np.arange(40) - 19.5, indexing="ij")
    h = 15 * (1 - np.hypot(X / 22, Z / 20)) + np.random.default_rng(5).normal(0, 0.5, X.shape)
    for u in range(16):
        a[..., u][h > u] = 33 + u % 2
    return k.add("sandheap", a, {33: (190, 170, 128), 34: (182, 162, 120)})


def mixer(k):
    a = np.zeros((22, 26, 28), np.uint8)
    X, Z, U = np.meshgrid(np.arange(22) - 10.5, np.arange(26) - 12.5, np.arange(28) - 17.5, indexing="ij")
    r = np.sqrt(X ** 2 + (U * 0.95) ** 2)
    drum = (r < 9 - 0.045 * Z ** 2) & (np.abs(Z) < 11)
    a[drum] = METAL
    a[drum & (np.abs(Z) < 1)] = METAL + 1
    a[(r < 4) & (Z > 8) & (Z < 11)] = 0
    a[1:3, 3:23, 0:2] = METAL + 1
    a[19:21, 3:23, 0:2] = METAL + 1
    for z in (5, 20):
        a[1:3, z:z + 2, 0:16] = METAL + 1
        a[19:21, z:z + 2, 0:16] = METAL + 1
    return k.add("mixer", a, {METAL: (206, 122, 40), METAL + 1: (60, 60, 60)})


def flowers(k, i):
    """Buckets of flowers in front of a shop."""
    r = np.random.default_rng(20 + i)
    a = np.zeros((32, 14, 18), np.uint8)
    pal = {METAL: (140, 146, 148), 17: (72, 110, 58), WOOD: (120, 88, 58)}
    a[:, 0:14, 0:2] = WOOD
    for n, c in enumerate(((214, 62, 70), (236, 190, 60), (230, 226, 220), (156, 92, 168))):
        pal[PLAST + n] = c
        x0, z0 = 1 + 8 * n, 3 + (n + i) % 2 * 3
        a[x0:x0 + 6, z0:z0 + 6, 2:8] = METAL
        for _ in range(26):
            x, z, h = x0 + int(r.integers(0, 6)), z0 + int(r.integers(0, 6)), int(r.integers(10, 17))
            a[x, z, 8:h] = np.where(a[x, z, 8:h] == 0, 17, a[x, z, 8:h])
            a[x, z, h] = PLAST + n
    return k.add(f"flowers{i}", a, pal)


def cart(k):
    """A street food cart under a striped umbrella."""
    a = np.zeros((44, 40, 48), np.uint8)
    a[6:38, 12:28, 8:21] = METAL
    a[6:38, 12:28, 21:22] = METAL + 1
    a[8:20, 14:26, 22:24] = METAL + 2
    a[24:36, 15:25, 22:27] = GLASS
    X, U = np.meshgrid(np.arange(44), np.arange(48), indexing="ij")
    for x in (12, 31):
        w = np.hypot(X - x, U - 5) < 5.2
        a[:, 11, :][w] = PLAST
        a[:, 28, :][w] = PLAST
    a[21:23, 19:21, 22:46] = METAL + 1
    X, Z = np.meshgrid(np.arange(44) - 21.5, np.arange(40) - 19.5, indexing="ij")
    q, sec = np.hypot(X, Z), (np.floor((np.arctan2(Z, X) + math.pi) / (math.pi / 5)).astype(int) % 2)
    for d in range(6):
        on = (q < 20 - 3.4 * d) & (q >= 20 - 3.4 * (d + 1)) if d < 5 else q < 3
        a[..., 41 + d][on] = PLASTER + sec[on]
    return k.add("cart", a, {METAL: (176, 180, 180), METAL + 1: (120, 124, 126), METAL + 2: (76, 78, 80), GLASS: (190, 206, 208), PLAST: (34, 34, 36),
                             PLASTER: (196, 54, 44), PLASTER + 1: (236, 228, 208)})


def gasmeter(k):
    """Gas meter and pipe on a back wall. It can blow (script/life.lua)."""
    a = np.zeros((14, 8, 26), np.uint8)
    a[1:3, 0:2, 0:26] = METAL
    a[1:12, 0:2, 13:15] = METAL
    a[4:12, 1:7, 4:12] = METAL + 1
    a[5:7, 1:3, 12:14] = METAL
    a[9:11, 1:3, 12:14] = METAL
    a[6:10, 7, 8:11] = PLASTER
    a[0:4, 2:4, 17:19] = PLAST
    return k.add("gasmeter", a, {METAL: (196, 166, 60), METAL + 1: (160, 164, 162), PLASTER: (228, 228, 220), PLAST: (178, 40, 34)})


def flat_sign(k, lines, look):
    """A painted board over a shop door, up to 2.7 m wide."""
    back, ink = look
    m = [text_mask(t) for t in lines]
    w = min(56, max(q.shape[0] for q in m) + 6)
    h = 7 * len(m) + 3
    a = np.zeros((w, 2, h), np.uint8)
    a[:, 0, :] = WOOD
    a[:, 1, [0, -1]] = WOOD + 1
    a[[0, -1], 1, :] = WOOD + 1
    for n, q in enumerate(m):
        x0, u0 = (w - q.shape[0]) // 2, h - 7 * (n + 1)
        cut = q[:max(0, w - 2 * max(0, x0))]
        a[max(0, x0):max(0, x0) + cut.shape[0], 1, u0:u0 + 5][cut] = PLASTER
    return k.add("sign_" + "_".join(lines).replace(" ", "_").replace("'", "").replace("&", "n").lower() + f"_{back[0]}", a,
                 {WOOD: back, WOOD + 1: shade(ink, 0.8), PLASTER: ink}, face=(PLASTER,))


def blade_sign(k, word, look):
    """A sign that stands out from the wall, readable along the street from both sides. Its back edge is on the wall."""
    back, ink = look
    q = text_mask(word)
    w = q.shape[0] + 6
    a = np.zeros((3, w + 3, 13), np.uint8)
    a[0:3, 3:, 1:12] = PLAST
    a[1, 0:w + 3, 12] = METAL
    a[1, 0:3, 9] = METAL
    a[1, 3:, 1:12] = PLAST + 1
    z0 = 3 + 3
    for u in range(5):
        for x in range(q.shape[0]):
            if q[x, u]:
                a[2, z0 + q.shape[0] - 1 - x, 4 + u] = PLASTER          # seen from the +x side
                a[0, z0 + x, 4 + u] = PLASTER
    return k.add(f"blade_{word.replace(' ', '_').lower()}_{back[0]}", a, {PLAST: back, PLAST + 1: shade(back, 0.8), METAL: (44, 46, 48), PLASTER: ink},
                 emit={PLASTER: (0.55, 1)}, face=(PLASTER,))


def awning(k, width, i):
    """A striped shop awning, one metre deep. Its back edge is on the wall."""
    w = max(16, min(120, int(round(width / S / 4)) * 4))
    a = np.zeros((w, 20, 16), np.uint8)
    band = np.where((np.arange(w) - w // 2) // 6 % 2 == 0, PLAST, PLAST + 1).astype(np.uint8)
    for z in range(20):
        u = 15 - z // 2
        a[:, z, u - 1:u + 1] = band[:, None]
    a[:, 19, 2:6] = band[:, None]
    a[(np.arange(w) - w // 2) % 6 == 0, 19, 2] = 0
    for x in (1, w - 2):
        a[x, 0:19, 6] = METAL
        a[x, 0, 6:14] = METAL
    c0, c1 = AWNING[i % len(AWNING)]
    return k.add(f"awning_{w}_{i % len(AWNING)}", a, {PLAST: c0, PLAST + 1: c1, METAL: (54, 56, 58)})


def stall(k, i):
    """A market stall under a striped roof: fruit, vegetables, books or flowers on the table."""
    r = np.random.default_rng(40 + i)
    a = np.zeros((60, 38, 52), np.uint8)
    for x in (1, 57):
        for z in (1, 35):
            a[x:x + 2, z:z + 2, 0:43 + (4 if z == 1 else 0)] = WOOD + 1
    band = np.where(np.arange(60) // 6 % 2 == 0, PLASTER, PLASTER + 1).astype(np.uint8)
    for z in range(38):
        u = 50 - z // 5
        a[:, z, u - 1:u + 1] = band[:, None]
    a[:, 37, 39:43] = band[:, None]
    a[:, 0, 45:49] = band[:, None]
    a[3:57, 14:33, 16:18] = WOOD
    a[3:57, 32, 3:16] = PLASTER + 2                                    # the cloth in front of the table
    for x in (4, 54):
        a[x:x + 2, 15:17, 0:16] = WOOD + 1
    what = i % 4
    tones = [[(206, 52, 40), (236, 150, 44), (150, 176, 62), (240, 208, 70)], [(86, 132, 58), (214, 104, 40), (120, 54, 92), (196, 48, 40)],
             [(52, 78, 118), (142, 44, 38), (214, 196, 150), (60, 92, 70)], [(214, 62, 70), (236, 190, 60), (230, 226, 220), (156, 92, 168)]][what]
    pal = {WOOD: (150, 112, 72), WOOD + 1: (108, 78, 50), PLASTER: AWNING[i % len(AWNING)][0], PLASTER + 1: AWNING[i % len(AWNING)][1], PLASTER + 2: shade(AWNING[i % len(AWNING)][0], 0.8), 17: (72, 110, 58)}
    pal.update({PLAST + n: c for n, c in enumerate(tones)})
    for n in range(5):
        x0, c = 4 + n * 10 + n // 2, PLAST + (n + i) % 4
        if what == 2:                                                  # books: spines side by side
            for x in range(x0, x0 + 9):
                a[x, 18:28, 18:18 + int(r.integers(4, 7))] = PLAST + int(r.integers(0, 4))
            continue
        a[x0:x0 + 9, 16:30, 18:21] = WOOD
        a[x0 + 1:x0 + 8, 17:29, 19:21] = c if what < 3 else 17
        for _ in range(60):
            x, z = x0 + 1 + int(r.integers(0, 7)), 17 + int(r.integers(0, 12))
            if what == 3:
                h = int(r.integers(23, 29)); a[x, z, 21:h] = 17; a[x, z, h] = PLAST + int(r.integers(0, 4))
            else:
                a[x, z, 21:22 + int(r.random() < 0.35)] = c
    return k.add(f"stall{i}", a, pal)


def wheelie(k, i):
    a = np.zeros((12, 15, 22), np.uint8)
    a[1:11, 2:13, 2:12] = PLAST
    a[1:11, 1:14, 12:19] = PLAST
    a[0:12, 1:15, 19:21] = PLAST + 1
    a[2:10, 0:2, 18:20] = PLAST + 1
    a[0:2, 1:5, 0:4] = PLAST + 2
    a[10:12, 1:5, 0:4] = PLAST + 2
    a[4:8, 13, 13:17] = PLASTER
    c = [(48, 82, 56), (44, 66, 104), (78, 80, 82)][i]
    return k.add(f"wheelie{i}", a, {PLAST: c, PLAST + 1: shade(c, 0.7), PLAST + 2: (26, 26, 28), PLASTER: (222, 222, 214)})


def aircon(k):
    """An air conditioner on brackets; its back is on the wall."""
    a = np.zeros((18, 10, 14), np.uint8)
    a[1:17, 1:9, 2:13] = METAL
    X, U = np.meshgrid(np.arange(18) - 8.5, np.arange(14) - 7.0, indexing="ij")
    a[:, 8, :][np.hypot(X, U) < 4.6] = METAL + 1
    a[:, 9, :][(np.hypot(X, U) < 4.6) & (np.arange(14) % 2 == 0)[None, :]] = METAL + 2
    for x in (3, 14):
        a[x, 0:8, 1] = METAL + 2
    return k.add("aircon", a, {METAL: (196, 196, 188), METAL + 1: (44, 46, 48), METAL + 2: (132, 134, 132)})


def pipe(k, h):
    """A drain pipe, h metres tall, its back on the wall."""
    n = max(20, min(150, int(h / S)))
    a = np.zeros((5, 5, n), np.uint8)
    a[1:4, 1:4, :] = METAL
    a[1:4, 3:5, 0:3] = METAL
    for u in range(12, n, 34):
        a[0:5, 0:4, u] = METAL + 1
    return k.add(f"pipe{n}", a, {METAL: (92, 88, 80), METAL + 1: (62, 60, 56)})


def walllamp(k):
    a = np.zeros((6, 9, 10), np.uint8)
    a[2:4, 0:7, 8:10] = METAL
    a[1:5, 0, 5:10] = METAL
    a[0:6, 3:9, 6:8] = METAL
    a[1:5, 4:8, 3:6] = 8
    return k.add("walllamp", a, {METAL: (40, 46, 44), 8: (255, 222, 156)}, emit={8: (0.8, 1)})


def posters(k, i, words):
    """Bills pasted on a wall."""
    r = np.random.default_rng(60 + i)
    a = np.zeros((46, 1, 20), np.uint8)
    cols = [(206, 72, 46), (232, 206, 120), (60, 92, 120), (226, 222, 208), (120, 60, 96), (74, 118, 84)]
    pal = {PLASTER + 10: (40, 38, 38)}
    for n in range(3):
        c, u0 = PLASTER + n, int(r.integers(0, 3))
        pal[c] = cols[(i * 2 + n) % 6]
        a[n * 16:n * 16 + 14, 0, u0:u0 + 17] = c
        q = text_mask(words[(i + n) % len(words)][:3])
        a[n * 16 + 1:n * 16 + 1 + q.shape[0], 0, u0 + 10:u0 + 15][q] = PLASTER + 10
        a[n * 16 + 2:n * 16 + 12, 0, u0 + 3:u0 + 8:2] = PLASTER + 10
    return k.add(f"posters{i}", a, dict(sorted(pal.items())), face=(PLASTER + 10,))


def lightstring(k, metres):
    """A sagging wire with a warm bulb every half metre, drawn as one piece."""
    n = max(20, min(250, int(metres / S / 5) * 5))
    sag = max(3, min(16, n // 12))
    a = np.zeros((n, 2, sag + 5), np.uint8)
    x = np.arange(n)
    u = (4 + sag * (2 * x / (n - 1) - 1) ** 2).round().astype(int)
    for i in range(n):
        lo = min(u[i], u[max(0, i - 1)], u[min(n - 1, i + 1)])
        a[i, 0, min(lo + 1, u[i]):u[i] + 1] = PLAST
        if i % 10 == 5:
            a[i:i + 2, 0:2, u[i] - 3:u[i]] = 8
    return k.add(f"lights{n}", a, {PLAST: (30, 30, 32), 8: (255, 220, 150)}, emit={8: (0.9, 1)})


def washline(k, metres, i):
    """A line across a lane with washing on it: shirts, towels, sheets, trousers, one voxel thick."""
    r = np.random.default_rng([77, i])
    n = max(20, min(250, int(metres / S / 5) * 5))
    n += n % 2
    a = np.zeros((n, 2, 30), np.uint8)
    top, pal = 28, {PLAST: (196, 196, 190)}
    for j, c in enumerate(((232, 232, 226), (206, 72, 60), (86, 128, 176), (228, 196, 96), (120, 160, 120), (60, 66, 88), (222, 170, 170))):
        pal[PLASTER + j] = c
    a[:, :, top:30] = PLAST
    x = int(r.integers(4, 10)) // 2 * 2
    while x < n - 8:
        c, what = PLASTER + int(r.choice([0, 0, 0, 1, 2, 3, 4, 5, 6])), r.integers(0, 4)
        if what == 0:                                      # shirt
            w, h = 12, 14
            a[x:x + w, :, top - 4:top], a[x + 2:x + w - 2, :, top - h:top] = c, c
        elif what == 1:                                    # trousers
            w, h = 8, 18
            a[x:x + w, :, top - h:top], a[x + 2:x + 6, :, top - h:top - 6] = c, 0
        else:                                              # towel, sheet
            w, h = (10, 16) if what == 2 else (22, 20)
            a[x:x + w, :, top - h:top] = c
        x += w + int(r.integers(1, 5)) * 2
    return k.add(f"washline{n}_{i}", a, dict(sorted(pal.items())))


def banner(k, i):
    """A cloth banner on two arms, for a lamp post at its back edge."""
    a = np.zeros((2, 15, 34), np.uint8)
    a[0, 0:15, [2, 32]] = METAL
    a[0, 2:14, 3:32] = PLAST
    a[0, 2:14, 3:10] = PLAST + 1
    Z, U = np.meshgrid(np.arange(15) - 7.5, np.arange(34) - 21, indexing="ij")
    a[0][(np.hypot(Z, U) < 4) & (a[0] == PLAST)] = PLAST + 1
    c0, c1 = AWNING[i % len(AWNING)]
    return k.add(f"banner{i % len(AWNING)}", a, {METAL: (44, 46, 48), PLAST: c0, PLAST + 1: c1})


def basket(k):
    """A hanging basket of flowers on an arm."""
    r = np.random.default_rng(5)
    a = np.zeros((12, 16, 20), np.uint8)
    a[5:7, 0:11, 18] = METAL
    a[5:7, 9:11, 9:18] = METAL
    X, Z = np.meshgrid(np.arange(12) - 5.5, np.arange(16) - 9.5, indexing="ij")
    for u in range(3, 12):
        on = np.hypot(X, Z) < (2.5 + 0.8 * (u - 3) if u < 7 else 6.2 - 0.7 * (u - 7))
        a[..., u][on] = WOOD if u < 6 else 17
    top = np.argwhere((a == 17))
    for x, z, u in top[r.random(len(top)) < 0.3]:
        a[x, z, u] = PLAST + int(r.integers(0, 3))
    return k.add("basket", a, {METAL: (44, 46, 48), WOOD: (96, 70, 46), 17: (70, 112, 56), PLAST: (222, 70, 90), PLAST + 1: (240, 200, 80), PLAST + 2: (236, 230, 226)})


def column(k):
    """A round poster column with a small roof."""
    a = np.zeros((26, 26, 62), np.uint8)
    X, Z = np.meshgrid(np.arange(26) - 12.5, np.arange(26) - 12.5, indexing="ij")
    q, sec = np.hypot(X, Z), np.floor((np.arctan2(Z, X) + math.pi) / (math.pi / 4)).astype(int) % 8
    a[q < 11, 0:6] = METAL
    for u in range(6, 50):
        ring = q < 10
        a[..., u][ring] = (PLASTER + (sec + (u > 28) * 3) % 5)[ring] if u not in (6, 27, 28, 49) else METAL + 1
    for u, rr in ((50, 12.6), (51, 12.6), (52, 11), (53, 9), (54, 7), (55, 5), (56, 3.2), (57, 2.2), (58, 1.6)):
        a[..., u][q < rr] = METAL
    return k.add("column", a, {METAL: (46, 72, 60), METAL + 1: (64, 92, 78), PLASTER: (214, 196, 150), PLASTER + 1: (190, 74, 50), PLASTER + 2: (72, 104, 128),
                               PLASTER + 3: (228, 222, 206), PLASTER + 4: (222, 170, 70)})


def pole(k):
    a = np.zeros((4, 4, 76), np.uint8)
    a[1:3, 1:3, :] = WOOD
    a[:, :, 0:3] = METAL
    return k.add("pole", a, {WOOD: (112, 82, 54), METAL: (60, 62, 64)})


def tall_sign(k, word, look):
    """A big upright sign with lit letters one above the other. Its back edge is on the wall."""
    back, ink = look
    n, h = len(word), 18 * len(word) + 5
    a = np.zeros((4, 20, h), np.uint8)
    a[:, 3:20, :] = PLAST
    a[1:3, 3:20, [0, -1]] = PLASTER + 1
    a[1:3, 19, :] = PLASTER + 1
    a[1:3, 0:3, [6, 7, h - 8, h - 7]] = METAL
    for i, ch in enumerate(word):
        m = np.kron(text_mask(ch), np.ones((3, 3), bool))                               # 9 wide, 15 tall
        u0 = h - 18 * (i + 1) - 1
        a[3, 7:16, u0:u0 + 15][m[::-1]] = PLASTER
        a[0, 7:16, u0:u0 + 15][m] = PLASTER
    return k.add(f"tall_{word.lower()}_{back[0]}", a, {PLAST: back, PLASTER: ink, PLASTER + 1: shade(ink, 0.8), METAL: (44, 46, 48)}, emit={PLASTER: (0.7, 1)}, face=(PLASTER,))


# ------------------------------------------------------------------------------------------------ invented shop names
AWNING = [((150, 38, 34), (232, 226, 212)), ((38, 82, 62), (228, 220, 200)), ((38, 58, 100), (228, 224, 214)), ((196, 140, 48), (238, 230, 210)),
          ((72, 72, 76), (206, 202, 192)), ((104, 44, 66), (226, 212, 200)), ((62, 118, 128), (236, 230, 214))]
BILLS = {"en": ["GIG", "ART", "NOW", "FUN", "MAY"], "pt": ["SOM", "MAR", "SOL", "RUA"], "": ["POP", "ART", "NOW"]}      # three letters fit on a bill
FIRST = ["FOGHORN", "LANTERNS", "CEDAR", "RUSTY GULL", "COPPERS", "SEVEN BELLS", "TALL PINE", "OLD ROPE", "PLUM CRAB", "PAPER BOAT", "IRON SPOON", "LATE TIDE",
         "ODD DOOR", "LUCKY OAR", "HALF ANCHOR", "WET BOOTS", "LOUD KETTLE", "CORNER", "MOSSY OWL", "SLEEPY CAT"]
WORDS = {
    "en": {"dining": ["GRILL", "NOODLES", "DINER", "PIZZA", "TACOS", "FISH HOUSE", "KITCHEN"], "cafe": ["COFFEE", "BAKERY", "ESPRESSO", "TEA ROOM"],
           "bar": ["BAR", "TAVERN", "TAP ROOM", "SALOON"], "shop": ["BOOKS", "RECORDS", "HARDWARE", "ANTIQUES", "FLOWERS", "SHOES", "TOYS", "TAILOR", "PRINTS", "MARKET"],
           "gallery": ["GALLERY"], "lobby": ["HOTEL"]},
    "pt": {"dining": ["TASCA", "GRELHA", "COZINHA", "PIZZARIA"], "cafe": ["CAFE", "PADARIA", "PASTELARIA"], "bar": ["BAR", "ADEGA", "GINJA"],
           "shop": ["LIVROS", "FLORES", "MERCEARIA", "SAPATOS", "AZULEJOS", "DISCOS", "TALHO"], "gallery": ["GALERIA"], "lobby": ["HOTEL"]},
    "": {"dining": ["RESTAURANT", "PIZZA", "GRILL"], "cafe": ["CAFE", "ESPRESSO"], "bar": ["BAR"], "shop": ["MARKET", "BAZAR"], "gallery": ["GALERIE"], "lobby": ["HOTEL"]}}
FIRST_PT = ["LUA", "GAIVOTA", "SARDINHA", "DO BECO", "DA AVO", "VELHA", "ANDORINHA", "DO CAIS", "AZUL", "DA ESQUINA"]
LOOKS = [((44, 62, 54), (232, 222, 190)), ((120, 34, 30), (238, 228, 204)), ((34, 44, 68), (228, 206, 140)), ((222, 214, 196), (46, 44, 42)),
         ((70, 50, 36), (230, 204, 150)), ((28, 30, 32), (226, 224, 216)), ((190, 140, 52), (40, 36, 32))]
CHALK = {"en": {"dining": ["LUNCH", "SOUP", "OPEN"], "cafe": ["COFFEE", "OPEN"], "bar": ["BEER", "MUSIC"], "shop": ["OPEN", "SALE"], "gallery": ["ART"]},
         "pt": {"dining": ["ALMOCO", "SOPA"], "cafe": ["CAFE", "BOLOS"], "bar": ["VINHO"], "shop": ["ABERTO"], "gallery": ["ARTE"]},
         "": {"dining": ["MENU"], "cafe": ["CAFE"], "bar": ["BAR"], "shop": ["OPEN"], "gallery": ["ART"]}}


MORE = {   # words of the shops, a second line, bills of three letters, chalk boards
    "fr": ({"dining": ["BISTROT", "CREPERIE", "BRASSERIE", "GRILL"], "cafe": ["CAFE", "PATISSERIE", "BOULANGERIE", "SALON DE THE"], "bar": ["BAR", "CAVE", "BAR A VINS"],
            "shop": ["LIBRAIRIE", "FLEURS", "FROMAGERIE", "EPICERIE", "TABAC", "DISQUES", "JOUETS", "TAILLEUR"], "gallery": ["GALERIE"], "lobby": ["HOTEL"]},
           ["DU COIN", "LE HIBOU", "DE LA GARE", "LA LANTERNE", "DU PORT", "LE CHAT GRIS", "DES HALLES", "LA MANSARDE", "VIEUX PONT"], ["BAL", "ART", "JEU"],
           {"dining": ["MENU", "SOUPE"], "cafe": ["CAFE", "TARTES"], "bar": ["VIN"], "shop": ["OUVERT"], "gallery": ["ART"]}),
    "de": ({"dining": ["GASTHAUS", "IMBISS", "GRILL", "SUPPEN"], "cafe": ["CAFE", "BAECKEREI", "KONDITOREI"], "bar": ["BAR", "KNEIPE", "WEINSTUBE"],
            "shop": ["BUECHER", "BLUMEN", "APOTHEKE", "METZGEREI", "SCHUHE", "SPIELZEUG", "KIOSK"], "gallery": ["GALERIE"], "lobby": ["HOTEL"]},
           ["AM ECK", "ZUR LATERNE", "ALTE POST", "ZUM IGEL", "AM MARKT", "ZUR LINDE", "BLAUER HAHN", "AM TOR"], ["ROT", "TON", "MAI"],
           {"dining": ["SUPPE", "HEUTE"], "cafe": ["KAFFEE", "KUCHEN"], "bar": ["BIER"], "shop": ["OFFEN"], "gallery": ["KUNST"]}),
    "es": ({"dining": ["TAPAS", "PARRILLA", "COMIDAS", "PIZZERIA"], "cafe": ["CAFE", "PANADERIA", "CHURROS"], "bar": ["BAR", "BODEGA", "CANTINA"],
            "shop": ["LIBROS", "FLORES", "ZAPATOS", "MERCADO", "FARMACIA", "DISCOS", "JUGUETES"], "gallery": ["GALERIA"], "lobby": ["HOTEL"]},
           ["LA ESQUINA", "EL FARO", "LA LUNA", "EL BUHO", "DEL PUERTO", "LA ABUELA", "TRES GATOS", "EL PATIO"], ["SOL", "MAR", "VOZ"],
           {"dining": ["MENU", "SOPA"], "cafe": ["CAFE"], "bar": ["VINO"], "shop": ["ABIERTO"], "gallery": ["ARTE"]}),
    "it": ({"dining": ["TRATTORIA", "PIZZERIA", "OSTERIA"], "cafe": ["CAFFE", "GELATERIA", "PANIFICIO"], "bar": ["BAR", "ENOTECA"],
            "shop": ["LIBRI", "FIORI", "SCARPE", "MERCERIA", "SALUMERIA", "GIOCATTOLI", "ALIMENTARI"], "gallery": ["GALLERIA"], "lobby": ["ALBERGO"]},
           ["DEL PORTO", "LA LANTERNA", "DA NONNO", "IL GUFO", "DEL PONTE", "TRE GATTI", "LA LUNA", "ALL ANGOLO"], ["ORA", "BLU", "VIA"],
           {"dining": ["PRANZO", "ZUPPA"], "cafe": ["CAFFE", "GELATO"], "bar": ["VINO"], "shop": ["APERTO"], "gallery": ["ARTE"]}),
    "nl": ({"dining": ["EETHUIS", "GRILL", "PANNENKOEK"], "cafe": ["KOFFIE", "BAKKERIJ"], "bar": ["BAR", "PROEFLOKAAL"],
            "shop": ["BOEKEN", "BLOEMEN", "KAAS", "SCHOENEN", "FIETSEN", "SPEELGOED"], "gallery": ["GALERIE"], "lobby": ["HOTEL"]},
           ["DE HOEK", "DE UIL", "OUDE BRUG", "DE KRAAN", "AAN ZEE", "DE LANTAARN"], ["ZON", "NU", "MEI"],
           {"dining": ["SOEP"], "cafe": ["KOFFIE", "TAART"], "bar": ["BIER"], "shop": ["OPEN"], "gallery": ["KUNST"]}),
    "ja": ({"dining": ["RAMEN", "SUSHI", "SOBA", "UDON", "CURRY", "YAKITORI"], "cafe": ["COFFEE", "KISSATEN", "BAKERY"], "bar": ["IZAKAYA", "SNACK", "SAKE BAR"],
            "shop": ["BOOKS", "HANA", "RECORDS", "KIMONO", "TOYS", "TABAKO"], "gallery": ["GALLERY"], "lobby": ["RYOKAN"]},
           ["NEKO", "TSUKI", "KAWA", "FUKURO", "YAMA", "MINATO", "HOSHI", "MOMIJI"], ["RAI", "UMI", "ART"],
           {"dining": ["RAMEN", "LUNCH"], "cafe": ["COFFEE"], "bar": ["SAKE"], "shop": ["OPEN"], "gallery": ["ART"]})}
for _l, (_w, _f, _b, _c) in MORE.items():
    WORDS[_l], BILLS[_l], CHALK[_l] = _w, _b, _c
STREET_WORDS = {"fr": r"^(rue|quai|impasse|chemin|all[e\u00e9]e|ruelle|sentier|cour|villa|faubourg)\b", "de": r"(stra(ss|\u00df)e|gasse|platz|weg|ufer|allee|damm)$",
                "es": r"^(calle|carrer|avenida|paseo|plaza|callej[o\u00f3]n|camino|ronda)\b", "pt": r"^(rua|travessa|largo|beco|pra[c\u00e7]a|cal[c\u00e7]ada|escadinhas)\b",
                "it": r"^(via|viale|piazza|piazzale|corso|vicolo|fondamenta|strada|riva)\b", "nl": r"(straat|gracht|plein|kade|laan|steeg|dijk)$",
                "en": r"\b(street|road|avenue|lane|drive|way|court|highway|close|terrace|crescent|alley)( (north|south|east|west|n|s|e|w|nw|ne|sw|se))?$"}
ELSEWHERE = {"japan": "ja", "united states, canada": "en", "southern united states": "en", "australia, new zealand": "en", "britain": "en"}
LANG = [None]                                             # of the map being built, from its street names


def speak(names, region, at=None):
    """The language on the signs: what the street names of the place are in. They are in the data everywhere, a country is not."""
    import re
    n = {la: sum(bool(re.search(w, (s or "").strip().lower())) for s in names) for la, w in STREET_WORDS.items()}
    if (at and 43.5 <= at[0] <= 47 and 6.7 <= at[1] <= 14) or n["it"] > n["es"]:              # Venice has its "calle" too
        n["it"], n["es"] = n["it"] + n["es"], 0
    best = max(n, key=n.get)
    LANG[0] = best if n[best] >= max(1, 0.15 * sum(bool(s) for s in names)) else ELSEWHERE.get(region, "")
    return LANG[0]


def language(place):
    p = (place or "").lower()
    if LANG[0]:
        return LANG[0]
    if any(w in p for w in ("portugal", "brazil", "brasil")):
        return "pt"
    return "en" if not p or any(w in p for w in ("washington", "oregon", "california", "usa", "united states", "united kingdom", "england", "scotland", "ireland",
                                                 "canada", "australia", "new zealand", ", ny", "new york", "texas", "illinois", "massachusetts")) else ""


def big_words(place):
    """Words for a sign on a roof: short ones, as the shops of the place would have them."""
    return sorted({w for use in ("hotel", "dining", "bar", "cafe", "shop") for w in WORDS[language(place)].get(use, []) if 4 <= len(w) <= 8 and " " not in w})


def names(lang, use, rnd):
    """(lines of the board, short word for a sign that stands out)"""
    word = rnd.choice(WORDS[lang].get(use) or WORDS[lang]["shop"])
    if lang == "":
        return [word], word
    if lang == "pt" or lang in MORE:
        return [word, rnd.choice(FIRST_PT if lang == "pt" else MORE[lang][1])], word
    return [rnd.choice(FIRST), word], word


# ------------------------------------------------------------------------------------------------ where they go
class Street:
    """Finds room on the pavement. Everything placed is remembered, so nothing stands in anything else."""

    def __init__(self, G, aoi, bpolys, btree, taken, start, ground_kind, near):
        self.G, self.inner, self.bpolys, self.btree = G, aoi.buffer(-3), bpolys, btree
        self.road, self.junc, self.start, self.kind, self.near = G["road_poly"], G.get("junctions"), start, ground_kind, near
        self.fixed = STRtree(taken) if taken else None
        self.used, self.cells = [], {}
        self.cross = STRtree(G["crossings"]) if G["crossings"] else None

    def free(self, p, r, wall=0.0, kerb=0.25, kinds=(3, 5, 8), corner=1.0, gap=0.35):
        """Room for something of radius r at p: on the pavement, off the road, clear of walls, crossings and other things."""
        if self.start.distance(p) < r + 3.5:                                    # the first player stands here and looks around
            return False
        if not self.inner.contains(p) or self.road.distance(p) < r + kerb or (self.junc is not None and self.junc.distance(p) < corner):
            return False
        if any(self.kind(self.G, p.x + dx * r, p.y + dz * r) not in kinds for dx, dz in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))):
            return False
        if self.btree is not None and any(self.bpolys[int(i)].distance(p) < r + wall for i in self.btree.query(p.buffer(r + wall))):
            return False
        if self.cross is not None and len(self.cross.query(p.buffer(r + 1.6))) and any(p.distance(self.G["crossings"][int(i)]) < r + 1.6 for i in self.cross.query(p.buffer(r + 1.6))):
            return False
        if self.fixed is not None and any(self.fixed.geometries[int(i)].distance(p) < r + gap for i in self.fixed.query(p.buffer(r + gap))):
            return False
        cx, cz = int(p.x // 4), int(p.y // 4)
        return all(math.hypot(p.x - x, p.y - z) > r + q + gap for i in (-1, 0, 1) for j in (-1, 0, 1) for x, z, q in self.cells.get((cx + i, cz + j), ()))

    def take(self, p, r):
        self.cells.setdefault((int(p.x // 4), int(p.y // 4)), []).append((p.x, p.y, r))
        self.used.append(p)

    def busy(self, p):
        """1 where the player starts, 0.2 at the edge of the walked area, 0 beyond."""
        d = p.distance(self.start)
        return 0.0 if d > self.near else max(0.2, 1.0 - 0.8 * d / self.near)


HOMES = (None, "", "living", "kitchen", "bedroom", "bath", "apartments", "house", "garage")      # what lies behind a front door that is no shop


def along(road, step, rnd):
    """(point on the axis, unit vector along) every step metres."""
    g, s = road["g"], rnd.uniform(3, 6)
    while s < g.length - 3:
        p, q = g.interpolate(s), g.interpolate(min(g.length, s + 0.5))
        n = math.hypot(q.x - p.x, q.y - p.y) or 1.0
        yield s, p, (q.x - p.x) / n, (q.y - p.y) / n
        s += step


class Walls:
    """The outer walls of the ground floors as they were built, and what is cut into them. A thing on a wall needs both."""

    def __init__(self, walls, openings):
        self.walls, self.cells = walls, {}
        for o in openings:
            self.hang(*o)

    def hang(self, x, y, z, yaw, width, height, kind):
        """This piece of wall is taken: a window, a door, or something that hangs there."""
        self.cells.setdefault((int(x // 3), int(z // 3)), []).append((x, y, z, yaw, width, height, kind))

    def clear(self, x, z, y0, y1, r):
        """No window or door within r metres of the spot between two heights?"""
        cx, cz = int(x // 3), int(z // 3)
        return not any(math.hypot(o[0] - x, o[2] - z) < o[4] / 2 + r and o[1] < y1 and o[1] + o[5] > y0
                       for i in (-1, 0, 1) for j in (-1, 0, 1) for o in self.cells.get((cx + i, cz + j), ()))

    def of(self, x, z, yaw):
        """The wall a door stands in."""
        best = None
        for w in self.walls:
            if abs((w[4] - yaw + 180) % 360 - 180) < 2:
                L = math.dist(w[:2], w[2:4])
                t = ((x - w[0]) * (w[2] - w[0]) + (z - w[1]) * (w[3] - w[1])) / L
                d = abs((x - w[0]) * (w[3] - w[1]) - (z - w[1]) * (w[2] - w[0])) / L
                if -0.2 < t < L + 0.2 and d < 0.3 and (best is None or d < best[0]):
                    best = (d, w, t, L)
        return best


def squares(G, start, near):
    """Paved squares: [(points half a metre apart, distance to the edge, axis)], the one nearest to the start first."""
    from scipy.ndimage import distance_transform_edt, label
    from shapely.geometry import MultiPoint
    maps = G.get("layer_maps") or []
    if not maps:
        return []
    L = min(maps, key=lambda q: q["c"])
    k = max(1, int(round(0.5 / L["c"])))
    m = L["typ"][k // 2::k, k // 2::k] == 5
    if not m.any():
        return []
    d, (lab, n) = distance_transform_edt(m) * L["c"] * k, label(m)
    out = []
    for i in range(1, n + 1):
        zz, xx = np.nonzero(lab == i)
        if len(zz) * (L["c"] * k) ** 2 < 220:
            continue
        X, Z = (xx * k + k // 2 + 0.5) * L["c"] - L["outer"], (zz * k + k // 2 + 0.5) * L["c"] - L["outer"]
        far = float(np.hypot(X - start.x, Z - start.y).min())
        if far > near or d[zz, xx].max() < 5:
            continue
        r = list(MultiPoint(list(zip(X[::7], Z[::7]))).minimum_rotated_rectangle.exterior.coords)
        a, b = max(((p, q) for p, q in zip(r, r[1:])), key=lambda s: math.dist(*s))
        out.append((far, X, Z, d[zz, xx], math.atan2(b[1] - a[1], b[0] - a[0])))
    return [o[1:] for o in sorted(out, key=lambda o: o[0])]


def dress(out, G, aoi, bpolys, btree, taken, start, gy_at, ground_kind, rnd, real, doors, lib, place="", limit=750, near=190.0,
          walls=(), openings=(), awnings=(), lamps=(), addresses=(), wash=False, signs=None):
    """[xml], {what: how many}. real: points from the map data {kind: [Point]}; doors: [(use, x, y, z, yaw out of the wall)];
    walls: [(x0, z0, x1, z1, yaw, foot, top)]; openings: [(x, y, z, yaw, width, height, kind)]; awnings: [(x, y, z, yaw, width, house)]."""
    k, xml, n = Kit(out), [], {}
    st = Street(G, aoi, bpolys, btree, taken, start, ground_kind, near)
    lang = language(place)
    us = lang == "en"

    def put(name, p, yaw, r, what, prop=False, y=None, tags="", take=True):
        if len(xml) >= limit and what not in ("signs", "gas meters"):
            return False
        xml.append(k.xml(name, p.x, gy_at(p) if y is None else y, p.y, yaw, tags, prop))
        n[what] = n.get(what, 0) + 1
        if take:
            st.take(p, r)
        return True

    def lib_put(cat, p, yaw, r, what, contains=None, scale=1.0):
        it = lib.pick(cat, rnd, contains)
        if it and len(xml) < limit:
            xml.append(lib.xml(it, p.x, gy_at(p), p.y, yaw, scale))
            n[what] = n.get(what, 0) + 1
            st.take(p, r)

    lines = sorted((r for r in G["roads"] if r["cls"] in ("primary", "secondary", "tertiary", "residential", "unclassified", "living_street")
                    and r["g"].distance(start) < near), key=lambda r: r["g"].distance(start))

    def nearest_road(p):
        return min(lines, key=lambda r: r["g"].distance(p), default=None)

    def to_street(p, back):
        """The same spot, `back` metres behind the kerb of its street, and the yaw that faces the street."""
        r = nearest_road(p)
        if r is None or r["g"].distance(p) > r["w"] / 2 + 9:
            return None, 0.0
        q = r["g"].interpolate(r["g"].project(p))
        dx, dz = p.x - q.x, p.y - q.y
        d = math.hypot(dx, dz)
        if d < 0.5:
            return None, 0.0
        o = r["w"] / 2 + back
        return Point(q.x + dx / d * o, q.y + dz / d * o), math.degrees(math.atan2(-dx, -dz))

    wall = Walls(walls, openings)
    small, full_ = limit < 500, limit > 1500                           # the "light" and the "rich" setting
    cap = lambda a, b: a if small else int(b * 1.9) if full_ else b  # noqa: E731
    odds = lambda p: min(0.95, p * 1.5) if full_ else p  # noqa: E731
    for x, y, z, yaw, width, house in awnings:                         # over the shop windows, one colour a house
        t = math.radians(yaw)
        xml.append(k.xml(awning(k, width, house), x + math.sin(t) * 0.5, y, z + math.cos(t) * 0.5, yaw))
        n["awnings"] = n.get("awnings", 0) + 1
    limit += len(xml)

    # -- the squares: a market with strings of lights, a poster column, benches round the edge
    for X, Z, edge, ax in squares(G, start, near * 0.75)[:cap(1, 3)]:
        best = None
        far = np.hypot(X - start.x, Z - start.y)
        for i in np.argsort(-(np.minimum(edge, 9) - far / 60))[:400:8]:
            for turn in (0, math.pi / 2):
                ux, uz = math.cos(ax + turn), math.sin(ax + turn)
                spots = [(Point(X[i] + ux * 3.7 * s - uz * v * 3.0, Z[i] + uz * 3.7 * s + ux * v * 3.0), v) for s in range(-2, 3) for v in (1, -1)]
                good = [(p, v) for p, v in spots if st.free(p, 1.6, 0.6, 0.5, (5,), 0.0)]
                if best is None or len(good) > len(best[0]):
                    best = (good, i, ux, uz)
            if best and len(best[0]) == 10:
                break
        if best is None or len(best[0]) < 3:
            continue
        good, i, ux, uz = best
        for j, (p, v) in enumerate(good[:6 if small else 10]):          # both rows look at the lane between them
            put(stall(k, (j + int(i)) % 8), p, math.degrees(math.atan2(uz * v, -ux * v)), 1.6, "market stalls")
        ends = []
        for s in (-9.8, 0, 9.8):
            pair = [Point(X[i] + ux * s - uz * v * 5.2, Z[i] + uz * s + ux * v * 5.2) for v in (1, -1)]
            if all(st.free(p, 0.12, 0.3, 0.3, (5,), 0.0, 0.05) for p in pair):
                for p in pair:
                    put(pole(k), p, 0, 0.12, "light strings")
                ends.append(pair)
        for a, b in [tuple(p) for p in ends] + [(p[v], q[v]) for p, q in zip(ends, ends[1:]) for v in (0, 1)]:
            m, y = lightstring(k, a.distance(b)), max(gy_at(a), gy_at(b)) + 3.75
            put(m, Point((a.x + b.x) / 2, (a.y + b.y) / 2), math.degrees(math.atan2(-(b.y - a.y), b.x - a.x)), 0, "light strings", y=y - k.size[m][2] + 0.02, take=False)
        cand = [Point(X[j], Z[j]) for j in np.nonzero((edge > 3.2) & (edge < 5.5))[0][::23]]
        rnd.shuffle(cand)
        for p in cand:
            if st.free(p, 0.7, 1.5, 1.0, (5,), 0.0):
                put(column(k), p, 0, 0.7, "poster columns")
                break
        last, cx, cz = [], float(X.mean()), float(Z.mean())
        for j in np.nonzero((edge > 1.6) & (edge < 2.2))[0]:
            p = Point(X[j], Z[j])
            if len(last) < cap(6, 12) and all(p.distance(q) > 8 for q in last) and st.free(p, 0.9, 0.3, 0.6, (5,), 0.0):
                yaw = math.degrees(math.atan2(cx - p.x, cz - p.y))
                lib_put("bench", p, round((yaw + math.degrees(ax)) / 90) * 90 - math.degrees(ax), 0.9, "benches")
                last.append(p)

    # -- shop fronts: a sign over every shop door, a second one standing out, a chalk board, flowers, crates
    # two parts of one house may overlap: a wall of the one that stands inside the other gets no sign
    in_house = lambda q: any(bpolys[int(j)].buffer(-0.15).contains(q) for j in btree.query(q))  # noqa: E731
    outside = lambda d: not in_house(Point(d[1] + math.sin(math.radians(d[4])) * 0.7, d[3] + math.cos(math.radians(d[4])) * 0.7))  # noqa: E731
    order = sorted((d for d in doors if Point(d[1], d[3]).distance(start) < near * 1.25 and outside(d)), key=lambda d: Point(d[1], d[3]).distance(start))
    trade_ = list(real.get("trade") or [])
    for i, (use, x, y, z, yaw) in enumerate(order):
        if use not in WORDS["en"]:
            continue
        ox, oz = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))          # out of the wall
        ux, uz = oz, -ox                                                            # along it
        full, word = names(lang, use, rnd)
        t_ = min((q for q in trade_ if math.hypot(q[0] - x, q[1] - z) < 14), key=lambda q: math.hypot(q[0] - x, q[1] - z), default=None)
        if t_ is not None and use != "lobby":                                         # the map data knows what is sold here
            trade_.remove(t_)
            real_word = t_[2].get(lang) or t_[2]["en"]
            full, word = [real_word if w_ == word else w_ for w_ in full], real_word
            n["signs of the real trade"] = n.get("signs of the real trade", 0) + 1
        look = rnd.choice(LOOKS)
        nm = flat_sign(k, full if max(map(len, full)) <= 13 else [word], look)
        put(nm, Point(x + ox * 0.05, z + oz * 0.05), yaw, 0, "signs", y=y + 2.78, take=False)
        if rnd.random() < odds(0.45) and len(word.split()[0]) <= 8:                        # a longer word would reach over the kerb
            b = blade_sign(k, word if len(word) <= 8 else word.split()[0], look)
            q = Point(x + ux * 1.55 + ox * (k.size[b][1] / 2), z + uz * 1.55 + oz * (k.size[b][1] / 2))
            if st.inner.contains(q) and G["road_poly"].distance(q) > 0.2:
                put(b, q, yaw, 0, "signs", y=y + 2.9, take=False)
                wall.hang(x + ux * 1.55, y + 2.9, z + uz * 1.55, yaw, 0.2, 0.7, "sign")
        if st.busy(Point(x, z)) < rnd.random() * 0.8:
            continue
        for what, side, dist in (("board", rnd.choice([-1, 1]), 1.5), ("extra", rnd.choice([-1, 1]), 0.75)):
            c = Point(x + ux * 1.7 * side + ox * dist, z + uz * 1.7 * side + oz * dist)
            if what == "board" and use in CHALK[lang] and rnd.random() < odds(0.6) and st.free(c, 0.45, 0.2):
                put(board(k, rnd.choice(CHALK[lang][use]), i), c, yaw + rnd.uniform(-12, 12), 0.45, "chalk boards", prop=True)
            elif what == "extra" and use in ("shop", "cafe") and rnd.random() < odds(0.3) and st.free(c, 0.7, -0.4):
                put(flowers(k, i % 3), c, yaw, 0.7, "flower stands")
            elif what == "extra" and use in ("dining", "bar") and rnd.random() < odds(0.25) and st.free(c, 0.65, -0.4):
                put(boxes(k, i % 4), c, yaw, 0.65, "crates and boxes", prop=True)

    # -- a few big upright signs with lit letters, high on the front, well apart
    tall = []
    for use, x, y, z, yaw in order:
        if len(tall) >= cap(6, 14) or use not in WORDS["en"] or any(math.hypot(x - q[0], z - q[1]) < 26 for q in tall):
            continue
        word = next((w_ for w_ in rnd.sample(WORDS[lang][use], len(WORDS[lang][use])) if len(w_) <= 7 and " " not in w_), None)
        w = wall.of(x, z, yaw)
        if word is None or w is None:
            continue
        h, (_d, (x0, z0, x1, z1, _y, foot, top), t0, L) = 0.05 * (18 * len(word) + 5), w
        ox, oz = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))
        for du in (1.4, -1.4, 1.9, -1.9, 2.4, -2.4, 3.0, -3.0, 3.8, -3.8, 4.6, -4.6):
            t = t0 + du
            wx, wz = x0 + (x1 - x0) * t / L, z0 + (z1 - z0) * t / L
            if 0.3 < t < L - 0.3 and foot + 3.7 + h < top and not in_house(Point(wx + ox * 0.6, wz + oz * 0.6)) and wall.clear(wx, wz, foot + 3.6, foot + 6.6, 0.12) and st.inner.contains(Point(wx + ox, wz + oz)) and G["road_poly"].distance(Point(wx + ox, wz + oz)) > 0.2:
                put(tall_sign(k, word, rnd.choice(LOOKS)), Point(wx + ox * 0.5, wz + oz * 0.5), yaw, 0, "signs", y=foot + 3.65, take=False)
                wall.hang(wx, foot + 3.65, wz, yaw, 0.3, h, "sign")
                tall.append((x, z))
                break

    # -- along the walls: pipes, air conditioners, lamps, bills; bins, bags and boxes at the foot of those off the street
    most = cap(90, 240)
    busy_ = STRtree([r["g"].buffer(r["w"] / 2) for r in lines]) if lines else None
    for w in sorted((w for w in walls if st.busy(Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)) > 0.2), key=lambda w: start.distance(Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))):
        if n.get("on the walls", 0) >= most:
            break
        x0, z0, x1, z1, yaw, foot, top = w
        L = math.dist((x0, z0), (x1, z1))
        ox, oz = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))
        s = rnd.uniform(0.5, 2.0)
        while s < L - 0.5:
            wx, wz = x0 + (x1 - x0) * s / L, z0 + (z1 - z0) * s / L
            at = lambda o: Point(wx + ox * o, wz + oz * o)  # noqa: E731
            s += rnd.uniform(1.6, 3.4) * (0.7 if full_ else 1.0)
            if not st.inner.contains(at(0.6)) or any(bpolys[int(j)].contains(at(0.6)) for j in btree.query(at(0.6))):
                continue
            gy = gy_at(at(0.5))
            if gy > foot + 1.2 or gy < foot - 1.5:
                continue
            street = busy_ is not None and any(busy_.geometries[int(j)].distance(at(0)) < 7 for j in busy_.query(at(0).buffer(7)))
            q = rnd.random()
            if q < (0.10 if street else 0.22) and top - gy > 4 and wall.clear(wx, wz, gy, gy + 6.4, 0.2):
                # its foot hangs 0.2 m over the ground, as real ones do: a pipe that stands on the pavement and touches the wall
                # carries the whole house in the game (touch test 2026-12-24: 43 houses in Seattle)
                foot_ = max(gy, gy_at(at(0.1)), gy_at(at(0.3))) + 0.2
                m = pipe(k, min(6.4, top - foot_ - 0.3))
                put(m, at(0.125), yaw, 0, "on the walls", y=foot_, take=False)
            elif q < (0.14 if street else 0.42) and wall.clear(wx, wz, foot + 2.5, foot + 3.3, 0.45) and top > foot + 4:
                put(aircon(k), at(0.25), yaw, 0, "on the walls", y=foot + 2.55, take=False)
            elif q < (0.26 if street else 0.56) and wall.clear(wx, wz, foot + 2.2, foot + 2.8, 0.2):
                put(walllamp(k), at(0.225), yaw, 0, "on the walls", y=foot + 2.25, take=False)
            elif q < (0.32 if street else 0.72) and wall.clear(wx, wz, gy + 1.0, gy + 2.1, 1.2) and 1.2 < s < L - 1.2:
                put(posters(k, rnd.randrange(6), BILLS[lang]), at(0.025), yaw, 0, "on the walls", y=gy + 1.05, take=False)
            if not street and rnd.random() < 0.5 and wall.clear(wx, wz, gy, gy + 1.0, 0.7):
                what = rnd.choices(["wheelie", "bags", "boxes"], [6, 2, 2])[0]
                r_ = {"wheelie": 0.36, "bags": 0.65, "boxes": 0.7}[what]
                c = at(r_ + 0.06)
                if st.free(c, r_ - 0.04, -0.05, -0.1, (2, 3, 5, 8, 9, 10), 0.0, 0.12):
                    if what == "wheelie":
                        put(wheelie(k, rnd.randrange(3)), c, yaw + rnd.uniform(-9, 9), r_, "wheelie bins", prop=True)
                    elif what == "bags":
                        put(bags(k, rnd.randrange(3)), c, rnd.uniform(0, 360), r_, "rubbish bags", prop=True)
                    else:
                        put(boxes(k, rnd.randrange(4)), c, yaw, r_, "crates and boxes", prop=True)
    # strings of lights across lanes and alleys, washing where people hang it there
    hung = []
    most = cap(6, 16) + (0 if not wash else cap(8, 24))
    for w in sorted((w for w in walls if w[6] - w[5] > 6), key=lambda w: start.distance(Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))):
        if len(hung) >= most:
            break
        x0, z0, x1, z1, yaw, foot, top = w
        L = math.dist((x0, z0), (x1, z1))
        ox, oz = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))
        for s in np.arange(1.5, L - 1.0, 1.3):
            wx, wz = x0 + (x1 - x0) * s / L, z0 + (z1 - z0) * s / L
            if any(math.hypot(wx - a, wz - b) < (6 if wash else 9) for a, b in hung) or not wall.clear(wx, wz, foot + 4.0, foot + 5.0, 0.1):
                continue
            far = None
            for o in np.arange(1.0, 11.0, 0.25):
                p = Point(wx + ox * o, wz + oz * o)
                if any(bpolys[int(j)].contains(p) for j in btree.query(p)):
                    far = float(o)
                    break
            if far is None or far < 2.5 or st.busy(Point(wx, wz)) <= 0.3 or not st.inner.contains(Point(wx + ox * far, wz + oz * far)):
                continue
            line = wash and len(hung) % 5 != 2 and far < 8.5 and wall.clear(wx, wz, foot + 4.0, foot + 5.9, 0.1)
            m = washline(k, far, len(hung) % 6) if line else lightstring(k, far + 0.15)
            c = Point(wx + ox * far / 2, wz + oz * far / 2)
            put(m, c, yaw + 90, 0, "washing lines" if line else "light strings", y=foot + (5.6 if line else 4.7) - k.size[m][2], take=False)
            hung.append((wx, wz))

    # -- banners and flower baskets on the lamp posts
    for i, p in enumerate(sorted((p for p in lamps if st.busy(p) > 0), key=lambda p: p.distance(start))[:cap(20, 60)]):
        r = nearest_road(p)
        if r is None:
            continue
        q = r["g"].interpolate(r["g"].project(p))
        dx, dz = p.x - q.x, p.y - q.y
        d = math.hypot(dx, dz) or 1.0
        if i % 3 != 2:
            m, o, y = banner(k, len(r.get("name") or "") + int(r["g"].length)), 0.43, 1.75
        else:
            m, o, y = basket(k), 0.42, 2.15
        put(m, Point(p.x + dx / d * o, p.y + dz / d * o), math.degrees(math.atan2(dx, dz)), 0, "on the lamp posts", y=gy_at(p) + y, take=False)

    # -- road signs, before the street names take the corners
    if signs is not None:
        import roadsigns
        more, n_ = roadsigns.dress(k, G["roads"], G["crossings"], G.get("signals") or [], st, gy_at, start, near + 30, signs["america"], signs["britain"], signs["left"], rnd, small)
        xml += more
        n["road signs"] = n_
    # -- street names at the corners, numbers beside the doors
    import fronts
    more, m_ = fronts.named(k, us, G["roads"], addresses, doors, st, wall.of, gy_at, near, start, small)
    xml += more
    n.update(m_)
    limit += len(more)

    # -- what the map data knows: bus stops, bike racks, letter boxes, bollards
    for p in real.get("bus_stop", []):
        q, yaw = to_street(p, 1.6)
        if q is not None and st.free(q, 1.6, 0.5, -0.9, corner=2.0):
            put(shelter(k), q, yaw, 1.9, "bus shelters")
            t = math.radians(yaw)
            q2 = Point(q.x + math.cos(t) * 2.7 + math.sin(t) * 0.8, q.y - math.sin(t) * 2.7 + math.cos(t) * 0.8)
            if st.free(q2, 0.2):
                put(busflag(k), q2, yaw + 90, 0.2, "bus shelters")
        else:
            q, yaw = to_street(p, 0.6)
            if q is not None and st.free(q, 0.2):
                put(busflag(k), q, yaw + 90, 0.2, "bus stop signs")
    for p in real.get("post_box", []):
        q, yaw = to_street(p, 0.75)
        if q is not None and st.free(q, 0.35):
            put(letterbox(k, not us), q, yaw + 180, 0.35, "letter boxes")
    for p in sorted(real.get("bicycle_parking", []), key=lambda p: p.distance(start))[:60]:
        q, yaw = to_street(p, 0.95)
        if q is not None and st.busy(q) > 0 and st.free(q, 0.55):
            put(rack(k), q, yaw + 90, 0.55, "bike racks")
            if rnd.random() < 0.5:
                t = math.radians(yaw)
                lib_put("bike", Point(q.x + math.cos(t) * 0.28, q.y - math.sin(t) * 0.28), yaw + rnd.uniform(-6, 6), 0.3, "bikes")
    for p in real.get("bollard", []):
        if st.inner.contains(p) and st.busy(p) > 0 and not G["road_poly"].contains(p):
            lib_put("bollard", p, 0, 0.15, "bollards")

    # -- along the kerbs: meters in runs beside parked cars, a box or a letter box near the corners
    corners = [c for c in G["crossings"] if st.busy(c) > 0]
    for c in sorted(corners, key=lambda c: c.distance(start)):
        if rnd.random() > 0.3 * st.busy(c) + 0.05:
            continue
        a0 = rnd.uniform(0, 6.28)
        for t in range(10):
            q, yaw = to_street(Point(c.x + math.cos(a0 + t) * 6.5, c.y + math.sin(a0 + t) * 6.5), 0.75)
            if q is None:
                continue
            what = rnd.choices(["news", "cabinet", "letterbox"], [6 if us else 1, 3, 1 if not real.get("post_box") else 0])[0]
            r = 0.75 if what != "letterbox" else 0.35
            if st.free(q, r, 1.2, 0.1):
                if what == "news":
                    put(news(k, rnd.randrange(5)), q, yaw + 180, r, "newspaper boxes")
                elif what == "cabinet":
                    put(cabinet(k, rnd.randrange(2)), q, yaw + 180, r, "cabinets")
                else:
                    put(letterbox(k, not us), q, yaw + 180, r, "letter boxes")
                break
    trade = [Point(d[1], d[3]) for d in doors if d[0] not in HOMES]
    trade = STRtree(trade) if trade else None

    def busy_corner(q, r=30.0, least=2):
        """Shops around? Nobody puts parking meters, food carts or stone planters on a street of family homes."""
        return trade is not None and len(trade.query(q.buffer(r), predicate="contains")) >= least
    for r in lines:
        if r["w"] < 6.5:
            continue
        for side in (1, -1):
            run = 0
            for s, p, dx, dz in along(r, 6.6, rnd):
                if run <= 0:
                    run = rnd.randint(4, 9) if rnd.random() < 0.75 else -rnd.randint(1, 3)
                if run < 0:
                    run += 1
                    continue
                run -= 1
                o = r["w"] / 2 + 0.45
                q = Point(p.x - dz * o * side, p.y + dx * o * side)
                if rnd.random() < 0.35 + st.busy(q) and st.busy(q) > 0 and busy_corner(q) and st.free(q, 0.12, 0.8, 0.1, corner=3.0) and n.get("parking meters", 0) < limit * 0.28:
                    put(meter(k), q, math.degrees(math.atan2(-dz * side, dx * side)), 0.12, "parking meters")
    import extras
    limit = max(limit, len(xml) + (30 if small else 70))              # a street full of shop signs leaves nothing for what comes last
    n["flocks"] = extras.flocks(k, G, st, put, list(squares(G, start, near * 0.75)), lines, along, rnd, cap(1, 6), near)
    extras.place(k, G, st, put, real, order, list(squares(G, start, near * 0.75)), lines, along, busy_corner, rnd, cap, small)
    # -- a food cart or two on the widest pavements
    for r in lines[:14]:
        for s, p, dx, dz in along(r, 9.0, rnd):
            side = rnd.choice([1, -1])
            o = r["w"] / 2 + 2.0
            q = Point(p.x - dz * o * side, p.y + dx * o * side)
            if n.get("food carts", 0) < (3 if limit > 400 else 1) and all(q.distance(u) > 40 for u in getattr(st, "carts", [])) and busy_corner(q, 45.0) and st.free(q, 1.25, 1.6, -0.2, (3, 5), 4.0):
                put(cart(k), q, math.degrees(math.atan2(-dz * side, dx * side)), 1.25, "food carts")
                st.carts = getattr(st, "carts", []) + [q]
                break

    # -- alleys and yards behind the houses: bags, boxes, pallets, barrels, gas meters on the walls
    back = [r for r in G["roads"] if r["cls"] == "service" and r["g"].distance(start) < near]
    for r in sorted(back, key=lambda r: r["g"].distance(start)):
        for s, p, dx, dz in along(r, 4.5, rnd):
            if rnd.random() > 0.35 + 0.5 * st.busy(p) or st.busy(p) == 0:
                continue
            side = rnd.choice([1, -1])
            for o in (r["w"] / 2 + 0.75, r["w"] / 2 + 1.4, r["w"] / 2 + 2.2):
                q = Point(p.x - dz * o * side, p.y + dx * o * side)
                if st.free(q, 0.7, -0.35, -0.2, (3, 5, 8, 9, 10), 0.0):
                    yaw = math.degrees(math.atan2(dz * side, -dx * side))
                    what = rnd.choices(["bags", "boxes", "pallets", "barrel"], [5, 3, 3, 1])[0]
                    if what == "bags":
                        put(bags(k, rnd.randrange(3)), q, rnd.uniform(0, 360), 0.65, "rubbish bags", prop=True)
                    elif what == "boxes":
                        put(boxes(k, rnd.randrange(4)), q, yaw + rnd.uniform(-10, 10), 0.7, "crates and boxes", prop=True)
                    elif what == "pallets":
                        put(pallets(k, rnd.randrange(3)), q, yaw + rnd.uniform(-8, 8), 0.75, "pallets", prop=True)
                    else:
                        lib_put("barrel", q, 0, 0.4, "barrels")
                    break
    # gas meters: on walls that do not face the street, a metre and a half from the corner, near the start first
    for b in sorted((b for b in bpolys if b.geom_type == "Polygon" and b.distance(start) < near * 0.8), key=lambda b: b.distance(start)):
        if n.get("gas meters", 0) >= (24 if limit > 400 else 10):
            break
        c = list(b.exterior.coords)
        sides = sorted(((p, q) for p, q in zip(c, c[1:]) if math.dist(p, q) > 6), key=lambda s: -G["road_poly"].distance(Point((s[0][0] + s[1][0]) / 2, (s[0][1] + s[1][1]) / 2)))
        for (x0, z0), (x1, z1) in sides[:2]:
            L = math.dist((x0, z0), (x1, z1))
            dx, dz = (x1 - x0) / L, (z1 - z0) / L
            t = rnd.uniform(1.5, min(L - 1.5, 5))
            for s_ in (1, -1):
                o = Point(x0 + dx * t - dz * 0.27 * s_, z0 + dz * t + dx * 0.27 * s_)
                far = Point(x0 + dx * t - dz * 1.6 * s_, z0 + dz * t + dx * 1.6 * s_)
                if b.contains(far) or any(self_.contains(far) for self_ in (bpolys[int(i)] for i in btree.query(far))) or not st.inner.contains(far):
                    continue
                if st.free(o, 0.3, -0.31, 0.3, (3, 5, 8, 9, 10), 0.0):
                    if put(gasmeter(k), o, math.degrees(math.atan2(-dz * s_, dx * s_)), 0.4, "gas meters", tags="tdgas"):
                        break
            else:
                continue
            break

    # -- one real building site near the start: scaffolding on a front, bricks, sand, a mixer, a fence round it
    for b in sorted((b for b in bpolys if b.geom_type == "Polygon" and 25 < b.distance(start) < near), key=lambda b: b.distance(start)):
        c = list(b.exterior.coords)
        done = False
        for (x0, z0), (x1, z1) in sorted(zip(c, c[1:]), key=lambda s: -math.dist(*s))[:3]:
            L = math.dist((x0, z0), (x1, z1))
            if L < 13:
                continue
            dx, dz = (x1 - x0) / L, (z1 - z0) / L
            for s_ in (1, -1):
                at = lambda t, o: Point(x0 + dx * t - dz * o * s_, z0 + dz * t + dx * o * s_)  # noqa: E731
                if b.contains(at(L / 2, 1.0)) or not 3.0 < G["road_poly"].distance(at(L / 2, 0.2)) < 14:
                    continue
                t0 = L / 2 - 4.8
                spots = [at(t0 + 1.6 + 3.2 * i, 1.75) for i in range(3)]
                if not all(st.free(q, 1.5, -0.2, -0.6, (3, 5, 8), 1.0) for q in spots):
                    continue
                if any(Point(d[1], d[3]).distance(at(L / 2, 0)) < 7 for d in doors):
                    continue
                yaw = math.degrees(math.atan2(-dz * s_, dx * s_))
                y0 = min(gy_at(q) for q in spots)
                it = lib.pick("scaffolding", rnd)
                for q in spots if it else []:
                    for lv in range(2):
                        xml.append(lib.xml(it, q.x, y0 + 3.2 * lv, q.y, yaw))
                        n["building site"] = n.get("building site", 0) + 1
                    st.take(q, 1.6)
                for name, t, o, r_ in ((bricks(k), -1.0, 1.2, 0.7), (mixer(k), 10.6, 1.3, 0.8), (sandheap(k), 12.4, 1.4, 1.1), (pallets(k, 1), -2.6, 1.2, 0.75), (bricks(k), -1.0, 2.5, 0.7)):
                    q = at(t0 + t, o)
                    if st.free(q, r_, -0.2, -0.1, (3, 5, 8), 0.5, 0.1):
                        put(name, q, yaw + rnd.uniform(-5, 5), r_, "building site")
                for t in np.arange(-3.2, 13.5, 2.1):
                    q = at(t0 + t, 3.7)
                    if st.inner.contains(q) and G["road_poly"].distance(q) > 0.25:
                        lib_put("construction", q, yaw + 90, 0.6, "building site", "barrier")
                done = True
                break
            if done:
                break
        if done:
            break
    return xml, n


# ------------------------------------------------------------------------------------------------ road wear, painted
MANHOLES = []                                             # (x, z, class of the street) of the last map: steam rises from some (gen/mood.py)


def wear(typ, col, c, outer, roads, inside, types):
    """Paints manholes, drains, patches, sealed cracks, oil, pavement joints and ragged lawn edges into the colours of the
    finest ground layer (cells of c metres). Costs nothing in the game: the ground has a colour anyway."""
    from PIL import Image, ImageDraw
    ROAD, LOT, SIDEWALK, GRASS = types
    n = typ.shape[0]
    rng = np.random.default_rng(97)
    im = Image.new("L", (n, n), 0)
    dr = ImageDraw.Draw(im)
    px = lambda x, z: ((x + outer) / c - 0.5, (z + outer) / c - 0.5)  # noqa: E731

    def quad(x, z, dx, dz, a, b, v):
        dr.polygon([px(x + dx * i * a - dz * j * b, z + dz * i * a + dx * j * b) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))], fill=v)

    def disc(x, z, r, v):
        u, w = px(x, z)
        q = r / c
        dr.ellipse([u - q, w - q, u + q, w + q], fill=v)

    def crack(x, z, ang, length, v):
        pts = [(x, z)]
        for _ in range(int(length / 0.5)):
            ang += rng.normal(0, 0.35)
            x, z = x + math.cos(ang) * 0.5, z + math.sin(ang) * 0.5
            pts.append((x, z))
        dr.line([px(*p) for p in pts], fill=v, width=1)
    PATCH_A, PATCH_B, TAR, OIL, IRON, RIM, DRAIN, JOINT, WEED, BAND, TRACK = range(1, 12)
    MANHOLES.clear()
    drift, litter = [], []                                               # where the wind leaves things: along the kerb
    # bands of darker stone across the paved squares, along their own axes
    for X, Z, _edge, ax in squares({"layer_maps": [{"typ": typ, "c": c, "outer": outer}]}, Point(0, 0), 1e9):
        ux, uz, cx, cz = math.cos(ax), math.sin(ax), float(X.mean()), float(Z.mean())
        R_ = float(np.hypot(X - cx, Z - cz).max()) + 1
        for (ax_, az_), (bx_, bz_) in (((ux, uz), (-uz, ux)), ((-uz, ux), (ux, uz))):
            for s in np.arange(-R_, R_, 2.6):
                dr.line([px(cx + ax_ * s - bx_ * R_, cz + az_ * s - bz_ * R_), px(cx + ax_ * s + bx_ * R_, cz + az_ * s + bz_ * R_)], fill=BAND, width=2)
    for r in roads:
        g, w = r["g"], r["w"]
        if g.length < 6 or w < 3 or not g.intersects(inside):
            continue

        def at(s, o):
            p, q = g.interpolate(s), g.interpolate(min(g.length, s + 0.5))
            m = math.hypot(q.x - p.x, q.y - p.y) or 1.0
            dx, dz = (q.x - p.x) / m, (q.y - p.y) / m
            return p.x - dz * o, p.y + dx * o, dx, dz
        # where the wheels run the asphalt is worn paler: two tracks a lane
        if w > 5.5 and r["cls"] != "service":
            lanes = max(2, int(round(w / 3.4)))
            for i in range(lanes):
                for o in (-0.85, 0.85):
                    pts = [px(*at(s, -w / 2 + w * (i + 0.5) / lanes + o)[:2]) for s in np.arange(0, g.length, 2.0)]
                    if len(pts) > 1:
                        dr.line(pts, fill=TRACK, width=max(1, int(0.55 / c)))
        # joints of the pavement slabs first: everything else lies over them
        if r["cls"] not in ("service", "footway", "path"):
            for sd in (1, -1):
                for s in np.arange(0.7, g.length - 0.6, 1.5):
                    x, z, dx, dz = at(s, sd * (w / 2 + 0.2))
                    dr.line([px(x, z), px(x - dz * sd * 4.2, z + dx * sd * 4.2)], fill=JOINT, width=1)
                pts = [px(*at(s, sd * (w / 2 + 1.9))[:2]) for s in np.arange(0, g.length, 1.0)]
                if len(pts) > 1:
                    dr.line(pts, fill=JOINT, width=1)
        for s in np.arange(rng.uniform(2, 9), g.length - 3, 7.5):
            q = rng.random()
            o = rng.uniform(-w / 2 + 1.0, w / 2 - 1.0)
            x, z, dx, dz = at(s, o)
            if q < 0.42:
                a, b = rng.uniform(0.6, 2.6), rng.uniform(0.4, 1.0)
                quad(x, z, dx, dz, a + 0.1, b + 0.1, TAR)
                quad(x, z, dx, dz, a, b, PATCH_A if rng.random() < 0.6 else PATCH_B)
            elif q < 0.8:
                crack(x, z, math.atan2(dz, dx) + (rng.normal(0, 0.25) if rng.random() < 0.6 else math.pi / 2), rng.uniform(2, 8), TAR)
            if rng.random() < 0.5:
                x, z, *_ = at(min(g.length, s + rng.uniform(1, 6)), (w / 2 - 1.2) * rng.choice([-1, 1]))
                disc(x, z, rng.uniform(0.15, 0.4), OIL)
        for s in np.arange(rng.uniform(6, 18), g.length - 4, 31.0):
            x, z, dx, dz = at(s, w * 0.22 * rng.choice([-1, 1]))
            disc(x, z, 0.42, RIM)
            disc(x, z, 0.34, IRON)
            MANHOLES.append((x, z, r["cls"]))
        for s in np.arange(rng.uniform(4, 20), g.length - 3, 38.0):
            for sd in (1, -1):
                x, z, dx, dz = at(s, sd * (w / 2 - 0.28))
                quad(x, z, dx, dz, 0.45, 0.2, RIM)
                for k_ in np.arange(-0.35, 0.4, 0.2):
                    quad(x + dx * k_, z + dz * k_, dx, dz, 0.04, 0.16, DRAIN)
        if r["cls"] not in ("service", "motorway", "trunk"):
            for s in np.arange(rng.uniform(2, 12), g.length - 2, 11.0):
                sd = rng.choice([-1, 1])
                if rng.random() < 0.6:
                    drift.append((*at(s, sd * (w / 2 - 0.22)), rng.uniform(0.8, 3.0), int(rng.integers(0, 2))))
                for _ in range(int(rng.integers(0, 3))):
                    litter.append(at(min(g.length, s + rng.uniform(0, 9)), sd * (w / 2 + rng.uniform(-0.5, 1.8)))[:2])
    a = np.array(im, dtype=np.uint8)
    del im, dr
    hard = (typ == ROAD) | (typ == LOT)
    plain = hard & (col >= 73) & (col <= 80)                          # never over paint, stone setts or scorch marks
    for v, k in ((PATCH_A, 77), (PATCH_B, 79), (TAR, 94), (OIL, 75), (IRON, 122), (RIM, 75), (DRAIN, 94)):
        col = np.where(plain & (a == v), k, col)
    col = np.where((typ == 5) & (col >= 88) & (col <= 91) & (a == BAND), 92, col)
    q = rng.random((n, n), dtype=np.float32)
    col = np.where(plain & (a == TRACK) & (q < 0.85), np.where(q < 0.03, 80, 76), col)
    walk = (typ == SIDEWALK) & (col >= 81) & (col <= 84)
    # leaves in the gutter and bits of paper: single cells, painted like the rest
    cx, cz, cv = [], [], []
    for x, z, dx, dz, length, brown in drift:
        m = int(length * 26)
        along, off = rng.uniform(-length / 2, length / 2, m), rng.normal(0, 0.16, m)
        cx.append(x + dx * along - dz * off); cz.append(z + dz * along + dx * off)
        cv.append(np.full(m, 181 if brown else 182))
    if litter:
        q = np.array(litter)
        cx.append(q[:, 0]); cz.append(q[:, 1]); cv.append(np.full(len(q), 183))
    if cx:
        ix, iz = (((np.concatenate(v) + outer) / c).astype(np.int64) for v in (cx, cz))
        cv = np.concatenate(cv)
        ok = (ix >= 0) & (iz >= 0) & (ix < n) & (iz < n)
        ix, iz, cv = ix[ok], iz[ok], cv[ok]
        soft = plain[iz, ix] | walk[iz, ix]
        col[iz[soft], ix[soft]] = cv[soft]
    col = np.where(walk & (a == JOINT), 103, col)
    speck = rng.random((n, n), dtype=np.float32)
    col = np.where(walk & (a == JOINT) & (speck < 0.012), 26, col)     # weeds in the joints
    from scipy.ndimage import binary_dilation
    lawn = typ == GRASS
    if lawn.any():                                                    # grass creeps over the edge of the path, bare spots inside it
        near = binary_dilation(lawn, iterations=1) & walk
        col = np.where(near & (speck < 0.45), 26, col)
        near2 = binary_dilation(lawn, iterations=2) & walk
        col = np.where(near2 & (speck < 0.12), 28, col)
        col = np.where(lawn & binary_dilation(~lawn, iterations=2) & (speck > 0.86), 30, col)
    return col.astype(np.uint8)
