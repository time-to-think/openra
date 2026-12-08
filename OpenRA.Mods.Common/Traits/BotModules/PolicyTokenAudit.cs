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

namespace OpenRA.Mods.Common.Traits
{
	/// <summary>
	/// Independently re-checks the enemy and frozen tokens of every token observation.
	/// Active only when OPENRA_FOG_AUDIT=1 and token observations are enabled.
	/// </summary>
	public static class PolicyTokenAudit
	{
		const int MaxSamples = 20;

		sealed class Counts
		{
			public int Observations;
			public int EnemyTokens;
			public int FrozenTokens;
			public int EnemyViolations;
			public int FrozenViolations;
			public int PlacementBlockerOutsideKnowledge;
			public readonly List<MatchTokenSample> Samples = [];
		}

		static readonly ConditionalWeakTable<Player, Counts> PerPlayer = [];

		public static bool Enabled => PolicyTokens.Enabled && Environment.GetEnvironmentVariable("OPENRA_FOG_AUDIT") == "1";

		public static MatchTokenAudit Result(Player player) =>
			PerPlayer.TryGetValue(player, out var c)
				? new MatchTokenAudit(c.Observations, c.EnemyTokens, c.FrozenTokens, c.EnemyViolations + c.FrozenViolations)
				{
					EnemyViolations = c.EnemyViolations,
					FrozenViolations = c.FrozenViolations,
					PlacementBlockerOutsideKnowledge = c.PlacementBlockerOutsideKnowledge,
					Samples = c.Samples.ToArray()
				}
				: null;

		// A placement mask must never be blocked by an actor the player cannot see or remember.
		internal static void RecordBlockerOutsideKnowledge(Player player)
		{
			if (Enabled)
				PerPlayer.GetValue(player, _ => new Counts()).PlacementBlockerOutsideKnowledge++;
		}

		internal static void Record(Player player, IEnumerable<(Actor Actor, CPos Cell)> enemies, FrozenToken[] frozen)
		{
			var counts = PerPlayer.GetValue(player, _ => new Counts());
			counts.Observations++;
			var exported = new HashSet<uint>();
			foreach (var (enemy, cell) in enemies)
			{
				exported.Add(enemy.ActorID);
				counts.EnemyTokens++;
				if (IsVisible(player, enemy) && player.Shroud.IsVisible(cell))
					continue;

				counts.EnemyViolations++;
				if (counts.Samples.Count < MaxSamples)
					counts.Samples.Add(Sample(player, "enemy", enemy, player.FrozenActorLayer?.FromID(enemy.ActorID), cell));
			}

			foreach (var token in frozen)
			{
				counts.FrozenTokens++;
				if (!exported.Contains(token.Id) && IsRemembered(player, token))
					continue;

				counts.FrozenViolations++;
				var fa = player.FrozenActorLayer?.FromID(token.Id);
				if (counts.Samples.Count < MaxSamples)
					counts.Samples.Add(Sample(player, "frozen", fa?.Actor, fa, new CPos(token.CellX, token.CellY), token.Type, token.Owner));
			}
		}

		// Records every visibility input of a failed token so definition mismatches can be classified.
		static MatchTokenSample Sample(Player player, string kind, Actor actor, FrozenActor fa, CPos cell,
			string type = null, string owner = null)
		{
			var shroud = player.Shroud;
			var map = player.World.Map;
			var live = actor != null && actor.IsInWorld && !actor.IsDead && actor.OccupiesSpace != null ? actor : null;
			var center = live?.CenterPosition ?? fa?.CenterPosition;
			return new MatchTokenSample(player.World.WorldTick, kind, type ?? actor?.Info.Name ?? fa?.Info.Name,
				owner ?? actor?.Owner.PlayerReference.Name, cell.X, cell.Y)
			{
				ReportedCellVisible = shroud.IsVisible(cell),
				CenterCellVisible = center is WPos c ? shroud.IsVisible(map.CellContaining(c)) : null,
				AnyOccupiedCellVisible = live?.OccupiesSpace.OccupiedCells().Any(o => shroud.IsVisible(o.Cell)),
				FootprintAnyVisible = fa?.Footprint.Any(shroud.IsVisible),
				FrozenVisibleFlag = fa?.Visible,
				ActorCurrentlyVisible = live != null ? IsVisible(player, live) : null,
				Explored = shroud.IsExplored(cell),
				Airborne = live != null ? map.DistanceAboveTerrain(live.CenterPosition).Length > 0 : null
			};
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
