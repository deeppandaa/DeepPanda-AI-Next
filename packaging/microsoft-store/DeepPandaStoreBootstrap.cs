using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
#if HAS_WINRT_STORE
using Windows.Services.Store;
#endif

internal static class DeepPandaStoreBootstrap
{
    [ComImport]
    [Guid("3E68D4BD-7135-4D10-8018-9FB6D9F33FA1")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IInitializeWithWindow
    {
        void Initialize(IntPtr hwnd);
    }

    private static string JsonEscape(string s)
    {
        if (s == null) return string.Empty;
        var sb = new StringBuilder(s.Length + 8);
        foreach (char c in s)
        {
            switch (c)
            {
                case '\\': sb.Append("\\\\"); break;
                case '"': sb.Append("\\\""); break;
                case '\r': sb.Append("\\r"); break;
                case '\n': sb.Append("\\n"); break;
                case '\t': sb.Append("\\t"); break;
                default:
                    if (c < ' ') sb.AppendFormat("\\u{0:x4}", (int)c);
                    else sb.Append(c);
                    break;
            }
        }
        return sb.ToString();
    }

#if HAS_WINRT_STORE
    private static int RunProbeStoreLicense()
    {
        try
        {
            StoreContext ctx = StoreContext.GetDefault();
            StoreAppLicense lic = ctx.GetAppLicenseAsync().AsTask().GetAwaiter().GetResult();
            var addons = new StringBuilder();
            addons.Append('[');
            bool first = true;
            if (lic.AddOnLicenses != null)
            {
                foreach (KeyValuePair<string, StoreLicense> kv in lic.AddOnLicenses)
                {
                    if (!first) addons.Append(',');
                    first = false;
                    StoreLicense addon = kv.Value;
                    string key = kv.Key ?? string.Empty;
                    string sku = addon != null ? (addon.SkuStoreId ?? string.Empty) : string.Empty;
                    string token = addon != null ? (addon.InAppOfferToken ?? string.Empty) : string.Empty;
                    bool active = addon != null && addon.IsActive;
                    string exp = addon != null ? addon.ExpirationDate.ToUniversalTime().ToString("o") : string.Empty;
                    addons.Append('{');
                    addons.AppendFormat("\"key\":\"{0}\",", JsonEscape(key));
                    addons.AppendFormat("\"sku_store_id\":\"{0}\",", JsonEscape(sku));
                    addons.AppendFormat("\"in_app_offer_token\":\"{0}\",", JsonEscape(token));
                    addons.AppendFormat("\"is_active\":{0},", active ? "true" : "false");
                    addons.AppendFormat("\"expiration_utc\":\"{0}\"", JsonEscape(exp));
                    addons.Append('}');
                }
            }
            addons.Append(']');

            string appExp = lic.ExpirationDate.ToUniversalTime().ToString("o");
            string payload = string.Format(
                "{{\"ok\":true,\"sku_store_id\":\"{0}\",\"is_active\":{1},\"is_trial\":{2},\"expiration_utc\":\"{3}\",\"add_ons\":{4}}}",
                JsonEscape(lic.SkuStoreId ?? string.Empty),
                lic.IsActive ? "true" : "false",
                lic.IsTrial ? "true" : "false",
                JsonEscape(appExp),
                addons.ToString()
            );
            Console.WriteLine(payload);
            return 0;
        }
        catch (Exception ex)
        {
            Console.WriteLine(string.Format(
                "{{\"ok\":false,\"error\":\"{0}\"}}",
                JsonEscape(ex.Message)
            ));
            return 2;
        }
    }

    private static int RunPurchaseAddon(string storeId)
    {
        if (string.IsNullOrWhiteSpace(storeId))
        {
            Console.WriteLine("{\"ok\":false,\"status\":\"InvalidStoreId\",\"error\":\"Empty Store ID\"}");
            return 2;
        }

        string statusOut = "Unknown";
        string errorOut = string.Empty;
        int exitCode = 2;

        using (Form owner = new Form())
        {
            owner.Text = "Microsoft Store Purchase";
            owner.FormBorderStyle = FormBorderStyle.None;
            owner.ShowInTaskbar = false;
            owner.StartPosition = FormStartPosition.CenterScreen;
            owner.Size = new Size(1, 1);
            owner.Opacity = 0.01;
            owner.Shown += delegate
            {
                try
                {
                    StoreContext ctx = StoreContext.GetDefault();
                    ((IInitializeWithWindow)(object)ctx).Initialize(owner.Handle);
                    StorePurchaseResult res = ctx.RequestPurchaseAsync(storeId.Trim()).AsTask().GetAwaiter().GetResult();
                    statusOut = res.Status.ToString();
                    if (res.ExtendedError != null)
                    {
                        errorOut = res.ExtendedError.Message;
                    }
                    if (res.Status == StorePurchaseStatus.Succeeded || res.Status == StorePurchaseStatus.AlreadyPurchased)
                    {
                        exitCode = 0;
                    }
                    else
                    {
                        exitCode = 3;
                    }
                }
                catch (Exception ex)
                {
                    statusOut = "Exception";
                    errorOut = ex.Message;
                    exitCode = 2;
                }
                finally
                {
                    owner.Close();
                }
            };
            Application.Run(owner);
        }

        Console.WriteLine(string.Format(
            "{{\"ok\":{0},\"store_id\":\"{1}\",\"status\":\"{2}\",\"error\":\"{3}\"}}",
            exitCode == 0 ? "true" : "false",
            JsonEscape(storeId.Trim()),
            JsonEscape(statusOut),
            JsonEscape(errorOut)
        ));
        return exitCode;
    }
#else
    private static int RunProbeStoreLicense()
    {
        Console.WriteLine("{\"ok\":false,\"error\":\"WinRT StoreContext unavailable at build time\"}");
        return 2;
    }

    private static int RunPurchaseAddon(string storeId)
    {
        Console.WriteLine("{\"ok\":false,\"status\":\"Unavailable\",\"error\":\"WinRT StoreContext unavailable at build time\"}");
        return 2;
    }
#endif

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

        if (args != null && args.Length > 0)
        {
            if (string.Equals(args[0], "--probe-store-license", StringComparison.OrdinalIgnoreCase))
            {
                return RunProbeStoreLicense();
            }
            if (string.Equals(args[0], "--purchase-addon", StringComparison.OrdinalIgnoreCase))
            {
                string addonId = args.Length > 1 ? args[1] : string.Empty;
                return RunPurchaseAddon(addonId);
            }
        }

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
                Text = "DeepPanda AI v2.1.8 — İlk Kurulum / Preparing Studio...",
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
