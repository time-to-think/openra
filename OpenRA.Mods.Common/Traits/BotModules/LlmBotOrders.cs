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

using System.Collections.Generic;
using System.Linq;
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	static class LlmBotOrders
	{
		public static bool Apply(IBot bot, LlmBotAction action, HashSet<string> usedQueues,
			out uint[] appliedActorIds, out string reason)
		{
			reason = null;
			appliedActorIds = [];
			var player = bot.Player;
			var world = player.World;
			if (action.Kind == "produce")
			{
				var queue = AIUtils.FindQueuesByCategory(player).SelectMany(q => q).FirstOrDefault(q =>
					q.Actor.ActorID == action.ActorId && q.BuildableItems().Any(a => a.Name == action.UnitType && q.CanQueue(a, out _, out _)));
				if (queue == null)
					reason = "unavailable_production";
				else if (queue.AllQueued().Any() || !usedQueues.Add(queue.Actor.ActorID + ":" + queue.Info.Type))
					reason = "production_queue_busy";
				else
				{
					bot.QueueOrder(Order.StartProduction(queue.Actor, action.UnitType, 1));
					appliedActorIds = [queue.Actor.ActorID];
				}

				return reason == null;
			}

			var ids = action.ActorIds.Length > 0 ? action.ActorIds : [action.ActorId];
			var candidates = ids.Distinct().Select(id =>
			{
				var actor = world.GetActorById(id);
				return new LlmBotActorState(id, actor != null && !actor.IsDead && !actor.Disposed && actor.IsInWorld,
					actor?.Owner == player, actor?.OccupiesSpace != null);
			}).ToArray();
			if (!LlmBotOrderValidation.TrySelectActors(action, candidates, out var selected, out var selectionReason))
			{
				reason = selectionReason;
				return false;
			}

			var actors = selected.Select(world.GetActorById).ToArray();

			switch (action.Kind)
			{
				case "deploy":
					if (actors.Any(a => !a.TraitsImplementing<Transforms>().Any(t => !t.IsTraitDisabled && !t.IsTraitPaused)))
						reason = "actor_cannot_deploy";
					else
						foreach (var actor in actors)
							bot.QueueOrder(new Order("DeployTransform", actor, false));
					break;
				case "stop":
					foreach (var actor in actors)
						bot.QueueOrder(new Order("Stop", actor, false));
					break;
				case "move":
				case "attack_move":
				case "harvest":
					if (!TryGetTarget(player, action, out var cell, out reason))
						break;
					if (actors.Any(a => !a.TraitsImplementing<IMove>().Any()))
					{
						reason = "actor_cannot_move";
						break;
					}

					if (action.Kind == "harvest")
					{
						var resources = world.WorldActor.TraitOrDefault<IResourceLayer>();
						if (actors.Any(a => !a.Info.HasTraitInfo<HarvesterInfo>()) ||
							resources?.GetResource(cell).Type == null || !player.Shroud.IsExplored(cell))
							reason = "invalid_harvest_target";
						else
							foreach (var actor in actors)
								bot.QueueOrder(new Order("Harvest", actor, Target.FromCell(world, cell), false));
					}
					else if (action.Kind == "attack_move")
					{
						if (actors.Any(a => !a.TraitsImplementing<AttackBase>().Any()))
							reason = "actor_cannot_attack";
						else
							bot.QueueOrder(new Order("AttackMove", null, Target.FromCell(world, cell), false, groupedActors: actors));
					}
					else
						foreach (var actor in actors)
							bot.QueueOrder(new Order("Move", actor, Target.FromCell(world, cell), false));
					break;
				default:
					reason = "unsupported_action";
					break;
			}

			if (reason != null)
				return false;
			appliedActorIds = selected;
			reason = selectionReason;
			return true;
		}

		static bool TryGetTarget(Player player, LlmBotAction action, out CPos cell, out string reason)
		{
			cell = default;
			reason = null;
			if (action.TargetId != 0)
			{
				var target = player.World.GetActorById(action.TargetId);
				if (target == null || target.IsDead || target.Disposed || !target.IsInWorld ||
					target.OccupiesSpace == null || !target.CanBeViewedByPlayer(player) ||
					player.RelationshipWith(target.Owner) != PlayerRelationship.Enemy)
				{
					reason = "invalid_or_invisible_target";
					return false;
				}

				cell = target.Location;
			}
			else if (action.X.HasValue && action.Y.HasValue)
				cell = new CPos(action.X.Value, action.Y.Value);
			else
				reason = "missing_target";

			if (reason == null && !player.World.Map.Contains(cell))
				reason = "target_outside_map";
			return reason == null;
		}
	}
}
