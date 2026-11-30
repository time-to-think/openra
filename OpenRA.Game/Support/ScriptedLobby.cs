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
using OpenRA.Network;

namespace OpenRA
{
	static class ScriptedLobby
	{
		public static List<Order> BuildOrders(MapPreview map, LaunchArguments launch, int controller)
		{
			var orders = new List<Order>();
			if (launch.Spectate)
				orders.Add(Order.Command("spectate"));

			var slots = new HashSet<string>();
			if (launch.Bots != null)
				foreach (var assignment in launch.Bots.Split(','))
				{
					var pair = assignment.Split(':');
					if (pair.Length != 2 || !map.Players.Players.TryGetValue(pair[0], out var slot) ||
						!slot.Playable || !slot.AllowBots || !slots.Add(pair[0]))
						throw new ArgumentException($"Invalid bot slot assignment '{assignment}'.");

					if (!map.PlayerActorInfo.TraitInfos<Traits.IBotInfo>().Any(bot => bot.Type == pair[1]))
						throw new ArgumentException($"Unknown bot type '{pair[1]}'.");

					orders.Add(Order.Command($"slot_bot {pair[0]} {controller} {pair[1]}"));
				}

			orders.Add(Order.Command($"option gamespeed {launch.GameSpeed ?? "default"}"));
			orders.Add(Order.Command($"state {Session.ClientState.Ready}"));
			if (launch.Spectate)
				orders.Add(Order.Command("startgame"));

			return orders;
		}
	}
}
