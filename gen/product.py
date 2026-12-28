"""What this tool is called, its version and which web services it asks. The name stands in ONE place, product.json next to the
start file: change it there and the window, the page, the downloads' app name, the maps' credits, the README and the download follow.

services.json holds the addresses of the free OpenStreetMap services. Their rules want an app that can be pointed elsewhere without
an update, so it is a plain file anybody can edit. {region} in an address: that server keeps one list per continent (regions()).
"""
import json
import os
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
P = json.loads((BASE / "product.json").read_text(encoding="utf-8"))
NAME, SHORT, FILE, VERSION, STAGE, BY = (P[k] for k in ("name", "short", "file", "version", "stage", "by"))
TAGLINE, HOME, REPORT, LICENCE = P["tagline"], P["home"], P["report"], P["licence"]
# the services ask for an app name plus a way to reach whoever is behind it: the tool's page, or TDMAPS_CONTACT
UA = {"User-Agent": f"{FILE}/{VERSION} (+{os.environ.get('TDMAPS_CONTACT') or HOME})"}
_S = {"tiles": "https://tile.openstreetmap.org/{z}/{x}/{y}.png", "search": "https://nominatim.openstreetmap.org/search",
      "overpass": ["https://overpass.private.coffee/api/interpreter",
                   "https://ovp.dresel.systems/{region}/interpreter"]}


def regions(lat, lon):
    """The continents a place may belong to, the likeliest first, in the words ovp.dresel.systems uses in its addresses. Their borders
    are countries, ours are boxes that overlap: a server asked for the wrong one answers with an empty list, so the next is asked."""
    box = (("api", 34, 82, -32, 66), ("api-na", 14, 84, -180, -12), ("api-ca", 6, 28, -93, -58), ("api-sa", -60, 14, -94, -33),
           ("api-af", -36, 38, -26, 64), ("api-as", -12, 82, 25, 180), ("api-oc", -56, 30, 110, 180), ("api-oc", -56, 30, -180, -125))
    return list(dict.fromkeys(k for k, s, n, w, e in box if s <= lat <= n and w <= lon <= e))


def service(kind):
    try:
        got = json.loads((BASE / "services.json").read_text(encoding="utf-8")).get(kind)
    except (OSError, ValueError):
        got = None
    return got or _S[kind]
