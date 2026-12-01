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
using OpenRA.Graphics;
using OpenRA.Network;
using OpenRA.Widgets;

namespace OpenRA.Mods.Common.Widgets.Logic
{
	public class ReplayControlBarLogic : ChromeLogic
	{
		enum PlaybackSpeed { Regular, Slow, Fast, Maximum }

		readonly Dictionary<PlaybackSpeed, float> multipliers = new()
		{
			{ PlaybackSpeed.Regular, 1 },
			{ PlaybackSpeed.Slow, 2 },
			{ PlaybackSpeed.Fast, 0.5f },
			{ PlaybackSpeed.Maximum, 0.001f },
		};

		[ObjectCreator.UseCtor]
		public ReplayControlBarLogic(Widget widget, World world, OrderManager orderManager, WorldRenderer worldRenderer)
		{
			if (Game.HasScriptedSpectatorControls(world))
			{
				widget.Visible = true;
				var background = widget.Parent.GetOrNull("OBSERVER_CONTROL_BG");
				if (background != null)
					background.Bounds.Height += widget.Bounds.Height;

				widget.Get("BUTTON_PAUSE").Visible = false;
				widget.Get("BUTTON_PLAY").Visible = false;
				var maximum = widget.Get<ButtonWidget>("BUTTON_MAXIMUM");
				var twenty = maximum.Clone();
				twenty.Id = "SPECTATOR_SPEED_20";
				widget.AddChild(twenty);
				var forty = maximum.Clone();
				forty.Id = "SPECTATOR_SPEED_40";
				widget.AddChild(forty);
				(ButtonWidget Button, int Speed)[] controls =
				[
					(widget.Get<ButtonWidget>("BUTTON_SLOW"), 1),
					(widget.Get<ButtonWidget>("BUTTON_REGULAR"), 2),
					(widget.Get<ButtonWidget>("BUTTON_FAST"), 4),
					(maximum, 8), (twenty, 20), (forty, 40)
				];

				var left = widget.Get("BUTTON_PLAY").Bounds.X;
				var span = maximum.Bounds.X + maximum.Bounds.Width - left;
				for (var i = 0; i < controls.Length; i++)
				{
					var (button, multiplier) = controls[i];
					button.Bounds.X = left + i * (span + 3) / controls.Length;
					button.Bounds.Width = left + (i + 1) * (span + 3) / controls.Length - button.Bounds.X - 3;
					BindSpectatorSpeed(button, world, multiplier);
				}

				var sidebar = widget.Parent.GetOrNull("SIDEBAR_BACKGROUND_TOP");
				var rightInset = sidebar == null ? 0 : Game.Renderer.Resolution.Width - sidebar.RenderBounds.Left;
				worldRenderer.Viewport.FrameMap(rightInset, sidebar == null ? 0 : 110);
				return;
			}

			if (world.IsReplay)
			{
				var container = widget.Get("REPLAY_PLAYER");
				var connection = (ReplayConnection)orderManager.Connection;
				var replayNetTicks = connection.TickCount;

				var background = widget.Parent.GetOrNull("OBSERVER_CONTROL_BG");
				if (background != null)
					background.Bounds.Height += container.Bounds.Height;

				container.Visible = true;
				var speed = PlaybackSpeed.Regular;
				var originalTimestep = world.Timestep;

				// In the event the replay goes out of sync, it becomes no longer usable. For polish we permanently pause the world.
				bool IsWidgetDisabled() => orderManager.IsOutOfSync || orderManager.NetFrameNumber >= replayNetTicks;

				var pauseButton = widget.Get<ButtonWidget>("BUTTON_PAUSE");
				pauseButton.IsVisible = () => world.ReplayTimestep != 0 && !IsWidgetDisabled();
				pauseButton.OnClick = () => world.ReplayTimestep = 0;

				var playButton = widget.Get<ButtonWidget>("BUTTON_PLAY");
				playButton.IsVisible = () => world.ReplayTimestep == 0 || IsWidgetDisabled();
				playButton.OnClick = () => world.ReplayTimestep = (int)Math.Ceiling(originalTimestep * multipliers[speed]);
				playButton.IsDisabled = IsWidgetDisabled;

				var slowButton = widget.Get<ButtonWidget>("BUTTON_SLOW");
				slowButton.IsHighlighted = () => speed == PlaybackSpeed.Slow;
				slowButton.IsDisabled = IsWidgetDisabled;
				slowButton.OnClick = () =>
				{
					speed = PlaybackSpeed.Slow;
					if (world.ReplayTimestep != 0)
						world.ReplayTimestep = (int)Math.Ceiling(originalTimestep * multipliers[speed]);
				};

				var normalSpeedButton = widget.Get<ButtonWidget>("BUTTON_REGULAR");
				normalSpeedButton.IsHighlighted = () => speed == PlaybackSpeed.Regular;
				normalSpeedButton.IsDisabled = IsWidgetDisabled;
				normalSpeedButton.OnClick = () =>
				{
					speed = PlaybackSpeed.Regular;
					if (world.ReplayTimestep != 0)
						world.ReplayTimestep = (int)Math.Ceiling(originalTimestep * multipliers[speed]);
				};

				var fastButton = widget.Get<ButtonWidget>("BUTTON_FAST");
				fastButton.IsHighlighted = () => speed == PlaybackSpeed.Fast;
				fastButton.IsDisabled = IsWidgetDisabled;
				fastButton.OnClick = () =>
				{
					speed = PlaybackSpeed.Fast;
					if (world.ReplayTimestep != 0)
						world.ReplayTimestep = (int)Math.Ceiling(originalTimestep * multipliers[speed]);
				};

				var maximumButton = widget.Get<ButtonWidget>("BUTTON_MAXIMUM");
				maximumButton.IsHighlighted = () => speed == PlaybackSpeed.Maximum;
				maximumButton.IsDisabled = IsWidgetDisabled;
				maximumButton.OnClick = () =>
				{
					speed = PlaybackSpeed.Maximum;
					if (world.ReplayTimestep != 0)
						world.ReplayTimestep = (int)Math.Ceiling(originalTimestep * multipliers[speed]);
				};
			}
		}

		static void BindSpectatorSpeed(ButtonWidget button, World world, int speed)
		{
			var label = FormattableString.Invariant($"{speed}×");
			button.GetText = () => label;
			button.GetTooltipText = () => label;
			button.IsHighlighted = () => Game.GetScriptedSpectatorSpeed(world) == speed;
			button.OnClick = () => Game.SetScriptedSpectatorSpeed(world, speed);
		}
	}
}
