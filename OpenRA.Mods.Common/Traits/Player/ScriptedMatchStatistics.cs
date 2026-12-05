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
using OpenRA.Primitives;
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	[TraitLocation(SystemActors.Player)]
	[Desc("Passively records evaluation statistics for scripted match result files. Has no gameplay effect.")]
	public class ScriptedMatchStatisticsInfo : TraitInfo
	{
		public override object Create(ActorInitializer init) { return new ScriptedMatchStatistics(init.Self); }
	}

	public class ScriptedMatchStatistics : IScriptedMatchStatistics, INotifyOtherProduction, INotifyAppliedDamage, INotifyWinStateChanged
	{
		readonly Actor self;
		readonly List<MatchProducedUnit> produced = [];
		PlayerResources resources;

		public int? EliminatedTick { get; private set; }
		public int? FirstEnemyBuildingDamageTick { get; private set; }
		public IReadOnlyList<MatchProducedUnit> Produced => produced;

		public ScriptedMatchStatistics(Actor self)
		{
			this.self = self;
		}

		public int AssetValue
		{
			get
			{
				resources ??= self.TraitOrDefault<PlayerResources>();
				var value = resources != null ? resources.Cash + resources.Resources : 0;
				foreach (var a in self.World.Actors)
					if (a.Owner == self.Owner && a.IsInWorld && !a.IsDead)
						value += a.Info.TraitInfoOrDefault<ValuedInfo>()?.Cost ?? 0;

				return value;
			}
		}

		void INotifyOtherProduction.UnitProducedByOther(Actor self, Actor producer, Actor produced, string productionType, TypeDictionary init)
		{
			if (produced.Owner == self.Owner)
				this.produced.Add(new MatchProducedUnit(self.World.WorldTick, produced.Info.Name));
		}

		void INotifyAppliedDamage.AppliedDamage(Actor self, Actor damaged, AttackInfo e)
		{
			// Health notifies the attacker's player actor, so self is the attacking actor here.
			if (FirstEnemyBuildingDamageTick != null || e.Damage.Value <= 0 || damaged.Owner == null)
				return;

			if (self.Owner == this.self.Owner && damaged.Owner.RelationshipWith(self.Owner) == PlayerRelationship.Enemy
				&& damaged.Info.HasTraitInfo<BuildingInfo>())
				FirstEnemyBuildingDamageTick = self.World.WorldTick;
		}

		void INotifyWinStateChanged.OnPlayerWon(Player player) { }

		void INotifyWinStateChanged.OnPlayerLost(Player player)
		{
			EliminatedTick = player.World.WorldTick;
		}
	}
}
