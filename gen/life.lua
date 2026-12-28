#version 2
-- Lamps, light switches, fuse boxes and a few things to use. The host keeps what is on and off (shared, so everybody sees
-- the same); every player's own machine lets only the lamps nearest to them shine.
-- The game's rules for lights (measured with bench/lamp.lua): what the host sets stays, what a player's machine sets is gone
-- with the next frame. A bulb set to glow switches its light on, a dead bulb switches it off, a smashed one never comes back;
-- the light's strength is apart from that. So the host gives every light strength 0 and works the bulbs, and client.render
-- gives the nearest ones their strength anew in every frame.

local SWITCH = {@SWITCHES@}           -- room, x, y, z of every light switch
local OFF = {@OFF@}                   -- rooms with the light off at the start
local NIGHT = @NIGHT@
local MOST = 40                       -- lamps that shine at once
local REACH = 45                      -- metres
local STRONG = 4                      -- strength of a lamp, as gen/life.py sets it (scale)

---------------------------------------------------------------- the host
local boxes, meters, cans, signs, turn, taps = {}, {}, {}, {}, 0, {}
local bulbs = {}                      -- room or house -> its lamps

local function bulb(q)                -- the bulb glows while the lamp is on; its light has no strength of its own
	local on = not shared.off[q.room] and not shared.dark[q.house]
	if on == q.on or not IsHandleValid(q.l) then return end
	q.on = on
	if IsHandleValid(q.s) then SetShapeEmissiveScale(q.s, on and 1 or 0) end
end

local function relight(k)
	for _, q in ipairs(bulbs[k] or {}) do bulb(q) end
end

