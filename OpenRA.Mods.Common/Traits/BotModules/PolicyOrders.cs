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
	static class PolicyOrders
	{
		public static RejectedPolicyOrder[] Apply(
			Player player, Action<Order> issue, Dictionary<uint, Actor> observedActors, DuelPolicyOrder[] orders, PolicyEconomy economy)
		{
			var rejected = new List<RejectedPolicyOrder>();
			var commanded = new HashSet<uint>();
			for (var i = 0; i < orders.Length; i++)
			{
				var reason = Validate(player, observedActors, orders[i], economy, out var order);
				if (reason == null && !commanded.Add(orders[i].Actor.Value))
					reason = "duplicate-actor";

				if (reason != null)
					rejected.Add(new RejectedPolicyOrder(i, reason));
				else if (order != null)
					issue(order);
			}

			return rejected.ToArray();
		}

		static string Validate(Player player, Dictionary<uint, Actor> observedActors, DuelPolicyOrder request, PolicyEconomy economy, out Order order)
		{
			order = null;
			if (economy != null && request?.Action is "produce" or "place")
				return economy.OrderProduction(request, out order);

			if (request?.Actor is not uint actorId || !observedActors.TryGetValue(actorId, out var actor) ||
				actor.Owner != player || !actor.IsInWorld || actor.IsDead)
				return "invalid-actor";

			switch (request.Action)
			{
				case "noop":
					return null;

				case "stop":
					order = new Order("Stop", actor, false);
					return null;

				case "move":
					if (!request.TryGetMoveCell(out var destination))
						return "invalid-cell";

					var world = player.World;
					if (!world.Map.Contains(destination))
						return "invalid-cell";

					var mobile = actor.TraitOrDefault<Mobile>();
					var explored = player.Shroud.IsExplored(destination);
					if (mobile == null || mobile.IsTraitDisabled || mobile.IsTraitPaused ||
						(!explored && !mobile.Info.LocomotorInfo.MoveIntoShroud) ||
						(explored && !mobile.CanEnterCell(destination, check: BlockedByActor.None)))
						return "cannot-move";

					order = new Order("Move", actor, Target.FromCell(world, destination), false);
					return null;

				case "harvest" when economy != null:
					return economy.Harvest(actor, request, out order);

				case "attack":
					if (request.Target is not uint targetId || !observedActors.TryGetValue(targetId, out var enemy) ||
						!enemy.IsInWorld || enemy.IsDead || !PolicyObservation.IsVisibleEnemy(player, enemy))
						return "invalid-target";

					var target = Target.FromActor(enemy);
					if (!target.IsValidFor(actor) || !actor.TraitsImplementing<AttackBase>()
						.Any(a => !a.IsTraitPaused && a.HasAnyValidWeapons(target)))
						return "cannot-attack";

					order = new Order("Attack", actor, target, false);
					return null;

				default:
					return "invalid-action";
			}
		}
	}
}
