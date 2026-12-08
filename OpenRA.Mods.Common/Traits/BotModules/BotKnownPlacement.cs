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

using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	[Desc("Native base and unit builder modules place buildings and start production only where the policy masks allow:",
		"placement uses cells the player has explored and blockers it can see or remembers, production must be fully affordable.")]
	[TraitLocation(SystemActors.Player)]
	public sealed class BotKnownPlacementInfo : ConditionalTraitInfo
	{
		public override object Create(ActorInitializer init) { return new BotKnownPlacement(this, init.Self.Owner); }
	}

	public sealed class BotKnownPlacement : ConditionalTrait<BotKnownPlacementInfo>
	{
		readonly Player player;

		public BotKnownPlacement(BotKnownPlacementInfo info, Player player)
			: base(info)
		{
			this.player = player;
		}

		/// <summary>Null when disabled, so callers keep their native check.</summary>
		public static BotKnownPlacement Enabled(BotKnownPlacement trait) => trait is { IsTraitDisabled: false } ? trait : null;

		public bool CanPlace(ActorInfo building, BuildingInfo footprint, CPos cell, bool requireBase) =>
			PolicyPlacement.PlayerKnownCanPlace(player, building, footprint, cell, requireBase);

		public bool CanStartProduction(ProductionQueue queue, ActorInfo item) =>
			PolicyPlacement.CanStartProduction(queue, item, player.PlayerActor.TraitOrDefault<PlayerResources>());
	}
}
