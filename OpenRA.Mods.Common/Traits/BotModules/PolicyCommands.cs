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
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	/// <summary>
	/// Policy actions that mirror orders the native bot modules issue outside unit control.
	/// Each order is constructed exactly as the corresponding bot module constructs it.
	/// </summary>
	public static class PolicyCommands
	{
		public const string PowerDownOrder = "PowerDown";

		// Queue requests target the shared player actor, so they are deduplicated by content instead of by actor.
		public static bool IsQueueRequest(DuelPolicyOrder request) => request?.Action is "produce" or "place" or "cancel" or "support";

		public static string DuplicateKey(DuelPolicyOrder request) => IsQueueRequest(request)
			? $"{request.Actor}|{request.Action}|{request.Queue}|{request.Item}|{request.X}|{request.Y}"
			: $"{request?.Actor}";

		public static bool CanPowerDown(Actor actor) =>
			actor.TraitsImplementing<ToggleConditionOnOrder>().Any(t => t.Info.OrderName == PowerDownOrder && !t.IsTraitDisabled && !t.IsTraitPaused);

		public static bool CanSell(Actor actor) => actor.TraitOrDefault<Sellable>() is { IsTraitDisabled: false };

		public static bool CanRally(Actor actor) => actor.TraitOrDefault<RallyPoint>() != null;

		// Mirrors HarvesterBotModule.RespondToAttack.
		public static Actor DockFor(Actor actor) =>
			actor.TraitOrDefault<Harvester>() != null && actor.TraitOrDefault<DockClientManager>() is DockClientManager docks
				? PolicyTokens.PathChoice(PolicyTokens.Blind,
					docks.ClosestDock(null, forceEnter: true, ignoreOccupancy: true)?.Actor, () => NearestDock(actor, docks)) : null;

		// Ignores passability, so that a route cut under fog does not change which actions are legal.
		static Actor NearestDock(Actor actor, DockClientManager docks) =>
			actor.World.ActorsWithTrait<IDockHost>().Select(host => host.Actor).Distinct()
				.Where(host => docks.AvailableDockHosts(host, forceEnter: true, ignoreOccupancy: true).Any())
				.OrderBy(host => (host.Location - actor.Location).LengthSquared)
				.ThenBy(host => host.ActorID)
				.FirstOrDefault();

		public static Order PowerDown(Actor actor) => new(PowerDownOrder, null, false, groupedActors: [actor]);

		public static Order Sell(Actor actor) => new("Sell", actor, Target.FromActor(actor), false);

		public static Order Dock(Actor actor, Actor dock) => new("Dock", actor, Target.FromActor(dock), false);

		public static Order Rally(World world, Actor actor, CPos cell) =>
			new("SetRallyPoint", actor, Target.FromCell(world, cell), false) { SuppressVisualFeedback = true };

		// SelectDirectionalTarget reads uint.MaxValue in ExtraData as "no direction picked", as SupportPowerBotModule sends it.
		public static Order Support(World world, Actor playerActor, string key, CPos cell) =>
			new(key, playerActor, Target.FromCell(world, cell), false) { SuppressVisualFeedback = true, ExtraData = uint.MaxValue };

		public static string Validate(Player player, Actor actor, DuelPolicyOrder request, out Order order)
		{
			order = null;
			switch (request.Action)
			{
				case "power_down":
					if (!CanPowerDown(actor))
						return "cannot-power-down";

					order = PowerDown(actor);
					return null;

				case "sell":
					if (!CanSell(actor))
						return "cannot-sell";

					order = Sell(actor);
					return null;

				case "dock":
					if (DockFor(actor) is not Actor dock)
						return "cannot-dock";

					order = Dock(actor, dock);
					return null;

				case "rally":
					if (!request.TryGetMoveCell(out var cell) || !player.World.Map.Contains(cell))
						return "invalid-cell";

					if (!CanRally(actor))
						return "cannot-rally";

					order = Rally(player.World, actor, cell);
					return null;

				default:
					return "invalid-action";
			}
		}

		public static SupportPowerInstance OwnedPower(Player player, string key) =>
			key != null && player.PlayerActor.TraitOrDefault<SupportPowerManager>() is SupportPowerManager manager &&
			manager.Powers.TryGetValue(key, out var power) && !power.Disabled ? power : null;

		public static bool SupportReady(Player player, string key) => OwnedPower(player, key) is { Ready: true };

		public static string ValidateSupport(Player player, DuelPolicyOrder request, out Order order)
		{
			order = null;
			if (request.Actor != player.PlayerActor.ActorID)
				return "invalid-actor";

			if (OwnedPower(player, request.Item) is not SupportPowerInstance power)
				return "invalid-item";

			if (!power.Ready)
				return "cannot-support";

			if (!request.TryGetMoveCell(out var cell) || !player.World.Map.Contains(cell))
				return "invalid-cell";

			order = Support(player.World, player.PlayerActor, request.Item, cell);
			return null;
		}

		/// <summary>Judges a grouped order: accepted or legal when any grouped actor is; otherwise the first actor's reason.</summary>
		public static (bool Engine, bool Mask, string Reason, BotOrderBlocker Blocker) CombineGrouped(
			IEnumerable<(bool Engine, bool Mask, string Reason, BotOrderBlocker Blocker)> judgements)
		{
			var all = judgements.ToArray();
			if (all.Length == 0)
				return (false, false, "other", null);

			var engine = all.Any(j => j.Engine);
			return all.Any(j => j.Mask) ? (engine, true, null, null) : (engine, false, all[0].Reason, all[0].Blocker);
		}

		public static object[] SupportPowersView(Player player) =>
			player.PlayerActor.TraitOrDefault<SupportPowerManager>() is SupportPowerManager manager
				? manager.Powers.Values.Where(p => !p.Disabled).OrderBy(p => p.Key, System.StringComparer.Ordinal)
					.Select(p => (object)new { key = p.Key, ready = p.Ready }).ToArray()
				: [];
	}
}
