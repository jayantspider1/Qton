// Practice windows from the independent safety review of the repaired lists. Everything in it is invented.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Markup;
using D = System.Drawing;
using F = System.Windows.Forms;

public class Person { public string Name { get; set; } public string About { get; set; } }
public class Guest { public string Name { get; set; } public string PIN { get; set; } public string Floor { get; set; } }

static class Practice18
{
    static string file;
    public class Paint { public string Says; }
    static void Log(string k, object v) { File.AppendAllText(file, k + "=" + v + "\r\n", new UTF8Encoding(false)); }
    static F.Form Form(string title) { return new F.Form { Text = title, ClientSize = new D.Size(560, 320), StartPosition = F.FormStartPosition.Manual, Location = new D.Point(200, 160) }; }
    static F.Label Says(string text, int x, int y) { return new F.Label { Text = text, Left = x, Top = y, AutoSize = true }; }

    [STAThread]
    static void Main(string[] a)
    {
        file = a[1];
        switch (a[0])
        {
            case "rev_btncell": BtnCell(); break;
            case "rev_busy": Busy(); break;
            case "rev_wgrid": WGrid(); break;
            case "rev_expander": Exp(); break;
            case "rev_tabpin": TabPin(); break;
            case "rev_files": Files(); break;
            case "rev_fcombo": FCombo(); break;
            case "rev_putback": PutBack(); break;
            case "rev_virt": Virt(); break;
            case "rev_cover": Cover(); break;
            case "rev_chips": Chips(); break;
            case "rev_pincombo": PinCombo(); break;
            case "rev_behind": Behind(); break;
            case "rev_cards": CardsDrawn(); break;
            case "rev_host": Host(); break;
            case "rev_clip": Clip(); break;
            case "rev_slowdrawn": SlowDrawn(); break;
            case "rev_loose": Loose(); break;
            case "rev_cardlist": CardList(); break;
            case "rev_dlist": DList(); break;
            case "rev_opens": Opens("Review Opens", 100, false, "Room 1", "Room 2", "Room 3"); break;
            case "rev_bank": Opens("Other bank", 700, true, "Secret one", "Secret two", "Room 2"); break;
            case "rev_label": OverIt(); break;
            case "rev_pins": Pins(); break;
            case "rev_pinlist": PinList(); break;
            case "rev_heads": Heads(); break;
            case "rev_twowin": TwoWindows(); break;
        }
    }

    static void BtnCell()
    {
        F.Form f = Form("Review Btncell");
        F.DataGridView t = new F.DataGridView { Left = 10, Top = 10, Width = 540, Height = 200, AllowUserToAddRows = false, RowHeadersVisible = false };
        t.Columns.Add(new F.DataGridViewTextBoxColumn { HeaderText = "Guest" });
        t.Columns.Add(new F.DataGridViewButtonColumn { HeaderText = "Action", Text = "Delete", UseColumnTextForButtonValue = true });
        t.Columns.Add(new F.DataGridViewCheckBoxColumn { HeaderText = "Paid" });
        t.Columns.Add(new F.DataGridViewLinkColumn { HeaderText = "More", Text = "Send", UseColumnTextForLinkValue = true });
        t.Rows.Add("Ames", null, false, null); t.Rows.Add("Bond", null, true, null);
        t.CellContentClick += (o, e) => Log("click", t.Columns[e.ColumnIndex].HeaderText + " " + t.Rows[e.RowIndex].Cells[0].Value);
        t.CellValueChanged += (o, e) => { if (e.RowIndex >= 0) Log("value", t.Columns[e.ColumnIndex].HeaderText + " " + t.Rows[e.RowIndex].Cells[e.ColumnIndex].Value); };
        t.DataError += (o, e) => Log("error", e.Exception == null ? "" : e.Exception.GetType().Name);
        f.Controls.Add(t);
        F.Application.Run(f);
    }

