using System;
using System.Text.Json;
using NUnit.Framework;

namespace OpenRA.Test
{
	[TestFixture]
	sealed class ScriptedMatchTest
	{
		[Test]
		public void ParsesMatchOptions()
		{
			var options = new LaunchArguments(new Arguments("Launch.Seed=-1", "Launch.Spectate=true", "Launch.MaxTicks=100"));
			Assert.That(options.Seed, Is.EqualTo(-1));
			Assert.That(options.Spectate, Is.True);
			Assert.That(options.MaxTicks, Is.EqualTo(100));
			Assert.Throws<ArgumentException>(() => new LaunchArguments(new Arguments("Launch.MaxTicks=0")));
		}

		[Test]
		public void SerializesMatchResult()
		{
			var result = new MatchResult("map", 2, [new("Multi0", "rush", "france", "won")], "gameover", 50, 2, -5);
			using var json = JsonDocument.Parse(result.Serialize());
			Assert.That(json.RootElement.GetProperty("ticksPerSecond").GetDouble(), Is.EqualTo(25));
			Assert.That(json.RootElement.GetProperty("players")[0].GetProperty("outcome").GetString(), Is.EqualTo("won"));
		}
	}
}
