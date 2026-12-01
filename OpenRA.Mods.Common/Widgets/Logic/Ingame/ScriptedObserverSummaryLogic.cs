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
using System.Globalization;
using System.Linq;
using OpenRA.Mods.Common.Traits;
using OpenRA.Primitives;
using OpenRA.Widgets;

namespace OpenRA.Mods.Common.Widgets.Logic
{
	public class ScriptedObserverSummaryLogic : ChromeLogic
	{
		[ObjectCreator.UseCtor]
		public ScriptedObserverSummaryLogic(World world, Widget widget)
		{
			if (world.LocalPlayer != null || !Game.HasScriptedSpectatorControls(world))
				return;

			var players = world.Players.Where(p => p.Playable && !p.NonCombatant).ToArray();
			if (players.Length == 0)
				return;

			var rows = widget.Get<ScrollPanelWidget>("ROWS");
			var template = rows.Get<ContainerWidget>("ROW");
			rows.RemoveChildren();
			rows.Layout = new GridLayout(rows);
			if (players.Length <= 4)
				rows.ScrollBar = ScrollBar.Hidden;

			var visibleHeight = Math.Min(players.Length, 4) * template.Bounds.Height;
			widget.Bounds.Y += rows.Bounds.Height - visibleHeight;
			widget.Bounds.Height += visibleHeight - rows.Bounds.Height;
			rows.Bounds.Height = visibleHeight;

			var counts = players.ToDictionary(p => p, _ => (Army: 0, Harvesters: 0, Buildings: 0));
			var lastTick = -1;
			void RefreshCounts()
			{
				if (lastTick == world.WorldTick)
					return;

				lastTick = world.WorldTick;
				foreach (var player in players)
					counts[player] = default;

				foreach (var actor in world.Actors)
				{
					var owner = actor.Owner;
					if (actor.IsDead || owner == null || !counts.TryGetValue(owner, out var owned))
						continue;

					if (actor.Info.TraitInfoOrDefault<UpdatesPlayerStatisticsInfo>()?.AddToArmyValue == true)
						owned.Army++;

					if (actor.TraitOrDefault<Harvester>() is { IsTraitDisabled: false })
						owned.Harvesters++;

					if (actor.Info.HasTraitInfo<BuildingInfo>())
						owned.Buildings++;

					counts[owner] = owned;
				}
			}

			Func<string> CountText(Func<int> getCount) => () =>
			{
				RefreshCounts();
				return getCount().ToString("N0", NumberFormatInfo.CurrentInfo);
			};

			foreach (var player in players)
			{
				var row = template.Clone();
				var name = row.Get<LabelWithTooltipWidget>("PLAYER");
				WidgetUtils.TruncateLabelToTooltip(name, $"{player.InternalName} ({player.ResolvedPlayerName})");
				row.Get<ColorBlockWidget>("PLAYER_COLOR").GetColor = () => player.Color;

				var resources = player.PlayerActor.Trait<PlayerResources>();
				var funds = new CachedTransform<int, string>(value => "$" + value.ToString("N0", NumberFormatInfo.CurrentInfo));
				row.Get<LabelWidget>("FUNDS").GetText = () => funds.Update(resources.GetCashAndResources());
				row.Get<LabelWidget>("ARMY").GetText = CountText(() => counts[player].Army);
				row.Get<LabelWidget>("HARVESTERS").GetText = CountText(() => counts[player].Harvesters);
				row.Get<LabelWidget>("BUILDINGS").GetText = CountText(() => counts[player].Buildings);
				rows.AddChild(row);
			}

			widget.Visible = true;
		}
	}
}