function server.init()
	shared.off, shared.dark, shared.gas, shared.music, shared.jet = {}, {}, {}, {}, {}
	for i = 1, #OFF do shared.off["r" .. OFF[i]] = true end
	shared.ready = true
	for _, l in ipairs(FindLights("tdl", true)) do
		local q = { l = l, s = GetLightShape(l), room = "r" .. GetTagValue(l, "tdl"), house = "h" .. GetTagValue(l, "tdh") }
		for _, k in ipairs({ q.room, q.house }) do
			bulbs[k] = bulbs[k] or {}
			table.insert(bulbs[k], q)
		end
		SetLightIntensity(l, 0)
		bulb(q)
	end
	for tag, text in pairs({ tdfuse = "Fuse box", tdgas = "Gas valve", tdtill = "Open the till", tdsoda = "Buy a soda", tdmusic = "Play" }) do
		for _, s in ipairs(FindShapes(tag, true)) do SetTag(s, "interact", text) end
	end
	for _, s in ipairs(FindShapes("tdfuse", true)) do
		boxes[#boxes + 1] = { s = s, house = GetTagValue(s, "tdfuse") }
	end
	local board = {}
	for _, s in ipairs(FindShapes("tdboard", true)) do board[GetTagValue(s, "tdboard")] = s end
	for _, s in ipairs(FindShapes("tdface", true)) do
		signs[#signs + 1] = { s = s, board = board[GetTagValue(s, "tdface")] }
	end
	for i, s in ipairs(FindShapes("tdgas", true)) do
		meters[i] = { s = s, at = GetShapeWorldTransform(s).pos }
	end
	for _, s in ipairs(FindShapes("tdtank", true)) do
		meters[#meters + 1] = { s = s, at = GetShapeWorldTransform(s).pos, tank = true }
	end
	for i, s in ipairs(FindShapes("tdwater", true)) do
		local lo, hi = GetShapeBounds(s)
		taps[i] = { s = s, at = Vec((lo[1] + hi[1]) / 2, lo[2] + 0.15, (lo[3] + hi[3]) / 2) }
	end
end

function server.light(room)
	local k = "r" .. room
	shared.off[k] = not shared.off[k]
	relight(k)
end

function server.fuse(house)
	shared.dark["h" .. house] = not shared.dark["h" .. house]
	relight("h" .. house)
end

local function leak(m, wait)
	if m.done or m.boom then return end
	m.boom = GetTime() + wait
	shared.gas["g" .. m.s] = { m.at[1], m.at[2], m.at[3] }
end

function server.valve(shape)
	for _, m in ipairs(meters) do
		if m.s == shape then leak(m, 6) end
	end
end

function server.music(shape)
	shared.music["j" .. shape] = not shared.music["j" .. shape]
end

function server.soda(shape)
	cans[shape] = (cans[shape] or 0) + 1
	if cans[shape] > 12 or not IsHandleValid(shape) then return end
	local lo, hi = GetShapeBounds(shape)
	local t = GetShapeWorldTransform(shape)
	local mid = VecLerp(lo, hi, 0.5)
	for _, p in ipairs(GetAllPlayers()) do                      -- out on the side of whoever stands in front of it
		local q = GetPlayerTransform(p).pos
		if VecLength(VecSub(q, mid)) < 3 then
			local d = VecNormalize(Vec(q[1] - mid[1], 0, q[3] - mid[3]))
			Spawn('<vox file="MOD/vox/can.vox" prop="true"/>', Transform(VecAdd(Vec(mid[1], lo[2] + 0.5, mid[3]), VecScale(d, 0.75)), QuatEuler(90, cans[shape] * 50, 0)))
			return
		end
	end
end

local wait = 0
function server.tick(dt)
	wait = wait - dt
	if wait > 0 then return end
	wait = 0.2
	for _, b in ipairs(boxes) do               -- a smashed fuse box takes the whole house out
		if not b.gone and (not IsHandleValid(b.s) or IsShapeBroken(b.s)) then
			b.gone = true
			shared.dark["h" .. b.house] = true
			relight("h" .. b.house)
		end
	end
	for _ = 1, math.min(80, #signs) do         -- the letters are a picture on the board: they go when it breaks
		turn = turn % #signs + 1
		local q = signs[turn]
		if q and (not q.board or not IsHandleValid(q.board) or IsShapeBroken(q.board)) then
			if IsHandleValid(q.s) then Delete(q.s) end
			signs[turn] = signs[#signs]
			signs[#signs] = nil
			if #signs == 0 then break end
		end
	end
	for i, w in ipairs(taps) do                -- a broken hydrant: a jet for a minute, it lifts what lies on it and puts fires out
		if not w.done then
			if not w.off and (not IsHandleValid(w.s) or IsShapeBroken(w.s)) then
				w.off = GetTime() + 60
				shared.jet["w" .. i] = { w.at[1], w.at[2], w.at[3] }
			end
			if w.off then
				local lo, hi = VecAdd(w.at, Vec(-0.5, 0, -0.5)), VecAdd(w.at, Vec(0.5, 5, 0.5))
				RemoveAabbFires(VecAdd(w.at, Vec(-4, -1, -4)), VecAdd(w.at, Vec(4, 5, 4)))
				QueryRequire("physical dynamic")
				for _, b in ipairs(QueryAabbBodies(lo, hi)) do
					if GetBodyMass(b) < 400 then
						local v = GetBodyVelocity(b)
						SetBodyVelocity(b, Vec(v[1] + math.random() - 0.5, math.min(7, v[2] + 4), v[3] + math.random() - 0.5))
					end
				end
				if GetTime() > w.off then
					w.done = true
					shared.jet["w" .. i] = nil
				end
			end
		end
	end
	for _, m in ipairs(meters) do
		if not m.done then
			local here = IsHandleValid(m.s)
			if here and m.tank then                  -- a gas bottle rolls about: the leak goes with it
				local lo, hi = GetShapeBounds(m.s)
				m.at = VecLerp(lo, hi, 0.5)
				if m.boom then shared.gas["g" .. m.s] = { m.at[1], m.at[2], m.at[3] } end
			end
			if not m.boom and (not here or IsShapeBroken(m.s)) then leak(m, m.tank and here and 1.2 or m.tank and 0.2 or 2) end
			if m.boom and GetTime() > m.boom then
				m.done = true
				shared.gas["g" .. m.s] = nil
				Explosion(m.at, m.tank and 2.2 or 1.6)
				SpawnFire(m.at)
			end
		end
	end
end

---------------------------------------------------------------- every player
local lamps, near, snd = {}, {}, {}
local shine = {}                      -- the lamps that shine here now
local pick, hint = 0, nil
local NONE = {}

local function of(k)                  -- a list of the host's; an empty one may not arrive here at all
	return shared[k] or NONE
end

function client.init()
	for _, l in ipairs(FindLights("tdl", true)) do
		lamps[#lamps + 1] = { l = l, room = "r" .. GetTagValue(l, "tdl"), house = "h" .. GetTagValue(l, "tdh"), at = GetLightTransform(l).pos }
	end
	for i = 1, #SWITCH, 4 do
		local k = math.floor(SWITCH[i + 1] / 4) .. "," .. math.floor(SWITCH[i + 3] / 4)
		near[k] = near[k] or {}
		table.insert(near[k], { room = SWITCH[i], at = Vec(SWITCH[i + 1], SWITCH[i + 2], SWITCH[i + 3]) })
	end
	-- whole paths, so tools/pack_release.py sees that the map uses these files
	snd.switch, snd.breaker = LoadSound("clickdown.ogg", 6), LoadSound("vehicle/gearshift0.ogg", 6)      -- the game's own recordings
	snd.till, snd.can = LoadSound("MOD/snd/till.ogg", 6), LoadSound("metal/hit-s0.ogg", 6)              -- the till: CREDITS.md
	snd.jet = LoadLoop("firehydrant-loop.ogg", 9)
	snd.gas, snd.jukebox = LoadLoop("tools/extinguisher-loop.ogg", 6), LoadLoop("radio/jazz.ogg", 7)
end

local function choose(eye)
	local list = {}
	local off, dark = of("off"), of("dark")
	local x, y, z = eye[1], eye[2], eye[3]
	for i = 1, #lamps do                   -- thousands of them: the cheap question first
		local q = lamps[i]
		local at = q.at
		local h = 2 * math.abs(at[2] - y)
		if h < REACH then
			local dx, dz = at[1] - x, at[3] - z
			local far = math.sqrt(dx * dx + dz * dz) + h
			if far < REACH and not off[q.room] and not dark[q.house] and IsHandleValid(q.l) then list[#list + 1] = { far, q.l } end
		end
	end
	table.sort(list, function(a, b) return a[1] < b[1] end)
	shine = {}
	for i = 1, math.min(MOST, #list) do shine[i] = list[i][2] end
end

function client.render(dt)
	for i = 1, #shine do SetLightIntensity(shine[i], STRONG) end
end

local function switch_ahead(eye)
	local dir = TransformToParentVec(eye, Vec(0, 0, -1))
	local hit, dist = QueryRaycast(eye.pos, dir, 2.2)
	if not hit then return nil end
	local p = VecAdd(eye.pos, VecScale(dir, dist))
	local best, bd = nil, 0.32
	for i = -1, 1 do
		for j = -1, 1 do
			for _, s in ipairs(near[(math.floor(p[1] / 4) + i) .. "," .. (math.floor(p[3] / 4) + j)] or {}) do
				local d = VecLength(VecSub(s.at, p))
				if d < bd then best, bd = s, d end
			end
		end
	end
	return best
end

function client.tick(dt)
	if not shared.ready then return end                    -- nothing from the host yet
	local eye = GetPlayerEyeTransform()
	pick = pick - dt
	if pick <= 0 then
		pick = 0.25
		choose(GetCameraTransform().pos)
	end
	hint = nil
	if GetPlayerVehicle() == 0 then
		local s = switch_ahead(eye)
		local use = GetPlayerInteractShape()
		if s then
			hint = of("off")["r" .. s.room] and "Light on" or "Light off"
			if InputPressed("interact") then
				ServerCall("server.light", s.room)
				PlaySound(snd.switch, s.at, 0.7)
				pick = 0.05
			end
		elseif use ~= 0 and InputPressed("interact") then
			local at = GetShapeWorldTransform(use).pos
			if HasTag(use, "tdfuse") then
				ServerCall("server.fuse", GetTagValue(use, "tdfuse")); PlaySound(snd.breaker, at, 1); pick = 0.05
			elseif HasTag(use, "tdgas") then
				ServerCall("server.valve", use)
			elseif HasTag(use, "tdmusic") then
				ServerCall("server.music", use); PlaySound(snd.switch, at, 0.7)
			elseif HasTag(use, "tdsoda") then
				ServerCall("server.soda", use); PlaySound(snd.can, at, 1)
			elseif HasTag(use, "tdtill") then
				PlaySound(snd.till, at, 0.9)
			end
		end
	end
	for _, at in pairs(of("gas")) do
		if at then
			PlayLoop(snd.gas, Vec(at[1], at[2], at[3]), 1)
			ParticleReset()
			ParticleType("smoke")
			ParticleColor(0.85, 0.85, 0.8)
			ParticleRadius(0.05, 0.4)
			ParticleAlpha(0.25, 0)
			SpawnParticle(Vec(at[1], at[2], at[3]), Vec(math.random() - 0.5, 1.5, math.random() - 0.5), 0.8)
		end
	end
	for _, at in pairs(of("jet")) do
		local p = at and Vec(at[1], at[2], at[3])
		if p and VecLength(VecSub(p, GetCameraTransform().pos)) < 80 then
			PlayLoop(snd.jet, p, 1)
			ParticleReset()
			ParticleType("plain")
			ParticleColor(0.8, 0.88, 0.95, 0.65, 0.75, 0.85)
			ParticleRadius(0.07, 0.3, "easeout")
			ParticleAlpha(0.7, 0, "easein")
			ParticleGravity(-9)
			ParticleDrag(0.15)
			ParticleCollide(0, 1, "constant", 0.2)
			for _ = 1, 3 do SpawnParticle(p, Vec((math.random() - 0.5) * 1.8, 8.5 + math.random() * 3, (math.random() - 0.5) * 1.8), 1.6 + math.random() * 0.6) end
		end
	end
	for k, on in pairs(of("music")) do
		local s = tonumber(string.sub(k, 2))
		if on and s and IsHandleValid(s) and not IsShapeBroken(s) and not of("dark")["h" .. GetTagValue(s, "tdh")] then
			PlayLoop(snd.jukebox, GetShapeWorldTransform(s).pos, 0.8)
		end
	end
end

function client.draw()
	if hint then
		UiTranslate(UiCenter(), UiMiddle() + 60)
		UiAlign("center middle")
		UiFont("regular.ttf", 26)
		UiTextOutline(0, 0, 0, 0.7, 0.2)
		UiText(hint)
	end
end
