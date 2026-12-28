#version 2
-- Nobody falls out of the map. Who ends up under the lowest rock of his part of the map is put back on the street, on the
-- last place he stood. Runs on the host only.

local X0, STEP, N = @X0@, @STEP@, @N@
local START = Vec(@START@)
-- underside of the rock, one number per square of STEP metres, row by row from north to south
local LOW = {@LOW@}

local stood, before, noted, caught = {}, {}, {}, {}

local function lowest(x, z)
	local i = math.max(0, math.min(N - 1, math.floor((x - X0) / STEP)))
	local j = math.max(0, math.min(N - 1, math.floor((z - X0) / STEP)))
	return LOW[j * N + i + 1]
end

function server.tick(dt)
	local now = GetTime()
	for _, p in ipairs(GetAllPlayers()) do
		local t = GetPlayerTransform(p)
		if t.pos[2] < lowest(t.pos[1], t.pos[3]) - 1 then
			-- caught twice within a few seconds: that spot has no ground left, so back to the start
			local again = caught[p] and now - caught[p] < 8
			local to = not again and (before[p] or stood[p]) or START
			caught[p] = now
			if GetPlayerVehicle(p) ~= 0 then
				SetPlayerVehicle(0, p)
			end
			SetPlayerTransform(Transform(VecAdd(to, Vec(0, 0.3, 0)), t.rot), p)
			SetPlayerVelocity(Vec(0, 0, 0), p)
		elseif now - (noted[p] or -9) > 1 and GetPlayerVehicle(p) == 0 and IsPlayerGrounded(p) then
			noted[p] = now
			before[p], stood[p] = stood[p], t.pos
		end
	end
end
