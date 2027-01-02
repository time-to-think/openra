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
using OpenRA.Network;
using OpenRA.Primitives;
using OpenRA.Widgets;

namespace OpenRA.Mods.Common.Widgets.Logic
{
	public class ReplayProgressLogic : ChromeLogic
	{
		[ObjectCreator.UseCtor]
		public ReplayProgressLogic(Widget widget, World world, OrderManager orderManager)
		{
			if (orderManager.Connection is not ReplayConnection connection)
			{
				widget.IsVisible = () => false;
				return;
			}

			var total = connection.TotalGameTicks;
			var text = new CachedTransform<int, string>(tick => FormatProgress(tick, total, world.Timestep));
			widget.Get<LabelWidget>("REPLAY_TIME").GetText = () => text.Update(world.WorldTick);
			widget.Get<ProgressBarWidget>("REPLAY_PROGRESS_BAR").GetPercentage = () => Percentage(world.WorldTick, total);
		}

		public static int Percentage(int current, int total)
		{
			return total <= 0 ? 0 : (int)(Math.Clamp(current, 0, total) * 100L / total);
		}

		public static string FormatProgress(int current, int total, int timestep)
		{
			// World ticks are converted at the recorded game speed, so the playback speed does not affect the time.
			if (total <= 0)
				return $"{WidgetUtils.FormatTime(current, timestep)} / --:--";

			return $"{WidgetUtils.FormatTime(Math.Min(current, total), timestep)} / {WidgetUtils.FormatTime(total, timestep)}";
		}
	}
}
