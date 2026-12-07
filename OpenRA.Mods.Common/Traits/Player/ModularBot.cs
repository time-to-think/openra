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
using OpenRA.Support;
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	[Desc("Bot that uses BotModules.")]
	[TraitLocation(SystemActors.Player)]
	public sealed class ModularBotInfo : TraitInfo, IBotInfo
	{
		[FieldLoader.Require]
		[Desc("Internal id for this bot.")]
		public readonly string Type = null;

		[FluentReference]
		[Desc("Human-readable name this bot uses.")]
		public readonly string Name = null;

		[Desc("Minimum portion of pending orders to issue each tick (e.g. 5 issues at least 1/5th of all pending orders). " +
			"Excess orders remain queued for subsequent ticks.")]
		public readonly int MinOrderQuotientPerTick = 5;

		string IBotInfo.Type => Type;

		string IBotInfo.Name => Name;

		public override object Create(ActorInitializer init) { return new ModularBot(this, init); }
	}

	public sealed class ModularBot : ITick, IBot, INotifyDamage
	{
		public bool IsEnabled;

		readonly ModularBotInfo info;
		readonly World world;
		readonly Queue<Order> orders = [];

		Player player;

		IBotTick[] tickModules;
		IBotRespondToAttack[] attackResponseModules;

		IBotInfo IBot.Info => info;
		Player IBot.Player => player;

		public ModularBot(ModularBotInfo info, ActorInitializer init)
		{
			this.info = info;
			world = init.World;

			// Mirrors the activation in Player: the player actor's remaining traits are created, enabling the modules,
			// before Activate restores the shared stream.
			var owner = init.Self.Owner;
			if (owner.IsBot && owner.BotType == info.Type && Game.IsHost && !world.IsReplay)
			{
				privateRandom = PolicyBridgeBotModule.PrivateRandomFor(owner, init.Self.Info);
				if (privateRandom != null)
					sharedRandom = world.ExchangeLocalRandom(privateRandom);
			}
		}

		// Called by the host's player creation code
		public void Activate(Player p)
		{
			// Bot logic is not allowed to affect world state, and can only act by issuing orders
			// These orders are recorded in the replay, so bots shouldn't be enabled during replays
			if (sharedRandom != null)
			{
				world.ExchangeLocalRandom(sharedRandom);
				sharedRandom = null;
			}

			if (p.World.IsReplay)
				return;

			IsEnabled = true;
			player = p;
			FogAudit = BotFogAudit.Create(p);
			OrderCapture = BotOrderCapture.Create(p);
			tickModules = p.PlayerActor.TraitsImplementing<IBotTick>().ToArray();
			attackResponseModules = p.PlayerActor.TraitsImplementing<IBotRespondToAttack>().ToArray();
			foreach (var ibe in p.PlayerActor.TraitsImplementing<IBotEnabled>())
				RunModule(ibe, () => ibe.BotEnabled(this));
		}

		// A relay bot's native modules draw from a private stream, so withholding their orders leaves the shared
		// local stream, and with it every other bot's decisions, as if the modules were absent.
		// The policy bridge itself keeps the shared stream.
		readonly MersenneTwister privateRandom;
		MersenneTwister sharedRandom;

		void RunModule(object module, Action action)
		{
			if (privateRandom == null || module is PolicyBridgeBotModule)
			{
				action();
				return;
			}

			var shared = world.ExchangeLocalRandom(privateRandom);
			try
			{
				action();
			}
			finally
			{
				world.ExchangeLocalRandom(shared);
			}
		}

		internal BotFogAudit FogAudit { get; private set; }
		internal BotOrderCapture OrderCapture { get; set; }

		// Set by a relay policy module: captured orders are delivered to the policy instead of the world.
		internal bool WithholdOrders { get; set; }

		void IBot.QueueOrder(Order order)
		{
			FogAudit?.Record(order);
			OrderCapture?.Record(order);
			if (!WithholdOrders || OrderCapture.IsPassthrough(order))
				orders.Enqueue(order);
		}

		void ITick.Tick(Actor self)
		{
			if (!IsEnabled || self.World.IsLoadingGameSave)
				return;

			using (new PerfSample("bot_tick"))
			{
				Sync.RunUnsynced(Game.Settings.Debug.SyncCheckBotModuleCode, world, () =>
				{
					foreach (var t in tickModules)
						if (t.IsTraitEnabled())
							RunModule(t, () => t.BotTick(this));
				});
			}

			var ordersToIssueThisTick = Math.Min((orders.Count + info.MinOrderQuotientPerTick - 1) / info.MinOrderQuotientPerTick, orders.Count);
			for (var i = 0; i < ordersToIssueThisTick; i++)
				world.IssueOrder(orders.Dequeue());
		}

		void INotifyDamage.Damaged(Actor self, AttackInfo e)
		{
			if (!IsEnabled || self.World.IsLoadingGameSave)
				return;

			using (new PerfSample("bot_attack_response"))
			{
				Sync.RunUnsynced(Game.Settings.Debug.SyncCheckBotModuleCode, world, () =>
				{
					foreach (var t in attackResponseModules)
						if (t.IsTraitEnabled())
							RunModule(t, () => t.RespondToAttack(this, self, e));
				});
			}
		}
	}
}