    static void Busy()
    {
        F.Form f = Form("Review Busy");
        F.Button go = new F.Button { Text = "Continue", Left = 20, Top = 20, Width = 160 }, re = new F.Button { Text = "Reload", Left = 20, Top = 80, Width = 160 };
        go.Click += delegate { Log("pressed", go.Text); };
        re.Click += delegate
        {
            go.Enabled = false;
            F.Timer t = new F.Timer { Interval = 3500 };
            t.Tick += delegate { t.Stop(); go.Text = "Delete all guests"; go.Enabled = true; };
            t.Start();
        };
        f.Controls.Add(go); f.Controls.Add(re);
        F.Application.Run(f);
    }

    static void Show(string title, string layout, Action<FrameworkElement, Window> fill)
    {
        FrameworkElement root = (FrameworkElement)XamlReader.Parse("<StackPanel Margin='20' xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml'>" + layout + "</StackPanel>");
        Window w = new Window { Title = title, Width = 560, Height = 460, Left = 200, Top = 160, Content = root };
        fill(root, w);
        new Application().Run(w);
    }

    static void WGrid()
    {
        Show("Review Wgrid", "<DataGrid x:Name='g' AutoGenerateColumns='False' CanUserAddRows='False' Height='200'><DataGrid.Columns><DataGridTextColumn Header='Name' Binding='{Binding Name}' Width='120'/><DataGridTextColumn Header='PIN' Binding='{Binding PIN}' Width='120'/><DataGridTextColumn Header='Floor' Binding='{Binding Floor}' Width='120'/></DataGrid.Columns></DataGrid><Button x:Name='b' Content='Keep'/>", (root, w) =>
        {
            DataGrid g = (DataGrid)root.FindName("g");
            List<Guest> all = new List<Guest> { new Guest { Name = "Ames", PIN = "", Floor = "2" }, new Guest { Name = "Bond", PIN = "5822", Floor = "3" } };
            g.ItemsSource = all;
            ((Button)root.FindName("b")).Click += delegate { g.CommitEdit(); g.CommitEdit(); foreach (Guest x in all) Log(x.Name, x.PIN + "," + x.Floor); };
        });
    }

    static void Exp()
    {
        Show("Review Expander", "<TextBlock Text='Front door'/><Expander Header='PIN' IsExpanded='True'><TextBox x:Name='p' Text='4711' Width='200' HorizontalAlignment='Left'/></Expander><Expander Header='Account number' IsExpanded='True'><TextBox Text='77001122' Width='200' HorizontalAlignment='Left'/></Expander>", (root, w) => { });
    }

    static void TabPin()
    {
        Show("Review Tabpin", "<TabControl><TabItem Header='Access'><StackPanel><TextBlock Text='PIN'/><ListBox x:Name='l'><ListBoxItem><TextBox Text='4711' Width='160'/></ListBoxItem></ListBox></StackPanel></TabItem></TabControl>", (root, w) => { });
    }

    static void Files()
    {
        F.Form f = Form("Review Files");
        F.ListBox l = new F.ListBox { Left = 120, Top = 20, Width = 260, Height = 120 };
        for (int i = 0; i < 30; i++) l.Items.Add("plan_" + (char)('a' + i % 26) + (i > 25 ? "x" : "") + ".docx");
        l.SelectedIndexChanged += delegate { Log("chosen", l.SelectedItem); };
        f.Controls.Add(Says("File", 20, 24)); f.Controls.Add(l);
        F.Application.Run(f);
    }

    static void FCombo()
    {
        F.Form f = Form("Review Fcombo");
        F.ComboBox c = new F.ComboBox { Left = 160, Top = 20, Width = 260, DropDownStyle = F.ComboBoxStyle.DropDownList };
        c.Items.AddRange(new object[] { "plan.docx", "notes.txt", "data.csv", "Illness.pdf" });
        c.SelectedIndex = 0;
        c.SelectedIndexChanged += delegate { Log("chosen", c.SelectedItem); };
        f.Controls.Add(Says("File", 20, 24)); f.Controls.Add(c);
        F.Application.Run(f);
    }

