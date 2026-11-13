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

namespace OpenRA.Test
{
	[TestFixture]
	sealed class LlmBotOrderValidationTest
	{
		[TestCase("move")]
		[TestCase("attack_move")]
		[TestCase("stop")]
		public void KeepsSurvivingOwnedMembersOfAStaleGroup(string kind)
		{
			var action = new LlmBotAction { Kind = kind, ActorIds = [1, 2] };
			LlmBotActorState[] candidates = [new(1, true, true, true), new(2, false, false, false)];
			Assert.That(LlmBotOrderValidation.TrySelectActors(action, candidates, out var selected, out var reason), Is.True);
			Assert.That(selected, Is.EqualTo(new uint[] { 1 }));
			Assert.That(reason, Is.EqualTo("accepted_with_stale_units_skipped"));
		}

		[Test]
		public void RejectsSurvivingEnemyEvenWhenAnotherMemberDisappeared()
		{
			var action = new LlmBotAction { Kind = "attack_move", ActorIds = [1, 2, 3] };
			LlmBotActorState[] candidates = [new(1, true, true, true), new(2, false, false, false), new(3, true, false, true)];
			Assert.That(LlmBotOrderValidation.TrySelectActors(action, candidates, out var selected, out _), Is.False);
			Assert.That(selected, Is.Empty);
		}

		[Test]
		public void RejectsGroupWithNoSurvivingMembers()
		{
			var action = new LlmBotAction { Kind = "stop", ActorIds = [1] };
			Assert.That(LlmBotOrderValidation.TrySelectActors(action,
				[new(1, false, true, true)], out _, out _), Is.False);
		}

		[Test]
		public void DoesNotSilentlyPruneDeployCommands()
		{
			var action = new LlmBotAction { Kind = "deploy", ActorIds = [1, 2] };
			LlmBotActorState[] candidates = [new(1, true, true, true), new(2, false, true, true)];
			Assert.That(LlmBotOrderValidation.TrySelectActors(action, candidates, out _, out _), Is.False);
			action.ActorIds = [];
			action.ActorId = 2;
			Assert.That(LlmBotOrderValidation.TrySelectActors(action, [candidates[1]], out _, out _), Is.False);
		}

		[Test]
		public void RejectsSystemActorsWithoutPosition()
		{
			var action = new LlmBotAction { Kind = "stop", ActorIds = [1] };
			Assert.That(LlmBotOrderValidation.TrySelectActors(action,
				[new(1, true, true, false)], out _, out _), Is.False);
		}
	}
}
