#version 2
-- What a place sounds like, and steam over manholes and roofs. Every player's own machine plays only the few spots nearest
-- to them. The loops are the game's own; the hum of the city is a recording of a real one (CREDITS.md). Nothing here is a shape: it costs next to nothing.

local SPOTS = {@SPOTS@}               -- kind, x, y, z
local STEAM = {@STEAM@}               -- x, y, z, strength
local CITY = @CITY@                   -- how loud the city is, 0 to 1
local AIR = "@AIR@"                   -- the loop of the open air
local KIND = {                        -- file, metres it is recorded at, loudness, how far it carries, how many at once
	sea = { "ambience/outdoor/ocean.ogg", 14, 0.55, 70, 2 },
	water = { "ambience/outdoor/lake.ogg", 10, 0.5, 45, 2 },
	birds = { "ambience/outdoor/lake_birds.ogg", 9, 0.4, 45, 2 },
	vent = { "light/machine_vent0.ogg", 3, 0.35, 18, 2 },
	fridge = { "light/sodamachine0.ogg", 1.5, 0.35, 9, 2 },
}
local loop, by, play, puff = {}, {}, {}, {}
local city, air, wait, open = nil, nil, 0, 1

function client.init()
	for k, v in pairs(KIND) do loop[k], by[k] = LoadLoop(v[1], v[2]), {} end
	for i = 1, #SPOTS, 4 do table.insert(by[SPOTS[i]], Vec(SPOTS[i + 1], SPOTS[i + 2], SPOTS[i + 3])) end
	if CITY > 0 then city = LoadLoop("MOD/snd/city.ogg", 10) end
	if AIR ~= "" then air = LoadLoop(AIR, 10) end
end

local function look(eye)
	-- a roof within 25 m over the head: the street is outside
	open = QueryRaycast(eye, Vec(0, 1, 0), 25) and 0.3 or 1
	play = {}
	for k, list in pairs(by) do
		local best = {}
		for _, p in ipairs(list) do
			local d = VecLength(VecSub(p, eye))
			if d < KIND[k][4] then best[#best + 1] = { d, p } end
		end
		table.sort(best, function(a, b) return a[1] < b[1] end)
		for i = 1, math.min(KIND[k][5], #best) do play[#play + 1] = { k, best[i][2], 1 - (best[i][1] / KIND[k][4]) ^ 2 } end
	end
	puff = {}
	for i = 1, #STEAM, 4 do
		local p = Vec(STEAM[i], STEAM[i + 1], STEAM[i + 2])
		if #puff < 6 and VecLength(VecSub(p, eye)) < 70 then puff[#puff + 1] = { p, STEAM[i + 3] } end
	end
end

function client.tick(dt)
	local eye = GetCameraTransform().pos
	wait = wait - dt
	if wait <= 0 then
		wait = 0.5
		look(eye)
	end
	if city then PlayLoop(city, eye, 0.5 * CITY * open) end
	if air then PlayLoop(air, eye, 0.45 * open) end
	for _, q in ipairs(play) do PlayLoop(loop[q[1]], q[2], KIND[q[1]][3] * q[3]) end
	for _, q in ipairs(puff) do
		if math.random() < dt * 9 then
			local s = q[2]
			ParticleReset()
			ParticleType("smoke")
			ParticleColor(0.86, 0.87, 0.88)
			ParticleRadius(0.18 * s, 0.9 * s, "easeout")
			ParticleAlpha(0.16, 0, "easein")
			ParticleGravity(0.25)
			ParticleDrag(0.4)
			ParticleCollide(0)
			SpawnParticle(VecAdd(q[1], Vec(math.random() * 0.3 - 0.15, 0, math.random() * 0.3 - 0.15)), Vec(math.random() * 0.3, 0.9 + 0.4 * math.random(), math.random() * 0.2), 2.5 + math.random() * 1.5)
		end
	end
end
