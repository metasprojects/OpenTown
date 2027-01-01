<p align="center"><img src="pictures/banner.jpg" alt="OpenTown: Pick a real place on Earth. Play it in Teardown." width="100%"></p>

# OpenTown

**Pick a real place on Earth. Play it in Teardown.**<br>
Free Windows app · early access · by Meta

**[⬇ Download for Windows](https://github.com/metasprojects/OpenTown/releases/download/v0.1.4/OpenTown-0.1.4.zip)** · [Watch how](https://youtube.com/shorts/bvuYqeb-8Pw) · [Discord](https://discord.gg/zBEAxx6Sz5) · [Report a problem](https://github.com/metasprojects/OpenTown/issues)

## Get started

1. **Unpack** the zip into a folder of its own, for example `C:\Games\OpenTown`.
2. **Double-click `Setup.bat`** once. It takes a few minutes.
3. **Double-click `Start.bat`**, search for a place and press **make this map for me**. It takes two to ten minutes.
4. **Play:** start Teardown, open **Mod Manager**, then **Local files**, and pick your map.

A small, built-up place of 200 to 400 m is the best first try.

## Maps made with it

Every house, room and street here was built by the tool. All pictures are from the game.

| | |
|:---:|:---:|
| ![Alfama from above](pictures/lisbon-roofs.jpg) | ![Pioneer Square from above](pictures/seattle-city.jpg) |
| **Alfama, Lisbon** ([Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=3863305650)) <br>300 x 300 m, 234 furnished houses, about 2,500 rooms. For graphics cards with 6 GB. | **Pioneer Square, Seattle** ([Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=3863307175)) <br>440 x 440 m, 110 buildings, about 2,500 rooms. For graphics cards with 8 GB. The smaller Lite version is made for 4 GB cards: it used 3.2 GB in our test, but nobody has tried it on a 4 GB card yet. |
| ![A lane in Alfama](pictures/lisbon-lane.jpg) | ![A street in Seattle](pictures/seattle-street.jpg) |
| ![A street in Alfama](pictures/lisbon-street.jpg) | ![A pizza place in Seattle](pictures/seattle-pizza.jpg) |

## What it does

- Takes the real outlines and heights of buildings, streets, water and ground from free map data.
- Builds them out of Teardown's own parts and voxels: walls you can knock through, furnished rooms, shops, lamps with switches,
  street furniture, parked cars, trees.
- Puts the finished map into your Teardown, ready to play.

What the data does not know is made up: what the rooms look like, shop signs, colours. Real shop names are never used.

OpenTown uses OpenStreetMap data. It is independent and unofficial: not made by, endorsed by or affiliated with OpenStreetMap or
Tuxedo Labs, the makers of Teardown.

## What you need

- Windows 10 or 11, 64-bit
- Teardown, installed through Steam and started at least once
- Internet, for the setup and for each new place
- About 500 MB of free disk space for the tool, and 300 to 600 MB more for each map
- 8 GB of memory to build maps, 16 GB for big ones
- To play a "mid-range" map: a graphics card with 8 GB. "Lite" maps are made for 4 GB cards; ours used 3.2 GB in the test, but it has not been tried on such a card yet.

## Good to know

- **Setup.bat** downloads what the tool needs into its own folder (about 250 MB) and looks for your Teardown. Nothing is installed anywhere else.
  Windows may warn you about a file from the internet: choose "More info", then "Run anyway".
- In **Start.bat**'s window you can also click anywhere on the map instead of searching. The box at the top shows what the tool is doing.
- Everything under the big button is optional: size, shape, weather, season, how full the streets are, how strong the PC has to be.

## What doesn't work yet

- **Playing together** is built in but has never been tested with two people.
- **Big areas.** Over about 500 m across, only the middle gets full rooms, and very large areas may not fit at all. The tool says so before it
  builds.
- **No traffic and no people.** Cars are parked; you can drive some of them.
- **Houses in a row hold each other up.** Cut the ground floor of one and it can stay up, because its neighbours carry it.
- **Bridges, tunnels and stations** are simple. Roads under other roads can look wrong.
- **Famous buildings** have the right outline and height, not their real look.
- **Thin map data.** In some countries the free map has few buildings or no heights. The tool warns you when a place looks empty.
- **Trees** have made-up heights.
- **Parked trams** can be pushed over.
- About one room in ten starts with its lamp off and is dim until you press the switch beside the door.

## Sharing a map

Press **export for workshop**. The folder that comes out has the credits, a preview picture and PUBLISH-STEPS.txt. You publish it yourself from
Teardown's Mod Manager. Keep the credit for the map data in the description: the free data asks for it. Check the title and pictures for real brand
names and logos before you publish.

## Help

- **Setup stops:** read the last lines, then run Setup.bat again. It carries on where it stopped.
- **"Teardown not found":** paste the folder with `teardown.exe` in it into the setup card at the top of the tool.
- **The map server is busy:** wait a few minutes and press the button again. What is already downloaded is kept.
- **The game is slow or runs out of memory:** make the map again with a smaller size, or choose "lite" under "built for".
- **Anything else:** press **report a problem** at the top of the tool. It makes one file with the logs and settings. It never sends anything by itself.
  Send the file here: https://github.com/metasprojects/OpenTown/issues

To remove the tool, delete its folder. Maps you put into Teardown stay in `Documents\Teardown\mods` until you delete them there.
- **Your tools or modded tools missing, no Spawn button, an "httpfs" error, or a window that stays empty?** Those were problems in versions
  before 0.1.4. Unpack the newest version into a new folder, run **Setup.bat**, then **Start.bat**. It also repairs towns you already made.

## More by Meta

- **[OpenPlane](https://github.com/metasprojects/OpenPlane)**: build your own planes for Nuclear Option
- **[OpenSkies](https://github.com/metasprojects/OpenSkies)**: turn a real place into a Nuclear Option map
- **[OpenSkies Maps](https://github.com/metasprojects/OpenSkies-Maps)**: six real places, ready to fly
- **[Knox Mobile](https://github.com/metasprojects/KnoxMobile)**: working phones for Project Zomboid

Questions, or something you made? Come say hi on [Discord](https://discord.gg/zBEAxx6Sz5).

## Credits and licence

Map data (c) OpenStreetMap contributors (ODbL), Overture Maps Foundation, USGS and others: see [CREDITS.md](CREDITS.md).
Props by Kenney and Quaternius (CC0). The tool's own code: MIT licence, see LICENSE.txt.
