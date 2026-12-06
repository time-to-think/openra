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
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	[Desc("Native bot modules only consider enemies that the player can see or remembers under the fog.")]
	[TraitLocation(SystemActors.Player)]
	public sealed class BotVisibleTargetsOnlyInfo : ConditionalTraitInfo
	{
		public override object Create(ActorInitializer init) { return new BotVisibleTargetsOnly(this, init.Self.Owner); }
	}

	public sealed class BotVisibleTargetsOnly : ConditionalTrait<BotVisibleTargetsOnlyInfo>
	{
		readonly Player player;

		// Audit counters keyed by callsite id; allocated only when the fog audit is enabled.
		readonly SortedDictionary<string, BotFogCallsiteCount> callsites =
			Environment.GetEnvironmentVariable("OPENRA_FOG_AUDIT") == "1" ? new(StringComparer.Ordinal) : null;

		public BotVisibleTargetsOnly(BotVisibleTargetsOnlyInfo info, Player player)
			: base(info)
		{
			this.player = player;
		}

		public Player Player => player;

		public IReadOnlyDictionary<string, BotFogCallsiteCount> Callsites => callsites;

		internal void Count(string callsite, bool removed)
		{
			if (callsites == null)
				return;

			if (!callsites.TryGetValue(callsite, out var count))
				callsites[callsite] = count = new BotFogCallsiteCount();

			if (removed)
				count.HiddenRemoved++;
			else
				count.HiddenPassed++;
		}

		/// <summary>True unless the filter is enabled and the enemy actor is neither visible nor remembered.</summary>
		public bool Allows(Actor actor) => IsTraitDisabled || IsKnownEnemyTarget(player, actor);

		public static bool IsKnownEnemyTarget(Player player, Actor actor)
		{
			// Player and world actors have no position; they are never targets.
			if (actor.IsInWorld && actor.OccupiesSpace != null &&
				player.Shroud.IsVisible(actor.CenterPosition) && actor.CanBeViewedByPlayer(player))
				return true;

			var frozen = player.FrozenActorLayer?.FromID(actor.ActorID);
			return frozen != null && frozen.IsValid;
		}
	}
}
