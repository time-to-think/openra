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

namespace OpenRA.Mods.Common.Traits
{
	/// <summary>
	/// Independently re-checks the enemy and frozen tokens of every token observation.
	/// Active only when OPENRA_FOG_AUDIT=1 and token observations are enabled.
	/// </summary>
	public static class PolicyTokenAudit
	{
		sealed class Counts
		{
			public int Observations;
			public int EnemyTokens;
			public int FrozenTokens;
			public int Violations;
		}

		static readonly ConditionalWeakTable<Player, Counts> PerPlayer = [];

		public static bool Enabled => PolicyTokens.Enabled && Environment.GetEnvironmentVariable("OPENRA_FOG_AUDIT") == "1";

		public static MatchTokenAudit Result(Player player) =>
			PerPlayer.TryGetValue(player, out var c) ? new MatchTokenAudit(c.Observations, c.EnemyTokens, c.FrozenTokens, c.Violations) : null;

		internal static void Record(Player player, IEnumerable<Actor> enemies, FrozenToken[] frozen)
		{
			var counts = PerPlayer.GetValue(player, _ => new Counts());
			counts.Observations++;
			foreach (var enemy in enemies)
			{
				counts.EnemyTokens++;
				if (!IsVisible(player, enemy))
					counts.Violations++;
			}

			foreach (var token in frozen)
			{
				counts.FrozenTokens++;
				if (!IsRemembered(player, token))
					counts.Violations++;
			}
		}

		static bool IsVisible(Player player, Actor actor)
		{
			if (!actor.CanBeViewedByPlayer(player))
				return false;

			var cells = actor.OccupiesSpace.OccupiedCells();
			return cells.Length == 0
				? player.Shroud.IsVisible(actor.CenterPosition)
				: cells.Any(c => player.Shroud.IsVisible(c.Cell));
		}

		static bool IsRemembered(Player player, FrozenToken token)
		{
			var fa = player.FrozenActorLayer?.FromID(token.Id);
			if (fa == null || !fa.IsValid || fa.Footprint.Any(player.Shroud.IsVisible))
				return false;

			var actor = fa.Actor;
			if (actor != null && actor.IsInWorld && actor.CanBeViewedByPlayer(player) && player.Shroud.IsVisible(actor.CenterPosition))
				return false;

			return player.Shroud.IsExplored(new CPos(token.CellX, token.CellY));
		}
	}
}
