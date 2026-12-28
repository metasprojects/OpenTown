#version 2
-- Map title for a few seconds at the start, and a "Map credits" button in the pause menu. Drawn on each player's own
-- screen; changes nothing in the world.
-- Behind the title the view opens slowly over the whole map once. The game keeps what it draws in blocks of 4096 pieces and can
-- crash when a big map suddenly needs more blocks than ever before (measured 2026-12-24: 60,000 pieces, a few quick jumps, crashed
-- every time without this and never with it). So it gets all its blocks here, a few pieces at a time.

local TITLE = @TITLE@
local PLACE = @PLACE@
local CREDIT = @CREDIT@
local FROM = @FROM@                   -- how far out and how high the camera stands for that; 0 = a small map, not needed
local HIGH = @HIGH@
local WARM = 3                        -- seconds
local open = false
local since = 0                       -- on this screen: somebody who joins later gets it too

function client.tick(dt)
	since = since + dt
	if FROM > 0 and since < WARM then
		local k = since / WARM
		local p = Vec(-FROM, HIGH, -FROM)
		SetCameraTransform(Transform(p, QuatLookAt(p, Vec(0, 5, 0))), 2 + 98 * k * k)
	end
end

local function title(a)
	UiPush()
		UiTranslate(70, UiHeight() - 165)
		UiAlign("left middle")
		UiColor(1, 1, 1, a)
		UiTextShadow(0, 0, 0, 0.6 * a, 2)
		UiFont("bold.ttf", 54)
		UiText(TITLE)
		UiTranslate(0, 46)
		UiFont("regular.ttf", 28)
		UiText(PLACE)
		UiTranslate(0, 34)
		UiFont("regular.ttf", 20)                 -- the credit OpenStreetMap asks for in games: seen by everybody, without a click
		UiText("Map data from OpenStreetMap, Open Database License: openstreetmap.org/copyright")
	UiPop()
end

local function panel()
	UiPush()
		UiModalBegin()
		UiMakeInteractive()
		UiColor(0, 0, 0, 0.6)
		UiRect(UiWidth(), UiHeight())
		UiTranslate(UiCenter(), UiMiddle())
		UiAlign("center middle")
		UiColor(0.09, 0.10, 0.11, 0.97)
		UiRoundedRect(860, 420, 12)
		UiColor(1, 1, 1, 1)
		UiPush()
			UiTranslate(0, -150)
			UiFont("bold.ttf", 40)
			UiText(TITLE)
		UiPop()
		UiPush()
			UiTranslate(0, -20)
			UiFont("regular.ttf", 25)
			UiWordWrap(760)
			UiText(CREDIT)
		UiPop()
		UiTranslate(0, 155)
		UiFont("bold.ttf", 28)
		if UiTextButton("Close", 200, 50) or InputPressed("esc") then
			open = false
		end
		UiModalEnd()
	UiPop()
end

function client.draw()
	if PauseMenuButton("Map credits") then
		open = true
		SetPaused(false)
	end
	if open then
		panel()
		return
	end
	local t = since
	if FROM > 0 and t < WARM + 0.7 then             -- a dark screen with the title until the map is ready
		UiPush()
			UiColor(0.03, 0.035, 0.04, math.min(1, (WARM + 0.7 - t) / 0.7))
			UiRect(UiWidth(), UiHeight())
		UiPop()
	end
	if t < 8 then
		title(math.min(1, t, 8 - t))
	end
end
