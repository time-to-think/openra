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
	[Desc("Receives orders from a local policy process during scripted matches.")]
	[TraitLocation(SystemActors.Player)]
	public sealed class PolicyBotInfo : TraitInfo, IBotInfo
	{
		[FieldLoader.Require]
		[Desc("Internal id for this bot.")]
		public readonly string Type = null;

		[FieldLoader.Require]
		[FluentReference]
		[Desc("Human-readable name this bot uses.")]
		public readonly string Name = null;

		[Desc("Expose player economy and enable native harvest, production, and placement orders.")]
		public readonly bool EnableEconomy = false;

		string IBotInfo.Type => Type;
		string IBotInfo.Name => Name;

		public override object Create(ActorInitializer init) { return new PolicyBot(this); }
	}

	sealed class PolicyBot : IBot, ITick, INotifyActorDisposing
	{
		readonly PolicyBotInfo info;
		Player player;
		PolicyExchange exchange;

		public PolicyBot(PolicyBotInfo info)
		{
			this.info = info;
		}

		IBotInfo IBot.Info => info;
		Player IBot.Player => player;

		void IBot.Activate(Player p)
		{
			if (p.World.IsReplay)
				return;

			player = p;
			exchange = new PolicyExchange(p, info.EnableEconomy, p.World.IssueOrder);
		}

		void IBot.QueueOrder(Order order) => player.World.IssueOrder(order);

		void ITick.Tick(Actor self) => exchange?.Tick(self.World);

		void INotifyActorDisposing.Disposing(Actor self) => exchange?.Detach();
	}
}
