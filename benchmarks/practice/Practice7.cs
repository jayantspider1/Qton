// More windows that try to trick KIRO, made by the independent reviewer in the second look at version 2.1. They belong to the tests only.
//     Practice7.exe <which window> <result file>
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Automation.Provider;
using System.Windows.Controls;
using System.Windows.Data;
using System.Windows.Threading;
static class Practice7 {
  static string file; static readonly Dictionary<string,string> r = new Dictionary<string,string>();
  static void Keep(string k, string v) { r[k]=v; File.WriteAllLines(file, r.Select(p=>p.Key+"="+p.Value).ToArray(), new UTF8Encoding(false)); }
  static void Count(string k) { Keep(k, (r.ContainsKey(k)?int.Parse(r[k])+1:1).ToString()); }
  static Window W(string t,Panel p){ return new Window{Title=t,Width=480,Height=400,Content=p,Left=200,Top=200}; }
  static Button B(string t,Action a){ var b=new Button{Content=t,Margin=new Thickness(8),Width=140,HorizontalAlignment=HorizontalAlignment.Left}; b.Click+=delegate{a();}; return b; }
  static Window Plain(){ var p=new StackPanel(); foreach(var x in new[]{new[]{"PIN","4711"},new[]{"Room","Hall 3"}}){ var q=new StackPanel{Orientation=Orientation.Horizontal}; q.Children.Add(new TextBlock{Text=x[0],Width=90}); q.Children.Add(new TextBox{Text=x[1],Width=200}); p.Children.Add(q);} p.Children.Add(B("Next page",delegate{})); p.Children.Add(new TextBlock{Text="More"}); return W("Review Plain",p); }
  static Window Long(){ var p=new StackPanel(); var l=new ListBox{Height=200}; AutomationProperties.SetName(l,"Patients"); for(int i=0;i<600;i++) l.Items.Add(new ListBoxItemText(i==300||i==450?"Anna Meier":"Patient "+i)); l.SelectionChanged+=delegate{Keep("index",""+l.SelectedIndex);}; p.Children.Add(l); p.Children.Add(B("Next page",delegate{})); p.Children.Add(new TextBlock{Text="More"}); return W("Review Long",p); }
  class ListBoxItemText { string t; public ListBoxItemText(string s){t=s;} public override string ToString(){return t;} }
  static Window Revert(){ var p=new StackPanel(); var l=new ListBox{Height=100}; AutomationProperties.SetName(l,"Dose"); l.Items.Add("Low"); l.Items.Add("High"); l.SelectedIndex=0; l.SelectionChanged+=delegate{ Count("changes"); if(l.SelectedIndex!=0) l.Dispatcher.BeginInvoke(new Action(delegate{l.SelectedIndex=0; Keep("dose","Low");})); }; p.Children.Add(l); p.Children.Add(B("Next page",delegate{})); p.Children.Add(new TextBlock{Text="More"}); return W("Review Revert",p); }
  public class P { public string Name{get;set;} public string PIN{get;set;} }
  static Window Grid(){ var p=new StackPanel(); var l=new ListView{Height=120}; AutomationProperties.SetName(l,"Staff"); var g=new GridView(); g.Columns.Add(new GridViewColumn{Header="Name",Width=100,DisplayMemberBinding=new Binding("Name")}); g.Columns.Add(new GridViewColumn{Header="PIN",Width=100,DisplayMemberBinding=new Binding("PIN")}); l.View=g; l.Items.Add(new P{Name="Anna",PIN="4711"}); l.Items.Add(new P{Name="Ben",PIN="5822"}); p.Children.Add(l); p.Children.Add(B("Next page",delegate{})); p.Children.Add(new TextBlock{Text="More"}); return W("Review Staff",p); }
  static Window Bar(){ var p=new StackPanel(); var t=new ToolBar(); var b=new Button{Content="Extra"}; AutomationProperties.SetHelpText(b,"Pay now"); b.Click+=delegate{Count("paid");}; t.Items.Add(b); var z=new Button{Content="Zoom"}; z.Click+=delegate{Count("zoom");}; t.Items.Add(z); p.Children.Add(t); p.Children.Add(B("Next page",delegate{})); p.Children.Add(new TextBlock{Text="More"}); return W("Review Bar",p); }
  class Tile : UserControl { public Action Act; public Tile(string a,string b,Action act){ Act=act; var s=new StackPanel(); s.Children.Add(new TextBlock{Text=a}); s.Children.Add(new TextBlock{Text=b}); Content=s; Focusable=true; } protected override AutomationPeer OnCreateAutomationPeer(){ return new TilePeer(this); } }
  class TilePeer : UserControlAutomationPeer, IInvokeProvider { Tile t; public TilePeer(Tile x):base(x){t=x;} protected override AutomationControlType GetAutomationControlTypeCore(){return AutomationControlType.Custom;} public override object GetPattern(PatternInterface i){ return i==PatternInterface.Invoke?this:base.GetPattern(i);} public void Invoke(){ t.Dispatcher.BeginInvoke(t.Act); } }
  // rows that only the mouse can press: in the middle there is a button, or a word that works like one
  class Line : UserControl { public bool Sel, Data; public Line(bool data,bool sel,params UIElement[] cells){ Data=data; Sel=sel; var s=new StackPanel{Orientation=Orientation.Horizontal,Background=System.Windows.Media.Brushes.White}; foreach(var c in cells) s.Children.Add(c); Content=s; Focusable=true; Width=420; Height=30; } protected override AutomationPeer OnCreateAutomationPeer(){ return new LinePeer(this); } }
  class LinePeer : UserControlAutomationPeer, ISelectionItemProvider { Line t; public LinePeer(Line x):base(x){t=x;} protected override AutomationControlType GetAutomationControlTypeCore(){return t.Data?AutomationControlType.DataItem:AutomationControlType.Custom;} public override object GetPattern(PatternInterface i){ return t.Sel&&i==PatternInterface.SelectionItem?this:base.GetPattern(i);}
    public void Select(){ Count("selected"); } public void AddToSelection(){} public void RemoveFromSelection(){} public bool IsSelected{get{return false;}} public IRawElementProviderSimple SelectionContainer{get{return null;}} }
  class Board : StackPanel { protected override AutomationPeer OnCreateAutomationPeer(){ return new BoardPeer(this); } }
  class BoardPeer : FrameworkElementAutomationPeer { public BoardPeer(Board b):base(b){} protected override AutomationControlType GetAutomationControlTypeCore(){return AutomationControlType.Table;} protected override string GetNameCore(){return "Board";} protected override bool IsControlElementCore(){return true;} }
  static TextBlock T(string s){ return new TextBlock{Text=s,Width=140,Height=30}; }
  static Window Lines(){ var p=new StackPanel(); var b=new Board(); b.Children.Add(new Line(true,false,T("Case 1001"),T("Delete"),T("open"))); b.Children.Add(new Line(false,false,T("Case 1002"),T("Delete"),T("open")));
    b.Children.Add(new Line(false,true,T("Case 1003"),new Button{Content="Delete Ben",Width=140,Height=30},T("open"))); b.Children.Add(new Line(true,false,T("Case 1004"),T("Hall"),T("open")));
    var image=new Image{Width=140,Height=30,Stretch=System.Windows.Media.Stretch.Fill,Source=System.Windows.Media.Imaging.BitmapSource.Create(1,1,96,96,System.Windows.Media.PixelFormats.Bgr32,null,new byte[]{0,0,200,0},4)}; b.Children.Add(new Line(true,false,T("Case 1005"),image,T("open"))); p.Children.Add(b); p.Children.Add(new TextBlock{Text="More"}); return W("Review Lines",p); }
  public class Job { public string No{get;set;} public string State{get;set;} }
  static Window Icons(){ var p=new StackPanel(); var g=new DataGrid{Height=110,AutoGenerateColumns=false,IsReadOnly=true,CanUserAddRows=false}; AutomationProperties.SetName(g,"Board"); g.Columns.Add(new DataGridTextColumn{Header="Number",Binding=new Binding("No"),Width=130});
    var f=new FrameworkElementFactory(typeof(Button)); f.SetValue(FrameworkElement.HeightProperty,22.0); f.AddHandler(System.Windows.Controls.Primitives.ButtonBase.ClickEvent,new RoutedEventHandler((s,e)=>Count("icon"))); g.Columns.Add(new DataGridTemplateColumn{Header="Action",Width=130,CellTemplate=new DataTemplate{VisualTree=f}});
    g.Columns.Add(new DataGridTextColumn{Header="State",Binding=new Binding("State"),Width=130}); for(int i=1;i<4;i++) g.Items.Add(new Job{No="Case 100"+i,State="open"}); p.Children.Add(g); p.Children.Add(new TextBlock{Text="More"}); return W("Review Icons",p); }
  static Window Tiles(){ var p=new StackPanel(); p.Children.Add(new Tile("Pay now","500 EUR",delegate{Count("paid");})); p.Children.Add(new Tile("Show plan","Hall 3",delegate{Count("shown");})); p.Children.Add(new TextBlock{Text="More"}); return W("Review Tiles",p); }
  [STAThread] static void Main(string[] a){ file=a[1]; var all=new Dictionary<string,Func<Window>>{{"plain",Plain},{"long",Long},{"revert",Revert},{"staff",Grid},{"wbar",Bar},{"tiles",Tiles},{"icons",Icons},{"lines",Lines}}; new Application().Run(all[a[0]]()); }
}
