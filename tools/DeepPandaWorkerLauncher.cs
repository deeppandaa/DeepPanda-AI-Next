using System;
using System.Diagnostics;
using System.IO;
using System.Text;

internal static class DeepPandaWorkerLauncher
{
    private static int Main(string[] args)
    {
        Console.InputEncoding = new UTF8Encoding(false);
        Console.OutputEncoding = new UTF8Encoding(false);
        string root = FindProjectRoot(AppDomain.CurrentDomain.BaseDirectory);
        if (root == null)
        {
            Console.Error.WriteLine("{\"ok\":false,\"error\":\"DeepPanda proje klasoru bulunamadi.\"}");
            return 2;
        }

        string python = Path.Combine(root, @".venv\Scripts\python.exe");
        if (!File.Exists(python))
        {
            python = "python";
        }

        string script = Path.Combine(root, @"tools\deeppanda_worker_exe.py");
        if (!File.Exists(script))
            script = Path.Combine(root, @"tools\deeppanda_worker_exe.pyc");

        var argBuilder = new StringBuilder();
        argBuilder.Append('"').Append(script).Append('"');
        foreach (string a in args)
        {
            argBuilder.Append(' ').Append(QuoteArg(a));
        }

        var startInfo = new ProcessStartInfo
        {
            FileName = python,
            Arguments = argBuilder.ToString(),
            WorkingDirectory = Environment.CurrentDirectory,
            UseShellExecute = false
        };
        startInfo.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        startInfo.EnvironmentVariables["PYTHONUTF8"] = "1";

        using (var proc = Process.Start(startInfo))
        {
            if (proc == null)
                return 4;
            proc.WaitForExit();
            return proc.ExitCode;
        }
    }

    private static string QuoteArg(string value)
    {
        if (value.Length > 0 && value.IndexOfAny(new[] { ' ', '\t', '"', '\n', '\r' }) == -1)
            return value;
        var sb = new StringBuilder();
        sb.Append('"');
        int backslashes = 0;
        foreach (char c in value)
        {
            if (c == '\\')
            {
                backslashes++;
            }
            else if (c == '"')
            {
                sb.Append('\\', backslashes * 2 + 1);
                sb.Append('"');
                backslashes = 0;
            }
            else
            {
                if (backslashes > 0)
                {
                    sb.Append('\\', backslashes);
                    backslashes = 0;
                }
                sb.Append(c);
            }
        }
        if (backslashes > 0)
            sb.Append('\\', backslashes * 2);
        sb.Append('"');
        return sb.ToString();
    }

    private static string FindProjectRoot(string start)
    {
        var directory = new DirectoryInfo(start);
        while (directory != null)
        {
            if ((File.Exists(Path.Combine(directory.FullName, @"tools\deeppanda_worker_exe.py"))
                    || File.Exists(Path.Combine(directory.FullName, @"tools\deeppanda_worker_exe.pyc")))
                && Directory.Exists(Path.Combine(directory.FullName, "backend")))
                return directory.FullName;
            directory = directory.Parent;
        }
        return null;
    }
}
