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
using NUnit.Framework;
using OpenRA.Mods.Common.Traits;

namespace OpenRA.Test
{
	[TestFixture]
	[NonParallelizable]
	sealed class PolicyBlindTest
	{
		const string Tokens = "OPENRA_POLICY_TOKENS";
		const string BlindFlag = "OPENRA_POLICY_BLIND";

		string tokens;
		string blind;

		[SetUp]
		public void SaveEnvironment()
		{
			tokens = Environment.GetEnvironmentVariable(Tokens);
			blind = Environment.GetEnvironmentVariable(BlindFlag);
		}

		[TearDown]
		public void RestoreEnvironment()
		{
			Environment.SetEnvironmentVariable(Tokens, tokens);
			Environment.SetEnvironmentVariable(BlindFlag, blind);
		}

		[TestCase("1", "1", true)]
		[TestCase("1", null, false)]
		[TestCase("1", "0", false)]
		[TestCase("1", "true", false)]
		[TestCase(null, "1", false)]
		[TestCase("0", "1", false)]
		public void BlindNeedsBothFlags(string tokensValue, string blindValue, bool expected)
		{
			Environment.SetEnvironmentVariable(Tokens, tokensValue);
			Environment.SetEnvironmentVariable(BlindFlag, blindValue);
			Assert.That(PolicyTokens.Blind, Is.EqualTo(expected));
		}

		// A 9x3 map of three bins: visible, explored under fog, and never explored.
		static GridView Grid(bool blind, Func<CPos, bool> hasResource, Func<CPos, bool> passable) =>
			PolicyTokens.Grid(9, 3, (x, y) => new CPos(x, y), blind, c => c.X < 6, c => c.X < 3, hasResource, passable);

		[Test]
		public void BlindGridCountsLiveStateInVisibleCellsOnly()
		{
			var grid = Grid(true, c => true, c => true);
			Assert.That(grid.Resources, Is.EqualTo((int[])[9, 0, 0]));
			Assert.That(grid.Passable, Is.EqualTo((int[])[9, 0, 0]));
			Assert.That(grid.Explored, Is.EqualTo((int[])[9, 9, 0]));
			Assert.That(grid.Visible, Is.EqualTo((int[])[9, 0, 0]));
		}

		[Test]
		public void BlindGridNeverReadsHiddenCells()
		{
			var read = new List<CPos>();
			bool Live(CPos cell)
			{
				read.Add(cell);
				return true;
			}

			Grid(true, Live, Live);
			Assert.That(read, Is.Not.Empty);
			Assert.That(read, Has.All.Matches<CPos>(c => c.X < 3));
		}

		[Test]
		public void BlindGridStillFollowsVisibleChanges()
		{
			var grid = Grid(true, c => c.X == 0, c => c.Y != 0);
			Assert.That(grid.Resources, Is.EqualTo((int[])[3, 0, 0]));
			Assert.That(grid.Passable, Is.EqualTo((int[])[6, 0, 0]));
		}

		[Test]
		public void OrdinaryTokenGridIsUnchanged()
		{
			var grid = Grid(false, c => true, c => true);
			Assert.That(grid.Resources, Is.EqualTo((int[])[9, 9, 0]));
			Assert.That(grid.Passable, Is.EqualTo((int[])[9, 9, 9]));
		}

		[TestCase(true, 2, true)]
		[TestCase(true, 3, false)]
		[TestCase(false, 3, true)]
		public void BlindPlacementNeedsEveryFootprintCellVisible(bool blindMode, int lastX, bool expected)
		{
			CPos[] footprint = [new(1, 0), new(lastX, 0)];
			Assert.That(PolicyTokens.MayReadFootprint(blindMode, footprint, c => c.X < 3), Is.EqualTo(expected));
		}

		[Test]
		public void BlindChoiceDoesNotReportMissingPath()
		{
			Assert.That(PolicyTokens.PathChoice(true, null, () => "known"), Is.EqualTo("known"));
			Assert.That(PolicyTokens.PathChoice(true, "near", () => "known"), Is.EqualTo("near"));
			Assert.That(PolicyTokens.PathChoice<string>(true, null, () => null), Is.Null);
		}

		[Test]
		public void OrdinaryChoiceNeedsPath()
		{
			Assert.That(PolicyTokens.PathChoice(false, null, () => "known"), Is.Null);
		}
	}
}
