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
/// <summary>
/// 直接转发的进度：不经过 SynchronizationContext。<c>--setup</c> 里主线程被
/// GetResult() 占着，用 Progress&lt;T&gt; 的话回调全排在 Dispatcher 队列里、一句都打不出来。
/// </summary>
public sealed class DirectProgress : IProgress<string>
{
    private readonly Action<string> _write;
    public DirectProgress(Action<string> write) => _write = write;
    public void Report(string value) => _write(value);
}

public sealed class RuntimeSetup
{
    // 与 backend/requirements.txt 一一对应；可选包（faster-whisper）不在这里，缺了也能跑。
    private static readonly string[] RequiredProbe =
    {
        "selenium", "openai", "parsel", "vosk", "husky_spider_utils", "requests", "loguru"
    };

    private static readonly string[] Mirrors =
    {
        "https://mirrors.aliyun.com/pypi/simple",
        "https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple",
        "https://pypi.org/simple"
    };

    // 上一次安装失败的时间与原因：进程内共享，防止"每点一次登录就重跑 9 分钟"。
    private const int CooldownSeconds = 600;
    private static DateTime _failedAt = DateTime.MinValue;
    private static string _failedWhy = "";
    private static bool _loadedFromDisk;

    /// <summary>失败记录存这里：进程重启后仍然记得上一次为什么没装上。</summary>
    private static string FailStampPath => Path.Combine(AppConfig.Dir, "setup-fail.txt");

    private static void LoadFailureOnce()
    {
        if (_loadedFromDisk) return;
        _loadedFromDisk = true;
        try
        {
            if (!File.Exists(FailStampPath)) return;
            var text = File.ReadAllText(FailStampPath).Trim();
            var sp = text.IndexOf('|');
            if (sp <= 0) return;
            if (!long.TryParse(text[..sp], out var epoch)) return;
            var at = DateTimeOffset.FromUnixTimeSeconds(epoch).UtcDateTime;
            if (DateTime.UtcNow - at > TimeSpan.FromDays(1)) return;
            if (at > _failedAt)
            {
                _failedAt = at;
                _failedWhy = text[(sp + 1)..];
            }
        }
        catch
        {
            // 读不出来就当作没有记录
        }
    }

    private static void RememberFailure(string why)
    {
        _failedAt = DateTime.UtcNow;
        _failedWhy = Shorten(why, 200);
        try
        {
            Directory.CreateDirectory(AppConfig.Dir);
            File.WriteAllText(FailStampPath,
                $"{new DateTimeOffset(DateTime.UtcNow).ToUnixTimeSeconds()}|{_failedWhy}");
        }
        catch
        {
            // 写不进去只影响下次启动的提示，不影响本次报错
        }
    }

    private static void ClearFailure()
    {
        _failedAt = DateTime.MinValue;
        _failedWhy = "";
        try
        {
            if (File.Exists(FailStampPath)) File.Delete(FailStampPath);
        }
        catch
        {
            // 删不掉下次启动会多提示一次，无害
        }
    }

