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

using System.Linq;
using OpenRA.Support;
using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	[Desc("Exchanges observations and orders with a local policy process from inside a modular bot during scripted matches.",
		"Uses the same protocol and settings as PolicyBot with EnableEconomy. Orders bypass the bot order queue.")]
	[TraitLocation(SystemActors.Player)]
	public sealed class PolicyBridgeBotModuleInfo : ConditionalTraitInfo
	{
		[Desc("Withhold every order the modular bot queues and deliver it to the policy in the botOrders field of observations instead.")]
		public readonly bool RelayBotOrders = false;

		public override object Create(ActorInitializer init) { return new PolicyBridgeBotModule(this); }
	}

	sealed class PolicyBridgeBotModule : ConditionalTrait<PolicyBridgeBotModuleInfo>, IBotEnabled, IBotTick, INotifyActorDisposing
	{
		PolicyExchange exchange;

		public PolicyBridgeBotModule(PolicyBridgeBotModuleInfo info)
			: base(info) { }

		void IBotEnabled.BotEnabled(IBot bot)
		{
			var player = bot.Player;
			if (IsTraitDisabled || player.World.IsReplay)
				return;

			if (Info.RelayBotOrders && bot is ModularBot modular)
			{
				modular.WithholdOrders = true;
				var capture = BotOrderCapture.EnableRelay(modular, player);
				exchange = new PolicyExchange(player, true, player.World.IssueOrder, capture.DrainRelay);
				return;
			}

			exchange = new PolicyExchange(player, true, player.World.IssueOrder);
		}

		// Seeded from the scripted seed and the player slot so a relay seat's native modules replay deterministically.
		internal static MersenneTwister PrivateRandomFor(Player player)
		{
			if (player.World.IsReplay || !player.PlayerActor.TraitsImplementing<PolicyBridgeBotModule>().Any(m => !m.IsTraitDisabled && m.Info.RelayBotOrders))
				return null;

			return player.World.CreatePrivateLocalRandom(player.PlayerReference.Name);
		}

		void IBotTick.BotTick(IBot bot) => exchange?.Tick(bot.Player.World);

		void INotifyActorDisposing.Disposing(Actor self) => exchange?.Detach();
	}
}
