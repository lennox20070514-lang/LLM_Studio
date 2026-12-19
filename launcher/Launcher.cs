using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

namespace LLMStationLauncher
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            string baseDir = AppDomain.CurrentDomain.BaseDirectory;
            string pythonw = Path.Combine(baseDir, ".venv", "Scripts", "pythonw.exe");
            string python = Path.Combine(baseDir, ".venv", "Scripts", "python.exe");

            string exe = File.Exists(pythonw) ? pythonw : python;
            if (!File.Exists(exe))
            {
                MessageBox.Show(
                    "未找到 .venv 运行环境，请先在项目目录执行 `uv sync`。",
                    "LLM Station",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Warning
                );
                return;
            }

            var psi = new ProcessStartInfo
            {
                FileName = exe,
                Arguments = "-m server.desktop",
                WorkingDirectory = baseDir,
                UseShellExecute = false,
                CreateNoWindow = true
            };

            try
            {
                Process.Start(psi);
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "启动 LLM Station 失败：\n" + ex.Message,
                    "LLM Station",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
            }
        }
    }
}
