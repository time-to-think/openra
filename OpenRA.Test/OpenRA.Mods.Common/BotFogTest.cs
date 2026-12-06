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
	sealed class BotFogTest
	{
		[TestCase(false, false, false, BotFog.Verdict.Pass, TestName = "Non-enemies always pass")]
		[TestCase(true, true, false, BotFog.Verdict.Pass, TestName = "Visible or remembered enemies pass")]
		[TestCase(true, false, false, BotFog.Verdict.Remove, TestName = "Hidden enemies are removed")]
		[TestCase(true, false, true, BotFog.Verdict.PassHidden, TestName = "Legacy callsites pass hidden enemies")]
		[TestCase(true, true, true, BotFog.Verdict.Pass, TestName = "Legacy callsites pass known enemies as known")]
		public void Classifies(bool isEnemy, bool known, bool legacyExempt, BotFog.Verdict expected)
		{
			Assert.That(BotFog.Classify(isEnemy, known, legacyExempt), Is.EqualTo(expected));
		}

		[Test]
		public void MissingFilterPassesEverythingWithoutCounting()
		{
			Assert.That(BotFog.Allows(null, "test", null), Is.True);
			Assert.That(BotFog.VisibleOrFrozen(null, "test", []), Is.Empty);
		}
	}
}
