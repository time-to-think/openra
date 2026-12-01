local function advance(unit, target)
	if unit.IsDead then
		return
	end

	unit.AttackMove(target)
	Trigger.OnIdle(unit, function()
		unit.Hunt()
	end)
end

WorldLoaded = function()
	local opponent = EnemyRefinery.Owner
	local target = PlayerBarracks.Location
	PlayerBarracks.Owner.Cash = 500

	if Utils.RandomInteger(0, 3) ~= 0 then
		EnemyBarracks.Health = EnemyBarracks.MaxHealth
		for y = 4, 8, 2 do
			Actor.Create("e1", true, { Owner = opponent, Location = CPos.New(18, y) })
		end
		Actor.Create("e1", true, { Owner = opponent, Location = CPos.New(20, 4) })
		Actor.Create("e1", true, { Owner = opponent, Location = CPos.New(20, 8) })
	end

	Trigger.AfterDelay(DateTime.Seconds(30), function()
		Utils.Do(opponent.GetActorsByType("e1"), function(unit)
			advance(unit, target)
		end)
		if not EnemyBarracks.IsDead then
			Trigger.OnProduction(EnemyBarracks, function(_, unit)
				advance(unit, target)
			end)
		end
	end)
end
