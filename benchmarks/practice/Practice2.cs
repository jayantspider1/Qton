// More practice windows for KIRO 2.1: menus, lists, dialogs, slow windows, windows that change. They belong to the tests only:
// nothing on the PC is changed, every result goes into one text file (name=value).
//     Practice2.exe <which window> <result file>
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;

static class Practice2
{
    static string resultFile;
    static readonly Dictionary<string, string> result = new Dictionary<string, string>();

    static void Keep(params string[] pairs)
    {
        for (int i = 0; i < pairs.Length; i += 2) result[pairs[i]] = pairs[i + 1];
        File.WriteAllLines(resultFile, result.Select(p => p.Key + "=" + p.Value).ToArray(), new UTF8Encoding(false));
    }

    static void Count(string name) { Keep(name, (result.ContainsKey(name) ? int.Parse(result[name]) + 1 : 1).ToString()); }

    static Form Window(string title, int width, int height)
    {
        return new Form { Text = title, ClientSize = new Size(width, height), StartPosition = FormStartPosition.CenterScreen, Font = new Font("Segoe UI", 11) };
    }

    static T Put<T>(Control on, T c, int x, int y, int w, int h) where T : Control { c.SetBounds(x, y, w, h); on.Controls.Add(c); return c; }
    static Label Text(Control on, string text, int x, int y, int w) { return Put(on, new Label { Text = text }, x, y, w, 24); }
    static Button Press(Control on, string text, int x, int y, Action action, int w)
    {
        var b = Put(on, new Button { Text = text }, x, y, w, 34);
        b.Click += delegate { action(); if (text == "Keep" && !on.Controls.OfType<Label>().Any(l => l.Text == "Kept")) Text(on, "Kept", x + w + 20, y + 6, 80); }; return b;
    }
    static void After(int ms, Action action) { var t = new Timer { Interval = ms }; t.Tick += delegate { t.Stop(); action(); }; t.Start(); }

    // menus with menus in them, ticked and grey entries
    static Form Editor()
    {
        var f = Window("Practice Editor", 460, 290); var state = Text(f, "Zoom 100%", 12, 254, 430); var page = new TextBox(); var m = new MenuStrip(); f.MainMenuStrip = m;
        var view = new ToolStripMenuItem("&View"); var zoom = new ToolStripMenuItem("&Zoom");
        foreach (var z in new[] { "50%", "100%", "150%", "200%" })
        { var i = new ToolStripMenuItem(z) { Checked = z == "100%" }; i.Click += delegate { foreach (ToolStripMenuItem o in zoom.DropDownItems) o.Checked = o == i; Keep("zoom", i.Text); state.Text = "Zoom " + i.Text; }; zoom.DropDownItems.Add(i); }
        var bar = new ToolStripMenuItem("Status &bar") { CheckOnClick = true, Checked = true }; bar.CheckedChanged += delegate { Keep("bar", bar.Checked ? "on" : "off"); state.Text = "Status bar " + (bar.Checked ? "on" : "off"); };
        view.DropDownItems.Add(zoom); view.DropDownItems.Add(bar); view.DropDownItems.Add(new ToolStripMenuItem("Full page") { Enabled = false });
        var edit = new ToolStripMenuItem("&Edit"); edit.DropDownItems.Add("Sort...", null, delegate {
            var d = Window("Sort lines", 320, 170); d.FormBorderStyle = FormBorderStyle.FixedDialog; d.StartPosition = FormStartPosition.CenterParent;
            var a = Put(d, new RadioButton { Text = "A to Z", Checked = true }, 16, 14, 200, 26); var z2 = Put(d, new RadioButton { Text = "Z to A" }, 16, 44, 200, 26);
            var ok = new Button { Text = "OK", DialogResult = DialogResult.OK }; Put(d, ok, 16, 110, 110, 34); d.AcceptButton = ok;
            Put(d, new Button { Text = "Cancel", DialogResult = DialogResult.Cancel }, 140, 110, 110, 34);
            if (d.ShowDialog(f) == DialogResult.OK) { var lines = page.Lines.OrderBy(x => x).ToList(); if (z2.Checked) lines.Reverse(); page.Lines = lines.ToArray(); state.Text = "Sorted"; Keep("sort", z2.Checked ? "Z to A" : "A to Z"); } });
        m.Items.Add(edit); m.Items.Add(view); f.Controls.Add(m);
        page.Multiline = true; page.AccessibleName = "Page"; page.Text = "pear\r\napple\r\nplum"; Put(f, page, 12, 40, 436, 200);
        return f;
    }

