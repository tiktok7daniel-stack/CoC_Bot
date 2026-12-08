// Crownlab launcher: shows the loading screen at once, starts the packaged app with its own Python (no console window)
// and closes the loading screen when the app says its first page is drawn.
// Built by scripts/build_ultimate_package.py with the .NET Framework compiler (csc.exe, part of Windows).
//
// Folder layout it expects (next to this .exe):
//   app\src\main.py            the app (git archive of one commit)
//   runtime\python\pythonw.exe  its own Python with every package
//   external\<name>\            packaged copies of the engines/models the app uses (optional, each one)
// Each external folder that exists is given to the app through its CLASH_FARMER_* variable; a missing one leaves
// the app's default location. The web face is the default (CF_UI=ultimate); "--qt" opens the Qt face.
//
// Loading screen: the app writes each real start stage to the file named in CF_STARTUP_STATUS (src/startup_status.py):
// {"stage": ...} while starting, {"ready": true} when the first page is drawn, {"error": ..., "log": ...} on failure.
// No timer invents progress: the text is the stage the app reached. If the app ends before "ready", the screen shows
// why and where the log is, instead of loading forever.
using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Text.RegularExpressions;
using System.Windows.Forms;

static class Launcher
{
    const string Name = "Crownlab";

    // variable -> folder inside external\ (relative)
    static readonly string[,] External = {
        { "CLASH_FARMER_CLASH_AI", @"clash-ai" },
        { "CLASH_FARMER_FIRSTLIGHT", @"FirstLight-CR-Next" },
        { "CLASH_FARMER_EVERLIGHT_RUNTIME", @"FirstLight-CR-Next\runtime\everlight-yes-delay" },
        { "CLASH_FARMER_FIRSTLIGHT_ENGLISH", @"FirstLight-CR-Next\ui\visual-english" },
        { "CLASH_FARMER_FIRSTLIGHT_UI", @"ClashMaster-main" },
        { "CLASH_FARMER_ROYALEFISH", @"RoyaleFish" },
        { "CLASH_FARMER_CRFORGE", @"voonhous_crforge" },
        { "CLASH_FARMER_CRFORGE_PACKAGE", @"voonhous_crforge\python" },
        { "CLASH_FARMER_CRFORGE_PYTHON", @"crforge-venv\Scripts\python.exe" },
        { "CLASH_FARMER_CRFORGE_SITE", @"crforge-venv\Lib\site-packages" },
        { "CLASH_FARMER_CRFORGE_CACHE", @"crforge-cache" },
        { "CLASH_FARMER_SCRCPY", @"scrcpy\scrcpy-win64-v4.1" },
        { "CLASH_FARMER_FIRSTLIGHT_RELEASE", @"FirstLight_CR-main\FirstLight_CR-main" },
        { "CLASH_FARMER_FIRSTLIGHT_PYTHON", @"FirstLight_CR-main\.venv\Scripts\python.exe" },
    };

    [STAThread]
    static int Main(string[] args)
    {
        try { SetProcessDpiAwarenessContext(new IntPtr(-4)); }
        catch (EntryPointNotFoundException) { }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string app = Path.Combine(root, "app");
        string python = Path.Combine(root, @"runtime\python\pythonw.exe");
        string main = Path.Combine(app, @"src\main.py");
        foreach (string need in new[] { python, main })
            if (!File.Exists(need))
                return Fail("A file of " + Name + " is missing:\n\n" + need +
                            "\n\nThe folder is incomplete. Copy the whole folder again or rebuild the package.");

        string data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".CoC_Bot");
        string log = Path.Combine(data, "ultimate-start.log");      // errors of pythonw (no console) go here
        string status = Path.Combine(data, "crownlab-start-" + Process.GetCurrentProcess().Id + ".json");
        bool dark = SavedThemeIsDark(Path.Combine(data, "app_settings.json"));
        string version = ReadVersion(Path.Combine(app, @"src\version.py"));

