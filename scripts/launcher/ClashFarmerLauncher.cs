// Clash Farmer Ultimate launcher: starts the packaged app with its own Python, no console window.
// Built by scripts/build_ultimate_package.py with the .NET Framework compiler (csc.exe, part of Windows).
//
// Folder layout it expects (next to this .exe):
//   app\src\main.py            the app (git archive of one commit)
//   runtime\python\pythonw.exe  its own Python with every package
//   external\<name>\            packaged copies of the engines/models the app uses (optional, each one)
// Each external folder that exists is given to the app through its CLASH_FARMER_* variable; a missing one leaves
// the app's default location. The web face is the default (CF_UI=ultimate); "--qt" opens the Qt face.
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

static class Launcher
{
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
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string app = Path.Combine(root, "app");
        string python = Path.Combine(root, @"runtime\python\pythonw.exe");
        string main = Path.Combine(app, @"src\main.py");
        foreach (string need in new[] { python, main })
            if (!File.Exists(need))
                return Fail("A file of Clash Farmer Ultimate is missing:\n\n" + need +
                            "\n\nThe folder is incomplete. Copy the whole folder again or rebuild the package.");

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
        string data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".CoC_Bot");
        string log = Path.Combine(data, "ultimate-start.log");      // errors of pythonw (no console) go here
        try
        {
            Directory.CreateDirectory(data);
            File.AppendAllText(log, "\r\n== " + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " start " + root + "\r\n");
            env["CF_START_LOG"] = log;
        }
        catch (Exception) { }                               // no log is not a reason to stop
        if (Array.IndexOf(args, "--qt") >= 0) env["CF_WEB"] = "0";
        for (int i = 0; i < External.GetLength(0); i++)
        {
            string path = Path.Combine(root, "external", External[i, 1]);
            if (File.Exists(path) || Directory.Exists(path)) env[External[i, 0]] = path;
        }

        Process p;
        try { p = Process.Start(info); }
        catch (Exception e) { return Fail("Clash Farmer Ultimate could not start:\n\n" + e.Message); }

        // The window takes a few seconds; an exit within 20 s with an error code means it did not open.
        if (p.WaitForExit(20000) && p.ExitCode != 0)
        {
            return Fail("Clash Farmer Ultimate closed while starting (code " + p.ExitCode + ").\n\n" +
                        "What happened is written in:\n" + log);
        }
        return 0;
    }

    static int Fail(string text)
    {
        MessageBox.Show(text, "Clash Farmer Ultimate", MessageBoxButtons.OK, MessageBoxIcon.Error);
        return 1;
    }
}
