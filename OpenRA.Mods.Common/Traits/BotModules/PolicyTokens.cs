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

		/// <summary>
		/// Whether token policies may read live resources, terrain and passability in visible cells only.
		/// Needs OPENRA_POLICY_BLIND=1 in addition to token observations.
		/// </summary>
		public static bool Blind => Enabled && Environment.GetEnvironmentVariable("OPENRA_POLICY_BLIND") == "1";

		/// <summary>
		/// The visibility definition shared by enemy tokens and the grid: the first currently visible occupied cell,
		/// or the ground-projected cell of actors without occupied cells (aircraft) if both it and the actor position are visible.
		/// </summary>
		public static CPos? VisibleCell(Player player, Actor actor)
		{
			if (!actor.IsInWorld || actor.OccupiesSpace == null || !actor.CanBeViewedByPlayer(player))
				return null;

			var shroud = player.Shroud;
			var cells = actor.OccupiesSpace.OccupiedCells();
			if (cells.Length == 0)
			{
				var ground = GroundCell(player.World.Map, actor.CenterPosition);

				// Airborne actors also need their actual position visible, matching the token audit.
				return shroud.IsVisible(ground) && shroud.IsVisible(actor.CenterPosition) ? ground : null;
			}

			foreach (var (cell, _) in cells)
				if (shroud.IsVisible(cell))
					return cell;

			return null;
		}

		public static CPos GroundCell(Map map, WPos position) => map.CellContaining(new WPos(position.X, position.Y, 0));

		/// <summary>Remembered enemy actors with no currently visible footprint cell that are not exported as visible tokens.</summary>
		public static FrozenToken[] Frozen(Player player, ISet<uint> visibleEnemies)
		{
			var layer = player.FrozenActorLayer;
			if (layer == null)
				return [];

			var map = player.World.Map;
			return layer.FrozenActorsInRegion(map.AllCells, false)
				.Where(fa => IsRememberedEnemy(player, fa, visibleEnemies))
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

		// Evaluates the current shroud: the cached FrozenActor.Visible flag can lag by a tick at the fog edge.
		static bool IsRememberedEnemy(Player player, FrozenActor fa, ISet<uint> visibleEnemies) =>
			fa.IsValid && !fa.Hidden && !fa.Owner.NonCombatant && player.RelationshipWith(fa.Owner) == PlayerRelationship.Enemy &&
			!visibleEnemies.Contains(fa.ID) && !fa.Footprint.Any(player.Shroud.IsVisible) &&
			player.Shroud.IsExplored(fa.CenterPosition);

		public static GridView Grid(Player player)
		{
			var world = player.World;
			var map = world.Map;
			var shroud = player.Shroud;
			var resources = world.WorldActor.TraitOrDefault<IResourceLayer>();
			var locomotors = world.WorldActor.TraitsImplementing<Locomotor>().ToArray();
			var locomotor = locomotors.FirstOrDefault(l => l.Info.Name == "tracked") ?? locomotors.FirstOrDefault();
			var bounds = map.Bounds;

			return Grid(bounds.Width, bounds.Height, (x, y) => new MPos(bounds.Left + x, bounds.Top + y).ToCPos(map), Blind,
				shroud.IsExplored, shroud.IsVisible,
				c => resources != null && resources.GetResource(c).Type != null,
				c => locomotor != null && locomotor.MovementCostForCell(c) != PathGraph.MovementCostForUnreachableCell);
		}

		/// <summary>Bins the grid channels. In blind mode the live cell state is not even read outside visible cells.</summary>
		public static GridView Grid(int width, int height, Func<int, int, CPos> cellAt, bool blind,
			Func<CPos, bool> explored, Func<CPos, bool> visible, Func<CPos, bool> hasResource, Func<CPos, bool> passable)
		{
			int[] Channel(Func<CPos, bool> predicate) => Bin(width, height, (x, y) => predicate(cellAt(x, y)));

			return new GridView(
				BinCount(width), BinCount(height), CellsPerBin,
				Channel(explored),
				Channel(visible),
				Channel(c => (blind ? visible(c) : explored(c)) && hasResource(c)),
				Channel(c => (!blind || visible(c)) && passable(c)));
		}

		/// <summary>Whether a placement check may read the live terrain and blockers of every footprint cell.</summary>
		public static bool MayReadFootprint(bool blind, IEnumerable<CPos> footprint, Func<CPos, bool> visible) =>
			!blind || footprint.All(visible);

		/// <summary>
		/// A choice made by path finding, which reads hidden passability. In blind mode a missing path must not be reported,
		/// so the choice falls back to one made without path finding.
		/// </summary>
		public static T PathChoice<T>(bool blind, T reachable, Func<T> withoutPath) where T : class =>
			reachable ?? (blind ? withoutPath() : null);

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

		/// <summary>Base64 of width*height bits, row-major with y outer, the first cell in the highest bit of each byte.</summary>
		public static string EncodeMask(int width, int height, Func<int, int, bool> predicate)
		{
			var bytes = new byte[(width * height + 7) / 8];
			for (var y = 0; y < height; y++)
			{
				for (var x = 0; x < width; x++)
				{
					var i = y * width + x;
					if (predicate(x, y))
						bytes[i >> 3] |= (byte)(0x80 >> (i & 7));
				}
			}

			return Convert.ToBase64String(bytes);
		}

		public static string Activity(Actor actor) => actor.CurrentActivity?.GetType().Name;

		public static int? Cargo(Actor actor) => actor.TraitOrDefault<Harvester>() == null ? null :
			actor.TraitsImplementing<IStoresResources>().Sum(s => s.ContentsSum);

		internal static IEnumerable<Actor> Enemies(Player player, IEnumerable<Actor> actors) =>
			actors.Where(a => a.Owner != player && PolicyObservation.IsVisibleEnemy(player, a));
	}
}
