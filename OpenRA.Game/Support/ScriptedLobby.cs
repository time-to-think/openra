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
	public static class ScriptedLobby
	{
		public static Session Restore(string initialLobby, int seed)
		{
			var lobby = Session.Deserialize(initialLobby, "scripted lobby");
			lobby.GlobalSettings.RandomSeed = seed;
			return lobby;
		}

		public static List<Order> BuildOrders(LaunchArguments launch, int controller, IEnumerable<string> botSlots, IEnumerable<string> botTypes,
			IEnumerable<string> factions = null)
		{
			var orders = new List<Order>();
			if (launch.Spectate)
				orders.Add(Order.Command("spectate"));

			var slots = new HashSet<string>();
			if (launch.Bots != null)
				foreach (var assignment in launch.Bots.Split(','))
				{
					var pair = assignment.Split(':');
					if (pair.Length is < 2 or > 3 || !botSlots.Contains(pair[0]) || !slots.Add(pair[0]))
						throw new ArgumentException($"Invalid bot slot assignment '{assignment}'.");

					if (!botTypes.Contains(pair[1]))
						throw new ArgumentException($"Unknown bot type '{pair[1]}'.");

					if (pair.Length == 3 && (factions == null || !factions.Contains(pair[2])))
						throw new ArgumentException($"Unknown faction '{pair[2]}'.");

					var faction = pair.Length == 3 ? $" {pair[2]}" : "";
					orders.Add(Order.Command($"slot_bot {pair[0]} {controller} {pair[1]}{faction}"));
				}

			orders.Add(Order.Command($"option gamespeed {launch.GameSpeed ?? "default"}"));
			orders.Add(Order.Command($"state {Session.ClientState.Ready}"));
			if (launch.Spectate)
				orders.Add(Order.Command("startgame"));

			return orders;
		}
	}
}
