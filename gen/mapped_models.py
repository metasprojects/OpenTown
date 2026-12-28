"""Models for the things the map data places (gen/mapped.py). Our own shapes, no brands, no real artworks: a sculpture in the
data becomes one of our own. arr[x, z, up], z grows to the front. add(name, arr, palette, voxel size in metres)."""
import math

import numpy as np

import voxio
from street import GLASS, METAL, PLAST, PLASTER, WOOD, text_mask

LEAF, CONC, BRICK = 9, 73, 89


class Models:
    """Drawn at any size of voxel, written in the game's own 10 cm: finer ones would be pictures without a body."""

    def __init__(self, out):
        self.out, self.names, self.cells, self.off = out / "vox", {}, {}, {}

    def add(self, name, arr, pal, s=0.05, emit=None, keep=()):
        if name not in self.names:
            new, dx, dz = voxio.solid(arr, s, bright=(*(emit or ()), *keep))
            voxio.write_vox_array(self.out / f"mp_{name}.vox", new[:, ::-1, :].copy(), pal, emit=emit)
            self.names[name], self.off[name] = f"mp_{name}.vox", (dx, dz)
            self.cells[name] = int(new.size)
        return name

    def xml(self, name, x, y, z, yaw=0.0, tags=""):
        x, z = voxio.moved(x, z, yaw, *self.off[name])
        return (f'<vox pos="{x:.3f} {y:.2f} {z:.3f}" rot="0 {yaw % 360:.1f} 0" file="MOD/vox/{self.names[name]}"' + (f' tags="{tags}"' if tags else "") + "/>")


def disc(n, r, c=None):
    c = (n - 1) / 2 if c is None else c
    i, j = np.meshgrid(np.arange(n) - c, np.arange(n) - c, indexing="ij")
    return np.hypot(i, j) <= r


def blob(a, c, r, v):
    """An ellipsoid of value v in a."""
    i, j, k = np.indices(a.shape)
    a[((i - c[0]) / r[0]) ** 2 + ((j - c[1]) / r[1]) ** 2 + ((k - c[2]) / r[2]) ** 2 <= 1] = v


# ------------------------------------------------------------------------------------------------ things that run along a line
FOOT = 0.4                                                # metres of every wall and post below the ground


