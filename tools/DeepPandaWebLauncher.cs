using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Windows.Forms;

internal static class DeepPandaWebLauncher
{
    [STAThread]
    private static int Main()
    {
        string root = FindProjectRoot(AppDomain.CurrentDomain.BaseDirectory);
        if (root == null)
        {
            MessageBox.Show(
                "DeepPanda depo klasoru bulunamadi. DeepPanda-Web.exe dosyasini proje ana dizininde veya dist klasorunde tutun.",
                "DeepPanda Web Studio",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return 2;
        }

        string script = Path.Combine(root, "run-web.ps1");
        string powershell = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.System),
            @"WindowsPowerShell\v1.0\powershell.exe");
        if (!File.Exists(powershell))
        {
            MessageBox.Show(
                "Windows PowerShell bulunamadi; Web Studio baslatilamadi.",
                "DeepPanda Web Studio",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return 3;
        }

        var startInfo = new ProcessStartInfo
        {
            FileName = powershell,
            Arguments = "-NoLogo -NoProfile -ExecutionPolicy Bypass -File \"" + script + "\"",
            WorkingDirectory = root,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true
        };

        try
        {
            using (var process = Process.Start(startInfo))
            {
                if (process == null)
                    return 4;
                var stdoutBuf = new StringBuilder();
                var stderrBuf = new StringBuilder();
                process.OutputDataReceived += delegate(object s, DataReceivedEventArgs e)
                {
                    if (e.Data != null && stdoutBuf.Length < 16000) stdoutBuf.AppendLine(e.Data);
                };
                process.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e)
                {
                    if (e.Data != null && stderrBuf.Length < 16000) stderrBuf.AppendLine(e.Data);
                };
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                process.WaitForExit();
                string stdout = stdoutBuf.ToString();
                string stderr = stderrBuf.ToString();
                if (process.ExitCode != 0)
                {
                    string detail = (stderr + "\r\n" + stdout).Trim();
                    if (detail.Length > 2000)
                        detail = detail.Substring(detail.Length - 2000);
                    MessageBox.Show(
                        "DeepPanda Web Studio baslatilamadi (cikis kodu " + process.ExitCode + ").\r\n\r\n" + detail,
                        "DeepPanda Web Studio",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error);
                }
                return process.ExitCode;
            }
        }
        catch (Exception error)
        {
            MessageBox.Show(
                "DeepPanda Web Studio baslatilamadi: " + error.Message,
                "DeepPanda Web Studio",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return 4;
        }
    }

    private static string FindProjectRoot(string start)
    {
        var directory = new DirectoryInfo(start);
        while (directory != null)
        {
            if (File.Exists(Path.Combine(directory.FullName, "run-web.ps1"))
                && Directory.Exists(Path.Combine(directory.FullName, "backend")))
                return directory.FullName;
            directory = directory.Parent;
        }
        return null;
    }
}
