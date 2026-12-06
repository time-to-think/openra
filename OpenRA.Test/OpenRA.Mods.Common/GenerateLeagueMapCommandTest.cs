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
using NUnit.Framework;
using OpenRA.Mods.Common.Traits;

namespace OpenRA.Test
{
	[TestFixture]
	sealed class GenerateLeagueMapCommandTest
	{
		static IUtilityCommand Command()
		{
			// The command is internal to the mod assembly, so it is created by name.
			var type = typeof(SlotMapActorsInfo).Assembly.GetType("OpenRA.Mods.Common.UtilityCommands.GenerateLeagueMapCommand", true);
			return (IUtilityCommand)Activator.CreateInstance(type, true);
		}

		[TestCase(true, "--generate-league-map", "1", "out")]
		[TestCase(true, "--generate-league-map", "1", "out", "--duel")]
		[TestCase(true, "--generate-league-map", "1", "out", "--size=64", "--duel", "--count=2", "--players=4")]
		[TestCase(false, "--generate-league-map", "1", "out", "--duel=1")]
		[TestCase(false, "--generate-league-map", "1", "out", "--dual")]
		[TestCase(false, "--generate-league-map", "1", "out", "--size=0")]
		public void ValidatesArguments(bool valid, params string[] args)
		{
			Assert.That(Command().ValidateArguments(args), Is.EqualTo(valid));
		}
	}
}