def wall(k, look, high, length, i=0):
    """A piece of garden or yard wall with coping. look: stone, brick, plaster, concrete."""
    s, t = 0.05, 6
    n, h = int(length / s), int((high + FOOT) / s)
    a = np.zeros((n, t + 2, h), np.uint8)
    x, u = np.arange(n), np.arange(h)
    r = np.random.default_rng(i * 7 + h)
    if look == "stone":
        base, pal = CONC, {CONC + q: c for q, c in enumerate(((128, 122, 112), (116, 111, 103), (138, 132, 120), (106, 102, 96), (90, 86, 80)))}
        course = u // 5
        off = r.integers(0, 9, h // 5 + 1)[course]
        block = (x[:, None] + off[None, :]) // (9 + course[None, :] % 3)
        v = base + (block * 7 + course[None, :] * 3 + i) % 4
        v = np.where(((x[:, None] + off[None, :]) % (9 + course[None, :] % 3) == 0) | (u[None, :] % 5 == 0), base + 4, v)
    elif look == "brick":
        base, pal = BRICK, {BRICK: (132, 76, 60), BRICK + 1: (118, 68, 54), BRICK + 2: (146, 88, 70), BRICK + 4: (158, 150, 138)}
        course = u // 2
        v = base + (((x[:, None] + course[None, :] % 2 * 2) // 4) * 5 + course[None, :] * 3) % 3
    elif look == "plaster":
        base, pal = PLASTER, {PLASTER: (226, 220, 206), PLASTER + 1: (214, 207, 192), PLASTER + 4: (168, 152, 132)}
        v = base + (r.random((n // 8 + 1, h // 6 + 1)) < 0.18).astype(int)[x // 8][:, u // 6]
        v = np.where(u[None, :] < (FOOT + 0.3) / s, base + 4, v)
    else:
        base, pal = CONC, {CONC: (150, 148, 142), CONC + 1: (140, 138, 132), CONC + 4: (120, 118, 112)}
        v = np.where((x[:, None] % 40 == 0) | (u[None, :] % 20 == 19), base + 4, base + (r.random((n // 10 + 1, h // 8 + 1)) < 0.25).astype(int)[x // 10][:, u // 8])
    a[:, 1:t + 1, :] = v[:, None, :]
    if look != "concrete":
        a[:, :, h - 2:] = base + 4                         # coping, wider than the wall
    return k.add(f"wall_{look}_{h}_{n}_{i}", a, pal, s)


def retaining(k, high, length, i=0):
    """Holds the ground up: concrete, half a metre thick, with weep holes."""
    s = 0.1
    n, h = int(length / s), max(4, int(round(high / s)))
    a = np.full((n, 4, h), CONC, np.uint8)
    r = np.random.default_rng(i + h)
    a[r.random(a.shape) < 0.12] = CONC + 1
    a[::20, 3, :] = CONC + 2
    a[4::10, 3, min(h - 2, 6)] = CONC + 3
    a[:, :, h - 1] = CONC + 4
    return k.add(f"retain_{h}_{n}_{i}", a, {CONC: (142, 139, 132), CONC + 1: (134, 131, 124), CONC + 2: (116, 113, 107), CONC + 3: (70, 68, 64), CONC + 4: (160, 157, 150)}, s)


def citywall(k, high, length):
    s = 0.2
    n, h = int(length / s), int(high / s)
    a = np.zeros((n, 6, h + 5), np.uint8)
    x, u = np.meshgrid(np.arange(n), np.arange(h + 5), indexing="ij")
    v = CONC + ((x + u // 3 % 2 * 2) // 5 * 7 + u // 3 * 3) % 4
    a[:, 0:6, :] = np.where((u < h) | (x // 4 % 2 == 0), v, 0)[:, None, :]
    a[:, 0:4, h:] = 0                                      # the walk behind the merlons
    return k.add(f"citywall_{h}_{n}", a, {CONC: (150, 138, 116), CONC + 1: (138, 127, 107), CONC + 2: (160, 148, 126), CONC + 3: (126, 116, 98)}, s)


def fence(k, look, high, length):
    s = 0.05
    n, h, f = int(length / s), int(round((high + FOOT) / s)), int(FOOT / s)
    a = np.zeros((n, 4, h), np.uint8)
    x, u = np.arange(n), np.arange(h)
    M = {METAL: (44, 48, 52), METAL + 1: (128, 132, 134), WOOD: (122, 92, 62), WOOD + 1: (110, 82, 55), WOOD + 2: (134, 103, 71), WOOD + 3: (92, 68, 46), PLASTER: (230, 228, 220)}
    posts = sorted({0, *range(40, n - 2, 40), n - 2})      # everything on whole 10 cm: the gaps stay open in the map
    if look == "bars":
        for p in posts:
            a[p:p + 2, 1:3, :] = METAL
        a[:, 1:3, f + 2] = METAL
        a[:, 1:3, h - 3] = METAL
        a[x % 4 < 2, 1, f + 2:h - 1] = METAL
    elif look == "mesh":
        for p in posts:
            a[p:p + 2, 1:3, :] = METAL + 1
        a[:, 1, h - 2] = METAL + 1
        d = (x[:, None] // 2 % 3 == 0) | (u[None, :] // 2 % 4 == 0)
        a[:, 1, f:h - 2][d[:, f:h - 2]] = METAL + 1
    elif look == "wood":
        for p in posts:
            a[p:p + 2, 0:2, :h - 1] = WOOD + 3
        b = x // 3
        a[:, 2, f + 1:h] = (WOOD + (b * 5 + b // 4) % 3)[:, None]
        a[x % 3 == 2, 2, h - 1] = 0
        a[:, 1, f + 6] = WOOD + 3
        a[:, 1, h - 7] = WOOD + 3
    elif look == "picket":
        for p in posts:
            a[p:p + 2, 0:2, :] = PLASTER
        a[x % 4 < 2, 2, f + 1:h - 1] = PLASTER
        a[x % 4 == 0, 2, h - 1] = PLASTER
        a[:, 1, f + 5] = PLASTER
        a[:, 1, h - 5] = PLASTER
    else:                                                  # rail: two bars between wooden posts, round fields
        for p in posts:
            a[p:p + 2, 1:3, :] = WOOD + 3
        for q in (f + int((h - f) * 0.45), h - 4):
            a[:, 1, q:q + 2] = WOOD + 1
    return k.add(f"fence_{look}_{h}_{n}", a, M, s)


def hedge(k, high, length, i=0):
    s = 0.1
    n, h = int(length / s), int((high + 0.2) / s)
    a = np.zeros((n, 8, h), np.uint8)
    r = np.random.default_rng(i * 3 + h)
    a[:, 1:7, :] = LEAF + r.choice([0, 0, 1, 2], (n, 6, h))
    a[:, 0, 3:h - 1] = np.where(r.random((n, h - 4)) < 0.55, LEAF + 1, 0)
    a[:, 7, 3:h - 1] = np.where(r.random((n, h - 4)) < 0.55, LEAF + 1, 0)
    a[:, :, h - 1] = np.where(r.random((n, 8)) < 0.6, a[:, :, h - 1], 0)
    return k.add(f"hedge_{h}_{n}_{i}", a, {LEAF: (58, 84, 40), LEAF + 1: (72, 100, 48), LEAF + 2: (46, 68, 34)}, s)


def guard(k, look, length):
    """A crash barrier at the roadside (steel on posts), or a concrete one."""
    s = 0.05
    n = int(length / s)
    if look == "concrete":
        a = np.zeros((n, 12, 18), np.uint8)
        for u in range(18):
            w = 0 if u < 2 else 2 if u < 5 else 4
            a[1:-1, w:12 - w, u] = CONC
        a[::20, :, :][a[::20, :, :] > 0] = CONC + 1
        return k.add(f"jersey_{n}", a, {CONC: (166, 164, 156), CONC + 1: (144, 142, 134)}, s)
    f = int(FOOT / s)
    a = np.zeros((n, 5, f + 15), np.uint8)
    for p in range(n // 8, n, 40):
        a[p:p + 2, 0:3, :f + 14] = METAL + 1
    a[:, 3, f + 8:f + 15] = METAL
    a[:, 4, f + 9:f + 11] = METAL
    a[:, 4, f + 12:f + 14] = METAL
    return k.add(f"guard_{n}", a, {METAL: (158, 162, 164), METAL + 1: (112, 116, 118)}, s)


def pipes(k, length, i=0):
    """Three pipes on a steel rack."""
    s = 0.1
    n = int(length / s)
    a = np.zeros((n, 18, 16), np.uint8)
    for c, (z, r) in enumerate(((3.5, 2.6), (9, 1.6), (14, 2.6))):
        j, u = np.meshgrid(np.arange(18) - z, np.arange(16) - 10.0, indexing="ij")
        d = np.hypot(j, u)
        a[:, (d <= r) & (d > r - 1.2)] = METAL + c
        a[::20, (d <= r + 0.7) & (d > r - 1.2)] = METAL + 3
    for p in range(6, n, 40):
        a[p:p + 2, :, 6:8][a[p:p + 2, :, 6:8] == 0] = METAL + 3
        a[p:p + 2, 1:3, 0:7] = METAL + 3
        a[p:p + 2, 15:17, 0:7] = METAL + 3
    return k.add(f"pipes_{n}", a, {METAL: (176, 178, 174), METAL + 1: (176, 146, 60), METAL + 2: (150, 152, 150), METAL + 3: (98, 102, 104)}, s)


# ------------------------------------------------------------------------------------------------ single things
def camera(k, pole):
    a = np.zeros((6, 12, 84 if pole else 6), np.uint8)
    u = a.shape[2] - 5
    if pole:
        a[2:4, 1:3, :] = METAL
    a[2:4, 0:5, u + 1] = METAL
    a[1:5, 4:11, u + 1:u + 4] = PLAST
    a[2:4, 11, u + 2] = PLAST + 1
    return k.add("camera_pole" if pole else "camera", a, {METAL: (92, 96, 98), PLAST: (214, 214, 208), PLAST + 1: (24, 26, 30)})


def statue(k, i):
    """Figures and abstract pieces on a stone base, all invented."""
    s = 0.05
    a = np.zeros((26, 26, 62), np.uint8)
    pal = {CONC: (150, 146, 138), CONC + 1: (130, 126, 118), METAL: (74, 92, 82), METAL + 1: (58, 74, 66), METAL + 2: (150, 72, 44), METAL + 3: (186, 188, 186)}
    a[2:24, 2:24, 0:3] = CONC + 1
    a[5:21, 5:21, 3:20] = CONC
    a[4:22, 4:22, 20:22] = CONC + 1
    if i % 4 == 0:                                         # a figure in a long coat
        for u in range(22, 44):
            r = 5.6 - (u - 22) * 0.11
            a[:, :, u][disc(26, r) & (np.indices((26, 26))[1] < 17)] = METAL
        blob(a, (12.5, 12.5, 45), (5.4, 3.4, 6), METAL)
        blob(a, (12.5, 13, 54), (2.6, 2.8, 3.6), METAL)
        a[6:8, 11:15, 32:46] = METAL + 1
        a[18:20, 13:19, 38:41] = METAL + 1
        a[18:20, 11:14, 40:47] = METAL + 1
    elif i % 4 == 1:                                       # a ring
        j, z, u = np.indices(a.shape)
        d = np.hypot(np.hypot(j - 12.5, u - 36.0) - 11.0, z - 12.5)
        a[(d < 2.6) & (u > 21)] = METAL + 2
    elif i % 4 == 2:                                       # turning blocks
        for q in range(6):
            t = q * 0.42
            j, z = np.meshgrid(np.arange(26) - 12.5, np.arange(26) - 12.5, indexing="ij")
            m = (abs(j * math.cos(t) + z * math.sin(t)) < 5.5 - q * 0.45) & (abs(-j * math.sin(t) + z * math.cos(t)) < 5.5 - q * 0.45)
            a[m, 22 + q * 6:28 + q * 6] = METAL + 3 if q % 2 else METAL + 2
    else:                                                  # an obelisk
        for u in range(22, 60):
            w = int(round(5 - (u - 22) * 0.07)) if u < 56 else 59 - u
            a[13 - w:13 + w, 13 - w:13 + w, u] = CONC
    return k.add(f"statue{i % 4}", a, pal, s)


def fountain(k, r):
    """A round basin with a bowl in the middle. r in metres."""
    s = 0.1
    n = int(2 * r / s) // 2 * 2
    a = np.zeros((n, n, 18), np.uint8)
    d1, d2 = disc(n, n / 2), disc(n, n / 2 - 3)
    a[d1, 0:5] = CONC
    a[d2, 1:5] = 0
    a[d2, 1:4] = GLASS
    a[d1 & ~d2, 5] = CONC + 1
    a[disc(n, 2.4), 0:12] = CONC
    a[disc(n, min(7.5, n * 0.28)), 10:12] = CONC + 1
    a[disc(n, min(6.5, n * 0.28 - 1)), 11] = GLASS
    a[disc(n, 1.1), 12:18] = GLASS + 1
    return k.add(f"fountain{n}", a, {CONC: (158, 152, 140), CONC + 1: (174, 168, 156), GLASS: (92, 142, 158), GLASS + 1: (206, 226, 232)}, s)


def tap(k):
    a = np.zeros((8, 10, 20), np.uint8)
    a[1:7, 1:7, 0:17] = METAL
    a[0:8, 0:10, 17:19] = METAL + 1
    a[2:6, 3:9, 18] = METAL + 2
    a[3:5, 1, 19] = METAL + 1
    return k.add("tap", a, {METAL: (70, 92, 84), METAL + 1: (148, 152, 150), METAL + 2: (120, 126, 126)})


def vending(k, i):
    a = np.zeros((18, 16, 38), np.uint8)
    c = METAL + i % 3
    a[:, 0:15, 1:38] = c
    a[1:13, 15, 10:35] = GLASS + 1
    for row in range(4):
        for col in range(5):
            a[2 + col * 2, 15, 12 + row * 6:14 + row * 6] = PLAST + (row * 3 + col + i) % 4
    a[14:17, 15, 18:30] = PLAST + 4
    a[2:12, 15, 3:7] = PLAST + 4
    a[0:18:17, 0:15:14, 0] = PLAST + 4
    pal = {METAL: (156, 44, 38), METAL + 1: (40, 78, 138), METAL + 2: (226, 226, 220), GLASS + 1: (222, 230, 226), PLAST: (206, 70, 52), PLAST + 1: (232, 184, 66),
           PLAST + 2: (70, 140, 90), PLAST + 3: (74, 110, 176), PLAST + 4: (40, 42, 44)}
    return k.add(f"vending{i % 3}", a, pal, emit={GLASS + 1: (0.45, 1)}, keep=[PLAST + q for q in range(5)] * 2)


def paystation(k):
    a = np.zeros((8, 7, 34), np.uint8)
    a[1:7, 1:6, 0:30] = METAL
    a[0:8, 0:7, 30:32] = METAL + 1
    a[2:6, 6, 21:27] = GLASS
    a[2:6, 6, 14:19] = PLAST
    a[3:5, 6, 10:12] = METAL + 1
    a[3:5, 2:5, 32:34] = PLAST
    return k.add("paystation", a, {METAL: (58, 78, 104), METAL + 1: (38, 46, 56), GLASS: (150, 180, 160), PLAST: (226, 226, 220)})


def igloo(k, i):
    """A bottle bank."""
    s = 0.05
    a = np.zeros((28, 28, 34), np.uint8)
    for u in range(34):
        r = 13.4 if u < 18 else 13.4 * math.sqrt(max(0.05, 1 - ((u - 18) / 17) ** 2))
        a[disc(28, r), u] = PLAST + i % 3
    a[11:17, 24:28, 20:24] = PLAST + 4
    a[6:22, 26:28, 8:15][a[6:22, 26:28, 8:15] > 0] = PLAST + 3
    a[13:15, 13:15, 33] = PLAST + 4
    return k.add(f"igloo{i % 3}", a, {PLAST: (58, 104, 70), PLAST + 1: (60, 88, 128), PLAST + 2: (188, 156, 62), PLAST + 3: (226, 226, 216), PLAST + 4: (30, 32, 34)}, s)


def sortbin(k, i):
    """A slim bin with a coloured lid, beside the litter bin."""
    a = np.zeros((11, 11, 22), np.uint8)
    a[:, :, 0:18] = METAL
    a[:, :, 18:21] = PLAST + i % 2
    a[3:8, 10, 18:20] = METAL + 1
    a[2:9, 2:9, 21] = PLAST + i % 2
    return k.add(f"sortbin{i % 2}", a, {METAL: (72, 78, 80), METAL + 1: (20, 22, 24), PLAST: (44, 92, 150), PLAST + 1: (66, 128, 76)})


def infoboard(k):
    a = np.zeros((36, 4, 44), np.uint8)
    for x in (2, 32):
        a[x:x + 2, 1:3, :42] = METAL
    a[0:36, 1:3, 16:42] = METAL
    r = np.random.default_rng(5)
    m = np.full((32, 22), PLASTER, np.uint8)
    for _ in range(9):
        x, u = r.integers(1, 26), r.integers(1, 17)
        m[x:x + r.integers(3, 7), u:u + r.integers(2, 5)] = PLASTER + r.integers(1, 4)
    m[:, 10] = PLASTER + 4
    m[14, :] = PLASTER + 4
    a[2:34, 3, 18:40] = m
    a[2:34, 0, 18:40] = m
    a[:, :, 42:44] = METAL
    return k.add("infoboard", a, {METAL: (52, 64, 60), PLASTER: (232, 226, 206), PLASTER + 1: (178, 200, 160), PLASTER + 2: (206, 178, 150), PLASTER + 3: (160, 190, 206), PLASTER + 4: (246, 244, 236)})


def guidepost(k):
    a = np.zeros((34, 6, 54), np.uint8)
    a[16:18, 2:4, :] = METAL
    for u, x0, x1, c in ((44, 17, 34, 0), (38, 0, 17, 1), (32, 17, 32, 0)):
        a[x0:x1, 4, u:u + 5] = PLAST + c
        a[x0 + 3:x1 - 3, 4, u + 2] = PLASTER
    return k.add("guidepost", a, {METAL: (66, 70, 72), PLAST: (62, 92, 66), PLAST + 1: (112, 78, 48), PLASTER: (236, 234, 222)})


def binocular(k):
    a = np.zeros((10, 12, 28), np.uint8)
    a[3:7, 4:8, 0:20] = METAL
    a[1:9, 1:11, 20:26] = METAL + 1
    a[2:4, 11, 22:24] = GLASS
    a[6:8, 11, 22:24] = GLASS
    return k.add("binocular", a, {METAL: (70, 74, 78), METAL + 1: (150, 154, 156), GLASS: (120, 150, 160)})


def flagpole(k, i):
    a = np.zeros((32, 4, 180), np.uint8)
    a[0:2, 1:3, :] = METAL
    c = (PLAST + i % 3, PLASTER, PLAST + (i + 1) % 3)
    for x in range(2, 30):
        z = 1 + int(round(0.9 + math.sin(x / 4.5)))
        for b in range(3):
            a[x, z, 156 + b * 7:163 + b * 7] = c[b]
    return k.add(f"flag{i % 3}", a, {METAL: (206, 208, 208), PLASTER: (238, 236, 228), PLAST: (58, 88, 142), PLAST + 1: (178, 60, 50), PLAST + 2: (72, 126, 84)})


def clock(k):
    a = np.zeros((20, 10, 84), np.uint8)
    a[7:13, 2:8, 0:12] = METAL
    a[9:11, 4:6, 12:62] = METAL
    a[8:12, 3:7, 58:62] = METAL
    j, u = np.meshgrid(np.arange(20) - 9.5, np.arange(20) - 9.5, indexing="ij")
    d = np.hypot(j, u)
    for z in range(1, 9):
        a[:, z, 62:82][d <= 9.7] = METAL
    for z in (0, 9):
        a[:, z, 62:82][d <= 8.2] = PLASTER
        a[9:11, z, 72:79] = METAL + 1
        a[10:15, z, 71:73] = METAL + 1
    a[8:12, 3:7, 82:84] = METAL
    return k.add("clock", a, {METAL: (42, 58, 50), METAL + 1: (22, 24, 26), PLASTER: (242, 236, 216)}, emit={PLASTER: (0.4, 1)})


def charger(k):
    a = np.zeros((9, 8, 32), np.uint8)
    a[1:8, 1:6, 0:30] = PLAST
    a[0:9, 0:8, 0:2] = CONC
    a[2:7, 6, 20:26] = GLASS
    a[1:8, 1:6, 28:31] = PLAST + 1
    a[4, 6:8, 12:17] = PLAST + 2
    a[4:8, 6, 8] = PLAST + 2
    return k.add("charger", a, {CONC: (150, 148, 142), PLAST: (224, 226, 224), PLAST + 1: (70, 150, 110), PLAST + 2: (28, 30, 32), GLASS: (120, 180, 170)}, emit={GLASS: (0.5, 1)})


def phone(k):
    a = np.zeros((18, 18, 46), np.uint8)
    for x in (0, 16):
        for z in (0, 16):
            a[x:x + 2, z:z + 2, 0:43] = METAL
    a[0, 2:16, 4:42] = GLASS
    a[17, 2:16, 4:42] = GLASS
    a[2:16, 0, 4:42] = GLASS
    a[:, :, 43:46] = METAL
    a[5:13, 1:4, 18:32] = METAL + 1
    a[6:8, 4, 20:30] = PLAST
    a[4:14, 17, 43:45] = PLASTER
    return k.add("phone", a, {METAL: (52, 74, 96), METAL + 1: (120, 124, 126), GLASS: (156, 176, 182), PLAST: (24, 26, 28), PLASTER: (236, 234, 222)}, emit={PLASTER: (0.5, 1)})


def atm(k):
    a = np.zeros((14, 7, 36), np.uint8)
    a[:, 0:5, 0:36] = METAL
    a[1:13, 5, 30:35] = PLAST
    a[2:9, 5, 20:27] = GLASS
    a[2:12, 5:7, 15:17] = METAL + 1
    a[10:12, 5, 21:26] = METAL + 1
    a[3:11, 5, 11:12] = METAL + 1
    return k.add("atm", a, {METAL: (104, 110, 116), METAL + 1: (44, 48, 52), PLAST: (48, 96, 126), GLASS: (150, 200, 220)}, emit={GLASS: (0.7, 1), PLAST: (0.3, 1)})


def toilet(k):
    s = 0.05
    a = np.zeros((40, 44, 52), np.uint8)
    a[0:40, 0:44, 0:50] = METAL
    a[2:38, 2:42, 2:48] = 0
    a[10:26, 42:44, 2:44] = 0                              # the door stands open
    a[26, 42:44, 2:44] = METAL + 1
    a[:, :, 50:52] = METAL + 1
    a[4:12, 4:14, 2:11] = PLASTER
    a[28:36, 4:10, 16:19] = PLASTER
    a[29:37, 43, 30:42] = PLAST
    a[2:38, 2:42, 1] = CONC
    for u, w in ((39, 2), (37, 4), (35, 3), (33, 3), (31, 2)):
        a[33 - w // 2:33 + w - w // 2, 43, u] = PLASTER
    return k.add("toilet", a, {METAL: (118, 128, 122), METAL + 1: (72, 82, 78), PLASTER: (236, 236, 230), PLAST: (52, 82, 120), CONC: (128, 128, 124)}, s)


def shelter(k):
    """An open hut with a table."""
    s = 0.1
    a = np.zeros((36, 36, 34), np.uint8)
    for x in (3, 31):
        for z in (3, 31):
            a[x:x + 2, z:z + 2, 0:23] = WOOD
    for q in range(11):
        a[q:36 - q, q:36 - q, 23 + q] = WOOD + 1
    a[13:23, 8:28, 7] = WOOD + 2
    a[14:22, 11, 0:7] = WOOD
    a[14:22, 24, 0:7] = WOOD
    for x in (8, 25):
        a[x:x + 3, 8:28, 4] = WOOD + 2
        a[x + 1, 11, 0:4] = WOOD
        a[x + 1, 24, 0:4] = WOOD
    return k.add("hut", a, {WOOD: (104, 78, 52), WOOD + 1: (86, 62, 44), WOOD + 2: (134, 104, 72)}, s)


def picnic(k):
    s = 0.05
    a = np.zeros((36, 32, 16), np.uint8)
    a[0:36, 9:23, 14:16] = WOOD
    a[0:36, 13, 14:16] = WOOD + 1
    a[0:36, 18, 14:16] = WOOD + 1
    for z in (0, 27):
        a[0:36, z:z + 5, 8:9] = WOOD
    for x in (5, 29):
        a[x:x + 2, 1:31, 7] = WOOD + 1
        for u in range(14):
            q = int(round((13 - u) * 0.35))
            a[x:x + 2, 10 - q:12 - q, u] = WOOD + 1
            a[x:x + 2, 20 + q:22 + q, u] = WOOD + 1
    return k.add("picnic", a, {WOOD: (136, 104, 70), WOOD + 1: (104, 78, 52)}, s)


def firepit(k):
    s = 0.05
    a = np.zeros((24, 24, 8), np.uint8)
    a[disc(24, 11.6), 0:7] = CONC
    a[disc(24, 8.4), 1:8] = 0
    a[disc(24, 8.4), 0:2] = CONC + 1
    a[5:19, 10:13, 2:4] = WOOD
    a[10:13, 5:19, 4:6] = WOOD
    return k.add("firepit", a, {CONC: (112, 106, 98), CONC + 1: (44, 42, 40), WOOD: (92, 66, 44)}, s)


def cross(k):
    s = 0.05
    a = np.zeros((20, 14, 52), np.uint8)
    a[1:19, 0:14, 0:4] = CONC
    a[4:16, 2:12, 4:16] = CONC
    a[8:12, 5:9, 16:52] = CONC + 1
    a[2:18, 5:9, 38:42] = CONC + 1
    return k.add("cross", a, {CONC: (146, 140, 128), CONC + 1: (166, 160, 146)}, s)


def tank(k, r, h):
    """A storage tank: steel shell, seams, a stair, a rail round the roof. Hollow."""
    s = 0.2 if r <= 8 else 0.4
    n, u = max(6, int(2 * r / s) // 2 * 2 + 2), max(6, int(h / s))
    a = np.zeros((n, n, u + 4), np.uint8)
    shell, inner = disc(n, n / 2 - 1.1), disc(n, n / 2 - 2.6)
    a[shell, 0:u] = METAL
    a[inner, 1:u - 1] = 0
    seam = shell & ~inner
    for q in range(int(2.4 / s), u, int(2.4 / s)):
        a[seam, q] = METAL + 1
    rim = shell & ~disc(n, n / 2 - 1.9)
    a[rim, u + 3] = METAL + 2
    i, j = np.indices((n, n))
    a[rim & ((i + j) % 4 == 0), u:u + 3] = METAL + 2
    c = (n - 1) / 2                                        # the stair winds up the shell
    for q in range(u):
        t = q * s / 0.8 / max(r, 0.5)
        x, z = int(round(c + (n / 2 - 0.6) * math.cos(t))), int(round(c + (n / 2 - 0.6) * math.sin(t)))
        if 0 <= x < n and 0 <= z < n and a[x, z, q] == 0:
            a[x, z, q] = METAL + 2
    return k.add(f"tank{n}_{u}_{int(s * 10)}", a, {METAL: (206, 206, 198), METAL + 1: (182, 182, 174), METAL + 2: (118, 122, 124)}, s)


def silo(k, r, h):
    s = 0.2
    n, u = int(2 * r / s) // 2 * 2, int(h / s)
    cap = int(r / s * 0.6)
    a = np.zeros((n, n, u + cap), np.uint8)
    a[disc(n, n / 2), 0:u] = METAL
    a[disc(n, n / 2 - 1.6), 1:u] = 0
    ring = disc(n, n / 2) & ~disc(n, n / 2 - 1.6)
    a[ring, 5:u:6] = METAL + 1
    for q in range(cap):
        a[disc(n, n / 2 * (1 - q / cap)), u + q] = METAL + 1
    return k.add(f"silo{n}_{u}", a, {METAL: (178, 182, 182), METAL + 1: (146, 150, 150)}, s)


def watertower(k):
    s = 0.2
    a = np.zeros((40, 40, 130), np.uint8)
    for x in (8, 30):
        for z in (8, 30):
            a[x:x + 2, z:z + 2, 0:92] = METAL + 1
    for u in range(0, 92):
        q = 8 + int(abs(u % 44 - 22))
        a[min(q, 31), 8:10, u] = METAL + 1
        a[min(q, 31), 30:32, u] = METAL + 1
        a[8:10, min(q, 31), u] = METAL + 1
        a[30:32, min(q, 31), u] = METAL + 1
    a[disc(40, 19), 92:120] = METAL
    a[disc(40, 17.6), 93:119] = 0
    for q in range(10):
        a[disc(40, 19.5 - q * 1.9), 120 + q] = METAL + 1
    a[disc(40, 1.4), 0:92] = METAL
    return k.add("watertower", a, {METAL: (190, 196, 194), METAL + 1: (112, 118, 120)}, s)


def chimney(k, h):
    s = 0.2
    u = min(250, int(h / s))
    n = max(8, int(h * 0.09 / s) // 2 * 2 + 4)
    a = np.zeros((n, n, u), np.uint8)
    for q in range(u):
        r = n / 2 * (1 - 0.42 * q / u)
        a[disc(n, r) & ~disc(n, r - 1.6), q] = BRICK + (q // 2 % 2)
    a[:, :, u - 12:u - 7][a[:, :, u - 12:u - 7] > 0] = PLASTER
    return k.add(f"chimney{u}", a, {BRICK: (140, 86, 68), BRICK + 1: (126, 76, 60), PLASTER: (222, 216, 204)}, s)


def lattice(k, h, look):
    """A steel tower. look: mast (antennas), pylon (three arms), flood (lights)."""
    s = 0.2
    u = min(250, int(h / s))
    w = 34 if look == "pylon" else 18
    b = 14 if look == "pylon" else 9
    c = w // 2
    a = np.zeros((w, w, u), np.uint8)
    for q in range(u):
        r = max(1, int(round(b * (1 - q / (u * 0.8)) / 1))) if q < u * 0.8 else 1
        r = max(1, min(c - 1, int(round(b / 2 + b / 2 * (1 - min(1, q / (u * 0.8)) * 1.7)))))
        for x in (c - r, c + r - 1):
            for z in (c - r, c + r - 1):
                a[x, z, q] = METAL
        t = q % max(4, 2 * r)                              # the zigzag of every side
        p = c - r + min(t, max(4, 2 * r) - 1, 2 * r - 1)
        for z in (c - r, c + r - 1):
            a[p, z, q] = METAL
            a[z, p, q] = METAL
    if look == "pylon":
        for f, l in ((0.68, 16), (0.8, 13), (0.92, 10)):
            q = int(u * f)
            a[c - l:c + l, c - 1:c + 1, q] = METAL
            a[c - l // 2:c + l // 2, c - 1:c + 1, q + 1] = METAL
            for x in (c - l, c + l - 1):
                a[x, c, q - 4:q] = PLASTER
    elif look == "mast":
        for f in (0.7, 0.82, 0.93):
            q = int(u * f)
            for x, z in ((c - 4, c), (c + 4, c), (c, c - 4), (c, c + 4)):
                a[x, z, q:q + 6] = PLASTER
            a[c - 4:c + 5, c, q + 2] = METAL
            a[c, c - 4:c + 5, q + 2] = METAL
        a[c, c, u - 2:] = PLAST
    else:
        a[1:w - 1, c - 1, u - 7:u] = METAL
        a[2:w - 2, c, u - 6:u - 1] = PLASTER
    return k.add(f"tower_{look}{u}", a, {METAL: (150, 154, 156), PLASTER: (236, 236, 228), PLAST: (200, 40, 34)}, s, emit={PLAST: (0.8, 2)} if look == "mast" else {PLASTER: (0.8, 3)} if look == "flood" else None)


def crane(k):
    """A harbour gantry crane: portal, legs, boom over the water. 0.4 m voxels, boom along +z."""
    s = 0.4
    a = np.zeros((36, 150, 110), np.uint8)
    for x in (2, 31):
        for z in (30, 66):
            a[x:x + 3, z:z + 3, 0:76] = METAL
        a[x:x + 3, 30:69, 30:33] = METAL
        a[x:x + 3, 30:69, 74:77] = METAL
        a[x + 1, 30:69, 2:4] = METAL + 1
        for q in range(36):
            a[x + 1, 33 + q % 34, 33 + q] = METAL
    for z in (30, 66):
        a[2:34, z:z + 3, 74:77] = METAL
        a[2:34, z:z + 3, 30:32] = METAL
    for x in (13, 21):
        a[x:x + 2, 2:148, 78:81] = METAL
    a[13:23, 2:148:8, 78:80] = METAL
    for x in (13, 21):
        for q in range(30):
            a[x:x + 2, 48:50, 80 + q] = METAL
        for q in range(26):                                # stays from the mast to both ends of the boom
            a[x, 50 + int(q * 3.3), 109 - q] = METAL + 1
            a[x, 47 - int(q * 1.6), 109 - q] = METAL + 1
    a[12:24, 6:24, 81:89] = PLASTER
    a[15:21, 84:92, 74:78] = METAL + 1
    a[17:19, 86:90, 46:74:27] = METAL + 1
    a[17, 87, 46:74] = METAL + 1
    a[12:24, 82:94, 43:46] = METAL + 2
    return k.add("crane", a, {METAL: (52, 98, 150), METAL + 1: (90, 94, 98), METAL + 2: (214, 160, 48), PLASTER: (222, 222, 214)}, s)


def gantry(k, w):
    """A frame over the road with plain direction signs."""
    s = 0.1
    n = min(250, int(w / s) // 2 * 2)
    a = np.zeros((n, 6, 76), np.uint8)
    for x in (0, n - 4):
        a[x:x + 4, 1:5, 0:70] = METAL
    for u in (58, 68):
        a[:, 1:3, u:u + 2] = METAL
    for x in range(0, n):
        a[x, 1:3, 60 + min(x % 16, 15 - x % 16)] = METAL
    p = max(1, n // 60)
    for q in range(p):
        c = int((q + 0.5) * n / p)
        a[max(0, c - 22):c + 22, 4:6, 54:75] = PLAST
        a[max(0, c - 21):c + 21, 5, 55:74] = PLASTER
        a[max(0, c - 20):c + 20, 5, 56:73] = PLAST
        a[max(0, c - 14):c + 6, 5, 67:69] = PLASTER
        a[max(0, c - 14):c + 12, 5, 61:63] = PLASTER
    return k.add(f"gantry{n}", a, {METAL: (150, 154, 156), PLAST: (36, 92, 66), PLASTER: (236, 236, 230)}, s)


def metro(k, word):
    """The way down to the trains: a railing on three sides, dark steps, a lit sign."""
    s = 0.1
    a = np.zeros((26, 48, 32), np.uint8)
    a[2:24, 2:48, 0] = PLAST
    for q in range(5):                                     # the first steps still catch the light
        a[2:24, 47 - q * 2, 0] = CONC
    a[0:2, 0:46, 0:4] = CONC
    a[24:26, 0:46, 0:4] = CONC
    a[0:26, 0:2, 0:4] = CONC
    for x in (0, 25):
        a[x, 0:46, 10] = METAL
        a[x, 0:46:4, 4:10] = METAL
        a[x, 1:45, 5:9][a[x, 1:45, 5:9] == 0] = GLASS
    a[0:26, 0, 10] = METAL
    a[0:26, 0, 4:9] = GLASS
    for x in (0, 24):
        a[x:x + 2, 45:47, 0:31] = METAL
    a[0:26, 44:47, 24:31] = PLAST + 1
    m = text_mask(word)
    x0 = (26 - m.shape[0]) // 2
    a[max(0, x0):x0 + m.shape[0], 47, 25:30][m[:26 - max(0, x0)]] = PLASTER
    return k.add("metro", a, {PLAST: (16, 16, 18), PLAST + 1: (34, 74, 128), CONC: (128, 126, 120), METAL: (86, 92, 96), GLASS: (150, 172, 176), PLASTER: (240, 240, 232)}, s, emit={PLASTER: (0.8, 2)})


def lift(k):
    s = 0.1
    a = np.zeros((24, 24, 38), np.uint8)
    for x in (0, 22):
        for z in (0, 22):
            a[x:x + 2, z:z + 2, 0:36] = METAL
    a[1, 2:22, 1:34] = GLASS
    a[22, 2:22, 1:34] = GLASS
    a[2:22, 1, 1:34] = GLASS
    a[:, :, 34:38] = METAL + 1
    a[2:22, 22, 24:34] = METAL
    a[2:12, 22, 1:24] = METAL + 1
    a[13:22, 22, 1:24] = METAL + 1
    a[:, :, 0] = CONC
    return k.add("lift", a, {METAL: (120, 126, 130), METAL + 1: (84, 90, 94), GLASS: (150, 176, 182), CONC: (140, 138, 132)}, s)


def liftgate(k):
    """A raised barrier arm beside its box."""
    a = np.zeros((62, 8, 76), np.uint8)
    a[2:10, 0:8, 0:20] = METAL
    for q in range(66):
        x = 6 + int(q * 0.28)
        a[x:x + 2, 3:5, 18 + int(q * 0.86)] = PLAST if q // 8 % 2 else PLASTER
    return k.add("liftgate", a[:30], {METAL: (212, 160, 48), PLAST: (184, 42, 34), PLASTER: (236, 236, 230)})


def crossbuck(k, arm):
    """A level crossing: cross, two red lamps, and an open barrier arm where the road is a real one."""
    a = np.zeros((26, 8, 74 if arm else 60), np.uint8)
    a[12:14, 2:4, 0:56] = METAL
    for q in range(-10, 11):
        for v in (1, -1):
            a[13 + q, 4, 49 + int(round(q * v * 0.55)):51 + int(round(q * v * 0.55))] = PLASTER
    a[6:20, 3, 34:39] = PLAST + 1
    for x in (7, 16):
        a[x:x + 3, 4, 35:38] = PLAST
    if arm:
        a[10:16, 0:5, 0:16] = METAL + 1
        for q in range(58):
            a[17 + q // 14, 1:3, 14 + q] = PLAST if q // 8 % 2 else PLASTER
    return k.add("crossbuck_arm" if arm else "crossbuck", a, {METAL: (150, 154, 156), METAL + 1: (120, 124, 126), PLASTER: (236, 236, 230), PLAST: (176, 34, 28), PLAST + 1: (26, 28, 30)})


def buffer(k):
    a = np.zeros((26, 16, 14), np.uint8)
    for x in (4, 20):
        a[x:x + 2, 2:12, 0:9] = METAL
        a[x - 1:x + 3, 12:16, 8:12] = METAL + 1
        for q in range(9):
            a[x:x + 2, q, q] = METAL
    a[0:26, 10:13, 8:12] = PLAST
    a[np.arange(26) // 4 % 2 == 0, 10:13, 8:12] = PLASTER
    a[4:22, 12:14, 9:11] = METAL + 1
    return k.add("buffer", a, {METAL: (84, 80, 76), METAL + 1: (52, 52, 54), PLAST: (180, 40, 34), PLASTER: (232, 230, 220)}, 0.1)


def railsignal(k):
    a = np.zeros((10, 8, 90), np.uint8)
    a[4:6, 1:3, 0:88] = METAL
    a[1:9, 3:5, 66:90] = PLAST + 1
    a[4:6, 5, 82:85] = PLAST + 2
    a[4:6, 5, 76:79] = PLAST + 2
    a[4:6, 5, 70:73] = PLAST
    return k.add("railsignal", a, {METAL: (130, 134, 136), PLAST: (70, 210, 110), PLAST + 1: (24, 26, 28), PLAST + 2: (60, 30, 24)}, emit={PLAST: (0.9, 2)})


def stopsign(k, look):
    a = np.zeros((16, 3, 56), np.uint8)
    a[7:9, 0:2, 0:54] = METAL
    j, u = np.meshgrid(np.arange(16) - 7.5, np.arange(16) - 7.5, indexing="ij")
    if look == "stop":
        m, e = (np.maximum(abs(j), abs(u)) <= 7.5) & (abs(j) + abs(u) <= 10.7), (np.maximum(abs(j), abs(u)) <= 6.6) & (abs(j) + abs(u) <= 9.4)
        face = np.where(e, PLAST, PLASTER)
    else:                                                  # give way: a white triangle, point down
        m = abs(j) <= (u + 7.5) * 0.53
        face = np.where(abs(j) <= (u + 7.5) * 0.53 - 2.2, PLASTER, PLAST)
        face[:, 14:] = PLAST
    a[:, 2, 40:56][m] = face[m]
    a[:, 1, 40:56][m] = METAL
    return k.add(f"sign_{look}", a, {METAL: (150, 154, 156), PLAST: (182, 36, 30), PLASTER: (240, 240, 234)})


def rocks_of():
    return [f"BUILT-IN/vox/nature/stone/rock{i}.vox" for i in (1, 2, 3, 4)]


def play(k, what):
    """Playground: swing, slide, frame, sandpit, seesaw."""
    s = 0.05
    pal = {METAL: (196, 62, 48), METAL + 1: (56, 104, 168), METAL + 2: (228, 178, 58), PLAST: (36, 38, 40), WOOD: (140, 108, 72), WOOD + 1: (114, 86, 58), 25: (206, 186, 142)}
    if what == "swing":
        a = np.zeros((64, 34, 44), np.uint8)
        a[:, 16:18, 42:44] = METAL
        for x in (0, 62):
            for q in range(42):
                z = int(round((41 - q) * 0.36))
                a[x:x + 2, 16 - z:18 - z, q] = METAL
                a[x:x + 2, 16 + z:18 + z, q] = METAL
        for x in (14, 38):
            a[x, 17, 9:42] = PLAST
            a[x + 9, 17, 9:42] = PLAST
            a[x:x + 10, 15:19, 8] = PLAST
    elif what == "slide":
        a = np.zeros((18, 76, 44), np.uint8)
        for x in (1, 15):
            for z in (2, 16):
                a[x:x + 2, z:z + 2, 0:42] = METAL + 1
        a[1:17, 2:18, 28:30] = WOOD
        a[1:17, 2:18, 42:44] = METAL + 2
        for q in range(1, 6):
            a[2:16, 0:2, q * 5] = METAL
        for x in (2, 15):
            a[x, 0:2, 0:34] = METAL + 1
        for z in range(18, 74):
            u = max(3, int(round(29 - (z - 18) * 0.52)))
            a[4:14, z, u:u + 2] = METAL + 2
            a[3, z, u:u + 6] = METAL + 2
            a[14, z, u:u + 6] = METAL + 2
    elif what == "frame":
        a = np.zeros((42, 42, 42), np.uint8)
        for x in range(0, 41, 20):
            for z in range(0, 41, 20):
                a[x:x + 2, z:z + 2, :] = METAL + 1
        for u in (12, 26, 40):
            for q in range(0, 41, 20):
                a[:, q:q + 2, u:u + 2] = METAL
                a[q:q + 2, :, u:u + 2] = METAL + 2
    elif what == "sand":
        a = np.zeros((60, 60, 6), np.uint8)
        a[:, :, 0:6] = WOOD
        a[4:56, 4:56, 4:6] = 0
        a[4:56, 4:56, 0:4] = 25
    else:
        a = np.zeros((8, 64, 20), np.uint8)
        a[2:6, 30:34, 0:9] = METAL
        for z in range(64):
            a[1:7, z, 9 + int(round((z - 31.5) * 0.18)):11 + int(round((z - 31.5) * 0.18))] = METAL + 2
        for z in (8, 55):
            a[2:6, z, 11 + int(round((z - 31.5) * 0.18)):17 + int(round((z - 31.5) * 0.18))] = METAL
    return k.add(f"play_{what}", a, pal, s)


def goal(k, look):
    s = 0.05 if look != "soccer" else 0.1
    if look == "soccer":
        a = np.zeros((74, 20, 25), np.uint8)
        a[0, 19, :] = PLASTER
        a[73, 19, :] = PLASTER
        a[:, 19, 24] = PLASTER
        for x in range(74):
            for u in range(24):
                z = int(round(u * 0.6))
                if (x % 3 == 0 or u % 3 == 0):
                    a[x, z, u] = PLAST
        for x in (0, 73):
            for z in range(19):
                for u in range(24):
                    if z >= u * 0.6 and (z % 3 == 0 or u % 3 == 0):
                        a[x, z, u] = PLAST
    elif look == "hoop":
        a = np.zeros((36, 30, 76), np.uint8)
        a[17:19, 2:4, 0:64] = METAL
        a[17:19, 2:16, 62:64] = METAL
        a[0:36, 16:17, 54:75] = PLASTER
        a[12:24, 17, 57:66] = PLAST + 1
        a[13:23, 17, 58:65] = PLASTER
        r = disc(12, 5.6) & ~disc(12, 4.4)
        a[12:24, 18:30, 57][r] = PLAST + 1
        a[12:24, 18:30, 50:57:2][r] = PLAST
    else:                                                  # a net across the court
        a = np.zeros((250, 2, 22), np.uint8)
        a[0:2, :, :] = METAL
        a[248:250, :, :] = METAL
        a[:, 0, 19:21] = PLASTER
        a[::3, 0, 2:19] = PLAST
        a[:, 0, 2:19:3] = PLAST
    return k.add(f"goal_{look}", a, {METAL: (92, 98, 102), PLASTER: (240, 240, 234), PLAST: (206, 208, 204), PLAST + 1: (206, 84, 36)}, s, keep=(PLAST + 1,))


def tabletennis(k):
    a = np.zeros((56, 32, 20), np.uint8)
    a[0:56, 1:31, 13:15] = CONC + 1
    a[0:56, 15:17, 14] = PLASTER
    a[27:29, 0:32, 15:18] = METAL
    for x in (8, 44):
        a[x:x + 4, 8:24, 0:13] = CONC
    return k.add("tabletennis", a, {CONC: (150, 148, 142), CONC + 1: (58, 98, 90), PLASTER: (236, 236, 230), METAL: (120, 124, 126)})


def pump(k):
    a = np.zeros((16, 10, 38), np.uint8)
    a[:, :, 0:3] = CONC
    a[1:15, 1:9, 3:36] = METAL
    a[1:15, 1:9, 30:36] = PLAST
    for z in (0, 9):
        a[3:13, z, 22:28] = GLASS
        a[1:3, z, 12:20] = PLAST + 1
        a[13:15, z, 12:20] = PLAST + 1
    return k.add("pump", a, {CONC: (150, 148, 142), METAL: (216, 216, 210), PLAST: (182, 48, 38), PLAST + 1: (30, 32, 34), GLASS: (150, 200, 180)}, emit={GLASS: (0.5, 1)})


def billboard(k, i):
    s = 0.1
    a = np.zeros((60, 6, 72), np.uint8)
    for x in (12, 46):
        a[x:x + 2, 2:4, 0:44] = METAL
    a[0:60, 2:5, 40:72] = METAL
    a[1:59, 5, 41:71] = PLASTER + i % 2
    a[1:59, 5, 41:50] = PLASTER + 2
    j, u = np.meshgrid(np.arange(58), np.arange(30), indexing="ij")
    a[1:59, 5, 41:71][np.hypot(j - 42, u - 18) < 7] = PLASTER + 3
    m = text_mask("SUMMER" if i % 2 else "COFFEE")
    a[4:4 + m.shape[0], 5, 58:63][m] = PLASTER + 4
    return k.add(f"billboard{i % 2}", a, {METAL: (84, 88, 90), PLASTER: (120, 178, 198), PLASTER + 1: (214, 196, 160), PLASTER + 2: (92, 128, 96), PLASTER + 3: (232, 176, 74), PLASTER + 4: (40, 44, 48)}, s)


def mural(k, w, h, i):
    """A painted wall: big plain shapes, one voxel thick."""
    s = 0.1
    n, u = int(w / s), int(h / s)
    a = np.zeros((n, 1, u), np.uint8)
    x, y = np.meshgrid(np.arange(n), np.arange(u), indexing="ij")
    r = np.random.default_rng(i * 13 + n)
    m = np.full((n, u), PLASTER, np.uint8)
    for q in range(4):
        m[y < u * (0.7 - q * 0.17) + 4 * np.sin(x / (5 + 2 * q) + r.random() * 6)] = PLASTER + 1 + q
    c = (r.uniform(0.25, 0.75) * n, u * 0.76)
    m[np.hypot(x - c[0], y - c[1]) < u * 0.16] = PLASTER + 5
    a[:, 0, :] = m
    sets = (((214, 226, 224), (64, 108, 140), (44, 78, 108), (220, 142, 76), (178, 74, 58), (242, 204, 98)),
            ((236, 214, 186), (180, 92, 72), (120, 62, 74), (72, 60, 92), (44, 44, 70), (246, 226, 160)),
            ((198, 222, 206), (96, 150, 110), (58, 112, 92), (38, 78, 80), (226, 190, 92), (222, 98, 78)))
    return k.add(f"mural{n}_{u}_{i % 3}", a, {PLASTER + q: c_ for q, c_ in enumerate(sets[i % 3])}, s)


def bale(k):
    a = np.zeros((14, 14, 14), np.uint8)
    j, u = np.meshgrid(np.arange(14) - 6.5, np.arange(14) - 6.5, indexing="ij")
    a[:, np.hypot(j, u) <= 7] = LEAF
    a[::5, np.hypot(j, u) <= 7] = LEAF + 1
    return k.add("bale", a, {LEAF: (196, 168, 98), LEAF + 1: (176, 148, 84)}, 0.1)


def hide(k):
    """A raised hide at the edge of a field."""
    s = 0.1
    a = np.zeros((20, 26, 48), np.uint8)
    for x in (1, 17):
        for z in (4, 20):
            a[x:x + 2, z:z + 2, 0:44] = WOOD
    a[1:19, 4:22, 22:24] = WOOD + 1
    a[1:19, 4, 24:34] = WOOD + 1
    a[1:19, 21, 24:34] = WOOD + 1
    a[1, 4:22, 24:34] = WOOD + 1
    a[0:20, 2:24, 44:46] = WOOD + 2
    for q in range(2, 24, 3):
        a[6:14, 24, q] = WOOD
    a[5:7, 24, 0:26] = WOOD
    a[13:15, 24, 0:26] = WOOD
    return k.add("hide", a, {WOOD: (98, 72, 48), WOOD + 1: (118, 90, 62), WOOD + 2: (70, 54, 40)}, s)


def parasol(k, i):
    s = 0.05
    a = np.zeros((40, 66, 46), np.uint8)
    a[19:21, 19:21, 0:44] = WOOD
    for q in range(8):
        r = disc(40, 19.6 - q * 2.3)
        x, z = np.indices((40, 40))
        v = np.where((np.arctan2(x - 19.5, z - 19.5) * 8 / math.pi / 2).astype(int) % 2 == 0, PLAST + i % 3, PLASTER)
        a[:, :40, 37 + q][r] = v[r]
    a[4:16, 26:64, 5:7] = PLASTER                          # a lounger
    a[4:16, 26:30, 7:14] = PLASTER
    for x in (4, 15):
        for z in (30, 60):
            a[x, z, 0:5] = WOOD
    a[24:36, 30:62, 0] = PLAST + (i + 1) % 3               # a towel
    return k.add(f"parasol{i % 3}", a, {WOOD: (190, 178, 156), PLASTER: (240, 238, 230), PLAST: (206, 80, 60), PLAST + 1: (66, 124, 170), PLAST + 2: (232, 186, 80)}, s)


def lifeguard(k):
    s = 0.1
    a = np.zeros((26, 40, 42), np.uint8)
    for x in (2, 22):
        for z in (4, 22):
            a[x:x + 2, z:z + 2, 0:18] = WOOD
    a[0:26, 0:28, 16:18] = WOOD
    a[4:22, 2:18, 18:36] = PLASTER
    a[6:20, 4:16, 18:34] = 0
    a[8:18, 17, 24:32] = 0
    a[15:20, 17, 18:33] = 0
    a[2:24, 0:26, 36:38] = METAL
    for q in range(12):
        a[8:18, 28 + q, 16 - q] = WOOD
    a[12:14, 0:2, 38:42] = METAL
    return k.add("lifeguard", a, {WOOD: (150, 122, 86), PLASTER: (120, 176, 190), METAL: (206, 80, 60)}, s)


def buoy(k, i):
    s = 0.05
    a = np.zeros((26, 26, 70), np.uint8)
    a[disc(26, 12.6), 6:18] = METAL + i % 2
    for u in range(18, 56):
        r = 11 - (u - 18) * 0.22
        for t in range(4):
            x, z = 12.5 + r * math.cos(t * math.pi / 2 + 0.78), 12.5 + r * math.sin(t * math.pi / 2 + 0.78)
            a[int(x):int(x) + 2, int(z):int(z) + 2, u] = METAL + i % 2
    a[disc(26, 5), 54:58] = METAL + i % 2
    a[10:16, 10:16, 58:62] = PLASTER
    return k.add(f"buoy{i % 2}", a, {METAL: (186, 46, 38), METAL + 1: (52, 118, 74), PLASTER: (244, 236, 200)}, s, emit={PLASTER: (0.9, 3)})


def mooring(k):
    a = np.zeros((12, 12, 12), np.uint8)
    a[disc(12, 5.6), 0:2] = METAL
    a[disc(12, 3.4), 2:9] = METAL
    a[disc(12, 5.2), 8:11] = METAL
    return k.add("mooring", a, {METAL: (36, 38, 42)})


def pool(k, w, d):
    s = 0.1
    n, m = min(250, int(w / s) // 2 * 2), min(250, int(d / s) // 2 * 2)
    a = np.zeros((n, m, 7), np.uint8)                      # the basin is a blue floor under a skin of water: the street layer has no hole
    a[:, :, 0:7] = CONC
    a[4:-4, 4:-4, 5] = CONC + 1
    a[4:-4, 4:-4, 6] = GLASS
    return k.add(f"pool{n}_{m}", a, {CONC: (214, 208, 194), CONC + 1: (58, 158, 190), GLASS: (84, 178, 200)}, s)


def substation(k):
    s = 0.1
    a = np.zeros((26, 20, 24), np.uint8)
    a[0:26, 0:20, 0:2] = CONC
    a[1:25, 1:19, 2:22] = METAL
    a[0:26, 0:20, 22:24] = METAL + 1
    a[12:14, 18, 3:21] = METAL + 1
    for u in range(6, 12):
        a[3:11, 18, u] = METAL + 1 if u % 2 else METAL
        a[15:23, 18, u] = METAL + 1 if u % 2 else METAL
    a[5:9, 19, 14:18] = PLAST
    return k.add("substation", a, {CONC: (142, 140, 134), METAL: (96, 118, 102), METAL + 1: (70, 88, 76), PLAST: (228, 184, 48)}, s)


def pole(k):
    """A wooden power pole with a crossarm, as in v2_build."""
    a = np.zeros((22, 4, 92), np.uint8)
    a[9:13, 1:3, :90] = WOOD
    a[0:22, 1:3, 82:84] = WOOD + 1
    for x in (1, 11, 20):
        a[x, 1:3, 84:87] = METAL
    return k.add("pole", a, {WOOD: (88, 66, 46), WOOD + 1: (98, 74, 52), METAL: (150, 150, 155)}, 0.1)


# ------------------------------------------------------------------------------------------------ behind and beside houses
def mailbox(k, i):
    a = np.zeros((6, 11, 25), np.uint8)
    a[2:4, 4:6, 0:18] = WOOD
    a[1:5, 0:11, 17:22] = METAL + i % 3
    a[2:4, 0:11, 22] = METAL + i % 3
    a[5, 6:8, 18:24] = PLAST
    a[1:5, 10, 18:21] = METAL + 3
    return k.add(f"mailbox{i % 3}", a, {WOOD: (110, 84, 58), METAL: (38, 40, 44), METAL + 1: (196, 198, 196), METAL + 2: (58, 82, 110), METAL + 3: (140, 142, 142), PLAST: (188, 40, 34)})


def shed(k, i):
    s = 0.1
    a = np.zeros((26, 22, 30), np.uint8)
    a[1:25, 1:21, 0:20] = WOOD + i % 3
    a[1:25:3, 1:21, 0:20][a[1:25:3, 1:21, 0:20] > 0] = WOOD + 3
    a[2:24, 2:20, 1:20] = 0
    a[8:18, 20, 1:18] = WOOD + 4
    a[13, 20, 1:18] = WOOD + 3
    for q in range(10):
        a[0:26, q:22 - q, 19 + q] = WOOD + 5
        a[2:24, q + 2:20 - q, 19 + q] = 0
        if q < 9:
            for x in (1, 24):
                a[x, q + 1:21 - q, 19 + q] = WOOD + i % 3
    return k.add(f"shed{i % 3}", a, {WOOD: (134, 104, 72), WOOD + 1: (112, 124, 116), WOOD + 2: (120, 60, 46), WOOD + 3: (92, 72, 52), WOOD + 4: (214, 208, 196), WOOD + 5: (66, 64, 64)}, s)


def trampoline(k):
    s = 0.1
    a = np.zeros((34, 34, 26), np.uint8)
    ring = disc(34, 16.6) & ~disc(34, 15.2)
    a[disc(34, 15.2), 7] = PLAST + 1
    a[ring, 7:9] = PLAST
    for t in range(6):
        x, z = 16.5 + 15.9 * math.cos(t * math.pi / 3), 16.5 + 15.9 * math.sin(t * math.pi / 3)
        a[int(x), int(z), 0:26] = METAL
    a[ring, 24] = METAL
    i, j = np.indices((34, 34))
    a[ring & ((i + j) % 3 == 0), 9:24:2] = PLAST + 1
    return k.add("trampoline", a, {METAL: (150, 154, 156), PLAST: (46, 92, 156), PLAST + 1: (30, 32, 34)}, s)


def grill(k):
    a = np.zeros((24, 12, 23), np.uint8)
    for x in (4, 18):
        for z in (2, 9):
            a[x, z, 0:12] = METAL
    a[3:20, 1:11, 11:17] = METAL + 1
    a[4:19, 2:10, 17:20] = METAL + 1
    a[6:17, 11, 16] = METAL
    a[0:3, 1:11, 14] = WOOD
    a[20:24, 1:11, 14] = WOOD
    return k.add("grill", a, {METAL: (120, 124, 126), METAL + 1: (34, 36, 38), WOOD: (120, 90, 60)})


def washing(k):
    s = 0.05
    a = np.zeros((90, 6, 40), np.uint8)
    for x in (0, 88):
        a[x:x + 2, 2:4, :] = METAL
        a[x:x + 2, 0:6, 38:40] = METAL
    for z in (0, 5):
        a[:, z, 38] = METAL + 1
    for x, w, h, c in ((6, 16, 18, 0), (26, 9, 14, 1), (38, 20, 22, 2), (62, 8, 13, 3), (72, 10, 16, 0)):
        a[x:x + w, 0, 38 - h:38] = PLASTER + c
    return k.add("washing", a, {METAL: (150, 154, 156), METAL + 1: (210, 210, 204), PLASTER: (236, 236, 230), PLASTER + 1: (150, 70, 62), PLASTER + 2: (150, 178, 200), PLASTER + 3: (220, 190, 110)}, s)


def woodpile(k):
    s = 0.1
    a = np.zeros((24, 6, 14), np.uint8)
    x, u = np.meshgrid(np.arange(24), np.arange(14), indexing="ij")
    a[:, :, :] = (WOOD + ((x // 2 * 5 + u // 2 * 3) % 3))[:, None, :]
    a[:, 5, :][(x + u) % 2 == 0] = WOOD + 3
    a[0:24, :, 12:14] = WOOD + 4
    return k.add("woodpile", a, {WOOD: (150, 116, 80), WOOD + 1: (134, 102, 70), WOOD + 2: (164, 130, 92), WOOD + 3: (96, 72, 50), WOOD + 4: (82, 78, 74)}, s)


def bed(k, i):
    """A raised bed with vegetables or flowers."""
    s = 0.05
    a = np.zeros((44, 22, 16), np.uint8)
    a[:, :, 0:6] = WOOD
    a[2:42, 2:20, 1:6] = 25
    r = np.random.default_rng(i)
    for x in range(4, 40, 5):
        for z in (5, 11, 16):
            h = int(r.integers(3, 9))
            a[x - 1:x + 2, z - 1:z + 2, 6:6 + h] = LEAF + int(r.integers(0, 2))
            if i % 2:
                a[x, z, 6 + h] = PLAST + int(r.integers(0, 3))
    return k.add(f"bed{i % 2}", a, {WOOD: (118, 90, 60), 25: (74, 58, 44), LEAF: (70, 104, 48), LEAF + 1: (92, 126, 60), PLAST: (208, 92, 92), PLAST + 1: (232, 196, 88), PLAST + 2: (226, 226, 220)}, s)


def garage(k, i):
    """A free-standing garage for one car, door shut."""
    s = 0.1
    a = np.zeros((34, 58, 34), np.uint8)
    a[1:33, 1:57, 0:24] = PLASTER + i % 3
    a[2:32, 2:56, 1:24] = 0
    a[5:29, 56, 0:21] = METAL
    a[5:29, 56, 3:21:4] = METAL + 1
    for q in range(10):
        a[q * 17 // 10:34 - q * 17 // 10, 0:58, 24 + q] = WOOD
        if q < 9:
            a[q * 17 // 10 + 2:32 - q * 17 // 10, 2:56, 24 + q] = 0
            for z in (1, 56):
                a[q * 17 // 10 + 1:33 - q * 17 // 10, z, 24 + q] = PLASTER + i % 3
    return k.add(f"garage{i % 3}", a, {PLASTER: (222, 218, 206), PLASTER + 1: (160, 172, 176), PLASTER + 2: (196, 180, 150), METAL: (232, 232, 226), METAL + 1: (198, 198, 192), WOOD: (74, 70, 68)}, s)
