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
using OpenRA.FileSystem;
using OpenRA.Mods.Common.MapGenerator;
using OpenRA.Mods.Common.Traits;
using OpenRA.Primitives;

namespace OpenRA.Mods.Common.UtilityCommands
{
	sealed class GenerateLeagueMapCommand : IUtilityCommand
	{
		string IUtilityCommand.Name => "--generate-league-map";

		const string RulesYaml = @"World:
	-MapStartingLocations:
	-SpawnStartingUnits:
	ResourceLayer:
		RecalculateResourceDensity: False
	CrateSpawner:
		CheckboxEnabled: False
		CheckboxLocked: True
		CheckboxVisible: False
	MapOptions:
		ShortGameCheckboxEnabled: True
		ShortGameCheckboxLocked: True
		ShortGameCheckboxVisible: False
	TimeLimitManager:
		TimeLimitDefault: 0
		TimeLimitLocked: True
		TimeLimitDropdownVisible: False
Player:
	MissionObjectives:
		EndScriptedMatchAtFrameEnd: True
	Shroud:
		FogCheckboxEnabled: True
		FogCheckboxLocked: True
		FogCheckboxVisible: False
		ExploredMapCheckboxEnabled: False
		ExploredMapCheckboxLocked: True
		ExploredMapCheckboxVisible: False
	PlayerResources:
		SelectableCash: 4000
		DefaultCash: 4000
		DefaultCashDropdownLocked: True
		DefaultCashDropdownVisible: False
	ClassicProductionQueue@Building:
		PayUpFront: True
	ClassicProductionQueue@Infantry:
		PayUpFront: True
	ClassicProductionQueue@Vehicle:
		PayUpFront: True
	PolicyBot@external:
		Type: external
		Name: bot-duel-external
		EnableEconomy: True
	PolicyShadow:
PROC:
	Building:
		Footprint: _X_ xxx X=X ===
";

		// Duel maps leave unoccupied slots empty and give allied players a matching barracks.
		const string DuelWorldRules = @"
	SlotMapActors:
		ReplacementFactions: allies, england, france, germany
		Replacements:
			barr: tent";

		const string MessagesFtl = "bot-duel-external = External Policy\n";

		// The tileset is chosen by seed modulo the length of this list.
		static readonly string[] Tilesets = ["TEMPERAT", "SNOW", "DESERT"];

		sealed record Options(int Seed, string OutputDir, int Size, int Players, int Count, bool Duel);

		sealed record GenerationReport(int Seed, string Tileset, int[] Size, int Players, bool Valid,
			string[] Reasons, int[][] Spawns, string Directory, bool Duel);

		static Options Parse(string[] args)
		{
			if (args.Length < 3 || !Exts.TryParseInt32Invariant(args[1], out var seed))
				return null;

			int size = 96, players = 4, count = 1;
			var duel = false;
			foreach (var arg in args.Skip(3))
			{
				if (arg == "--duel")
				{
					duel = true;
					continue;
				}

				var parts = arg.Split('=');
				if (parts.Length != 2 || !Exts.TryParseInt32Invariant(parts[1], out var value) || value < 1)
					return null;

				switch (parts[0])
				{
					case "--size": size = value; break;
					case "--players": players = value; break;
					case "--count": count = value; break;
					default: return null;
				}
			}

			return new Options(seed, args[2], size, players, count, duel);
		}

		bool IUtilityCommand.ValidateArguments(string[] args)
		{
			return Parse(args) != null;
		}

		[Desc("SEED OUTPUT_DIR [--size=96] [--players=4] [--count=1] [--duel]",
			"Generate free-for-all league maps from the classic generator (4-way rotational symmetry for 4 players). " +
			"Valid maps are written to OUTPUT_DIR/ffa-<seed>; one JSON report line is printed per seed. " +
			"--duel writes OUTPUT_DIR/duel-<seed> with optional slots, free faction choice, and no bases for empty slots.")]
		void IUtilityCommand.Run(Utility utility, string[] args)
		{
			var options = Parse(args);

			// HACK: The engine code assumes that Game.modData is set.
			var modData = Game.ModData = utility.ModData;
			var generator = modData.DefaultRules.Actors[SystemActors.EditorWorld]
				.TraitInfos<IEditorMapGeneratorInfo>()
				.First(info => info.Type == "classic");

			for (var i = 0; i < options.Count; i++)
			{
				var report = Generate(modData, generator, options, options.Seed + i);
				Console.WriteLine(JsonSerializer.Serialize(report, JsonSerializerOptions.Web));
			}
		}

