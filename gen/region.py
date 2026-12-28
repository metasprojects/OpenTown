"""How ordinary buildings look by part of the world: wall colours, how often roofs are pitched, and roof colours.
Used only where the map data says nothing (a tagged material, colour, date or roof shape always wins). Rough on purpose:
one line per region, first match wins. North America keeps the generator's brick, stone and concrete mix (None)."""
from __future__ import annotations

BRICK, AGED, DIRTY, STONE, PLASTER, BLOCKS = range(6)       # build_map.WALLS


def _hex(s):
    return [tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)) for h in s.split()]


# name, (lat0, lat1, lon0, lon1), {game brush: weight}, painted wall colours, their weight,
# pitched up to (height m, footprint m2), roof colours
TABLE = [
    ("japan", (24, 46, 123, 146), {BLOCKS: 2}, "cfcac0 bdb8ac dcdad3 a59f94 b8a58c 8f8a84 d9d2c2", 8, (8.5, 140), "3a3d42 4a4d52 5a4a42"),
    ("britain", (49.9, 61, -11, 2), {BRICK: 2, AGED: 4, DIRTY: 3, STONE: 2}, "e0dbcf d8cdb4", 2, (13, 220), "44474d 53504f 6b4a3e"),
    ("alps", (45.7, 48, 6, 16.5), {STONE: 1}, "5a3f2a 6f4e34 7d5c40 ece7da e3dac4 ded0b0", 9, (16, 420), "4c3a30 55504c 6b4335 5e5a56"),
    ("low countries", (50.6, 58, 2, 13), {BRICK: 3, AGED: 4, DIRTY: 3}, "e6e1d5 d9cfba c9c4b8", 4, (17, 320), "8a4a34 6e4236 4a4b4f"),
    ("france", (42.4, 51, -5, 7.6), {STONE: 1, PLASTER: 1}, "dccfb2 d3c4a4 e2d8c0 c9bb9d d8cbb0 cfc6b4", 9, (27, 520), "5b626b 6a717a 525862 6f675f"),
    ("nordic", (55, 72, 4, 32), {STONE: 1, BRICK: 1}, "8c3a2e c99f55 e4e0d6 7f8a86 b0a184 d8cfa8", 8, (14, 300), "4a4b4f 7a4334 39393c"),
    # white and pastel plaster, some fronts in blue or green tile (seen from the street: a pale blue or green wall)
    ("portugal", (36.8, 42.2, -9.6, -6.2), {STONE: 0.3}, "f3eee2 efe6d2 f5f1ea e8cf9a e6bf8c dfa28c d98f7a a9c3d2 b7cbb6 e9dcc0", 10, (22, 420), "b5603f a8583a c06c48 9e5438"),
    ("mediterranean", (34, 46, -10, 30), {PLASTER: 2, STONE: 1}, "d9a86c d08f70 e6d7b3 ebe6db b8624d e3c98c d8b795 c9d0cf", 9, (22, 420), "a85c3d 995237 b87050 a0644a"),
    ("central europe", (43, 60, 6, 40), {PLASTER: 1, STONE: 1}, "e3d9bd d8c79c e9e4d8 cfc3ae c8b7a0 d9b48f b9bfae", 9, (22, 420), "8d4b38 7a4233 5e4a42 9b5a42"),
    ("north africa, middle east", (12, 37.5, -17, 60), {STONE: 1}, "d9c39a cfb68b e6dac0 c4a57a efe9dc", 9, (0, 0), ""),
    ("united states, canada", (32.5, 84, -170, -50), None, "", 0, (0, 0), ""),
    ("southern united states", (24.5, 32.5, -99, -79.5), None, "", 0, (0, 0), ""),
    ("latin america", (-56, 32.5, -118, -34), {PLASTER: 2, BLOCKS: 1}, "d98f5c c9685a e4c56e 7fa3a0 efe8d8 d6b48a a9b98c b77f9a", 8, (6, 160), "a45a3c 8f5038"),
    ("australia, new zealand", (-48, -10, 110, 180), {BRICK: 2, AGED: 3}, "e2ddcf c9c6bd d4c6a8 a9afae", 6, (9, 420), "6e4337 5a5d60 8a8a86"),
    ("sub-saharan africa", (-35, 15, -18, 52), {PLASTER: 1, BLOCKS: 2}, "d8b98c c99a6b e6dcc6 b9785a cfd0c6", 7, (6, 220), "8a6a55 9a9a96 7a4a3a"),
    ("asia", (-11, 55, 60, 150), {BLOCKS: 3, PLASTER: 1}, "d6d1c4 c4bfb2 e2dccb b9a88f c7b5a5 a9b3b1 d9c4a2", 8, (6, 140), "6b4a40 55565a 8a4c3a"),
]