    /// <summary>换源解决不了、换多少次都一样的错误 —— 见到就直接停下说人话。</summary>
    private static readonly string[] FatalMarkers =
    {
        "requires Python",
        "requires a newer version of Python",
        "Microsoft Visual C++",
        "Could not build wheels",
        "error in ",
        "not a supported wheel"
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
    /// <param name="force">用户主动点「装依赖」时传 true：跳过失败冷却，立刻重来一次。</param>
    public async Task<string> EnsureAsync(IProgress<string> progress, CancellationToken ct, bool force = false)
    {
        var ready = ReadyPython();
        if (ready != null) return ready;

        // 冷却：自动流程（启动自检、点登录时的兜底）不许在失败后反复整轮重装。
        LoadFailureOnce();
        if (!force && DateTime.UtcNow - _failedAt < TimeSpan.FromSeconds(CooldownSeconds))
        {
            var left = CooldownSeconds - (DateTime.UtcNow - _failedAt).TotalSeconds;
            var mins = Math.Max(1, (int)Math.Ceiling(left / 60.0));
            throw new RuntimeSetupException(
                $"上一次装依赖没成功（{_failedWhy}）。{mins} 分钟内不再自动重试 —— " +
                "点「装依赖」可以立刻再来一次，装完把日志发我可以继续查。");
        }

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

    /// <summary>单个源最多等这么久，超时就换下一个（防止某个包在本地编译卡死整晚）。</summary>
    private static readonly TimeSpan MirrorTimeout = TimeSpan.FromMinutes(20);

    private async Task InstallDepsAsync(IProgress<string> progress, CancellationToken ct)
    {
        var req = Path.Combine(BackendDir, "requirements.txt");
        if (!File.Exists(req)) throw new RuntimeSetupException($"找不到依赖清单：{req}");

        progress.Report("正在下载核心依赖（约 30 个包，慢的话换个网络）…");
        string lastWhy = "三个源都不行";
        foreach (var mirror in Mirrors)
        {
            ct.ThrowIfCancellationRequested();

            // 1) 先把构建后端装好（两个小轮子），后面遇到只有源码包的依赖可以几秒内编完。
            await InstallBuildBackendAsync(mirror, progress, ct).ConfigureAwait(false);

            // 2) 正常装：不另建构建环境。
            var (ok, why) = await PipTryAsync(req, mirror, isolateBuild: false, progress, ct).ConfigureAwait(false);
            if (!ok && !IsFatal(why) && NeedsIsolation(why))
            {
                // 这个包用别的构建后端（maturin/flit/poetry…），只能交回 pip 自己建环境。
                progress.Report($"{HostOf(mirror)} 有个包需要独立的构建环境，再试一次…");
                (ok, why) = await PipTryAsync(req, mirror, isolateBuild: true, progress, ct).ConfigureAwait(false);
            }

            if (ok && DepsInstalled(VenvPython))
            {
                progress.Report("核心依赖装好了");
                ClearFailure();
                await InstallOptionalAsync(progress, mirror, ct).ConfigureAwait(false);
                return;
            }

            lastWhy = why;
            if (IsFatal(why))
            {
                // 换源治不了：Python 版本 / 编译器这类问题，换三个源都是同一个报错。
                RememberFailure(why);
                throw new RuntimeSetupException($"依赖装不上，换源也没用：{why}");
            }
            progress.Report($"{HostOf(mirror)} 这个源没装完（{Shorten(why, 120)}），换下一个源…");
        }

        RememberFailure(lastWhy);
        throw new RuntimeSetupException($"依赖没装上：{lastWhy}");
    }

    private static bool NeedsIsolation(string why) =>
        why.Contains("build backend", StringComparison.OrdinalIgnoreCase) ||
        why.Contains("maturin", StringComparison.OrdinalIgnoreCase) ||
        why.Contains("flit", StringComparison.OrdinalIgnoreCase) ||
        why.Contains("poetry", StringComparison.OrdinalIgnoreCase) ||
        why.Contains("no-build-isolation", StringComparison.OrdinalIgnoreCase) ||
        why.Contains("BackendUnavailable", StringComparison.OrdinalIgnoreCase);

    /// <summary>装 setuptools + wheel：源码包的构建后端提前备好，省掉每次联网建环境。</summary>
    private async Task InstallBuildBackendAsync(string mirror, IProgress<string> progress, CancellationToken ct)
    {
        var args = new[]
        {
            "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check",
            "--only-binary=:all:", "--timeout", "30", "--retries", "1",
            "-i", mirror, "setuptools", "wheel"
        };
        try
        {
            var (code, tail) = await RunAsync(VenvPython, args, null, ct).ConfigureAwait(false);
            if (code != 0)
                progress.Report($"构建工具没装上（{Shorten(FirstError(tail) ?? $"退出码 {code}", 100)}），继续试");
        }
        catch (OperationCanceledException)
        {
            throw;
        }
        catch (Exception ex)
        {
            progress.Report($"构建工具跳过：{Shorten(ex.Message, 100)}");
        }
    }

    /// <summary>对一个源跑一次 pip。返回是否成功，以及失败时最有信息量的那一行。</summary>
    private async Task<(bool ok, string why)> PipTryAsync(
        string req, string mirror, bool isolateBuild, IProgress<string> progress, CancellationToken ct)
    {
        var args = new List<string>
        {
            "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check",
            "--timeout", "30", "--retries", "1", "-r", req, "-i", mirror
        };
        // 默认不让 pip 另建一个"构建环境"（那一步要联网再装一套 setuptools，慢且常失败）。
        // 少数包需要专用后端时，下面的兜底会再用隔离跑一遍。
        if (!isolateBuild) args.Add("--no-build-isolation");

        var done = 0;
        var counting = new DirectProgress(line =>
        {
            if (line.StartsWith("Collecting ", StringComparison.Ordinal) ||
                line.StartsWith("Downloading ", StringComparison.Ordinal))
            {
                done++;
                progress.Report($"装依赖 {done} 个… {Shorten(line)}");
            }
            else if (IsErrorLine(line))
            {
                // 真错误当场上屏，不再等三个源跑完才在最后一行露出来。
                progress.Report($"pip：{Shorten(line, 150)}");
            }
        });

        using var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        cts.CancelAfter(MirrorTimeout);
        try
        {
            var (code, tail) = await RunAsync(VenvPython, args.ToArray(), counting, cts.Token)
                .ConfigureAwait(false);
            if (code == 0) return (DepsInstalled(VenvPython), "依赖装了但 import 仍然缺包");
            return (false, FirstError(tail) ?? $"退出码 {code}，没有错误正文");
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested)
        {
            return (false, $"超时（{MirrorTimeout.TotalMinutes:0} 分钟没装完，可能卡在本地编译）");
        }
    }

    /// <summary>可选包：装不上只提示，不影响运行环境就绪。</summary>
    private async Task InstallOptionalAsync(IProgress<string> progress, string mirror, CancellationToken ct)
    {
        var opt = Path.Combine(BackendDir, "requirements-optional.txt");
        if (!File.Exists(opt)) return;
        try
        {
            progress.Report("顺便装可选包 faster-whisper（转写更准，装不上就用 vosk）…");
            var args = new[]
            {
                "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check",
                "--timeout", "30", "--retries", "1", "-r", opt, "-i", mirror
            };
            var (code, tail) = await RunAsync(VenvPython, args, null, ct).ConfigureAwait(false);
            progress.Report(code == 0
                ? "可选包装好了"
                : $"可选包没装上（{Shorten(FirstError(tail) ?? $"退出码 {code}", 100)}），听力转写用 vosk");
        }
        catch (OperationCanceledException)
        {
            throw;
        }
        catch (Exception ex)
        {
            progress.Report($"可选包跳过：{Shorten(ex.Message, 100)}");
        }
    }

    private static bool IsErrorLine(string line)
    {
        var t = line.TrimStart();
        return t.StartsWith("ERROR:", StringComparison.OrdinalIgnoreCase) ||
               t.StartsWith("error:", StringComparison.OrdinalIgnoreCase) ||
               t.Contains(" failed", StringComparison.OrdinalIgnoreCase) &&
               t.Contains("building wheel", StringComparison.OrdinalIgnoreCase);
    }

    private static bool IsFatal(string why) =>
        FatalMarkers.Any(m => why.Contains(m, StringComparison.OrdinalIgnoreCase));

    /// <summary>从 pip 输出尾段挑出最有信息量的那一行错误。</summary>
    private static string? FirstError(string tail)
    {
        if (string.IsNullOrWhiteSpace(tail)) return null;
        var lines = tail.Split('\n')
            .Select(l => l.TrimEnd('\r').Trim())
            .Where(l => l.Length > 0)
            .ToList();

        var err = lines.LastOrDefault(l => l.StartsWith("ERROR:", StringComparison.OrdinalIgnoreCase));
        if (err == null)
            err = lines.LastOrDefault(l => l.Contains("error:", StringComparison.OrdinalIgnoreCase));
        if (err == null)
            err = lines.LastOrDefault(l => l.Contains("No matching distribution", StringComparison.OrdinalIgnoreCase));
        if (err != null) return Shorten(err, 400);

        // 没有 ERROR 行时，PEP 668 / 网络类提示常在最后几行。
        var last = lines.LastOrDefault(l => !l.StartsWith("See ", StringComparison.Ordinal) &&
                                            !l.StartsWith("note:", StringComparison.OrdinalIgnoreCase));
        return last == null ? null : Shorten(last, 400);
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
        string exe, string[] args, IProgress<string>? log, CancellationToken ct)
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
            log?.Report(line);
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

    private static string Shorten(string line, int max = 60) =>
        line.Length <= max ? line : line[..max] + "…";
}

public sealed class RuntimeSetupException : Exception
{
    public RuntimeSetupException(string message) : base(message)
    {
    }
}
