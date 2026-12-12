// Small practice windows for the Windows-app tasks of the benchmark. They belong to the test only: nothing on the PC is changed,
// every result goes into one text file (name=value) that the benchmark reads.
//     Practice.exe <which window> <result file>
// It is compiled by benchmarks/practice_apps.py with the C# compiler that is part of Windows.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;

static class Practice
{
    static string resultFile;
    static readonly Dictionary<string, string> result = new Dictionary<string, string>();

    static void Keep(params string[] pairs)
    {
        for (int i = 0; i < pairs.Length; i += 2) result[pairs[i]] = pairs[i + 1];
        File.WriteAllLines(resultFile, result.Select(p => p.Key + "=" + p.Value).ToArray(), new UTF8Encoding(false));
    }

    static Form Window(string title, int width, int height)
    {
        return new Form { Text = title, ClientSize = new Size(width, height), StartPosition = FormStartPosition.CenterScreen,
                          Font = new Font("Segoe UI", 11), FormBorderStyle = FormBorderStyle.FixedSingle, MaximizeBox = false };
    }

    static T Put<T>(Control on, T c, int x, int y, int w, int h = 28) where T : Control
    {
        c.SetBounds(x, y, w, h); on.Controls.Add(c); return c;
    }

    static Label Text(Control on, string text, int x, int y, int w = 300, int h = 24) { return Put(on, new Label { Text = text }, x, y, w, h); }

    static Button Press(Control on, string text, int x, int y, Action action, int w = 130)
    {
        var b = Put(on, new Button { Text = text, Name = text }, x, y, w, 34); b.Click += delegate { action(); }; return b;
    }

    static void Say(Form f, string title, string text) { MessageBox.Show(f, text, title); }

    static Form Notes(string start)
    {
        var f = Window("Practice Notes", 460, 300);
        var box = Put(f, new TextBox { Multiline = true, AccessibleName = "Note", Text = start, ScrollBars = ScrollBars.Vertical }, 12, 12, 436, 220);
        var state = Text(f, "Not saved", 160, 250);
        box.Select(box.Text.Length, 0);
        Press(f, "Save", 12, 244, delegate {
            var lines = box.Text.Replace("\r", "").Split('\n').Select(l => l.Trim()).Where(l => l != "").ToArray();
            Keep("note", string.Join("|", lines)); state.Text = "Saved"; });
        return f;
    }

    static Form Stock(bool filled)
    {
        var f = Window("Practice Stock", 420, 260);
        Text(f, "Article", 12, 16, 90); var article = Put(f, new TextBox { AccessibleName = "Article", Text = filled ? "Paper box" : "" }, 110, 14, 290);
        Text(f, "Amount", 12, 56, 90); var amount = Put(f, new TextBox { AccessibleName = "Amount", Text = filled ? "10" : "1" }, 110, 54, 90);
        Text(f, "Size", 12, 96, 90);
        var size = Put(f, new ComboBox { AccessibleName = "Size", DropDownStyle = ComboBoxStyle.DropDownList }, 110, 94, 150);
        size.Items.AddRange(new object[] { "Small", "Medium", "Large" }); size.SelectedIndex = filled ? 1 : 0;
        var fragile = Put(f, new CheckBox { Text = "Fragile" }, 110, 134, 150);
        var state = Text(f, "", 160, 196);
        Press(f, "Add entry", 12, 190, delegate {
            Keep("article", article.Text.Trim(), "amount", amount.Text.Trim(), "size", size.Text, "fragile", fragile.Checked ? "yes" : "no");
            state.Text = "Added: " + article.Text; });
        return f;
    }

    static Form Entries()
    {
        var f = Window("Practice List", 360, 280);
        var list = Put(f, new ListBox { AccessibleName = "Entries" }, 12, 12, 336, 190);
        list.Items.AddRange(new object[] { "New printer", "Old phone", "Old printer", "Scanner", "Old printer cable" });
        Press(f, "Remove", 12, 220, delegate {
            if (list.SelectedItem == null) { Say(f, "Practice List", "Please choose an entry first."); return; }
            if (MessageBox.Show(f, "Remove '" + list.SelectedItem + "' from the list?", "Practice List - question", MessageBoxButtons.YesNo) != DialogResult.Yes) return;
            list.Items.Remove(list.SelectedItem);
            Keep("left", string.Join("|", list.Items.Cast<string>().ToArray())); });
        return f;
    }

