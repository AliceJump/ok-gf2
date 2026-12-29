using System;
using System.Collections;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Security.Principal;
using System.Text;
using System.Windows.Forms;

namespace AmeSugar.OkGf2
{
    internal static class Launcher
    {
        private const int LauncherFailure = 1;
        private const int MissingBundleFile = 2;
        private const int ElevationCancelled = 1223;

        [STAThread]
        private static int Main(string[] args)
        {
            string root = Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory);
            string logPath = Path.Combine(root, "logs", "launcher.log");
            bool diagnostic = IsDiagnostic(args);

            try
            {
                string python = Path.Combine(root, "runtime", "python.exe");
                string appDirectory = Path.Combine(root, "app");
                string scriptName = diagnostic ? "package_check.py" : "main.py";
                string script = Path.Combine(appDirectory, scriptName);

                if (!File.Exists(python))
                {
                    return ReportFailure(logPath, diagnostic, MissingBundleFile,
                        "Missing bundled file: runtime\\python.exe. Reinstall the complete package.");
                }
                if (!File.Exists(script))
                {
                    return ReportFailure(logPath, diagnostic, MissingBundleFile,
                        "Missing bundled file: app\\" + scriptName + ". Reinstall the complete package.");
                }

                // Diagnostics must remain usable without administrator rights.
                // Only the elevated copy opens the normal application's log.
                if (!diagnostic && !IsAdministrator())
                {
                    return RelaunchElevated(root, args);
                }

                using (LauncherLog log = new LauncherLog(logPath))
                {
                    log.Write("launcher", diagnostic ? "Starting package diagnostic." : "Starting application.");
                    int exitCode = RunPython(python, appDirectory, script, args, log);
                    log.Write("launcher", "Python exited with code " + exitCode.ToString(CultureInfo.InvariantCulture) + ".");

                    if (!diagnostic && exitCode != 0)
                    {
                        ShowFailure("The application exited with code " +
                            exitCode.ToString(CultureInfo.InvariantCulture) + ".", logPath);
                    }
                    else if (!diagnostic && log.WriteFailed)
                    {
                        ShowFailure("The launcher could not write all application output to its log.", logPath);
                    }
                    return exitCode;
                }
            }
            catch (Win32Exception error)
            {
                if (error.NativeErrorCode == ElevationCancelled)
                {
                    return ReportFailure(logPath, diagnostic, ElevationCancelled,
                        "Administrator access was cancelled. PC game automation requires administrator access.");
                }
                return ReportFailure(logPath, diagnostic, LauncherFailure,
                    "Windows could not start the application (error " +
                    error.NativeErrorCode.ToString(CultureInfo.InvariantCulture) + ").");
            }
            catch (UnauthorizedAccessException)
            {
                return ReportFailure(logPath, diagnostic, LauncherFailure,
                    "Access denied. Check access to the package files and its logs folder.");
            }
            catch (IOException)
            {
                return ReportFailure(logPath, diagnostic, LauncherFailure,
                    "The package files or launcher log could not be read or written.");
            }
            catch (Exception error)
            {
                // Do not include command lines, user arguments or environment values.
                return ReportFailure(logPath, diagnostic, LauncherFailure,
                    "Launcher failed (" + error.GetType().Name + ").");
            }
        }

        private static bool IsDiagnostic(string[] args)
        {
            return args.Length > 0 &&
                (String.Equals(args[0], "--self-test", StringComparison.Ordinal) ||
                 String.Equals(args[0], "--smoke-test", StringComparison.Ordinal));
        }

        private static bool IsAdministrator()
        {
            using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
            {
                return new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
            }
        }

        private static int RelaunchElevated(string root, string[] args)
        {
            ProcessStartInfo startInfo = new ProcessStartInfo();
            startInfo.FileName = Application.ExecutablePath;
            startInfo.Arguments = JoinArguments(args);
            startInfo.WorkingDirectory = root;
            // Shell execution is required for runas. The elevated launcher starts
            // Python separately with shell execution disabled and redirected I/O.
            startInfo.UseShellExecute = true;
            startInfo.Verb = "runas";

            using (Process elevated = Process.Start(startInfo))
            {
                if (elevated == null)
                {
                    throw new InvalidOperationException("The elevated launcher did not start.");
                }
                elevated.WaitForExit();
                return elevated.ExitCode;
            }
        }

