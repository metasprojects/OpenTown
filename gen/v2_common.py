"""Shared v2 helpers: projection, OSM parsing, terrain sampling."""
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.ops import unary_union

VOX = 0.1
BASE_ELEV = 4.0          # world y = elevation - BASE_ELEV (the waterfront promenade sits near y 0)


def blur(a, sigma):
    """Separable Gaussian blur of a float array (edges padded by reflection)."""
    r = int(3 * sigma + 0.5)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    p = np.pad(a, r, mode="reflect")
    p = np.apply_along_axis(lambda m: np.convolve(m, k, mode="valid"), 1, p)
    p = np.apply_along_axis(lambda m: np.convolve(m, k, mode="valid"), 0, p)
    return p.astype(np.float32)


def street_grade(scale=1.0, hills="gentle"):
    """How steep "gentle" streets may get. Ground tiles lie on the slope now (no 10 cm stairs), so hills can look like
    hills again: 8% at 1:1, a little less in minis. It was 5% and 2.5% while every hill was a staircase. "steep" (a town
    that is known for its hill): twice that."""
    return (0.16 if hills == "steep" else 0.08) / max(1.0, float(scale)) ** 0.25


RICH = {"light": 0.4, "normal": 1.0, "rich": 1.9}


def richness(cfg):
    """How full the streets are: "light", "normal" or "rich". Chosen in the tool; a map for small PCs is light unless it says otherwise."""
    r = (cfg.get("opts") or {}).get("richness")
    return r if r in RICH else "light" if cfg.get("target") == "lite" else "normal"


def many(cfg, light, normal, rich=None):
    """A cap on how many of something there are, at the richness of this map."""
    return {"light": light, "normal": normal, "rich": rich if rich is not None else int(normal * RICH["rich"])}[richness(cfg)]


