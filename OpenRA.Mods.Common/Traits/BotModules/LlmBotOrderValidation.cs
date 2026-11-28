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
	public readonly record struct LlmBotActorState(uint Id, bool Available, bool Owned, bool HasPosition);

	public static class LlmBotOrderValidation
	{
		public static bool TrySelectActors(LlmBotAction action, LlmBotActorState[] candidates,
			out uint[] selected, out string reason)
		{
			selected = [];
			reason = null;
			var canSkipStale = action.ActorIds.Length > 0 && action.Kind is "move" or "attack_move" or "stop";
			if (!canSkipStale && candidates.Any(a => !a.Available))
			{
				reason = "invalid_or_unowned_actor";
				return false;
			}

			var available = candidates.Where(a => a.Available).ToArray();
			if (available.Length == 0 || available.Any(a => !a.Owned || !a.HasPosition))
			{
				reason = "invalid_or_unowned_actor";
				return false;
			}

			selected = available.Select(a => a.Id).Distinct().ToArray();
			if (available.Length < candidates.Length)
				reason = "accepted_with_stale_units_skipped";
			return true;
		}
	}
}
