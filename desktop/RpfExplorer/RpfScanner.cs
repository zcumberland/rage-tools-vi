using System;
using System.Collections.Generic;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using ICSharpCode.SharpZipLib.Zip.Compression;

namespace RpfExplorer
{
    // One carved zlib stream: where it is, how big, what kind, and the content
    // names read from its own decompressed bytes. The stream's own file name lives
    // in the encrypted table of contents and is not recovered.
    public sealed class Finding
    {
        public long Offset;
        public long Stored;
        public long Decoded;
        public string Kind;
        public List<string> Names;
        public string Preview;
    }

    public sealed class ScanSummary
    {
        public long Size;
        public long FrontEnd;
        public int Streams;
        public int Named;
        public long Decoded;
        public Dictionary<string, int> Kinds = new Dictionary<string, int>();
    }

    public static class RpfScanner
    {
        private const int Chunk = 1 << 16;      // inflate block
        private const int Block = 1 << 20;      // pattern-search block
        private const int NameCap = 1 << 18;    // decompressed bytes scanned for names

        private static readonly Regex NameRe = new Regex("^[a-z][a-z0-9_]{3,63}$", RegexOptions.Compiled);
        private static readonly Regex Consonants = new Regex("[bcdfghjklmnpqrstvwxyz]{4,}", RegexOptions.Compiled);

        private static bool HasVowel(string s)
        {
            foreach (char c in s) if (c == 'a' || c == 'e' || c == 'i' || c == 'o' || c == 'u') return true;
            return false;
        }

        private static bool IsWord(string t)
        {
            int letters = 0;
            foreach (char c in t) if (char.IsLetter(c)) letters++;
            return letters >= 4 && HasVowel(t) && !Consonants.IsMatch(t);
        }

        // A deliberate multi-token lowercase name, matching tools/resource_names.py.
        public static bool LooksLikeName(string s)
        {
            if (!NameRe.IsMatch(s) || !HasVowel(s)) return false;
            string[] tok = s.Split('_');
            if (tok.Length < 2) return false;
            foreach (string t in tok) if (t.Length == 0) return false;
            bool anyWord = false;
            foreach (string t in tok) if (IsWord(t)) { anyWord = true; break; }
            if (!anyWord) return false;
            int max = 0;
            foreach (var g in s.GroupBy(c => c)) if (g.Count() > max) max = g.Count();
            return max <= s.Length * 0.6;
        }

        public static List<string> NamesIn(byte[] head, int len)
        {
            var found = new SortedSet<string>();
            int i = 0;
            while (i < len)
            {
                if (head[i] >= 0x20 && head[i] < 0x7f)
                {
                    int j = i;
                    while (j < len && head[j] >= 0x20 && head[j] < 0x7f) j++;
                    if (j - i >= 4)
                    {
                        string run = Encoding.ASCII.GetString(head, i, j - i);
                        if (LooksLikeName(run)) found.Add(run);
                    }
                    i = j;
                }
                else i++;
            }
            return found.ToList();
        }

        public static bool IsPaged(byte[] head, int len)
        {
            if (len < 12) return false;
            for (int i = 0; i < 8; i++) if (head[i] != 0) return false;
            uint ptr = (uint)(head[8] | head[9] << 8 | head[10] << 16 | head[11] << 24);
            uint hi = ptr >> 28;
            return hi == 5 || hi == 6 || hi == 0xD || hi == 0xE;
        }

        public static string Classify(byte[] head, int len)
        {
            if (IsPaged(head, len)) return "resource (paged)";
            int n = Math.Min(512, len);
            if (n >= 5 && head[0] == (byte)'<' && head[1] == (byte)'?' &&
                (head[2] == (byte)'x' || head[2] == (byte)'X')) return "xml / text";
            if (n >= 1 && head[0] == (byte)'<') return "xml / text";
            int printable = 0;
            for (int i = 0; i < n; i++)
            {
                byte b = head[i];
                if ((b >= 0x20 && b < 0x7f) || b == 9 || b == 10 || b == 13) printable++;
            }
            if (n > 0 && printable / (double)n > 0.9) return "text";
            return "binary";
        }

