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
using NUnit.Framework;
using OpenRA.Mods.Common.Widgets.Logic;
using OpenRA.Network;

namespace OpenRA.Test
{
	[TestFixture]
	sealed class ReplayProgressTest
	{
		static (int ClientId, byte[] Packet) Packet(int client, int frame, params Order[] orders)
		{
			return (client, new OrderPacket(orders).Serialize(frame));
		}

		static IEnumerable<(int ClientId, byte[] Packet)> Frames(int client, int first, int last)
		{
			return Enumerable.Range(first, last - first + 1).Select(f => Packet(client, f));
		}

		static (int ClientId, byte[] Packet) Pause(int client, int frame, bool pause)
		{
			return Packet(client, frame, Order.FromTargetString("PauseGame", pause ? "Pause" : "UnPause", false));
		}

		static (int ClientId, byte[] Packet) Disconnect(int client, int frame)
		{
			byte[] packet = [.. BitConverter.GetBytes(frame), (byte)OrderType.Disconnect, .. BitConverter.GetBytes(client)];
			return (0, packet);
		}

		[Test]
		public void EachRecordedFrameAdvancesOneNetFrameInterval()
		{
			Assert.That(ReplayConnection.CountSimulationTicks(Frames(1, 1, 10), 3), Is.EqualTo(30));
		}

		[Test]
		public void ImmediateAndSyncPacketsDoNotAdvanceTheSimulation()
		{
			var packets = Frames(1, 1, 10)
				.Append(Packet(1, 0, Order.Chat("hello")))
				.Append((1, OrderIO.SerializeSync((50, 1234, 0))));

			Assert.That(ReplayConnection.CountSimulationTicks(packets, 3), Is.EqualTo(30));
		}

		[Test]
		public void PausedFramesAreExcluded()
		{
			// Paused for frames 4, 5 and 6.
			var packets = Frames(1, 1, 3)
				.Append(Pause(1, 4, true))
				.Concat(Frames(1, 5, 6))
				.Append(Pause(1, 7, false))
				.Concat(Frames(1, 8, 10));

			Assert.That(ReplayConnection.CountSimulationTicks(packets, 3), Is.EqualTo(21));
		}

		[Test]
		public void PlaybackStopsAtTheSlowestConnectedClient()
		{
			var packets = Frames(1, 1, 10).Concat(Frames(2, 1, 8));
			Assert.That(ReplayConnection.CountSimulationTicks(packets, 3), Is.EqualTo(24));
		}

		[Test]
		public void DisconnectedClientDoesNotLimitTheLength()
		{
			var packets = Frames(1, 1, 5).Concat(Frames(2, 1, 4)).Append(Disconnect(2, 5)).Concat(Frames(1, 6, 10));
			Assert.That(ReplayConnection.CountSimulationTicks(packets, 3), Is.EqualTo(30));
		}

		[Test]
		public void NoRecordedFramesHaveNoLength()
		{
			Assert.That(ReplayConnection.CountSimulationTicks([], 3), Is.Zero);
		}

		[TestCase(0, 200, 0)]
		[TestCase(50, 200, 25)]
		[TestCase(200, 200, 100)]
		[TestCase(203, 200, 100)]
		[TestCase(5, 0, 0)]
		[TestCase(30000000, 60000000, 50)]
		public void PercentageIsClampedToTheReplayLength(int current, int total, int expected)
		{
			Assert.That(ReplayProgressLogic.Percentage(current, total), Is.EqualTo(expected));
		}

		[TestCase(1500, 15000, 40, "01:00 / 10:00")]
		[TestCase(15003, 15000, 40, "10:00 / 10:00")]
		[TestCase(1500, 0, 40, "01:00 / --:--")]
		public void TimeShowsElapsedAndTotalGameTime(int current, int total, int timestep, string expected)
		{
			Assert.That(ReplayProgressLogic.FormatProgress(current, total, timestep), Is.EqualTo(expected));
		}
	}
}
