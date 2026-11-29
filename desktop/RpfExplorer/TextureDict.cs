using System;
using System.Collections.Generic;
using System.Text;

namespace RpfExplorer
{
    public sealed class TexEntry
    {
        public string Name;
        public uint Hash;
        public bool HashOk;   // joaat(name) == stored hash
        public int Width;
        public int Height;
        public byte Format;   // DXGI format code (0x48 BC1, 0x4D/0x4E BC3, 0x63 BC7, …)
        public long GfxOffset; // offset of mip-0 pixel data in the graphics segment
    }

    // Parses a RAGE paged texture dictionary (pgDictionary<grcTexture>) out of a
    // decompressed stream, CodeWalker-style: parallel hash and texture-pointer arrays,
    // each grcTexture's name pointer at +0x30. Names are verified against the stored
    // JOAAT hashes, so a parse that does not validate is rejected. No TOC is used.
    public static class TextureDict
    {
        public static uint Joaat(string s)
        {
            uint h = 0;
            foreach (char c in s)
            {
                h += (byte)char.ToLowerInvariant(c);
                h += h << 10;
                h ^= h >> 6;
            }
            h += h << 3; h ^= h >> 11; h += h << 15;
            return h;
        }

        private static long Rel(ulong p)
        {
            uint hi = (uint)((p >> 28) & 0xF);
            if (hi == 5 || hi == 6 || hi == 0xD || hi == 0xE) return (long)(p & 0x0FFFFFFF);
            return -1;
        }

        private static ulong U64(byte[] d, long o) => BitConverter.ToUInt64(d, (int)o);
        private static uint U32(byte[] d, long o) => BitConverter.ToUInt32(d, (int)o);
        private static ushort U16(byte[] d, long o) => BitConverter.ToUInt16(d, (int)o);

        public static List<TexEntry> Parse(byte[] d)
        {
            if (d == null || d.Length < 0x40) return null;
            if (U64(d, 0) != 0) return null;                 // paged: zeroed vtable

            long ho = Rel(U64(d, 0x20)); ushort hc = U16(d, 0x28);  // hash array
            long to = Rel(U64(d, 0x30)); ushort tc = U16(d, 0x38);  // texture-pointer array
            if (ho < 0 || to < 0 || tc == 0 || tc != hc) return null;
            if (to + 8L * tc > d.Length || ho + 4L * hc > d.Length) return null;

            var list = new List<TexEntry>(tc);
            int ok = 0;
            for (int i = 0; i < tc; i++)
            {
                long tb = Rel(U64(d, to + 8L * i));
                if (tb < 0 || tb + 0x38 > d.Length) return null;
                long np = Rel(U64(d, tb + 0x30));
                if (np < 0 || np >= d.Length) return null;
                long p = np;
                while (p < d.Length && d[p] == 0) p++;        // skip 8-byte alignment pad
                long e = p;
                while (e < d.Length && d[e] != 0) e++;
                if (e <= p || e - p > 256) return null;
                string name = Encoding.ASCII.GetString(d, (int)p, (int)(e - p));
                uint hash = U32(d, ho + 4L * i);
                bool good = Joaat(name) == hash;
                if (good) ok++;
                int w = 0, h = 0; byte fmt = 0; long gfx = -1;
                if (tb + 0x40 <= d.Length)
                {
                    w = U16(d, tb + 0x38);
                    h = U16(d, tb + 0x3A);
                    fmt = d[tb + 0x3F];
                    ulong gp = U64(d, tb + 0x18);
                    uint ghi = (uint)((gp >> 28) & 0xF);
                    if (ghi == 6 || ghi == 0xE) gfx = (long)(gp & 0x0FFFFFFF);
                }
                list.Add(new TexEntry
                {
                    Name = name, Hash = hash, HashOk = good,
                    Width = w, Height = h, Format = fmt, GfxOffset = gfx,
                });
            }
            // accept only a dictionary whose names verify against their stored hashes
            if (ok < Math.Max(1, list.Count / 2)) return null;
            return list;
        }
    }
}
