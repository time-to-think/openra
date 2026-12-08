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
using System.Linq;
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	[Desc("Streams policy observations for this player to a local observer process during scripted matches.",
		"Inactive unless OPENRA_SHADOW_PORT_<slot> is set. The observer must never answer with orders.")]
	[TraitLocation(SystemActors.Player)]
	public sealed class PolicyShadowInfo : TraitInfo
	{
		public override object Create(ActorInitializer init) { return new PolicyShadow(); }
	}

	sealed class PolicyShadow : INotifyCreated, ITick, INotifyActorDisposing
	{
		Player player;
		PolicyEconomy economy;
		PolicyConnection connection;
		BotOrderCapture capture;
		bool captureResolved;
		int interval;
		bool failed;

		string Slot => player.PlayerReference.Name;
		string PortVariable => PortVariableFor(player);

		internal static string PortVariableFor(Player player) => $"OPENRA_SHADOW_PORT_{player.PlayerReference.Name}";

		void INotifyCreated.Created(Actor self)
		{
			var owner = self.Owner;
			if (self.World.IsReplay || owner.PlayerReference == null)
				return;

			player = owner;
			if (Environment.GetEnvironmentVariable(PortVariable) == null)
			{
				player = null;
				return;
			}

			economy = new PolicyEconomy(player);
			Game.ScriptedMatchEnding += EndEpisode;
		}

		PolicyConnection Begin() => PolicyConnection.Begin($"shadow:{Slot}", PortVariable);

		void ITick.Tick(Actor self)
		{
			var world = self.World;
			if (player == null || failed || world.IsGameOver || world.IsLoadingGameSave || !Game.IsScriptedMatch(world))
				return;

			try
			{
				if (interval == 0)
					interval = PolicyConnection.ReadSetting("OPENRA_SHADOW_INTERVAL", 16);

				connection ??= Begin();
				var tick = world.WorldTick;
				if (tick % interval != 0)
					return;

				var observation = PolicyObservation.Create(player, connection.Episode, PolicyObservation.FindActors(player), [], economy, BotOrders());
				if (connection.Exchange(observation, tick).Length > 0)
				{
					failed = true;
					Game.FailScriptedMatch($"Shadow policy for {Slot} issued orders.");
				}
			}
			catch (Exception e) when (PolicyExchange.IsPolicyError(e))
			{
				Fail(e);
			}
		}

		// In token mode every observation carries the orders the player's modular bot queued since the previous one.
		BotOrderEntry[] BotOrders()
		{
			if (!PolicyTokens.Enabled)
				return null;

			if (!captureResolved)
			{
				captureResolved = true;
				capture = player.PlayerActor.TraitsImplementing<ModularBot>().Select(b => b.OrderCapture).FirstOrDefault(c => c != null);
			}

			return capture?.DrainShadow() ?? [];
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
				var finalObservation = reason != "error"
					? PolicyObservation.Create(player, connection.Episode, PolicyObservation.FindActors(player), [], economy, BotOrders())
					: null;

				connection.End(new PolicyExchange.EndFrame(
					"end", DuelPolicyProtocol.Version, Slot, connection.Episode, world.WorldTick,
					reason, PolicyExchange.Outcome(player), [], finalObservation));
			}
			catch (Exception e) when (PolicyExchange.IsPolicyError(e))
			{
				Fail(e);
			}
		}

		void Fail(Exception error)
		{
			failed = true;
			connection?.Dispose();
			var detail = error is OperationCanceledException ? "Shadow exchange timed out." : error.Message;
			Game.FailScriptedMatch($"Shadow policy for {Slot}: {detail}");
		}
	}
}