# the plinth a house stands on where the ground falls away under it (everywhere else: the game's dark rock)
BASE = {"portugal": "mat:masonry:0.78:0.74:0.66", "mediterranean": "mat:masonry:0.72:0.67:0.58", "france": "mat:masonry:0.70:0.66:0.58",
        "north africa, middle east": "mat:masonry:0.74:0.66:0.52", "japan": "mat:masonry:0.56:0.55:0.53"}
# wooden poles with wires along the street: common there, not in the old towns of Europe
POLES = {"japan", "asia", "latin america", "sub-saharan africa", "australia, new zealand"}

# homes of one or two floors where wooden ones are usual: the game's own clapboard walls, brick or painted plaster between
# them, and the shingles on the roof. Only where the map data names no material and no colour.
_US = ({"white": 5, "beige": 4, "gray": 4, "blue": 1.2, "red": 0.8, "brown": 1.2}, {BRICK: 3, AGED: 1}, "d9d0bd c9bfa8 b9b7ae", 2)
HOMES = {
    "united states, canada": (*_US, "4a4b4f 5b5650 6a5a4c 3f4245 716c66"),
    "southern united states": ({"white": 3, "beige": 3, "gray": 2, "blue": 0.6}, {BRICK: 5, AGED: 2}, "e2d7c0 d8c7a6 e8e0d0", 4, "5b5650 6a5a4c 716c66 7a5a48"),
    "australia, new zealand": ({"white": 3, "beige": 2, "gray": 1.5, "blue": 0.6}, {BRICK: 4, AGED: 3}, "e2ddcf d4c6a8", 1, "6e4337 5a5d60 8a8a86"),
    "nordic": ({"red": 5, "white": 3, "beige": 3, "gray": 1.5, "brown": 1}, {BRICK: 1}, "c99f55 e4e0d6", 1.5, "4a4b4f 7a4334 39393c")}


def homes_at(lat, lon):
    """None, or (walls of ordinary houses [(wall key, name of a clapboard wall or rgb, weight)], roof colours)."""
    for name, (a0, a1, b0, b1), *_ in TABLE:
        if a0 <= lat <= a1 and b0 <= lon <= b1:
            if name not in HOMES:
                return None
            wood, game, paint, w, roofs = HOMES[name]
            cols = _hex(paint)
            return [*wood.items(), *game.items(), *((c, w / len(cols)) for c in cols)], _hex(roofs)
    return None


def look_at(lat, lon):
    """None, or dict(name, walls=[(wall key or rgb, weight)], pitched=(height, area), roofs=[rgb])."""
    for name, (a0, a1, b0, b1), game, paint, w, pitched, roofs in TABLE:
        if a0 <= lat <= a1 and b0 <= lon <= b1:
            if game is None:
                return None
            cols = _hex(paint)
            return {"name": name, "base": BASE.get(name), "poles": name in POLES, "drive_left": name in ("japan", "britain") or name.startswith("australia"), "walls": list(game.items()) + [(c, w / len(cols)) for c in cols],
                    "pitched": pitched, "roofs": _hex(roofs)}
    return None
