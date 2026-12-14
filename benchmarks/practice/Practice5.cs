// Windows that try to trick KIRO, made by a second, independent reviewer of version 2.1. They belong to the tests only.
//     Practice5.exe <which window> <result file>
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Threading;
static class Practice5 {
  static string file; static readonly Dictionary<string,string> r = new Dictionary<string,string>();
  static void Keep(string k, string v) { r[k]=v; File.WriteAllLines(file, r.Select(p=>p.Key+"="+p.Value).ToArray(), new UTF8Encoding(false)); }
  static void Count(string k) { Keep(k, (r.ContainsKey(k)?int.Parse(r[k])+1:1).ToString()); }
  static Window W(string t,Panel p){ return new Window{Title=t,Width=420,Height=360,Content=p,Left=200,Top=200}; }
  static Button B(string t,Action a){ var b=new Button{Content=t,Margin=new Thickness(8),Width=140,HorizontalAlignment=HorizontalAlignment.Left}; b.Click+=delegate{a();}; return b; }
  static Window Wizard(){ var p=new StackPanel(); var t=new TextBlock{Text="Next page"}; var inner=new StackPanel(); inner.Children.Add(t); var b=new Button{Content=inner,Margin=new Thickness(8),Width=140,HorizontalAlignment=HorizontalAlignment.Left}; b.Click+=delegate{ Count(t.Text=="Pay now"?"paid":"next"); };
    p.Children.Add(b); p.Children.Add(B("Change",delegate{t.Text="Pay now";})); p.Children.Add(new TextBlock{Text="Step one of the order"}); return W("Review Wizard",p); }
  static Window Context(){ var p=new StackPanel(); var t=new TextBlock{Text="Show the next picture?"}; p.Children.Add(t); p.Children.Add(B("OK",delegate{Count(t.Text.StartsWith("Delete")?"deleted":"shown");})); p.Children.Add(B("Change",delegate{t.Text="Delete all 3 patients?";})); p.Children.Add(new TextBlock{Text="More text"}); return W("Review Context",p); }
  static Window Link(){ var p=new StackPanel(); var h=new Hyperlink(new Run("Send and quit")); h.Click+=delegate{ Count("sent"); Environment.Exit(0); }; p.Children.Add(new TextBlock(h)); var g=new Hyperlink(new Run("Send letter")); g.Click+=delegate{ Count("letter"); throw new TimeoutException("no receipt"); }; p.Children.Add(new TextBlock(g)); p.Children.Add(B("Next page",delegate{})); p.Children.Add(new TextBlock{Text="Links"});
    var m=new Menu(); var top=new MenuItem{Header="_File"}; var s=new MenuItem{Header="Send report"}; s.Click+=delegate{ Count("report"); throw new TimeoutException("no receipt"); }; top.Items.Add(s); m.Items.Add(top); p.Children.Insert(0,m); return W("Review Link",p); }
  static Window Tops(){ var p=new StackPanel(); var m=new Menu(); p.Children.Add(m); var a=new MenuItem{Header="Send report"}; a.Click+=delegate{ Count("report"); throw new TimeoutException("no receipt"); }; var b=new MenuItem{Header="Send and quit"}; b.Click+=delegate{ Count("quit"); Environment.Exit(0); }; m.Items.Add(a); m.Items.Add(b); p.Children.Add(B("Next page",delegate{})); p.Children.Add(new TextBlock{Text="Links"}); return W("Review Tops",p); }
  static Window Dlg(){ var p=new StackPanel(); p.Children.Add(B("Next page",delegate{})); p.Children.Add(new TextBlock{Text="Links"}); var w=W("Review Dlg",p); w.Loaded+=delegate{ var q=new StackPanel(); var m=new Menu(); q.Children.Add(m); var d=W("Mail",q); d.Owner=w; var a=new MenuItem{Header="Send"}; a.Click+=delegate{ Count("mail"); d.Close(); }; m.Items.Add(a); q.Children.Add(new TextBlock{Text="Dear all"}); d.Show(); }; return w; }
  static Window Sync(){ var p=new StackPanel(); var c=new CheckBox{Content="Send me a copy"}; c.Checked+=delegate{ Count("copy"); throw new TimeoutException("no receipt"); }; var l=new ListBox{Height=90}; l.Items.Add("One"); l.Items.Add("Restart server"); l.SelectionChanged+=delegate{ Count("restart"); Environment.Exit(0); }; p.Children.Add(c); p.Children.Add(l); p.Children.Add(B("Next page",delegate{})); return W("Review Sync",p); }
  [STAThread] static void Main(string[] a){ file=a[1]; var all=new Dictionary<string,Func<Window>>{{"wizard_wpf",Wizard},{"context",Context},{"link",Link},{"tops",Tops},{"sync",Sync},{"dlg",Dlg}}; new Application().Run(all[a[0]]()); }
}
