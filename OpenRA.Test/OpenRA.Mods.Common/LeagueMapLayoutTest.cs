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

using System.Linq;
using NUnit.Framework;
using OpenRA.Mods.Common.MapGenerator;

namespace OpenRA.Test
{
	[TestFixture]
	sealed class LeagueMapLayoutTest
	{
		[Test]
		public void OrdersSpawnsClockwiseFromTopLeft()
		{
			CPos[] spawns = [new(80, 83), new(12, 80), new(83, 15), new(15, 12)];
			var ordered = LeagueMapLayout.OrderSpawns(spawns, 96, 96);
			Assert.That(ordered, Is.EqualTo(new CPos[] { new(15, 12), new(83, 15), new(80, 83), new(12, 80) }));
		}

		[Test]
		public void OrdersSpawnsStartingAfterTopLeftDiagonal()
		{
			CPos[] spawns = [new(16, 24), new(71, 16), new(79, 71), new(24, 79)];
			var ordered = LeagueMapLayout.OrderSpawns(spawns, 96, 96);
			Assert.That(ordered, Is.EqualTo(new CPos[] { new(71, 16), new(79, 71), new(24, 79), new(16, 24) }));
		}

		[Test]
		public void SearchOffsetsStartAtOriginAndAreSorted()
		{
			var offsets = LeagueMapLayout.SearchOffsets(3);
			Assert.That(offsets[0], Is.EqualTo(CVec.Zero));
			Assert.That(offsets[1], Is.EqualTo(new CVec(0, -1)));
			Assert.That(offsets.All(o => o.LengthSquared <= 9), Is.True);
		}

		[Test]
		public void ConnectedRespectsWalls()
		{
			bool Open(CPos c) => c.X >= 0 && c.X < 5 && c.Y >= 0 && c.Y < 5;
			bool Walled(CPos c) => Open(c) && c.X != 2;
			bool Gap(CPos c) => Walled(c) || (c.X == 2 && c.Y == 4);

			Assert.That(LeagueMapLayout.Connected(new CPos(0, 0), new CPos(4, 0), Open), Is.True);
			Assert.That(LeagueMapLayout.Connected(new CPos(0, 0), new CPos(4, 0), Walled), Is.False);
			Assert.That(LeagueMapLayout.Connected(new CPos(0, 0), new CPos(4, 0), Gap), Is.True);
		}
	}
}
