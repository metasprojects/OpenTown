"""The skyline around the map (2026-12-24): real hills and mountains from the free worldwide height tiles, up to 70 km away.
Two rings of coarse panels far behind the border, painted with what one would see from the middle of the map: the near ring shows
the land up to 4 km away (with a town's roofs where the map lies in a town), the far ring everything behind it. A few dozen shapes,
no files over 100 kB, nothing one can reach.

    python gen/horizon.py <data dir>      fetches the heights around that place (about 2 MB, once), writes horizon.npz"""
from __future__ import annotations

import io
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import product  # noqa: E402

ZOOM = ((12, 4500.0), (10, 25000.0), (8, 70000.0))            # tile zoom, used up to this distance (m)
EARTH = 7.3e6                                                  # radius with the usual bending of light
N = 24                                                         # panels in a ring
FIRST, COLOURS = 41, 120                                       # palette slots 41-160: no glass, no leaves


def _tile(lat, lon, z):
    r = math.radians(max(-85.0, min(85.0, lat)))
    return (lon + 180.0) / 360.0 * 2 ** z, (1.0 - math.log(math.tan(r) + 1.0 / math.cos(r)) / math.pi) / 2.0 * 2 ** z


def fetch(d, lat, lon, say=print):
    """horizon.npz in the data folder d. Never stops a map: no tiles, no skyline."""
    import requests
    from PIL import Image
    d = Path(d)
    if (d / "horizon.npz").exists():
        return True
    out = {}
    try:
        for z, far in ZOOM:
            a, b = far / 110540.0, far / (111320.0 * max(0.1, math.cos(math.radians(lat))))
            (x0, y0), (x1, y1) = _tile(lat + a, lon - b, z), _tile(lat - a, lon + b, z)
            x0, y0, x1, y1 = math.floor(x0), max(0, math.floor(y0)), math.floor(x1), min(2 ** z - 1, math.floor(y1))
            if (x1 - x0 + 1) * (y1 - y0 + 1) > 60:
                raise RuntimeError("too close to a pole")
            m = np.zeros(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256), np.float32)
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x % 2 ** z}/{y}.png"
                    for turn in range(3):
                        try:
                            r = requests.get(url, headers=product.UA, timeout=40)
                            r.raise_for_status()
                            break
                        except requests.RequestException:
                            if turn == 2:
                                raise
                            time.sleep(3 * (turn + 1))
                    q = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"), dtype=np.float32)
                    m[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = q[:, :, 0] * 256 + q[:, :, 1] + q[:, :, 2] / 256 - 32768
            out[f"z{z}"], out[f"o{z}"] = m, np.array([x0, y0])
    except Exception as e:  # noqa: BLE001
        say(f"no skyline: {e.__class__.__name__}: {e}")
        return False
    np.savez_compressed(d / "horizon.npz", at=np.array([lat, lon]), **out)
    return True


class Land:
    def __init__(self, f):
        q = np.load(f)
        self.lat, self.lon = q["at"]
        self.m = {z: (q[f"z{z}"], q[f"o{z}"]) for z, _far in ZOOM}

    def at(self, x, zz, dist):
        """Heights (m over the sea) at x east, zz south of the middle."""
        from scipy.ndimage import map_coordinates
        lat = self.lat - zz / 110540.0
        lon = self.lon + x / (111320.0 * math.cos(math.radians(self.lat)))
        r = np.radians(np.clip(lat, -85, 85))
        u, v = (lon + 180.0) / 360.0, (1.0 - np.log(np.tan(r) + 1.0 / np.cos(r)) / math.pi) / 2.0
        out, near = np.zeros(x.shape, np.float32), 0.0
        for z, far in ZOOM:
            sel = (dist >= near) & (dist < far) if z != ZOOM[-1][0] else dist >= near
            m, o = self.m[z]
            if sel.any():
                out[sel] = map_coordinates(m, [(v[sel] * 2 ** z - o[1]) * 256 - 0.5, (u[sel] * 2 ** z - o[0]) * 256 - 0.5], order=1, mode="nearest")
            near = far
        return out


def _noise(a, b, seed):
    """0 to 1, the same for the same cell."""
    h = (np.floor(a).astype(np.int64) * 73856093) ^ (np.floor(b).astype(np.int64) * 19349663) ^ (seed * 83492791)
    h = (h * 2654435761) & 0xffffffff
    return ((h ^ (h >> 15)) & 0xffff) / 65535.0


def _soft(a, b, seed):
    """The same without hard edges."""
    fa, fb = np.floor(a), np.floor(b)
    u, v = a - fa, b - fb
    u, v = u * u * (3 - 2 * u), v * v * (3 - 2 * v)
    n = [_noise(fa + i, fb + j, seed) for i, j in ((0, 0), (1, 0), (0, 1), (1, 1))]
    return (n[0] * (1 - u) + n[1] * u) * (1 - v) + (n[2] * (1 - u) + n[3] * u) * v


def _paint(e, x, z, dist, steep, light, lat, season, haze, town, wet, built, roof, seed):
    """Colour of the land one sees: water, meadow, wood, rock, snow; roofs and walls in a town."""
    tree = float(np.interp(abs(lat), [0, 30, 47, 60, 70], [3900, 3800, 1900, 900, 300]))        # no trees above this height
    snow = tree + 900 - (1500 if season == "winter" else 0)
    big = np.maximum(1.0, dist / 4000.0)                                                       # patches grow with the distance: no glitter
    wob = _soft(x / 110 / big, z / 110 / big, seed) * 0.55 + _soft(x / 400 / big, z / 400 / big, seed + 1) * 0.45
    along = (x + z) / 90 / big
    layer = _soft(e / 16 / big + 2.5 * wob, along * 0.25, seed + 2) * 0.6 + _soft(along, e / 90 / big, seed + 3) * 0.4     # beds of rock, gullies across them
    c = np.empty(e.shape + (3,), np.float32)
    wood, meadow = ((70, 84, 52), (112, 122, 74)) if season != "autumn" else ((116, 88, 48), (124, 120, 72))
    if season == "winter":
        meadow = (206, 210, 214)
    c[:] = np.where((wob < 0.62)[..., None], wood, meadow)
    c[(e > tree - 250 + 400 * wob)] = (122, 118, 92)
    rock = (steep > 0.95 + 0.7 * wob) | (e > tree + 250 + 300 * wob)
    c[rock] = (np.array([132, 127, 119]) * (0.62 + 0.72 * layer)[..., None])[rock]
    ledge = rock & (layer > 0.62) & (e < tree)                                                # woods hold on to the ledges
    c[ledge] = np.array(wood) * 0.95
    c[~rock] *= (0.86 + 0.28 * _soft(x / 45 / big, z / 45 / big, seed + 4))[..., None][~rock]
    c[(e > snow + 500 * wob) & (steep < 1.3)] = (226, 230, 236)
    if town:
        c[built] = np.where((roof)[..., None], town[0], town[1])[built]
        c[built] *= (0.8 + 0.4 * _noise(x / 17, z / 17, seed + 5))[..., None][built]
    c *= light[..., None]
    c[wet] = (74, 92, 104)
    k = (1 - np.exp(-dist / haze))[..., None]
    return c * (1 - k) + np.array([176, 190, 206]) * k


def _ring(land, R, vox, d0, d1, low, eye, sun, seed, power=5.0, **look):
    """[(panel number, array [x, up] of RGB, mask)] of one ring. The panels are flat and the game lights each one by the way it faces:
    power is how much stronger the sun is than the sky (5 on a clear day, measured), and every panel is painted so much darker
    or lighter that they come out alike and no seams show."""
    even_to = 1.0 + 0.3 * power
    sn = math.hypot(sun[0], sun[2]) or 1.0
    w = 2 * R * math.tan(math.pi / N)
    nx = int(math.ceil(w / vox / 2)) * 2 + 2                                    # a little wider than the gap: no slits
    if nx > 254:
        raise ValueError("panel too wide")
    D = np.geomspace(d0, d1, 640)
    out = []
    for j in range(N):
        off = (np.arange(nx) - nx / 2 + 0.5) * vox
        az = 2 * math.pi * (j + 0.5) / N + np.arctan(off / R)
        X, Z = np.sin(az)[:, None] * D, -np.cos(az)[:, None] * D
        dd = np.broadcast_to(D, X.shape)
        e = land.at(X, Z, dd)
        ex, ez = land.at(X + 60, Z, dd), land.at(X, Z + 60, dd)
        sx, sz = (ex - e) / 60, (ez - e) / 60
        steep = np.hypot(sx, sz)
        light = np.clip(0.86 + 0.55 * (-(sx * sun[0] + sz * sun[2]) / sn) / np.sqrt(1 + steep ** 2), 0.55, 1.2)
        built, h, wet = np.zeros(e.shape, bool), e.copy(), e < 0.4
        if look.get("water") is not None and d0 < 4000:                          # the mapped water knows better than the heights
            import shapely
            wet |= shapely.contains_xy(look["water"], X.ravel(), Z.ravel()).reshape(X.shape) & (steep < 0.5)
            # the outline ends with the data: open water there goes on until the land rises
            out_ = np.logical_and.reduce([shapely.contains_xy(look["water"], np.sin(az + q / d0) * (d0 - 25), -np.cos(az + q / d0) * (d0 - 25)) for q in (-45, 0, 45)])   # no rivers
            level = np.median(e[out_, 0]) if out_.any() else 0.0
            wet |= np.logical_and.accumulate((e < level + 3.0) & (steep < 0.06), axis=1) & out_[:, None]
        wet[:, 0] = out_ if look.get("water") is not None and d0 < 4000 else wet[:, 0]                  # what lies in front of it all: no river stands up as a column
        if look.get("town"):                                                    # the town goes on: blocks as high as those on the map
            p = look["dense"] * np.exp(-dd / 2600)
            q = _noise(X / 15, Z / 15, seed + 2)
            built = (q < p) & ~wet & (steep < 0.45) & (dd > max(480.0, 1.5 * d0))           # nearer ones would stand there as white columns
            tall = np.quantile(look["tall"], np.clip(_noise(X / 15, Z / 15, seed + 3), 0, 1).ravel()).reshape(e.shape)
            tall = np.minimum(tall, 9.0) + np.maximum(0.0, tall - 9.0) * np.exp(-dd / 700)          # towers stand in the middle of a town, not all over it
            h = np.where(built, e + tall, e)
        t = (h - dd ** 2 / (2 * EARTH) - eye) / dd
        top = np.maximum.accumulate(t, axis=1)
        far = R / np.cos(np.arctan(off / R))
        nz = int(np.ceil(max(vox, (top[:, -1] * far).max() - low) / vox)) + 1
        nz += nz % 2
        if nz > 254:                                                            # a valley with walls: coarser panels, not cut ones
            return _ring(land, R, math.ceil(vox * nz / 250 * 2) / 2, d0, d1, low, eye, sun, seed, power, **look)
        rgb, on = np.zeros((nx, nz, 3), np.float32), np.zeros((nx, nz), bool)
        rows = low + (np.arange(nz) + 0.5) * vox
        for i in range(nx):
            k = np.searchsorted(top[i], rows / far[i])
            on[i] = k < len(D)
            k = np.minimum(k, len(D) - 1)
            r_ = (h[i, k] - e[i, k] > 0) & (rows / far[i] * D[k] > h[i, k] - eye - 2.0)
            roof_ = r_ if built[i].any() else np.zeros(nz, bool)
            rgb[i] = _paint(e[i, k], X[i, k], Z[i, k], D[k], steep[i, k], light[i, k], land.lat, look["season"], look["haze"], look.get("town"),
                            wet[i, k], built[i, k], roof_, seed)
        a = 2 * math.pi * (j + 0.5) / N
        rgb = np.clip(rgb, 0, 255) * (even_to / (1.0 + power * max(0.0, -math.sin(a) * sun[0] + math.cos(a) * sun[2]))) ** (1 / 2.2)
        out.append((j, rgb, on))
    return out, nx, vox


def build(area, d, half, R_, blds_h, share, water, season, sun, out_vox, stats, seed=7, far_at=1400.0, power=5.0):
    """XML lines of the skyline. R_: where the coarse neighbourhood ends (m); blds_h: heights of the houses on the map; share: how
    much of the map houses cover (0 to 1); sun: where it stands (east, up, south); power: see _ring."""
    from PIL import Image
    import voxio
    f = Path(d) / "horizon.npz"
    if not f.exists():
        return []
    land = Land(f)
    here = float(area.elev(np.zeros((1, 1)), np.zeros((1, 1)))[0, 0])
    eye = here + 14.0
    y_eye = float(np.asarray(area.world_y(np.zeros((1, 1)), np.zeros((1, 1)), road=True)).ravel()[0]) + 14.0       # the map's hills are flatter than the real ones
    town = ((150, 112, 92), (190, 182, 170)) if share > 0.10 and len(blds_h) > 25 else None
    near_at = math.ceil(R_ * 1.5 / 10) * 10
    xml, lows = [], {}
    for tag, R, d0, d1, low, haze in (("n", near_at, R_ + 5, 4000.0, -0.28, 14000.0), ("f", max(far_at, near_at * 1.6), 4000.0, 69000.0, -0.03, 42000.0)):
        vox = math.ceil(R * 2 * math.tan(math.pi / N) / 90 / 0.5) * 0.5          # about 90 voxels a panel, a sixth of a degree each
        low_m = round(low * R, 1)
        ring, nx, vox = _ring(land, R, vox, d0, d1, low_m, eye, sun, seed, power, season=season, haze=haze, town=town if tag == "n" else None, water=water,
                         dense=min(0.6, share * 1.4), tall=np.asarray(blds_h or [8.0], float))
        for j, rgb, on in ring:
            if not on.any():
                continue
            q = Image.fromarray(np.clip(rgb[on], 0, 255).astype(np.uint8)[None]).quantize(COLOURS, dither=Image.Dither.NONE)
            p_ = q.getpalette()[:COLOURS * 3]
            pal = {FIRST + i: tuple(p_[i * 3:i * 3 + 3]) for i in range(len(p_) // 3)}
            col = np.zeros(on.shape, np.uint8)
            col[on] = np.asarray(q)[0] + FIRST
            arr = np.repeat(col[:, None, :], 2, axis=1)
            name = f"hz_{tag}{j}.vox"
            voxio.write_vox_array(Path(out_vox) / name, arr, pal)
            a = 2 * math.pi * (j + 0.5) / N
            xml.append(f'<vox tags="unbreakable" pos="{math.sin(a) * R:.1f} {y_eye + low_m:.1f} {-math.cos(a) * R:.1f}" rot="0 {-math.degrees(a):.2f} 0" '
                       f'file="MOD/vox/{name}" scale="{vox / 0.1:g}"/>')
            stats["shapes"] = stats.get("shapes", 0) + 1
            stats["voxels"] = stats.get("voxels", 0) + int(np.count_nonzero(arr))
            lows[tag] = max(lows.get(tag, 0), round(math.degrees(math.atan2(low_m + on.any(0).nonzero()[0].max() * vox, R)), 1))
    stats["skyline_deg"] = lows
    return xml


if __name__ == "__main__":
    d_ = Path(sys.argv[1])
    g_ = json.loads((d_ / "grids.json").read_text())
    ok = fetch(d_, g_["lat"], g_["lon"])
    print("skyline", (d_ / "horizon.npz").stat().st_size // 1024 if ok else 0, "kB")
