#version 2
-- Every house is loaded as a body of its own (gen/voxio.py, housed): so a big map loads in seconds instead of minutes. But the
-- game lets things fall only when they hang on the world itself. So the host hands the pieces of a house to the world as soon
-- as somebody comes near it or something in it breaks. (Measured with bench/wake.lua: ten pieces a tick cost nothing.)

local NEAR = 45                       -- metres from a player to the walls of a house
local STEP = 10                       -- pieces a tick for a house somebody walks up to
local HURRY = 60                      -- and for one that is being taken apart
local homes, turn = {}, 0

function server.init()
	for _, b in ipairs(FindBodies("tdhome", true)) do
		local lo, hi = GetBodyBounds(b)
		homes[#homes + 1] = { b = b, lo = lo, hi = hi }
	end
end

local function away(h, p)             -- metres on the map from p to the house
	return math.max(h.lo[1] - p[1], p[1] - h.hi[1], h.lo[3] - p[3], p[3] - h.hi[3], 0)
end

local function hand(h, most)          -- true when nothing is left to hand over
	local w, n = GetWorldBody(), 0
	for _, s in ipairs(GetBodyShapes(h.b)) do
		if n >= most then return false end
		SetShapeBody(s, w, GetShapeWorldTransform(s))
		n = n + 1
	end
	return true
end

function server.tick(dt)
	turn = turn + 1
	local first
	for i = #homes, 1, -1 do
		local h = homes[i]
		if not IsHandleValid(h.b) then
			table.remove(homes, i)
		elseif not h.hurt and IsBodyBroken(h.b) then
			h.hurt = true
		end
		if h.hurt then first = i end
	end
	if turn % 15 == 1 then
		local at = {}
		for _, p in ipairs(GetAllPlayers()) do at[#at + 1] = GetPlayerTransform(p).pos end
		for _, h in ipairs(homes) do
			h.d = 1e9
			for _, p in ipairs(at) do h.d = math.min(h.d, away(h, p)) end
		end
	end
	if not first then
		local d = NEAR
		for i, h in ipairs(homes) do
			if h.d and h.d < d then first, d = i, h.d end
		end
	end
	if first and hand(homes[first], homes[first].hurt and HURRY or STEP) then table.remove(homes, first) end
end
