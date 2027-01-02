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
using System.IO;
using System.Reflection;
using System.Runtime.CompilerServices;
using NUnit.Framework;
using OpenRA.Mods.Common.Widgets;
using OpenRA.Mods.Common.Widgets.Logic;
using OpenRA.Network;

namespace OpenRA.Test
{
	[TestFixture]
	[NonParallelizable]
	sealed class ReplayRestartTest
	{
		static readonly FieldInfo CurrentOrderManager = typeof(Game).GetField("OrderManager", BindingFlags.NonPublic | BindingFlags.Static);

		object previousOrderManager;

		[SetUp]
		public void SetUp()
		{
			// Discard messages for the channel that the replay parser reports to.
			Log.AddChannel("debug", null);
			previousOrderManager = CurrentOrderManager.GetValue(null);
		}

		[TearDown]
		public void TearDown()
		{
			CurrentOrderManager.SetValue(null, previousOrderManager);
		}

		// The widget constructor requires loaded mod chrome, which the bound delegates do not use.
		static ButtonWidget CreateButton()
		{
			return (ButtonWidget)RuntimeHelpers.GetUninitializedObject(typeof(ButtonWidget));
		}

		static OrderManager SetCurrentWorld(IConnection connection, out World world)
		{
			world = (World)RuntimeHelpers.GetUninitializedObject(typeof(World));
			world.ReplayTimestep = 40;
			var orderManager = new OrderManager(connection) { World = world };
			CurrentOrderManager.SetValue(null, orderManager);
			return orderManager;
		}

		static ReplayConnection CreateReplayConnection(string filename)
		{
			var connection = (ReplayConnection)RuntimeHelpers.GetUninitializedObject(typeof(ReplayConnection));
			typeof(ReplayConnection).GetField(nameof(ReplayConnection.Filename)).SetValue(connection, filename);
			return connection;
		}

		[Test]
		public void RestartIsDeferredUntilTheScheduledAction()
		{
			var button = CreateButton();
			Action scheduled = null;
			var restarts = 0;
			ReplayRestartControl.Bind(button, true, a => scheduled = a, () => ++restarts > 0);

			button.OnClick();
			Assert.That(restarts, Is.Zero);

			scheduled();
			Assert.That(restarts, Is.EqualTo(1));
		}

		[Test]
		public void RepeatedClicksScheduleOneRestart()
		{
			var button = CreateButton();
			Action scheduled = null;
			var requests = 0;
			ReplayRestartControl.Bind(button, true, a => { scheduled = a; requests++; }, () => true);

			Assert.That(button.IsVisible(), Is.True);
			Assert.That(button.IsDisabled(), Is.False);

			button.OnClick();
			button.OnClick();
			Assert.That(button.IsDisabled(), Is.True);

			scheduled();
			button.OnClick();
			Assert.That(button.IsDisabled(), Is.True);
			Assert.That(requests, Is.EqualTo(1));
		}

		[Test]
		public void FailedRestartCanBeRetried()
		{
			var button = CreateButton();
			Action scheduled = null;
			var requests = 0;
			ReplayRestartControl.Bind(button, true, a => { scheduled = a; requests++; }, () => false);

			button.OnClick();
			scheduled();
			Assert.That(button.IsDisabled(), Is.False);

			button.OnClick();
			Assert.That(requests, Is.EqualTo(2));
		}

		[Test]
		public void RestartIsHiddenOutsideReplays()
		{
			var button = CreateButton();
			ReplayRestartControl.Bind(button, false, _ => Assert.Fail("Unexpected restart."), () => true);
			Assert.That(button.IsVisible(), Is.False);
		}

		[Test]
		public void MissingRestartButtonIsIgnored()
		{
			Assert.DoesNotThrow(() => ReplayRestartControl.Bind(null, true, _ => { }, () => true));
		}

		[Test]
		public void RestartReplayIgnoresLiveGames()
		{
			var orderManager = SetCurrentWorld(new EchoConnection(), out var world);
			Assert.That(Game.RestartReplay(world), Is.False);
			Assert.That(CurrentOrderManager.GetValue(null), Is.SameAs(orderManager));
		}

		[Test]
		public void RestartReplayIgnoresStaleWorlds()
		{
			SetCurrentWorld(CreateReplayConnection("stale.orarep"), out var stale);
			var orderManager = SetCurrentWorld(CreateReplayConnection("current.orarep"), out _);
			Assert.That(Game.RestartReplay(stale), Is.False);
			Assert.That(Game.RestartReplay(null), Is.False);
			Assert.That(CurrentOrderManager.GetValue(null), Is.SameAs(orderManager));
		}

		[Test]
		public void UnreadableReplayKeepsCurrentPlayback()
		{
			var missing = Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".orarep");
			var orderManager = SetCurrentWorld(CreateReplayConnection(missing), out var world);
			Assert.That(Game.RestartReplay(world), Is.False);
			Assert.That(CurrentOrderManager.GetValue(null), Is.SameAs(orderManager));
			Assert.That(world.ReplayTimestep, Is.EqualTo(40));
			Assert.That(File.Exists(missing), Is.False);
		}
	}
}
