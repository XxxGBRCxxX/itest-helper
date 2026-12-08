using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace ItestStudio.Services;

/// <summary>
/// 运行环境自举：找 Python → 没有就静默装一个 → 建 venv → 装 requirements。
/// 全程把输出回吐给界面日志，出错只抛带人话的 RuntimeSetupException。
/// </summary>
public sealed class RuntimeSetup
{
    private static readonly string[] RequiredProbe =
    {
        "selenium", "openai", "loguru", "pydub", "vosk", "parsel", "requests", "webdriver_manager"
    };

    private static readonly string[] Mirrors =
    {
        "https://mirrors.aliyun.com/pypi/simple",
        "https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple",
        "https://pypi.org/simple"
    };

    private static readonly string[] PythonUrls =
    {
        "https://mirrors.aliyun.com/python-release/windows/python-3.12.10-amd64.exe",
        "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe"
    };

    public string BackendDir { get; }
    private readonly Action<string, string> _log;

    public RuntimeSetup(string backendDir, Action<string, string> log)
    {
        BackendDir = backendDir;
        _log = log;
    }

    public string VenvPython => Path.Combine(BackendDir, ".venv", "Scripts", "python.exe");

    public bool HasVenv => File.Exists(VenvPython);

    /// <summary>已装依赖的可运行解释器；没有就返回 null（调用方决定是否自举）。</summary>
    public string? ReadyPython()
    {
        if (HasVenv && DepsInstalled(VenvPython)) return VenvPython;
        return null;
    }

    /// <summary>整条自举流水线。返回可用的解释器路径。</summary>
    public async Task<string> EnsureAsync(IProgress<string> progress, CancellationToken ct)
    {
        var ready = ReadyPython();
        if (ready != null) return ready;

        var systemPython = FindSystemPython();
        if (systemPython == null)
        {
            progress.Report("没找到 Python，正在自动下载官方安装包…");
            systemPython = await InstallPythonAsync(progress, ct).ConfigureAwait(false);
            if (systemPython == null)
                throw new RuntimeSetupException(
                    "自动安装 Python 没成功。请手动装一个 3.10 以上版本（安装时勾选 Add python.exe to PATH），装完点「装依赖」重试。");
            progress.Report($"Python 装好了：{systemPython}");
        }

        if (!HasVenv)
        {
            progress.Report("正在创建虚拟环境 backend\\.venv（第一次要一两分钟）…");
            var (code, tail) = await RunAsync(systemPython,
                new[] { "-m", "venv", Path.Combine(BackendDir, ".venv") }, progress, ct).ConfigureAwait(false);
            if (code != 0 || !HasVenv)
                throw new RuntimeSetupException($"创建虚拟环境失败（退出码 {code}）。{tail}");
        }

        if (!DepsInstalled(VenvPython))
            await InstallDepsAsync(progress, ct).ConfigureAwait(false);

        if (!DepsInstalled(VenvPython))
            throw new RuntimeSetupException("依赖装完还是缺包，请把上面日志发我。");
        progress.Report("运行环境就绪");
        return VenvPython;
    }

    private async Task InstallDepsAsync(IProgress<string> progress, CancellationToken ct)
    {
        var req = Path.Combine(BackendDir, "requirements.txt");
        if (!File.Exists(req)) throw new RuntimeSetupException($"找不到依赖清单：{req}");

        progress.Report("正在下载依赖（第一次约 40 个包，慢的话换个网络）…");
        string lastTail = "";
        foreach (var mirror in Mirrors)
        {
            ct.ThrowIfCancellationRequested();
            var args = new[]
            {
                "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check",
                "--timeout", "30", "--retries", "2", "-r", req, "-i", mirror
            };
            var done = 0;
            var counting = new Progress<string>(line =>
            {
                if (line.StartsWith("Collecting ", StringComparison.Ordinal) ||
                    line.StartsWith("Downloading ", StringComparison.Ordinal))
                {
                    done++;
                    progress.Report($"装依赖 {done} 个… {Shorten(line)}");
                }
            });
            var (code, tail) = await RunAsync(VenvPython, args, counting, ct).ConfigureAwait(false);
            lastTail = tail;
            if (code == 0 && DepsInstalled(VenvPython))
            {
                progress.Report("依赖装好了");
                return;
            }
            progress.Report($"{HostOf(mirror)} 这个源没装完（退出码 {code}），换下一个源…");
        }
        throw new RuntimeSetupException($"依赖没装上。{lastTail}");
    }

    private async Task<string?> InstallPythonAsync(IProgress<string> progress, CancellationToken ct)
    {
        var tmp = Path.Combine(BackendDir, ".tmp");
        Directory.CreateDirectory(tmp);
        var installer = Path.Combine(tmp, "python-setup.exe");

        using var http = new HttpClient { Timeout = TimeSpan.FromMinutes(10) };
        foreach (var url in PythonUrls)
        {
            try
            {
                progress.Report($"下载 {HostOf(url)} …");
                using var resp = await http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, ct)
                    .ConfigureAwait(false);
                resp.EnsureSuccessStatusCode();
                var total = resp.Content.Headers.ContentLength ?? 0;
                await using (var src = await resp.Content.ReadAsStreamAsync(ct).ConfigureAwait(false))
                await using (var dst = File.Create(installer))
                {
                    var buf = new byte[81920];
                    long got = 0;
                    int read;
                    while ((read = await src.ReadAsync(buf, ct).ConfigureAwait(false)) > 0)
                    {
                        await dst.WriteAsync(buf.AsMemory(0, read), ct).ConfigureAwait(false);
                        got += read;
                        if (total > 0)
                            progress.Report($"下载 Python 安装包 {got * 100 / total}%（{got / 1048576} MB / {total / 1048576} MB）");
                    }
                }
                break;
            }
            catch (OperationCanceledException)
            {
                throw;
            }
            catch (Exception ex)
            {
                progress.Report($"这个源没下下来（{ex.GetType().Name}），换下一个…");
                TryDelete(installer);
            }
        }
        if (!File.Exists(installer)) return null;

