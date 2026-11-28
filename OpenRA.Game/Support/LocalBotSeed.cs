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
using System.Globalization;

namespace OpenRA.Support
{
	public static class LocalBotSeed
	{
		public static int? Parse(bool localServer, string bridgeDirectory, string value)
		{
			if (!localServer || string.IsNullOrWhiteSpace(bridgeDirectory) || string.IsNullOrWhiteSpace(value))
				return null;
			if (!int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out var seed))
				throw new ArgumentException("OPENRA_LLM_SEED must be a 32-bit integer.");
			return seed;
		}

		public static int? Read(bool localServer)
		{
			return Parse(localServer, Environment.GetEnvironmentVariable("OPENRA_LLM_DIR"),
				Environment.GetEnvironmentVariable("OPENRA_LLM_SEED"));
		}

		public static int DeriveBotSeed(int seed) => seed ^ 0x5EED1234;
	}
}
