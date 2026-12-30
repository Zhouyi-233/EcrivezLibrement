// Lightweight 1-click Windows on/off toggle for local llama-server (Qwen3.5-4B Vulkan).
// Starts llama-server silently in the background when stopped; stops it and frees VRAM when running.

using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Threading;
using System.Windows.Forms;

namespace LlamaServerToggle
{
    internal static class Program
    {
        private const string FallbackLlamaDir = @"D:\llama.cpp";
        private const string ModelRelPath = @"models\Qwen3.5-4B\Qwen3.5-4B-UD-Q6_K_XL.gguf";
        private const string MmprojRelPath = @"models\Qwen3.5-4B\mmproj-F16.gguf";
        private const string HealthUrl = "http://127.0.0.1:8080/health";

        [STAThread]
        private static int Main()
        {
            Application.EnableVisualStyles();
            Process[] running = Process.GetProcessesByName("llama-server");
            if (running.Length > 0)
            {
                return StopServers(running);
            }
            return StartServer();
        }

        private static string ResolveLlamaDir()
        {
            string baseDir = AppDomain.CurrentDomain.BaseDirectory;
            if (File.Exists(Path.Combine(baseDir, "llama-server.exe")))
            {
                return baseDir;
            }
            return FallbackLlamaDir;
        }

        private static int StopServers(Process[] running)
        {
            int stopped = 0;
            foreach (Process p in running)
            {
                try
                {
                    if (!p.HasExited)
                    {
                        p.Kill();
                        p.WaitForExit(3000);
                        stopped++;
                    }
                }
                catch
                {
                    // Ignore race if process already exited
                }
                finally
                {
                    p.Dispose();
                }
            }

            ShowBalloon(
                "\u00C9crivez Librement \u00B7 \u672C\u5730 AI",
                stopped > 0
                    ? "Qwen3.5-4B \u5DF2\u505C\u6B62\uFF0C\u663E\u5B58\u5DF2\u91CA\u653E\u3002"
                    : "llama-server \u5DF2\u505C\u6B62\u3002",
                ToolTipIcon.Info,
                2600
            );
            return 0;
        }

        private static int StartServer()
        {
            string llamaDir = ResolveLlamaDir();
            string serverExe = Path.Combine(llamaDir, "llama-server.exe");
            string modelPath = Path.Combine(llamaDir, ModelRelPath);
            string mmprojPath = Path.Combine(llamaDir, MmprojRelPath);

            if (!File.Exists(serverExe) || !File.Exists(modelPath) || !File.Exists(mmprojPath))
            {
                MessageBox.Show(
                    "llama-server.exe or Qwen3.5-4B model files not found in:\n" + llamaDir,
                    "LlamaServerToggle",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Warning
                );
                return 1;
            }

            string args = string.Format(
                "-m \"{0}\" --mmproj \"{1}\" --alias qwen3.5-4b --host 127.0.0.1 --port 8080 -ngl 99 --ctx-size 2048 --flash-attn on --reasoning off",
                modelPath,
                mmprojPath
            );

            Process proc;
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo
                {
                    FileName = serverExe,
                    Arguments = args,
                    WorkingDirectory = llamaDir,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                };
                proc = Process.Start(psi);
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Failed to start llama-server:\n" + ex.Message,
                    "LlamaServerToggle",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }

            using (NotifyIcon tray = CreateTrayIcon())
            {
                tray.ShowBalloonTip(
                    2200,
                    "\u00C9crivez Librement \u00B7 \u672C\u5730 AI",
                    "\u6B63\u5728\u540E\u53F0\u542F\u52A8 Qwen3.5-4B (Vulkan)...",
                    ToolTipIcon.Info
                );

                bool ready = false;
                for (int i = 0; i < 40; i++)
                {
                    Thread.Sleep(500);
                    if (proc != null && proc.HasExited)
                    {
                        break;
                    }
                    if (IsHealthOk())
                    {
                        ready = true;
                        break;
                    }
                }

                if (ready)
                {
                    tray.ShowBalloonTip(
                        2600,
                        "\u00C9crivez Librement \u00B7 \u672C\u5730 AI",
                        "Qwen3.5-4B \u5DF2\u5C31\u7EEA (localhost:8080)\uFF0C\u53EF\u4EE5\u5F00\u59CB\u624B\u5199\u3002",
                        ToolTipIcon.Info
                    );
                    Thread.Sleep(2800);
                }
                else if (proc != null && proc.HasExited)
                {
                    tray.ShowBalloonTip(
                        3200,
                        "\u00C9crivez Librement \u00B7 \u672C\u5730 AI",
                        "llama-server \u542F\u52A8\u5F02\u5E38\u9000\u51FA\uFF0C\u8BF7\u8FD0\u884C start-qwen3.5-4b.bat \u67E5\u770B\u65E5\u5FD7\u3002",
                        ToolTipIcon.Error
                    );
                    Thread.Sleep(3400);
                }
                else
                {
                    tray.ShowBalloonTip(
                        2600,
                        "\u00C9crivez Librement \u00B7 \u672C\u5730 AI",
                        "Qwen3.5-4B \u4ECD\u5728\u540E\u53F0\u52A0\u8F7D\u6A21\u578B\u4E2D\uFF0C\u8BF7\u7A0D\u5019\u51E0\u79D2\u3002",
                        ToolTipIcon.Info
                    );
                    Thread.Sleep(2800);
                }

                tray.Visible = false;
            }

            if (proc != null)
            {
                proc.Dispose();
            }
            return 0;
        }

        private static bool IsHealthOk()
        {
            try
            {
                HttpWebRequest req = (HttpWebRequest)WebRequest.Create(HealthUrl);
                req.Method = "GET";
                req.Timeout = 600;
                req.Proxy = null; // Bypass Windows system proxy for localhost
                using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                {
                    return resp.StatusCode == HttpStatusCode.OK;
                }
            }
            catch
            {
                return false;
            }
        }

        private static NotifyIcon CreateTrayIcon()
        {
            Icon icon = null;
            try
            {
                icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            }
            catch
            {
                // Fallback below
            }
            return new NotifyIcon
            {
                Icon = icon ?? SystemIcons.Application,
                Visible = true,
                Text = "LlamaServerToggle",
            };
        }

        private static void ShowBalloon(string title, string text, ToolTipIcon icon, int holdMs)
        {
            using (NotifyIcon tray = CreateTrayIcon())
            {
                tray.ShowBalloonTip(holdMs, title, text, icon);
                Thread.Sleep(holdMs + 200);
                tray.Visible = false;
            }
        }
    }
}
