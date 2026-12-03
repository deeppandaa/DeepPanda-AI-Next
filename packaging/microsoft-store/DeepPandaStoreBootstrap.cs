using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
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
        try
        {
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

                var outBuf = new StringBuilder();
                using (Process setupProc = new Process { StartInfo = psiSetup })
                {
                    setupProc.OutputDataReceived += (s, e) => { if (e.Data != null) lock (outBuf) outBuf.AppendLine(e.Data); };
                    setupProc.ErrorDataReceived += (s, e) => { if (e.Data != null) lock (outBuf) outBuf.AppendLine(e.Data); };
                    setupProc.Start();
                    setupProc.BeginOutputReadLine();
                    setupProc.BeginErrorReadLine();
                    setupProc.WaitForExit();

                    if (setupProc.ExitCode != 0 || !File.Exists(targetExe))
                    {
                        MessageBox.Show(
                            "DeepPanda çalışma ortamı hazırlanamadı (kod " + setupProc.ExitCode + "):\n" + outBuf.ToString(),
                            "DeepPanda AI",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Error
                        );
                        return setupProc.ExitCode != 0 ? setupProc.ExitCode : 2;
                    }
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
    }
}
