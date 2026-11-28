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
using OpenRA.Support;

namespace OpenRA.Test
{
	[TestFixture]
	sealed class LocalBotSeedTest
	{
		[TestCase(false, "bridge", "42")]
		[TestCase(true, null, "42")]
		[TestCase(true, "", "42")]
		[TestCase(true, "bridge", null)]
		public void DefaultAndNonlocalGamesAreUnaffected(bool local, string directory, string value)
		{
			Assert.That(LocalBotSeed.Parse(local, directory, value), Is.Null);
		}

		[TestCase("0", 0)]
		[TestCase("42", 42)]
		[TestCase("-2147483648", int.MinValue)]
		public void ExplicitLocalSeedIsPreserved(string value, int expected)
		{
			Assert.That(LocalBotSeed.Parse(true, "bridge", value), Is.EqualTo(expected));
		}

		[Test]
		public void InvalidExplicitSeedCannotSilentlyBecomeRandom()
		{
			Assert.Throws<ArgumentException>(() => LocalBotSeed.Parse(true, "bridge", "bad"));
			Assert.Throws<ArgumentException>(() => LocalBotSeed.Parse(true, "bridge", "2147483648"));
		}

		[Test]
		public void BotRandomSequenceIsReproducibleAndSeparate()
		{
			var first = new MersenneTwister(LocalBotSeed.DeriveBotSeed(42));
			var second = new MersenneTwister(LocalBotSeed.DeriveBotSeed(42));
			Assert.That(LocalBotSeed.DeriveBotSeed(42), Is.Not.EqualTo(42));
			for (var i = 0; i < 100; i++)
				Assert.That(first.NextUint(), Is.EqualTo(second.NextUint()));
		}
	}
}
