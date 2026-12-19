using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;

namespace DavomatLauncher
{
    internal static class Program
    {
        private const int DefaultPort = 8001;
        private const string PublicUrl = "https://davomat-kamera.shares.zrok.io";

        private static int Main(string[] args)
        {
            Console.OutputEncoding = Encoding.UTF8;
            // .NET Framework 4.x requires explicit TLS 1.2 for modern HTTPS endpoints.
            ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;

            string baseDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(
                Path.DirectorySeparatorChar,
                Path.AltDirectorySeparatorChar
            );
            string managePy = Path.Combine(baseDir, "manage.py");
            if (!File.Exists(managePy))
            {
                Console.Error.WriteLine("Xato: manage.py topilmadi (" + baseDir + ")");
                PauseBeforeExit();
                return 1;
            }

            bool openBrowser = true;
            var forwardedArgs = new List<string>();
            if (args != null)
            {
                foreach (string arg in args)
                {
                    if (string.Equals(arg, "--no-browser", StringComparison.OrdinalIgnoreCase))
                    {
                        openBrowser = false;
                        continue;
                    }
                    forwardedArgs.Add(arg);
                }
            }

            int port = ResolvePort(forwardedArgs);
            string localUrl = "http://127.0.0.1:" + port;

            string venvPython = Path.Combine(baseDir, ".venv_win", "Scripts", "python.exe");
            string pythonExe = File.Exists(venvPython) ? venvPython : "py";

#if LOCAL_ONLY
            Console.Title = "Davomat Kamera (Lokal)";
            string runArgs = "manage.py runserver --local";
            string browserUrl = localUrl;
            bool waitPublic = false;
#else
            Console.Title = "Davomat Kamera (zrok2)";
            string runArgs = "manage.py runserver";
            string browserUrl = PublicUrl;
            bool waitPublic = true;
#endif
            if (forwardedArgs.Count > 0)
            {
                runArgs += " " + string.Join(" ", forwardedArgs);
            }

            Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e)
            {
                // Keep launcher alive while Python cleans up child processes (e.g. zrok2).
                e.Cancel = true;
            };

            var psi = new ProcessStartInfo
            {
                FileName = pythonExe,
                Arguments = runArgs,
                WorkingDirectory = baseDir,
                UseShellExecute = false,
            };

            try
            {
                using (Process proc = Process.Start(psi))
                {
                    if (proc == null)
                    {
                        Console.Error.WriteLine("Xato: Python jarayonini ishga tushirib bo'lmadi.");
                        PauseBeforeExit();
                        return 1;
                    }

                    if (openBrowser)
                    {
                        StartBrowserWhenReady(proc, browserUrl, localUrl, waitPublic);
                    }

                    proc.WaitForExit();
                    if (proc.ExitCode != 0)
                    {
                        PauseBeforeExit();
                    }
                    return proc.ExitCode;
                }
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("Xato: " + ex.Message);
                PauseBeforeExit();
                return 1;
            }
        }

        private static int ResolvePort(List<string> args)
        {
            var valueFlags = new HashSet<string> { "--settings", "--pythonpath", "-v", "--verbosity" };
            for (int i = 0; i < args.Count; i++)
            {
                string arg = args[i];
                if (arg.StartsWith("-", StringComparison.Ordinal))
                {
                    if (valueFlags.Contains(arg))
                    {
                        i++;
                    }
                    continue;
                }

                int colon = arg.LastIndexOf(':');
                string portText = colon >= 0 ? arg.Substring(colon + 1) : arg;
                int parsed;
                if (int.TryParse(portText, out parsed) && parsed > 0 && parsed <= 65535)
                {
                    return parsed;
                }
                break;
            }
            return DefaultPort;
        }

        private static void StartBrowserWhenReady(Process proc, string primaryUrl, string fallbackUrl, bool waitPublic)
        {
            var thread = new Thread(delegate()
            {
                for (int i = 0; i < 30; i++)
                {
                    if (proc.HasExited)
                    {
                        return;
                    }

                    if (IsUrlReady(primaryUrl))
                    {
                        OpenInBrowser(primaryUrl);
                        return;
                    }

                    Thread.Sleep(1000);
                }

                // If public tunnel took too long, fall back to opening local URL if Django is up.
                if (waitPublic && !proc.HasExited && IsUrlReady(fallbackUrl))
                {
                    OpenInBrowser(fallbackUrl);
                }
            });
            thread.IsBackground = true;
            thread.Start();
        }

        private static bool IsUrlReady(string url)
        {
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(url);
                req.Method = "GET";
                req.Timeout = 2000;
                req.AllowAutoRedirect = false;
                using (var resp = (HttpWebResponse)req.GetResponse())
                {
                    int code = (int)resp.StatusCode;
                    return code >= 200 && code < 400;
                }
            }
            catch (WebException ex)
            {
                var resp = ex.Response as HttpWebResponse;
                if (resp != null)
                {
                    int code = (int)resp.StatusCode;
                    resp.Close();
                    return code >= 200 && code < 400;
                }
                return false;
            }
            catch
            {
                return false;
            }
        }

        private static void OpenInBrowser(string url)
        {
            try
            {
                Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("Brauzerni ochib bo'lmadi: " + ex.Message);
            }
        }

        private static void PauseBeforeExit()
        {
            Console.WriteLine();
            Console.WriteLine("Yopish uchun istalgan tugmani bosing...");
            try
            {
                Console.ReadKey(true);
            }
            catch
            {
                // Ignore when stdin is redirected (non-interactive test runs).
            }
        }
    }
}
