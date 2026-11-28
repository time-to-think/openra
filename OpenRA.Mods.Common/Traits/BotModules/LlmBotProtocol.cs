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
using System.Text.Json;

namespace OpenRA.Mods.Common.Traits
{
	public sealed class LlmBotCommand
	{
		public int Version { get; set; }
		public string SessionId { get; set; }
		public int ObservedTick { get; set; }
		public long Sequence { get; set; }
		public LlmBotAction[] Actions { get; set; } = [];
		public LlmBotContribution[] Collaboration { get; set; } = [];
	}

	public sealed class LlmBotAction
	{
		public string Kind { get; set; }
		public uint ActorId { get; set; }
		public uint[] ActorIds { get; set; } = [];
		public string UnitType { get; set; }
		public uint TargetId { get; set; }
		public int? X { get; set; }
		public int? Y { get; set; }
	}

	public sealed class LlmBotContribution
	{
		public string Role { get; set; }
		public string Model { get; set; }
		public string Summary { get; set; }
	}

	public static class LlmBotProtocol
	{
		public const int MaximumCommandLength = 1048576;
		public const int MaximumAgeTicks = 2500;
		public static readonly JsonSerializerOptions JsonOptions = new()
		{
			PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
			MaxDepth = 16
		};

		public static string Serialize(object value)
		{
			return JsonSerializer.Serialize(value, JsonOptions);
		}

		public static bool TryRead(string json, string sessionId, int tick, long lastSequence,
			out LlmBotCommand command, out string reason)
		{
			command = null;
			reason = null;
			if (string.IsNullOrWhiteSpace(json) || json.Length > MaximumCommandLength)
				reason = "empty_or_oversized_command";
			else
			{
				try
				{
					command = JsonSerializer.Deserialize<LlmBotCommand>(json, JsonOptions);
				}
				catch (JsonException)
				{
					reason = "invalid_json";
				}
			}

			if (reason != null)
				return false;
			if (command == null || command.Version != 1)
				reason = "unsupported_version";
			else if (!string.Equals(command.SessionId, sessionId, StringComparison.Ordinal))
				reason = "wrong_session";
			else if (command.Sequence <= lastSequence || command.Sequence <= 0)
				reason = "duplicate_or_out_of_order";
			else if (command.ObservedTick < 0 || command.ObservedTick > tick ||
				(long)tick - command.ObservedTick > MaximumAgeTicks)
				reason = "stale_or_future_observation";
			else if (command.Actions == null || command.Actions.Length > 8)
				reason = "invalid_action_count";
			else if (command.Collaboration == null || command.Collaboration.Length > 8)
				reason = "invalid_collaboration_count";
			else
			{
				foreach (var action in command.Actions)
					if (action == null || action.ActorIds == null || action.ActorIds.Length > 64 ||
						string.IsNullOrEmpty(action.Kind) || action.Kind.Length > 32 ||
						(action.UnitType?.Length ?? 0) > 128 || action.X is < -2048 or > 2047 || action.Y is < -2048 or > 2047)
						reason = "invalid_action";
				foreach (var contribution in command.Collaboration)
					if (contribution == null || (contribution.Summary?.Length ?? 0) > 4096 ||
						(contribution.Model?.Length ?? 0) > 256 || (contribution.Role?.Length ?? 0) > 64)
						reason = "invalid_collaboration";
			}

			return reason == null;
		}
	}
}
