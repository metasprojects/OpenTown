"""Things that work in the houses: a lamp in every room you can walk into, a switch beside the door, a fuse box a house,
and a few things to use (cash register, soda machine, jukebox, gas meter on the back wall).

The lamps are ours: a flat tube, a bare bulb, a shade. Each carries one light; script/life.lua lets only the few nearest the
player shine, so the number of lamps costs next to no frames. Switches are painted into the wall: no object at all."""
import json
import math
import shutil
from pathlib import Path

import numpy as np

import voxio

HERE = Path(__file__).parent
SOUNDS = ("till",)                      # the others are the game's own recordings, by path (life.lua)
WARM, WHITE = "1.0 0.84 0.60", "1.0 0.97 0.90"
WARM_ROOMS = ("living", "bedroom", "kitchen", "cafe", "dining", "bar", "lobby", "boss", "gallery")
MODEL = {"living": "shade", "cafe": "shade", "dining": "shade", "bar": "shade", "lobby": "shade", "bedroom": "bulb", "hall": "bulb", "bath": "bulb"}
SIZE = {"tube": (12, 2, 1), "bulb": (2, 2, 4), "shade": (6, 6, 4)}      # 10 cm voxels: finer ones have no body, a shot lamp stayed lit


def models(out):
    """Writes the lamps, the fuse box and the jukebox."""
    v = out / "vox"
    glow = {8: (0.9, 2)}
    a = np.zeros(SIZE["tube"], np.uint8)
    a[:] = 121
    a[1:-1, :, 0] = 8
    voxio.write_vox_array(v / "lamp_tube.vox", a, {8: (255, 250, 236), 121: (206, 206, 200)}, emit=glow)
    a = np.zeros(SIZE["bulb"], np.uint8)
    a[:, :, 0:2] = 8
    a[0, 0, 2:4] = 154
    voxio.write_vox_array(v / "lamp_bulb.vox", a, {8: (255, 226, 164), 154: (40, 40, 42)}, emit=glow)
    a = np.zeros(SIZE["shade"], np.uint8)
    X, Y = np.meshgrid(np.arange(6) - 2.5, np.arange(6) - 2.5, indexing="ij")
    r = np.hypot(X, Y)
    a[:, :, 0][(r < 3.2) & (r > 1.6)] = 121
    a[:, :, 1][r < 2.2] = 121
    a[2:4, 2:4, 0] = 8
    a[2, 2, 2:4] = 154
    voxio.write_vox_array(v / "lamp_shade.vox", a, {8: (255, 226, 164), 121: (52, 66, 62), 154: (40, 40, 42)}, emit=glow)
    a = np.zeros((4, 2, 6), np.uint8)                                                       # fuse box, front at the low side of y
    a[:, 1, :] = 121
    a[:, 0, :] = 122
    a[1:3, 0, 4] = 153
    a[3, 0, 2] = 154
    voxio.write_vox_array(v / "fusebox.vox", a, {121: (112, 116, 114), 122: (132, 136, 132), 153: (222, 186, 52), 154: (40, 40, 40)})
    a = np.zeros((9, 6, 15), np.uint8)                                                      # jukebox, 10 cm voxels like the kit
    for z in range(15):
        c = 0 if z < 12 else z - 11
        a[c:9 - c, 1:6, z] = 57
    a[1:8, 0, 1:7] = 121
    a[2:7, 0, 8:11] = 8
    a[[0, 8], 0, 1:12] = 7
    a[2:7, 0, 12] = 7
    a[1:8, 0, 7] = 122
    voxio.write_vox_array(v / "jukebox.vox", a, {57: (104, 40, 30), 121: (150, 146, 136), 122: (212, 190, 120), 8: (255, 206, 120), 7: (226, 84, 60)},
                          emit={8: (0.8, 1), 7: (0.7, 1)})
    a = np.zeros((1, 1, 2), np.uint8)                                                       # what the soda machine gives you
    a[0, 0, :] = 121, 122
    voxio.write_vox_array(v / "can.vox", a, {121: (188, 44, 40), 122: (190, 192, 194)})


def lamps(kind, room, rr, stair, top_y, O, a, rot_pt, house):
    """The lamp lines of one room. rr: x0, z0, x1, z1 in building voxels; top_y: underside of the ceiling in metres."""
    w, d = (rr[2] - rr[0]) * 0.1, (rr[3] - rr[1]) * 0.1
    n = 1 if w * d < 55 else 2 if w * d < 130 else 3
    what = MODEL.get(kind, "tube")
    out = []
    for i in range(n):
        t = (i + 0.5) / n
        x, z = (rr[0] + (rr[2] - rr[0]) * t, (rr[1] + rr[3]) / 2) if w >= d else ((rr[0] + rr[2]) / 2, rr[1] + (rr[3] - rr[1]) * t)
        if stair and stair[0] <= x < stair[2] and stair[1] <= z < stair[3]:
            z = stair[3] + 8
        wx, wz = rot_pt(O, a, x * 0.1, z * 0.1)
        turn = a + (0 if w >= d else 90)
        out.append(f'<vox tags="tdl={room} tdh={house}" pos="{wx:.2f} {top_y - SIZE[what][2] * 0.1:.2f} {wz:.2f}" rot="0 {turn % 360:.1f} 0" file="MOD/vox/lamp_{what}.vox">'
                   f'<light tags="tdl={room} tdh={house}" pos="0 -0.6 0" rot="90 0 0" type="cone" color="{WARM if kind in WARM_ROOMS else WHITE}" scale="4" angle="180" fogscale=".5"/></vox>')
    return out


def birds(out):
    """script/birds.lua and the sound of wings, for a map with pigeons (gen/extras.py)."""
    (out / "snd").mkdir(exist_ok=True)
    shutil.copyfile(HERE / "birds.lua", out / "script" / "birds.lua")
    shutil.copyfile(HERE / "sounds" / "wings.ogg", out / "snd" / "wings.ogg")


def write(out, switches, kept, rooms, night):
    """script/life.lua with its switches, and the sounds. kept: rooms whose lamp is in the map."""
    sw = [(r, x, y, z) for r, x, y, z in switches if r in kept]
    # a few rooms have their light off when nobody is in, never a shop. It was nearly half of all offices, baths and stores: whoever
    # walked in saw black rooms by day (light test in the game, 2026-12-24). Rooms without windows stay lit most of all.
    off = [r for r in sorted(kept) if r and (r * 7919 % 100) < {"shop": 0, "cafe": 0, "dining": 0, "bar": 0, "lobby": 0, "gallery": 0, "hall": 6, "bath": 8,
                                                                "storage": 8, "bedroom": 25, "living": 15}.get(rooms[r - 1][0], 12)
           and any(s[0] == r for s in sw)]
    lua = (HERE / "life.lua").read_text(encoding="utf-8")
    lua = lua.replace("@SWITCHES@", ",".join(f"{r},{x:.2f},{y:.2f},{z:.2f}" for r, x, y, z in sw)).replace("@OFF@", ",".join(map(str, off)))
    lua = lua.replace("@NIGHT@", "true" if night else "false")
    (out / "script" / "life.lua").write_text(lua, encoding="utf-8")
    (out / "snd").mkdir(exist_ok=True)
    for s in SOUNDS:
        shutil.copyfile(HERE / "sounds" / f"{s}.ogg", out / "snd" / f"{s}.ogg")
    return len(sw), len(off)
