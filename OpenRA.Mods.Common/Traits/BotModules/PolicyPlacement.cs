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

using System.Linq;

namespace OpenRA.Mods.Common.Traits
{
	/// <summary>
	/// Building placement and production checks restricted to what the player knows: footprint cells must be explored,
	/// and only actors the player can see or remembers as frozen actors block a cell. Hidden blockers are ignored,
	/// so the engine may still reject a placement this predicate accepts.
	/// </summary>
	public static class PolicyPlacement
	{
		public static bool IsKnownTo(Player player, Actor actor) =>
			actor.Owner == player || PolicyTokens.VisibleCell(player, actor) != null ||
			player.FrozenActorLayer?.FromID(actor.ActorID) is { IsValid: true };

		public static bool PlayerKnownCanPlace(Player player, ActorInfo building, BuildingInfo footprint, CPos cell, bool requireBase = true)
		{
			if (footprint.AllowInvalidPlacement)
				return true;

			var world = player.World;
			if (!footprint.Tiles(cell).All(t => IsKnownBuildableCell(player, building, footprint, t)))
				return false;

			return !requireBase || footprint.IsCloseEnoughToBase(world, player, building, cell);
		}

		static bool IsKnownBuildableCell(Player player, ActorInfo building, BuildingInfo footprint, CPos cell)
		{
			var map = player.World.Map;
			return map.Contains(cell) && player.Shroud.IsExplored(cell) && Blocker(player, building, cell, true) == null &&
				map.Ramp[cell] == 0 && footprint.TerrainTypes.Contains(map.GetTerrainInfo(cell).Type);
		}

		/// <summary>The first occupant (lowest id) that blocks placing the building on the cell, optionally only among known actors.</summary>
		public static Actor Blocker(Player player, ActorInfo building, CPos cell, bool knownOnly)
		{
			var world = player.World;
			var replaceable = building.TraitInfos<ReplacementInfo>().SelectMany(r => r.ReplaceableTypes).ToHashSet();
			return world.ActorMap.GetActorsAt(cell)
				.Concat(world.WorldActor.Trait<BuildingInfluence>().GetBuildingsAt(cell))
				.Distinct()
				.Where(a => (!knownOnly || IsKnownTo(player, a)) && !a.TraitsImplementing<Replaceable>().Any(r => !r.IsTraitDisabled && r.Info.Types.Overlaps(replaceable)))
				.OrderBy(a => a.ActorID)
				.FirstOrDefault();
		}

		/// <summary>The first footprint cell blocker among known actors, for reporting why a placement is masked.</summary>
		public static Actor FootprintBlocker(Player player, ActorInfo building, BuildingInfo footprint, CPos cell, bool knownOnly) =>
			footprint.Tiles(cell).Where(player.World.Map.Contains)
				.Select(t => Blocker(player, building, t, knownOnly)).FirstOrDefault(a => a != null);

		/// <summary>Whether starting production of the item on the queue is buildable now and fully affordable.</summary>
		public static bool CanStartProduction(ProductionQueue queue, ActorInfo item, PlayerResources wallet) =>
			queue.BuildableItems().Contains(item) && CanAfford(queue, item, wallet);

		// An ordinary StartProduction order carries the item and actor but no queue type.
		internal static bool CanAfford(ProductionQueue queue, ActorInfo item, PlayerResources wallet) =>
			wallet != null && queue.GetProductionCost(item) <= wallet.GetCashAndResources() && queue.RemainingProductionSlots(item) > 0 &&
			!queue.Actor.TraitsImplementing<ProductionQueue>().Any(q => q != queue && q.BuildableItems().Contains(item));
	}
}
