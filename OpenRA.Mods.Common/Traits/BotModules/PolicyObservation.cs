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
using System.Text.Json.Serialization;
using OpenRA.Mods.Common.Projectiles;
using OpenRA.Mods.Common.Warheads;
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	static class PolicyObservation
	{
		public static Dictionary<uint, Actor> FindActors(Player player) => player.World.Actors
			.Where(a => a.IsInWorld && !a.IsDead && a.OccupiesSpace != null && a.TraitOrDefault<Health>() != null &&
				(a.Owner == player || IsVisibleEnemy(player, a)))
			.OrderBy(a => a.ActorID)
			.ToDictionary(a => a.ActorID);

		public static bool IsVisibleEnemy(Player player, Actor actor) =>
			actor.Owner != null && !actor.Owner.NonCombatant &&
			player.RelationshipWith(actor.Owner) == PlayerRelationship.Enemy &&
			(PolicyTokens.Enabled ? PolicyTokens.VisibleCell(player, actor) != null
				: player.Shroud.IsVisible(actor.CenterPosition) && actor.CanBeViewedByPlayer(player));

		public static object Create(Player player, int episode, Dictionary<uint, Actor> actors, RejectedPolicyOrder[] rejectedOrders,
			PolicyEconomy economy, BotOrderEntry[] botOrders = null)
		{
			var world = player.World;
			var bounds = world.Map.Bounds;
			var tokens = PolicyTokens.Enabled;
			var enemies = tokens ? actors.Values.Where(a => a.Owner != player).ToArray() : null;
			var frozen = tokens ? PolicyTokens.Frozen(player, enemies.Select(a => a.ActorID).ToHashSet()) : null;
			if (tokens && PolicyTokenAudit.Enabled)
				PolicyTokenAudit.Record(player, enemies.Select(a => (a, TokenCell(player, a))), frozen);

			return new Observation(
				"observation", DuelPolicyProtocol.Version, player.PlayerReference.Name, episode, world.WorldTick,
				new { bounds.Left, bounds.Top, bounds.Right, bounds.Bottom },
				actors.Values.Select(a => tokens ? TokenView(player, a, economy, enemies) : ActorView(player, a, economy)).ToArray(),
				tokens ? [] : world.Effects.OfType<Bullet>().Where(b => player.Shroud.IsVisible(b.Position)).Select(b => ProjectileView(player, b)).ToArray(),
				rejectedOrders,
				economy?.CreateView(actors.Values))
			{
				Frozen = frozen,
				Grid = tokens ? PolicyTokens.Grid(player) : null,
				BotOrders = botOrders,
				BotOrdersCount = botOrders?.Length,
				BotSquads = PolicySquads.ForBotOrders(player, botOrders)
			};
		}

		sealed record Observation(
			string Kind, int Version, string Slot, int Episode, int Tick, object Map, object[] Actors,
			object[] Projectiles, RejectedPolicyOrder[] RejectedOrders,
			[property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] object Economy)
		{
			[JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
			public FrozenToken[] Frozen { get; init; }

			[JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
			public GridView Grid { get; init; }

			[JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
			public BotOrderEntry[] BotOrders { get; init; }

			[JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
			public int? BotOrdersCount { get; init; }

			[JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
			public PolicySquads.BotSquadsView BotSquads { get; init; }
		}

		// Enemy tokens report a currently visible occupied cell; own actors report their location.
		static CPos TokenCell(Player player, Actor actor) =>
			actor.Owner == player ? actor.Location : PolicyTokens.VisibleCell(player, actor) ?? actor.Location;

		static object TokenView(Player player, Actor actor, PolicyEconomy economy, Actor[] enemies)
		{
			var health = actor.Trait<Health>();
			var own = actor.Owner == player;
			var mobile = actor.TraitOrDefault<Mobile>();
			var position = actor.CenterPosition;
			var cell = TokenCell(player, actor);
			var attackTargets = own && actor.TraitsImplementing<AttackBase>().Any(a => !a.IsTraitDisabled && !a.IsTraitPaused)
				? PolicyOrders.AttackTargets(actor, enemies) : null;
			return new
			{
				id = actor.ActorID,
				type = actor.Info.Name,
				own,
				owner = actor.Owner.PlayerReference.Name,
				position.X,
				position.Y,
				position.Z,
				cellX = cell.X,
				cellY = cell.Y,
				hp = health.HP,
				maxHp = health.MaxHP,
				facing = actor.TraitOrDefault<IFacing>()?.Facing.Angle,
				idle = own ? actor.IsIdle : (bool?)null,
				speed = own ? mobile?.MovementSpeedForCell(cell) : null,
				legalActions = own ? LegalActions(player, actor, mobile, economy, true, attackTargets) : null,
				attackTargets,
				activity = own ? PolicyTokens.Activity(actor) : null,
				cargo = own ? PolicyTokens.Cargo(actor) : null
			};
		}

		static object ActorView(Player player, Actor actor, PolicyEconomy economy)
		{
			var health = actor.Trait<Health>();
			var own = actor.Owner == player;
			var mobile = actor.TraitOrDefault<Mobile>();
			var position = actor.CenterPosition;
			var cell = actor.Location;
			return new
			{
				id = actor.ActorID,
				type = actor.Info.Name,
				own,
				owner = actor.Owner.PlayerReference.Name,
				position.X,
				position.Y,
				position.Z,
				cellX = cell.X,
				cellY = cell.Y,
				hp = health.HP,
				maxHp = health.MaxHP,
				facing = actor.TraitOrDefault<IFacing>()?.Facing.Angle,
				idle = own ? actor.IsIdle : (bool?)null,
				speed = own ? mobile?.MovementSpeedForCell(cell) : null,
				legalActions = own ? LegalActions(player, actor, mobile, economy, false, null) : null,
				terrain = own && mobile != null ? TerrainView(player, mobile, cell) : null,
				weapons = actor.TraitsImplementing<Armament>().Select(a => WeaponView(a, own)).ToArray()
			};
		}

		static int[] TerrainView(Player player, Mobile mobile, CPos center)
		{
			var shroud = player.Shroud;
			return PolicyTerrain.CreateView(center, player.World.Map.Contains,
				cell => shroud.IsExplored(cell) && shroud.IsVisible(cell), mobile.CanExistInCell);
		}

		static List<string> LegalActions(Player player, Actor actor, Mobile mobile, PolicyEconomy economy, bool tokens, uint[] attackTargets)
		{
			var actions = new List<string>(4) { "noop", "stop" };
			var canMove = PolicyOrders.CanMove(mobile);
			if (canMove)
				actions.Add("move");

			if (actor.TraitsImplementing<AttackBase>().Any(a => !a.IsTraitDisabled && !a.IsTraitPaused))
			{
				// In token mode attack is listed only with a target the validator would accept.
				if (!tokens || attackTargets != null)
					actions.Add("attack");

				if (tokens && canMove && actor.TraitOrDefault<AttackMove>() != null)
					actions.Add("attack_move");
			}

			if (economy?.CanHarvest(actor) == true)
				actions.Add("harvest");

			if (tokens && PolicyOrders.CanDeploy(actor))
				actions.Add("deploy");

			if (tokens && PolicyOrders.CanRepair(player, actor))
				actions.Add("repair");

			if (tokens)
			{
				if (PolicyCommands.CanPowerDown(actor))
					actions.Add("power_down");

				if (PolicyCommands.CanSell(actor))
					actions.Add("sell");

				if (PolicyCommands.DockFor(actor) != null)
					actions.Add("dock");

				if (PolicyCommands.CanRally(actor))
					actions.Add("rally");
			}

			return actions;
		}

		static object WeaponView(Armament armament, bool own)
		{
			var weapon = armament.Weapon;
			return new
			{
				name = armament.Info.Weapon,
				range = own ? armament.MaxRange().Length : armament.Info.ModifiedRange.Length,
				minRange = weapon.MinRange.Length,
				weapon.ReloadDelay,
				fireDelay = own ? armament.FireDelay : (int?)null,
				weapon.Burst,
				burstRemaining = own ? armament.Burst : (int?)null,
				active = own ? !armament.IsTraitDisabled && !armament.IsTraitPaused : (bool?)null,
				projectileSpeeds = weapon.Projectile is BulletInfo bullet ? bullet.Speed.Select(s => s.Length).ToArray() : [],
				damageWarheads = weapon.Warheads.OfType<DamageWarhead>().Select(DamageView).ToArray()
			};
		}

		static object DamageView(DamageWarhead warhead)
		{
			var spread = warhead as SpreadDamageWarhead;
			return new
			{
				warhead.Damage,
				warhead.Versus,
				falloff = spread?.Falloff.ToArray(),
				range = spread == null ? null : spread.Range.IsDefault
					? Enumerable.Range(0, spread.Falloff.Length).Select(i => i * spread.Spread.Length).ToArray()
					: spread.Range.Select(r => r.Length).ToArray()
			};
		}

		static object ProjectileView(Player player, Bullet bullet)
		{
			var own = bullet.SourceOwner == player;
			var revealTarget = player.Shroud.IsVisible(bullet.TargetPosition);
			return new
			{
				own,
				bullet.Position.X,
				bullet.Position.Y,
				bullet.Position.Z,
				velocityX = bullet.Velocity.X,
				velocityY = bullet.Velocity.Y,
				velocityZ = bullet.Velocity.Z,
				targetX = revealTarget ? bullet.TargetPosition.X : (int?)null,
				targetY = revealTarget ? bullet.TargetPosition.Y : (int?)null,
				targetZ = revealTarget ? bullet.TargetPosition.Z : (int?)null,
				ticksRemaining = revealTarget ? bullet.TicksRemaining : (int?)null
			};
		}
	}
}
