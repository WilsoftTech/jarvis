// Facts and narrow effects for one approved task. Policy lives in Python, never here.
// No keyboard hooks, SendInput, clipboard, pixel reads or files. Text is never logged.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Automation;
using System.Windows.Forms;

public static class JarvisHands {
    [StructLayout(LayoutKind.Sequential)] public struct Rect { public int Left, Top, Right, Bottom; }
    delegate bool EnumProc(IntPtr h, IntPtr p);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc f, IntPtr p);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr h, EnumProc f, IntPtr p);
    [DllImport("user32.dll")] static extern bool IsWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsZoomed(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsChild(IntPtr parent, IntPtr child);
    [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr h, uint cmd);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out Rect r);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr h, int index);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] static extern IntPtr SendMessageTimeoutW(IntPtr h, uint m, IntPtr w, IntPtr l, uint flags, uint ms, out IntPtr result);
    [DllImport("user32.dll")] static extern bool PostMessageW(IntPtr h, uint m, IntPtr w, IntPtr l);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern IntPtr SetProcessDpiAwarenessContext(IntPtr value);
    [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(uint access, bool inherit, uint pid);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode)] static extern bool QueryFullProcessImageNameW(IntPtr h, uint flags, StringBuilder name, ref uint size);
    [DllImport("kernel32.dll")] static extern bool GetProcessTimes(IntPtr h, out long created, out long exited, out long kernel, out long user);
    [DllImport("kernel32.dll")] static extern bool ProcessIdToSessionId(uint pid, out uint session);
    [DllImport("advapi32.dll")] static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);
    [DllImport("advapi32.dll")] static extern bool GetTokenInformation(IntPtr token, int cls, out int value, int size, out int returned);

    const uint QueryLimited = 0x1000, TokenQuery = 0x8;
    const int MaxElements = 256;

    // Image path, creation time and whether the process runs elevated or out of reach.
    public static Dictionary<string, object> Process(uint pid) {
        var info = new Dictionary<string, object> { {"pid", (long)pid}, {"image", ""}, {"started", ""}, {"limited", true} };
        uint session, mine;
        if (!ProcessIdToSessionId(pid, out session) ||
            !ProcessIdToSessionId((uint)System.Diagnostics.Process.GetCurrentProcess().Id, out mine) || session != mine)
            return info;
        IntPtr handle = OpenProcess(QueryLimited, false, pid);
        if (handle == IntPtr.Zero) return info;
        try {
            var name = new StringBuilder(1024);
            uint size = (uint)name.Capacity;
            long created, exited, kernel, user;
            if (!QueryFullProcessImageNameW(handle, 0, name, ref size) ||
                !GetProcessTimes(handle, out created, out exited, out kernel, out user)) return info;
            info["image"] = name.ToString();
            info["started"] = created.ToString();
            IntPtr token;
            int elevated = 1, returned;
            if (OpenProcessToken(handle, TokenQuery, out token)) {
                // TokenElevation = 20
                if (!GetTokenInformation(token, 20, out elevated, 4, out returned)) elevated = 1;
                CloseHandle(token);
            }
            info["limited"] = elevated != 0;
        } finally { CloseHandle(handle); }
        return info;
    }

    static string Text(IntPtr h, bool cls) {
        var s = new StringBuilder(256);
        if (cls) GetClassName(h, s, s.Capacity); else GetWindowText(h, s, s.Capacity);
        return s.ToString();
    }

    // Top-level visible, unowned windows. A UWP frame reports the process of its content.
    public static List<Dictionary<string, object>> Windows() {
        var found = new List<Dictionary<string, object>>();
        EnumWindows((h, p) => {
            if (found.Count >= 512 || !IsWindowVisible(h) || GetWindow(h, 4) != IntPtr.Zero) return true;
            uint pid;
            GetWindowThreadProcessId(h, out pid);
            Rect r;
            GetWindowRect(h, out r);
            var item = new Dictionary<string, object> {
                {"hwnd", h.ToInt64()}, {"class", Text(h, true)}, {"title", Text(h, false)},
                {"iconic", IsIconic(h)}, {"zoomed", IsZoomed(h)}, {"enabled", IsWindowEnabled(h)},
                {"bounds", new long[] { r.Left, r.Top, r.Right, r.Bottom }}, {"process", Process(pid)},
                {"content", null}
            };
            if ((string)item["class"] == "ApplicationFrameWindow") {
                EnumChildWindows(h, (c, q) => {
                    uint cpid;
                    GetWindowThreadProcessId(c, out cpid);
                    if (cpid != pid && Text(c, true) == "Windows.UI.Core.CoreWindow") {
                        item["content"] = Process(cpid);
                        return false;
                    }
                    return true;
                }, IntPtr.Zero);
            }
            found.Add(item);
            return true;
        }, IntPtr.Zero);
        return found;
    }

    static string Runtime(AutomationElement e) {
        return string.Join(".", Array.ConvertAll(e.GetRuntimeId(), x => x.ToString()));
    }

    static string Clip(string s, int n) {
        if (s == null) return "";
        var b = new StringBuilder();
        foreach (char c in s) { if (b.Length >= n) break; b.Append(char.IsControl(c) ? ' ' : c); }
        return b.ToString();
    }

    // Actionable elements of one window, from the window's processes only.
    public static List<Dictionary<string, object>> Elements(long hwnd, long pid, long content) {
        var list = new List<Dictionary<string, object>>();
        IntPtr top = new IntPtr(hwnd);
        if (!IsWindow(top)) throw new InvalidOperationException("gone");
        Rect frame;
        GetWindowRect(top, out frame);
        var root = AutomationElement.FromHandle(top);
        var walker = TreeWalker.ControlViewWalker;
        var queue = new Queue<AutomationElement>();
        queue.Enqueue(root);
        int seen = 0;
        while (queue.Count > 0 && seen < 2048 && list.Count < MaxElements) {
            var child = walker.GetFirstChild(queue.Dequeue());
            while (child != null && seen < 2048 && list.Count < MaxElements) {
                seen++;
                var c = child.Current;
                if (c.ProcessId == pid || c.ProcessId == content) {
                    queue.Enqueue(child);
                    var box = c.BoundingRectangle;
                    var native = new IntPtr(c.NativeWindowHandle);
                    var item = new Dictionary<string, object> {
                        {"name", Clip(c.Name, 120)}, {"role", c.ControlType.ProgrammaticName.Replace("ControlType.", "")},
                        {"id", Clip(c.AutomationId, 80)}, {"runtime", Runtime(child)},
                        {"enabled", c.IsEnabled}, {"offscreen", c.IsOffscreen}, {"password", c.IsPassword},
                        {"bounds", box.IsEmpty ? null : new long[] {
                            (long)box.Left - frame.Left, (long)box.Top - frame.Top,
                            (long)box.Right - frame.Left, (long)box.Bottom - frame.Top }},
                        {"invoke", (bool)child.GetCurrentPropertyValue(AutomationElement.IsInvokePatternAvailableProperty)},
                        {"toggle", (bool)child.GetCurrentPropertyValue(AutomationElement.IsTogglePatternAvailableProperty)},
                        {"native", 0L}, {"nclass", ""}, {"style", 0L}
                    };
                    if (native != IntPtr.Zero && (native == top || IsChild(top, native))) {
                        item["native"] = native.ToInt64();
                        item["nclass"] = Text(native, true);
                        item["style"] = (long)(uint)GetWindowLong(native, -16);
                    }
                    list.Add(item);
                }
                child = walker.GetNextSibling(child);
            }
        }
        return list;
    }

    static AutomationElement Find(long hwnd, string runtime) {
        var root = AutomationElement.FromHandle(new IntPtr(hwnd));
        foreach (AutomationElement e in root.FindAll(TreeScope.Descendants, Condition.TrueCondition))
            if (Runtime(e) == runtime) return e;
        throw new InvalidOperationException("missing");
    }

    public static string Invoke(long hwnd, string runtime) {
        var e = Find(hwnd, runtime);
        ((InvokePattern)e.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
        return "invoked";
    }

    public static string Toggle(long hwnd, string runtime) {
        var e = Find(hwnd, runtime);
        var p = (TogglePattern)e.GetCurrentPattern(TogglePattern.Pattern);
        var before = p.Current.ToggleState;
        p.Toggle();
        return before.ToString() + ">" + p.Current.ToggleState.ToString();
    }

    public static string Name(long hwnd, string runtime) {
        return Clip(Find(hwnd, runtime).Current.Name, 120);
    }

    // Sends one bounded message to a window of the task. Returns -1 when it timed out or failed.
    public static long Send(long hwnd, uint msg, long w, long l) {
        IntPtr result;
        // SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT
        if (SendMessageTimeoutW(new IntPtr(hwnd), msg, new IntPtr(w), new IntPtr(l), 0x22, 250, out result) == IntPtr.Zero)
            return -1;
        return result.ToInt64();
    }

    public static bool Post(long hwnd, uint msg, long w) {
        return PostMessageW(new IntPtr(hwnd), msg, new IntPtr(w), IntPtr.Zero);
    }

    public static bool Focus(long hwnd) {
        SetForegroundWindow(new IntPtr(hwnd));
        return GetForegroundWindow() == new IntPtr(hwnd);
    }

    public static bool Exists(long hwnd) { return IsWindow(new IntPtr(hwnd)); }

    // A click-through outline around the control under review. It follows the window.
    static Mark current;
    public static void Show(long hwnd, int left, int top, int right, int bottom, string label) {
        Hide();
        current = new Mark(new IntPtr(hwnd), Rectangle.FromLTRB(left, top, right, bottom), Clip(label, 80));
    }
    public static void Hide() {
        if (current != null) { current.Close(); current = null; }
    }

    sealed class Mark {
        readonly Thread thread;
        Outline form;
        readonly ManualResetEventSlim ready = new ManualResetEventSlim();
        public Mark(IntPtr window, Rectangle relative, string label) {
            thread = new Thread(() => {
                form = new Outline(window, relative, label);
                ready.Set();
                Application.Run(form);
            });
            thread.IsBackground = true;
            thread.SetApartmentState(ApartmentState.STA);
            thread.Start();
            ready.Wait(2000);
        }
        public void Close() {
            try { if (form != null) form.BeginInvoke((Action)(() => form.Close())); } catch (InvalidOperationException) { }
            thread.Join(1000);
        }
    }

    sealed class Outline : Form {
        readonly IntPtr window;
        readonly Rectangle relative;
        readonly string label;
        readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
        const int Transparent = 0x20, ToolWindow = 0x80, Layered = 0x80000, NoActivate = 0x08000000;
        public Outline(IntPtr window, Rectangle relative, string label) {
            this.window = window; this.relative = relative; this.label = label;
            FormBorderStyle = FormBorderStyle.None;
            AutoScaleMode = AutoScaleMode.None;
            StartPosition = FormStartPosition.Manual;
            BackColor = TransparencyKey = Color.Magenta;
            ShowInTaskbar = false;
            TopMost = true;
            Text = "JARVIS step under review";
            Follow(false);
            timer.Interval = 100;
            timer.Tick += (s, e) => Follow(true);
            timer.Start();
        }
        protected override bool ShowWithoutActivation { get { return true; } }
        protected override CreateParams CreateParams {
            get { var p = base.CreateParams; p.ExStyle |= Transparent | ToolWindow | Layered | NoActivate; return p; }
        }
        void Follow(bool running) {
            Rect r;
            bool shown = IsWindow(window) && !IsIconic(window) && GetWindowRect(window, out r);
            if (!shown) { if (running && Visible) Hide(); return; }
            GetWindowRect(window, out r);
            var box = new Rectangle(r.Left + relative.Left - 6, r.Top + relative.Top - 6,
                relative.Width + 12, relative.Height + 40);
            if (Bounds != box) { Bounds = box; Invalidate(); }
            if (running && !Visible) Show();
        }
        protected override void OnPaint(PaintEventArgs e) {
            var cyan = Color.FromArgb(91, 231, 255);
            using (var pen = new Pen(cyan, 3))
            using (var ink = new SolidBrush(Color.FromArgb(9, 24, 44)))
            using (var font = new Font("Segoe UI", 10, FontStyle.Bold, GraphicsUnit.Pixel)) {
                e.Graphics.DrawRectangle(pen, 2, 2, Width - 5, relative.Height + 7);
                var text = "JARVIS · " + label;
                var size = e.Graphics.MeasureString(text, font);
                e.Graphics.FillRectangle(ink, 2, relative.Height + 12, Math.Min(Width - 4, size.Width + 10), 20);
                e.Graphics.DrawString(text, font, new SolidBrush(cyan), 6, relative.Height + 15);
            }
        }
        protected override void OnFormClosed(FormClosedEventArgs e) { timer.Dispose(); base.OnFormClosed(e); }
    }
}
