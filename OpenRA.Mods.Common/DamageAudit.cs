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
using System.IO;
using System.Runtime.CompilerServices;
using System.Text.Json;
using OpenRA.GameRules;
using OpenRA.Traits;

namespace OpenRA.Mods.Common
{
	// Offline only. Never attach privileged events to player observations or synchronized state.
	static class DamageAudit
	{
		static readonly string Labels = Environment.GetEnvironmentVariable("OPENRA_STRUCTURE_LABELS");
		static readonly bool Enabled = !string.IsNullOrWhiteSpace(Labels) && Environment.GetEnvironmentVariable("OPENRA_DAMAGE_AUDIT") == "1";
		static readonly ConditionalWeakTable<Damage, WeaponInfo> Weapons = new();
		static readonly Dictionary<WeaponInfo, string> Names = new();
		static World current;
		static StreamWriter writer;

		// Associate by identity so chained damage never inherits an outer hit's weapon.
		public static Damage Tag(Damage damage, WeaponInfo weapon)
		{
			if (Enabled && weapon != null)
				Weapons.Add(damage, weapon);

			return damage;
		}

		public static void Begin(World world)
		{
			if (!Enabled || current == world || !Game.IsScriptedMatch(world))
				return;

			if (current != null)
				End(current, null);

			current = world;
			Game.ScriptedMatchEnding += End;
			foreach (var pair in world.Map.Rules.Weapons)
				Names.TryAdd(pair.Value, pair.Key);

			try
			{
				var path = Path.GetFullPath(Labels + ".damage.jsonl");
				Directory.CreateDirectory(Path.GetDirectoryName(path));
				writer = new StreamWriter(new FileStream(path, FileMode.Create, FileAccess.Write, FileShare.Read));
			}
			catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException or NotSupportedException)
			{
				Log.Write("debug", $"Damage audit disabled: {e.Message}");
			}
		}

		public static void Record(Actor target, Actor source, Damage original, int damage, bool killed)
		{
			if (!Enabled || damage <= 0)
				return;

			Begin(target.World);
			if (writer == null || current != target.World)
				return;

			var weapon = Weapons.TryGetValue(original, out var info) ? Names.GetValueOrDefault(info) : null;
			try
			{
				writer.WriteLine(JsonSerializer.Serialize(new
				{
					tick = current.WorldTick,
					attacker = source?.Owner?.Playable == true ? source.Owner.InternalName : "",
					victim = target.Owner?.InternalName ?? "",
					source = source?.Info.Name ?? "",
					target = target.Info.Name,
					weapon = weapon ?? "",
					damage,
					killed,
					source_id = source == null ? -1L : source.ActorID,
					target_id = target.ActorID,
				}));
				writer.Flush();
			}
			catch (IOException e)
			{
				Log.Write("debug", $"Damage audit disabled: {e.Message}");
				Close();
			}
		}

		static void End(World world, string reason)
		{
			Game.ScriptedMatchEnding -= End;
			current = null;
			Names.Clear();
			Weapons.Clear();
			Close();
		}

		static void Close()
		{
			var stream = writer;
			writer = null;
			try
			{
				stream?.Dispose();
			}
			catch (IOException e)
			{
				Log.Write("debug", $"Damage audit close failed: {e.Message}");
			}
		}
	}
}
