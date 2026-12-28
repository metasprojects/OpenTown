"""A surface pattern for everything (2026-12-24): the game can lay a fine grain over a shape, `texture="number strength"`. It costs
no voxels and no load. What a shape is made of decides which one: the numbers are the ones that well known maps and the game's own
parts use most for that material. Pictures and letters stay as they are."""
import re
from pathlib import Path

import numpy as np

# palette rows of the game (first index of each material) and what lies on them
ROWS = ((1, None), (9, "14 0.8"), (25, "14 0.5"), (41, "14 1.0"), (57, "2 0.7"), (73, "5 0.4"), (89, "13 0.45"), (105, "13 0.35"), (121, "7 0.6"),
        (137, "7 0.6"), (153, "17 0.5"), (169, "7 0.6"), (177, "9 0.8"), (185, None))
BOX = {"rock": "14 1.0", "dirt": "14 0.5", "masonry": "13 0.45", "concrete": "5 0.4", "wood": "2 0.7", "metal": "7 0.6", "hardmasonry": "9 0.8", "hardmetal": "7 0.6"}
SKIP = re.compile(r"^(stf_|sign|lamp_|tv_|mp_camera|scr_)")
_ATTR = re.compile(r'(\w+)="([^"]*)"')


def rows(p):
    """The pattern for the material most of the model is made of."""
    b = p.read_bytes()
    n, i = np.zeros(256, np.int64), 0
    while True:
        i = b.find(b"XYZI", i)
        if i < 0:
            break
        m = int.from_bytes(b[i + 12:i + 16], "little")
        if 0 < m * 4 <= len(b) - i - 16:
            n += np.bincount(np.frombuffer(b, np.uint8, m * 4, i + 16)[3::4], minlength=256)
        i += 4
    if not n.any():
        return None
    share = [(int(n[a:z].sum()), t) for (a, t), z in zip(ROWS, [r[0] for r in ROWS[1:]] + [256])]
    return max(share, key=lambda q: q[0])[1]


def house(tag):
    """What the outside of a house is clad with, from the brushes of its script."""
    m = re.search(r"brush/outerwall/([a-z_]+)", tag)
    w = m[1] if m else ""
    return "2 0.6" if "wood" in w or "plank" in w else "9 0.7" if "stone" in w else "5 0.4" if "concrete" in w else "7 0.5" if "metal" in w else "13 0.4"


def apply(out, xml):
    """The map's text with a pattern on every shape that has none."""
    seen, n = {}, [0, 0]

    def one(m):
        tag, a = m[0], dict(_ATTR.findall(m[0]))
        n[1] += 1
        if "texture" in a:
            n[0] += 1
            return tag
        if m[1] == "voxbox":
            t = BOX.get(a.get("material", ""))
        elif m[1] == "voxscript":
            t = house(tag)
        else:
            f = a.get("file", "")
            if f not in seen:                              # the game's own parts bring theirs
                p, short = Path(out) / f[4:], f.split("/")[-1]
                seen[f] = None if not f.startswith("MOD/") or SKIP.match(short) or not p.exists() else "5 0.4" if short[:2] in ("g_", "s_") else rows(p)
            t = seen[f]
        if not t:
            return tag
        n[0] += 1
        return tag.replace(f"<{m[1]} ", f'<{m[1]} texture="{t}" ', 1)
    return re.sub(r"<(vox|voxbox|voxscript)\b[^>]*>", one, xml), {"shapes with a pattern": n[0], "of": n[1]}
