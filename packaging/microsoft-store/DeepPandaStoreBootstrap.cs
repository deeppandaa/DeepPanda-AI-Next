using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

internal static class DeepPandaStoreBootstrap
{
    private static string QuoteArg(string value)
    {
        if (string.IsNullOrEmpty(value)) return "\"\"";
        return "\"" + Regex.Replace(value, @"(\\*)" + "\"", @"$1$1\" + "\"") + "\"";
    }

    private static string ReadPayloadHashFromMarker(string markerPath)
    {
        if (!File.Exists(markerPath)) return string.Empty;
        try
        {
            string json = File.ReadAllText(markerPath, Encoding.UTF8);
            Match m = Regex.Match(json, "\"payload_sha256\"\\s*:\\s*\"([a-fA-F0-9]{64})\"");
            return m.Success ? m.Groups[1].Value.ToLowerInvariant() : string.Empty;
        }
        catch
        {
            return string.Empty;
        }
    }

    [STAThread]
    private static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);

        bool createdNew;
        using (Mutex bootMutex = new Mutex(false, @"Local\DeepPandaStoreBootstrapMutex", out createdNew))
        {
            bool hasHandle = false;
            try
            {
                try
                {
                    hasHandle = bootMutex.WaitOne(0, false);
                }
                catch (AbandonedMutexException)
                {
                    hasHandle = true;
                }

                if (!hasHandle)
                {
                    MessageBox.Show(
                        "DeepPanda AI ilk kurulum / güncelleme işlemi şu an arka planda devam ediyor. Lütfen birkaç saniye bekleyin.\n\n"
                        + "DeepPanda AI setup is already running — please wait a moment.",
                        "DeepPanda AI",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Information
                    );
                    return 0;
                }

                string packageDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar);
                string payloadDir = Path.Combine(packageDir, "Payload");
                string hashFile = Path.Combine(payloadDir, "DeepPandaPayload.sha256");
                string installScript = Path.Combine(payloadDir, "Install-DeepPanda.ps1");

                if (!File.Exists(hashFile) || !File.Exists(installScript))
                {
                    MessageBox.Show(
                        "Microsoft Store paket içeriği eksik (Payload doğrulaması başarısız).",
                        "DeepPanda AI",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                    return 1;
                }

                string expectedHash = File.ReadAllText(hashFile, Encoding.UTF8).Trim().ToLowerInvariant();
                string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                string installRoot = Path.Combine(localAppData, "Programs", "DeepPanda");
                string markerPath = Path.Combine(installRoot, "DeepPanda.install.json");
                string targetExe = Path.Combine(installRoot, "dist", "DeepPanda.exe");

                string installedHash = ReadPayloadHashFromMarker(markerPath);
                if (!File.Exists(targetExe) || !string.Equals(installedHash, expectedHash, StringComparison.OrdinalIgnoreCase))
                {
                    int setupExit = RunSetupWithProgressDialog(installScript, payloadDir, targetExe);
                    if (setupExit != 0)
                    {
                        return setupExit;
                    }
                }

                var argBuilder = new StringBuilder();
                foreach (string arg in args)
                {
                    if (argBuilder.Length > 0) argBuilder.Append(' ');
                    argBuilder.Append(QuoteArg(arg));
                }

                var psiApp = new ProcessStartInfo
                {
                    FileName = targetExe,
                    Arguments = argBuilder.ToString(),
                    WorkingDirectory = installRoot,
                    UseShellExecute = false
                };
                psiApp.EnvironmentVariables["DEEPPANDA_DISTRIBUTION_CHANNEL"] = "microsoft_store_msix";

                Process.Start(psiApp);
                return 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "DeepPanda başlatılamadı:\n" + ex.Message,
                    "DeepPanda AI",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }
            finally
            {
                if (hasHandle)
                {
                    try { bootMutex.ReleaseMutex(); } catch { }
                }
            }
        }
    }

    private static int RunSetupWithProgressDialog(string installScript, string payloadDir, string targetExe)
    {
        int exitCode = 1;
        var outBuf = new StringBuilder();

        using (Form splash = new Form())
        {
            splash.Text = "DeepPanda AI — Preparing Environment / Çalışma Ortamı Hazırlanıyor";
            splash.Size = new Size(540, 195);
            splash.FormBorderStyle = FormBorderStyle.FixedDialog;
            splash.StartPosition = FormStartPosition.CenterScreen;
            splash.MaximizeBox = false;
            splash.MinimizeBox = false;
            splash.ControlBox = false;
            splash.BackColor = Color.FromArgb(15, 23, 42);
            splash.ForeColor = Color.FromArgb(241, 245, 249);

            Label title = new Label
            {
                Text = "DeepPanda AI v2.1.6 — İlk Kurulum / Preparing Studio...",
                Font = new Font("Segoe UI", 11.5f, FontStyle.Bold),
                ForeColor = Color.FromArgb(56, 189, 248),
                Location = new Point(22, 20),
                Size = new Size(490, 28)
            };

            Label sub = new Label
            {
                Text = "Python 3.12 ve PySide6 Qt bileşenleri hazırlanıyor (yaklaşık 30–60 sn)...",
                Font = new Font("Segoe UI", 9.2f, FontStyle.Regular),
                ForeColor = Color.FromArgb(203, 213, 225),
                Location = new Point(22, 54),
                Size = new Size(490, 40)
            };

            ProgressBar bar = new ProgressBar
            {
                Style = ProgressBarStyle.Marquee,
                MarqueeAnimationSpeed = 28,
                Location = new Point(22, 106),
                Size = new Size(488, 22)
            };

            splash.Controls.Add(title);
            splash.Controls.Add(sub);
            splash.Controls.Add(bar);

            splash.Shown += (sender, e) =>
            {
                Thread worker = new Thread(() =>
                {
                    try
                    {
                        string psExe = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe");
                        var psiSetup = new ProcessStartInfo
                        {
                            FileName = psExe,
                            Arguments = "-NoLogo -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "
                                + QuoteArg(installScript) + " -PackageRoot " + QuoteArg(payloadDir) + " -Quiet",
                            UseShellExecute = false,
                            CreateNoWindow = true,
                            RedirectStandardOutput = true,
                            RedirectStandardError = true
                        };

                        using (Process setupProc = new Process { StartInfo = psiSetup })
                        {
                            setupProc.OutputDataReceived += (s, ev) =>
                            {
                                if (!string.IsNullOrWhiteSpace(ev.Data))
                                {
                                    lock (outBuf) outBuf.AppendLine(ev.Data);
                                    try
                                    {
                                        string line = ev.Data.Trim();
                                        if (line.Length > 72) line = line.Substring(0, 72) + "...";
                                        splash.BeginInvoke((Action)(() => { sub.Text = line; }));
                                    }
                                    catch { }
                                }
                            };
                            setupProc.ErrorDataReceived += (s, ev) =>
                            {
                                if (ev.Data != null) lock (outBuf) outBuf.AppendLine(ev.Data);
                            };
                            setupProc.Start();
                            setupProc.BeginOutputReadLine();
                            setupProc.BeginErrorReadLine();
                            setupProc.WaitForExit();
                            exitCode = (setupProc.ExitCode == 0 && File.Exists(targetExe)) ? 0 : (setupProc.ExitCode != 0 ? setupProc.ExitCode : 2);
                        }
                    }
                    catch (Exception ex)
                    {
                        lock (outBuf) outBuf.AppendLine(ex.Message);
                        exitCode = 1;
                    }
                    finally
                    {
                        try { splash.BeginInvoke((Action)(() => splash.Close())); } catch { }
                    }
                });
                worker.IsBackground = true;
                worker.Start();
            };

            splash.ShowDialog();
        }

        if (exitCode != 0)
        {
            string errLog = outBuf.ToString();
            if (errLog.Length > 1800) errLog = "...\n" + errLog.Substring(errLog.Length - 1800);
            MessageBox.Show(
                "DeepPanda çalışma ortamı hazırlanamadı (kod " + exitCode + "):\n" + errLog,
                "DeepPanda AI",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
        }
        return exitCode;
    }
}
