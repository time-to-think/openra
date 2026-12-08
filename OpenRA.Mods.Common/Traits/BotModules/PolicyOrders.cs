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
			var commanded = new HashSet<string>();
			for (var i = 0; i < orders.Length; i++)
			{
				var reason = Validate(player, observedActors, orders[i], economy, out var order);
				if (reason == null && !commanded.Add(PolicyCommands.DuplicateKey(orders[i])))
					reason = "duplicate-actor";

				if (reason != null)
					rejected.Add(new RejectedPolicyOrder(i, reason));
				else if (order != null)
					issue(order);
			}

			return rejected.ToArray();
		}

		internal static string Validate(Player player, Dictionary<uint, Actor> observedActors, DuelPolicyOrder request, PolicyEconomy economy, out Order order)
		{
			order = null;
			if (economy != null && request?.Action is "produce" or "place" or "cancel")
				return economy.OrderProduction(request, out order);

			if (request?.Action == "support")
				return PolicyCommands.ValidateSupport(player, request, out order);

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
				case "attack_move":
					return MoveOrder(player, actor, request, out order);

				case "deploy":
					if (!CanDeploy(actor))
						return "cannot-deploy";

					order = new Order("DeployTransform", actor, false);
					return null;

				case "repair":
					if (!CanRepair(player, actor))
						return "cannot-repair";

					order = new Order("RepairBuilding", player.PlayerActor, Target.FromActor(actor), false);
					return null;

				case "harvest" when economy != null:
					return economy.Harvest(actor, request, out order);

				case "attack":
					if (request.Target is not uint targetId || !observedActors.TryGetValue(targetId, out var enemy) ||
						!enemy.IsInWorld || enemy.IsDead || !PolicyObservation.IsVisibleEnemy(player, enemy))
						return "invalid-target";

					if (!CanAttack(actor, enemy))
						return "cannot-attack";

					order = new Order("Attack", actor, Target.FromActor(enemy), false);
					return null;

				default:
					return PolicyCommands.Validate(player, actor, request, out order);
			}
		}

		public static bool CanAttack(Actor actor, Actor enemy)
		{
			var target = Target.FromActor(enemy);
			return target.IsValidFor(actor) && actor.TraitsImplementing<AttackBase>().Any(a => !a.IsTraitPaused && a.HasAnyValidWeapons(target));
		}

		// Sorted ids of observed enemies the actor may attack, or null when there are none.
		public static uint[] AttackTargets(Actor actor, IEnumerable<Actor> enemies)
		{
			var ids = enemies.Where(e => CanAttack(actor, e)).Select(e => e.ActorID).Order().ToArray();
			return ids.Length > 0 ? ids : null;
		}

		public static bool CanMove(Mobile mobile) => mobile != null && !mobile.IsTraitDisabled && !mobile.IsTraitPaused;

		public static bool CanDeploy(Actor actor) => actor.TraitsImplementing<Transforms>().Any(t => t.CanDeploy());

		// Mirrors the checks of the native RepairBuilding order so that a listed repair action toggles repair on.
		public static bool CanRepair(Player player, Actor actor) =>
			actor.Owner == player && player.PlayerActor.TraitOrDefault<AllyRepair>() != null &&
			actor.TraitOrDefault<RepairableBuilding>() is { IsTraitDisabled: false } repairable &&
			!repairable.Repairers.Contains(player) && repairable.Repairers.Count < repairable.Info.RepairBonuses.Length - 1 &&
			actor.TraitOrDefault<IHealth>() is IHealth health && health.HP < health.MaxHP;

		static string MoveOrder(Player player, Actor actor, DuelPolicyOrder request, out Order order)
		{
			order = null;
			var attackMove = request.Action == "attack_move";
			if (!request.TryGetMoveCell(out var destination))
				return "invalid-cell";

			var world = player.World;
			if (!world.Map.Contains(destination))
				return "invalid-cell";

			var mobile = actor.TraitOrDefault<Mobile>();
			if (!CanMove(mobile))
				return "cannot-move";

			if (attackMove && (actor.TraitOrDefault<AttackMove>() == null ||
				!actor.TraitsImplementing<AttackBase>().Any(a => !a.IsTraitDisabled && !a.IsTraitPaused)))
				return "cannot-attack-move";

			var explored = player.Shroud.IsExplored(destination);
			var moveIntoShroud = attackMove ? actor.Trait<AttackMove>().Info.MoveIntoShroud : mobile.Info.LocomotorInfo.MoveIntoShroud;
			if (!explored && !moveIntoShroud)
				return "cannot-move";

			// Token policies may pick any cell; the native order moves to the nearest reachable cell.
			if (!PolicyTokens.Enabled && explored && !mobile.CanEnterCell(destination, check: BlockedByActor.None))
				return "cannot-move";

			order = new Order(attackMove ? "AttackMove" : "Move", actor, Target.FromCell(world, destination), false);
			return null;
		}
	}
}