        private static string Preview(byte[] head, int len, string kind)
        {
            if (!kind.StartsWith("xml") && !kind.StartsWith("text")) return "";
            int n = Math.Min(400, len);
            string s = Encoding.Latin1.GetString(head, 0, n);
            return string.Join(" ", s.Split(new[] { ' ', '\t', '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries));
        }

        private static unsafe long FindPattern(byte* bp, long pos, long end)
        {
            for (long i = pos; i < end - 1; i++)
            {
                if (bp[i] == 0x78)
                {
                    byte b = bp[i + 1];
                    if (b == 0x01 || b == 0x5e || b == 0x9c || b == 0xda) return i;
                }
            }
            return -1;
        }

        // Inflate the stream at `start`, filling `sample` with up to NameCap decompressed
        // bytes. Returns false on a bad stream. Buffers are reused across calls.
        private static unsafe bool DecodeSample(Inflater inf, byte* bp, long start, long end,
            byte[] inbuf, byte[] outbuf, byte[] sample, out long stored, out long decoded, out int headLen)
        {
            stored = 0; decoded = 0; headLen = 0;
            inf.Reset();
            int sLen = 0;
            try
            {
                while (!inf.IsFinished)
                {
                    if (inf.IsNeedingInput)
                    {
                        long off = start + inf.TotalIn;
                        if (off >= end) return false;
                        int want = (int)Math.Min(inbuf.Length, end - off);
                        Marshal.Copy((IntPtr)(bp + off), inbuf, 0, want);
                        inf.SetInput(inbuf, 0, want);
                    }
                    int n = inf.Inflate(outbuf);
                    if (n > 0)
                    {
                        decoded += n;
                        if (sLen < NameCap)
                        {
                            int c = Math.Min(n, NameCap - sLen);
                            Array.Copy(outbuf, 0, sample, sLen, c);
                            sLen += c;
                        }
                    }
                    else if (!inf.IsNeedingInput && !inf.IsFinished)
                    {
                        return false;
                    }
                }
            }
            catch { return false; }
            stored = inf.TotalIn;
            headLen = sLen;
            return true;
        }

        public static unsafe List<Finding> Scan(string path, Action<double> progress,
            Func<bool> cancelled, out ScanSummary summary, Action<Finding> onFinding = null)
        {
            var findings = new List<Finding>();
            summary = new ScanSummary();
            long size = new FileInfo(path).Length;
            summary.Size = size;
            using (var mmf = MemoryMappedFile.CreateFromFile(path, FileMode.Open, null, 0, MemoryMappedFileAccess.Read))
            using (var view = mmf.CreateViewAccessor(0, 0, MemoryMappedFileAccess.Read))
            {
                byte* bp = null;
                var safe = view.SafeMemoryMappedViewHandle;
                safe.AcquirePointer(ref bp);
                try
                {
                    uint frontEnd = size >= 16 ? *(uint*)(bp + 4) : 0;
                    uint trailerBytes = size >= 16 ? *(uint*)(bp + 12) : 0;
                    long trailerStart = Math.Max(frontEnd, size - trailerBytes);
                    summary.FrontEnd = frontEnd;
                    long span = trailerStart - frontEnd;
                    if (span <= 0) { progress?.Invoke(1.0); summary.Streams = 0; return findings; }

                    // Scan segments in parallel: each thread carves its own slice, then the
                    // results are merged and overlaps at the boundaries are dropped.
                    int segments = Math.Max(1, Math.Min(Environment.ProcessorCount, (int)(span / (8L << 20)) + 1));
                    long segLen = (span / segments + 15) / 16 * 16;
                    long basePtr = (long)bp;
                    long done = 0;
                    var parts = new List<Finding>[segments];
                    object findLock = new object();

                    System.Threading.Tasks.Parallel.For(0, segments, seg =>
                    {
                        long segStart = frontEnd + (long)seg * segLen;
                        long segEnd = Math.Min(trailerStart, segStart + segLen);
                        var list = new List<Finding>();
                        parts[seg] = list;
                        if (segStart >= trailerStart) return;
                        byte* p = (byte*)basePtr;
                        byte[] inbuf = new byte[Chunk];
                        byte[] outbuf = new byte[Chunk];
                        byte[] sample = new byte[NameCap];
                        var inf = new Inflater(false);
                        long cursor = segStart, pos = (segStart + 15) / 16 * 16;
                        while (pos < trailerStart)
                        {
                            if (cancelled != null && cancelled()) break;
                            long start = FindPattern(p, pos, trailerStart);
                            if (start < 0 || start >= segEnd) break;
                            if (start % 16 != 0 || start < cursor) { pos = start + 1; continue; }
                            if (!DecodeSample(inf, p, start, trailerStart, inbuf, outbuf, sample,
                                    out long stored, out long decoded, out int headLen))
                            { pos = start + 1; continue; }
                            long end = start + stored;
                            if (end > trailerStart) { pos = start + 1; continue; }
                            string kind = Classify(sample, headLen);
                            var names = NamesIn(sample, headLen);
                            var finding = new Finding
                            {
                                Offset = start, Stored = stored, Decoded = decoded,
                                Kind = kind, Names = names, Preview = Preview(sample, headLen, kind),
                            };
                            list.Add(finding);
                            if (onFinding != null) lock (findLock) { onFinding(finding); }
                            cursor = end; pos = end;
                            long d = System.Threading.Interlocked.Add(ref done, stored);
                            if ((list.Count & 31) == 0) progress?.Invoke((double)d / span);
                        }
                    });

                    foreach (var part in parts) if (part != null) findings.AddRange(part);
                    findings.Sort((a, b) => a.Offset.CompareTo(b.Offset));
                    var merged = new List<Finding>(findings.Count);
                    long lastEnd = -1;
                    foreach (var f in findings)
                    {
                        if (f.Offset < lastEnd) continue;   // overlap from a segment boundary
                        merged.Add(f);
                        lastEnd = f.Offset + f.Stored;
                    }
                    findings = merged;
                    foreach (var f in findings)
                    {
                        summary.Kinds[f.Kind] = summary.Kinds.TryGetValue(f.Kind, out int kc) ? kc + 1 : 1;
                        summary.Decoded += f.Decoded;
                        if (f.Names.Count > 0) summary.Named++;
                    }
                    progress?.Invoke(1.0);
                }
                finally { safe.ReleasePointer(); }
            }
            summary.Streams = findings.Count;
            return findings;
        }

        // Decode a stream fully to a byte array, for extraction.
        public static byte[] DecodeFull(string path, long offset, long stored)
        {
            byte[] raw = new byte[stored];
            using (var fs = new FileStream(path, FileMode.Open, FileAccess.Read))
            {
                fs.Seek(offset, SeekOrigin.Begin);
                int read = 0;
                while (read < stored)
                {
                    int n = fs.Read(raw, read, (int)(stored - read));
                    if (n <= 0) break;
                    read += n;
                }
            }
            var inf = new Inflater(false);
            inf.SetInput(raw, 0, raw.Length);
            using (var ms = new MemoryStream())
            {
                byte[] outbuf = new byte[Chunk];
                while (!inf.IsFinished)
                {
                    int n = inf.Inflate(outbuf);
                    if (n > 0) ms.Write(outbuf, 0, n);
                    else if (!inf.IsFinished) break;
                }
                return ms.ToArray();
            }
        }

        public static string ExtFor(string kind) => kind.StartsWith("xml") || kind.StartsWith("text") ? ".xml" : ".bin";

        public static string HumanBytes(long n)
        {
            double v = n;
            string[] u = { "B", "KB", "MB", "GB", "TB" };
            int i = 0;
            while (v >= 1024 && i < u.Length - 1) { v /= 1024; i++; }
            return i == 0 ? n + " B" : v.ToString(v < 10 ? "0.0" : "0") + " " + u[i];
        }
    }
}
