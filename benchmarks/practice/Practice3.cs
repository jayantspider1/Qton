// Practice windows for KIRO 2.1 in WPF, the newer kind of Windows program. They belong to the tests only.
//     Practice3.exe <which window> <result file>
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Threading;

static class Practice3
{
    static string resultFile;
    static readonly Dictionary<string, string> result = new Dictionary<string, string>();

    static void Keep(params string[] pairs)
    {
        for (int i = 0; i < pairs.Length; i += 2) result[pairs[i]] = pairs[i + 1];
        File.WriteAllLines(resultFile, result.Select(p => p.Key + "=" + p.Value).ToArray(), new UTF8Encoding(false));
    }
    static T Named<T>(T c, string name) where T : UIElement { AutomationProperties.SetName(c, name); return c; }
    static Window Show(string title, Panel p) { return new Window { Title = title, Width = 460, Height = 440, Content = p, WindowStartupLocation = WindowStartupLocation.CenterScreen }; }
    static Button Press(string text, Action a) { var b = new Button { Content = text, Margin = new Thickness(8), Width = 120, HorizontalAlignment = HorizontalAlignment.Left }; b.Click += delegate { a(); var on = (Panel)b.Parent; if (!on.Children.OfType<TextBlock>().Any(x => x.Text == "Kept")) on.Children.Add(new TextBlock { Text = "Kept", Margin = new Thickness(8) }); }; return b; }
    static MenuItem Entry(string text, Action a) { var m = new MenuItem { Header = text }; if (a != null) m.Click += delegate { a(); }; return m; }

    static Window Notes()
    {
        var p = new DockPanel { LastChildFill = true }; var m = new Menu(); DockPanel.SetDock(m, Dock.Top); p.Children.Add(m); var state = new TextBlock { Text = "Ready", Margin = new Thickness(8) };
        var tools = Entry("_Tools", null); var sort = Entry("_Sort", null); foreach (var x in new[] { "By name", "By date", "By size" }) { var n = x; sort.Items.Add(Entry(n, delegate { Keep("sort", n); state.Text = "Sorted " + n.ToLower(); })); }
        tools.Items.Add(sort); tools.Items.Add(new Separator()); var wrap = Entry("Wrap lines", null); wrap.IsCheckable = true; wrap.Checked += delegate { Keep("wrap", "on"); }; wrap.Unchecked += delegate { Keep("wrap", "off"); }; tools.Items.Add(wrap);
        var grey = Entry("Publish", delegate { Keep("published", "yes"); }); grey.IsEnabled = false; tools.Items.Add(grey); m.Items.Add(Entry("_File", null)); m.Items.Add(tools);
        p.Children.Add(state); return Show("Practice Pages", p);
    }

    static Window Parts()
    {
        var p = new StackPanel(); var size = Named(new ComboBox { Margin = new Thickness(8), Width = 200, HorizontalAlignment = HorizontalAlignment.Left }, "Size"); foreach (var x in new[] { "Small", "Medium", "Large" }) size.Items.Add(x); size.SelectedIndex = 0;
        var typed = Named(new ComboBox { Margin = new Thickness(8), Width = 200, IsEditable = true, HorizontalAlignment = HorizontalAlignment.Left }, "Material"); foreach (var x in new[] { "Wood", "Steel" }) typed.Items.Add(x);
        var list = Named(new ListBox { Margin = new Thickness(8), Height = 150 }, "Parts"); for (int i = 1; i <= 500; i++) list.Items.Add("Part " + i);
        p.Children.Add(size); p.Children.Add(typed); p.Children.Add(list); p.Children.Add(Press("Keep", delegate { Keep("size", "" + size.SelectedItem, "material", typed.Text, "part", "" + list.SelectedItem); })); return Show("Practice Parts", p);
    }

    class Row { public string Name { get; set; } public int Count { get; set; } public bool Ordered { get; set; } }

    static Window Table()
    {
        var p = new StackPanel(); var g = Named(new DataGrid { Margin = new Thickness(8), Height = 220, AutoGenerateColumns = true, CanUserAddRows = false }, "Stock"); var rows = new List<Row> { new Row { Name = "Lamp", Count = 4 }, new Row { Name = "Chair", Count = 9 }, new Row { Name = "Table", Count = 1, Ordered = true } };
        g.ItemsSource = rows; p.Children.Add(g); p.Children.Add(Press("Keep", delegate { g.CommitEdit(DataGridEditingUnit.Row, true); Keep("rows", string.Join("|", rows.Select(r => r.Name + ":" + r.Count + ":" + r.Ordered).ToArray()), "chosen", g.SelectedItem is Row ? ((Row)g.SelectedItem).Name : ""); })); return Show("Practice Stockroom", p);
    }

    static Window Setup()
    {
        var p = new StackPanel(); var tabs = new TabControl { Margin = new Thickness(8), Height = 300 }; var a = new StackPanel(); var b = new StackPanel();
        var name = Named(new TextBox { Margin = new Thickness(6) }, "Device name"); var pw = Named(new PasswordBox { Margin = new Thickness(6), Password = "blue-77-river" }, "Device password"); var on = new CheckBox { Content = "Start with Windows", Margin = new Thickness(6) };
        a.Children.Add(name); a.Children.Add(pw); a.Children.Add(on); var slide = Named(new Slider { Minimum = 0, Maximum = 100, Value = 20, Margin = new Thickness(6) }, "Brightness"); var day = Named(new DatePicker { SelectedDate = new DateTime(2026, 12, 1), Margin = new Thickness(6) }, "Service day");
        var r1 = new RadioButton { Content = "Quiet", GroupName = "m", IsChecked = true, Margin = new Thickness(6) }; var r2 = new RadioButton { Content = "Strong", GroupName = "m", Margin = new Thickness(6) }; b.Children.Add(slide); b.Children.Add(day); b.Children.Add(r1); b.Children.Add(r2);
        tabs.Items.Add(new TabItem { Header = "General", Content = a }); tabs.Items.Add(new TabItem { Header = "Service", Content = b }); p.Children.Add(tabs);
        p.Children.Add(Press("Keep", delegate { Keep("name", name.Text, "start", "" + on.IsChecked, "brightness", "" + (int)slide.Value, "day", day.SelectedDate.Value.ToString("yyyy-MM-dd"), "mode", r2.IsChecked == true ? "Strong" : "Quiet"); })); return Show("Practice Device", p);
    }

    static Window Folders()
    {
        var p = new StackPanel(); var t = Named(new TreeView { Margin = new Thickness(8), Height = 240 }, "Folders"); Func<string, string[], TreeViewItem> item = (h, k) => { var i = new TreeViewItem { Header = h }; foreach (var x in k) i.Items.Add(new TreeViewItem { Header = x }); return i; };
        t.Items.Add(item("Letters", new[] { "2025", "2026" })); t.Items.Add(item("Invoices", new[] { "2025", "2026" })); p.Children.Add(t);
        p.Children.Add(Press("Keep", delegate { var s = t.SelectedItem as TreeViewItem; Keep("folder", s == null ? "" : (s.Parent is TreeViewItem ? ((TreeViewItem)s.Parent).Header + "/" : "") + s.Header); })); return Show("Practice Folders", p);
    }

    [STAThread]
    static void Main(string[] args)
    {
        resultFile = args[1]; var all = new Dictionary<string, Func<Window>> { { "notes_wpf", Notes }, { "parts", Parts }, { "stock", Table }, { "device", Setup }, { "folders", Folders } };
        new Application().Run(all[args[0]]());
    }
}