        var info = new ProcessStartInfo(python, "\"" + main + "\" --gui")
        {
            WorkingDirectory = app,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        var env = info.EnvironmentVariables;
        foreach (string k in new[] { "QT_QPA_PLATFORM", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "PYTHONHOME", "PYTHONPATH" })
            env.Remove(k);                                  // a developer's settings must not reach the app
        env["CF_UI"] = "ultimate";
        env["CF_START_MAXIMIZED"] = "1";
        try
        {
            Directory.CreateDirectory(data);
            File.AppendAllText(log, "\r\n== " + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " start " + root + "\r\n");
            env["CF_START_LOG"] = log;
            if (File.Exists(status)) File.Delete(status);
            env["CF_STARTUP_STATUS"] = status;
        }
        catch (Exception) { }                               // no log is not a reason to stop
        if (Array.IndexOf(args, "--qt") >= 0) env["CF_WEB"] = "0";
        for (int i = 0; i < External.GetLength(0); i++)
        {
            string path = Path.Combine(root, "external", External[i, 1]);
            if (File.Exists(path) || Directory.Exists(path)) env[External[i, 0]] = path;
        }

        using (var splash = new Splash(dark, version, Path.Combine(app, @"src\qt_ui\assets\crownlab.png")))
        {
            splash.Shown += (s, e) =>
            {
                try { splash.Follow(Process.Start(info), status, log); }
                catch (Exception ex) { splash.ShowError(Name + " could not start:\n" + ex.Message, log); }
            };
            Application.Run(splash);
            try { if (File.Exists(status)) File.Delete(status); } catch (Exception) { }
            return splash.Failed ? 1 : 0;
        }
    }

    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern bool SetProcessDpiAwarenessContext(IntPtr context);

    static bool SavedThemeIsDark(string settings)
    {
        try { return Regex.IsMatch(File.ReadAllText(settings), "\"ultimate_theme\"\\s*:\\s*\"dark\""); }
        catch (Exception) { return false; }
    }

    static string ReadVersion(string file)
    {
        try
        {
            var m = Regex.Match(File.ReadAllText(file), "VERSION\\s*=\\s*\"([^\"]+)\"");
            return m.Success ? m.Groups[1].Value : "";
        }
        catch (Exception) { return ""; }
    }

