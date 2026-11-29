using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows.Forms;

internal static class DeepPandaSetup
{
    [STAThread]
    private static int Main(string[] args)
    {
        bool quiet = Array.Exists(args, delegate(string argument)
        {
            return String.Equals(argument, "/quiet", StringComparison.OrdinalIgnoreCase)
                || String.Equals(argument, "/q", StringComparison.OrdinalIgnoreCase);
        });

        if (!quiet)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
        }

        string tempRoot = Path.Combine(Path.GetTempPath(), "DeepPandaSetup-" + Guid.NewGuid().ToString("N"));
        try
        {
            Directory.CreateDirectory(tempRoot);
            ExtractResource("DeepPandaPayload.zip", Path.Combine(tempRoot, "DeepPandaPayload.zip"));
            ExtractResource("DeepPandaPayload.sha256", Path.Combine(tempRoot, "DeepPandaPayload.sha256"));
            string installer = Path.Combine(tempRoot, "Install-DeepPanda.ps1");
            ExtractResource("Install-DeepPanda.ps1", installer);

            string powershell = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.System),
                @"WindowsPowerShell\v1.0\powershell.exe");
            if (!File.Exists(powershell))
                throw new FileNotFoundException("Windows PowerShell was not found.", powershell);

            var startInfo = new ProcessStartInfo
            {
                FileName = powershell,
                Arguments = "-NoLogo -NoProfile -ExecutionPolicy Bypass -File " + Quote(installer)
                    + " -PackageRoot " + Quote(tempRoot) + (quiet ? " -Quiet" : ""),
                WorkingDirectory = tempRoot,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8
            };

            if (quiet)
            {
                return RunHeadless(startInfo);
            }
            return RunWithProgressWindow(startInfo);
        }
        catch (Exception error)
        {
            if (quiet)
            {
                try
                {
                    WriteUniqueErrorLog(error.ToString());
                }
                catch
                {
                }
                return 1;
            }
            MessageBox.Show(
                "DeepPanda kurulumu baslatilamadi.\r\n\r\n" + error.Message,
                "DeepPanda Kurulumu",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return 1;
        }
        finally
        {
            try
            {
                if (Directory.Exists(tempRoot))
                    Directory.Delete(tempRoot, true);
            }
            catch (Exception cleanupError)
            {
                if (!quiet)
                {
                    MessageBox.Show(
                        "Kurulum gecici dosyalari temizlenemedi: " + cleanupError.Message,
                        "DeepPanda Kurulumu",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Warning);
                }
            }
        }
    }

    private static int RunHeadless(ProcessStartInfo startInfo)
    {
        StringBuilder output = new StringBuilder();
        using (var process = Process.Start(startInfo))
        {
            if (process == null)
                throw new InvalidOperationException("The setup script process could not be started.");
            process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs eventArgs)
            {
                AppendBounded(output, eventArgs.Data);
            };
            process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs eventArgs)
            {
                AppendBounded(output, eventArgs.Data);
            };
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            process.WaitForExit();
            process.WaitForExit();
            if (process.ExitCode != 0)
            {
                WriteUniqueErrorLog("ExitCode=" + process.ExitCode + "\r\n" + output);
            }
            return process.ExitCode;
        }
    }

    private static void WriteUniqueErrorLog(string content)
    {
        string logDir = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            @"DeepPanda\logs");
        Directory.CreateDirectory(logDir);
        string logPath = Path.Combine(logDir, "DeepPandaSetup-error-" + Guid.NewGuid().ToString("N") + ".log");
        using (var fs = new FileStream(logPath, FileMode.CreateNew, FileAccess.Write, FileShare.Read))
        using (var sw = new StreamWriter(fs, Encoding.UTF8))
        {
            sw.Write(content);
        }
    }

    private static int RunWithProgressWindow(ProcessStartInfo startInfo)
    {
        int exitCode = 1;
        using (var form = new Form())
        {
            form.Text = "DeepPanda AI Next — Kurulum Sihirbazi";
            form.Size = new Size(640, 380);
            form.StartPosition = FormStartPosition.CenterScreen;
            form.FormBorderStyle = FormBorderStyle.FixedDialog;
            form.MaximizeBox = false;
            form.ControlBox = false;
            form.BackColor = Color.FromArgb(15, 19, 26);
            form.ForeColor = Color.FromArgb(226, 232, 240);

            var title = new Label
            {
                Text = "DeepPanda AI Next kuruluyor, lutfen bekleyin...",
                Font = new Font("Segoe UI", 11F, FontStyle.Bold),
                ForeColor = Color.FromArgb(248, 250, 252),
                Location = new Point(20, 18),
                Size = new Size(585, 26)
            };

            var progress = new ProgressBar
            {
                Style = ProgressBarStyle.Marquee,
                MarqueeAnimationSpeed = 25,
                Location = new Point(20, 52),
                Size = new Size(585, 20)
            };

            var logBox = new TextBox
            {
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Vertical,
                BackColor = Color.FromArgb(21, 26, 36),
                ForeColor = Color.FromArgb(203, 213, 225),
                Font = new Font("Consolas", 9F),
                BorderStyle = BorderStyle.FixedSingle,
                Location = new Point(20, 84),
                Size = new Size(585, 240)
            };

            form.Controls.Add(title);
            form.Controls.Add(progress);
            form.Controls.Add(logBox);

            Action<string> appendLine = delegate(string line)
            {
                if (String.IsNullOrEmpty(line) || form.IsDisposed)
                    return;
                try
                {
                    form.BeginInvoke((MethodInvoker)delegate
                    {
                        if (!logBox.IsDisposed)
                        {
                            logBox.AppendText(line + Environment.NewLine);
                        }
                    });
                }
                catch
                {
                }
            };

            form.Shown += delegate
            {
                ThreadPool.QueueUserWorkItem(delegate
                {
                    try
                    {
                        using (var process = Process.Start(startInfo))
                        {
                            if (process == null)
                                throw new InvalidOperationException("Kurulum sureci baslatilamadi.");
                            process.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) { appendLine(e.Data); };
                            process.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { appendLine(e.Data); };
                            process.BeginOutputReadLine();
                            process.BeginErrorReadLine();
                            process.WaitForExit();
                            process.WaitForExit();
                            exitCode = process.ExitCode;
                        }
                    }
                    catch (Exception ex)
                    {
                        appendLine("HATA: " + ex.Message);
                        exitCode = 1;
                    }
                    try
                    {
                        form.BeginInvoke((MethodInvoker)delegate
                        {
                            if (!form.IsDisposed)
                                form.Close();
                        });
                    }
                    catch
                    {
                    }
                });
            };

            Application.Run(form);
        }
        return exitCode;
    }

    private static void ExtractResource(string name, string destination)
    {
        string resourceName = "DeepPandaSetup." + name;
        using (Stream input = Assembly.GetExecutingAssembly().GetManifestResourceStream(resourceName))
        {
            if (input == null)
                throw new FileNotFoundException("Setup resource is missing: " + name);
            using (var output = new FileStream(destination, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                input.CopyTo(output);
        }
    }

    private static string Quote(string value)
    {
        return "\"" + value.Replace("\"", "\\\"") + "\"";
    }

    private static void AppendBounded(StringBuilder output, string line)
    {
        if (String.IsNullOrEmpty(line))
            return;
        lock (output)
        {
            output.AppendLine(line);
            if (output.Length > 8000)
                output.Remove(0, output.Length - 8000);
        }
    }
}
