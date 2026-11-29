using System;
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

            var rightSplit = new SplitContainer { Dock = DockStyle.Fill, Orientation = Orientation.Horizontal, SplitterDistance = 480 };
            rightSplit.Panel1.Controls.Add(_list);
            rightSplit.Panel2.Controls.Add(_detail);

            var mainSplit = new SplitContainer { Dock = DockStyle.Fill, SplitterDistance = 320 };
            mainSplit.Panel1.Controls.Add(_tree);
            mainSplit.Panel2.Controls.Add(rightSplit);

            Controls.Add(mainSplit);
            Controls.Add(tb);
            Controls.Add(menu);
            Controls.Add(strip);

            _searchTimer = new System.Windows.Forms.Timer { Interval = 180 };
            _searchTimer.Tick += (s, e) => { _searchTimer.Stop(); ApplySearch(); };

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
            _path = path;
            _all = new List<Finding>();
            _subset = new List<Finding>();
            _view = new List<Finding>();
            _tree.Nodes.Clear();
            _list.VirtualListSize = 0;
            _progress.Value = 0;
            _extractBtn.Enabled = false;
            _exportBtn.Enabled = false;
            _status.Text = "Scanning " + Path.GetFileName(path) + "…";
            _cts = new CancellationTokenSource();
            var token = _cts.Token;

            Task.Run(() =>
            {
                try
                {
                    var findings = RpfScanner.Scan(path,
                        p => BeginInvoke((Action)(() => { if (!token.IsCancellationRequested) _progress.Value = (int)(p * 100); })),
                        () => token.IsCancellationRequested,
                        out ScanSummary summary);
                    if (token.IsCancellationRequested) return;
                    BeginInvoke((Action)(() => ScanDone(findings, summary)));
                }
                catch (Exception ex)
                {
                    BeginInvoke((Action)(() => _status.Text = "Scan failed: " + ex.Message));
                }
            });
        }

        private void ScanDone(List<Finding> findings, ScanSummary s)
        {
            _all = findings;
            BuildTree(Path.GetFileName(_path), s);
            _exportBtn.Enabled = findings.Count > 0;
            string kinds = string.Join(", ", s.Kinds.OrderByDescending(k => k.Value).Select(k => k.Key + " " + k.Value));
            _status.Text = $"{Path.GetFileName(_path)}  ·  {RpfScanner.HumanBytes(s.Size)}  ·  {s.Streams:N0} streams  ·  {s.Named:N0} named  ·  {kinds}";
            _progress.Value = 100;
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
            var sb = new StringBuilder();
            sb.AppendLine($"offset 0x{f.Offset:x}   stored {RpfScanner.HumanBytes(f.Stored)}   decoded {RpfScanner.HumanBytes(f.Decoded)}   kind {f.Kind}");
            sb.AppendLine();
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
