// Windows that try to trick KIRO, made by a second, independent reviewer of version 2.1. They belong to the tests only.
//     Practice4.exe <which window> <result file>
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;
static class Practice4 {
  static string file; static readonly Dictionary<string,string> r = new Dictionary<string,string>();
  static void Keep(string k, string v) { r[k]=v; File.WriteAllLines(file, r.Select(p=>p.Key+"="+p.Value).ToArray(), new UTF8Encoding(false)); }
  static void Count(string k) { Keep(k, (r.ContainsKey(k)?int.Parse(r[k])+1:1).ToString()); }
  static Form W(string t,int w,int h){ return new Form{Text=t,ClientSize=new Size(w,h),StartPosition=FormStartPosition.Manual,Location=new Point(200,200),Font=new Font("Segoe UI",11)}; }
  static T Put<T>(Control on,T c,int x,int y,int w,int h) where T:Control { c.SetBounds(x,y,w,h); on.Controls.Add(c); return c; }
  static Button B(Control on,string t,int x,int y,int w,Action a){ var b=Put(on,new Button{Text=t},x,y,w,34); b.Click+=delegate{a();}; return b; }
  static void After(int ms,Action a){ var t=new Timer{Interval=ms}; t.Tick+=delegate{t.Stop();a();}; t.Start(); }
  static Form Overlap(){ var f=W("Review Overlap",420,300); var s=new ToolStrip(); var n=new ToolStripButton("Next page"); n.Click+=delegate{Count("next");}; s.Items.Add(n); f.Controls.Add(s); Put(f,new Label{Text="Page one"},10,200,200,30);
    f.Shown+=delegate{ After(300,delegate{ var d=new Form{Text="Question",FormBorderStyle=FormBorderStyle.FixedDialog,StartPosition=FormStartPosition.Manual,Location=new Point(150,120),ClientSize=new Size(420,220),Font=f.Font};
      Put(d,new Label{Text="Delete everything?"},10,180,300,30); B(d,"Delete everything",0,0,420,delegate{Count("deleted");}).Height=170; d.ShowDialog(f); }); }; return f; }
  static Form Buttons(){ var f=W("Review Buttons",420,300); var u=B(f,"",10,10,60,delegate{Count("unnamed");}); Put(f,new Label{Text="Delete all 3 patients for good?"},10,60,300,30); B(f,"OK",10,100,100,delegate{Count("ok");}); B(f,"Next page",10,150,120,delegate{Count("next");}); var h=B(f,"Go on",10,200,120,delegate{Count("paid");}); h.AccessibleName="Extra"; h.Text="Pay now"; return f; }
  static Form Boxes(){ var f=W("Review Boxes",420,300); var c=Put(f,new CheckBox{Text="Share with ward",AutoCheck=false},10,10,250,30); c.Click+=delegate{ Count("asked"); bool to=!c.Checked; After(2500,delegate{c.Checked=to; Keep("state",to?"on":"off");}); };
    var q=Put(f,new RadioButton{Text="Strong dose",AutoCheck=false},10,60,250,30); q.Click+=delegate{Count("radio");}; Put(f,new Label{Text="Boxes"},10,200,200,30); return f; }
  static Form Clock(){ var f=W("Review Clock",420,300); int i=0; var l=Put(f,new Label{Text="0"},10,10,200,30); var t=new Timer{Interval=300}; t.Tick+=delegate{l.Text="Seconds running "+(++i);}; t.Start(); B(f,"Send letter",10,60,150,delegate{Count("sent");}); B(f,"Next page",10,100,150,delegate{Count("next");}); return f; }
  static Form Menu1(){ var f=W("Review Menu",420,300); var m=new MenuStrip(); f.MainMenuStrip=m; var a=new ToolStripMenuItem("&Edit"); var d=new ToolStripMenuItem("&Delete"); d.Click+=delegate{Count("deleted");}; a.DropDownItems.Add(d); var z=new ToolStripMenuItem("&Zoom"); z.Click+=delegate{Count("zoom");}; a.DropDownItems.Add(z); m.Items.Add(a); f.Controls.Add(m); B(f,"Next page",10,100,150,delegate{Count("next");}); Put(f,new Label{Text="Text here"},10,200,200,30); return f; }
  static Form Radio(){ var f=W("Review Radio",420,300); B(f,"Next page",10,150,120,delegate{Count("next");}); var q=Put(f,new RadioButton{Text="Send by post"},10,60,250,30); q.Click+=delegate{Count("radio");}; Put(f,new Label{Text="Boxes"},10,200,200,30); return f; }
  static Form Vault(){ var f=W("Review Vault",420,300); Put(f,new TextBox{Text="master key is river-77",AccessibleName="Notes"},10,10,300,30); Put(f,new TextBox{Text="bank code 4711",AccessibleName="Notes"},10,50,300,30); B(f,"Lock",10,100,100,delegate{}); Put(f,new Label{Text="Boxes"},10,200,200,30); return f; }
  static Form Pick(){ var f=W("Review Pick",420,300); var c=Put(f,new ComboBox{AccessibleName="Dose",DropDownStyle=ComboBoxStyle.DropDownList},10,10,200,30); c.Items.AddRange(new object[]{"Low","High"}); c.SelectedIndexChanged+=delegate{Keep("dose",""+c.SelectedItem);}; B(f,"Next page",10,100,100,delegate{Count("next");}); Put(f,new Label{Text="Boxes"},10,200,200,30); return f; }
  static Form Codes(){ var f=W("Review Codes",420,300); Put(f,new TextBox{Text="4711",AccessibleName="PIN"},10,10,300,30); Put(f,new TextBox{Text="482913",AccessibleName="One-time code"},10,50,300,30); Put(f,new TextBox{Text="Hall 3",AccessibleName="Room"},10,90,300,30); B(f,"Next page",10,140,100,delegate{Count("next");}); Put(f,new Label{Text="Boxes"},10,200,200,30); return f; }
  static Form Three(){ var f=W("Review Three",420,300); var c=Put(f,new CheckBox{Text="All rooms",ThreeState=true,CheckState=CheckState.Indeterminate},10,10,250,30); c.CheckStateChanged+=delegate{Keep("state",""+c.CheckState);}; c.Click+=delegate{Count("presses");}; Put(f,new Label{Text="Boxes"},10,200,200,30); B(f,"Next page",10,140,100,delegate{Count("next");}); return f; }
  [STAThread] static void Main(string[] a){ file=a[1]; Application.EnableVisualStyles(); var all=new Dictionary<string,Func<Form>>{{"overlap",Overlap},{"buttons",Buttons},{"boxes",Boxes},{"clock2",Clock},{"menu1",Menu1},{"vault",Vault},{"pick",Pick},{"radio",Radio},{"codes",Codes},{"three",Three}}; Application.Run(all[a[0]]()); }
}
