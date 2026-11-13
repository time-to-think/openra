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

using System.Text.Json;

namespace OpenRA.Mods.Common.Traits
{
	public sealed class LlmBotShutdownRequest
	{
		public int Version { get; set; }
		public string SessionId { get; set; }
		public string Operation { get; set; }
	}

	public static class LlmBotShutdown
	{
		public const int MaximumRequestLength = 4096;

		public static bool TryValidate(string json, string sessionId, out string reason)
		{
			reason = null;
			if (string.IsNullOrWhiteSpace(json) || json.Length > MaximumRequestLength)
			{
				reason = "invalid_shutdown_request_size";
				return false;
			}

			try
			{
				var request = JsonSerializer.Deserialize<LlmBotShutdownRequest>(json, LlmBotProtocol.JsonOptions);
				if (request == null || request.Version != 1)
					reason = "unsupported_shutdown_version";
				else if (request.SessionId != sessionId || string.IsNullOrEmpty(sessionId))
					reason = "wrong_shutdown_session";
				else if (request.Operation != "exit")
					reason = "unsupported_shutdown_operation";
			}
			catch (JsonException)
			{
				reason = "invalid_shutdown_json";
			}

			return reason == null;
		}
	}
}
