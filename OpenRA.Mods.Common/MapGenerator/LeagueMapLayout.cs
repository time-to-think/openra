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
using System.Collections.Generic;
using System.Linq;

namespace OpenRA.Mods.Common.MapGenerator
{
	/// <summary>Deterministic, map-independent helpers used to convert generated maps into league maps.</summary>
	public static class LeagueMapLayout
	{
		/// <summary>
		/// Orders spawns clockwise (screen coordinates, y down) around the map centre,
		/// starting from the top-left diagonal. Ties are broken by row, then column.
		/// </summary>
		public static CPos[] OrderSpawns(IEnumerable<CPos> spawns, int width, int height)
		{
			return spawns.OrderBy(s => ClockwiseKey(2 * s.X + 1 - width, 2 * s.Y + 1 - height))
				.ThenBy(s => s.Y).ThenBy(s => s.X).ToArray();
		}

		static double ClockwiseKey(int dx, int dy)
		{
			var key = Math.Atan2(dy, dx) + 3 * Math.PI / 4;
			while (key < 0)
				key += 2 * Math.PI;

			while (key >= 2 * Math.PI)
				key -= 2 * Math.PI;

			return key;
		}

		/// <summary>Offsets within the given radius, nearest first, ties by row then column.</summary>
		public static CVec[] SearchOffsets(int radius)
		{
			var offsets = new List<CVec>();
			for (var y = -radius; y <= radius; y++)
				for (var x = -radius; x <= radius; x++)
					if (x * x + y * y <= radius * radius)
						offsets.Add(new CVec(x, y));

			return offsets.OrderBy(v => v.X * v.X + v.Y * v.Y).ThenBy(v => v.Y).ThenBy(v => v.X).ToArray();
		}

		/// <summary>4-connected breadth-first search over passable cells.</summary>
		public static bool Connected(CPos from, CPos to, Func<CPos, bool> passable)
		{
			if (!passable(from) || !passable(to))
				return false;

			var visited = new HashSet<CPos> { from };
			var queue = new Queue<CPos>();
			queue.Enqueue(from);
			var steps = new[] { new CVec(1, 0), new CVec(-1, 0), new CVec(0, 1), new CVec(0, -1) };
			while (queue.Count > 0)
			{
				var cell = queue.Dequeue();
				if (cell == to)
					return true;

				foreach (var step in steps)
				{
					var next = cell + step;
					if (passable(next) && visited.Add(next))
						queue.Enqueue(next);
				}
			}

			return false;
		}

		public static bool HasCellWithin(CPos center, IEnumerable<CPos> cells, int radius)
		{
			return cells.Any(c => (c - center).LengthSquared <= radius * radius);
		}
	}
}
