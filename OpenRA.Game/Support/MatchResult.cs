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

using System.Text.Json;

namespace OpenRA
{
	public sealed record MatchPlayerResult(string Slot, string BotType, string Faction, string Outcome);

	public sealed record MatchResult(string Map, int Seed, MatchPlayerResult[] Players, string EndReason,
		int WorldTicks, double WallSeconds, int SyncHash, double ServerWaitSeconds = 0)
	{
		public double TicksPerSecond => WorldTicks / WallSeconds;

		public string Serialize() => JsonSerializer.Serialize(this, JsonSerializerOptions.Web);
	}
}