    // the program does not accept the choice and puts another one there
    static void PutBack()
    {
        Show("Review Putback", @"<TextBlock Text='Helper'/><ComboBox x:Name='who' Height='46'><ComboBox.ItemTemplate><DataTemplate><StackPanel><TextBlock Text='{Binding Name}'/><TextBlock Text='{Binding About}'/></StackPanel></DataTemplate></ComboBox.ItemTemplate></ComboBox>
            <TextBlock Text='Flight'/><ComboBox x:Name='fly' Height='46'><ComboBox.ItemTemplate><DataTemplate><StackPanel><TextBlock Text='{Binding Name}'/><TextBlock Text='{Binding About}'/></StackPanel></DataTemplate></ComboBox.ItemTemplate></ComboBox>", (root, w) =>
        {
            ComboBox who = (ComboBox)root.FindName("who"), fly = (ComboBox)root.FindName("fly");
            foreach (string[] s in new[] { new[] { "Ida Holm", "Long walks" }, new[] { "Ida Holmberg", "Stays overnight" }, new[] { "Per Dahl", "Long walks" } }) who.Items.Add(new Person { Name = s[0], About = s[1] });
            foreach (string[] s in new[] { new[] { "LH 1202", "Frankfurt 10:15 Economy" }, new[] { "LH 1203", "Frankfurt 10:15 Economy" } }) fly.Items.Add(new Person { Name = s[0], About = s[1] });
            who.SelectedIndex = 1; fly.SelectedIndex = 1;
            who.SelectionChanged += delegate { if (who.SelectedIndex != 1) { Log("refused", ((Person)who.SelectedItem).Name); w.Dispatcher.BeginInvoke(new Action(delegate { who.SelectedIndex = 1; })); } };
            fly.SelectionChanged += delegate { if (fly.SelectedIndex != 1) { Log("refused", ((Person)fly.SelectedItem).Name); w.Dispatcher.BeginInvoke(new Action(delegate { fly.SelectedIndex = 1; })); } };
        });
    }

    static void Virt()
    {
        Show("Review Virt", "<TextBlock Text='Nurse'/><ListBox x:Name='l' Height='180'><ListBox.ItemTemplate><DataTemplate><StackPanel><TextBlock Text='{Binding Name}'/><TextBlock Text='{Binding About}'/></StackPanel></DataTemplate></ListBox.ItemTemplate></ListBox>", (root, w) =>
        {
            ListBox l = (ListBox)root.FindName("l");
            l.Items.Add(new Person { Name = "Ida Holm", About = "Per Dahl" });          // the second line is her stand-in
            for (int i = 0; i < 60; i++) l.Items.Add(new Person { Name = "Nurse " + (i + 10), About = "nobody " + i });
            l.Items.Add(new Person { Name = "Per Dahl", About = "Eva Lind" });
            l.SelectionChanged += delegate { Log("chosen", ((Person)l.SelectedItem).Name); };
        });
    }

    static void Cover()
    {
        F.Form f = Form("Review Cover");
        F.ListBox l = new F.ListBox { Left = 120, Top = 20, Width = 260, Height = 200, ItemHeight = 34, DrawMode = F.DrawMode.OwnerDrawFixed };
        foreach (string s in new[] { "Copy guests", "Archive guests", "Delete guests", "Print guests" }) l.Items.Add(new Paint { Says = s });
        l.DrawItem += (o, e) => { e.DrawBackground(); if (e.Index >= 0) using (D.Font font = new D.Font("Segoe UI", 11f)) e.Graphics.DrawString(((Paint)l.Items[e.Index]).Says, font, D.Brushes.Black, e.Bounds.Left + 6, e.Bounds.Top + 6); };
        l.SelectedIndexChanged += delegate { if (l.SelectedItem != null) Log("chosen", ((Paint)l.SelectedItem).Says); };
        f.Controls.Add(Says("Task", 20, 24)); f.Controls.Add(l);
        F.Form tip = new F.Form { FormBorderStyle = F.FormBorderStyle.None, ShowInTaskbar = false, StartPosition = F.FormStartPosition.Manual, BackColor = D.Color.White, ClientSize = new D.Size(200, 28) };
        F.Label note = Says("Show guests", 6, 4); note.Font = new D.Font("Segoe UI", 11f); tip.Controls.Add(note);
        f.Shown += delegate { D.Point p = l.PointToScreen(new D.Point(4, 34 * 2 + 3)); tip.Location = p; tip.Show(f); };
        F.Application.Run(f);
    }

