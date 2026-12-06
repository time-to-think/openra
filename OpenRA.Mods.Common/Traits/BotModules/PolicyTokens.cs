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
using OpenRA.Mods.Common.Pathfinder;
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	public sealed record FrozenToken(uint Id, string Type, string Owner, int CellX, int CellY, int? Hp, int? MaxHp);

	public sealed record GridView(int Width, int Height, int CellsPerBin, int[] Explored, int[] Visible, int[] Resources, int[] Passable);

	/// <summary>Compact token observation parts, enabled by OPENRA_POLICY_TOKENS=1.</summary>
	public static class PolicyTokens
	{
		public const int CellsPerBin = 3;

		public static bool Enabled => Environment.GetEnvironmentVariable("OPENRA_POLICY_TOKENS") == "1";

		/// <summary>Remembered enemy actors that are currently hidden under the fog.</summary>
		public static FrozenToken[] Frozen(Player player)
		{
			var layer = player.FrozenActorLayer;
			if (layer == null)
				return [];

			var map = player.World.Map;
			return layer.FrozenActorsInRegion(map.AllCells)
				.Where(fa => IsRememberedEnemy(player, fa) && player.Shroud.IsExplored(fa.CenterPosition))
				.OrderBy(fa => fa.ID)
				.Select(fa =>
				{
					var cell = map.CellContaining(fa.CenterPosition);
					var maxHp = fa.Info.TraitInfoOrDefault<IHealthInfo>()?.MaxHP;
					return new FrozenToken(fa.ID, fa.Info.Name, fa.Owner.PlayerReference.Name, cell.X, cell.Y,
						maxHp != null ? fa.HP : null, maxHp);
				})
				.ToArray();
		}

		static bool IsRememberedEnemy(Player player, FrozenActor fa) =>
			fa.IsValid && fa.Visible && !fa.Hidden && !fa.Shrouded && !fa.Owner.NonCombatant &&
			player.RelationshipWith(fa.Owner) == PlayerRelationship.Enemy;

		public static GridView Grid(Player player)
		{
			var world = player.World;
			var map = world.Map;
			var shroud = player.Shroud;
			var resources = world.WorldActor.TraitOrDefault<IResourceLayer>();
			var locomotors = world.WorldActor.TraitsImplementing<Locomotor>().ToArray();
			var locomotor = locomotors.FirstOrDefault(l => l.Info.Name == "tracked") ?? locomotors.FirstOrDefault();
			var bounds = map.Bounds;

			CPos Cell(int x, int y) => new MPos(bounds.Left + x, bounds.Top + y).ToCPos(map);
			int[] Channel(Func<CPos, bool> predicate) =>
				Bin(bounds.Width, bounds.Height, (x, y) => predicate(Cell(x, y)));

			return new GridView(
				BinCount(bounds.Width), BinCount(bounds.Height), CellsPerBin,
				Channel(shroud.IsExplored),
				Channel(shroud.IsVisible),
				Channel(c => resources != null && shroud.IsExplored(c) && resources.GetResource(c).Type != null),
				Channel(c => locomotor != null && locomotor.MovementCostForCell(c) != PathGraph.MovementCostForUnreachableCell));
		}

		public static int BinCount(int cells) => (cells + CellsPerBin - 1) / CellsPerBin;

		/// <summary>Counts matching cells per CellsPerBin square, row-major with y outer.</summary>
		public static int[] Bin(int width, int height, Func<int, int, bool> predicate)
		{
			var binWidth = BinCount(width);
			var bins = new int[binWidth * BinCount(height)];
			for (var y = 0; y < height; y++)
				for (var x = 0; x < width; x++)
					if (predicate(x, y))
						bins[y / CellsPerBin * binWidth + x / CellsPerBin]++;

			return bins;
		}

		public static string Activity(Actor actor) => actor.CurrentActivity?.GetType().Name;

		public static int? Cargo(Actor actor) => actor.TraitOrDefault<Harvester>() == null ? null :
			actor.TraitsImplementing<IStoresResources>().Sum(s => s.ContentsSum);

		internal static IEnumerable<Actor> Enemies(Player player, IEnumerable<Actor> actors) =>
			actors.Where(a => a.Owner != player && PolicyObservation.IsVisibleEnemy(player, a));
	}
}
