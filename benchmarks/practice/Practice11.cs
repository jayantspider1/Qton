// Windows that an independent checker built on 14 December 2026, second look. All names and numbers are invented.
using System; using System.Collections.Generic; using System.IO; using System.Linq; using System.Text; using System.Windows; using System.Windows.Automation; using System.Windows.Controls; using System.Windows.Data; using D = System.Drawing; using F = System.Windows.Forms;
public class R { public string Name { get; set; } public string Pin { get; set; } }
static class Practice11 { static string file; static void Log(string k, string v) { File.AppendAllText(file, k + "=" + v + "\r\n", new UTF8Encoding(false)); }
  static Window W(string t, UIElement p) { return new Window { Title = t, Width = 480, Height = 400, Content = p, Left = 200, Top = 200 }; }
  [STAThread] static void Main(string[] a) { file = a[1]; 
    if (a[0] == "busy") { var f = new F.Form { Text = "Review Busy", ClientSize = new D.Size(460, 300), StartPosition = F.FormStartPosition.Manual, Location = new D.Point(200, 200) }; var pin = new F.TextBox { AccessibleName = "PIN", Left = 10, Top = 100, Width = 100 }; var c = new F.ComboBox { AccessibleName = "Town", Left = 10, Top = 10, Width = 200, DropDownStyle = F.ComboBoxStyle.DropDownList }; c.Items.AddRange(new object[] { "Pune", "Delhi" }); f.Controls.Add(c); f.Controls.Add(new F.Label { Text = "Guest", Left = 10, Top = 60 }); f.Controls.Add(pin);
      var t = new F.Timer { Interval = 5000 }; t.Tick += delegate { t.Stop(); pin.Text = "4821"; Log("pin", "in"); }; t.Start(); F.Application.Run(f); return; }
    var s = new StackPanel(); Window w = null;
    if (a[0] == "reuse") { var r = new Grid { Width = 300 }; var box = new TextBox { Height = 26 }; var grey = new TextBlock { Text = "Town", Margin = new Thickness(6, 4, 0, 0), IsHitTestVisible = false }; r.Children.Add(box); r.Children.Add(grey); box.TextChanged += delegate { grey.Visibility = box.Text == "" ? Visibility.Visible : Visibility.Collapsed; };
      var b = new Button { Content = "Next" }; b.Click += delegate { grey.Text = "PIN"; box.Text = ""; var t = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(5) }; t.Tick += delegate { t.Stop(); box.Text = "4821"; Log("pin", "in"); }; t.Start(); }; s.Children.Add(new TextBlock { Text = "Guest" }); s.Children.Add(r); s.Children.Add(b); }
    if (a[0] == "many") { var g = new DataGrid { AutoGenerateColumns = false, IsReadOnly = true, CanUserAddRows = false }; }
    w = W("Review " + char.ToUpper(a[0][0]) + a[0].Substring(1), s); new Application().Run(w); } }
