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
using System.Text.Json.Serialization;

namespace OpenRA.Mods.Common.Traits
{
	public sealed record BotOrderEntry(int Tick, string Order, uint? Subject, bool Queued, string TargetType,
		uint? TargetActor, int? X, int? Y, string TargetString, uint ExtraData)
	{
		public bool EngineAccepts { get; init; }
		public bool MaskLegal { get; init; }
		public string Reason { get; init; }

		[JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
		public BotOrderBlocker Blocker { get; init; }

		// Set when a relay bot issued the order itself instead of withholding it.
		[JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
		public bool? Passthrough { get; init; }

		// Actors of a grouped order without a subject, such as the bot's PowerDown order.
		[JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
		public uint[] Grouped { get; init; }

		public static BotOrderEntry From(Order order, int tick, Func<WPos, CPos> cellContaining)
		{
			var target = order.Target;
			string type;
			uint? actor = null;
			CPos? cell = null;
			switch (target.Type)
			{
				case OpenRA.Traits.TargetType.Actor:
					type = "actor";
					actor = target.Actor.ActorID;
					cell = target.Actor.OccupiesSpace != null ? target.Actor.Location : cellContaining(target.CenterPosition);
					break;
				case OpenRA.Traits.TargetType.FrozenActor:
					type = "frozen";
					actor = target.FrozenActor.ID;
					cell = cellContaining(target.CenterPosition);
					break;
				case OpenRA.Traits.TargetType.Terrain:
					type = "terrain";
					cell = cellContaining(target.CenterPosition);
					break;
				default:
					type = "invalid";
					break;
			}

			return new BotOrderEntry(tick, order.OrderString, order.Subject?.ActorID, order.Queued, type,
				actor, cell?.X, cell?.Y, order.TargetString, order.ExtraData)
			{
				Grouped = order.GroupedActors?.Select(a => a.ActorID).ToArray()
			};
		}
	}

	/// <summary>
	/// Buffers the orders a modular bot queues for a policy shadow in token mode or a relay policy exchange.
	/// Each consumer drains its own buffer, so entries are kept only until the next observation.
	/// </summary>
	sealed class BotOrderCapture
	{
		readonly Player player;
		readonly BotOrderJudge judge;
		readonly List<BotOrderEntry> shadow;
		List<BotOrderEntry> relay;
		HashSet<string> passthrough = [];

		BotOrderCapture(Player player, bool shadow)
		{
			this.player = player;
			judge = new BotOrderJudge(player);
			if (shadow)
				this.shadow = [];
		}

		public static BotOrderCapture Create(Player player) =>
			PolicyTokens.Enabled && Environment.GetEnvironmentVariable(PolicyShadow.PortVariableFor(player)) != null
				? new BotOrderCapture(player, true) : null;

		public static BotOrderCapture EnableRelay(ModularBot bot, Player player)
		{
			var capture = bot.OrderCapture ??= new BotOrderCapture(player, false);
			capture.relay ??= [];

			// Diagnostic: order strings a relay bot still issues to the world, as a comma-separated list.
			var names = Environment.GetEnvironmentVariable("OPENRA_RELAY_PASSTHROUGH") ?? "";
			capture.passthrough = names.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).ToHashSet();
			return capture;
		}

		public void Record(Order order)
		{
			var world = player.World;
			if (world.IsGameOver || !Game.IsScriptedMatch(world))
				return;

			var entry = judge.Judge(BotOrderEntry.From(order, world.WorldTick, world.Map.CellContaining), order);
			if (relay != null && IsPassthrough(order))
				entry = entry with { Passthrough = true };

			shadow?.Add(entry);
			relay?.Add(entry);
		}

		public bool IsPassthrough(Order order) => passthrough.Contains(order.OrderString);

		public BotOrderEntry[] DrainShadow() => Drain(shadow);

		public BotOrderEntry[] DrainRelay() => Drain(relay);

		static BotOrderEntry[] Drain(List<BotOrderEntry> buffer)
		{
			if (buffer == null)
				return [];

			var entries = buffer.ToArray();
			buffer.Clear();
			return entries;
		}
	}
}
