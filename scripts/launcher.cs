using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("BGI Compass")]
[assembly: System.Reflection.AssemblyProduct("BGI Compass")]

internal static class Launcher
{
    private static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;

    private static string Required(string relative)
    {
        string path = Path.Combine(Root, relative);
        if (!File.Exists(path))
            throw new FileNotFoundException("缺少文件 " + relative + "。\n请重新完整解压 BGI Compass，并保留原有目录结构。");
        return path;
    }

#if !PORTABLE
    private static string FindOnPath(string name)
    {
        foreach (string entry in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';'))
        {
            string dir = entry.Trim().Trim('"');
            if (!Path.IsPathRooted(dir)) continue;
            string file = Path.Combine(dir, name);
            if (File.Exists(file)) return file;
        }
        throw new FileNotFoundException("未在 PATH 中找到 " + name + "。\n请安装 Python 3.11+ 和 Node.js 22+，并添加到 PATH。");
    }
#endif

    // Windows doubles backslashes before a closing quote or an escaped literal quote.
    private static void AppendArgument(StringBuilder line, string value)
    {
        line.Append(" \"");
        int slashes = 0;
        foreach (char c in value)
        {
            if (c == '\\') { slashes++; continue; }
            line.Append('\\', c == '"' ? 2 * slashes + 1 : slashes).Append(c);
            slashes = 0;
        }
        line.Append('\\', 2 * slashes).Append('"');
    }

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            string interpreter = args.Length == 0 ? "pythonw.exe" : "python.exe";
            string python, node;
#if !PORTABLE
            if (!Directory.Exists(Path.Combine(Root, "runtime")))
            {
                python = FindOnPath(interpreter);
                node = FindOnPath("node.exe");
            }
            else
#endif
            {
                node = Required(@"runtime\node\node.exe");
                python = Required(@"runtime\python\" + interpreter);
                Required(@"runtime\python\python313.dll");
                Required(@"runtime\python\python313.zip");
                Required(@"runtime\python\python313._pth");
            }

            string script = "desktop.py";
            string arguments = script;
            int first = 0;
#if !PORTABLE
            if (args.Length > 0 && args[0].Equals("--tk", StringComparison.OrdinalIgnoreCase))
            {
                script = @"src\app.py";
                arguments = "-m src.app";
                first = 1;
            }
#endif
            Required(script);
            var line = new StringBuilder("-B -X utf8 ").Append(arguments);
            for (int i = first; i < args.Length; i++) AppendArgument(line, args[i]);

            var start = new ProcessStartInfo(python, line.ToString()) {
                WorkingDirectory = Root, UseShellExecute = false, CreateNoWindow = true
            };
            var env = start.EnvironmentVariables;
            string path = env["PATH"];
            env["PATH"] = Path.GetDirectoryName(node) + (String.IsNullOrEmpty(path) ? "" : ";" + path);
            env.Remove("NODE_OPTIONS");
            env.Remove("NODE_PATH");
            using (Process child = Process.Start(start))
            {
                if (args.Length == 0) return 0;
                child.WaitForExit();
                return child.ExitCode;
            }
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "BGI Compass 启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
