using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace RpfExplorer
{
    public sealed class MainForm : Form
    {
        private readonly TreeView _tree = new TreeView();
        private readonly ListView _list = new ListView();
        private readonly TextBox _detail = new TextBox();
        private readonly PictureBox _preview = new PictureBox();
        private readonly ListBox _texList = new ListBox();
        private readonly ToolStripButton _savePngBtn = new ToolStripButton("Save PNG…");

        private List<TexEntry> _curTex;   // textures of the selected dictionary
        private byte[] _curGfx;           // its graphics segment, decoded once
        private readonly ToolStripStatusLabel _status = new ToolStripStatusLabel();
        private readonly ToolStripProgressBar _progress = new ToolStripProgressBar();
        private readonly ToolStripTextBox _search = new ToolStripTextBox();
        private readonly ToolStripButton _extractBtn = new ToolStripButton("Extract…");
        private readonly ToolStripButton _exportBtn = new ToolStripButton("Export shown…");

        private string _path;
        private List<Finding> _all = new List<Finding>();
        private List<Finding> _subset = new List<Finding>();  // current tree node
        private List<Finding> _view = new List<Finding>();     // subset after search
        private CancellationTokenSource _cts;
        private System.Windows.Forms.Timer _searchTimer;

        // live scan plumbing
        private readonly ConcurrentQueue<Finding> _queue = new ConcurrentQueue<Finding>();
        private System.Windows.Forms.Timer _scanTimer;
        private volatile int _scanPercent;
        private volatile bool _scanRunning;
        private volatile bool _scanFinished;
        private ScanSummary _scanSummary;
        private bool _browsing;   // true once the tree is built and the user drives selection

        private static readonly string[] KindOrder =
            { "resource (paged)", "xml / text", "text", "binary" };

        public MainForm()
        {
            Text = "RPF9 Explorer";
            Width = 1200; Height = 780;
            Font = new Font("Segoe UI", 9f);
            StartPosition = FormStartPosition.CenterScreen;

            // ---- menu + toolbar
            var menu = new MenuStrip();
            var file = new ToolStripMenuItem("&File");
            var openItem = new ToolStripMenuItem("&Open .rpf…", null, (s, e) => ChooseFile()) { ShortcutKeys = Keys.Control | Keys.O };
            var exitItem = new ToolStripMenuItem("E&xit", null, (s, e) => Close());
            file.DropDownItems.Add(openItem);
            file.DropDownItems.Add(new ToolStripSeparator());
            file.DropDownItems.Add(exitItem);
            var help = new ToolStripMenuItem("&Help");
            help.DropDownItems.Add(new ToolStripMenuItem("About", null, (s, e) => ShowAbout()));
            menu.Items.Add(file);
            menu.Items.Add(help);
            MainMenuStrip = menu;

            var tb = new ToolStrip();
            tb.Items.Add(new ToolStripButton("Open .rpf", null, (s, e) => ChooseFile()));
            tb.Items.Add(new ToolStripSeparator());
            tb.Items.Add(new ToolStripLabel("Filter:"));
            _search.Width = 240;
            _search.ToolTipText = "name substring or 0x offset prefix";
            _search.TextChanged += (s, e) => _searchTimer.Stop(); // restart below
            _search.TextChanged += (s, e) => _searchTimer.Start();
            tb.Items.Add(_search);
            tb.Items.Add(new ToolStripSeparator());
            _extractBtn.Enabled = false;
            _extractBtn.Click += (s, e) => ExtractSelected();
            _exportBtn.Enabled = false;
            _exportBtn.Click += (s, e) => ExportShown();
            tb.Items.Add(_extractBtn);
            tb.Items.Add(_exportBtn);
            _savePngBtn.Enabled = false;
            _savePngBtn.Click += (s, e) => SavePng();
            tb.Items.Add(new ToolStripSeparator());
            tb.Items.Add(_savePngBtn);

            // ---- status bar
            var strip = new StatusStrip();
            _progress.Width = 180;
            _status.Spring = true;
            _status.TextAlign = ContentAlignment.MiddleLeft;
            _status.Text = "Open a .rpf to begin.";
            strip.Items.Add(_progress);
            strip.Items.Add(_status);

            // ---- tree
            _tree.Dock = DockStyle.Fill;
            _tree.HideSelection = false;
            _tree.AfterSelect += (s, e) => SelectNode(e.Node);
            _tree.Font = new Font("Segoe UI", 9f);

            // ---- list (virtual, for huge archives)
            _list.Dock = DockStyle.Fill;
            _list.View = View.Details;
            _list.FullRowSelect = true;
            _list.GridLines = true;
            _list.VirtualMode = true;
            _list.MultiSelect = true;
            _list.HideSelection = false;
            _list.Columns.Add("Offset", 120);
            _list.Columns.Add("Kind", 130);
            _list.Columns.Add("Decoded", 90, HorizontalAlignment.Right);
            _list.Columns.Add("Names", 60, HorizontalAlignment.Right);
            _list.Columns.Add("Content names", 620);
            _list.RetrieveVirtualItem += OnRetrieveItem;
            _list.SelectedIndexChanged += (s, e) => ShowDetail();
            _list.DoubleClick += (s, e) => ExtractSelected();
            _list.Font = new Font("Consolas", 9f);

            // ---- detail
            _detail.Dock = DockStyle.Fill;
            _detail.Multiline = true;
            _detail.ReadOnly = true;
            _detail.ScrollBars = ScrollBars.Vertical;
            _detail.Font = new Font("Consolas", 9f);
            _detail.BackColor = SystemColors.Window;

            _preview.Dock = DockStyle.Fill;
            _preview.SizeMode = PictureBoxSizeMode.Zoom;
            _preview.BackColor = Color.FromArgb(32, 32, 34);

            _texList.Dock = DockStyle.Fill;
            _texList.Font = new Font("Consolas", 9f);
            _texList.IntegralHeight = false;
            _texList.SelectedIndexChanged += (s, e) => PreviewSelectedTexture();

            // left of the detail area: stream info (top) over the texture list (bottom)
            var leftInfo = new SplitContainer { Dock = DockStyle.Fill, Orientation = Orientation.Horizontal, SplitterDistance = 150 };
            leftInfo.Panel1.Controls.Add(_detail);
            leftInfo.Panel2.Controls.Add(_texList);

            var detailSplit = new SplitContainer { Dock = DockStyle.Fill, SplitterDistance = 430 };
            detailSplit.Panel1.Controls.Add(leftInfo);
            detailSplit.Panel2.Controls.Add(_preview);

            var rightSplit = new SplitContainer { Dock = DockStyle.Fill, Orientation = Orientation.Horizontal, SplitterDistance = 480 };
            rightSplit.Panel1.Controls.Add(_list);
            rightSplit.Panel2.Controls.Add(detailSplit);

            var mainSplit = new SplitContainer { Dock = DockStyle.Fill, SplitterDistance = 320 };
            mainSplit.Panel1.Controls.Add(_tree);
            mainSplit.Panel2.Controls.Add(rightSplit);

            Controls.Add(mainSplit);
            Controls.Add(tb);
            Controls.Add(menu);
            Controls.Add(strip);

            _searchTimer = new System.Windows.Forms.Timer { Interval = 180 };
            _searchTimer.Tick += (s, e) => { _searchTimer.Stop(); ApplySearch(); };

            _scanTimer = new System.Windows.Forms.Timer { Interval = 250 };
            _scanTimer.Tick += (s, e) => DrainScan();

            ShowBannerDetail();
        }

        private void ShowBannerDetail()
        {
            _detail.Text =
                "RPF9 Explorer\r\n\r\n" +
                "A pack's directory (its file names) is encrypted, so streams are shown by offset. " +
                "The names here are read from each stream's own decompressed content, not from the directory. " +
                "Select a stream to see its names; Extract decompresses it to a file you choose.";
        }

        private void ShowAbout()
        {
            MessageBox.Show(this,
                "RPF9 Explorer\r\nNative archive explorer for GTA VI / Leonida .rpf files.\r\n\r\n" +
                "Streams are found by scanning and verified by decompression. File names live in the " +
                "encrypted table of contents and are not recovered; names shown are read from content.",
                "About", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private void ChooseFile()
        {
            using (var dlg = new OpenFileDialog { Filter = "RPF archives (*.rpf)|*.rpf|All files (*.*)|*.*", Title = "Open an RPF9 archive" })
            {
                if (dlg.ShowDialog(this) == DialogResult.OK) StartScan(dlg.FileName);
            }
        }

        private void StartScan(string path)
        {
            _cts?.Cancel();
            _scanTimer.Stop();
            while (_queue.TryDequeue(out _)) { }   // clear any leftovers
            _path = path;
            _all = new List<Finding>();
            _subset = _all;
            _view = _all;
            _tree.Nodes.Clear();
            _list.VirtualListSize = 0;
            _list.Invalidate();
            _progress.Value = 0;
            _extractBtn.Enabled = false;
            _exportBtn.Enabled = false;
            _browsing = false;
            _scanPercent = 0;
            _scanFinished = false;
            _scanRunning = true;
            _scanSummary = null;
            long sizeBytes = new FileInfo(path).Length;
            _status.Text = $"Scanning {Path.GetFileName(path)} ({RpfScanner.HumanBytes(sizeBytes)})…";
            _cts = new CancellationTokenSource();
            var token = _cts.Token;
            _scanTimer.Start();

            Task.Run(() =>
            {
                try
                {
                    RpfScanner.Scan(path,
                        p => _scanPercent = (int)(p * 100),
                        () => token.IsCancellationRequested,
                        out ScanSummary summary,
                        f => _queue.Enqueue(f));
                    _scanSummary = summary;
                }
                catch (Exception ex)
                {
                    _scanSummary = new ScanSummary { Kinds = { ["error"] = 1 } };
                    BeginInvoke((Action)(() => _status.Text = "Scan failed: " + ex.Message));
                }
                finally
                {
                    _scanRunning = false;
                    _scanFinished = true;
                }
            });
        }

        // Runs on the UI thread every 250 ms: pull new findings into the live list so the
        // user sees results arrive, and finalize (build the tree) when the scan ends.
        private void DrainScan()
        {
            int moved = 0;
            while (moved < 4000 && _queue.TryDequeue(out Finding f)) { _all.Add(f); moved++; }

            if (!_browsing)
            {
                // while scanning, the list shows everything found so far (respecting the filter)
                ApplySearchLive();
            }

            if (_scanRunning || moved > 0)
            {
                int named = 0;
                for (int i = 0; i < _all.Count; i++) if (_all[i].Names.Count > 0) named++;
                _progress.Value = Math.Min(100, _scanPercent);
                _status.Text = $"Scanning {Path.GetFileName(_path)}…  {_all.Count:N0} streams  ({named:N0} named)  {_scanPercent}%";
            }

            if (_scanFinished && _queue.IsEmpty)
            {
                _scanTimer.Stop();
                var s = _scanSummary ?? new ScanSummary();
                // sort by offset and drop boundary overlaps so the view tiles cleanly
                _all.Sort((a, b) => a.Offset.CompareTo(b.Offset));
                var merged = new List<Finding>(_all.Count);
                long lastEnd = -1;
                foreach (var f in _all)
                {
                    if (f.Offset < lastEnd) continue;
                    merged.Add(f);
                    lastEnd = f.Offset + f.Stored;
                }
                _all = merged;
                BuildTree(Path.GetFileName(_path), s);
                _browsing = true;
                _exportBtn.Enabled = _all.Count > 0;
                _progress.Value = 100;
                int named = 0;
                for (int i = 0; i < _all.Count; i++) if (_all[i].Names.Count > 0) named++;
                string kinds = string.Join(", ", s.Kinds.OrderByDescending(k => k.Value).Select(k => k.Key + " " + k.Value));
                _status.Text = $"{Path.GetFileName(_path)}  ·  {RpfScanner.HumanBytes(s.Size)}  ·  {_all.Count:N0} streams  ·  {named:N0} named  ·  {kinds}";
            }
        }

        // Live variant used during scan: filter the growing _all list without resetting state.
        private void ApplySearchLive()
        {
            string term = _search.Text.Trim().ToLowerInvariant();
            if (string.IsNullOrEmpty(term))
            {
                _view = _all;
            }
            else
            {
                string hexq = term.StartsWith("0x") ? term.Substring(2) : term;
                _view = _all.Where(f =>
                    f.Names.Any(n => n.Contains(term)) ||
                    f.Offset.ToString("x").StartsWith(hexq)).ToList();
            }
            _list.VirtualListSize = _view.Count;
            _list.Invalidate();
        }

        private void BuildTree(string archive, ScanSummary s)
        {
            _tree.BeginUpdate();
            _tree.Nodes.Clear();
            var root = new TreeNode(archive) { Tag = _all };
            foreach (string kind in KindOrder.Concat(s.Kinds.Keys.Where(k => !KindOrder.Contains(k))))
            {
                var items = _all.Where(f => f.Kind == kind).ToList();
                if (items.Count == 0) continue;
                var kindNode = new TreeNode($"{kind}  [{items.Count:N0}]") { Tag = items };
                var named = items.Where(f => f.Names.Count > 0);
                var groups = named
                    .GroupBy(f => f.Names[0].Split('_')[0])
                    .OrderBy(g => g.Key, StringComparer.Ordinal);
                foreach (var g in groups)
                    kindNode.Nodes.Add(new TreeNode($"{g.Key}  [{g.Count():N0}]") { Tag = g.ToList() });
                root.Nodes.Add(kindNode);
            }
            _tree.Nodes.Add(root);
            root.Expand();
            _tree.EndUpdate();
            _tree.SelectedNode = root;
        }

        private void SelectNode(TreeNode node)
        {
            _subset = node?.Tag as List<Finding> ?? new List<Finding>();
            ApplySearch();
        }

        private void ApplySearch()
        {
            string term = _search.Text.Trim().ToLowerInvariant();
            if (string.IsNullOrEmpty(term))
            {
                _view = _subset;
            }
            else
            {
                string hexq = term.StartsWith("0x") ? term.Substring(2) : term;
                _view = _subset.Where(f =>
                    f.Names.Any(n => n.Contains(term)) ||
                    f.Offset.ToString("x").StartsWith(hexq)).ToList();
            }
            _list.VirtualListSize = _view.Count;
            _list.Invalidate();
            _extractBtn.Enabled = false;
            if (_view.Count == 0) { _detail.Clear(); }
        }

        private void OnRetrieveItem(object sender, RetrieveVirtualItemEventArgs e)
        {
            if (e.ItemIndex < 0 || e.ItemIndex >= _view.Count) { e.Item = new ListViewItem(""); return; }
            var f = _view[e.ItemIndex];
            string sample = f.Names.Count > 0 ? string.Join(", ", f.Names.Take(8)) :
                            (string.IsNullOrEmpty(f.Preview) ? "" : f.Preview);
            var item = new ListViewItem("0x" + f.Offset.ToString("x"));
            item.SubItems.Add(f.Kind);
            item.SubItems.Add(RpfScanner.HumanBytes(f.Decoded));
            item.SubItems.Add(f.Names.Count.ToString());
            item.SubItems.Add(sample);
            e.Item = item;
        }

        private IEnumerable<Finding> SelectedFindings()
        {
            foreach (int i in _list.SelectedIndices)
                if (i >= 0 && i < _view.Count) yield return _view[i];
        }

        private void ShowDetail()
        {
            var sel = SelectedFindings().ToList();
            _extractBtn.Enabled = sel.Count > 0;
            if (sel.Count != 1) { if (sel.Count == 0) return; }
            var f = sel[0];
            SetPreview(null);
            ClearTextures();
            var sb = new StringBuilder();
            sb.AppendLine($"offset 0x{f.Offset:x}   stored {RpfScanner.HumanBytes(f.Stored)}   decoded {RpfScanner.HumanBytes(f.Decoded)}   kind {f.Kind}");
            sb.AppendLine();

            // Precise CodeWalker-style parse for paged resources: if the stream is a texture
            // dictionary, list its textures with hash verification instead of a string sweep.
            if (f.Kind.StartsWith("resource"))
            {
                try
                {
                    var tex = TextureDict.Parse(RpfScanner.DecodeFull(_path, f.Offset, f.Stored));
                    if (tex != null)
                    {
                        int verified = 0;
                        foreach (var t in tex) if (t.HashOk) verified++;
                        sb.AppendLine($"texture dictionary — {tex.Count} textures ({verified} hash-verified)");
                        sb.AppendLine("select a texture below to preview; Save PNG exports it.");
                        _detail.Text = sb.ToString();
                        LoadTextures(f, tex);
                        return;
                    }
                }
                catch { /* fall through to the string-scan view */ }
            }

            if (f.Names.Count > 0)
            {
                sb.AppendLine($"names ({f.Names.Count}):");
                foreach (string n in f.Names) sb.AppendLine("  " + n);
            }
            else if (!string.IsNullOrEmpty(f.Preview))
            {
                sb.AppendLine("preview:");
                sb.AppendLine(f.Preview);
            }
            else sb.AppendLine("No content names recovered (binary payload).");
            _detail.Text = sb.ToString();
        }

        private void SetPreview(Bitmap bmp)
        {
            var old = _preview.Image;
            _preview.Image = bmp;
            old?.Dispose();
        }

        // The graphics segment is the zlib stream immediately after the dictionary's
        // system segment, i.e. the next finding by offset.
        private Finding GraphicsFor(Finding f)
        {
            Finding next = null; long best = long.MaxValue;
            foreach (var g in _all)
                if (g.Offset > f.Offset && g.Offset < best) { best = g.Offset; next = g; }
            return next;
        }

        private void ClearTextures()
        {
            _texList.Items.Clear();
            _curTex = null;
            _curGfx = null;
            _savePngBtn.Enabled = false;
        }

        // Cache a dictionary's textures and its graphics segment, fill the texture list,
        // and select the largest so it previews immediately.
        private void LoadTextures(Finding f, List<TexEntry> tex)
        {
            _curTex = tex;
            try
            {
                var g = GraphicsFor(f);
                _curGfx = g != null ? RpfScanner.DecodeFull(_path, g.Offset, g.Stored) : null;
            }
            catch { _curGfx = null; }

            int largest = -1; long bestArea = -1;
            _texList.BeginUpdate();
            for (int i = 0; i < tex.Count; i++)
            {
                var t = tex[i];
                _texList.Items.Add($"{(t.HashOk ? "✓" : "✗")} {t.Name}   {t.Width}x{t.Height} {TexturePreview.FormatName(t.Format)}");
                if (t.GfxOffset >= 0 && (long)t.Width * t.Height > bestArea) { bestArea = (long)t.Width * t.Height; largest = i; }
            }
            _texList.EndUpdate();
            if (largest >= 0) _texList.SelectedIndex = largest;   // triggers PreviewSelectedTexture
        }

        private void PreviewSelectedTexture()
        {
            int i = _texList.SelectedIndex;
            if (_curTex == null || _curGfx == null || i < 0 || i >= _curTex.Count) return;
            try
            {
                var bmp = TexturePreview.Decode(_curGfx, _curTex[i]);
                SetPreview(bmp);
                _savePngBtn.Enabled = bmp != null;
            }
            catch { SetPreview(null); _savePngBtn.Enabled = false; }
        }

        private void SavePng()
        {
            var bmp = _preview.Image as Bitmap;
            int i = _texList.SelectedIndex;
            if (bmp == null || _curTex == null || i < 0 || i >= _curTex.Count) return;
            using (var dlg = new SaveFileDialog
            {
                FileName = _curTex[i].Name + ".png",
                Filter = "PNG image (*.png)|*.png",
                Title = "Save texture as PNG"
            })
            {
                if (dlg.ShowDialog(this) != DialogResult.OK) return;
                try
                {
                    bmp.Save(dlg.FileName, System.Drawing.Imaging.ImageFormat.Png);
                    _status.Text = $"Saved {_curTex[i].Name}.png ({_curTex[i].Width}x{_curTex[i].Height})";
                }
                catch (Exception ex) { _status.Text = "Save failed: " + ex.Message; }
            }
        }

        private void ExtractSelected()
        {
            var sel = SelectedFindings().ToList();
            if (sel.Count == 0) return;
            if (sel.Count == 1)
            {
                var f = sel[0];
                using (var dlg = new SaveFileDialog
                {
                    FileName = "0x" + f.Offset.ToString("x") + RpfScanner.ExtFor(f.Kind),
                    Filter = "All files (*.*)|*.*",
                    Title = "Extract stream"
                })
                {
                    if (dlg.ShowDialog(this) != DialogResult.OK) return;
                    try
                    {
                        byte[] data = RpfScanner.DecodeFull(_path, f.Offset, f.Stored);
                        File.WriteAllBytes(dlg.FileName, data);
                        _status.Text = $"Extracted {RpfScanner.HumanBytes(data.Length)} → {Path.GetFileName(dlg.FileName)}";
                    }
                    catch (Exception ex) { _status.Text = "Extract failed: " + ex.Message; }
                }
            }
            else ExportMany(sel, "Extract selected streams to…");
        }

        private void ExportShown()
        {
            if (_view.Count == 0) return;
            ExportMany(_view, $"Export all {_view.Count:N0} shown streams to…");
        }

        private void ExportMany(List<Finding> rows, string title)
        {
            using (var dlg = new FolderBrowserDialog { Description = title })
            {
                if (dlg.ShowDialog(this) != DialogResult.OK) return;
                string folder = dlg.SelectedPath;
                _exportBtn.Enabled = false;
                _extractBtn.Enabled = false;
                _progress.Value = 0;
                var rowsCopy = rows.ToList();
                string path = _path;
                Task.Run(() =>
                {
                    int ok = 0;
                    var manifest = new StringBuilder("offset\tkind\tdecoded_bytes\tnames\r\n");
                    for (int i = 0; i < rowsCopy.Count; i++)
                    {
                        var f = rowsCopy[i];
                        try
                        {
                            byte[] data = RpfScanner.DecodeFull(path, f.Offset, f.Stored);
                            string name = "0x" + f.Offset.ToString("x") + RpfScanner.ExtFor(f.Kind);
                            File.WriteAllBytes(Path.Combine(folder, name), data);
                            manifest.Append($"0x{f.Offset:x}\t{f.Kind}\t{data.Length}\t{string.Join(";", f.Names)}\r\n");
                            ok++;
                        }
                        catch { }
                        if ((i & 31) == 0)
                        {
                            int pct = (int)(100.0 * (i + 1) / rowsCopy.Count);
                            BeginInvoke((Action)(() => _progress.Value = pct));
                        }
                    }
                    try { File.WriteAllText(Path.Combine(folder, "manifest.tsv"), manifest.ToString()); } catch { }
                    int done = ok;
                    BeginInvoke((Action)(() =>
                    {
                        _progress.Value = 100;
                        _exportBtn.Enabled = true;
                        _status.Text = $"Exported {done:N0} of {rowsCopy.Count:N0} streams + manifest.tsv → {folder}";
                    }));
                });
            }
        }
    }
}