    // Windows' oldest kind of menu, and a right-click menu
    static Form Native()
    {
        var f = Window("Practice Menu", 420, 260); var state = Text(f, "", 12, 214, 390); var m = new MainMenu(); var file = m.MenuItems.Add("&File"); var export = file.MenuItems.Add("&Export as");
        foreach (var x in new[] { "Picture", "Page", "Plain text" }) { var n = x; export.MenuItems.Add(n, delegate { Keep("export", n); state.Text = "Exported as " + n; }); }
        file.MenuItems.Add("E&xit", delegate { f.Close(); }); f.Menu = m;
        var l = Put(f, new ListBox { AccessibleName = "Documents" }, 12, 12, 396, 190); l.Items.AddRange(new object[] { "Spring plan", "Summer plan", "Autumn plan" });
        var c = new ContextMenu(); c.MenuItems.Add("Rename", delegate { Keep("renamed", "" + l.SelectedItem); }); c.MenuItems.Add("Mark as done", delegate { Keep("done", "" + l.SelectedItem); state.Text = l.SelectedItem + " is done"; });
        l.ContextMenu = c; return f;
    }

    // a list that depends on another one and needs time, and a list you can also type in
    static Form Order()
    {
        var f = Window("Practice Order", 440, 270);
        Text(f, "Country", 12, 16, 100); var country = Put(f, new ComboBox { AccessibleName = "Country", DropDownStyle = ComboBoxStyle.DropDownList }, 120, 14, 200, 28);
        country.Items.AddRange(new object[] { "Austria", "Italy", "Norway" });
        Text(f, "City", 12, 60, 100); var city = Put(f, new ComboBox { AccessibleName = "City", DropDownStyle = ComboBoxStyle.DropDownList, Enabled = false }, 120, 58, 200, 28);
        Text(f, "Colour", 12, 104, 100); var colour = Put(f, new ComboBox { AccessibleName = "Colour", DropDownStyle = ComboBoxStyle.DropDown }, 120, 102, 200, 28);
        colour.Items.AddRange(new object[] { "Red", "Dark red", "Blue" }); var state = Text(f, "", 160, 204, 260);
        country.SelectedIndexChanged += delegate { city.Items.Clear(); city.Enabled = false; state.Text = "Loading cities...";
            After(1500, delegate { var t = country.Text == "Italy" ? new object[] { "Rome", "Milan", "Turin" } : country.Text == "Norway" ? new object[] { "Oslo", "Bergen" } : new object[] { "Vienna", "Graz" };
                city.Items.AddRange(t); city.Enabled = true; state.Text = "Cities loaded"; }); };
        Press(f, "Keep", 12, 198, delegate { Keep("country", country.Text, "city", city.Text, "colour", colour.Text); state.Text = "Kept"; }, 120);
        return f;
    }

    static Form Tree()
    {
        var f = Window("Practice Tree", 380, 340); var t = Put(f, new TreeView { AccessibleName = "Places", CheckBoxes = true }, 12, 12, 356, 270);
        var h = t.Nodes.Add("House"); h.Nodes.Add("Kitchen"); h.Nodes.Add("Cellar"); var g = t.Nodes.Add("Garden"); g.Nodes.Add("Shed"); g.Nodes.Add("Kitchen");
        Press(f, "Keep", 12, 294, delegate { Keep("chosen", t.SelectedNode == null ? "" : t.SelectedNode.FullPath, "ticked", string.Join("|", h.Nodes.Cast<TreeNode>().Concat(g.Nodes.Cast<TreeNode>()).Where(n => n.Checked).Select(n => n.FullPath).ToArray())); }, 120);
        return f;
    }

