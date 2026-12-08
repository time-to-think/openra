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
using System.Linq;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace OpenRA.Mods.Common.Traits
{
	public static class DuelPolicyProtocol
	{
		public const int Version = 1;
		public const int MaxOrders = 512;

		static readonly JsonSerializerOptions JsonOptions = new() { PropertyNamingPolicy = JsonNamingPolicy.CamelCase };

		public static byte[] SerializeFrame(object message)
		{
			var line = JsonSerializer.SerializeToUtf8Bytes(message, JsonOptions);
			Array.Resize(ref line, line.Length + 1);
			line[^1] = (byte)'\n';
			return line;
		}

		public static DuelPolicyOrder[] ParseAction(byte[] line, int episode, int tick)
		{
			var response = JsonSerializer.Deserialize<PolicyAction>(line, JsonOptions);
			if (response == null || response.Kind != "action" || response.Version != Version ||
				response.Episode != episode || response.Tick != tick || response.Orders == null)
				throw new InvalidDataException("Expected an action matching the observation version, episode and tick.");

			if (response.Orders.Length > MaxOrders)
				throw new InvalidDataException($"Policy action exceeds {MaxOrders} orders.");

			return response.Orders.Select(ParseOrder).ToArray();
		}

		static DuelPolicyOrder ParseOrder(JsonElement entry)
		{
			if (entry.ValueKind != JsonValueKind.Object)
				return null;

			return new DuelPolicyOrder(
				ReadUnsigned(entry, "actor"),
				ReadString(entry, "action"),
				ReadInt(entry, "x"),
				ReadInt(entry, "y"),
				ReadUnsigned(entry, "target"),
				ReadString(entry, "queue"),
				ReadString(entry, "item"));
		}

		static string ReadString(JsonElement entry, string property)
		{
			return entry.TryGetProperty(property, out var field) && field.ValueKind == JsonValueKind.String ? field.GetString() : null;
		}

		static uint? ReadUnsigned(JsonElement entry, string property)
		{
			return entry.TryGetProperty(property, out var field) && field.ValueKind == JsonValueKind.Number &&
				field.TryGetUInt32(out var value) ? value : null;
		}

		static int? ReadInt(JsonElement entry, string property)
		{
			return entry.TryGetProperty(property, out var field) && field.ValueKind == JsonValueKind.Number &&
				field.TryGetInt32(out var value) ? value : null;
		}
	}

	sealed record PolicyAction(
		[property: JsonRequired] string Kind,
		[property: JsonRequired] int Version,
		[property: JsonRequired] int Episode,
		[property: JsonRequired] int Tick,
		[property: JsonRequired] JsonElement[] Orders);

	public sealed record DuelPolicyOrder(uint? Actor, string Action, int? X, int? Y, uint? Target, string Queue = null, string Item = null)
	{
		public bool TryGetMoveCell(out CPos cell)
		{
			cell = default;
			if (X is not int x || Y is not int y || x is < -2048 or > 2047 || y is < -2048 or > 2047)
				return false;

			cell = new CPos(x, y);
			return true;
		}
	}

	sealed record RejectedPolicyOrder(int Index, string Reason);
}