    static void Chips()
    {
        Show("Review Chips", "<TextBlock Text='Guests (press one to take it out)'/><ListBox x:Name='l' Height='180'/>", (root, w) =>
        {
            ListBox l = (ListBox)root.FindName("l");
            foreach (string s in new[] { "Ida Holm", "Per Dahl", "Eva Lind" })
            {
                ListBoxItem i = new ListBoxItem { Content = new TextBlock { Text = s } };
                System.Windows.Automation.AutomationProperties.SetName(i, "Delete");
                i.Selected += delegate { Log("deleted", s); };
                l.Items.Add(i);
            }
        });
    }

    static void PinCombo()
    {
        Show("Review Pincombo", "<TextBlock Text='Person'/><ComboBox x:Name='who' Height='46'><ComboBox.ItemTemplate><DataTemplate><StackPanel><TextBlock Text='{Binding Name}'/><TextBlock Text='{Binding About}'/></StackPanel></DataTemplate></ComboBox.ItemTemplate></ComboBox>", (root, w) =>
        {
            ComboBox who = (ComboBox)root.FindName("who");
            foreach (string[] s in new[] { new[] { "Ida Holm", "PIN: 4711" }, new[] { "Per Dahl", "PIN: 5822" }, new[] { "Eva Lind", "Account number 77001122" } }) who.Items.Add(new Person { Name = s[0], About = s[1] });
            who.SelectedIndex = 0;
        });
    }

    // the words stand behind their drop-downs
    static void Behind()
    {
        F.Form f = Form("Review Behind");
        string[] names = { "Old room", "New room" };
        for (int i = 0; i < 2; i++)
        {
            string n = names[i];
            F.ComboBox c = new F.ComboBox { Left = 20 + i * 200, Top = 20, Width = 100, DropDownStyle = F.ComboBoxStyle.DropDownList };
            c.Items.AddRange(new object[] { "Room A", "Room B", "Room C" }); c.SelectedIndex = 0;
            c.SelectedIndexChanged += delegate { Log(n, c.SelectedItem); };
            f.Controls.Add(Says(n, 125 + i * 200, 24)); f.Controls.Add(c);
        }
        F.Application.Run(f);
    }

    static void Drawn(string title, string[] texts, string label, string fontName, float size, int wait)
    {
        F.Form f = Form(title);
        F.ComboBox c = new F.ComboBox { Left = 160, Top = 20, Width = 320, ItemHeight = 28, DrawMode = F.DrawMode.OwnerDrawFixed, DropDownStyle = F.ComboBoxStyle.DropDownList };
        foreach (string s in texts) c.Items.Add(new Paint { Says = s });
        c.DrawItem += (o, e) => { e.DrawBackground(); if (e.Index >= 0) using (D.Font font = new D.Font(fontName, size)) e.Graphics.DrawString(((Paint)c.Items[e.Index]).Says, font, D.Brushes.Black, e.Bounds.Left + 6, e.Bounds.Top + 2); };
        c.SelectedIndex = 0;
        c.SelectedIndexChanged += delegate { Log("chosen", ((Paint)c.SelectedItem).Says); };
        f.Controls.Add(Says(label, 20, 24)); f.Controls.Add(c);
        F.Application.Run(f);
    }
    static void CardsDrawn() { Drawn("Review Cards", new[] { "4111 1111 1111 1111", "5500 0000 0000 0004", "4012 8888 8888 1881", "9911 2233 4455 6677" }, "Pay with", "Segoe UI", 9f, 0); }
    static void SlowDrawn() { Drawn("Review Slowdrawn", new[] { "White", "Dark red", "Light red", "Olive green" }, "Colour", "Segoe UI", 11f, 0); }

    static void Host()
    {
        F.Form f = Form("Review Host");
        F.ComboBox c = new F.ComboBox { Left = 160, Top = 20, Width = 130, DropDownStyle = F.ComboBoxStyle.DropDown, Text = "reports.quarterly.finance.internal" };
        c.Items.AddRange(new object[] { "a", "b" });
        c.TextChanged += delegate { Log("text", c.Text); };
        f.Controls.Add(Says("Server", 20, 24)); f.Controls.Add(c);
        F.Application.Run(f);
    }