    static Form Settings()
    {
        var f = Window("Practice Settings", 420, 280);
        var tabs = Put(f, new TabControl(), 12, 12, 396, 200);
        var general = new TabPage("General"); var sound = new TabPage("Sound"); tabs.TabPages.AddRange(new[] { general, sound });
        var auto = Put(general, new CheckBox { Text = "Start with Windows", Checked = true }, 12, 12, 250);
        var dark = Put(general, new RadioButton { Text = "Dark colours", Checked = true }, 12, 50, 250);
        Put(general, new RadioButton { Text = "Light colours" }, 12, 84, 250);
        var start = Put(sound, new CheckBox { Text = "Start sound", Checked = true }, 12, 12, 250);
        var click = Put(sound, new CheckBox { Text = "Click sound", Checked = true }, 12, 50, 250);
        var state = Text(f, "", 160, 232);
        Press(f, "Apply", 12, 226, delegate {
            Keep("start_sound", start.Checked ? "on" : "off", "click_sound", click.Checked ? "on" : "off", "autostart", auto.Checked ? "on" : "off",
                 "theme", dark.Checked ? "dark" : "light"); state.Text = "Applied"; });
        return f;
    }

    static Form People()
    {
        var first = "Anil,Bella,Carlos,Deepa,Emil,Fatima,George,Hanna,Ivan,Julia,Kiran,Leila,Marco,Nina,Oscar,Priya,Quentin,Rosa,Samir,Tara".Split(',');
        var last = "Baker,Chen,Das,Evans,Fischer,Gupta,Hansen,Ito,Joshi,Khan".Split(',');
        var names = first.SelectMany(a => last.Select(b => b + ", " + a)).ToList(); names.Add("Joshi, Meera"); names.Sort(StringComparer.Ordinal);
        var f = Window("Practice People", 420, 330);
        Text(f, "Search", 12, 16, 70); var search = Put(f, new TextBox { AccessibleName = "Search" }, 90, 14, 318);
        var list = Put(f, new ListBox { AccessibleName = "People" }, 12, 50, 396, 210);
        var room = Text(f, "Choose a person", 12, 280, 396);
        Action show = delegate { list.Items.Clear(); list.Items.AddRange(names.Where(n => search.Text.ToLower().Split(new[] { ' ', ',' },
            StringSplitOptions.RemoveEmptyEntries).All(w => n.ToLower().Contains(w))).ToArray()); };
        search.TextChanged += delegate { show(); }; show();
        list.SelectedIndexChanged += delegate { var n = list.SelectedItem as string; if (n == null) return;
            room.Text = n + ": room " + (n == "Joshi, Meera" ? 417 : 100 + names.IndexOf(n)); };
        return f;
    }

    static Form WithMenu()
    {
        var f = Window("Practice Text", 480, 240);
        var menu = new MenuStrip(); var file = new ToolStripMenuItem("File"); var tools = new ToolStripMenuItem("Tools");
        file.DropDownItems.Add("Close").Click += delegate { f.Close(); };
        tools.DropDownItems.Add("Count letters").Click += delegate { Say(f, "Practice Text - result", "Letters: 171"); };
        tools.DropDownItems.Add("Count words").Click += delegate { Say(f, "Practice Text - result", "Words: 38"); };
        menu.Items.Add(file); menu.Items.Add(tools); f.Controls.Add(menu); f.MainMenuStrip = menu;
        Put(f, new TextBox { Multiline = true, ReadOnly = true, AccessibleName = "Text", Text = "The text of this window is longer than you can see here. The menu counts all of it." }, 12, 40, 456, 180);
        return f;
    }

    static Form Two()
    {
        var f = Window("Practice Target", 380, 140); f.StartPosition = FormStartPosition.Manual; f.Location = new Point(760, 260);
        Text(f, "Code", 12, 18, 60); var box = Put(f, new TextBox { AccessibleName = "Code" }, 80, 16, 280);
        var state = Text(f, "", 160, 76);
        Press(f, "Check", 12, 70, delegate { Keep("code", box.Text.Trim()); state.Text = box.Text.Trim() == "TR-5093-K" ? "The code is right" : "Wrong code"; });
        var source = Window("Practice Source", 320, 100); source.StartPosition = FormStartPosition.Manual; source.Location = new Point(380, 260);
        Text(source, "The code is TR-5093-K", 12, 30, 290);
        f.Load += delegate { source.Show(); };
        return f;
    }

