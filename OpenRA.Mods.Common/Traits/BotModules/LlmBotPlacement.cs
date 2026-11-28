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
	static class LlmBotPlacement
	{
		public const int SearchRadius = 16;

		public static CPos[] CandidateCells(Player player)
		{
			var world = player.World;
			return world.ActorsHavingTrait<BaseProvider>()
				.Where(a => a.Owner == player && !a.IsDead && !a.Disposed && a.IsInWorld)
				.SelectMany(a => world.Map.FindTilesInCircle(a.Location, SearchRadius)
					.OrderBy(c => (c - a.Location).LengthSquared)).Distinct().ToArray();
		}

		public static CPos? FindLocation(Player player, ActorInfo actorInfo, IEnumerable<CPos> cells)
		{
			var building = actorInfo.TraitInfoOrDefault<BuildingInfo>();
			if (building == null)
				return null;
			foreach (var cell in cells)
				if (player.World.CanPlaceBuilding(cell, actorInfo, building, null) &&
					building.IsCloseEnoughToBase(player.World, player, actorInfo, cell))
					return cell;
			return null;
		}

		// Placement is a mechanical follow-through on a completed production choice.
		// It never chooses which structure to produce or bypasses the normal placement order.
		public static void PlaceCompleted(IBot bot, Action<object> record)
		{
			var player = bot.Player;
			var world = player.World;
			var cells = CandidateCells(player);
			foreach (var queue in AIUtils.FindQueuesByCategory(player).SelectMany(q => q))
			{
				var item = queue.AllQueued().FirstOrDefault();
				if (item == null || !item.Done)
					continue;
				var location = FindLocation(player, world.Map.Rules.Actors[item.Item], cells);
				if (!location.HasValue)
					continue;
				var cell = location.Value;
				bot.QueueOrder(new Order("PlaceBuilding", player.PlayerActor, Target.FromCell(world, cell), false)
				{
					TargetString = item.Item,
					ExtraData = queue.Actor.ActorID,
					SuppressVisualFeedback = true
				});
				record(new
				{
					@event = "building_placement_issued",
					tick = world.WorldTick,
					actor_id = queue.Actor.ActorID,
					unit_type = item.Item,
					x = cell.X,
					y = cell.Y,
					source = "completed_llm_production"
				});
				return;
			}
		}
	}
}
