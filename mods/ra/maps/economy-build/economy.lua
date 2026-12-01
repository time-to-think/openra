WorldLoaded = function()
	if Utils.RandomInteger(0, 2) == 0 then
		Harvester.Teleport(CPos.New(9, Utils.RandomInteger(13, 16)))
	else
		Harvester.Teleport(CPos.New(5, Utils.RandomInteger(17, 20)))
	end

	if Utils.RandomInteger(0, 2) == 1 then
		Actor.Create("powr", true, { Owner = Objective.Owner, Location = CPos.New(20, 18), Health = 10 })
		Objective.Destroy()
	end
end
