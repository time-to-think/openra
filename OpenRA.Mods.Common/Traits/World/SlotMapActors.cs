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
using System.Linq;
using OpenRA.Primitives;
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	[TraitLocation(SystemActors.World)]
	[Desc("Adapts map actors to the lobby: actors of playable slots without a client are not spawned,",
		"and actors owned by players of the listed factions are spawned as their configured replacement type.")]
	public class SlotMapActorsInfo : TraitInfo<SlotMapActors>
	{
		[Desc("Factions whose map actors are replaced.")]
		public readonly HashSet<string> ReplacementFactions = [];

		[Desc("Map actor type replacements, as original: replacement.")]
		public readonly Dictionary<string, string> Replacements = [];
	}

	public class SlotMapActors : IPreventMapSpawn
	{
		HashSet<(string Type, CPos Location)> emptySlotActors;

		bool IPreventMapSpawn.PreventMapSpawn(World world, ActorReference actorReference)
		{
			// SpawnMapActors has already transferred actors of absent players to the world owner,
			// so the original owner is recovered from the map definitions.
			emptySlotActors ??= EmptySlotActors(world);
			var location = actorReference.GetOrDefault<LocationInit>()?.Value;
			if (location != null && emptySlotActors.Contains((actorReference.Type, location.Value)))
				return true;

			var info = world.WorldActor.Info.TraitInfo<SlotMapActorsInfo>();
			var ownerName = actorReference.Get<OwnerInit>().InternalName;
			var owner = world.Players.FirstOrDefault(p => p.InternalName == ownerName);
			if (owner != null && info.ReplacementFactions.Contains(owner.Faction.InternalName)
				&& info.Replacements.TryGetValue(actorReference.Type, out var replacement))
				actorReference.Type = replacement;

			return false;
		}

		static HashSet<(string Type, CPos Location)> EmptySlotActors(World world)
		{
			var result = new HashSet<(string Type, CPos Location)>();
			var players = new MapPlayers(world.Map.PlayerDefinitions).Players;
			foreach (var kv in world.Map.ActorDefinitions)
			{
				var reference = new ActorReference(kv.Value.Value, kv.Value);
				var owner = reference.Get<OwnerInit>().InternalName;
				var location = reference.GetOrDefault<LocationInit>();
				if (location == null || world.Players.Any(p => p.InternalName == owner))
					continue;

				if (players.TryGetValue(owner, out var pr) && pr.Playable)
					result.Add((reference.Type, location.Value));
			}

			return result;
		}
	}
}
