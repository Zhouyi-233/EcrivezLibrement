// Lightweight native Windows launcher & single-instance toggle for Ecrivez Librement.
// Compile with Windows built-in csc.exe (see scripts/build_launchers.ps1).

using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

namespace EcrivezLibrementLauncher
{
    internal static class Program
    {
        private const string AppTitle = "\u00C9crivez Librement";
        private const string AppUserModelId = "EcrivezLibrement.App.1";
        private const string ToggleMessageName = "EcrivezLibrement_ToggleWindow_v1";

        [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
        private static extern int SetCurrentProcessExplicitAppUserModelID(string appId);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern uint RegisterWindowMessage(string lpString);

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool IsWindow(IntPtr hWnd);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool PostMessage(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);

        [STAThread]
        private static int Main()
        {
            try
            {
                SetCurrentProcessExplicitAppUserModelID(AppUserModelId);
            }
            catch
            {
                // Non-fatal on older Windows builds
            }

            if (TryToggleExistingInstance())
            {
                return 0;
            }

            return LaunchApp();
        }

        private static bool TryToggleExistingInstance()
        {
            try
            {
                string appData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
                string hwndFile = Path.Combine(appData, "EcrivezLibrement", "instance.hwnd");
                if (!File.Exists(hwndFile))
                {
                    return false;
                }

                string raw = File.ReadAllText(hwndFile, Encoding.UTF8).Trim();
                long hwndVal;
                if (!long.TryParse(raw, out hwndVal) || hwndVal == 0)
                {
                    return false;
                }

                IntPtr hwnd = new IntPtr(hwndVal);
                if (!IsWindow(hwnd))
                {
                    return false;
                }

                StringBuilder title = new StringBuilder(128);
                GetWindowText(hwnd, title, title.Capacity);
                if (!string.Equals(title.ToString(), AppTitle, StringComparison.Ordinal))
                {
                    return false;
                }

                uint toggleMsg = RegisterWindowMessage(ToggleMessageName);
                if (toggleMsg != 0)
                {
                    PostMessage(hwnd, toggleMsg, IntPtr.Zero, IntPtr.Zero);
                    return true;
                }
            }
            catch
            {
                // Fall back to launching fresh instance
            }

            return false;
        }

        private static string FindProjectDir(string startDir)
        {
            string envHome = Environment.GetEnvironmentVariable("ECRIVEZ_LIBREMENT_HOME");
            if (!string.IsNullOrWhiteSpace(envHome) &&
                File.Exists(Path.Combine(envHome.Trim(), ".venv", "Scripts", "pythonw.exe")))
            {
                return envHome.Trim();
            }

            DirectoryInfo dir = new DirectoryInfo(startDir);
            for (int depth = 0; depth < 4 && dir != null; depth++, dir = dir.Parent)
            {
                if (File.Exists(Path.Combine(dir.FullName, ".venv", "Scripts", "pythonw.exe")))
                {
                    return dir.FullName;
                }
            }
            return startDir;
        }

        private static int LaunchApp()
        {
            string baseDir = FindProjectDir(AppDomain.CurrentDomain.BaseDirectory);
            string venvPythonw = Path.Combine(baseDir, ".venv", "Scripts", "pythonw.exe");
            string exePath = File.Exists(venvPythonw) ? venvPythonw : "pythonw.exe";

            try
            {
                ProcessStartInfo psi = new ProcessStartInfo
                {
                    FileName = exePath,
                    Arguments = "-m ecrivez_librement.main",
                    WorkingDirectory = baseDir,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                };
                Process proc = Process.Start(psi);
                if (proc != null && proc.WaitForExit(900) && proc.ExitCode != 0)
                {
                    System.Windows.Forms.MessageBox.Show(
                        "Ecrivez Librement exited immediately (code " + proc.ExitCode + ").\nPlease run: .venv\\Scripts\\python.exe -m ecrivez_librement.main",
                        AppTitle,
                        System.Windows.Forms.MessageBoxButtons.OK,
                        System.Windows.Forms.MessageBoxIcon.Error
                    );
                    return proc.ExitCode;
                }
                return 0;
            }
            catch (Exception ex)
            {
                System.Windows.Forms.MessageBox.Show(
                    "Unable to start Ecrivez Librement:\n" + ex.Message,
                    AppTitle,
                    System.Windows.Forms.MessageBoxButtons.OK,
                    System.Windows.Forms.MessageBoxIcon.Error
                );
                return 1;
            }
        }
    }
}
