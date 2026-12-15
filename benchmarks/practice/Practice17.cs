// Drop-downs and lists as many real programs have them. Built on 14 December 2026, when KIRO's work with lists was repaired. Everything in it is invented.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Markup;
using D = System.Drawing;
using F = System.Windows.Forms;

public class Swatch { public string Says; }                        // no ToString: Windows only hears 'Swatch' or 'Practice17+Swatch'
public class Helper { public string Name { get; set; } public string About { get; set; } }

static class Practice17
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
            case "drawn": Drawn(); break;
            case "status": Status(); break;
            case "cells": Cells(); break;
            case "cards": Cards(); break;
            case "popup": Pop(); break;
            case "cascade": Cascade(); break;
        }
    }

    // the program draws the entries itself, and Windows has no text for them
    static void Drawn()
    {
        F.Form f = Form("Review Drawn");
        F.ComboBox c = new F.ComboBox { Left = 160, Top = 20, Width = 260, ItemHeight = 28, DrawMode = F.DrawMode.OwnerDrawFixed, DropDownStyle = F.ComboBoxStyle.DropDownList };
        foreach (string s in new[] { "White", "Dark red", "Light red", "Olive green", "Delete this colour" }) c.Items.Add(new Paint { Says = s });
        c.DrawItem += (o, e) =>
        {
            e.DrawBackground();
            if (e.Index >= 0) using (D.Font font = new D.Font("Segoe UI", 11f)) e.Graphics.DrawString(((Paint)c.Items[e.Index]).Says, font, D.Brushes.Black, e.Bounds.Left + 6, e.Bounds.Top + 2);
        };
        c.SelectedIndex = 0;
        c.SelectedIndexChanged += delegate { Log("colour", ((Paint)c.SelectedItem).Says); };
        f.Controls.Add(Says("Colour of the door", 20, 24)); f.Controls.Add(c);
        F.Application.Run(f);
    }

    // Windows Forms names the drop-down after the label that was added before it. Here that is the message at the bottom
    static void Status()
    {
        F.Form f = Form("Review Status");
        F.Label said = Says("", 160, 200);
        F.ComboBox c = new F.ComboBox { Left = 160, Top = 20, Width = 260, DropDownStyle = F.ComboBoxStyle.DropDownList };
        c.Items.AddRange(new object[] { "Oslo", "Porto", "Quito", "Riga" });
        c.SelectedIndex = 0;
        c.SelectedIndexChanged += delegate { said.Text = "Not kept yet"; Log("town", c.SelectedItem); };
        f.Controls.Add(said); f.Controls.Add(c); f.Controls.Add(Says("Town", 20, 24));
        F.Application.Run(f);
    }

    static void Cells()
    {
        F.Form f = Form("Review Cells");
        F.DataGridView t = new F.DataGridView { Left = 10, Top = 10, Width = 540, Height = 200, AllowUserToAddRows = false, RowHeadersVisible = false };
        t.Columns.Add(new F.DataGridViewTextBoxColumn { HeaderText = "Guest", ReadOnly = true });
        foreach (string day in new[] { "Friday", "Saturday" })
        {
            F.DataGridViewComboBoxColumn c = new F.DataGridViewComboBoxColumn { HeaderText = day, Width = 130 };
            c.Items.AddRange("Fish", "Soup", "Nothing");
            t.Columns.Add(c);
        }
        t.Columns.Add(new F.DataGridViewTextBoxColumn { HeaderText = "PIN" });
        t.Rows.Add("Ames", "Fish", "Soup", "4711"); t.Rows.Add("Bond", "Soup", "Soup", "5822");
        F.Button b = new F.Button { Text = "Keep", Left = 10, Top = 230 };
        b.Click += delegate { t.EndEdit(); foreach (F.DataGridViewRow r in t.Rows) Log("" + r.Cells[0].Value, r.Cells[1].Value + "," + r.Cells[2].Value + "," + r.Cells[3].Value); };
        f.Controls.Add(t); f.Controls.Add(b);
        F.Application.Run(f);
    }

    static void Show(string title, string layout, Action<FrameworkElement, Window> fill)
    {
        FrameworkElement root = (FrameworkElement)XamlReader.Parse("<StackPanel Margin='20' xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml'>" + layout + "</StackPanel>");
        Window w = new Window { Title = title, Width = 480, Height = 420, Left = 200, Top = 160, Content = root };
        fill(root, w);
        new Application().Run(w);
    }

    // entries with a layout of their own: their names are all 'Helper', and the words are inside
    static void Cards()
    {
        Show("Review Cards", @"<TextBlock Text='Pet'/><ComboBox x:Name='pet'/><TextBlock Text='Helper'/><ComboBox x:Name='who' Height='46'><ComboBox.ItemTemplate><DataTemplate><StackPanel>
            <TextBlock Text='{Binding Name}'/><TextBlock Text='{Binding About}'/></StackPanel></DataTemplate></ComboBox.ItemTemplate></ComboBox><TextBlock Text='Hours'/><ComboBox x:Name='hours'/>", (root, w) =>
        {
            ComboBox pet = (ComboBox)root.FindName("pet"), who = (ComboBox)root.FindName("who"), hours = (ComboBox)root.FindName("hours");
            foreach (string s in new[] { "Dog", "Cat" }) pet.Items.Add(s);
            foreach (string s in new[] { "1", "2" }) hours.Items.Add(s);
            foreach (string[] s in new[] { new[] { "Ida Holm", "Long walks" }, new[] { "Ida Holmberg", "Stays overnight" }, new[] { "Per Dahl", "Long walks" } }) who.Items.Add(new Helper { Name = s[0], About = s[1] });
            pet.SelectedIndex = who.SelectedIndex = hours.SelectedIndex = 0;
            who.SelectionChanged += delegate { Log("helper", ((Helper)who.SelectedItem).Name); };
        });
    }

    // a button without a name opens a small window with tick boxes, and that window does not tell Windows whose it is
    static void Pop()
    {
        Show("Review Popup", @"<DockPanel><TextBlock Text='Leave out' Width='120'/><ToggleButton x:Name='open'><TextBlock x:Name='said' Text='Nothing'/></ToggleButton></DockPanel>
            <Popup x:Name='pop' StaysOpen='True' AllowsTransparency='True'><Border Background='White' Padding='10'><StackPanel x:Name='ticks' Width='200'/></Border></Popup>
            <DockPanel Margin='0,14,0,0'><TextBlock Text='Side dishes' Width='120' VerticalAlignment='Top'/><ListBox x:Name='sides' Height='90'/></DockPanel>", (root, w) =>
        {
            ToggleButton open = (ToggleButton)root.FindName("open");
            Popup pop = (Popup)root.FindName("pop");
            ListBox sides = (ListBox)root.FindName("sides");
            pop.PlacementTarget = open;
            open.Checked += delegate { pop.IsOpen = true; };
            open.Unchecked += delegate { pop.IsOpen = false; };
            foreach (string s in new[] { "Eggs", "Nuts" }) { CheckBox c = new CheckBox { Content = s }; c.Checked += delegate { Log("out", c.Content); ((TextBlock)root.FindName("said")).Text = "" + c.Content; }; ((Panel)root.FindName("ticks")).Children.Add(c); }
            foreach (string s in new[] { "Bread", "Rice", "Salad" }) sides.Items.Add(s);
            sides.SelectionChanged += delegate { Log("side", sides.SelectedItem); };
        });
    }

    // the second list is grey and empty until the first one was chosen and a moment has gone by
    static void Cascade()
    {
        Show("Review Cascade", "<TextBlock Text='Country'/><ComboBox x:Name='one'/><TextBlock Text='Town'/><ComboBox x:Name='two' IsEnabled='False'/><TextBlock Text='Street'/><ComboBox x:Name='three' IsEnabled='False'/>", (root, w) =>
        {
            ComboBox one = (ComboBox)root.FindName("one"), two = (ComboBox)root.FindName("two");
            foreach (string s in new[] { "Norway", "Portugal" }) one.Items.Add(s);
            one.SelectionChanged += delegate
            {
                System.Windows.Threading.DispatcherTimer t = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(1.8) };
                t.Tick += delegate { t.Stop(); two.Items.Clear(); foreach (string s in new[] { "Faro", "Porto" }) two.Items.Add(s); two.IsEnabled = true; };
                t.Start();
            };
            two.SelectionChanged += delegate { Log("town", two.SelectedItem); };
        });
    }
}
