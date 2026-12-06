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
		int interval;
		bool failed;

		string Slot => player.PlayerReference.Name;
		string PortVariable => $"OPENRA_SHADOW_PORT_{Slot}";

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

				var observation = PolicyObservation.Create(player, connection.Episode, PolicyObservation.FindActors(player), [], economy);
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
					? PolicyObservation.Create(player, connection.Episode, PolicyObservation.FindActors(player), [], economy)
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
