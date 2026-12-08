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
using OpenRA.Mods.Common.Traits.BotModules.Squads;
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	/// <summary>Read-only label export of the native bot's squad state, sent next to relayed bot orders.</summary>
	public static class PolicySquads
	{
		public sealed record SquadView(int Id, string Type, string State, uint? TargetActor, int? X, int? Y,
			int? ScoutX, int? ScoutY, uint[] Units);

		public sealed record BotSquadsView(SquadView[] Squads, uint[] BasePool);

		/// <summary>Squad labels accompany captured bot orders only, so the field is omitted whenever those are.</summary>
		public static BotSquadsView ForBotOrders(Player player, BotOrderEntry[] botOrders) => botOrders == null ? null : Create(player);

		static BotSquadsView Create(Player player)
		{
			var manager = player.PlayerActor.TraitsImplementing<SquadManagerBotModule>().FirstOrDefault(m => !m.IsTraitDisabled);
			if (manager == null)
				return new BotSquadsView([], []);

			var map = player.World.Map;
			return new BotSquadsView(
				manager.Squads.Where(s => s.IsValid).Select(s => View(s, map.CellContaining)).ToArray(),
				InWorld(manager.BasePool));
		}

		internal static SquadView View(Squad squad, Func<WPos, CPos> cellContaining)
		{
			var valid = squad.Target.Type != TargetType.Invalid;
			var cell = valid ? cellContaining(squad.Target.CenterPosition) : (CPos?)null;
			var scout = SquadScout.ScoutCell(squad);
			return new SquadView(
				squad.Id,
				squad.Type.ToString(),
				squad.FuzzyStateMachine.GetCurrentState()?.GetType().Name,
				valid ? squad.TargetActor?.ActorID : null,
				cell?.X, cell?.Y,
				scout?.X, scout?.Y,
				InWorld(squad.Units));
		}

		static uint[] InWorld(IEnumerable<Actor> actors) =>
			actors.Where(a => a.IsInWorld).Select(a => a.ActorID).Order().ToArray();
	}
}
