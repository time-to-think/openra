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

using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits.BotModules.Squads
{
	/// <summary>Sends fog-limited ground squads without a known target towards unexplored spawn points.</summary>
	static class SquadScout
	{
		static readonly ConditionalWeakTable<Squad, StrongBox<CPos>> ScoutCells = [];
		static readonly ConditionalWeakTable<Map, CPos[]> MapSpawns = [];

		/// <summary>Returns true when the squad is scouting and the caller should keep its current state.</summary>
		public static bool TryScout(Squad owner, Actor leader)
		{
			var filter = owner.SquadManager.FogFilter;
			if (filter == null || filter.IsTraitDisabled || leader == null || owner.Type == SquadType.Naval)
				return false;

			var player = owner.SquadManager.Player;
			var shroud = player.Shroud;
			var cell = ChooseSpawn(SpawnPoints(owner.World.Map), player.HomeLocation, leader.Location, shroud.IsExplored, shroud.IsVisible);
			if (cell == null)
				return false;

			var last = ScoutCells.GetOrCreateValue(owner);
			if (last.Value != cell.Value || leader.IsIdle)
			{
				last.Value = cell.Value;
				owner.Bot.QueueOrder(new Order("AttackMove", null, Target.FromCell(owner.World, cell.Value), false, groupedActors: owner.Units.ToArray()));
			}

			return true;
		}

		internal static CPos? ScoutCell(Squad squad) => ScoutCells.TryGetValue(squad, out var cell) ? cell.Value : null;

		/// <summary>Map spawn points, which are public information to every player.</summary>
		internal static CPos[] SpawnPoints(Map map) => MapSpawns.GetValue(map, m => m.ActorDefinitions
			.Where(n => n.Value.Value == "mpspawn")
			.Select(n => new ActorReference(n.Key, n.Value).GetValue<LocationInit, CPos>())
			.ToArray());

		/// <summary>
		/// Picks the spawn nearest to the squad, excluding the one nearest home: the first unexplored spawn,
		/// else the first one not currently visible.
		/// </summary>
		internal static CPos? ChooseSpawn(IReadOnlyCollection<CPos> spawns, CPos home, CPos from, Func<CPos, bool> isExplored, Func<CPos, bool> isVisible)
		{
			if (spawns.Count == 0)
				return null;

			var own = spawns.MinBy(s => (s - home).LengthSquared);
			var candidates = spawns.Where(s => s != own).OrderBy(s => (s - from).LengthSquared).ToArray();
			foreach (var s in candidates)
				if (!isExplored(s))
					return s;

			foreach (var s in candidates)
				if (!isVisible(s))
					return s;

			return null;
		}
	}
}
