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
using System.Net;
using System.Net.Sockets;
using System.Threading;

namespace OpenRA.Mods.Common.Traits
{
	sealed class PolicyConnection : IDisposable
	{
		const int MaxLineBytes = 64 * 1024;

		static readonly Dictionary<string, PolicyConnection> Connections = [];

		readonly TcpClient client = new(AddressFamily.InterNetwork) { NoDelay = true };
		readonly byte[] receiveBuffer = new byte[4096];
		readonly int timeout;
		NetworkStream stream;
		int offset;
		int available;

		public int Episode { get; private set; }

		static PolicyConnection()
		{
			AppDomain.CurrentDomain.ProcessExit += (_, _) =>
			{
				foreach (var connection in Connections.Values)
					connection.Dispose();
			};
		}

		PolicyConnection(int timeout)
		{
			this.timeout = timeout;
		}

		internal static int ReadSetting(string name, int fallback, int maximum = int.MaxValue)
		{
			var value = Environment.GetEnvironmentVariable(name);
			if (value == null)
				return fallback;

			if (!int.TryParse(value, out var parsed) || parsed < 1 || parsed > maximum)
				throw new InvalidDataException($"Invalid value for {name} (expected 1 through {maximum}).");

			return parsed;
		}

		public static PolicyConnection Begin(string slot)
		{
			if (!Connections.TryGetValue(slot, out var connection))
			{
				var port = ReadSetting($"OPENRA_POLICY_PORT_{slot}", 0, 65535);
				if (port == 0)
					port = ReadSetting("OPENRA_POLICY_PORT", 0, 65535);
				if (port == 0)
					throw new InvalidDataException($"Set OPENRA_POLICY_PORT_{slot} or OPENRA_POLICY_PORT.");

				var timeout = ReadSetting("OPENRA_POLICY_TIMEOUT_MS", 5000);
				connection = new PolicyConnection(timeout);
				using var deadline = new CancellationTokenSource(timeout);
				try
				{
					connection.client.ConnectAsync(IPAddress.Loopback, port, deadline.Token).AsTask().GetAwaiter().GetResult();
					connection.stream = connection.client.GetStream();
				}
				catch
				{
					connection.Dispose();
					throw;
				}

				Connections.Add(slot, connection);
			}

			connection.Episode++;
			return connection;
		}

		public DuelPolicyOrder[] Exchange(object observation, int tick)
		{
			using var deadline = new CancellationTokenSource(timeout);
			Write(observation, deadline.Token);
			return DuelPolicyProtocol.ParseAction(ReadLine(deadline.Token), Episode, tick);
		}

		public void End(object message)
		{
			using var deadline = new CancellationTokenSource(timeout);
			Write(message, deadline.Token);
		}

		public void Dispose() => client.Dispose();

		void Write(object message, CancellationToken token) =>
			stream.WriteAsync(DuelPolicyProtocol.SerializeFrame(message).AsMemory(), token).AsTask().GetAwaiter().GetResult();

		byte[] ReadLine(CancellationToken token)
		{
			using var line = new MemoryStream();
			while (true)
			{
				token.ThrowIfCancellationRequested();
				if (available == 0)
				{
					offset = 0;
					available = stream.ReadAsync(receiveBuffer.AsMemory(), token).AsTask().GetAwaiter().GetResult();
					if (available == 0)
						throw new EndOfStreamException("Policy disconnected while waiting for an action.");
				}

				var newline = Array.IndexOf(receiveBuffer, (byte)'\n', offset, available);
				var count = newline < 0 ? available : newline - offset;
				if (line.Length + count > MaxLineBytes)
					throw new InvalidDataException("Policy action exceeds 65536 bytes.");

				line.Write(receiveBuffer, offset, count);
				offset += count;
				available -= count;
				if (newline >= 0)
				{
					offset++;
					available--;
					return line.ToArray();
				}
			}
		}
	}
}
