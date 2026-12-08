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

namespace OpenRA.Mods.Common.Traits
{
	/// <summary>Runs the policy observation/action exchange and end frame for one player slot.</summary>
	sealed class PolicyExchange
	{
		readonly Player player;
		readonly PolicyEconomy economy;
		readonly Action<Order> issue;
		readonly Func<BotOrderEntry[]> botOrders;
		PolicyConnection connection;
		RejectedPolicyOrder[] rejectedOrders = [];
		int interval;
		bool failed;

		public PolicyExchange(Player player, bool enableEconomy, Action<Order> issue, Func<BotOrderEntry[]> botOrders = null)
		{
			this.player = player;
			this.issue = issue;
			this.botOrders = botOrders;
			if (enableEconomy)
				economy = new PolicyEconomy(player);

			Game.ScriptedMatchEnding += EndEpisode;
		}

		string Slot => player.PlayerReference.Name;

		PolicyConnection Begin() => PolicyConnection.Begin(Slot, $"OPENRA_POLICY_PORT_{Slot}", "OPENRA_POLICY_PORT");

		public void Tick(World world)
		{
			if (failed || world.IsGameOver || world.IsLoadingGameSave || !Game.IsScriptedMatch(world))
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
				var observation = PolicyObservation.Create(player, connection.Episode, actors, rejectedOrders, economy, botOrders?.Invoke());
				var orders = connection.Exchange(observation, tick);
				rejectedOrders = PolicyOrders.Apply(player, issue, actors, orders, economy);
			}
			catch (Exception e) when (IsPolicyError(e))
			{
				Fail(e);
			}
		}

		public void Detach() => Game.ScriptedMatchEnding -= EndEpisode;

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
					? PolicyObservation.Create(player, connection.Episode, PolicyObservation.FindActors(player), rejectedOrders, economy, botOrders?.Invoke())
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
