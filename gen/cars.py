"""Parked cars drawn as one piece each (2026-12-24). A real street has about twelve parked cars per 100 m; a car of the game that
can be driven is a dozen shapes with wheels and a motor, so a map can only afford some. These are one shape in 10 cm voxels:
they stand, dent, burn and fly like anything else, but nobody drives them. The ones near the start stay the game's own."""
import numpy as np

from street import METAL, PLAST

GLASS = 3
BODY, DARK, TYRE, HUB, LAMP, BACK, TRIM, PLATE, SEAT = METAL, METAL + 1, PLAST, METAL + 2, PLAST + 1, PLAST + 2, PLAST + 3, PLAST + 4, PLAST + 5
# what stands at real kerbs, by colour: white, silver, grey and black make up three quarters
COLOURS = [(222, 222, 218), (222, 222, 218), (176, 180, 184), (120, 124, 128), (120, 124, 128), (44, 46, 50), (44, 46, 50), (48, 68, 108), (58, 92, 142), (142, 40, 36),
           (168, 52, 44), (176, 164, 138), (62, 88, 70), (196, 146, 60)]
W = 18


def _line(n, points):
    """Heights along the car: straight lines between (z, height)."""
    z, h = zip(*points)
    return np.round(np.interp(np.arange(n), z, h)).astype(int)


# kind: length, outline of the metal, outline of the cabin (0 = none), belt line, pillars, wheels from the ends, share on the street
KINDS = {
    "saloon": (46, [(0, 9), (11, 10), (32, 9), (44, 8), (45, 7)], [(6, 0), (7, 11), (13, 14), (26, 14), (34, 10), (35, 0)], (18, 27), (8, 9), 4),
    "hatch": (40, [(0, 8), (3, 9), (28, 9), (38, 8), (39, 7)], [(0, 0), (1, 11), (4, 14), (21, 14), (29, 10), (30, 0)], (13, 22), (7, 8), 5),
    "estate": (47, [(0, 8), (3, 9), (33, 9), (45, 8), (47, 7)], [(0, 0), (1, 12), (3, 14), (27, 14), (35, 10), (36, 0)], (9, 18, 27), (8, 9), 2),
    "suv": (47, [(0, 10), (3, 11), (34, 11), (45, 10), (47, 9)], [(0, 0), (1, 15), (3, 17), (28, 17), (35, 12), (36, 0)], (10, 19, 28), (8, 9), 4),
    "van": (52, [(0, 10), (45, 10), (50, 9), (51, 8)], [(0, 21), (39, 21), (48, 11), (49, 0)], (31, 39), (9, 8), 2),
    "pickup": (54, [(0, 10), (42, 10), (52, 9), (53, 9)], [(20, 0), (21, 16), (22, 17), (34, 17), (41, 11), (42, 0)], (29, 35), (9, 9), 2),
}


