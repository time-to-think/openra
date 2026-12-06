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
using System.IO;
using System.Text.Json;
using System.Text.Json.Serialization;
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	[Desc("Receives orders from a local policy process during scripted matches.")]
	[TraitLocation(SystemActors.Player)]
	public sealed class PolicyBotInfo : TraitInfo, IBotInfo
	{
		[FieldLoader.Require]
		[Desc("Internal id for this bot.")]
		public readonly string Type = null;

		[FieldLoader.Require]
		[FluentReference]
		[Desc("Human-readable name this bot uses.")]
		public readonly string Name = null;

		[Desc("Expose player economy and enable native harvest, production, and placement orders.")]
		public readonly bool EnableEconomy = false;

		string IBotInfo.Type => Type;
		string IBotInfo.Name => Name;

		public override object Create(ActorInitializer init) { return new PolicyBot(this); }
	}

	sealed class PolicyBot : IBot, ITick, INotifyActorDisposing
	{
		readonly PolicyBotInfo info;
		Player player;
		PolicyEconomy economy;
		PolicyConnection connection;
		RejectedPolicyOrder[] rejectedOrders = [];
		int interval;
		bool failed;

		public PolicyBot(PolicyBotInfo info)
		{
			this.info = info;
		}

		IBotInfo IBot.Info => info;
		Player IBot.Player => player;
		string Slot => player.PlayerReference.Name;

		void IBot.Activate(Player p)
		{
			if (p.World.IsReplay)
				return;

			player = p;
			if (info.EnableEconomy)
				economy = new PolicyEconomy(p);

			Game.ScriptedMatchEnding += EndEpisode;
		}

		PolicyConnection Begin() => PolicyConnection.Begin(Slot, $"OPENRA_POLICY_PORT_{Slot}", "OPENRA_POLICY_PORT");

		void IBot.QueueOrder(Order order) => player.World.IssueOrder(order);

		void ITick.Tick(Actor self)
		{
			var world = self.World;
			if (player == null || failed || world.IsGameOver || world.IsLoadingGameSave || !Game.IsScriptedMatch(world))
				return;

			try
			{
				if (interval == 0)
					interval = PolicyConnection.ReadSetting("OPENRA_POLICY_INTERVAL", 2);

				connection ??= Begin();
				var tick = world.WorldTick;
				if (tick % interval != 0)
					return;

				var actors = PolicyObservation.FindActors(player);
				var observation = PolicyObservation.Create(player, connection.Episode, actors, rejectedOrders, economy);
				var orders = connection.Exchange(observation, tick);
				rejectedOrders = PolicyOrders.Apply(this, actors, orders, economy);
			}
			catch (Exception e) when (IsPolicyError(e))
			{
				Fail(e);
			}
		}

		void INotifyActorDisposing.Disposing(Actor self) => Game.ScriptedMatchEnding -= EndEpisode;

		void EndEpisode(World world, string reason)
		{
			if (world != player.World)
				return;

			Game.ScriptedMatchEnding -= EndEpisode;
			if (failed || (connection == null && reason == "error"))
				return;

			try
			{
				connection ??= Begin();
				var finalObservation = economy != null && reason != "error"
					? PolicyObservation.Create(player, connection.Episode, PolicyObservation.FindActors(player), rejectedOrders, economy)
					: null;

				connection.End(new EndFrame(
					"end", DuelPolicyProtocol.Version, Slot, connection.Episode, world.WorldTick,
					reason, Outcome(player), rejectedOrders, finalObservation));
			}
			catch (Exception e) when (IsPolicyError(e))
			{
				Fail(e);
			}
		}

		internal sealed record EndFrame(
			string Kind, int Version, string Slot, int Episode, int Tick, string Reason, string Outcome,
			RejectedPolicyOrder[] RejectedOrders,
			[property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] object FinalObservation);

		internal static string Outcome(Player player) => player.WinState switch
		{
			WinState.Won => "win",
			WinState.Lost => "loss",
			_ => "draw"
		};

		internal static bool IsPolicyError(Exception e) =>
			e is IOException or InvalidDataException or JsonException or System.Net.Sockets.SocketException or OperationCanceledException;

		void Fail(Exception error)
		{
			failed = true;
			connection?.Dispose();
			var detail = error is OperationCanceledException ? "Policy exchange timed out." : error.Message;
			Game.FailScriptedMatch($"External policy for {Slot}: {detail}");
		}
	}
}
