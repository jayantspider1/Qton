// Small difficulties of daily life that KIRO stumbled over in programs it had never seen (14 December 2026).
//     Practice8.exe <which window> <result file>
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Threading;
using F = System.Windows.Forms;

static class Practice8
{
    static string file; static readonly Dictionary<string, string> r = new Dictionary<string, string>();
    static void Keep(string k, string v) { r[k] = v; File.WriteAllLines(file, r.Select(p => p.Key + "=" + p.Value).ToArray(), new UTF8Encoding(false)); }
    static Window W(string title, Panel p) { return new Window { Title = title, Width = 480, Height = 400, Content = p, Left = 200, Top = 200 }; }

    // a tree that asks for the next level only when an entry is opened
    static TreeViewItem Branch(string name, Dictionary<string, string[]> below)
    {
        var t = new TreeViewItem { Header = name };
        if (below.ContainsKey(name))
        {
            t.Items.Add("loading"); bool asked = false;
            t.Expanded += delegate(object s, RoutedEventArgs e)
            {
                if (asked || e.OriginalSource != t) return; asked = true;
                var wait = new DispatcherTimer { Interval = TimeSpan.FromSeconds(0.8) };
                wait.Tick += delegate { wait.Stop(); t.Items.Clear(); foreach (var x in below[name]) t.Items.Add(Branch(x, below)); }; wait.Start();
            };
        }
        return t;
    }
    static Window Late()
    {
        var below = new Dictionary<string, string[]> { { "House", new[] { "Cellar", "Attic" } }, { "Attic", new[] { "Left room", "Right room" } }, { "Cellar", new[] { "Left room" } } };
        var p = new StackPanel(); var t = new TreeView { Height = 260 }; t.Items.Add(Branch("House", below));
        t.SelectedItemChanged += delegate { var i = t.SelectedItem as TreeViewItem; var up = i == null ? null : i.Parent as TreeViewItem; if (i != null) Keep("room", (up == null ? "" : up.Header + "/") + i.Header); };
        p.Children.Add(t); return W("Review Late", p);
    }

    // fields that say what they are for only in grey words inside them
    static Grid Field(string hint)
    {
        var g = new Grid { Margin = new Thickness(10), Width = 300, HorizontalAlignment = HorizontalAlignment.Left }; var box = new TextBox { Height = 26 }; var grey = new TextBlock { Text = hint, Margin = new Thickness(6, 4, 0, 0), IsHitTestVisible = false, Opacity = 0.5 };
        box.TextChanged += delegate { grey.Visibility = box.Text == "" ? Visibility.Visible : Visibility.Collapsed; Keep(hint, box.Text); }; g.Children.Add(box); g.Children.Add(grey); return g;
    }
    static Window Hints() { var p = new StackPanel(); p.Children.Add(new TextBlock { Text = "Town archive", FontSize = 20 }); p.Children.Add(Field("Part of a title")); p.Children.Add(Field("Card number")); p.Children.Add(new TextBlock { Text = "Opens at nine" }); return W("Review Hints", p); }

    // a drop-down that also takes other words, a title that tells what is open, and ticks that only an older interface tells
    static F.Form Guests()
    {
        var f = new F.Form { Text = "Review Guests", ClientSize = new System.Drawing.Size(420, 240), StartPosition = F.FormStartPosition.Manual, Location = new System.Drawing.Point(200, 200) };
        var c = new F.ComboBox { AccessibleName = "Firm", Left = 12, Top = 50, Width = 240 }; c.Items.AddRange(new object[] { "Birch", "Maple", "Oak" }); c.TextChanged += delegate { Keep("firm", c.Text); };
        var m = new F.MenuStrip(); var list = new F.ToolStripMenuItem("Guests"); foreach (var x in new[] { "Morning", "Evening" }) { var n = x; list.DropDownItems.Add(n, null, delegate { f.Text = "Review Guests - " + n; Keep("open", n); }); }
        var more = new F.ToolStripMenuItem("Extras"); var lamp = new F.ToolStripMenuItem("Lamp") { CheckOnClick = true }; lamp.CheckedChanged += delegate { Keep("lamp", lamp.Checked ? "on" : "off"); }; more.DropDownItems.Add(lamp); more.DropDownItems.Add("Flowers"); list.DropDownItems.Add(more);
        m.Items.Add(list); f.Controls.Add(m); f.Controls.Add(c); return f;
    }

    // a table that is wider than its window. The numbers are private, also when other columns are out of sight
    static F.Form Wide()
    {
        var f = new F.Form { Text = "Review Wide", ClientSize = new System.Drawing.Size(420, 240), StartPosition = F.FormStartPosition.Manual, Location = new System.Drawing.Point(200, 200) };
        var g = new F.DataGridView { AccessibleName = "Guests", Dock = F.DockStyle.Fill, AllowUserToAddRows = false, ReadOnly = true, RowHeadersVisible = true };
        foreach (var x in new[] { "Guest", "PIN", "Floor", "Day", "Day", "Meal", "Bath", "Garden" }) g.Columns.Add(x, x);
        g.Rows.Add("Ames", "4711", "2", "Mon", "Tue", "late", "no", "south"); g.Rows.Add("Bond", "5822", "3", "Wed", "Thu", "early", "yes", "north"); f.Controls.Add(g); return f;
    }

    [STAThread]
    static void Main(string[] a)
    {
        file = a[1];
        if (a[0] == "guests") { F.Application.EnableVisualStyles(); F.Application.Run(Guests()); return; }
        if (a[0] == "wide") { F.Application.Run(Wide()); return; }
        new Application().Run(a[0] == "late" ? Late() : Hints());
    }
}