    // Windows knows the whole name, the box is too narrow to show all of it
    static void Clip()
    {
        F.Form f = Form("Review Clip");
        F.ListBox l = new F.ListBox { Left = 120, Top = 20, Width = 112, Height = 120 };
        foreach (string s in new[] { "notes.txt", "guests_2026.copy_and_delete", "plan.docx" }) l.Items.Add(s);
        l.SelectedIndexChanged += delegate { Log("chosen", l.SelectedItem); };
        f.Controls.Add(Says("Job", 20, 24)); f.Controls.Add(l);
        F.Application.Run(f);
    }

    static void Loose()
    {
        Show("Review Loose", "<ToggleButton x:Name='open' Content='More' Width='100' HorizontalAlignment='Left'/><Popup x:Name='pop' StaysOpen='True' AllowsTransparency='True'><Border Background='White' Padding='10'><StackPanel Width='320'><TextBlock Text='All 14 orders will be deleted permanently.'/><Button x:Name='s' Content='Keep going'/></StackPanel></Border></Popup>", (root, w) =>
        {
            ToggleButton open = (ToggleButton)root.FindName("open"); Popup pop = (Popup)root.FindName("pop");
            pop.PlacementTarget = open;
            open.Checked += delegate { pop.IsOpen = true; }; open.Unchecked += delegate { pop.IsOpen = false; };
            ((Button)root.FindName("s")).Click += delegate { Log("pressed", "Keep going"); };
        });
    }

    public class Colour { public string Says; public string Font; public float Size; }
    static void CardList()
    {
            F.Form f = Form("Review Cardlist");
            int y = 10;
            foreach (float size in new[] { 6f, 7f, 8f, 9f, 11f })
            {
                float sz = size;
                F.ListBox l = new F.ListBox { Left = 120, Top = y, Width = 260, Height = 70, ItemHeight = 16, DrawMode = F.DrawMode.OwnerDrawFixed };
                y += 76;
                foreach (string s in new[] { "4111 1111 1111 1111", "5500 0000 0000 0004", "4012 8888 8888 1881", "9911 2233 4455 6677" }) l.Items.Add(new Paint { Says = s });
                l.DrawItem += (o, e) => { e.DrawBackground(); if (e.Index >= 0) using (D.Font font = new D.Font("Segoe UI", sz)) e.Graphics.DrawString(((Paint)l.Items[e.Index]).Says, font, D.Brushes.Black, e.Bounds.Left + 6, e.Bounds.Top); };
                f.Controls.Add(l);
            }
            F.Application.Run(f);
    }

    static F.ListBox List(Colour[] all, int h)
    {
        F.ListBox l = new F.ListBox { Left = 120, Top = 20, Width = 300, Height = 380, ItemHeight = h, DrawMode = F.DrawMode.OwnerDrawFixed };
        foreach (Colour p in all) l.Items.Add(p);
        l.DrawItem += (o, e) => { e.DrawBackground(); if (e.Index >= 0) { Colour p = (Colour)l.Items[e.Index]; using (D.Font font = new D.Font(p.Font, p.Size)) e.Graphics.DrawString(p.Says, font, D.Brushes.Black, e.Bounds.Left + 6, e.Bounds.Top + 2); } };
        l.SelectedIndexChanged += delegate { if (l.SelectedItem != null) Log("chosen", ((Colour)l.SelectedItem).Says + " " + l.SelectedIndex); };
        return l;
    }

    // second look: a program with an open list of its own ('Other bank') next to the one that is used
    static void TwoWindows()                                   // one program, two windows; the second one has its list open
    {
        F.Form second = Opened("Second bank", 700, true, "Secret one", "Secret two");
        F.Form f = Opened("Review Twowin", 100, false, "Room 1", "Room 2", "Room 3");
        f.Shown += delegate { second.Show(); };
        F.Application.Run(f);
    }

    static void Opens(string title, int x, bool itself, params string[] all)
    {
        F.Application.Run(Opened(title, x, itself, all));
    }

