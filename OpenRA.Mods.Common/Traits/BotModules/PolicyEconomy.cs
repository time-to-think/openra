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
	sealed class PolicyEconomy(Player player)
	{
		World World => player.World;

		public object CreateView(IEnumerable<Actor> observedActors)
		{
			var wallet = player.PlayerActor.TraitOrDefault<PlayerResources>();
			var harvesters = observedActors.Where(CanHarvest)
				.Select(a => (a.ActorID, Harvester: a.Trait<Harvester>(), Mobile: a.Trait<Mobile>())).ToArray();
			var resourceCells = harvesters.Length == 0 ? [] : World.Map.AllCells
				.Where(c => IsVisible(c) && harvesters.Any(h => CanHarvestCell(h.Harvester, h.Mobile, c))).Select(CellView).ToArray();

			var queues = World.ActorsWithTrait<ProductionQueue>()
				.Where(q => IsActive(q.Trait))
				.OrderBy(q => q.Actor.ActorID)
				.ThenBy(q => q.Trait.Info.Type, StringComparer.Ordinal)
				.Select(q => QueueView(q.Trait, wallet))
				.ToArray();

			var harvesterDeliveries = harvesters.Select(h => new { actor = h.ActorID, delivered = h.Harvester.DeliveredResources }).ToArray();
			if (PolicyTokens.Enabled)
			{
				var power = player.PlayerActor.TraitOrDefault<PowerManager>();
				return new
				{
					cash = wallet?.Cash ?? 0,
					resources = wallet?.Resources ?? 0,
					earned = wallet?.Earned ?? 0,
					spent = wallet?.Spent ?? 0,
					resourceCells,
					queues,
					harvesterDeliveries,
					power = new { provided = power?.PowerProvided ?? 0, drained = power?.PowerDrained ?? 0 }
				};
			}

			return new
			{
				cash = wallet?.Cash ?? 0,
				resources = wallet?.Resources ?? 0,
				earned = wallet?.Earned ?? 0,
				spent = wallet?.Spent ?? 0,
				resourceCells,
				queues,
				harvesterDeliveries
			};
		}

		object QueueView(ProductionQueue queue, PlayerResources wallet)
		{
			var current = queue.CurrentItem();
			var ready = current?.Done == true;
			var building = ready ? World.Map.Rules.Actors[current.Item] : null;
			var footprint = building?.TraitInfoOrDefault<BuildingInfo>();
			var canPlace = footprint != null && !building.HasTraitInfo<PlugInfo>() &&
				player.PlayerActor.TraitOrDefault<PlaceBuilding>() != null && CanResolvePlacement(queue, building);
			var placementCells = canPlace ? World.Map.AllCells
				.Where(c => CanPlace(building, footprint, c)).Select(CellView).ToArray() : [];

			var buildable = queue.BuildableItems().Where(i => CanProduce(queue, i, wallet))
				.Select(i => i.Name).OrderBy(n => n, StringComparer.Ordinal).ToArray();
			if (PolicyTokens.Enabled)
				return new { actor = queue.Actor.ActorID, type = queue.Info.Type, buildable, current = current?.Item, ready, placementCells, progress = Progress(current) };

			return new { actor = queue.Actor.ActorID, type = queue.Info.Type, buildable, current = current?.Item, ready, placementCells };
		}

		static int Progress(ProductionItem item) =>
			item == null || item.TotalTime <= 0 ? 0 : (item.TotalTime - item.RemainingTime) * 1000 / item.TotalTime;

		public bool CanHarvest(Actor actor) =>
			actor.Owner == player && actor.TraitOrDefault<Harvester>() is { IsTraitDisabled: false } &&
			actor.TraitOrDefault<Mobile>() is { IsTraitDisabled: false, IsTraitPaused: false };

		static bool CanHarvestCell(Harvester harvester, Mobile mobile, CPos cell) =>
			harvester.CanHarvestCell(cell) && mobile.CanExistInCell(cell);

		public string Harvest(Actor actor, DuelPolicyOrder request, out Order order)
		{
			order = null;
			if (!request.TryGetMoveCell(out var cell) || !IsVisible(cell))
				return "invalid-cell";

			if (!CanHarvest(actor) || !CanHarvestCell(actor.Trait<Harvester>(), actor.Trait<Mobile>(), cell))
				return "cannot-harvest";

			order = new Order("Harvest", actor, Target.FromCell(World, cell), false);
			return null;
		}

		public string OrderProduction(DuelPolicyOrder request, out Order order)
		{
			order = null;
			if (request.Actor is not uint actorId || World.GetActorById(actorId) is not Actor actor ||
				actor.Owner != player || !actor.IsInWorld || actor.IsDead)
				return "invalid-actor";

			var queues = actor.TraitsImplementing<ProductionQueue>().Where(q => q.Info.Type == request.Queue && IsActive(q)).ToArray();
			if (queues.Length != 1)
				return "invalid-queue";

			var queue = queues[0];
			if (request.Item == null || !World.Map.Rules.Actors.TryGetValue(request.Item, out var item))
				return "invalid-item";

			if (request.Action == "produce")
			{
				if (!queue.BuildableItems().Contains(item) || !CanProduce(queue, item, player.PlayerActor.TraitOrDefault<PlayerResources>()))
					return "cannot-produce";

				order = Order.StartProduction(actor, item.Name, 1);
				return null;
			}

			if (player.PlayerActor.TraitOrDefault<PlaceBuilding>() == null ||
				item.TraitInfoOrDefault<BuildingInfo>() is not BuildingInfo footprint || item.HasTraitInfo<PlugInfo>() ||
				queue.CurrentItem() is not { Done: true } current || current.Item != item.Name || !CanResolvePlacement(queue, item))
				return "cannot-place";

			if (!request.TryGetMoveCell(out var cell) || !CanPlace(item, footprint, cell))
				return "invalid-cell";

			order = new Order("PlaceBuilding", player.PlayerActor, Target.FromCell(World, cell), false)
			{
				TargetString = item.Name,
				ExtraData = actorId,
				SuppressVisualFeedback = true
			};
			return null;
		}

		bool IsActive(ProductionQueue queue)
		{
			var actor = queue.Actor;
			if (actor.Owner != player || !actor.IsInWorld || actor.IsDead || !queue.Enabled)
				return false;

			var producer = queue.MostLikelyProducer();
			return producer.Actor is { IsInWorld: true, IsDead: false } && producer.Actor.Owner == player &&
				producer.Trait is { IsTraitDisabled: false, IsTraitPaused: false };
		}

		static bool CanProduce(ProductionQueue queue, ActorInfo item, PlayerResources wallet)
		{
			// An ordinary StartProduction order carries the item and actor but no queue type.
			return wallet != null && queue.GetProductionCost(item) <= wallet.GetCashAndResources() && queue.RemainingProductionSlots(item) > 0 &&
				!queue.Actor.TraitsImplementing<ProductionQueue>().Any(q => q != queue && q.BuildableItems().Contains(item));
		}

		static bool CanResolvePlacement(ProductionQueue queue, ActorInfo building)
		{
			// The native placement order resolves the first matching ready item on the queue actor.
			var resolved = queue.Actor.TraitsImplementing<ProductionQueue>()
				.FirstOrDefault(q => q.CanBuild(building) && q.AllQueued().Any(i => i.Done && i.Item == building.Name));
			return resolved == queue;
		}

		bool IsVisible(CPos cell) => World.Map.Contains(cell) && player.Shroud.IsVisible(cell);

		bool CanPlace(ActorInfo building, BuildingInfo footprint, CPos cell) =>
			IsVisible(cell) && footprint.Tiles(cell).All(IsVisible) &&
			World.CanPlaceBuilding(cell, building, footprint, null) && footprint.IsCloseEnoughToBase(World, player, building, cell);

		static object CellView(CPos cell) => new { cell.X, cell.Y };
	}
}