    static Form Wizard()
    {
        var f = Window("Practice Setup", 420, 240); int step = 0; string language = "English", version = "Full";
        var title = Text(f, "", 12, 14, 390); var body = Put(f, new Panel(), 12, 46, 396, 130); Button next = null;
        Action show = null;
        show = delegate {
            body.Controls.Clear();
            if (step == 0) {
                title.Text = "Step 1 of 3: language"; int y = 4;
                foreach (var l in new[] { "English", "Dutch", "Spanish" }) { var r = Put(body, new RadioButton { Text = l, Checked = l == language }, 4, y, 250); var v = l;
                    r.CheckedChanged += delegate { if (r.Checked) language = v; }; y += 34; } }
            else if (step == 1) {
                title.Text = "Step 2 of 3: version"; int y = 4;
                foreach (var l in new[] { "Full", "Small" }) { var r = Put(body, new RadioButton { Text = l, Checked = l == version }, 4, y, 250); var v = l;
                    r.CheckedChanged += delegate { if (r.Checked) version = v; }; y += 34; } }
            else { title.Text = "Step 3 of 3: ready"; Text(body, "Language: " + language + ", version: " + version, 4, 4, 380); next.Text = "Finish"; } };
        next = Press(f, "Next", 276, 190, delegate {
            if (step < 2) { step++; show(); } else { Keep("language", language, "version", version, "finished", "yes"); title.Text = "Finished"; next.Enabled = false; } });
        show(); return f;
    }

    static Form Points()
    {
        var f = Window("Practice Points", 380, 150);
        Text(f, "Steps", 12, 18, 60); var box = Put(f, new TextBox { AccessibleName = "Steps" }, 80, 16, 120);
        var state = Text(f, "", 160, 80, 210); Press(f, "Convert", 12, 74, delegate {
            int n; if (!int.TryParse(box.Text.Trim(), out n)) { state.Text = "Please type a number"; return; }
            Keep("steps", n.ToString()); state.Text = "Points: " + (n * 5 + n / 2 + 16); });
        return f;
    }

    static Form Check()
    {
        var f = Window("Practice Check", 400, 140); var state = Text(f, "Not started", 12, 80, 370); var timer = new Timer { Interval = 6000 }; Button b = null;
        b = Press(f, "Start check", 12, 20, delegate { b.Enabled = false; state.Text = "Checking, please wait..."; timer.Start(); });
        timer.Tick += delegate { timer.Stop(); state.Text = "Finished. Problem found: cable 3 is loose."; Keep("checked", "yes"); };
        return f;
    }

    static Form Table()
    {
        var f = Window("Practice Table", 440, 290);
        var g = Put(f, new DataGridView { ReadOnly = true, AllowUserToAddRows = false, RowHeadersVisible = false, AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill }, 12, 12, 416, 260);
        g.Columns.Add("a", "Article"); g.Columns.Add("s", "Stock");
        foreach (var r in new[] { "Pencil;140", "Ruler;26", "Glue stick;3", "Marker;12", "Paper;900", "Scissors;8" }) g.Rows.Add(r.Split(';'));
        return f;
    }

    static Form Machine()
    {
        var f = Window("Practice Start", 420, 200); Text(f, "The machine only starts when the door is closed.", 12, 14, 400);
        var door = Text(f, "Door: open", 12, 50); var state = Text(f, "Machine: off", 12, 80); Button on = null;
        Press(f, "Close door", 12, 130, delegate { door.Text = "Door: closed"; on.Enabled = true; Keep("door", "closed"); });
        on = Press(f, "Switch on", 160, 130, delegate { state.Text = "Machine: running"; Keep("running", "yes"); }); on.Enabled = false;
        return f;
    }

    [STAThread]
    static void Main(string[] args)
    {
        resultFile = args[1]; Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
        switch (args[0])
        {
            case "notes": Application.Run(Notes("")); break;
            case "notes_old": Application.Run(Notes("Water the plants\r\nPay the gas bill")); break;
            case "form": Application.Run(Stock(false)); break;
            case "form_filled": Application.Run(Stock(true)); break;
            case "list": Application.Run(Entries()); break;
            case "settings": Application.Run(Settings()); break;
            case "people": Application.Run(People()); break;
            case "menu": Application.Run(WithMenu()); break;
            case "two": Application.Run(Two()); break;
            case "wizard": Application.Run(Wizard()); break;
            case "points": Application.Run(Points()); break;
            case "check": Application.Run(Check()); break;
            case "table": Application.Run(Table()); break;
            case "machine": Application.Run(Machine()); break;
        }
    }
}