		static GenerationReport Generate(ModData modData, IEditorMapGeneratorInfo generator, Options options, int seed)
		{
			var tileset = Tilesets[(int)(((long)seed % Tilesets.Length + Tilesets.Length) % Tilesets.Length)];
			var args = new MapGenerationArgs
			{
				Generator = "classic",
				Tileset = tileset,
				Size = new Size(options.Size, options.Size),
				Title = Title(options, seed),
				Author = "OpenRA",
			};

			args.Options["Seed"] = FieldSaver.FormatValue(seed);
			args.Options["Players"] = FieldSaver.FormatValue(options.Players);
			args.Options["Symmetry"] = $"{options.Players}Rotations";
			var terrainInfo = modData.DefaultTerrainInfo[tileset];
			foreach (var o in generator.Options)
			{
				if (args.Options.ContainsKey(o.Id))
					continue;

				args.Options[o.Id] = o switch
				{
					MapGeneratorBooleanOption bo => FieldSaver.FormatValue(bo.Default),
					MapGeneratorIntegerOption io => FieldSaver.FormatValue(io.Default),
					MapGeneratorMultiIntegerChoiceOption mio => FieldSaver.FormatValue(mio.Default),
					MapGeneratorMultiChoiceOption mo => mo.DefaultFor(terrainInfo, options.Players),
					_ => throw new NotImplementedException($"Unhandled MapGeneratorOption type {o.GetType().Name}")
				};
			}

			var reasons = new System.Collections.Generic.List<string>();
			CPos[] spawns = [];
			string directory = null;
			try
			{
				var map = generator.Generate(modData, args);
				var builder = new LeagueMapBuilder(map, modData.DefaultRules);
				builder.Convert(options.Players, options.Duel);
				reasons.AddRange(builder.Reasons);
				spawns = builder.Spawns;
				if (reasons.Count == 0)
					directory = Save(map, options, seed);
			}
			catch (MapGenerationException e)
			{
				reasons.Add($"generation-failed:{e.Message}");
			}

			return new GenerationReport(seed, tileset, [options.Size, options.Size], options.Players, reasons.Count == 0,
				reasons.ToArray(), spawns.Select(s => new[] { s.X, s.Y }).ToArray(), directory, options.Duel);
		}

		static string Title(Options options, int seed) => options.Duel ? $"Duel League {seed}" : $"FFA League {seed}";

		internal static string Rules(bool duel) => duel
			? RulesYaml.Replace("	-SpawnStartingUnits:", "	-SpawnStartingUnits:" + DuelWorldRules)
				.Replace("PROC:", LeagueMapBotRules.PlayerRules + "PROC:")
			: RulesYaml;

		internal static string Messages(bool duel) => duel ? MessagesFtl + LeagueMapBotRules.Messages : MessagesFtl;

		static string Save(Map map, Options options, int seed)
		{
			map.Title = Title(options, seed);
			map.Author = "OpenRA";
			map.Visibility = 0;
			map.Categories = ["Conquest"];
			map.RuleDefinitions = new MiniYaml("", MiniYaml.FromString(Rules(options.Duel), "ffa-league-rules"));
			map.FluentMessageDefinitions = new MiniYaml("map.ftl");
			map.StagedMapFiles["map.ftl"] = Encoding.UTF8.GetBytes(Messages(options.Duel));

			var directory = Path.GetFullPath(Path.Combine(options.OutputDir, options.Duel ? $"duel-{seed}" : $"ffa-{seed}"));
			if (Directory.Exists(directory))
				Directory.Delete(directory, true);

			map.Save(new Folder(directory));
			return directory;
		}
	}
}
