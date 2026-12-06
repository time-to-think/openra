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

using System.Collections.Generic;
using System.Collections.Immutable;
using System.Linq;
using OpenRA.Mods.Common.Traits;

namespace OpenRA.Mods.Common.MapGenerator
{
	/// <summary>Converts a generated multiplayer map into a free-for-all league map with fixed starting bases.</summary>
	public sealed class LeagueMapBuilder
	{
		public const int BaseSearchRadius = 10;
		public const int ResourceRadius = 15;

		static readonly string[] BaseBuildings = ["fact", "powr", "barr", "proc"];
		static readonly string[] BaseNames = ["Yard", "Power", "Barracks", "Refinery"];

		readonly Map map;
		readonly Ruleset rules;
		readonly HashSet<CPos> occupied = [];
		readonly HashSet<CPos> obstacles = [];
		readonly Dictionary<CPos, int> baseOwner = [];
		readonly HashSet<CPos> reserved = [];
		readonly CPos[] resourceCells;
		readonly TrackedSpeeds tracked;

		public readonly List<string> Reasons = [];
		public CPos[] Spawns { get; private set; } = [];

		sealed class TrackedSpeeds(LocomotorInfo info)
		{
			public bool Passable(string terrain) => info.TerrainSpeeds.TryGetValue(terrain, out var t) && t.Speed > 0;
		}

		public LeagueMapBuilder(Map map, Ruleset rules)
		{
			this.map = map;
			this.rules = rules;
			tracked = new TrackedSpeeds(rules.Actors[SystemActors.World].TraitInfos<LocomotorInfo>().First(l => l.Name == "tracked"));
			resourceCells = map.AllCells.Where(c => map.Resources[c].Type != 0).ToArray();
		}

		public void Convert(int playerCount, bool optionalSlots = false)
		{
			var spawns = new List<CPos>();
			var actors = new List<MiniYamlNode>();
			foreach (var node in map.ActorDefinitions)
			{
				var location = FieldLoader.GetValue<CPos>("Location", node.Value.NodeWithKey("Location").Value.Value);
				if (node.Value.Value == "mpspawn")
				{
					spawns.Add(location);
					continue;
				}

				actors.Add(node);
				var building = rules.Actors[node.Value.Value].TraitInfoOrDefault<BuildingInfo>();
				occupied.UnionWith(building?.Tiles(location) ?? [location]);
				obstacles.UnionWith(building?.OccupiedTiles(location) ?? [location]);
			}

			if (spawns.Count != playerCount)
			{
				Reasons.Add($"spawn-count:{spawns.Count}");
				return;
			}

			Spawns = LeagueMapLayout.OrderSpawns(spawns, map.MapSize.Width, map.MapSize.Height);
			var players = new List<MiniYamlNode> { PlayerNode(new PlayerReference { Name = "Neutral", OwnsWorld = true, NonCombatant = true, Faction = "allies" }) };
			for (var i = 0; i < Spawns.Length; i++)
			{
				var name = $"Multi{i}";
				players.Add(PlayerNode(new PlayerReference
				{
					Name = name,
					Playable = true,
					Required = !optionalSlots,
					LockFaction = !optionalSlots,
					Faction = "soviet",
					HomeLocation = Spawns[i],
					Enemies = Enumerable.Range(0, Spawns.Length).Where(j => j != i).Select(j => $"Multi{j}").ToImmutableArray()
				}));

				if (!PlaceBase(i, name, actors))
					Reasons.Add($"base-placement:{name}");
			}

			map.PlayerDefinitions = players;
			map.ActorDefinitions = actors;
			if (Reasons.Count == 0)
				Validate();
		}

		static MiniYamlNode PlayerNode(PlayerReference player)
		{
			return new MiniYamlNode($"PlayerReference@{player.Name}", FieldSaver.SaveDifferences(player, new PlayerReference()));
		}

		bool PlaceBase(int index, string owner, List<MiniYamlNode> actors)
		{
			var spawn = Spawns[index];
			var offsets = LeagueMapLayout.SearchOffsets(BaseSearchRadius);
			CPos? refinery = null;
			for (var b = 0; b < BaseBuildings.Length; b++)
			{
				var info = rules.Actors[BaseBuildings[b]].TraitInfo<BuildingInfo>();
				var center = new CVec(info.Dimensions.X / 2, info.Dimensions.Y / 2);
				var candidates = offsets.Select(o => spawn + o - center).Where(t => CanPlace(info, t, b == 0));
				if (BaseBuildings[b] == "proc" && resourceCells.Length > 0)
					candidates = candidates.OrderBy(t => resourceCells.Min(r => (r - (t + center)).LengthSquared));

				var topLeft = candidates.Cast<CPos?>().FirstOrDefault();
				if (topLeft == null)
					return false;

				foreach (var cell in info.Tiles(topLeft.Value))
				{
					occupied.Add(cell);
					reserved.UnionWith(Neighbourhood(cell));
				}

				foreach (var cell in info.OccupiedTiles(topLeft.Value))
					baseOwner[cell] = index;

				var inits = new List<MiniYamlNode> { new("Owner", owner), new("Location", FieldSaver.FormatValue(topLeft.Value)) };
				if (BaseBuildings[b] == "proc")
				{
					inits.Add(new MiniYamlNode("FreeActor", "False"));
					refinery = topLeft.Value + new CVec(center.X, info.Dimensions.Y);
				}

				actors.Add(new MiniYamlNode(owner + BaseNames[b], new MiniYaml(BaseBuildings[b], inits)));
			}

			var harvester = offsets.Select(o => refinery.Value + o).Cast<CPos?>()
				.FirstOrDefault(c => UnitPassable(c.Value) && !occupied.Contains(c.Value));
			if (harvester == null)
				return false;

			occupied.Add(harvester.Value);
			actors.Add(new MiniYamlNode(owner + "Harvester", new MiniYaml("harv",
				[new("Owner", owner), new("Location", FieldSaver.FormatValue(harvester.Value)), new("Facing", "512")])));
			return true;
		}

		static IEnumerable<CPos> Neighbourhood(CPos cell)
		{
			for (var y = -1; y <= 1; y++)
				for (var x = -1; x <= 1; x++)
					yield return cell + new CVec(x, y);
		}

		bool CanPlace(BuildingInfo info, CPos topLeft, bool first)
		{
			return info.Tiles(topLeft).All(c => map.Contains(c) && !occupied.Contains(c) && (first || !reserved.Contains(c))
				&& map.Resources[c].Type == 0 && info.TerrainTypes.Contains(map.GetTerrainInfo(c).Type));
		}

		bool UnitPassable(CPos cell)
		{
			return map.Contains(cell) && tracked.Passable(map.GetTerrainInfo(cell).Type);
		}

		void Validate()
		{
			for (var a = 0; a < Spawns.Length; a++)
			{
				for (var b = a + 1; b < Spawns.Length; b++)
				{
					var (pa, pb) = (a, b);
					bool Passable(CPos c) => UnitPassable(c) && !obstacles.Contains(c)
						&& (!baseOwner.TryGetValue(c, out var o) || o == pa || o == pb);

					if (!LeagueMapLayout.Connected(Spawns[a], Spawns[b], Passable))
						Reasons.Add($"disconnected:Multi{a}-Multi{b}");
				}

				if (!LeagueMapLayout.HasCellWithin(Spawns[a], resourceCells, ResourceRadius))
					Reasons.Add($"no-resources:Multi{a}");
			}
		}
	}
}
