# OpenTown for Teardown: data and licences

By Meta. Independent and unofficial: not made or endorsed by Tuxedo Labs, Teardown's makers.

## Map data

The tool downloads this on your computer, for the place you pick. None of it is in the download of the tool.

- **OpenStreetMap**: (c) OpenStreetMap contributors, available under the Open Database License (ODbL).
  https://www.openstreetmap.org/copyright
  Licence text: https://opendatacommons.org/licenses/odbl/1-0/
  Streets, trees, benches and the like come from the free Overpass servers of private.coffee and Christian Dresel
  (ovp.dresel.systems), the map on the page from openstreetmap.org, the place search from Nominatim.
- **Overture Maps Foundation**, overturemaps.org: buildings, streets, land, water and the kind of business at an address
  (ODbL for buildings, streets and land; places under each maker's own licence). Makers of its records: OpenStreetMap
  contributors (ODbL); Esri Community Maps contributors (CC BY 4.0); Google Open Buildings (CC BY 4.0); Global ML Building
  Footprints, licensed by Microsoft under the Open Database License; data from Meta Platforms and data from Microsoft (CDLA
  Permissive 2.0); Foursquare Open Source Places, Copyright 2024 Foursquare Labs, Inc. All rights reserved (Apache License 2.0,
  notice: https://opensource.foursquare.com/places-notice-txt/).
  All terms: https://docs.overturemaps.org/attribution/
- **Heights in the US**: USGS 3DEP (public domain), courtesy of the U.S. Geological Survey.
- **Heights elsewhere and the hills on the horizon**: Terrain Tiles (Mapzen, on AWS Open Data), made from national and global
  data. Global GMTED2010 and SRTM terrain data courtesy of the U.S. Geological Survey; global ETOPO1 terrain data U.S. National
  Oceanic and Atmospheric Administration; the countries' own lines:
  https://github.com/tilezen/joerd/blob/master/docs/attribution.md

OpenStreetMap is a trademark of the OpenStreetMap Foundation, and is used with their permission. OpenTown is not endorsed by or
affiliated with the OpenStreetMap Foundation or the Overture Maps Foundation.

**What that means for a map you share:** keep the credit. The tool writes it for you: one line on the screen when the map starts, short in the map's
description and in the game's pause menu ("Map credits"), long in the map's CREDITS.txt with the makers of exactly the data in that map. Share the map,
not the tool's `data` folder: that folder is the database itself, and passing it on has its own rules (ODbL).

## Props

3D models by Kenney (kenney.nl) and Quaternius (quaternius.com), CC0 1.0: free to use, change and share. They are credited here
anyway. The exact packs, pages and licences are in `assets/manifest.json`.

## Sounds

Every sound is a recording of the real thing. Most are Teardown's own, played from your copy of the game by name. Three come with the tool;
their makers gave them away under CC0 1.0 (https://creativecommons.org/publicdomain/zero/1.0/), cut and made louder or quieter here:

| File | What it is | Recorded by | Source |
|---|---|---|---|
| `till.ogg` | an old cash register: the bell and the drawer | kyles | https://freesound.org/people/kyles/sounds/452572/ |
| `wings.ogg` | a pigeon that flies up from a branch | Joseph Sardin | https://bigsoundbank.com/flight-of-a-pigeon-s0840.html |
| `city.ogg` | a city at night, from a balcony | Joseph Sardin | https://bigsoundbank.com/paris-by-night-s0680.html |

## Teardown

Maps use Teardown's own parts by name, from the copy of the game that plays the map. No file of the game is in the tool or in the maps; the
tool reads the sizes of those parts from your own copy.

## Code

- Map page: Leaflet, BSD 2-Clause (licence in `static/vendor/leaflet`).
- Setup.bat downloads these from python.org's and PyPI's servers, each under its own licence: Python (PSF), Flask and pywebview (BSD 3-Clause),
  requests (Apache 2.0), NumPy, SciPy, Shapely and fsspec (BSD 3-Clause), DuckDB (MIT), Pillow (MIT-CMU), trimesh (MIT).
- Reading the map data: DuckDB's httpfs extension (MIT), shipped unchanged in `assets/duckdb`; it contains curl, zlib and OpenSSL (Apache 2.0). Their licences are beside it.