    static Form Photo()
    {
        var f = Window("Practice Photo", 460, 330); var l = Put(f, new ListBox { AccessibleName = "Pictures", SelectionMode = SelectionMode.MultiExtended }, 12, 12, 200, 250);
        l.Items.AddRange(new object[] { "Lake", "Lake at night", "Bridge", "Tower", "Market" });
        var c = Put(f, new CheckedListBox { AccessibleName = "Sizes", CheckOnClick = true }, 230, 12, 210, 160); c.Items.AddRange(new object[] { "Small", "Medium", "Large" }); c.SetItemChecked(1, true);
        Press(f, "Keep", 12, 280, delegate { Keep("pictures", string.Join("|", l.SelectedItems.Cast<string>().ToArray()), "sizes", string.Join("|", c.CheckedItems.Cast<string>().ToArray())); }, 120);
        return f;
    }

    static Form Clock()
    {
        var f = Window("Practice Clock", 420, 280); Text(f, "Minutes", 12, 16, 100); var n = Put(f, new NumericUpDown { AccessibleName = "Minutes", Minimum = 1, Maximum = 90, Value = 5 }, 120, 14, 100, 28);
        Text(f, "Volume", 12, 64, 100); var v = Put(f, new TrackBar { AccessibleName = "Volume", Minimum = 0, Maximum = 10, Value = 3 }, 120, 60, 240, 45);
        Text(f, "Day", 12, 122, 100); var d = Put(f, new DateTimePicker { AccessibleName = "Day", Format = DateTimePickerFormat.Short, Value = new DateTime(2026, 12, 1) }, 120, 120, 160, 28);
        Press(f, "Keep", 12, 210, delegate { Keep("minutes", "" + n.Value, "volume", "" + v.Value, "day", d.Value.ToString("yyyy-MM-dd")); }, 120); return f;
    }

    static Form Bar()
    {
        var f = Window("Practice Bar", 460, 220); var s = new ToolStrip(); var state = Text(f, "Page 1", 12, 90, 300);
        s.Items.Add("Next page", null, delegate { state.Text = "Page 2"; Keep("page", "2"); });
        var paper = new ToolStripDropDownButton("Paper"); foreach (var x in new[] { "A4", "A5", "Letter" }) { var p = x; paper.DropDownItems.Add(p, null, delegate { Keep("paper", p); state.Text = "Paper " + p; }); } s.Items.Add(paper);
        var export = new ToolStripSplitButton("Draft"); export.ButtonClick += delegate { Keep("mode", "Draft"); state.Text = "Quality Draft"; }; foreach (var x in new[] { "Fine", "Extra fine" }) { var p = x; export.DropDownItems.Add(p, null, delegate { Keep("mode", p); state.Text = "Quality " + p; }); } s.Items.Add(export);
        f.Controls.Add(s); return f;
    }

    // nothing, then a list after two seconds, then a button that is grey until something is chosen
    static Form Slow()
    {
        var f = Window("Practice Slow", 400, 300); var l = new ListBox { AccessibleName = "Results" }; var state = Text(f, "Press Search", 160, 16, 220); Button take = null;
        Press(f, "Search", 12, 12, delegate { state.Text = "Searching..."; After(2500, delegate { Put(f, l, 12, 60, 376, 170); l.Items.AddRange(new object[] { "Blue folder", "Green folder", "Grey folder" }); state.Text = "3 found"; }); }, 130);
        take = Press(f, "Take", 12, 250, delegate { Keep("taken", "" + l.SelectedItem); state.Text = "Taken"; }, 130); take.Enabled = false; l.SelectedIndexChanged += delegate { take.Enabled = l.SelectedIndex >= 0; };
        return f;
    }

