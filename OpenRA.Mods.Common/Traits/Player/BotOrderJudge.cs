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
	public sealed record BotOrderBlocker(uint Id, string Type, bool VisibleOrFrozen);

	/// <summary>
	/// Judges a captured bot order in the frame it is issued: whether the engine would accept it with full information,
	/// and whether the policy's token-mode masks list it as legal (with a deterministic reason when they do not).
	/// </summary>
	sealed class BotOrderJudge(Player player)
	{
		static readonly Dictionary<uint, Actor> NoActors = [];
		readonly PolicyEconomy economy = new(player);

		World World => player.World;

		public BotOrderEntry Judge(BotOrderEntry entry, Order order)
		{
			var (engine, mask, reason, blocker) = order.OrderString switch
			{
				"StartProduction" => Production(order),
				"PlaceBuilding" => Placement(order),
				"CancelProduction" => Cancel(order),
				PolicyCommands.PowerDownOrder => PowerDown(order),
				_ when order.OrderString != null && player.PlayerActor.TraitOrDefault<SupportPowerManager>()?.Powers.ContainsKey(order.OrderString) == true
					=> Support(order),
				_ => Unit(order)
			};

			return entry with { EngineAccepts = engine, MaskLegal = mask, Reason = mask ? null : reason, Blocker = mask ? null : blocker };
		}

		(bool Engine, bool Mask, string Reason, BotOrderBlocker Blocker) Production(Order order)
		{
			var actor = order.Subject;
			if (actor == null || actor.IsDead || !World.Map.Rules.Actors.TryGetValue(order.TargetString ?? "", out var item) ||
				item.TraitInfoOrDefault<BuildableInfo>() is not BuildableInfo buildable)
				return (false, false, "other", null);

			// Mirrors ProductionQueue.ResolveOrder: an enabled queue of a matching type that can build the item and has a free slot.
			var wallet = player.PlayerActor.TraitOrDefault<PlayerResources>();
			var cash = wallet?.GetCashAndResources() ?? 0;
			var queues = actor.TraitsImplementing<ProductionQueue>().Where(q => q.Enabled && buildable.Queue.Contains(q.Info.Type)).ToArray();
			var engine = queues.Any(q => q.BuildableItems().Contains(item) && q.RemainingProductionSlots(item) > 0 &&
				(!q.Info.PayUpFront || q.GetProductionCost(item) <= cash));

			if (economy.ProductionLegal(actor, item))
				return (engine, true, null, null);

			var reason = !queues.Any(q => q.BuildableItems().Contains(item)) ? "prereq"
				: queues.All(q => q.RemainingProductionSlots(item) <= 0) ? "queue_busy"
				: queues.All(q => q.GetProductionCost(item) > cash) ? "not_affordable"
				: "other";
			return (engine, false, reason, null);
		}

		(bool Engine, bool Mask, string Reason, BotOrderBlocker Blocker) Placement(Order order)
		{
			var queueActor = World.GetActorById(order.ExtraData);
			if (queueActor == null || queueActor.IsDead || !World.Map.Rules.Actors.TryGetValue(order.TargetString ?? "", out var building))
				return (false, false, "other", null);

			var cell = World.Map.CellContaining(order.Target.CenterPosition);
			var queue = queueActor.TraitsImplementing<ProductionQueue>()
				.FirstOrDefault(q => q.CanBuild(building) && q.AllQueued().Any(i => i.Done && i.Item == building.Name));

			// Mirrors PlaceBuilding.ResolveOrder, including the variant override and hidden blockers.
			var placed = building;
			if (order.ExtraLocation.X > 0)
			{
				var variant = building.TraitInfos<PlaceBuildingVariantsInfo>().SelectMany(p => p.Actors).Skip(order.ExtraLocation.X - 1).FirstOrDefault();
				if (variant != null)
					placed = World.Map.Rules.Actors[variant];
			}

			var footprint = placed.TraitInfoOrDefault<BuildingInfo>();
			var engine = queue != null && footprint != null && World.CanPlaceBuilding(cell, placed, footprint, null) &&
				footprint.IsCloseEnoughToBase(World, player, placed, cell);

			if (order.ExtraLocation.X == 0 && economy.PlacementLegal(queueActor, building, cell))
				return (engine, true, null, null);

			if (queue == null || footprint == null)
				return (engine, false, "queue_busy", null);

			if (footprint.Tiles(cell).Any(t => !World.Map.Contains(t) || !player.Shroud.IsExplored(t)))
				return (engine, false, "unexplored", null);

			var blocker = PolicyPlacement.FootprintBlocker(player, placed, footprint, cell, true);
			if (blocker == null)
				return (engine, false, "other", null);

			var known = PolicyPlacement.IsKnownTo(player, blocker);
			if (!known)
				PolicyTokenAudit.RecordBlockerOutsideKnowledge(player);

			return (engine, false, "other", new BotOrderBlocker(blocker.ActorID, blocker.Info.Name, known));
		}

		(bool Engine, bool Mask, string Reason, BotOrderBlocker Blocker) Cancel(Order order)
		{
			var actor = order.Subject;
			var item = order.TargetString;
			if (actor == null || actor.IsDead || item == null)
				return (false, false, "other", null);

			// Mirrors ProductionQueue.ResolveOrder: every enabled queue on the actor cancels its own matching items.
			var queues = actor.TraitsImplementing<ProductionQueue>().Where(q => q.AllQueued().Any(i => i.Item == item)).ToArray();
			var engine = queues.Any(q => q.Enabled);
			var mask = queues.Any(q => PolicyOrders.Validate(player, NoActors, new DuelPolicyOrder(actor.ActorID, "cancel", null, null, null, q.Info.Type, item),
				economy, out _) == null);
			return (engine, mask, mask ? null : queues.Length == 0 ? "queue_busy" : "other", null);
		}

		(bool Engine, bool Mask, string Reason, BotOrderBlocker Blocker) PowerDown(Order order)
		{
			// The bot groups every building it toggles into one order without a subject.
			var actors = order.GroupedActors ?? [];
			var owned = actors.Length > 0 && actors.All(a => a != null && !a.IsDead && a.IsInWorld && a.Owner == player);
			var legal = owned && actors.All(PolicyCommands.CanPowerDown);
			return (legal, legal, legal ? null : "other", null);
		}

		(bool Engine, bool Mask, string Reason, BotOrderBlocker Blocker) Support(Order order)
		{
			var cell = order.Target.Type == TargetType.Invalid ? (CPos?)null : World.Map.CellContaining(order.Target.CenterPosition);
			var engine = PolicyCommands.SupportReady(player, order.OrderString);
			var request = new DuelPolicyOrder(order.Subject?.ActorID, "support", cell?.X, cell?.Y, null, null, order.OrderString);
			var mask = PolicyOrders.Validate(player, NoActors, request, economy, out _) == null;
			return (engine, mask, mask ? null : "other", null);
		}

		(bool Engine, bool Mask, string Reason, BotOrderBlocker Blocker) Unit(Order order)
		{
			var action = order.OrderString switch
			{
				"Stop" => "stop",
				"Move" => "move",
				"AttackMove" => "attack_move",
				"Attack" => "attack",
				"Harvest" => "harvest",
				"DeployTransform" => "deploy",
				"RepairBuilding" => "repair",
				"Sell" => "sell",
				"SetRallyPoint" => "rally",
				"Dock" => "dock",
				_ => null
			};

			// Squad orders have no subject and carry their units as grouped actors; the engine resolves them per actor.
			if (order.Subject == null && action != "repair" && order.GroupedActors is { Length: > 0 } grouped)
				return PolicyCommands.CombineGrouped(grouped.Where(a => a != null && !a.IsDead && a.IsInWorld && a.Owner == player)
					.Select(a => Unit(order, action, a)));

			return Unit(order, action, order.Subject);
		}

		(bool Engine, bool Mask, string Reason, BotOrderBlocker Blocker) Unit(Order order, string action, Actor orderSubject)
		{
			var target = order.Target;
			var subject = action == "repair" ? (target.Type == TargetType.Actor ? target.Actor : null) : orderSubject;
			if (subject == null || subject.IsDead || !subject.IsInWorld || subject.Owner != player)
				return (false, false, "other", null);

			// Unmodeled orders have no policy action; the engine resolves them without a validator.
			if (action == null)
				return (true, false, "other", null);

			var targetActor = target.Type == TargetType.Actor ? target.Actor : target.Type == TargetType.FrozenActor ? target.FrozenActor.Actor : null;
			var cell = target.Type == TargetType.Invalid ? (CPos?)null : World.Map.CellContaining(target.CenterPosition);
			var request = new DuelPolicyOrder(subject.ActorID, action, cell?.X, cell?.Y,
				target.Type == TargetType.Actor && action == "attack" ? targetActor?.ActorID : null);

			var observed = new Dictionary<uint, Actor> { [subject.ActorID] = subject };
			if (targetActor != null && action == "attack" && PolicyObservation.IsVisibleEnemy(player, targetActor))
				observed[targetActor.ActorID] = targetActor;

			var mask = PolicyOrders.Validate(player, observed, request, economy, out _) == null;
			return (Engine(action, subject, targetActor, cell), mask, mask ? null : Reason(action, target, targetActor, cell), null);
		}

		bool Engine(string action, Actor subject, Actor targetActor, CPos? cell)
		{
			switch (action)
			{
				case "move":
				case "attack_move":
					return cell is CPos c && World.Map.Contains(c) && PolicyOrders.CanMove(subject.TraitOrDefault<Mobile>()) &&
						(action == "move" || subject.TraitOrDefault<AttackMove>() != null);
				case "attack":
					return targetActor != null && !targetActor.IsDead && targetActor.IsInWorld && PolicyOrders.CanAttack(subject, targetActor);
				case "harvest":
					return cell is CPos h && economy.CanHarvest(subject) && subject.Trait<Harvester>().CanHarvestCell(h);
				case "deploy":
					return PolicyOrders.CanDeploy(subject);
				case "repair":
					return PolicyOrders.CanRepair(player, subject);
				case "sell":
					return PolicyCommands.CanSell(subject);
				case "rally":
					return cell is CPos r && World.Map.Contains(r) && PolicyCommands.CanRally(subject);
				case "dock":
					return targetActor != null && !targetActor.IsDead && targetActor.IsInWorld && subject.TraitOrDefault<DockClientManager>() != null;
				default:
					return true;
			}
		}

		string Reason(string action, in Target target, Actor targetActor, CPos? cell)
		{
			if (action == "attack")
			{
				if (targetActor != null && PolicyObservation.IsVisibleEnemy(player, targetActor))
					return "other";

				var frozen = target.Type == TargetType.FrozenActor ||
					(targetActor != null && player.FrozenActorLayer?.FromID(targetActor.ActorID) is { IsValid: true });
				var at = targetActor != null && targetActor.IsInWorld ? targetActor.Location : cell;
				return frozen ? "explored_fogged" : at is CPos a && !player.Shroud.IsExplored(a) ? "unexplored" : "not_visible";
			}

			if (cell is CPos c && World.Map.Contains(c))
			{
				if (!player.Shroud.IsExplored(c))
					return "unexplored";

				if (action == "harvest" && !player.Shroud.IsVisible(c))
					return "explored_fogged";
			}

			return "other";
		}
	}
}
