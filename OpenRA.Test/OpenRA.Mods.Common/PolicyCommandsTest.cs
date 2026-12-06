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

using NUnit.Framework;
using OpenRA.Mods.Common.Traits;
using OpenRA.Traits;

namespace OpenRA.Test
{
	[TestFixture]
	sealed class PolicyCommandsTest
	{
		static DuelPolicyOrder Queue(string action, string queue, string item, int? x = null, int? y = null) =>
			new(1, action, x, y, null, queue, item);

		[Test]
		public void QueueRequestsOnTheSameActorAreDeduplicatedByContent()
		{
			var building = PolicyCommands.DuplicateKey(Queue("produce", "Building", "powr"));
			Assert.That(PolicyCommands.DuplicateKey(Queue("produce", "Infantry", "e1")), Is.Not.EqualTo(building));
			Assert.That(PolicyCommands.DuplicateKey(Queue("cancel", "Building", "powr")), Is.Not.EqualTo(building));
			Assert.That(PolicyCommands.DuplicateKey(Queue("produce", "Building", "powr")), Is.EqualTo(building));

			var place = PolicyCommands.DuplicateKey(Queue("place", "Building", "powr", 3, 4));
			Assert.That(PolicyCommands.DuplicateKey(Queue("place", "Building", "powr", 3, 5)), Is.Not.EqualTo(place));
			Assert.That(PolicyCommands.DuplicateKey(Queue("support", null, "SovietSpyPlane", 3, 4)), Is.Not.EqualTo(place));
		}

		[Test]
		public void UnitRequestsKeepOneOrderPerActor()
		{
			var move = PolicyCommands.DuplicateKey(new DuelPolicyOrder(7, "move", 1, 2, null));
			Assert.That(PolicyCommands.DuplicateKey(new DuelPolicyOrder(7, "attack", null, null, 9)), Is.EqualTo(move));
			Assert.That(PolicyCommands.DuplicateKey(new DuelPolicyOrder(7, "sell", null, null, null)), Is.EqualTo(move));
			Assert.That(PolicyCommands.DuplicateKey(new DuelPolicyOrder(8, "move", 1, 2, null)), Is.Not.EqualTo(move));
			var stop = PolicyCommands.DuplicateKey(new DuelPolicyOrder(1, "stop", null, null, null));
			Assert.That(PolicyCommands.DuplicateKey(Queue("produce", "Building", "powr")), Is.Not.EqualTo(stop));
		}

		[Test]
		public void PowerDownMatchesTheBotModuleOrder()
		{
			// PowerDownBotModule: new Order(PowerDownOrder, null, false, groupedActors: buildings).
			var order = PolicyCommands.PowerDown(null);
			Assert.That(order.OrderString, Is.EqualTo("PowerDown"));
			Assert.That(order.Subject, Is.Null);
			Assert.That(order.GroupedActors, Has.Length.EqualTo(1));
			Assert.That(order.Target.Type, Is.EqualTo(TargetType.Invalid));
			Assert.That(order.TargetString, Is.Null);
			Assert.That(order.ExtraData, Is.Zero);
			Assert.That(order.Queued, Is.False);
			Assert.That(order.SuppressVisualFeedback, Is.False);
		}

		[Test]
		public void GroupedOrdersAreLegalWhenAnyActorIs()
		{
			var blocker = new BotOrderBlocker(3, "fact", true);
			var legal = PolicyCommands.CombineGrouped([(false, false, "unexplored", blocker), (true, true, null, null)]);
			Assert.That(legal, Is.EqualTo((true, true, (string)null, (BotOrderBlocker)null)));

			var illegal = PolicyCommands.CombineGrouped([(true, false, "unexplored", blocker), (false, false, "other", null)]);
			Assert.That(illegal, Is.EqualTo((true, false, "unexplored", blocker)));
			Assert.That(PolicyCommands.CombineGrouped([]), Is.EqualTo((false, false, "other", (BotOrderBlocker)null)));
		}

		[Test]
		public void SellMatchesTheBotModuleOrder()
		{
			var order = PolicyCommands.Sell(null);
			Assert.That(order.OrderString, Is.EqualTo("Sell"));
			Assert.That(order.GroupedActors, Is.Null);
			Assert.That(order.ExtraData, Is.Zero);
			Assert.That(order.Queued, Is.False);
			Assert.That(order.SuppressVisualFeedback, Is.False);
		}
	}
}
