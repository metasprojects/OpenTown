#version 2
-- Pigeons (gulls by the water) that stand about in small flocks and fly up when somebody comes close or something goes off
-- beside them. The host moves them, everybody hears the wings. They are gone after a few seconds and do not come back.

local flocks, look = {}, 0
local STAY = 7                       -- seconds in the air

function server.init()
	shared.wings = {}
	local by = {}
	for _, s in ipairs(FindShapes("tdbird", true)) do
		local k = GetTagValue(s, "tdbird")
		if not by[k] then
			by[k] = { list = {}, at = Vec(0, 0, 0), k = k }
			flocks[#flocks + 1] = by[k]
		end
		local f, at = by[k], GetShapeWorldTransform(s).pos
		f.list[#f.list + 1] = { s = s, b = GetShapeBody(s), at = at }
		f.at = VecAdd(f.at, at)
	end
	for _, f in ipairs(flocks) do f.at = VecScale(f.at, 1 / #f.list) end
end

local function up(f, from)
	f.up = GetTime()
	shared.wings["w" .. f.k] = { f.at[1], f.at[2] + 1, f.at[3] }
	local away = VecSub(f.at, from)
	local base = math.atan2(away[1], away[3])
	for _, b in ipairs(f.list) do
		local a = base + (math.random() - 0.5) * 1.8
		b.dir, b.late, b.beat = Vec(math.sin(a), 0, math.cos(a)), math.random() * 0.5, math.random() * 6
	end
end

function server.tick(dt)
	if #flocks == 0 then return end
	look = look - dt
	if look <= 0 then
		look = 0.2
		local who = {}
		for _, p in ipairs(GetAllPlayers()) do who[#who + 1] = GetPlayerTransform(p).pos end
		for _, f in ipairs(flocks) do
			if not f.up then
				for _, q in ipairs(who) do
					if VecLength(VecSub(q, f.at)) < 5.5 then up(f, q); break end
				end
				for _, b in ipairs(f.list) do             -- shot at, or thrown by a blast or a car
					if not f.up and (not IsHandleValid(b.s) or VecLength(GetBodyVelocity(b.b)) > 2.5) then up(f, VecAdd(f.at, Vec(math.random() - 0.5, 0, math.random() - 0.5))) end
				end
			end
		end
	end
	for i = #flocks, 1, -1 do
		local f = flocks[i]
		if f.up then
			local t = GetTime() - f.up
			for _, b in ipairs(f.list) do
				local s = t - b.late
				if s > 0 and IsHandleValid(b.s) then
					if not b.off then
						b.off = true
						local at = GetBodyTransform(b.b).pos
						SetBodyTransform(b.b, Transform(VecAdd(at, Vec(0, 0.15, 0)), QuatLookAt(Vec(0, 0, 0), VecScale(b.dir, -1))))
					end
					local rise = math.max(1.2, 4.5 - s * 0.8) + math.sin((s + b.beat) * 22) * 1.4        -- the wing beat
					local v = math.min(8, 2 + s * 4)
					SetBodyVelocity(b.b, Vec(b.dir[1] * v, rise, b.dir[3] * v))
					SetBodyAngularVelocity(b.b, Vec(0, 0, 0))
				end
			end
			if t > 1.5 then shared.wings["w" .. f.k] = nil end
			if t > STAY then
				for _, b in ipairs(f.list) do if IsHandleValid(b.s) then Delete(b.b) end end
				table.remove(flocks, i)
			end
		end
	end
end

local wings, heard = nil, {}
function client.init()
	wings = LoadSound("MOD/snd/wings.ogg", 9)
end

function client.tick()
	for k, at in pairs(shared.wings or {}) do
		if at and not heard[k] then
			heard[k] = true
			PlaySound(wings, Vec(at[1], at[2], at[3]), 1)
		end
	end
end
