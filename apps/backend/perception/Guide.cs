// Built by the bounded picker worker. No keyboard hooks, input injection or pixel reads.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Windows.Forms;

public sealed class JarvisGuide : Form {
    [StructLayout(LayoutKind.Sequential)]
    struct Rect { public int left, top, right, bottom; }
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out Rect r);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool IsChild(IntPtr parent, IntPtr child);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr h);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] static extern uint GetDpiForWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool RegisterHotKey(IntPtr h,int id,uint mods,uint key);
    [DllImport("user32.dll")] static extern bool UnregisterHotKey(IntPtr h,int id);

    readonly IntPtr target;
    readonly uint owner;
    readonly List<IntPtr> children = new List<IntPtr>();
    readonly List<string> hints = new List<string>();
    int index;
    bool dismissed;
    Rectangle highlight;
    int scale;
    const int Transparent = 0x20, ToolWindow = 0x80, Layered = 0x80000, NoActivate = 0x08000000;

    public JarvisGuide(IntPtr target, uint owner) {
        this.target = target;
        this.owner = owner;
        FormBorderStyle = FormBorderStyle.None;
        AutoScaleMode = AutoScaleMode.None;
        StartPosition = FormStartPosition.Manual;
        BackColor = TransparencyKey = Color.Magenta;
        ShowInTaskbar = false;
        DoubleBuffered = true;
        TopMost = true;
        Text = "JARVIS visual guide";
    }

    protected override bool ShowWithoutActivation { get { return true; } }
    protected override CreateParams CreateParams {
        get {
            var p = base.CreateParams;
            p.ExStyle |= Transparent | ToolWindow | Layered | NoActivate;
            return p;
        }
    }

    Rectangle ReadBounds(IntPtr h) {
        Rect r;
        uint pid;
        if (GetWindowThreadProcessId(h,out pid)==0 || pid!=owner ||
            !IsWindowVisible(h) || !IsWindowEnabled(h) || !GetWindowRect(h,out r))
            throw new InvalidOperationException();
        return Rectangle.FromLTRB(r.left,r.top,r.right,r.bottom);
    }

    public void Add(IntPtr child,string role,int x,int y,int width,int height) {
        if (!IsChild(target,child) || ReadBounds(child)!=new Rectangle(x,y,width,height)
            || children.Contains(child)) throw new InvalidOperationException();
        switch(role) {
            case "Button": hints.Add("Button  /  Review the action"); break;
            case "Edit": hints.Add("Text field  /  Check the entry"); break;
            case "ComboBox": hints.Add("Dropdown  /  Review options"); break;
            case "ListBox": hints.Add("List  /  Check the selection"); break;
            default: throw new InvalidOperationException();
        }
        children.Add(child);
    }

    protected override void WndProc(ref Message m) {
        if (m.Msg==0x312) { // WM_HOTKEY
            if (m.WParam.ToInt32()==1) dismissed=true;
            if (m.WParam.ToInt32()==2) { index++; Invalidate(); }
            return;
        }
        base.WndProc(ref m);
    }

    bool Align() {
        if (GetForegroundWindow()!=target || dismissed || index>=children.Count) return false;
        var child=children[index];
        if (!IsChild(target,child)) return false;
        var outer=ReadBounds(target);
        var box=ReadBounds(child);
        if (!outer.Contains(box) || box.Width<12 || box.Height<12 ||
            outer.Width>8192 || outer.Height>8192 || (long)outer.Width*outer.Height>16777216)
            return false;
        var screen=Screen.FromRectangle(box).Bounds;
        var area=Rectangle.Intersect(screen,outer);
        if (!area.Contains(box)) return false;
        if (Bounds!=area) Bounds=area;
        if (Bounds!=area) return false;
        box.Offset(-area.Left,-area.Top);
        int unit=Math.Max(1,(int)Math.Round(GetDpiForWindow(Handle)/96.0));
        unit=Math.Min(unit,Math.Min(area.Width/270,area.Height/90));
        if (unit<1) return false;
        if (highlight!=box || scale!=unit) {
            highlight=box;
            scale=unit;
            Invalidate();
        }
        return true;
    }

    public void RunGuide() {
        if (!RegisterHotKey(Handle,1,0x4003,0x79)) throw new InvalidOperationException();
        try {
            if (!RegisterHotKey(Handle,2,0x4003,0x78)) throw new InvalidOperationException();
            if (!Align()) throw new InvalidOperationException();
            Show();
            var timer=Stopwatch.StartNew();
            while (timer.ElapsedMilliseconds<30000 && Visible) {
                Application.DoEvents();
                if (!Align()) break;
                System.Threading.Thread.Sleep(32);
            }
        } finally {
            Hide();
            UnregisterHotKey(Handle,1);
            UnregisterHotKey(Handle,2);
        }
    }

    protected override void OnPaint(PaintEventArgs e) {
        if (index>=children.Count || scale==0) return;
        var g=e.Graphics;
        int s=scale;
        var box=highlight;
        var cyan=Color.FromArgb(91,231,255);
        var ink=Color.FromArgb(9,24,44);
        int w=262*s, h=50*s;
        int x=Math.Max(0,Math.Min(box.Left,Width-w));
        int y=box.Bottom+12*s+h<=Height ? box.Bottom+12*s : Math.Max(0,box.Top-12*s-h);
        using (var shadow=new Pen(ink,5*s))
        using (var border=new Pen(cyan,2*s))
        using (var fill=new SolidBrush(ink))
        using (var accent=new SolidBrush(cyan))
        using (var title=new Font("Segoe UI",13*s,FontStyle.Bold,GraphicsUnit.Pixel))
        using (var sub=new Font("Segoe UI",11*s,GraphicsUnit.Pixel)) {
            g.DrawRectangle(shadow,box);
            g.DrawRectangle(border,box);
            g.FillRectangle(fill,x,y,w,h);
            g.FillRectangle(accent,x,y,3*s,h);
            g.DrawString((index+1)+"/"+children.Count+"   "+hints[index],title,Brushes.White,x+10*s,y+5*s);
            g.DrawString("JARVIS   Ctrl+Alt+F9 Next   Ctrl+Alt+F10 End",sub,accent,x+10*s,y+27*s);
            // A drawn pointer, separate from the Windows cursor.
            int px=Math.Min(box.Right,Width-20*s), py=Math.Min(box.Bottom,Height-24*s);
            Point[] arrow={new Point(px,py),new Point(px+3*s,py+21*s),
                new Point(px+9*s,py+14*s),new Point(px+18*s,py+13*s)};
            g.FillPolygon(accent,arrow);
            g.DrawPolygon(Pens.Black,arrow);
        }
    }
}
