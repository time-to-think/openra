#region Copyright & License Information
/*
 * Copyright (c) The OpenRA Developers and Contributors
 * This file is part of OpenRA, which is free software. It is made
 * available to you under the terms of the GNU General Public License
 * as published by the Free Software Foundation, either version 3 of
 * the License, or (at your option) any later version. For more
 * information, see COPYING.
 */
#endregion

namespace OpenRA.Mods.Common.UtilityCommands
{
	/// <summary>Duel map bot variants of the RA normal and rush bots: restricted production, fog-filtered targeting, and policy relays.</summary>
	static class LeagueMapBotRules
	{
		// Player trait overrides appended to the Player section of duel map rules.
		public const string PlayerRules = @"	ModularBot@DuelNormalFull:
		Name: bot-duel-n-full
		Type: n-full
	ModularBot@DuelNormalGround:
		Name: bot-duel-n-ground
		Type: n-ground
	ModularBot@DuelNormalInfantry:
		Name: bot-duel-n-inf
		Type: n-inf
	ModularBot@DuelNormalGroundFog:
		Name: bot-duel-n-ground-fog
		Type: n-ground-fog
	ModularBot@DuelHybrid:
		Name: bot-duel-h-hybrid
		Type: h-hybrid
	ModularBot@DuelHybridBase:
		Name: bot-duel-h-base
		Type: h-base
	ModularBot@DuelHybridSquad:
		Name: bot-duel-h-squad
		Type: h-squad
	ModularBot@DuelNormalFogStock:
		Name: bot-duel-normal-fog
		Type: normal-fog
	ModularBot@DuelRushFog:
		Name: bot-duel-rush-fog
		Type: rush-fog
	ModularBot@DuelNormalFogRelay:
		Name: bot-duel-normal-fog-relay
		Type: normal-fog-relay
	ModularBot@DuelRushFogRelay:
		Name: bot-duel-rush-fog-relay
		Type: rush-fog-relay
	ModularBot@DuelNormalFogV1:
		Name: bot-duel-normal-fog-v1
		Type: normal-fog-v1
	ModularBot@DuelRushFogV1:
		Name: bot-duel-rush-fog-v1
		Type: rush-fog-v1
	GrantConditionOnBotOwner@normal:
		Condition: enable-normal-ai
		Bots: normal, normal-fog, normal-fog-relay, normal-fog-v1
	GrantConditionOnBotOwner@rush:
		Condition: enable-rush-ai
		Bots: rush, rush-fog, rush-fog-relay, rush-fog-v1
	GrantConditionOnBotOwner@duel-known:
		Condition: duel-known-placement
		Bots: normal-fog, rush-fog, normal-fog-relay, rush-fog-relay
	GrantConditionOnBotOwner@duel-relay:
		Condition: duel-relay
		Bots: normal-fog-relay, rush-fog-relay
	GrantConditionOnBotOwner@duel-normal:
		Condition: enable-normal-ai
		Bots: n-full, n-ground, n-inf, n-ground-fog, h-hybrid, h-base
	GrantConditionOnBotOwner@duel-ground:
		Condition: duel-ground-ai
		Bots: n-ground, n-ground-fog, h-hybrid, h-base
	GrantConditionOnBotOwner@duel-fog:
		Condition: duel-fog-ai
		Bots: n-ground-fog, h-hybrid, h-base, h-squad, normal-fog, rush-fog, normal-fog-relay, rush-fog-relay, normal-fog-v1, rush-fog-v1
	GrantConditionOnBotOwner@duel-bridge:
		Condition: duel-bridge
		Bots: h-hybrid, h-base, h-squad
	GrantConditionOnBotOwner@duel-no-squad:
		Condition: duel-no-squad
		Bots: h-base
	GrantConditionOnBotOwner@duel-squad-only:
		Condition: duel-squad-only
		Bots: h-squad
	BotVisibleTargetsOnly:
		RequiresCondition: duel-fog-ai
	BotKnownPlacement:
		RequiresCondition: duel-known-placement
	PolicyBridgeBotModule:
		RequiresCondition: duel-bridge
	PolicyBridgeBotModule@relay:
		RequiresCondition: duel-relay
		RelayBotOrders: true
	SquadManagerBotModule@normal:
		RequiresCondition: enable-normal-ai && !duel-no-squad || duel-squad-only
	GrantConditionOnBotOwner@duel-inf:
		Condition: duel-inf-ai
		Bots: n-inf
	BaseBuilderBotModule@normal:
		RequiresCondition: enable-normal-ai && !duel-ground-ai
	BaseBuilderBotModule@duel-ground:
		RequiresCondition: duel-ground-ai
		MinimumExcessPower: 0
		MaximumExcessPower: 200
		ExcessPowerIncrement: 40
		ExcessPowerIncreaseThreshold: 4
		ConstructionYardTypes: fact
		RefineryTypes: proc
		InititalMinimumRefineryCount: 0
		AdditionalMinimumRefineryCount: 2
		ExpansionTolerate: 1,2
		PowerTypes: powr,apwr
		TechTypes: dome, atek, stek, fix
		ProductionTypes: barr,tent,weap
		NewProductionCashThreshold: 8000
		SiloTypes: silo
		DefenseTypes: hbox,pbox,gun,ftur,tsla,agun,sam
		BuildingLimits:
			barr: 7
			tent: 7
			dome: 1
			weap: 4
			atek: 1
			stek: 1
			fix: 1
		BuildingFractions:
			powr: 1
			proc: 1
			tent: 3
			barr: 3
			kenn: 1
			dome: 1
			weap: 4
			pbox: 9
			gun: 9
			ftur: 10
			tsla: 5
			gap: 2
			fix: 1
			agun: 5
			sam: 1
			atek: 1
			stek: 1
			mslo: 1
		BuildingDelays:
			dome: 6000
			fix: 3000
			pbox: 1500
			gun: 2000
			ftur: 1500
			tsla: 2800
			kenn: 7000
			atek: 9000
			stek: 9000
	UnitBuilderBotModule@normal:
		RequiresCondition: enable-normal-ai && !duel-ground-ai && !duel-inf-ai
	UnitBuilderBotModule@duel-ground:
		RequiresCondition: duel-ground-ai && !duel-bridge
		UnitsToBuild:
			e1: 65
			e2: 15
			e3: 30
			e4: 15
			e7: 1
			dog: 15
			shok: 15
			harv: 15
			apc: 30
			jeep: 20
			arty: 15
			v2rl: 40
			ftrk: 30
			1tnk: 40
			2tnk: 50
			3tnk: 50
			4tnk: 25
			ttnk: 25
			stnk: 5
		UnitLimits:
			dog: 4
			harv: 8
			jeep: 4
			ftrk: 4
	UnitBuilderBotModule@duel-inf:
		RequiresCondition: duel-inf-ai
		UnitsToBuild:
			e1: 65
			e2: 15
			e3: 30
			harv: 15
			apc: 30
			ftrk: 30
		UnitLimits:
			harv: 8
			ftrk: 4
";

		public const string Messages = "bot-duel-n-full = Normal (full)\nbot-duel-n-ground = Normal (ground)\nbot-duel-n-inf = Normal (infantry)\n" +
			"bot-duel-n-ground-fog = Normal (ground, fog)\nbot-duel-h-hybrid = Hybrid (policy production)\n" +
			"bot-duel-h-base = Hybrid (policy army)\nbot-duel-h-squad = Hybrid (native squads only)\n" +
			"bot-duel-normal-fog = Normal (fog)\nbot-duel-rush-fog = Rush (fog)\n" +
			"bot-duel-normal-fog-relay = Normal (fog, policy relay)\nbot-duel-rush-fog-relay = Rush (fog, policy relay)\n" +
			"bot-duel-normal-fog-v1 = Normal (fog, v1)\nbot-duel-rush-fog-v1 = Rush (fog, v1)\n";
	}
}