        progress.Report("正在静默安装 Python（约 1 分钟，装到当前用户）…");
        var quiet = new[] { "/quiet", "InstallAllUsers=0", "PrependPath=1", "Include_pip=1", "Include_test=0" };
        var (code, _) = await RunAsync(installer, quiet, progress, ct).ConfigureAwait(false);
        progress.Report($"安装程序退出码 {code}，重新查找 Python…");

        for (var i = 0; i < 10; i++)
        {
            var found = FindSystemPython();
            if (found != null) return found;
            await Task.Delay(1500, ct).ConfigureAwait(false);
        }
        return null;
    }

    public string? FindSystemPython()
    {
        foreach (var candidate in new[]
                 {
                     Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                         "Programs", "Python", "Python312", "python.exe"),
                     Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                         "Programs", "Python", "Python313", "python.exe"),
                     Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                         "Programs", "Python", "Python311", "python.exe"),
                 })
            if (File.Exists(candidate) && Probes(candidate)) return candidate;

        var py = Probe("py.exe", new[] { "-3", "-c", "import sys;print(sys.executable)" });
        if (py != null) return py;
        var plain = Probe("python.exe", new[] { "-c", "import sys;print(sys.executable)" });
        return plain;
    }

    private string? Probe(string exe, string[] args)
    {
        try
        {
            var psi = new ProcessStartInfo(exe)
            {
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                UseShellExecute = false,
                CreateNoWindow = true
            };
            foreach (var a in args) psi.ArgumentList.Add(a);
            using var p = Process.Start(psi);
            if (p == null) return null;
            var stdout = p.StandardOutput.ReadToEnd().Trim();
            p.StandardError.ReadToEnd();
            if (!p.WaitForExit(15000) || p.ExitCode != 0) return null;
            var line = stdout.Split('\n').Select(x => x.Trim()).LastOrDefault(x => x.Length > 0);
            return line != null && File.Exists(line) ? line : null;
        }
        catch
        {
            return null;
        }
    }

    private bool Probes(string python) => Probe(python, new[] { "--version" }) != null || File.Exists(python);

    /// <summary>解释器能 import 全部依赖才算装好，不靠文件夹是否存在判断。</summary>
    public bool DepsInstalled(string python)
    {
        if (!File.Exists(python)) return false;
        var code = "import importlib.util, sys\n" +
                   "miss=[m for m in ['" + string.Join("','", RequiredProbe) + "'] if importlib.util.find_spec(m) is None]\n" +
                   "print('|'.join(miss)); sys.exit(0 if not miss else 3)\n";
        try
        {
            var psi = new ProcessStartInfo(python)
            {
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                UseShellExecute = false,
                CreateNoWindow = true
            };
            psi.ArgumentList.Add("-c");
            psi.ArgumentList.Add(code);
            using var p = Process.Start(psi);
            if (p == null) return false;
            p.StandardOutput.ReadToEnd();
            p.StandardError.ReadToEnd();
            return p.WaitForExit(60000) && p.ExitCode == 0;
        }
        catch
        {
            return false;
        }
    }

    private static async Task<(int code, string tail)> RunAsync(
        string exe, string[] args, IProgress<string> log, CancellationToken ct)
    {
        var psi = new ProcessStartInfo(exe)
        {
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
            CreateNoWindow = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        foreach (var a in args) psi.ArgumentList.Add(a);
        psi.Environment["PYTHONIOENCODING"] = "utf-8";
        psi.Environment["PYTHONUTF8"] = "1";

        using var p = new Process { StartInfo = psi };
        var tail = new StringBuilder();
        var gate = new object();
        void Take(string? line)
        {
            if (string.IsNullOrWhiteSpace(line)) return;
            lock (gate)
            {
                tail.AppendLine(line);
                if (tail.Length > 4000) tail.Remove(0, tail.Length - 4000);
            }
            log.Report(line);
        }

        p.OutputDataReceived += (_, e) => Take(e.Data);
        p.ErrorDataReceived += (_, e) => Take(e.Data);
        p.Start();
        p.BeginOutputReadLine();
        p.BeginErrorReadLine();

        using var reg = ct.Register(() => TryKill(p));
        await p.WaitForExitAsync(ct).ConfigureAwait(false);
        lock (gate) return (p.ExitCode, tail.ToString());
    }

    private static void TryKill(Process p)
    {
        try
        {
            if (!p.HasExited) p.Kill(true);
        }
        catch
        {
            // 已经退了
        }
    }

    private static void TryDelete(string path)
    {
        try
        {
            if (File.Exists(path)) File.Delete(path);
        }
        catch
        {
            // 删不掉就算了
        }
    }

    private static string HostOf(string url) => Uri.TryCreate(url, UriKind.Absolute, out var u) ? u.Host : url;

    private static string Shorten(string line) => line.Length <= 60 ? line : line[..60] + "…";
}

public sealed class RuntimeSetupException : Exception
{
    public RuntimeSetupException(string message) : base(message)
    {
    }
}
