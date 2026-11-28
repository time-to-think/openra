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
	sealed class LlmBotShutdownTest
	{
		[TestCase("{\"version\":1,\"session_id\":\"active\",\"operation\":\"exit\"}", null)]
		[TestCase("{\"version\":1,\"session_id\":\"old\",\"operation\":\"exit\"}", "wrong_shutdown_session")]
		[TestCase("{\"version\":1,\"operation\":\"exit\"}", "wrong_shutdown_session")]
		[TestCase("{\"version\":2,\"session_id\":\"active\",\"operation\":\"exit\"}", "unsupported_shutdown_version")]
		[TestCase("{\"version\":1,\"session_id\":\"active\",\"operation\":\"disconnect\"}", "unsupported_shutdown_operation")]
		[TestCase("{", "invalid_shutdown_json")]
		[TestCase("null", "unsupported_shutdown_version")]
		public void AcceptsOnlyCurrentSessionExit(string json, string expected)
		{
			Assert.That(LlmBotShutdown.TryValidate(json, "active", out var reason), Is.EqualTo(expected == null));
			Assert.That(reason, Is.EqualTo(expected));
		}

		[Test]
		public void RejectsOversizedRequests()
		{
			Assert.That(LlmBotShutdown.TryValidate(new string('x', LlmBotShutdown.MaximumRequestLength + 1),
				"active", out var reason), Is.False);
			Assert.That(reason, Is.EqualTo("invalid_shutdown_request_size"));
		}
	}
}
