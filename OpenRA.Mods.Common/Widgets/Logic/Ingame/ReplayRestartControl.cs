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

namespace OpenRA.Mods.Common.Widgets.Logic
{
	public static class ReplayRestartControl
	{
		/// <summary>
		/// Connects an optional restart button. The restart is scheduled because it removes the widget that is handling the click.
		/// </summary>
		public static void Bind(ButtonWidget button, bool isReplay, Action<Action> schedule, Func<bool> restart)
		{
			if (button == null)
				return;

			button.IsVisible = () => isReplay;
			if (!isReplay)
				return;

			var pending = false;

			// Unlike the speed controls, this stays enabled after the replay has ended or gone out of sync.
			button.IsDisabled = () => pending;
			button.OnClick = () =>
			{
				if (pending)
					return;

				pending = true;
				schedule(() => pending = restart());
			};
		}
	}
}
