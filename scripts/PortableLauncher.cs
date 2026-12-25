using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Forms;

[assembly: AssemblyTitle("Reda")]
[assembly: AssemblyProduct("Reda")]
// Version attributes are generated from the desktop manifest by build-portable.py.

class PortableLauncher {
    [STAThread] static int Main() {
        try {
            string home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Reda");
            var launcher = Assembly.GetExecutingAssembly();
            using (Stream payload = launcher.GetManifestResourceStream("payload.zip")) {
                string version;
                using (var hash = SHA256.Create()) version = BitConverter.ToString(hash.ComputeHash(payload)).Replace("-", "");
                string cache = Path.Combine(home, "runtime"), dest = Path.Combine(cache, version);
                Directory.CreateDirectory(cache);
                if (!Directory.Exists(dest)) {
                    string staging = Path.Combine(cache, Guid.NewGuid().ToString("N"));
                    Directory.CreateDirectory(staging);
                    try {
                        payload.Position = 0;
                        using (var zip = new ZipArchive(payload, ZipArchiveMode.Read, true)) zip.ExtractToDirectory(staging);
                        try { Directory.Move(staging, dest); } catch (IOException) { if (!Directory.Exists(dest)) throw; }
                    } finally { if (Directory.Exists(staging)) Directory.Delete(staging, true); }
                }
                var start = new ProcessStartInfo(Path.Combine(dest, "reda-shell.exe"));
                start.UseShellExecute = false;
                start.WorkingDirectory = dest;
                // Different launcher builds can share the same extracted payload.
                start.EnvironmentVariables["REDA_LAUNCHER_VERSION"] = launcher.GetCustomAttribute<AssemblyInformationalVersionAttribute>().InformationalVersion;
                start.EnvironmentVariables["REDA_LAUNCHER_EXE"] = launcher.Location;
                start.EnvironmentVariables["REDA_ENGINE_ROOT"] = dest;
                start.EnvironmentVariables["REDA_PYTHON"] = Path.Combine(dest, "runtime", "python.exe");
                if (String.IsNullOrEmpty(start.EnvironmentVariables["REDA_PROJECTS"])) start.EnvironmentVariables["REDA_PROJECTS"] = Path.Combine(home, "projects");
                using (Process app = Process.Start(start)) { app.WaitForExit(); return app.ExitCode; }
            }
        } catch (Exception error) { MessageBox.Show(error.Message, "Reda"); return 1; }
    }
}
