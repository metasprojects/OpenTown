"""Deck lint for a generated level: XML parses, every voxscript runs in LuaJIT against a mocked voxscript API,
every BUILT-IN reference exists in the kit catalogue (or is a known prefab), every MOD/ file exists."""
import json, subprocess, sys, xml.etree.ElementTree as ET
from pathlib import Path
mod = Path(sys.argv[1]); here = Path(__file__).resolve().parent
root = ET.parse(mod / "main.xml").getroot()
_catf = here.parent / "data" / "kit_catalog.json"
cat = json.loads((_catf if _catf.exists() else here / "kit_catalog.json").read_text())
kit = here.parent / "kit_study" / "builtin_kit"
files = set(cat.get("_files", []))
_all = here.parent / "kit_study" / "builtin_list.txt"                # every file of the game, read from its folder
if _all.exists():
    files |= {q.split("|")[0].replace("\\", "/") for q in _all.read_text(encoding="utf-8-sig").splitlines()}
bad, n_ref = [], 0
entries = []
for el in root.iter():
    f = el.get("file")
    if f:
        n_ref += 1
        if f.startswith("BUILT-IN/"):
            rel = f[len("BUILT-IN/"):]
            if not (kit / rel).exists() and rel not in cat and rel not in files:
                bad.append(f)
            elif el.tag == "vox" and el.get("object") and rel in cat and el.get("object") not in cat[rel]:
                bad.append(f + ":" + el.get("object"))
        elif f.startswith("MOD/") and not (mod / f[4:]).exists():
            bad.append(f)
    if el.tag == "voxscript":
        p = el.find("parameters")
        entries.append((p.get("brushes"), p.get("ops")))
lua = ["ENTRIES = {"] + [f"{{brushes=[[{b}]], ops=[[{o}]]}}," for b, o in entries] + ["}"]
(mod.parent / "_lint_entries.lua").write_text("\n".join(lua), encoding="utf-8")
harness = r'''
dofile(arg[1])
local src = io.open(arg[2]):read("*a")
local total, shapes, mats, brushes = 0, 0, 0, {}
for i, e in ipairs(ENTRIES) do
  local cur, started, nb = nil, false, 0
  function GetString(name, def) if name == "brushes" then return e.brushes elseif name == "ops" then return e.ops end return def end
  function CreateMaterial(t, r, g, b) assert(t and r and g and b, "material"); mats = mats + 1; return 1000 + mats end
  function CreateBrush(p) assert(p:find("^BUILT%-IN/") or p:find("^MOD/"), "brush path " .. p); brushes[p] = true; return 2000 + #p end
  function Vox(x, y, z, rx, ry, rz) assert(x and y and z and ry, "vox args"); started = true; shapes = shapes + 1 end
  function Material(m) assert(m ~= nil, "material nil"); cur = m end
  function Box(x0, y0, z0, x1, y1, z1) assert(started, "Box before Vox"); assert(cur ~= nil, "Box before Material"); assert(x1 > x0 and y1 > y0 and z1 > z0, "empty box"); nb = nb + 1 end
  local f = assert(loadstring(src, "bldg.lua")); f(); init()
  total = total + nb
end
local nbr = 0 for _ in pairs(brushes) do nbr = nbr + 1 end
print(string.format("LUA OK: %d voxscripts, %d boxes, %d shapes, %d distinct brushes, %d materials", #ENTRIES, total, shapes, nbr, mats))
'''
(mod.parent / "_lint_harness.lua").write_text(harness, encoding="utf-8")
import shutil
if shutil.which("luajit"):                 # optional developer check: replays every voxscript in LuaJIT
    r = subprocess.run(["luajit", str(mod.parent / "_lint_harness.lua"), str(mod.parent / "_lint_entries.lua"), str(mod / "script" / "bldg.lua")], capture_output=True, text=True)
    print(r.stdout.strip() or r.stderr.strip())
else:
    r = subprocess.CompletedProcess([], 0)
    print("LUA check skipped (LuaJIT not installed)")
print(f"XML OK: {n_ref} file references, {len(bad)} unresolved" + (": " + ", ".join(sorted(set(bad))[:12]) if bad else ""))
sys.exit(0 if (r.returncode == 0 and not bad) else 1)
