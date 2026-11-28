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
	static class LlmBotSnapshot
	{
		public static string Capture(Player player, string sessionId, long lastSequence)
		{
			var world = player.World;
			var resources = player.PlayerActor.Trait<PlayerResources>();
			var power = player.PlayerActor.TraitOrDefault<PowerManager>();
			var actors = world.Actors.Where(a => !a.IsDead && !a.Disposed && a.IsInWorld &&
				a.OccupiesSpace != null && (a.Owner == player || a.CanBeViewedByPlayer(player)))
				.OrderBy(a => a.ActorID).Select(a => new
				{
					id = a.ActorID,
					type = a.Info.Name,
					x = a.Location.X,
					y = a.Location.Y,
					owned = a.Owner == player,
					visible = a.CanBeViewedByPlayer(player),
					idle = a.IsIdle,
					owner = a.Owner.InternalName,
					enemy = player.RelationshipWith(a.Owner) == PlayerRelationship.Enemy,
					is_building = a.Info.HasTraitInfo<BuildingInfo>(),
					can_attack = a.TraitsImplementing<AttackBase>().Any(),
					movable = a.TraitsImplementing<IMove>().Any(),
					harvester = a.Info.HasTraitInfo<HarvesterInfo>(),
					deployable = a.Info.HasTraitInfo<TransformsInfo>(),
					health = a.TraitOrDefault<Health>()?.HP,
					max_health = a.TraitOrDefault<Health>()?.MaxHP
				}).ToArray();
			var placementCells = LlmBotPlacement.CandidateCells(player);
			var placementCache = new Dictionary<string, bool>();
			bool CanPlace(ActorInfo actor)
			{
				if (!actor.HasTraitInfo<BuildingInfo>())
					return true;
				if (!placementCache.TryGetValue(actor.Name, out var possible))
				{
					possible = LlmBotPlacement.FindLocation(player, actor, placementCells).HasValue;
					placementCache.Add(actor.Name, possible);
				}

				return possible;
			}

			var queues = AIUtils.FindQueuesByCategory(player).SelectMany(q => q)
				.OrderBy(q => q.Actor.ActorID).ThenBy(q => q.Info.Type, StringComparer.Ordinal)
				.Select(q => new
				{
					actor_id = q.Actor.ActorID,
					type = q.Info.Type,
					buildable = q.BuildableItems().Where(a => q.CanQueue(a, out _, out _)).Select(a => new
					{
						name = a.Name,
						display_name = DisplayName(a),
						placement_possible = CanPlace(a),
						cost = q.GetProductionCost(a),
						is_building = a.HasTraitInfo<BuildingInfo>()
					}).ToArray(),
					queued = q.AllQueued().Select(i => new { name = i.Item, done = i.Done }).ToArray()
				}).ToArray();
			var bounds = world.Map.Bounds;
			return LlmBotProtocol.Serialize(new
			{
				version = 1,
				session_id = sessionId,
				player = player.InternalName,
				tick = world.WorldTick,
				random_seed = world.LobbyInfo.GlobalSettings.RandomSeed,
				bot_random_seed = world.BotRandomSeed,
				cash = resources.GetCashAndResources(),
				power = new { provided = power?.PowerProvided ?? 0, drained = power?.PowerDrained ?? 0 },
				map = new
				{
					left = bounds.Left,
					top = bounds.Top,
					right = bounds.Right,
					bottom = bounds.Bottom,
					width = bounds.Width,
					height = bounds.Height
				},
				actors,
				queues,
				last_sequence = lastSequence,
				placement_search_radius = LlmBotPlacement.SearchRadius,
				owned_types = actors.Where(a => a.owned).GroupBy(a => a.type).ToDictionary(g => g.Key, g => g.Count()),
				owned_unit_count = actors.Count(a => a.owned && !a.is_building),
				owned_building_count = actors.Count(a => a.owned && a.is_building),
				game_over = world.IsGameOver,
				win_state = player.WinState.ToString()
			});
		}

		static string DisplayName(ActorInfo actor)
		{
			var key = actor.TraitInfos<TooltipInfo>().FirstOrDefault(info => info.EnabledByDefault)?.Name;
			return key != null && FluentProvider.TryGetMessage(key, out var name) ? name : actor.Name;
		}
	}
}
