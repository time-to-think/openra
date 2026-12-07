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

using System.Text;
using NUnit.Framework;
using OpenRA.Mods.Common.Traits;

namespace OpenRA.Test
{
	[TestFixture]
	sealed class PolicySquadsTest
	{
		[Test]
		public void OmittedWithoutBotOrders()
		{
			Assert.That(PolicySquads.ForBotOrders(null, null), Is.Null);
		}

		[Test]
		public void SerializesCamelCaseFieldsWithNullTargets()
		{
			var view = new PolicySquads.BotSquadsView(
			[
				new PolicySquads.SquadView(3, "Assault", "GroundUnitsAttackMoveState", 42, 10, 12, 30, 31, [5, 9]),
				new PolicySquads.SquadView(4, "Protection", null, null, null, null, null, null, [7])
			], [11]);

			var json = Encoding.UTF8.GetString(DuelPolicyProtocol.SerializeFrame(view));
			Assert.That(json, Is.EqualTo(
				"{\"squads\":[{\"id\":3,\"type\":\"Assault\",\"state\":\"GroundUnitsAttackMoveState\",\"targetActor\":42,\"x\":10,\"y\":12," +
				"\"scoutX\":30,\"scoutY\":31,\"units\":[5,9]}," +
				"{\"id\":4,\"type\":\"Protection\",\"state\":null,\"targetActor\":null,\"x\":null,\"y\":null," +
				"\"scoutX\":null,\"scoutY\":null,\"units\":[7]}],\"basePool\":[11]}\n"));
		}
	}
}
