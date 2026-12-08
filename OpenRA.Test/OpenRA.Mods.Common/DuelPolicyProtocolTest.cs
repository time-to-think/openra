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
using System.Text;
using System.Text.Json;
using NUnit.Framework;
using OpenRA.Mods.Common.Traits;

namespace OpenRA.Test
{
	[TestFixture]
	sealed class DuelPolicyProtocolTest
	{
		[Test]
		public void FrameUsesCamelCaseUtf8AndOneLineTerminator()
		{
			var message = new { Kind = "observation", RejectedOrders = new[] { new { Index = 2, Reason = "invalid-cell" } } };
			var bytes = DuelPolicyProtocol.SerializeFrame(message);
			Assert.That(Encoding.UTF8.GetString(bytes), Is.EqualTo(
				"{\"kind\":\"observation\",\"rejectedOrders\":[{\"index\":2,\"reason\":\"invalid-cell\"}]}\n"));
		}

		[Test]
		public void TerrainViewSerializesOffsetsAndHidesUnseenPassability()
		{
			var center = new CPos(12, 13, 1);
			var outside = new CPos(10, 11);
			var hidden = new CPos(13, 12);
			var blocked = new CPos(11, 14);
			var terrain = PolicyTerrain.CreateView(center, cell => cell != outside, cell => cell != hidden, cell =>
			{
				Assert.That(cell, Is.Not.EqualTo(outside));
				Assert.That(cell, Is.Not.EqualTo(hidden));
				Assert.That(cell.Layer, Is.Zero);
				return cell != blocked;
			});

			using var frame = JsonDocument.Parse(DuelPolicyProtocol.SerializeFrame(new { Terrain = terrain }));
			Assert.That(frame.RootElement.GetProperty("terrain").EnumerateArray().Select(cell => cell.GetInt32()), Is.EqualTo(new[]
			{
				0, 3, 3, 3, 3,
				3, 3, 3, 1, 3,
				3, 3, 3, 3, 3,
				3, 2, 3, 3, 3,
				3, 3, 3, 3, 3
			}));
		}

		[Test]
		public void TerrainViewDoesNotWrapCoordinates()
		{
			var terrain = PolicyTerrain.CreateView(new CPos(2047, -2048), _ => true, _ => true, _ => true);

			Assert.That(terrain, Is.EqualTo(new[]
			{
				0, 0, 0, 0, 0,
				0, 0, 0, 0, 0,
				3, 3, 3, 0, 0,
				3, 3, 3, 0, 0,
				3, 3, 3, 0, 0
			}));
		}

		[Test]
		public void ActionDecodesActorAndDestination()
		{
			const string Line = """{"kind":"action","version":1,"episode":3,"tick":2,"orders":[{"actor":17,"action":"move","x":23,"y":25}]}""";
			var orders = DuelPolicyProtocol.ParseAction(Encoding.UTF8.GetBytes(Line), 3, 2);
			Assert.That(orders, Is.EqualTo(new[] { new DuelPolicyOrder(17, "move", 23, 25, null) }));
		}

		[Test]
		public void EconomyOrdersDecodeQueueAndItemWithoutCoercingFields()
		{
			const string Line = """
				{"kind":"action","version":1,"episode":3,"tick":2,"orders":[
					{"actor":17,"action":"harvest","x":11,"y":15},
					{"actor":2,"action":"produce","queue":"Infantry","item":"e1"},
					{"actor":2,"action":"place","queue":"Building","item":"barr","x":8,"y":6},
					{"actor":2,"action":"produce","queue":123,"item":false}]}
				""";
			var orders = DuelPolicyProtocol.ParseAction(Encoding.UTF8.GetBytes(Line), 3, 2);
			Assert.That(orders, Is.EqualTo(new[]
			{
				new DuelPolicyOrder(17, "harvest", 11, 15, null),
				new DuelPolicyOrder(2, "produce", null, null, null, "Infantry", "e1"),
				new DuelPolicyOrder(2, "place", 8, 6, null, "Building", "barr"),
				new DuelPolicyOrder(2, "produce", null, null, null)
			}));
		}