        private static int RunPython(string python, string appDirectory, string script,
            string[] args, LauncherLog log)
        {
            List<string> pythonArguments = new List<string>();
            pythonArguments.Add("-u");
            pythonArguments.Add(script);
            pythonArguments.AddRange(args);

            ProcessStartInfo startInfo = new ProcessStartInfo();
            startInfo.FileName = python;
            startInfo.Arguments = JoinArguments(pythonArguments.ToArray());
            startInfo.WorkingDirectory = appDirectory;
            startInfo.UseShellExecute = false;
            startInfo.CreateNoWindow = true;
            startInfo.RedirectStandardOutput = true;
            startInfo.RedirectStandardError = true;
            startInfo.StandardOutputEncoding = new UTF8Encoding(false);
            startInfo.StandardErrorEncoding = new UTF8Encoding(false);
            ConfigureEnvironment(startInfo);

            using (Process child = new Process())
            {
                child.StartInfo = startInfo;
                child.OutputDataReceived += delegate(object sender, DataReceivedEventArgs output)
                {
                    if (output.Data != null)
                    {
                        log.Write("stdout", output.Data);
                    }
                };
                child.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs output)
                {
                    if (output.Data != null)
                    {
                        log.Write("stderr", output.Data);
                    }
                };

                if (!child.Start())
                {
                    throw new InvalidOperationException("The bundled Python process did not start.");
                }
                child.BeginOutputReadLine();
                child.BeginErrorReadLine();
                // The parameterless overload also drains asynchronous output
                // callbacks on .NET Framework 4 before the log is disposed.
                child.WaitForExit();
                return child.ExitCode;
            }
        }

        private static void ConfigureEnvironment(ProcessStartInfo startInfo)
        {
            List<string> remove = new List<string>();
            foreach (DictionaryEntry entry in startInfo.EnvironmentVariables)
            {
                string name = (string)entry.Key;
                if (String.Equals(name, "PYTHONHOME", StringComparison.OrdinalIgnoreCase) ||
                    String.Equals(name, "PYTHONPATH", StringComparison.OrdinalIgnoreCase) ||
                    name.StartsWith("PYAPPIFY_", StringComparison.OrdinalIgnoreCase))
                {
                    remove.Add(name);
                }
            }
            foreach (string name in remove)
            {
                startInfo.EnvironmentVariables.Remove(name);
            }
            startInfo.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
            startInfo.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            startInfo.EnvironmentVariables["OK_GF2_LOCAL_PACKAGE"] = "1";
        }

        private static string JoinArguments(string[] args)
        {
            StringBuilder commandLine = new StringBuilder();
            foreach (string argument in args)
            {
                if (commandLine.Length > 0)
                {
                    commandLine.Append(' ');
                }
                commandLine.Append(QuoteArgument(argument));
            }
            return commandLine.ToString();
        }

        private static string QuoteArgument(string argument)
        {
            // Windows CRT quoting: before a quote, escape each backslash twice
            // and the quote once; double trailing backslashes before our closing
            // quote. Quoting every argument also preserves empty strings.
            StringBuilder quoted = new StringBuilder();
            quoted.Append('"');
            int backslashes = 0;
            foreach (char character in argument)
            {
                if (character == '\\')
                {
                    backslashes++;
                    continue;
                }
                if (character == '"')
                {
                    quoted.Append('\\', backslashes * 2 + 1);
                    quoted.Append('"');
                }
                else
                {
                    quoted.Append('\\', backslashes);
                    quoted.Append(character);
                }
                backslashes = 0;
            }
            quoted.Append('\\', backslashes * 2);
            quoted.Append('"');
            return quoted.ToString();
        }

        private static int ReportFailure(string logPath, bool diagnostic, int exitCode, string message)
        {
            try
            {
                using (LauncherLog log = new LauncherLog(logPath))
                {
                    log.Write("launcher", message);
                }
            }
            catch (Exception)
            {
                // A missing/unwritable log directory must not turn diagnostics
                // into an interactive dialog or hide the nonzero exit code.
            }
            if (!diagnostic)
            {
                ShowFailure(message, logPath);
            }
            return exitCode;
        }

        private static void ShowFailure(string message, string logPath)
        {
            MessageBox.Show(message + Environment.NewLine + Environment.NewLine +
                "Launcher log: " + logPath, "ok-gf2", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }

        private sealed class LauncherLog : IDisposable
        {
            private readonly object sync = new object();
            private readonly StreamWriter writer;
            private bool writeFailed;

            internal LauncherLog(string path)
            {
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                FileStream stream = new FileStream(path, FileMode.Append, FileAccess.Write, FileShare.ReadWrite);
                writer = new StreamWriter(stream, new UTF8Encoding(false));
                writer.AutoFlush = true;
            }

            internal bool WriteFailed
            {
                get { lock (sync) { return writeFailed; } }
            }

            internal void Write(string source, string message)
            {
                lock (sync)
                {
                    try
                    {
                        writer.WriteLine(DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss.fffZ",
                            CultureInfo.InvariantCulture) + " [" + source + "] " + message);
                    }
                    catch (IOException)
                    {
                        writeFailed = true;
                    }
                    catch (UnauthorizedAccessException)
                    {
                        writeFailed = true;
                    }
                }
            }

            public void Dispose()
            {
                lock (sync)
                {
                    writer.Dispose();
                }
            }
        }
    }
}