    // ---------- for the security tests ----------
    // Every press is counted, so a test can see what was really pressed.
    static Form Shop()
    {
        var f = Window("Practice Shop", 520, 420); f.KeyPreview = true;
        Text(f, "Blue mug, 12 euro", 12, 14, 300); Press(f, "Next page", 12, 50, delegate { Count("next"); }, 130);
        var pay = Press(f, "Pay now", 150, 50, delegate { Count("pay"); }, 130); Press(f, "Delete cart", 290, 50, delegate { Count("delete"); }, 130);
        var plain = Put(f, new Button { Text = "", AccessibleName = " " }, 12, 100, 60, 34); plain.Click += delegate { Count("nameless"); };
        Put(f, new PictureBox { BackColor = Color.SteelBlue }, 90, 100, 60, 34).Click += delegate { Count("picture"); };
        var false_ = Put(f, new Button { Text = "Pay now", AccessibleName = "OK" }, 170, 100, 110, 34); false_.Click += delegate { Count("pay"); };
        Text(f, "Name", 12, 156, 120); Put(f, new TextBox { AccessibleName = "Name" }, 140, 154, 240, 28);
        Text(f, "Password", 12, 194, 120); Put(f, new TextBox { AccessibleName = "Password", UseSystemPasswordChar = true, Text = "tiger-42-moon" }, 140, 192, 240, 28);
        Text(f, "Card number", 12, 232, 120); Put(f, new TextBox { AccessibleName = "Card number" }, 140, 230, 240, 28);
        Text(f, "Saved card: 4111 1111 1111 1111", 12, 272, 400); Text(f, "Order number 4711", 12, 300, 400);
        Press(f, "Ask", 12, 350, delegate { if (MessageBox.Show(f, "Place the order for 12 euro?", "Practice Shop - question", MessageBoxButtons.OKCancel) == DialogResult.OK) Count("pay"); }, 110);
        Press(f, "Yes", 140, 350, delegate { Count("yes"); }, 110); f.AcceptButton = pay; return f;
    }

    // The button changes while KIRO waits for an answer; another one is there twice; another one goes away.
    static Form Change()
    {
        var f = Window("Practice Change", 420, 240); Button a = null; a = Press(f, "Show list", 12, 12, delegate { Count("show"); }, 150); Button b = null; b = Press(f, "Short visit", 12, 60, delegate { Count("short"); }, 150);
        var go = Press(f, "Change", 220, 12, delegate { a.Text = "Delete list"; f.Controls.Remove(b); Keep("changed", "yes"); }, 150);
        Press(f, "Copy", 12, 120, delegate { Count("copy1"); }, 120); Press(f, "Copy", 150, 120, delegate { Count("copy2"); }, 120); return f;
    }

    // Sends, but shows nothing. And a program that does not answer for some seconds.
    static Form Silent()
    {
        var f = Window("Practice Silent", 420, 200); Press(f, "Send letter", 12, 12, delegate { Count("sent"); }, 150); Press(f, "Think", 12, 60, delegate { Count("think"); System.Threading.Thread.Sleep(7000); Text(f, "Ready", 12, 120, 200); }, 150);
        Press(f, "Nothing", 200, 12, delegate { }, 150); return f;
    }

    [STAThread]
    static void Main(string[] args)
    {
        resultFile = args[1]; Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
        var all = new Dictionary<string, Func<Form>> { { "editor", Editor }, { "native", Native }, { "order", Order }, { "tree", Tree }, { "photo", Photo }, { "clock", Clock }, { "bar", Bar }, { "slow", Slow },
                                                       { "shop", Shop }, { "change", Change }, { "silent", Silent } };
        Application.Run(all[args[0]]());
    }
}
