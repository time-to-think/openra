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
using OpenRA.Primitives;

namespace OpenRA.Platforms.Null
{
	sealed class NullCursor : IHardwareCursor
	{
		public void Dispose() { }
	}

	sealed class NullWindow : IPlatformWindow
	{
		public IGraphicsContext Context { get; } = new NullContext();
		public Size NativeWindowSize => new(1024, 768);
		public Size EffectiveWindowSize => NativeWindowSize;
		public float NativeWindowScale => 1;
		public float EffectiveWindowScale => 1;
		public Size SurfaceSize => NativeWindowSize;
		public int DisplayCount => 1;
		public int CurrentDisplay => default;
		public bool HasInputFocus => default;
		public bool IsSuspended => true;
		public event Action<float, float, float, float> OnWindowScaleChanged { add { } remove { } }
		public void PumpInput(IInputHandler inputHandler) { }
		public string GetClipboardText() => default;
		public bool SetClipboardText(string text) => default;
		public bool TryOpenUrl(string url) => default;
		public void GrabWindowMouseFocus() { }
		public void ReleaseWindowMouseFocus() { }
		public IHardwareCursor CreateHardwareCursor(string name, Size size, byte[] data, int2 hotspot, bool pixelDouble) => new NullCursor();
		public void SetHardwareCursor(IHardwareCursor cursor) { }
		public void SetWindowTitle(string title) { }
		public void SetRelativeMouseMode(bool mode) { }
		public void SetScaleModifier(float scale) { }
		public GLProfile GLProfile => default;
		public GLProfile[] SupportedGLProfiles => [];
		public void Dispose() { }
	}

	sealed class NullContext : IGraphicsContext
	{
		public IVertexBuffer<T> CreateEmptyVertexBuffer<T>(int size) where T : struct => new NullVertices<T>();
		public IVertexBuffer<T> CreateVertexBuffer<T>(T[] data, bool dynamic = true) where T : struct => new NullVertices<T>();
		public T[] CreateVertices<T>(int size) where T : struct => new T[size];
		public IIndexBuffer CreateIndexBuffer(uint[] indices) => new NullIndices();
		public ITexture CreateTexture() => new NullTexture();
		public IFrameBuffer CreateFrameBuffer(Size s) => new NullFrameBuffer(s);
		public IFrameBuffer CreateFrameBuffer(Size s, Color clearColor) => new NullFrameBuffer(s);
		public IShader CreateShader(IShaderBindings shaderBindings) => new NullShader();
		public void EnableScissor(int x, int y, int width, int height) { }
		public void DisableScissor() { }
		public void Present() { }
		public void DrawPrimitives(PrimitiveType pt, int firstVertex, int numVertices) { }
		public void DrawElements(int numIndices, int offset) { }
		public void Clear() { }
		public void EnableDepthBuffer() { }
		public void DisableDepthBuffer() { }
		public void ClearDepthBuffer() { }
		public void SetBlendMode(BlendMode mode) { }
		public void SetVSyncEnabled(bool enabled) { }
		public string GLVersion => "Null";
		public void Dispose() { }
	}

	sealed class NullVertices<T> : IVertexBuffer<T> where T : struct
	{
		public void Bind() { }
		public void SetData(T[] vertices, int length) { }
		public void SetData(ref T[] vertices, int length) { }
		public void SetData(T[] vertices, int offset, int start, int length) { }
		public void Dispose() { }
	}

	sealed class NullIndices : IIndexBuffer
	{
		public void Bind() { }
		public void Dispose() { }
	}

	sealed class NullShader : IShader
	{
		public void SetBool(string name, bool value) { }
		public void SetVec(string name, float x) { }
		public void SetVec(string name, float x, float y) { }
		public void SetVec(string name, float x, float y, float z) { }
		public void SetVec(string name, ReadOnlyMemory<float> vec, int length) { }
		public void SetTexture(string param, ITexture texture) { }
		public void SetMatrix(string param, float[] mtx) { }
		public void PrepareRender() { }
		public void Bind() { }
	}

	sealed class NullFrameBuffer(Size size) : IFrameBuffer
	{
		readonly NullTexture texture = new(size);
		public void Bind() { }
		public void Unbind() { }
		public void EnableScissor(Rectangle rect) { }
		public void DisableScissor() { }
		public ITexture Texture => texture;
		public void Dispose() { }
	}

	sealed class NullTexture(Size size = default) : ITexture
	{
		byte[] data;
		public Size Size { get; private set; } = size;
		public TextureScaleFilter ScaleFilter { get; set; }
		public void SetData(byte[] colors, int width, int height)
		{
			Size = new(width, height);
			data = (byte[])colors.Clone();
		}

		public void SetSubData(byte[] colors, int xoffset, int yoffset, int width, int height)
		{
			var dest = GetData();
			for (var y = 0; y < height; y++)
				Array.Copy(colors, 4 * y * width, dest, 4 * ((y + yoffset) * Size.Width + xoffset), 4 * width);
		}

		public byte[] GetData() => data ??= new byte[4 * Size.Width * Size.Height];
		public void SetFloatData(float[] values, int width, int height) { }
		public void SetDataFromReadBuffer(Rectangle rect) { }
		public void Dispose() { }
	}

	public sealed class NullPlatform : IPlatform
	{
		public IPlatformWindow CreateWindow(
			Size size, WindowMode windowMode, float scaleModifier, int vertexBatchSize, int indexBatchSize, int videoDisplay, GLProfile profile)
			=> new NullWindow();
		public ISoundEngine CreateSound(string device) => new Default.DummySoundEngine();
		public IFont CreateFont(byte[] data) => new Default.FreeTypeFont(data);
	}
}
