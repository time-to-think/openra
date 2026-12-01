local function fundReinforcements(barracks, delay)
	Trigger.AfterDelay(delay, function()
		if not barracks.IsDead then
			barracks.Owner.Cash = barracks.Owner.Cash + 100
			fundReinforcements(barracks, DateTime.Seconds(12))
		end
	end)
end

WorldLoaded = function()
	local opponent = Player.GetPlayer("Multi1")
	if Utils.RandomInteger(0, 2) == 0 then

		fundReinforcements(Barracks, DateTime.Seconds(32))
	else
		Actor.Create("powr", true, { Owner = opponent, Location = CPos.New(20, 18), Health = 10 })
		local barracks = Actor.Create("barr", true, { Owner = opponent, Location = CPos.New(22, 18), Health = 5 })
		Objective.Destroy()
		Barracks.Destroy()
		Actor.Create("e1", true, { Owner = opponent, Location = CPos.New(19, 17) })
		Actor.Create("e1", true, { Owner = opponent, Location = CPos.New(19, 19) })
		fundReinforcements(barracks, DateTime.Seconds(30))
	end
end
