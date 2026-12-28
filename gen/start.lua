#version 2
-- The start menu: a tiny level that asks how much of the map to load and then opens it. Everything is there unless a layer
-- takes it away (MOD/map.xml: <group layer="-no_cars">), so a map without this menu is the full one.

local TITLE = @TITLE@
local PLACE = @PLACE@
local LEVELS = { @LEVELS@ }          -- { name, what it means, layers }
local PARTS = { @PARTS@ }            -- { name, layer }
local level, off, going = 0, {}, false

function client.init()
	level = GetInt("savegame.mod.start.level")
	if level < 1 or level > #LEVELS then level = @FIRST@ end
	for i, p in ipairs(PARTS) do off[i] = GetBool("savegame.mod.start." .. p[2]) end
end

local function layers()
	local t = LEVELS[level][3]
	for i, p in ipairs(PARTS) do
		if off[i] then t = t .. " " .. p[2] end
	end
	return (t:gsub("^%s+", ""))
end

function server.go(player, list)
	if not going and IsPlayerHost(player) then
		going = true
		StartLevel("map", "MOD/map.xml", list)
	end
end

local function button(text, w, h, on)
	UiPush()
		UiColor(on and 0.86 or 0.20, on and 0.66 or 0.22, on and 0.28 or 0.25, 0.95)
		UiRoundedRect(w, h, 8)
		UiColor(on and 0.06 or 1, on and 0.06 or 1, on and 0.06 or 1, 1)
		UiButtonHoverColor(1, 0.92, 0.7, 1)
		local hit = UiTextButton(text, w, h)
	UiPop()
	return hit
end

function client.draw()
	local x0, y0 = UiSafeMargins()
	UiColor(0.07, 0.08, 0.09, 1)
	UiRect(UiWidth(), UiHeight())
	UiPush()
	UiTranslate(x0 + 960, y0 + 190)
	UiAlign("center middle")
	UiColor(1, 1, 1, 1)
	UiFont("bold.ttf", 72)
	UiText(TITLE)
	UiTranslate(0, 62)
	UiFont("regular.ttf", 30)
	UiColor(0.75, 0.77, 0.8, 1)
	UiText(PLACE)
	UiTranslate(0, 108)
	if not IsPlayerHost() then
		UiFont("regular.ttf", 34)
		UiText("The host is choosing how much of the map to load.")
		UiPop()
		return
	end
	UiMakeInteractive()
	UiFont("bold.ttf", 32)
	for i, l in ipairs(LEVELS) do
		UiPush()
			UiTranslate((i - (#LEVELS + 1) / 2) * 330, 0)
			if button(l[1], 306, 78, level == i) then level = i end
		UiPop()
	end
	UiTranslate(0, 74)
	UiFont("regular.ttf", 26)
	UiText(LEVELS[level][2])
	UiTranslate(0, 84)
	UiFont("regular.ttf", 27)
	for i, p in ipairs(PARTS) do
		UiPush()
			UiTranslate((i - (#PARTS + 1) / 2) * 250, 0)
			if button(p[1] .. (off[i] and ": off" or ": on"), 234, 58, not off[i]) then off[i] = not off[i] end
		UiPop()
	end
	UiTranslate(0, 150)
	UiFont("bold.ttf", 44)
	if button("Play", 420, 96, true) and not going then
		SetInt("savegame.mod.start.level", level)
		for i, p in ipairs(PARTS) do SetBool("savegame.mod.start." .. p[2], off[i] and true or false) end
		ServerCall("server.go", GetLocalPlayer(), layers())
	end
	UiPop()
end
