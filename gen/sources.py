"""Who made the data in a map, and what each of them asks for: the credit lines of the map (info.txt, the credits panel in the game),
the long CREDITS.txt that travels with it, and the tool's own "data and licences" page. Terms read on 2026-12-24; pages in LINKS.
"""
from __future__ import annotations

import json
from pathlib import Path

import product

LINKS = {"osm": "https://www.openstreetmap.org/copyright", "odbl": "https://opendatacommons.org/licenses/odbl/1-0/",
         "overture": "https://docs.overturemaps.org/attribution/", "terrain": "https://github.com/tilezen/joerd/blob/master/docs/attribution.md",
         "cdla": "https://cdla.dev/permissive-2-0/", "ccby": "https://creativecommons.org/licenses/by/4.0/",
         "apache": "https://www.apache.org/licenses/LICENSE-2.0", "cc0": "https://creativecommons.org/publicdomain/zero/1.0/",
         "fsq": "https://opensource.foursquare.com/places-notice-txt/"}
# the makers behind Overture's records, by the name in the data: what to look for, the line they ask for
MAKERS = [("openstreetmap", "(c) OpenStreetMap contributors, Open Database License (ODbL)"),
          ("esri", f"Esri Community Maps contributors, CC BY 4.0 ({LINKS['ccby']})"),
          ("google", f"Google Open Buildings, CC BY 4.0 ({LINKS['ccby']})"),
          ("microsoft ml", "Global ML Building Footprints, licensed by Microsoft under the Open Database License"),
          ("microsoft", f"Data from Microsoft, CDLA Permissive 2.0 ({LINKS['cdla']})"),
          ("msft", f"Data from Microsoft, CDLA Permissive 2.0 ({LINKS['cdla']})"),
          ("meta", f"Data from Meta Platforms, CDLA Permissive 2.0 ({LINKS['cdla']})"),
          ("foursquare", f"Foursquare Open Source Places, Copyright 2024 Foursquare Labs, Inc. All rights reserved. Apache License 2.0 ({LINKS['apache']}); "
                         f"changed: only the kind of business is used. Notice: {LINKS['fsq']}"),
          ("usgs", "USGS 3DEP lidar, courtesy of the U.S. Geological Survey"),
          ("alltheplaces", f"AllThePlaces, CC0 1.0 ({LINKS['cc0']})"),
          ("worldcover", "(c) ESA WorldCover project 2020 / Contains modified Copernicus Sentinel data (2020) processed by ESA WorldCover consortium, CC BY 4.0"),
          ("tomtom", "TomTom"), ("daylight", "Daylight Map Distribution")]
ALWAYS = ["openstreetmap", "esri", "google", "microsoft ml", "microsoft", "meta", "foursquare"]     # for downloads that did not note their makers
US = "USGS 3DEP (public domain), courtesy of the U.S. Geological Survey"
GLOBAL = ("Global GMTED2010 and SRTM terrain data courtesy of the U.S. Geological Survey; global ETOPO1 terrain data "
          "U.S. National Oceanic and Atmospheric Administration")
# the worldwide height tiles are made from national data that each ask for their own line: (lat0, lat1, lon0, lon1), line; first match counts
EU_DEM = "Europe terrain data produced using Copernicus data and information funded by the European Union, EU-DEM layers"
TERRAIN = [((49.8, 61, -8.7, 1.9), "United Kingdom terrain data (c) Environment Agency copyright and/or database right 2015, all rights reserved. " + EU_DEM),
           ((57.9, 71.3, 4.0, 31.2), "Norway terrain data (c) Kartverket. " + EU_DEM),
           ((46.3, 49.1, 9.5, 17.2), "Austria terrain data (c) offene Daten Oesterreichs, Digitales Gelaendemodell (DGM) Oesterreich. " + EU_DEM),
           ((34, 72, -25, 45), EU_DEM),
           ((-48, -33.9, 165, 179.9), "New Zealand terrain data Copyright 2011 Crown copyright (c) Land Information New Zealand and the New Zealand Government (All rights reserved)"),
           ((-44, -10, 112, 154), "Australia terrain data (c) Commonwealth of Australia (Geoscience Australia) 2017"),
           ((14.5, 32.8, -118.5, -86.5), "Mexico terrain data source: INEGI, Continental relief, 2016"),
           ((41.6, 84, -141, -52), "Canada terrain data contains information licensed under the Open Government Licence, Canada"),
           ((60, 90, -180, 180), "ArcticDEM terrain data, DEM(s) created from DigitalGlobe, Inc., imagery and funded under National Science Foundation awards")]