    static int Fail(string text)
    {
        MessageBox.Show(text, Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
        return 1;
    }

    sealed class Splash : Form
    {
        readonly Color bg, backdrop, fg, muted, accent, track, line;
        readonly Icon logo;
        readonly Bitmap logoImage;
        readonly string version;
        string stage = "Starting application…";
        string error, logPath;
        float angle;
        readonly Timer spin = new Timer { Interval = 16 };
        readonly Timer watch = new Timer { Interval = 120 };
        Process proc;
        string statusFile, startLog;
        public bool Failed;
        readonly Button close = new Button();

        public Splash(bool dark, string version, string logoPath)
        {
            this.version = version;
            bg = dark ? Color.FromArgb(11, 15, 24) : Color.FromArgb(249, 251, 255);
            backdrop = dark ? Color.FromArgb(25, 37, 61) : Color.FromArgb(226, 237, 250);
            logo = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            Icon = logo;
            try
            {
                using (var source = Image.FromFile(logoPath)) logoImage = new Bitmap(source);
            }
            catch (IOException) { }
            catch (ArgumentException) { }
            catch (OutOfMemoryException) { } // GDI+ uses this for an unreadable image.
            fg = dark ? Color.FromArgb(231, 235, 242) : Color.FromArgb(14, 21, 34);
            muted = dark ? Color.FromArgb(149, 160, 178) : Color.FromArgb(85, 96, 114);
            accent = dark ? Color.FromArgb(120, 221, 255) : Color.FromArgb(21, 86, 175);
            track = dark ? Color.FromArgb(27, 35, 49) : Color.FromArgb(232, 236, 241);
            line = dark ? Color.FromArgb(34, 43, 58) : Color.FromArgb(226, 230, 236);
            Text = Launcher.Name;           // inside a Form, "Name" alone is the control's own (empty) name
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.Manual;
            ShowInTaskbar = true;
            TopMost = true;
            AutoScaleMode = AutoScaleMode.None;
            Bounds = Screen.FromPoint(Cursor.Position).WorkingArea;
            BackColor = bg;
            DoubleBuffered = true;
            close.Text = "Close";
            close.FlatStyle = FlatStyle.Flat;
            close.FlatAppearance.BorderColor = line;
            close.ForeColor = fg;
            close.BackColor = bg;
            close.Size = new Size(96, 32);
            close.Anchor = AnchorStyles.Bottom | AnchorStyles.Right;
            close.Location = new Point(ClientSize.Width - 96 - 24, ClientSize.Height - 32 - 24);
            close.Visible = false;
            close.Click += (s, e) => Close();
            Controls.Add(close);
            spin.Tick += (s, e) => { angle = (angle + 7) % 360; Invalidate(SpinnerBounds); };
            watch.Tick += (s, e) => Poll();
            spin.Start();
        }

        public void Follow(Process p, string status, string log)
        {
            proc = p; statusFile = status; startLog = log;
            watch.Start();
        }

        void Poll()
        {
            string text = null;
            try { if (File.Exists(statusFile)) text = File.ReadAllText(statusFile); }
            catch (IOException) { }                     // being replaced right now: next tick
            if (text != null)
            {
                if (Regex.IsMatch(text, "\"ready\"\\s*:\\s*true")) { watch.Stop(); spin.Stop(); Close(); return; }
                var err = Regex.Match(text, "\"error\"\\s*:\\s*\"((?:[^\"\\\\]|\\\\.)*)\"");
                if (err.Success)
                {
                    var lg = Regex.Match(text, "\"log\"\\s*:\\s*\"((?:[^\"\\\\]|\\\\.)*)\"");
                    ShowError(Unescape(err.Groups[1].Value), lg.Success ? Unescape(lg.Groups[1].Value) : startLog);
                    return;
                }
                var st = Regex.Match(text, "\"stage\"\\s*:\\s*\"((?:[^\"\\\\]|\\\\.)*)\"");
                if (st.Success && Unescape(st.Groups[1].Value) != stage) { stage = Unescape(st.Groups[1].Value); Invalidate(); }
            }
            if (proc != null && proc.HasExited)
                ShowError(Launcher.Name + " closed while starting (code " + proc.ExitCode + ").", startLog);
        }

        static string Unescape(string s)
        {
            try { return Regex.Unescape(s); } catch (ArgumentException) { return s; }
        }

        public void ShowError(string text, string log)
        {
            watch.Stop(); spin.Stop();
            error = text; logPath = log; Failed = true;
            close.Visible = true;
            Invalidate();
        }

        float Scale { get { return Math.Max(1f, Math.Min(2.2f, Math.Min(ClientSize.Width / 900f, ClientSize.Height / 600f))); } }
        int MidY { get { return ClientSize.Height / 2; } }
        Rectangle SpinnerBounds
        {
            get
            {
                return new Rectangle(ClientSize.Width / 2 - (int)(24 * Scale),
                    MidY + (int)(44 * Scale), (int)(48 * Scale), (int)(48 * Scale));
            }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.ClearTypeGridFit;
            var size = ClientSize;
            if (size.Width <= 0 || size.Height <= 0) return;
            float s = Scale;
            using (var fill = new LinearGradientBrush(ClientRectangle, bg, backdrop, 65f))
                g.FillRectangle(fill, ClientRectangle);
            using (var center = new StringFormat { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center })
            using (var title = new Font("Segoe UI Semibold", 39 * s, FontStyle.Regular, GraphicsUnit.Pixel))
            using (var body = new Font("Segoe UI", 16 * s, FontStyle.Regular, GraphicsUnit.Pixel))
            using (var small = new Font("Segoe UI", 13 * s, FontStyle.Regular, GraphicsUnit.Pixel))
            using (var primary = new SolidBrush(fg))
            using (var secondary = new SolidBrush(muted))
            {
                int mark = (int)(100 * s);
                if (logoImage != null)
                    g.DrawImage(logoImage, (size.Width - mark) / 2, MidY - (int)(142 * s), mark, mark);
                g.DrawString(Launcher.Name, title, primary, new RectangleF(0, MidY - 38 * s, size.Width, 62 * s), center);

                if (error == null)
                {
                    var r = Rectangle.Inflate(SpinnerBounds, -(int)(8 * s), -(int)(8 * s));
                    using (var t = new Pen(track, 3 * s)) g.DrawEllipse(t, r);
                    using (var p = new Pen(accent, 3 * s) { StartCap = LineCap.Round, EndCap = LineCap.Round })
                        g.DrawArc(p, r, angle, 100);
                    g.DrawString(stage, body, primary, new RectangleF(0, MidY + 105 * s, size.Width, 36 * s), center);
                }
                else
                {
                    using (var red = new SolidBrush(Color.FromArgb(188, 50, 45)))
                        g.DrawString(error, body, red, new RectangleF(28, MidY + 30 * s, size.Width - 56, 76 * s), center);
                    if (!string.IsNullOrEmpty(logPath))
                        g.DrawString(logPath, small, secondary, new RectangleF(28, MidY + 110 * s, size.Width - 56, 40 * s), center);
                }
                g.DrawString(version, small, secondary, new RectangleF(0, size.Height - 58 * s, size.Width, 24 * s), center);
            }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                spin.Dispose();
                watch.Dispose();
                if (logoImage != null) logoImage.Dispose();
                if (logo != null) logo.Dispose();
            }
            base.Dispose(disposing);
        }

    }
}
