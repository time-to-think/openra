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
using System.Text;
using NUnit.Framework;
using OpenRA.Mods.Common.Traits;
using OpenRA.Traits;

namespace OpenRA.Test
{
	[TestFixture]
	sealed class PolicyTokensTest
	{
		[Test]
		public void BinCountsCellsPerThreeByThreeBlockRowMajor()
		{
			var bins = PolicyTokens.Bin(4, 4, (x, y) => true);
			Assert.That(bins, Is.EqualTo((int[])[9, 3, 3, 1]));
			Assert.That(PolicyTokens.BinCount(96), Is.EqualTo(32));

			var row = PolicyTokens.Bin(6, 3, (x, y) => x >= 3 && y == 1);
			Assert.That(row, Is.EqualTo((int[])[0, 3]));
		}

		[Test]
		public void MaskEncodesRowMajorBitsHighFirst()
		{
			// 3x3 with the first, fifth and last cells set: bits 1000 1000 1 -> 0x88, 0x80.
			var mask = PolicyTokens.EncodeMask(3, 3, (x, y) => x == y);
			Assert.That(Convert.FromBase64String(mask), Is.EqualTo((byte[])[0x88, 0x80]));
			Assert.That(Convert.FromBase64String(PolicyTokens.EncodeMask(96, 96, (x, y) => false)), Has.Length.EqualTo(1152));
		}

		[Test]
		public void BotOrderEntrySerializesTerrainAndInvalidTargets()
		{
			static CPos Cell(WPos p) => new(p.X / 1024, p.Y / 1024);
			var move = new Order("AttackMove", null, Target.FromPos(new WPos(5 * 1024 + 512, 7 * 1024 + 512, 0)), true)
			{
				TargetString = "x",
				ExtraData = 3
			};

			var json = Encoding.UTF8.GetString(DuelPolicyProtocol.SerializeFrame(new[]
			{
				BotOrderEntry.From(move, 40, Cell),
				BotOrderEntry.From(new Order("Stop", null, false), 41, Cell)
			}));

			Assert.That(json, Is.EqualTo(
				"[{\"tick\":40,\"order\":\"AttackMove\",\"subject\":null,\"queued\":true,\"targetType\":\"terrain\",\"targetActor\":null," +
				"\"x\":5,\"y\":7,\"targetString\":\"x\",\"extraData\":3,\"engineAccepts\":false,\"maskLegal\":false,\"reason\":null}," +
				"{\"tick\":41,\"order\":\"Stop\",\"subject\":null,\"queued\":false,\"targetType\":\"invalid\",\"targetActor\":null," +
				"\"x\":null,\"y\":null,\"targetString\":null,\"extraData\":0,\"engineAccepts\":false,\"maskLegal\":false,\"reason\":null}]\n"));
		}

		[Test]
		public void MatchResultSerializesTokenAuditOnlyWhenPresent()
		{
			var player = new MatchPlayerResult("Multi0", "normal-fog", "soviet", "won");
			var result = new MatchResult("map", 1, [player], "victory", 10, 1, 0);
			Assert.That(result.Serialize(), Does.Not.Contain("tokenAudit"));

			result = result with { Players = [player with { TokenAudit = new MatchTokenAudit(4, 12, 3, 0) }] };
			Assert.That(result.Serialize(), Does.Contain(
				"\"tokenAudit\":{\"observations\":4,\"enemyTokens\":12,\"frozenTokens\":3,\"violations\":0," +
				"\"enemyViolations\":0,\"frozenViolations\":0,\"placementBlockerOutsideKnowledge\":0,\"samples\":[]}"));

			var sample = new MatchTokenSample(9, "frozen", "fact", "Multi1", 3, 4) { FootprintAnyVisible = true, Explored = true };
			result = result with { Players = [player with { TokenAudit = new MatchTokenAudit(1, 0, 1, 1) { FrozenViolations = 1, Samples = [sample] } }] };
			Assert.That(result.Serialize(), Does.Contain(
				"\"samples\":[{\"tick\":9,\"kind\":\"frozen\",\"actorType\":\"fact\",\"owner\":\"Multi1\",\"cellX\":3,\"cellY\":4," +
				"\"reportedCellVisible\":false,\"centerCellVisible\":null,\"anyOccupiedCellVisible\":null,\"footprintAnyVisible\":true," +
				"\"frozenVisibleFlag\":null,\"actorCurrentlyVisible\":null,\"explored\":true,\"airborne\":null}]"));
		}
	}
}
