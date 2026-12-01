WorldLoaded = function()
	local row = Utils.RandomInteger(5, 21)
	local column = Utils.RandomInteger(9, 11)
	local offset = Utils.RandomInteger(-1, 2)
	ChallengerUnit.Teleport(CPos.New(column, row))
	OpponentUnit.Teleport(CPos.New(16, row + offset))
	OpponentUnit.Stance = "HoldFire"
	Trigger.AfterDelay(Utils.RandomInteger(6, 37), function()
		OpponentUnit.Stance = "AttackAnything"
	end)
end
