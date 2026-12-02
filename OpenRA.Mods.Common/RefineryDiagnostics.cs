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
using OpenRA.Mods.Common.Activities;
using OpenRA.Mods.Common.Traits;

namespace OpenRA.Mods.Common
{
	static class RefineryDiagnostics
	{
		const string TraceVariable = "OPENRA_REFINERY_TRACE";
		static readonly string TracePath = Environment.GetEnvironmentVariable(TraceVariable);
		static StreamWriter stream;
		static bool writeFailed;

		public static bool Enabled(World world) => !writeFailed && !string.IsNullOrEmpty(TracePath) && Game.IsScriptedMatch(world);

		static RefineryDiagnostics()
		{
			if (!string.IsNullOrEmpty(TracePath))
				Game.ScriptedMatchEnding += End;
		}

		static void Write<T>(T value, bool flush = false)
		{
			if (writeFailed)
				return;

			try
			{
				stream ??= new StreamWriter(new FileStream(TracePath, FileMode.CreateNew, FileAccess.Write, FileShare.Read));
				stream.WriteLine(JsonSerializer.Serialize(value));
				if (flush)
					stream.Flush();
			}
			catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException or NotSupportedException)
			{
				writeFailed = true;
				Log.Write("debug", $"Refinery trace disabled: {e.Message}");
			}
		}

		static void End(World world, string reason)
		{
			if (world != null)
				Write(new { kind = "end", tick = world.WorldTick, reason }, flush: true);
		}

		static bool MovingToDock(Actor actor) =>
			actor.CurrentActivity?.DebugLabelComponents().Contains(nameof(MoveToDock)) == true;

		public static Action<bool> ObserveBlockedStep(Actor actor, Mobile mobile, CPos cell, Actor ignoredActor, bool temporaryBlocker, bool lookahead)
		{
			if (actor.Disposed || !actor.Info.HasTraitInfo<HarvesterInfo>())
				return null;

			var dockClient = actor.TraitOrDefault<Harvester>()?.DockClientManager;
			var host = dockClient?.ReservedHostActor;
			if (host == null || !MovingToDock(actor) || !host.Info.HasTraitInfo<RefineryInfo>())
				return null;

			var isPort = cell == actor.World.Map.CellContaining(dockClient.ReservedHost.DockPosition);
			Actor blocker = null;

			// Ignoring one occupant must make this very cell enterable under the same native movement check.
			if (!temporaryBlocker && ignoredActor == null)
				foreach (var other in actor.World.ActorMap.GetActorsAt(cell))
					if (other != actor && mobile.CanEnterCell(cell, other))
					{
						blocker = other;
						break;
					}

			var harvester = blocker is { Disposed: false } ? blocker.TraitOrDefault<Harvester>() : null;
			var cause = blocker == null ? "unknown"
				: harvester == null ? "other"
				: (dockClient.ReservedHost as DockHost)?.DockedClientActor == blocker ? "docked_here"
				: MovingToDock(blocker) ? "returning_harvester"
				: "other_harvester";
			return waiting =>
			{
				if (waiting ? !lookahead : isPort)
					Write(new
					{
						kind = waiting ? "move_wait" : "port_step_failed",
						tick = actor.World.WorldTick,
						slot = actor.Owner.InternalName,
						actor = actor.ActorID,
						host = host.ActorID,
						port = isPort,
						lookahead,
						blocker = blocker?.ActorID,
						blockerType = blocker?.Info.Name,
						blockerSlot = blocker?.Owner.InternalName,
						blockerHost = harvester?.DockClientManager.ReservedHostActor?.ActorID,
						cause,
					});
			};
		}

		public static void Dock(string kind, Actor actor, Actor host, IDockHost dock)
		{
			if (actor.Info.HasTraitInfo<HarvesterInfo>() && (host == null || host.Info.HasTraitInfo<RefineryInfo>()))
				Write(new
				{
					kind,
					tick = actor.World.WorldTick,
					slot = actor.Owner.InternalName,
					actor = actor.ActorID,
					host = host?.ActorID,
					reservations = (dock as DockHost)?.ReservationCount,
				});
		}

		public static void Bale(Actor actor, Actor host, int requested, int accepted)
		{
			if (requested > 0 && host.Info.HasTraitInfo<RefineryInfo>())
				Write(new
				{
					kind = "bale",
					tick = actor.World.WorldTick,
					slot = actor.Owner.InternalName,
					actor = actor.ActorID,
					host = host.ActorID,
					requested,
					accepted,
				});
		}

		public static void Storage(Actor host, int requested, int accepted, int credited, int? storageFree)
		{
			if (requested == 0)
				return;

			Write(new
			{
				kind = "refinery_credit",
				tick = host.World.WorldTick,
				slot = host.Owner.InternalName,
				host = host.ActorID,
				requested,
				accepted,
				credited,
				storageFree,
			});
		}
	}
}
