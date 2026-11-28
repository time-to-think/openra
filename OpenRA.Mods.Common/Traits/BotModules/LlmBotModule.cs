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
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using OpenRA.Graphics;
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	[TraitLocation(SystemActors.Player)]
	[Desc("Exposes observed game state and accepts external LLM decisions through normal bot orders.")]
	public sealed class LlmBotModuleInfo : ConditionalTraitInfo
	{
		[Desc("Interval between snapshots in simulation ticks.")]
		public readonly int SnapshotInterval = 25;

		public override object Create(ActorInitializer init) { return new LlmBotModule(this); }
	}

	public sealed class LlmBotModule : ConditionalTrait<LlmBotModuleInfo>, IBotTick, ITickRender
	{
		readonly List<string> evidence = [];
		Task<LlmBotExchange> exchange;
		string sessionId;
		string directory;
		string previousCommand;
		string previousError;
		string previousShutdown;
		IBot activeBot;
		bool allowShutdown;
		bool shutdownPending;
		bool exitScheduled;
		long nextPausedPoll;
		long lastSequence;
		long eventSequence;
		long? evidenceRecoveryPosition;
		int nextSnapshotTick;
		int nextFullObservationTick;

		public LlmBotModule(LlmBotModuleInfo info)
			: base(info) { }

		void IBotTick.BotTick(IBot bot)
		{
			activeBot = bot;
			TickBridge(bot);
		}

		void ITickRender.TickRender(WorldRenderer wr, Actor self)
		{
			if (allowShutdown && activeBot != null && !IsTraitDisabled && self.World.Paused)
				TickBridge(activeBot);
		}

		void TickBridge(IBot bot)
		{
			var player = bot.Player;
			var world = player.World;
			if (exitScheduled || !Game.IsHost || world.IsReplay || world.IsLoadingGameSave || !Game.IsCurrentWorld(world))
				return;
			if (world.Paused && Environment.TickCount64 < nextPausedPoll)
				return;
			nextPausedPoll = Environment.TickCount64 + 250;
			if (sessionId == null)
			{
				sessionId = Guid.NewGuid().ToString("N");
				allowShutdown = Environment.GetEnvironmentVariable("OPENRA_LLM_ALLOW_SHUTDOWN") == "1";
				var root = Environment.GetEnvironmentVariable("OPENRA_LLM_DIR");
				if (string.IsNullOrWhiteSpace(root))
					root = Path.Combine(Platform.SupportDir, "llm-live");
				var safePlayer = string.Concat(player.InternalName.Where(c => char.IsLetterOrDigit(c) || c == '_' || c == '-'));
				directory = Path.Combine(root, string.IsNullOrEmpty(safePlayer) ? "player" : safePlayer);
				Record(new
				{
					@event = "session_started",
					session_id = sessionId,
					player = player.InternalName,
					tick = world.WorldTick,
					transport = "file",
					version = 1
				});
			}

			if (exchange != null)
			{
				if (!exchange.IsCompleted)
					return;
				var result = exchange.GetAwaiter().GetResult();
				exchange = null;
				evidence.InsertRange(0, result.UnwrittenEvidence);
				evidenceRecoveryPosition = result.EvidenceRecoveryPosition;
				if (shutdownPending && result.StatePublished && evidence.Count == 0)
				{
					exitScheduled = true;
					Game.RunAfterTick(() =>
					{
						if (Game.IsCurrentWorld(world))
							Game.Exit();
					});
					return;
				}

				if (result.Error != null && result.Error != previousError)
				{
					Record(new { @event = "transport_error", tick = world.WorldTick, reason = result.Error });
					Log.Write("debug", "LLM bridge: " + result.Error);
				}

				previousError = result.Error;
				if (allowShutdown && !shutdownPending && result.ShutdownRequest != null && result.ShutdownRequest != previousShutdown)
				{
					previousShutdown = result.ShutdownRequest;
					shutdownPending = LlmBotShutdown.TryValidate(previousShutdown, sessionId, out var reason);
					Record(new { @event = shutdownPending ? "shutdown_requested" : "shutdown_rejected", tick = world.WorldTick, reason });
					if (shutdownPending)
						nextSnapshotTick = nextFullObservationTick = 0;
				}

				if (!shutdownPending && !world.Paused && result.Command != null && result.Command != previousCommand)
				{
					previousCommand = result.Command;
					ApplyCommand(bot, result.Command);
				}
			}

			if (!world.Paused && world.WorldTick < nextSnapshotTick)
				return;
			nextSnapshotTick = world.WorldTick + Math.Max(1, Info.SnapshotInterval);
			if (!shutdownPending && !world.Paused)
				LlmBotPlacement.PlaceCompleted(bot, Record);
			var snapshot = LlmBotSnapshot.Capture(player, sessionId, lastSequence);
			using var document = JsonDocument.Parse(snapshot);
			var state = document.RootElement;
			Record(new
			{
				@event = "observation_summary",
				session_id = sessionId,
				tick = world.WorldTick,
				cash = state.GetProperty("cash").GetInt32(),
				last_sequence = lastSequence,
				owned_unit_count = state.GetProperty("owned_unit_count").GetInt32(),
				owned_building_count = state.GetProperty("owned_building_count").GetInt32(),
				owned_types = state.GetProperty("owned_types")
			});
			if (world.WorldTick >= nextFullObservationTick)
			{
				nextFullObservationTick = world.WorldTick + 125;
				Record(new { @event = "observation", session_id = sessionId, tick = world.WorldTick, state = snapshot });
			}

			var events = evidence.ToArray();
			evidence.Clear();
			var outputDirectory = directory;
			var recoveryPosition = evidenceRecoveryPosition;
			var readShutdown = allowShutdown;
			exchange = Task.Run(() => LlmBotTransport.Exchange(outputDirectory, snapshot, events, recoveryPosition, readShutdown));
		}

		void ApplyCommand(IBot bot, string json)
		{
			var tick = bot.Player.World.WorldTick;
			if (!LlmBotProtocol.TryRead(json, sessionId, tick, lastSequence, out var command, out var reason))
			{
				Record(new { @event = "command_rejected", tick, reason, sequence = command?.Sequence });
				return;
			}

			lastSequence = command.Sequence;
			Record(new
			{
				@event = "collaboration_received",
				session_id = sessionId,
				tick,
				sequence = command.Sequence,
				observed_tick = command.ObservedTick,
				collaboration = command.Collaboration
			});
			var usedQueues = new HashSet<string>();
			foreach (var action in command.Actions)
			{
				var accepted = LlmBotOrders.Apply(bot, action, usedQueues, out var appliedActorIds, out reason);
				Record(new
				{
					@event = accepted ? "order_issued" : "order_rejected",
					session_id = sessionId,
					tick,
					sequence = command.Sequence,
					observed_tick = command.ObservedTick,
					action,
					applied_actor_ids = appliedActorIds,
					reason
				});
			}
		}

		void Record(object value)
		{
			var fields = JsonSerializer.SerializeToElement(value, LlmBotProtocol.JsonOptions)
				.EnumerateObject().ToDictionary(p => p.Name, p => (object)p.Value);
			fields["session_id"] = sessionId;
			fields["event_id"] = ++eventSequence;
			evidence.Add(LlmBotProtocol.Serialize(fields));
		}
	}
}
