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

namespace OpenRA.Mods.Common.Traits
{
	public static class PolicyTerrain
	{
		const int Radius = 2;
		const int Side = 2 * Radius + 1;

		public static int[] CreateView(CPos center, Func<CPos, bool> contains,
			Func<CPos, bool> visible, Func<CPos, bool> passable)
		{
			var view = new int[Side * Side];
			var index = 0;
			for (var dy = -Radius; dy <= Radius; dy++)
			{
				for (var dx = -Radius; dx <= Radius; dx++, index++)
				{
					var x = center.X + dx;
					var y = center.Y + dy;
					var cell = new CPos(x, y);
					if (cell.X != x || cell.Y != y || !contains(cell))
						continue;

					view[index] = visible(cell) ? (passable(cell) ? 3 : 2) : 1;
				}
			}

			return view;
		}
	}
}
