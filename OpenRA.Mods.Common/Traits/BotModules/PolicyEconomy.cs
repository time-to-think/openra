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
				var stats = player.PlayerActor.TraitOrDefault<PlayerStatistics>();
				return new
				{
					cash = wallet?.Cash ?? 0,
					resources = wallet?.Resources ?? 0,
					earned = wallet?.Earned ?? 0,
					spent = wallet?.Spent ?? 0,
					resourceCells,
					queues,
					harvesterDeliveries,
					supportPowers = PolicyCommands.SupportPowersView(player),
					power = new { provided = power?.PowerProvided ?? 0, drained = power?.PowerDrained ?? 0 },
					killsCost = stats?.KillsCost ?? 0,
					deathsCost = stats?.DeathsCost ?? 0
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
			var buildable = queue.BuildableItems().Where(i => PolicyPlacement.CanAfford(queue, i, wallet))
				.Select(i => i.Name).OrderBy(n => n, StringComparer.Ordinal).ToArray();
			if (PolicyTokens.Enabled)
			{
				var bounds = World.Map.Bounds;
				var placementMask = PolicyTokens.EncodeMask(bounds.Width, bounds.Height, (x, y) =>
					canPlace && CanPlace(building, footprint, new MPos(bounds.Left + x, bounds.Top + y).ToCPos(World.Map)));
				return new
				{
					actor = queue.Actor.ActorID,
					type = queue.Info.Type,
					buildable,
					current = current?.Item,
					ready,
					queued = queue.AllQueued().Select(i => i.Item).ToArray(),
					placementMask,
					placementBuilding = canPlace ? building.Name : null,
					progress = Progress(current)
				};
			}

			var placementCells = canPlace ? World.Map.AllCells
				.Where(c => CanPlace(building, footprint, c)).Select(CellView).ToArray() : [];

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
				if (!PolicyPlacement.CanStartProduction(queue, item, player.PlayerActor.TraitOrDefault<PlayerResources>()))
					return "cannot-produce";

				order = Order.StartProduction(actor, item.Name, 1);
				return null;
			}

			if (request.Action == "cancel")
			{
				if (!queue.AllQueued().Any(i => i.Item == item.Name))
					return "cannot-cancel";

				order = Order.CancelProduction(actor, item.Name, 1);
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

		/// <summary>Whether a native StartProduction order on the actor is in the policy's buildable list.</summary>
		public bool ProductionLegal(Actor actor, ActorInfo item) =>
			actor.Owner == player && actor.TraitsImplementing<ProductionQueue>()
				.Any(q => IsActive(q) && PolicyPlacement.CanStartProduction(q, item, player.PlayerActor.TraitOrDefault<PlayerResources>()));

		/// <summary>Whether a native PlaceBuilding order would be in the policy's placement list for its queue actor.</summary>
		public bool PlacementLegal(Actor queueActor, ActorInfo building, CPos cell) =>
			queueActor.Owner == player && building.TraitInfoOrDefault<BuildingInfo>() is BuildingInfo footprint &&
			!building.HasTraitInfo<PlugInfo>() && player.PlayerActor.TraitOrDefault<PlaceBuilding>() != null &&
			queueActor.TraitsImplementing<ProductionQueue>().Any(q => IsActive(q) && q.CurrentItem() is { Done: true } c &&
				c.Item == building.Name && CanResolvePlacement(q, building)) &&
			CanPlace(building, footprint, cell);

		static bool CanResolvePlacement(ProductionQueue queue, ActorInfo building)
		{
			// The native placement order resolves the first matching ready item on the queue actor.
			var resolved = queue.Actor.TraitsImplementing<ProductionQueue>()
				.FirstOrDefault(q => q.CanBuild(building) && q.AllQueued().Any(i => i.Done && i.Item == building.Name));
			return resolved == queue;
		}

		bool IsVisible(CPos cell) => World.Map.Contains(cell) && player.Shroud.IsVisible(cell);

		// Token policies see placements under the player's knowledge; otherwise every footprint cell must be visible.
		// Resources and bridges change the terrain under fog, so blind token policies need visible cells as well.
		bool CanPlace(ActorInfo building, BuildingInfo footprint, CPos cell) => PolicyTokens.Enabled
			? PolicyTokens.MayReadFootprint(PolicyTokens.Blind, footprint.Tiles(cell), IsVisible) &&
			PolicyPlacement.PlayerKnownCanPlace(player, building, footprint, cell)
			: IsVisible(cell) && footprint.Tiles(cell).All(IsVisible) &&
			World.CanPlaceBuilding(cell, building, footprint, null) && footprint.IsCloseEnoughToBase(World, player, building, cell);

		static object CellView(CPos cell) => new { cell.X, cell.Y };
	}
}
