-- Teardown maps (Meta), building voxscript. Draws one generated building at level load with the game's own
-- brushes. All layout is decided offline by the generator; this script only replays its commands.
-- Parameters (from <voxscript ...><parameters brushes="..." ops="..."/></voxscript>):
--   brushes: ';'-separated list. "BUILT-IN/brush/....vox[:object]" = brush, "mat:<type>:r:g:b[:alpha[:glow]]" = plain material.
--   ops: space-separated commands, coordinates in voxels:
--     V x y z ry          start a new shape at (x, y, z) from the element origin, rotated ry degrees about y
--     M k                 current material = brushes[k] (k >= 1), or M 0 = erase (cuts openings)
--     B x0 y0 z0 x1 y1 z1 box in the current shape (upper bounds exclusive)

brushes = GetString("brushes", "mat:masonry:0.5:0.5:0.5")
ops = GetString("ops", "")

function init()
	local mats = {}
	for entry in string.gmatch(brushes, "[^;]+") do
		if string.sub(entry, 1, 4) == "mat:" then
			local t, r, g, b, al, em = string.match(entry, "^mat:([%a]+):([%d%.]+):([%d%.]+):([%d%.]+):?([%d%.]*):?([%d%.]*)$")
			if tonumber(em) then                   -- glows: a window with the light on behind it
				mats[#mats + 1] = CreateMaterial(t, tonumber(r), tonumber(g), tonumber(b), tonumber(al), 0.2, 0.6, 0, tonumber(em))
			else
				mats[#mats + 1] = CreateMaterial(t or "masonry", tonumber(r) or 0.5, tonumber(g) or 0.5, tonumber(b) or 0.5, tonumber(al) or 1)
			end
		else
			mats[#mats + 1] = CreateBrush(entry)
		end
	end
	local tok = {}
	for w in string.gmatch(ops, "%S+") do tok[#tok + 1] = w end
	local i, n = 1, #tok
	local function num()
		local v = tonumber(tok[i])
		i = i + 1
		return v or 0
	end
	local started = false
	while i <= n do
		local c = tok[i]
		i = i + 1
		if c == "V" then
			local x, y, z, ry = num(), num(), num(), num()
			Vox(x, y, z, 0, ry, 0)
			started = true
		elseif c == "M" then
			local k = num()
			if k == 0 then Material(0) else Material(mats[k]) end
		elseif c == "B" then
			local x0, y0, z0, x1, y1, z1 = num(), num(), num(), num(), num(), num()
			if started then Box(x0, y0, z0, x1, y1, z1) end
		end
	end
end
