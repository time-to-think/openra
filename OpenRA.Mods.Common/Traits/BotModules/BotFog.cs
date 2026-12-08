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
	/// <summary>
	/// Routes enemy actor enumerations of native bot modules through the fog filter and counts, per callsite,
	/// the hidden enemies it removed or let through. Bots without an enabled filter are unaffected.
	/// </summary>
	public static class BotFog
	{
		public enum Verdict { Pass, Remove, PassHidden }

		/// <summary>Callsites filtered since the original fog filter; legacy mode passes them through unfiltered.</summary>
		public static readonly bool Legacy = Environment.GetEnvironmentVariable("OPENRA_BOT_FOG_LEGACY") == "1";

		/// <summary>
		/// Decides an actor: non-enemies and visible or remembered (frozen) enemies pass; other enemies are removed,
		/// unless the callsite is exempt in legacy mode.
		/// </summary>
		public static Verdict Classify(bool isEnemy, bool known, bool legacyExempt) =>
			!isEnemy || known ? Verdict.Pass : legacyExempt ? Verdict.PassHidden : Verdict.Remove;

		public static bool Allows(BotVisibleTargetsOnly filter, string callsite, Actor actor, bool newCallsite = false)
		{
			if (filter == null || filter.IsTraitDisabled || actor == null)
				return true;

			var player = filter.Player;
			var isEnemy = actor.Owner != null && player.RelationshipWith(actor.Owner) == PlayerRelationship.Enemy;
			var verdict = Classify(isEnemy, !isEnemy || BotVisibleTargetsOnly.IsKnownEnemyTarget(player, actor), newCallsite && Legacy);
			if (verdict != Verdict.Pass)
				filter.Count(callsite, verdict == Verdict.Remove);

			return verdict != Verdict.Remove;
		}

		/// <summary>
		/// Passes actors the player can see and hidden enemies only while the player still remembers them as a valid
		/// frozen actor; other hidden enemies are removed.
		/// </summary>
		public static IEnumerable<Actor> VisibleOrFrozen(BotVisibleTargetsOnly filter, string callsite, IEnumerable<Actor> actors, bool newCallsite = false)
		{
			if (filter == null || filter.IsTraitDisabled)
				return actors;

			return actors.Where(a => Allows(filter, callsite, a, newCallsite));
		}
	}

	/// <summary>Hidden non-frozen enemies seen by one callsite: removed by the filter, or passed through it.</summary>
	public sealed class BotFogCallsiteCount
	{
		public int HiddenRemoved;
		public int HiddenPassed;
	}
}
