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
using System.Text;

namespace OpenRA.Mods.Common.Traits
{
	public sealed class LlmBotExchange
	{
		public string Command;
		public string Error;
		public string ShutdownRequest;
		public bool StatePublished;
		public string[] UnwrittenEvidence = [];
		public long? EvidenceRecoveryPosition;
	}

	public static class LlmBotTransport
	{
		// Only immutable strings cross into the worker. No World or Actor access is allowed here.
		public static LlmBotExchange Exchange(string directory, string state, string[] evidence,
			long? recoveryPosition = null, bool readShutdown = false)
		{
			var result = new LlmBotExchange { UnwrittenEvidence = evidence, EvidenceRecoveryPosition = recoveryPosition };
			try
			{
				Directory.CreateDirectory(directory);
				if (evidence.Length > 0 || recoveryPosition.HasValue)
				{
					using var stream = new FileStream(Path.Combine(directory, "evidence.jsonl"),
						FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.Read);

					// A failed write may leave part of the batch on disk. Remove it before retrying.
					if (recoveryPosition.HasValue)
						stream.SetLength(Math.Min(stream.Length, recoveryPosition.Value));
					stream.Position = stream.Length;
					result.EvidenceRecoveryPosition = stream.Position;
					if (evidence.Length > 0)
						stream.Write(Encoding.UTF8.GetBytes(string.Join("\n", evidence) + "\n"));
					stream.Flush();
					result.UnwrittenEvidence = [];
					result.EvidenceRecoveryPosition = null;
				}

				var path = Path.Combine(directory, "state.json");
				var temporaryPath = path + ".tmp";
				File.WriteAllText(temporaryPath, state);
				File.Move(temporaryPath, path, true);
				result.StatePublished = true;
				var commandPath = Path.Combine(directory, "command.json");
				if (File.Exists(commandPath))
				{
					if (new FileInfo(commandPath).Length > LlmBotProtocol.MaximumCommandLength)
						result.Error = "command_file_too_large";
					else
						result.Command = File.ReadAllText(commandPath);
				}

				var shutdownPath = Path.Combine(directory, "shutdown.json");
				if (readShutdown && File.Exists(shutdownPath))
				{
					if (new FileInfo(shutdownPath).Length > LlmBotShutdown.MaximumRequestLength)
						result.Error = "shutdown_file_too_large";
					else
						result.ShutdownRequest = File.ReadAllText(shutdownPath);
				}
			}
			catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException or NotSupportedException)
			{
				result.Error = ex.Message;
			}

			return result;
		}
	}
}
