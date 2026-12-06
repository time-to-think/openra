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
using System.Reflection;
using NUnit.Framework;
using OpenRA.Mods.Common.Traits;

namespace OpenRA.Test
{
	[TestFixture]
	sealed class SquadScoutTest
	{
		// The helper is internal to the mod assembly, so it is accessed by name.
		static readonly MethodInfo ChooseSpawnMethod = typeof(SlotMapActorsInfo).Assembly
			.GetType("OpenRA.Mods.Common.Traits.BotModules.Squads.SquadScout", true)
			.GetMethod("ChooseSpawn", BindingFlags.Static | BindingFlags.NonPublic);

		static readonly CPos[] Spawns = [new(10, 10), new(50, 10), new(10, 50), new(50, 50)];

		static CPos? ChooseSpawn(CPos from, Func<CPos, bool> explored, Func<CPos, bool> visible) =>
			(CPos?)ChooseSpawnMethod.Invoke(null, [Spawns, new CPos(11, 11), from, explored, visible]);

		[Test]
		public void PicksNearestUnexploredSpawnExceptHome()
		{
			Assert.That(ChooseSpawn(new CPos(12, 12), _ => false, _ => false), Is.EqualTo(new CPos(50, 10)).Or.EqualTo(new CPos(10, 50)));
			Assert.That(ChooseSpawn(new CPos(12, 40), _ => false, _ => false), Is.EqualTo(new CPos(10, 50)));
			Assert.That(ChooseSpawn(new CPos(12, 40), c => c == new CPos(10, 50), _ => false), Is.EqualTo(new CPos(50, 50)));
		}

		[Test]
		public void FallsBackToSpawnsOutOfSight()
		{
			Assert.That(ChooseSpawn(new CPos(12, 40), _ => true, c => c == new CPos(10, 50)), Is.EqualTo(new CPos(50, 50)));
			Assert.That(ChooseSpawn(new CPos(12, 40), _ => true, _ => true), Is.Null);
		}
	}
}
