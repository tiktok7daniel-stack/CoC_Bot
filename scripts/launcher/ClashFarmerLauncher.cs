// Crownlab launches its packaged app without opening another window.
// The app hosts the loading screen in its main window.
// Built by scripts/build_ultimate_package.py with the .NET Framework compiler (csc.exe, part of Windows).
//
// Folder layout it expects (next to this .exe):
//   app\src\main.py            the app (git archive of one commit)
//   runtime\python\pythonw.exe  its own Python with every package
//   external\<name>\            packaged copies of the engines/models the app uses (optional, each one)
// Each external folder that exists is given to the app through its CLASH_FARMER_* variable; a missing one leaves
// the app's default location. The web face is the default (CF_UI=ultimate); "--qt" opens the Qt face.
//
// Startup supervision uses the existing CF_STARTUP_STATUS file.
// {"stage": ...} while starting, {"ready": true} when the first page is drawn, {"error": ..., "log": ...} on failure.
// If the app ends before "ready", the launcher shows
// why and where the log is, instead of loading forever.
using System;
using System.Diagnostics;
using System.IO;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using System.Threading;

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

        try
        {
            using (var child = Process.Start(info))
            {
                if (child == null) return Fail(Name + " could not start.");
                while (true)
                {
                    string body = ReadStatus(status);
                    if (Regex.IsMatch(body, "\"ready\"\\s*:\\s*true")) return 0;
                    if (Regex.IsMatch(body, "\"error\"\\s*:") || child.HasExited)
                        return Fail(Name + " could not start. See " + log);
                    if (!env.ContainsKey("CF_STARTUP_STATUS")) return 0;
                    Thread.Sleep(100);
                }
            }
        }
        catch (Exception ex) { return Fail(Name + " could not start. " + ex.Message); }
        finally { try { File.Delete(status); } catch (IOException) { } }
    }

    static string ReadStatus(string path)
    {
        try { return File.ReadAllText(path); }
        catch (IOException) { return ""; }
    }
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern bool SetProcessDpiAwarenessContext(IntPtr context);

    static int Fail(string text)
    {
        MessageBox.Show(text, Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
        return 1;
    }
}
