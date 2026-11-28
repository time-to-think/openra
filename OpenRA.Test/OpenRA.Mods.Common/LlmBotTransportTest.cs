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
using System.IO;
using System.Text;
using NUnit.Framework;
using OpenRA.Mods.Common.Traits;

namespace OpenRA.Test
{
	[TestFixture]
	sealed class LlmBotTransportTest
	{
		string directory;
		static readonly string[] Events = ["{\"event_id\":1}", "{\"event_id\":2}"];

		[SetUp]
		public void SetUp()
		{
			directory = Path.Combine(Path.GetTempPath(), "openra-llm-" + Guid.NewGuid().ToString("N"));
			Directory.CreateDirectory(directory);
		}

		[TearDown]
		public void TearDown()
		{
			Assert.That(Path.GetFullPath(directory).StartsWith(Path.GetFullPath(Path.GetTempPath()), StringComparison.Ordinal), Is.True);
			Directory.Delete(directory, true);
		}

		[Test]
		public void RetainsEvidenceWhenAppendIsTemporarilyLocked()
		{
			var path = Path.Combine(directory, "evidence.jsonl");
			LlmBotExchange failed;
			using (var locked = new FileStream(path, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None))
				failed = LlmBotTransport.Exchange(directory, "{}", Events);
			Assert.That(failed.Error, Is.Not.Null);
			Assert.That(failed.UnwrittenEvidence, Is.EqualTo(Events));
			var retried = LlmBotTransport.Exchange(directory, "{}", failed.UnwrittenEvidence, failed.EvidenceRecoveryPosition);
			Assert.That(retried.Error, Is.Null);
			Assert.That(retried.UnwrittenEvidence, Is.Empty);
			Assert.That(File.ReadAllLines(path), Is.EqualTo(Events));
		}

		[Test]
		public void DoesNotRepeatFlushedEvidenceWhenStatePublicationFails()
		{
			var statePath = Path.Combine(directory, "state.json");
			Directory.CreateDirectory(statePath);
			var failed = LlmBotTransport.Exchange(directory, "{}", Events);
			Assert.That(failed.Error, Is.Not.Null);
			Assert.That(failed.UnwrittenEvidence, Is.Empty);
			Directory.Delete(statePath);
			var retried = LlmBotTransport.Exchange(directory, "{}", failed.UnwrittenEvidence, failed.EvidenceRecoveryPosition);
			Assert.That(retried.Error, Is.Null);
			Assert.That(File.ReadAllLines(Path.Combine(directory, "evidence.jsonl")), Is.EqualTo(Events));
			Assert.That(File.ReadAllText(statePath), Is.EqualTo("{}"));
		}

		[Test]
		public void RemovesPartialFailedBatchBeforeRetrying()
		{
			var path = Path.Combine(directory, "evidence.jsonl");
			var previous = Events[0] + "\n";
			File.WriteAllText(path, previous + "{\"event_id\":", new UTF8Encoding(false));
			var retried = LlmBotTransport.Exchange(directory, "{}", [Events[1]], Encoding.UTF8.GetByteCount(previous));
			Assert.That(retried.Error, Is.Null);
			Assert.That(File.ReadAllLines(path), Is.EqualTo(Events));
		}

		[Test]
		public void ReadsShutdownOnlyWhenExplicitlyEnabled()
		{
			const string Request = "{\"version\":1,\"session_id\":\"active\",\"operation\":\"exit\"}";
			File.WriteAllText(Path.Combine(directory, "shutdown.json"), Request);
			var ordinary = LlmBotTransport.Exchange(directory, "{}", []);
			Assert.That(ordinary.StatePublished, Is.True);
			Assert.That(ordinary.ShutdownRequest, Is.Null);
			var managed = LlmBotTransport.Exchange(directory, "{}", [], readShutdown: true);
			Assert.That(managed.ShutdownRequest, Is.EqualTo(Request));
		}
	}
}
