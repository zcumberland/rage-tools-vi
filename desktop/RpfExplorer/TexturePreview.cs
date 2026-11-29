using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using BCnEncoder.Decoder;
using BCnEncoder.Shared;

namespace RpfExplorer
{
    // Decodes a grcTexture's mip-0 pixels (BC1-BC7) from the resource's graphics segment
    // into a Bitmap. The graphics segment is the zlib stream immediately after the texture
    // dictionary's system segment. No TOC or keys involved -- just interpreting bytes.
    public static class TexturePreview
    {
        private static readonly BcDecoder Decoder = new BcDecoder();

        private static bool Map(byte fmt, out CompressionFormat cf, out int blockBytes)
        {
            blockBytes = 16;
            switch (fmt)
            {
                case 0x47: case 0x48: cf = CompressionFormat.Bc1; blockBytes = 8; return true; // BC1
                case 0x4A: case 0x4B: cf = CompressionFormat.Bc2; return true;                  // BC2
                case 0x4D: case 0x4E: cf = CompressionFormat.Bc3; return true;                  // BC3
                case 0x50: case 0x51: cf = CompressionFormat.Bc4; blockBytes = 8; return true;  // BC4
                case 0x53: case 0x54: cf = CompressionFormat.Bc5; return true;                  // BC5
                case 0x5F: cf = CompressionFormat.Bc6S; return true;                            // BC6H signed
                case 0x60: cf = CompressionFormat.Bc6U; return true;                            // BC6H unsigned
                case 0x62: case 0x63: cf = CompressionFormat.Bc7; return true;                  // BC7
                default: cf = CompressionFormat.Unknown; return false;
            }
        }

        public static string FormatName(byte fmt)
        {
            switch (fmt)
            {
                case 0x47: case 0x48: return "BC1";
                case 0x4A: case 0x4B: return "BC2";
                case 0x4D: case 0x4E: return "BC3";
                case 0x50: case 0x51: return "BC4";
                case 0x53: case 0x54: return "BC5";
                case 0x5F: case 0x60: return "BC6H";
                case 0x62: case 0x63: return "BC7";
                case 0x1C: case 0x1D: return "RGBA";
                default: return "0x" + fmt.ToString("x2");
            }
        }

        public static Bitmap Decode(byte[] gfx, TexEntry t)
        {
            if (gfx == null || t == null || t.Width <= 0 || t.Height <= 0 || t.GfxOffset < 0) return null;
            if (!Map(t.Format, out CompressionFormat cf, out int blockBytes)) return null;
            long bx = (t.Width + 3) / 4, by = (t.Height + 3) / 4;
            long need = bx * by * blockBytes;
            if (t.GfxOffset + need > gfx.Length) return null;

            var raw = new byte[need];
            Array.Copy(gfx, t.GfxOffset, raw, 0, need);
            ColorRgba32[] pixels;
            try { pixels = Decoder.DecodeRaw(raw, t.Width, t.Height, cf); }
            catch { return null; }
            if (pixels == null || pixels.Length < t.Width * t.Height) return null;

            var bmp = new Bitmap(t.Width, t.Height, PixelFormat.Format32bppArgb);
            var data = bmp.LockBits(new Rectangle(0, 0, t.Width, t.Height),
                ImageLockMode.WriteOnly, PixelFormat.Format32bppArgb);
            var buf = new byte[t.Width * t.Height * 4];
            for (int i = 0; i < t.Width * t.Height; i++)
            {
                var c = pixels[i];
                int o = i * 4;
                buf[o] = c.b; buf[o + 1] = c.g; buf[o + 2] = c.r; buf[o + 3] = c.a;
            }
            Marshal.Copy(buf, 0, data.Scan0, buf.Length);
            bmp.UnlockBits(data);
            return bmp;
        }
    }
}
