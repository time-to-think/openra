using System;
using System.Text.Json;
using NUnit.Framework;
using OpenRA.Network;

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
		public void ParsesEpisodesAtSeedBoundary()
		{
			var options = new LaunchArguments(new Arguments("Launch.Map=arena", "Launch.Episodes=2", "Launch.Seed=2147483646"));
			Assert.That(options.Episodes, Is.EqualTo(2));
		}

		[TestCase("Launch.Map=arena", "Launch.Episodes=0", "Launch.Seed=1", "must be positive")]
		[TestCase("Launch.Map=arena", "Launch.Episodes=-1", "Launch.Seed=1", "must be positive")]
		[TestCase("Launch.Map=arena", "Launch.Episodes=2", "Launch.Seed=2147483647", "valid seed")]
		[TestCase("Launch.Map=arena", "Launch.Episodes=1", "Launch.Spectate=true", "requires Launch.Seed")]
		[TestCase("Launch.Replay=arena", "Launch.Episodes=1", "Launch.Seed=1", "requires Launch.Map")]
		public void RejectsInvalidEpisodeOptions(string map, string episodes, string seed, string error)
		{
			var exception = Assert.Throws<ArgumentException>(() => new LaunchArguments(new Arguments(map, episodes, seed)));
			Assert.That(exception.Message, Does.Contain(error));
		}

		[TestCase("Multi1:rush", "Invalid bot slot")]
		[TestCase("Multi0:unknown", "Unknown bot type")]
		[TestCase("Multi0:rush,Multi0:rush", "Invalid bot slot")]
		[TestCase("Multi0", "Invalid bot slot")]
		public void RejectsInvalidBotAssignments(string bots, string error)
		{
			var launch = new LaunchArguments(new Arguments($"Launch.Bots={bots}"));
			var exception = Assert.Throws<ArgumentException>(() => ScriptedLobby.BuildOrders(launch, 0, ["Multi0"], ["rush"]));
			Assert.That(exception.Message, Does.Contain(error));
		}

		[Test]
		public void RestoresIndependentEpisodeLobby()
		{
			var initial = new Session();
			initial.Clients.Add(new Session.Client { Index = 7, Slot = "Multi0" });
			var snapshot = initial.Serialize();
			var first = ScriptedLobby.Restore(snapshot, 123);
			first.Clients.Clear();
			var second = ScriptedLobby.Restore(snapshot, 124);
			Assert.That(first.GlobalSettings.RandomSeed, Is.EqualTo(123));
			Assert.That(second.GlobalSettings.RandomSeed, Is.EqualTo(124));
			Assert.That(second.ClientWithIndex(7).Slot, Is.EqualTo("Multi0"));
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