class Area:
    """Projection + terrain. half is in GAME metres; scale s maps real metres to game metres (1/s), vexag lifts heights."""

    def __init__(self, data_dir, half, center=None, scale=1, vexag=1.0):
        self.d = Path(data_dir)
        self.scale = float(scale)
        self.vexag = float(vexag)
        g = json.loads((self.d / "grids.json").read_text())
        self.g = g
        self.lat0, self.lon0 = (center or (g["lat"], g["lon"]))
        self.half = half
        self.kx = 111320 * math.cos(math.radians(self.lat0))
        self.kz = 110540.0
        # DEM on a lat/lon grid covering (s, w, n, e); keep two smoothings: natural ground and road profile
        dem = Image.open(self.d / "dem.tif")
        self.dem_w, self.dem_h = dem.size
        # where the heights really lie. USGS answered a request that was not square in degrees with a TALLER box, and the
        # box asked for was used: every US map had its terrain squashed 1.48x north to south (found 2026-12-23).
        self.dg = {k: g[k] for k in "swne"}
        px_, tie = dem.tag_v2.get(33550), dem.tag_v2.get(33922)
        if px_ and tie:
            w_, n_ = tie[3] + (0.5 - tie[0]) * px_[0], tie[4] - (0.5 - tie[1]) * px_[1]          # centre of the first pixel
            self.dg = {"w": w_, "n": n_, "e": w_ + (self.dem_w - 1) * px_[0], "s": n_ - (self.dem_h - 1) * px_[1]}
        a = np.array(dem, dtype=np.float32)
        a[a < -50] = 0.0
        self._smooth(a)
        # world y 0 = the low ground of the MAP (sea level at a waterfront, the valley floor inland)
        xs = np.linspace(-half, half, 200)
        self.base = float(np.percentile(self.elev(*np.meshgrid(xs, xs)), 2))

    def _smooth(self, a):
        """Natural ground (about 1.5 m of smoothing) and the street profile (12 m, more in minis), in real metres so any
        country's height data works. Land is smoothed over land only: averaging across a seawall used to turn every
        waterfront into a steep beach sliding into the bay."""
        from scipy.ndimage import gaussian_filter
        g = self.dg
        pxm = max(0.1, (g["n"] - g["s"]) * self.kz / self.dem_h)
        pxx = max(0.1, (g["e"] - g["w"]) * self.kx / self.dem_w)       # pixels are not square metres
        wet = Image.new("1", (self.dem_w, self.dem_h), 0)
        f_ = self.d / "water.json"
        if f_.exists():
            dr = ImageDraw.Draw(wet)
            px = lambda q: ((q[0] - g["w"]) / (g["e"] - g["w"]) * (self.dem_w - 1),  # noqa: E731
                            (g["n"] - q[1]) / (g["n"] - g["s"]) * (self.dem_h - 1))
            for ft in self.water_features():
                gj = ft.get("g") or {}
                polys = gj.get("coordinates") or [] if gj.get("type") == "MultiPolygon" else [gj.get("coordinates") or []]
                if gj.get("type") not in ("Polygon", "MultiPolygon"):
                    continue
                for rings in polys:
                    for k, r in enumerate(rings):
                        if len(r) >= 3:
                            dr.polygon([px(q) for q in r], fill=int(k == 0))
        wet = np.array(wet, dtype=bool)
        land = (~wet).astype(np.float32)

        if wet.any() and (~wet).any():
            # height data has no piers and quays (bare earth): land there sagged into the bay. Dry land stands 1.2 m clear.
            # Measured from the NEAREST water (a stream falls, a lake lies above the sea), easing off over 120 m.
            from scipy.ndimage import distance_transform_edt, median_filter
            k = max(1, int(round(2.0 / pxm)))              # on a 2 m grid: cheap, and a level needs no more
            ws = wet[::k, ::k]
            if ws.any():
                lev = median_filter(np.where(ws, a[::k, ::k], np.nan_to_num(a[::k, ::k])), size=3)
                dist, (nj, ni) = distance_transform_edt(~ws, return_indices=True)
                floor_ = lev[nj, ni] + 1.2 - 0.02 * dist * k * pxm
                floor_ = np.where(dist * k * pxm <= 120.0, floor_, -1e6).astype(np.float32)
                jj = np.minimum(np.arange(a.shape[0]) // k, ws.shape[0] - 1)
                ii = np.minimum(np.arange(a.shape[1]) // k, ws.shape[1] - 1)
                a = np.where(wet, a, np.maximum(a, floor_[np.ix_(jj, ii)])).astype(np.float32)

            # a quay pier is one flat slab: the height data has it half sunk (its edge pixels are water)
            for poly in self._piers():
                im = Image.new("1", (self.dem_w, self.dem_h), 0)
                ImageDraw.Draw(im).polygon([px(q) for q in poly], fill=1)
                on = np.array(im, dtype=bool) & ~wet
                if on.sum() * pxm * pxx > 60.0:
                    a[on] = float(np.percentile(a[on], 75))

        def sm(sigma_m):
            s = (max(0.8, sigma_m / pxm), max(0.8, sigma_m / pxx))
            plain = gaussian_filter(a, s, mode="reflect", truncate=3.0)
            if not wet.any():
                return plain
            den = gaussian_filter(land, s, mode="reflect", truncate=3.0)
            return np.where(den > 0.01, gaussian_filter(a * land, s, mode="reflect", truncate=3.0) / np.maximum(den, 0.01), plain)
        nat = sm(1.5 * max(1.0, self.scale))                # the same smoothness under your feet in a miniature (no lawn steps)
        self.dem_nat = np.where(wet, gaussian_filter(a, max(0.8, 1.5 / pxm)), nat).astype(np.float32)   # water keeps its own level
        self.dem_road = sm(12.0 * max(1.0, self.scale) ** 0.75).astype(np.float32)

    def _piers(self):
        """Outlines (lon, lat) of the piers mapped as areas."""
        f_ = self.d / "osm.json"
        if not f_.exists():
            return []
        els = json.loads(f_.read_text(encoding="utf-8"))
        els = els.get("elements", []) if isinstance(els, dict) else els
        out = []
        for e in els:
            if (e.get("tags") or {}).get("man_made") == "pier" and e.get("type") == "way" and e.get("geometry"):
                q = [(p["lon"], p["lat"]) for p in e["geometry"]]
                if len(q) > 3 and q[0] == q[-1]:
                    out.append(q)
        return out

    def water_features(self):
        """water.json cut to the map: Overture hands over whole seas (445,000 points for a district in Tokyo that is not
        even near the coast; that build took 270 s instead of 25)."""
        if getattr(self, "_water", None) is None:
            import shapely
            from shapely.geometry import mapping, shape
            f_, g, self._water = self.d / "water.json", self.g, []
            m_ = 0.0006                                    # some 60 m around the data box
            for ft in (json.loads(f_.read_text(encoding="utf-8")) if f_.exists() else []):
                if len(str(ft.get("g"))) > 20_000:
                    s = shape(ft["g"])
                    s = shapely.make_valid(shapely.clip_by_rect(s, g["w"] - m_, g["s"] - m_, g["e"] + m_, g["n"] + m_))
                    for q in getattr(s, "geoms", [s]):
                        if not q.is_empty and q.geom_type in ("Polygon", "MultiPolygon", "LineString"):
                            self._water.append(dict(ft, g=mapping(q)))
                else:
                    self._water.append(ft)
        return self._water

    # lon/lat -> local GAME metres (x east, z south)
    def P(self, lon, lat):
        return ((lon - self.lon0) * self.kx / self.scale, -(lat - self.lat0) * self.kz / self.scale)

    def lonlat(self, x, z):
        return (self.lon0 + x * self.scale / self.kx, self.lat0 - z * self.scale / self.kz)

    def m(self, metres):
        """A real length in game metres."""
        return metres / self.scale

    def _dem_px(self, x, z):
        lon, lat = self.lonlat(x, z)
        g = self.dg
        u = (lon - g["w"]) / (g["e"] - g["w"]) * (self.dem_w - 1)
        v = (g["n"] - lat) / (g["n"] - g["s"]) * (self.dem_h - 1)
        return u, v

    def elev(self, x, z, road=False):
        """Bilinear elevation (m) at local points (arrays ok)."""
        u, v = self._dem_px(np.asarray(x, dtype=np.float64), np.asarray(z, dtype=np.float64))
        a = self.dem_road if road else self.dem_nat
        u = np.clip(u, 0, self.dem_w - 1.001)
        v = np.clip(v, 0, self.dem_h - 1.001)
        i0, j0 = np.floor(u).astype(int), np.floor(v).astype(int)
        fu, fv = u - i0, v - j0
        return (a[j0, i0] * (1 - fu) * (1 - fv) + a[j0, i0 + 1] * fu * (1 - fv) + a[j0 + 1, i0] * (1 - fu) * fv
                + a[j0 + 1, i0 + 1] * fu * fv)

    flat = False

    def world_y(self, x, z, road=True):
        if self.flat:
            return np.zeros(np.shape(x), dtype=np.float32)
        return (self.elev(x, z, road) - self.base) * self.vexag / self.scale

    def apply_hills(self, mode, target=0.05, lines=None):
        """'real': true slopes. 'gentle': squash the relief until the steep streets (95th percentile of the street
        grade) are about `target`, so cars drive up them. 'flat': level map.
        Only the terrain changes; buildings keep their real heights. Returns the factor applied."""
        if mode == "flat":
            self.flat = True
            return 0.0
        if mode not in ("gentle", "steep") or self.flat:
            return 1.0
        grades = []
        for ln in (lines or []):                          # grade along the streets, every 2 m
            k = int(ln.length // 2)
            if k < 2:
                continue
            pts = [ln.interpolate(i * 2.0) for i in range(k + 1)]
            y = self.world_y(np.array([p.x for p in pts]), np.array([p.y for p in pts]), road=True)
            grades.append(np.abs(np.diff(y)) / 2.0)
        if grades:
            g = float(np.percentile(np.concatenate(grades), 95))
        else:
            xs = np.linspace(-self.half, self.half, 161)
            X, Z = np.meshgrid(xs, xs)
            y = self.world_y(X, Z, road=True)
            gz, gx = np.gradient(y, xs[1] - xs[0])
            g = float(np.percentile(np.hypot(gx, gz), 95))
        f = min(1.0, target / g) if g > 1e-6 else 1.0
        self.vexag *= f
        return f

    def water_y(self, poly):
        """Game y of a water body's surface: the DEM inside it (lakes sit above sea level)."""
        if self.flat:
            return -0.6
        from shapely import vectorized
        x0, z0, x1, z1 = poly.bounds
        X, Z = np.meshgrid(np.linspace(x0, x1, 24), np.linspace(z0, z1, 24))
        inside = vectorized.contains(poly, X, Z)
        if inside.any():                                  # low end of the DEM inside the water (shores blur upwards)
            vals = self.elev(X[inside], Z[inside], road=False)
            e = float(np.percentile(vals, 10))
        else:
            e = self.base
        return (e - self.base) * self.vexag / self.scale


def aoi_of(area, cfg):
    """The map's outline in game metres: the drawn shape (cfg["aoi_lonlat"]) or the square of half-size area.half."""
    from shapely.geometry import box
    sq = box(-area.half, -area.half, area.half, area.half)
    pts = cfg.get("aoi_lonlat") or []
    if len(pts) >= 3:
        poly = Polygon([area.P(float(lon), float(lat)) for lon, lat in pts]).buffer(0)
        poly = poly.intersection(sq)
        if not poly.is_empty and poly.area > 100:
            return max(poly.geoms, key=lambda g: g.area) if hasattr(poly, "geoms") else poly
    return sq


def osm_elements(area):
    return json.loads((area.d / "osm.json").read_text(encoding="utf-8"))["elements"]


def way_geom(area, el, closed_as_polygon=True):
    pts = [area.P(p["lon"], p["lat"]) for p in el.get("geometry", []) if p]
    if len(pts) < 2:
        return None
    if closed_as_polygon and len(pts) >= 4 and pts[0] == pts[-1]:
        poly = Polygon(pts)
        return poly if poly.is_valid else poly.buffer(0)
    return LineString(pts)


def relation_polygon(area, el):
    outers, inners = [], []
    for m in el.get("members", []):
        if m.get("type") != "way" or "geometry" not in m:
            continue
        pts = [area.P(p["lon"], p["lat"]) for p in m["geometry"] if p]
        if len(pts) >= 2:
            (inners if m.get("role") == "inner" else outers).append(LineString(pts))
    from shapely.ops import polygonize
    polys = list(polygonize(unary_union(outers))) if outers else []
    if not polys:
        return None
    shape = unary_union(polys)
    if inners:
        holes = list(polygonize(unary_union(inners)))
        if holes:
            shape = shape.difference(unary_union(holes))
    return shape


def geojson_shape(area, g):
    def ring(c):
        return [area.P(x, y) for x, y in c]
    t = g["type"]
    if t == "Polygon":
        return Polygon(ring(g["coordinates"][0]), [ring(r) for r in g["coordinates"][1:]])
    if t == "MultiPolygon":
        return MultiPolygon([Polygon(ring(p[0]), [ring(r) for r in p[1:]]) for p in g["coordinates"]])
    if t == "LineString":
        return LineString(ring(g["coordinates"]))
    if t == "MultiLineString":
        return unary_union([LineString(ring(c)) for c in g["coordinates"]])
    if t == "Point":
        return Point(area.P(*g["coordinates"]))
    return None
