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
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	/// <summary>
	/// Counts bot orders that use enemy information the player could not see or remember.
	/// Active only in scripted matches when OPENRA_FOG_AUDIT is set to 1.
	/// </summary>
	sealed class BotFogAudit
	{
		const int MaxSamples = 10;

		readonly Player player;
		readonly List<MatchFogViolation> samples = [];
		int orders;
		int actorTargets;
		int terrainTargets;
		int violations;
		int hiddenActorTargets;

		BotFogAudit(Player player)
		{
			this.player = player;
		}

		public static BotFogAudit Create(Player player) =>
			Environment.GetEnvironmentVariable("OPENRA_FOG_AUDIT") == "1" ? new BotFogAudit(player) : null;

		public MatchFogAudit Result() => new(orders, actorTargets, terrainTargets, violations, samples.ToArray())
		{
			HiddenActorTargets = hiddenActorTargets,
			Callsites = (player.PlayerActor.TraitOrDefault<BotVisibleTargetsOnly>()?.Callsites ?? new Dictionary<string, BotFogCallsiteCount>())
				.ToDictionary(c => c.Key, c => new MatchFogCallsite(c.Value.HiddenRemoved, c.Value.HiddenPassed)),
		};

		public void Record(Order order)
		{
			var world = player.World;
			if (!Game.IsScriptedMatch(world))
				return;

			orders++;
			var target = order.Target;
			if (target.Type == TargetType.Actor)
			{
				var actor = target.Actor;
				if (actor?.Owner == null || !IsEnemy(actor))
					return;

				actorTargets++;
				if (!BotVisibleTargetsOnly.IsKnownEnemyTarget(player, actor))
				{
					hiddenActorTargets++;
					AddViolation(order, "actor", actor.OccupiesSpace != null ? actor.Location : world.Map.CellContaining(actor.CenterPosition), actor.Info.Name);
				}
			}
			else if (target.Type == TargetType.Terrain)
			{
				terrainTargets++;
				var cell = world.Map.CellContaining(target.CenterPosition);
				var hidden = HiddenEnemyNear(world, cell);
				if (hidden != null)
					AddViolation(order, "terrain", cell, hidden.Info.Name);
			}
		}

		bool IsEnemy(Actor actor) => player.RelationshipWith(actor.Owner) == PlayerRelationship.Enemy;

		static int Distance(CPos a, CPos b) => Math.Max(Math.Abs(a.X - b.X), Math.Abs(a.Y - b.Y));

		/// <summary>
		/// Returns an unknown enemy within one cell of the target, unless a known enemy,
		/// an own actor, or a spawn point within two cells explains the choice of cell.
		/// </summary>
		Actor HiddenEnemyNear(World world, CPos cell)
		{
			if (BotModules.Squads.SquadScout.SpawnPoints(world.Map).Any(s => Distance(s, cell) <= 2))
				return null;

			Actor hidden = null;
			foreach (var a in world.FindActorsInCircle(world.Map.CenterOfCell(cell), WDist.FromCells(3)))
			{
				if (a.IsDead || !a.IsInWorld || a.OccupiesSpace == null || a.Owner == null)
					continue;

				var distance = Distance(a.Location, cell);
				if (distance > 2)
					continue;

				if (a.Owner == player)
					return null;

				if (!IsEnemy(a))
					continue;

				if (BotVisibleTargetsOnly.IsKnownEnemyTarget(player, a))
					return null;

				if (distance <= 1 && a.Info.HasTraitInfo<IHealthInfo>())
					hidden ??= a;
			}

			return hidden;
		}

		void AddViolation(Order order, string kind, CPos cell, string actorType)
		{
			violations++;
			if (samples.Count < MaxSamples)
				samples.Add(new MatchFogViolation(player.World.WorldTick, order.OrderString, kind, [cell.X, cell.Y], actorType));
		}
	}
}
