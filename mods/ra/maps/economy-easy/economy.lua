WorldLoaded = function()
	if Utils.RandomInteger(0, 2) == 0 then
		Harvester.Teleport(CPos.New(9, Utils.RandomInteger(13, 16)))
	else
		Harvester.Teleport(CPos.New(5, Utils.RandomInteger(17, 20)))
	end

	local opponent = Objective.Owner
	opponent.Cash = 100
	if Utils.RandomInteger(0, 2) == 1 then
		Actor.Create("powr", true, { Owner = opponent, Location = CPos.New(20, 18), Health = 10 })
		Actor.Create("barr", true, { Owner = opponent, Location = CPos.New(22, 18) })
		Defender.Teleport(CPos.New(18, 19))
		Objective.Destroy()
		Barracks.Destroy()
	end
end
