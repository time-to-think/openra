-- Deploy an economy only for occupied lobby slots.
local rotations = { 0, 1, 2, 3 }
local facings = { Angle.South, Angle.West, Angle.North, Angle.East }

local function SpawnLocation(player, rotation, x, y, width, height)
	for i = 1, rotation do
		x, y = -y - height + 1, x
		width, height = height, width
	end

	return player.HomeLocation + CVec.New(x, y)
end

WorldLoaded = function()
	for _, player in ipairs(Player.GetPlayers(function(p) return not p.IsNonCombatant end)) do
		local rotation = rotations[player.Spawn]
		local function Deploy(kind, x, y, width, height, init)
			init = init or {}
			init.Owner = player
			init.Location = SpawnLocation(player, rotation, x, y, width, height)
			Actor.Create(kind, true, init)
		end

		Deploy("fact", -1, -1, 3, 4)
		Deploy("powr", -1, -5, 2, 3)
		Deploy("barr", 4, -1, 2, 3)
		Deploy("proc", -1, 4, 3, 4, { FreeActor = false })
		Deploy("harv", -1, 9, 1, 1, { Facing = facings[rotation + 1] })
	end
end