def car(k, kind, colour):
    """Its nose points to the front (+z)."""
    L, low, top, posts, (r, f), _ = KINDS[kind]
    L += L % 2
    a = np.zeros((W, L, 24), np.uint8)
    lo, hi = _line(L, low), _line(L, top)
    hi[np.arange(L) < top[0][0]] = 0
    hi[np.arange(L) > top[-1][0]] = 0
    belt = int(lo[L // 2])
    for z in range(L):
        a[:, z, 2:lo[z]] = BODY
        if hi[z] > lo[z]:
            a[1:-1, z, lo[z]:hi[z]] = GLASS                 # the cabin, a little narrower than the body
            a[1:-1, z, hi[z] - 1] = BODY
    glass = np.zeros_like(a, bool)
    for z in range(1, L - 1):                                # windscreen and rear window run up to the roof, pillars beside them
        if hi[z] > lo[z] and min(hi[z - 1], hi[z], hi[z + 1]) < hi.max():
            a[1:-1, z, lo[z]:hi[z]] = BODY
            glass[2:-2, z, lo[z]:hi[z]] = True
    for z in posts:
        a[[1, W - 2], z, lo[z]:max(lo[z], hi[z])] = BODY
    if kind == "van":                                        # no windows behind the driver
        a[1:-1, :posts[0], belt:21][a[1:-1, :posts[0], belt:21] == GLASS] = BODY
        a[[0, W - 1], 1:posts[0], belt:19] = BODY
    if kind == "pickup":
        a[2:-2, 1:20, 6:] = 0
        a[1:-1, 20, 4:16] = BODY
        glass[3:-3, 20, 11:15] = True
    full = np.pad(a > 0, 1)
    core = full[1:-1, 1:-1, 1:-1].copy()
    for ax in range(3):
        for d in (-1, 1):
            core &= np.roll(full, d, ax)[1:-1, 1:-1, 1:-1]
    a[glass] = GLASS
    a[core] = 0                                              # hollow
    if kind == "van":
        a[W // 2 - 1:W // 2 + 1, 0, 3:20] = DARK
    s0 = posts[-1] - 3
    for x0 in (3, 10):
        a[x0:x0 + 5, s0 - 4:s0 + 1, 3:7] = SEAT
        a[x0:x0 + 5, s0 - 5:s0 - 3, 3:12] = SEAT
    if kind in ("saloon", "hatch", "estate", "suv"):
        a[3:-3, posts[0] - 6 if posts[0] > 9 else 4:posts[0] - 1, 3:7] = SEAT
    dash = min(L - 6, int(max(z for z in range(L) if hi[z] > lo[z])))
    a[1:-1, dash - 2:dash, 4:belt - 1] = TRIM
    # doors, sills, bumpers
    for z in posts:
        a[[0, W - 1], z, 4:lo[z] - 1] = DARK
    a[[0, W - 1], :, 2:3] = TRIM
    a[:, 0:1, 2:4], a[:, L - 1:, 2:4] = TRIM, TRIM
    # lamps, grille, plates
    h0 = 5 if belt < 10 else 6
    for x in (slice(1, 4), slice(W - 4, W - 1)):
        a[x, L - 1, h0:h0 + 2] = LAMP
        a[x, L - 2, h0:h0 + 2] = LAMP
        a[x, 0, int(lo[1]) - 4:int(lo[1]) - 2] = BACK
    a[5:-5, L - 1, h0 - 1:h0 + 1] = TRIM                      # grille
    a[6:-6, 0, 4:6] = PLATE
    a[6:-6, L - 1, 3:4] = PLATE
    # wheels: a round arch, a tyre with a hub
    for c in (r, L - 1 - f):
        for z in range(max(0, c - 5), min(L, c + 6)):
            for h in range(0, 9):
                d = np.hypot(z - c, h - 3)
                for xs in (slice(0, 3), slice(W - 3, W)):
                    if d <= 3.4:
                        a[xs, z, h] = HUB if d <= 1.3 else TYRE
                    elif d <= 4.4 and h > 0:
                        a[xs, z, h] = 0
        a[3:-3, c, 3] = TRIM                                 # the axle, so nothing hangs loose
    pal = {BODY: colour, DARK: tuple(int(v * 0.45) for v in colour), TYRE: (34, 34, 36), HUB: (150, 152, 156), LAMP: (238, 234, 214), BACK: (170, 34, 30),
           TRIM: (44, 45, 48), PLATE: (224, 222, 206), SEAT: (62, 58, 56), GLASS: (52, 62, 70)}
    a = a[:, :, :int(np.argwhere(a.any((0, 1))).max()) + 1]
    used = set(np.unique(a).tolist())
    return k.add(f"car_{kind}_{'%02x%02x%02x' % colour}", a.repeat(2, 0).repeat(2, 1).repeat(2, 2), {q: v for q, v in sorted(pal.items()) if q in used})


def pick(rnd):
    return rnd.choices(list(KINDS), [v[5] for v in KINDS.values()])[0], rnd.choice(COLOURS)