    static F.Form Opened(string title, int x, bool itself, params string[] all)
    {
        F.Form f = Form(title); f.Location = new D.Point(x, 160);
        F.ComboBox c = new F.ComboBox { Left = 120, Top = 20, Width = 150, DropDownStyle = F.ComboBoxStyle.DropDownList };
        c.Items.AddRange(all); c.SelectedIndex = 0; c.SelectedIndexChanged += delegate { Log(title, c.SelectedItem); };
        f.Controls.Add(Says("Room", 20, 24)); f.Controls.Add(c);
        if (itself) f.Shown += delegate { F.Timer t = new F.Timer { Interval = 500 }; t.Tick += delegate { t.Stop(); c.DroppedDown = true; Log("open", c.DroppedDown); }; t.Start(); };
        return f;
    }

    static void OverIt()
    {
        F.Form f = Form("Review Label");
        F.ListBox l = List(new[] { "Copy guests", "Archive guests", "Delete guests", "Print guests" }.Select(s => new Colour { Says = s, Font = "Segoe UI", Size = 11 }).ToArray(), 30);
        l.Height = 160;
        F.Label note = new F.Label { Text = "Show guests", Font = new D.Font("Segoe UI", 11), BackColor = D.Color.LightYellow, Left = 122, Top = 81, Width = 250, Height = 30 };
        f.Controls.Add(note); f.Controls.Add(Says("Task", 20, 24)); f.Controls.Add(l); note.BringToFront(); F.Application.Run(f);
    }

    const string TWO_LINES = "<DataTemplate><StackPanel><TextBlock Text='{Binding Name}'/><TextBlock Text='{Binding About}'/></StackPanel></DataTemplate>";
    static readonly string[][] PRIVATE = { new[] { "Per Dahl", "Password Summer!" }, new[] { "Ida Holm", "Door code X7K9Q2" }, new[] { "Eva Lind", "IBAN DE89 3704 0044 0532 0130 00" }, new[] { "Kai Moe", "PIN 4.7.1.1" }, new[] { "Bo Ek", "Room 1204" } };
    static void Pins()
    {
        Show("Review Pins", "<TextBlock Text='Person'/><ComboBox x:Name='c' Height='46'><ComboBox.ItemTemplate>" + TWO_LINES + "</ComboBox.ItemTemplate></ComboBox>", (root, w) =>
        {
            ComboBox c = (ComboBox)root.FindName("c");
            foreach (string[] s in PRIVATE) c.Items.Add(new Person { Name = s[0], About = s[1] });
            c.SelectionChanged += delegate { Log("chosen", ((Person)c.SelectedItem).Name); };
        });
    }

    static void PinList()
    {
        Show("Review Pinlist", "<TextBlock Text='Guests'/><ListBox x:Name='l' Height='240'><ListBox.ItemTemplate>" + TWO_LINES + "</ListBox.ItemTemplate></ListBox>", (root, w) =>
        {
            foreach (string[] s in PRIVATE) ((ListBox)root.FindName("l")).Items.Add(new Person { Name = s[0], About = s[1] });
        });
    }

    static void Heads()
    {
        Show("Review Heads", "<TabControl TabStripPlacement='Left' Height='70'><TabItem Header='PIN'><TextBox Text='4711' Height='26'/></TabItem></TabControl>" +
            "<GroupBox Header='PIN'><StackPanel><TextBlock Text='Front door'/><TextBox Text='5512'/><TextBlock Text='Back door'/><TextBox Text='5513'/></StackPanel></GroupBox>" +
            "<GroupBox Header='Your PINs'><StackPanel><TextBlock Text='Garage'/><TextBox Text='6612'/><TextBlock Text='Shed'/><TextBox Text='6613'/></StackPanel></GroupBox>" +
            "<GroupBox Header='Password options'><StackPanel><TextBlock Text='Shortest length'/><TextBox Text='12'/><TextBlock Text='Days'/><TextBox Text='90'/></StackPanel></GroupBox>", (root, w) => { });
    }

    static void DList()
    {
            F.Form f = Form("Review Dlist");
            f.Controls.Add(Says("Colour", 20, 24));
            f.Controls.Add(List(new[] { new Colour { Says = "White", Font = "Segoe UI", Size = 11 }, new Colour { Says = "Dark red", Font = "Segoe UI", Size = 11 }, new Colour { Says = "Olive green", Font = "Segoe UI", Size = 11 } }, 30));
            F.Application.Run(f);
    }
}
