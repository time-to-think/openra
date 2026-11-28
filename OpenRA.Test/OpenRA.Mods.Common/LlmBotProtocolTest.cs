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
using OpenRA.Mods.Common.Traits;

namespace OpenRA.Test
{
	[TestFixture]
	sealed class LlmBotProtocolTest
	{
		static LlmBotCommand ValidCommand()
		{
			return new LlmBotCommand
			{
				Version = 1,
				SessionId = "session-a",
				ObservedTick = 100,
				Sequence = 1,
				Actions = [new LlmBotAction { Kind = "produce", ActorId = 42, UnitType = "e1" }],
				Collaboration = [new LlmBotContribution { Role = "production", Model = "test", Summary = "Train infantry." }]
			};
		}

		static string Check(LlmBotCommand command, int tick = 200, long sequence = 0)
		{
			LlmBotProtocol.TryRead(LlmBotProtocol.Serialize(command), "session-a", tick, sequence, out _, out var reason);
			return reason;
		}

		[Test]
		public void ReadsWireNamesAndPreservesActions()
		{
			const string Json = """
				{"version":1,"session_id":"session-a","observed_tick":100,"sequence":1,
				 "actions":[{"kind":"attack_move","actor_ids":[42,43],"x":15,"y":20}],
				 "collaboration":[{"role":"combat","model":"test","summary":"Advance."}]}
				""";
			Assert.That(LlmBotProtocol.TryRead(Json, "session-a", 200, 0, out var command, out var reason), Is.True);
			Assert.That(reason, Is.Null);
			Assert.That(command.Actions[0].ActorIds, Is.EqualTo(new uint[] { 42, 43 }));
			Assert.That(command.Actions[0].X, Is.EqualTo(15));
			Assert.That(command.Collaboration[0].Role, Is.EqualTo("combat"));
		}

		[TestCase("{", "invalid_json")]
		[TestCase("null", "unsupported_version")]
		[TestCase("", "empty_or_oversized_command")]
		[TestCase("{\"version\":\"one\"}", "invalid_json")]
		public void RejectsMalformedMessages(string json, string expected)
		{
			Assert.That(LlmBotProtocol.TryRead(json, "session-a", 200, 0, out _, out var reason), Is.False);
			Assert.That(reason, Is.EqualTo(expected));
		}

		[Test]
		public void RejectsCommandsFromPreviousGame()
		{
			var command = ValidCommand();
			command.SessionId = "previous-game";
			Assert.That(Check(command), Is.EqualTo("wrong_session"));
		}

		[Test]
		public void RejectsDuplicateSequence()
		{
			Assert.That(Check(ValidCommand(), sequence: 1), Is.EqualTo("duplicate_or_out_of_order"));
		}

		[TestCase(2600, null)]
		[TestCase(2601, "stale_or_future_observation")]
		[TestCase(99, "stale_or_future_observation")]
		public void BoundsObservationAge(int tick, string expected)
		{
			Assert.That(Check(ValidCommand(), tick), Is.EqualTo(expected));
		}

		[Test]
		public void RejectsLargeOrNullActionBatches()
		{
			var command = ValidCommand();
			command.Actions = Enumerable.Repeat(command.Actions[0], 9).ToArray();
			Assert.That(Check(command), Is.EqualTo("invalid_action_count"));
			command.Actions = null;
			Assert.That(Check(command), Is.EqualTo("invalid_action_count"));
			command.Actions = [null];
			Assert.That(Check(command), Is.EqualTo("invalid_action"));
		}

		[TestCase(2047, null)]
		[TestCase(2048, "invalid_action")]
		[TestCase(-2049, "invalid_action")]
		public void RejectsCoordinatesThatWouldWrapInsideCPos(int x, string expected)
		{
			var command = ValidCommand();
			command.Actions[0].X = x;
			Assert.That(Check(command), Is.EqualTo(expected));
		}

		[Test]
		public void RejectsUnboundedUnitGroupsAndOversizedFiles()
		{
			var command = ValidCommand();
			command.Actions[0].ActorIds = new uint[65];
			Assert.That(Check(command), Is.EqualTo("invalid_action"));
			Assert.That(LlmBotProtocol.TryRead(new string(' ', LlmBotProtocol.MaximumCommandLength + 1),
				"session-a", 200, 0, out _, out var reason), Is.False);
			Assert.That(reason, Is.EqualTo("empty_or_oversized_command"));
		}
	}
}