def _json(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def heights(d, lat, lon):
    """The line for the ground heights of a data folder."""
    if _json(Path(d) / "grids.json", {}).get("dem_source", "usgs") != "terrain_tiles":
        return US
    own = next((t for (a0, a1, b0, b1), t in TERRAIN if a0 <= lat <= a1 and b0 <= lon <= b1), None)
    return "Terrain Tiles (Mapzen, on AWS Open Data). " + (own + ". " if own else "") + GLOBAL


def makers(d):
    """The lines of everybody whose records are in the data folder (noted by fetch.py and fetch_more.py); all of them for an older download."""
    names = _json(Path(d) / "makers.json", None)
    if not names:
        return [t for k, t in MAKERS if k in ALWAYS]
    out = []
    for n in names:
        t = next((t for k, t in MAKERS if k in n.lower()), f"{n} (see {LINKS['overture']})")
        if t not in out:
            out.append(t)
    return out


def note(d, names):
    """Adds makers' names to the data folder's list."""
    p = Path(d) / "makers.json"
    p.write_text(json.dumps(sorted(set(_json(p, [])) | {str(n) for n in names if n})), encoding="utf-8")


def short(d, lat, lon, skyline=True):
    """One paragraph: the map's description and the credits panel in the game."""
    line = ("Map data (c) OpenStreetMap contributors (ODbL, openstreetmap.org/copyright) and Overture Maps Foundation. "
            f"Elevation: {heights(d, lat, lon)}. Props: CC0 packs by Kenney and Quaternius.")
    if skyline and "Terrain Tiles" not in line and (Path(d) / "horizon.npz").exists():
        line += f" Skyline: Terrain Tiles (Mapzen, on AWS Open Data). {GLOBAL}."
    return line


def full(d, lat, lon, title="", skyline=True):
    """CREDITS.txt of a map: every source by name, its licence and where to read it."""
    n = chr(10)
    how = f", made with {product.NAME} {product.VERSION} ({product.HOME})"
    rows = [f"{title or 'This map'}{how}.", "", "MAP DATA",
            f"Map data (c) OpenStreetMap contributors, available under the Open Database License (ODbL): {LINKS['osm']}",
            f"Licence text: {LINKS['odbl']}",
            f"Overture Maps Foundation, overturemaps.org, with records from (terms: {LINKS['overture']}):"]
    rows += [f"- {t}" for t in makers(d)]
    rows += ["", "HEIGHTS", heights(d, lat, lon) + "."]
    if skyline and (Path(d) / "horizon.npz").exists():
        rows += [f"Hills on the horizon: Terrain Tiles (Mapzen, on AWS Open Data). {GLOBAL}.", f"Terms: {LINKS['terrain']}"]
    elif "Terrain Tiles" in rows[-1]:
        rows += [f"Terms: {LINKS['terrain']}"]
    rows += ["", "PROPS", f"CC0 1.0 packs by Kenney (kenney.nl) and Quaternius (quaternius.com): {LINKS['cc0']}", "",
             "SOUNDS", "Three CC0 1.0 recordings: cash register by kyles (freesound.org/s/452572), pigeon and city by Joseph Sardin (bigsoundbank.com).",
             "All other sounds are Teardown's own, played by name from your copy of the game.", "",
             "OpenStreetMap is a trademark of the OpenStreetMap Foundation, and is used with their permission. This map is not endorsed by",
             "or affiliated with the OpenStreetMap Foundation or the Overture Maps Foundation.", "",
             "The buildings' insides, shop signs and small things are made up. Not a survey, not for navigation.",
             "This map is a work made from the databases above. The databases themselves are not in it; anybody can fetch the same data",
             "with the same tool or from the addresses above."]
    return n.join(rows) + n