		[TestCase("end", 1, 3, 2)]
		[TestCase("action", 0, 3, 2)]
		[TestCase("action", 1, 2, 2)]
		[TestCase("action", 1, 3, 4)]
		public void RejectsWrongActionHeader(string kind, int version, int episode, int tick)
		{
			var line = DuelPolicyProtocol.SerializeFrame(new { kind, version, episode, tick, orders = Array.Empty<DuelPolicyOrder>() });
			Assert.Throws<InvalidDataException>(() => DuelPolicyProtocol.ParseAction(line, 3, 2));
		}

		[Test]
		public void RequiresTickEvenWhenExpectedTickIsZero()
		{
			const string Line = """{"kind":"action","version":1,"episode":1,"orders":[]}""";
			Assert.Throws<JsonException>(() => DuelPolicyProtocol.ParseAction(Encoding.UTF8.GetBytes(Line), 1, 0));
		}

		// A relay seat forwards every order its bot issued in one tick, which can exceed 64.
		[Test]
		public void AcceptsMaximalMoveActionWithinLineLimit()
		{
			var line = DuelPolicyProtocol.SerializeFrame(new
			{
				kind = "action",
				version = 1,
				episode = 1,
				tick = 2,
				orders = Enumerable.Range(0, DuelPolicyProtocol.MaxOrders)
					.Select(i => new DuelPolicyOrder((uint)(100000 + i), "move", 48, 21, null)).ToArray()
			});
			Assert.That(line.Length - 1, Is.LessThanOrEqualTo(64 * 1024));
			Assert.That(DuelPolicyProtocol.ParseAction(line, 1, 2), Has.Length.EqualTo(DuelPolicyProtocol.MaxOrders));
		}

		[Test]
		public void RejectsTooManyOrders()
		{
			var line = DuelPolicyProtocol.SerializeFrame(new
			{
				kind = "action",
				version = 1,
				episode = 1,
				tick = 2,
				orders = Enumerable.Repeat(new DuelPolicyOrder(17, "noop", null, null, null), DuelPolicyProtocol.MaxOrders + 1).ToArray()
			});
			Assert.Throws<InvalidDataException>(() => DuelPolicyProtocol.ParseAction(line, 1, 2));
		}

		[Test]
		public void InvalidFieldsDoNotDiscardOtherOrders()
		{
			const string Line = """
				{"kind":"action","version":1,"episode":1,"tick":2,"orders":[
					{"actor":17,"action":"move","x":24,"y":25},
					{"actor":-1,"action":"attack","target":-2},
					{"actor":17,"action":"move","x":"24","y":2147483648},
					42
				]}
				""";
			var orders = DuelPolicyProtocol.ParseAction(Encoding.UTF8.GetBytes(Line), 1, 2);
			Assert.That(orders, Is.EqualTo(new[]
			{
				new DuelPolicyOrder(17, "move", 24, 25, null),
				new DuelPolicyOrder(null, "attack", null, null, null),
				new DuelPolicyOrder(17, "move", null, null, null),
				null
			}));
		}

		[TestCase(2048, 25)]
		[TestCase(23, -2049)]
		[TestCase(4119, 25)]
		[TestCase(23, null)]
		public void RejectsMissingOrUnrepresentableMoveCoordinates(int x, int? y)
		{
			var order = new DuelPolicyOrder(17, "move", x, y, null);
			Assert.That(order.TryGetMoveCell(out _), Is.False);
		}

		[Test]
		public void ValidMoveCoordinatesRoundTrip()
		{
			var order = new DuelPolicyOrder(17, "move", -2048, 2047, null);
			Assert.That(order.TryGetMoveCell(out var cell), Is.True);
			Assert.That(cell.X, Is.EqualTo(-2048));
			Assert.That(cell.Y, Is.EqualTo(2047));
		}
	}
}
