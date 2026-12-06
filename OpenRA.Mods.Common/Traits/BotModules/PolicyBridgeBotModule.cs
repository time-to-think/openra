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

using OpenRA.Traits;

namespace OpenRA.Mods.Common.Traits
{
	[Desc("Exchanges observations and orders with a local policy process from inside a modular bot during scripted matches.",
		"Uses the same protocol and settings as PolicyBot with EnableEconomy. Orders bypass the bot order queue.")]
	[TraitLocation(SystemActors.Player)]
	public sealed class PolicyBridgeBotModuleInfo : ConditionalTraitInfo
	{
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

			exchange = new PolicyExchange(player, true, player.World.IssueOrder);
		}

		void IBotTick.BotTick(IBot bot) => exchange?.Tick(bot.Player.World);

		void INotifyActorDisposing.Disposing(Actor self) => exchange?.Detach();
	}
}
