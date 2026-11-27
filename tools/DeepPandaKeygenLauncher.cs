using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Windows.Forms;

internal static class DeepPandaKeygenLauncher
{
    [STAThread]
    private static int Main(string[] args)
    {
        string root = FindProjectRoot(AppDomain.CurrentDomain.BaseDirectory);
        if (root == null)
        {
            MessageBox.Show(
                "DeepPanda proje klasoru bulunamadi. DeepPanda-License-Studio.exe dosyasini dist veya proje ana dizininde calistirin.",
                "DeepPanda License Studio",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return 2;
        }

        string python = Path.Combine(root, @".venv\Scripts\python.exe");
        if (!File.Exists(python))
        {
            MessageBox.Show(
                ".venv\\Scripts\\python.exe bulunamadi. Once setup-python.ps1 calistirin.",
                "DeepPanda Keygen",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return 3;
        }

        string script = Path.Combine(root, @"tools\deeppanda_keygen_gui.py");
        var argBuilder = new StringBuilder();
        argBuilder.Append('"').Append(script).Append('"');
        foreach (string a in args)
        {
            argBuilder.Append(' ').Append('"').Append(a.Replace("\"", "\\\"")).Append('"');
        }

        var startInfo = new ProcessStartInfo
        {
            FileName = python,
            Arguments = argBuilder.ToString(),
            WorkingDirectory = root,
            UseShellExecute = false,
            CreateNoWindow = args.Length == 0,
            RedirectStandardOutput = args.Length == 0,
            RedirectStandardError = args.Length == 0
        };
        startInfo.EnvironmentVariables["PYTHONPATH"] = Path.Combine(root, "backend") + ";" + root;

        try
        {
            using (var proc = Process.Start(startInfo))
            {
                if (proc == null)
                    return 4;
                if (args.Length == 0)
                {
                    string err = proc.StandardError.ReadToEnd();
                    proc.WaitForExit();
                    if (proc.ExitCode != 0 && !String.IsNullOrWhiteSpace(err))
                    {
                        MessageBox.Show(
                            "Keygen baslatilamadi:\n\n" + err,
                            "DeepPanda Keygen",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Error);
                    }
                    return proc.ExitCode;
                }
                proc.WaitForExit();
                return proc.ExitCode;
            }
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "Keygen calistirilamadi: " + ex.Message,
                "DeepPanda Keygen",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return 5;
        }
    }

    private static string FindProjectRoot(string start)
    {
        var directory = new DirectoryInfo(start);
        while (directory != null)
        {
            if (File.Exists(Path.Combine(directory.FullName, @"tools\deeppanda_keygen_gui.py"))
                && Directory.Exists(Path.Combine(directory.FullName, "backend")))
                return directory.FullName;
            directory = directory.Parent;
        }
        return null;
    }
}
