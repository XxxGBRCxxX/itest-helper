using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace ItestStudio.Services;

/// <summary>
/// 与 Python 后端通信：stdin 写一行 JSON 请求，stdout 读一行 JSON 应答/事件。
/// 后端负责浏览器自动化，前端只管界面。
/// </summary>
public sealed class AgentBridge : IDisposable
{
    private Process _proc;
    private int _seq;
    private readonly ConcurrentDictionary<int, TaskCompletionSource<JsonElement>> _pending = new();
    private readonly object _writeLock = new();

    public event Action<string> RawLine;
    public event Action<JsonElement> AgentEvent;
    public event Action<int> Exited;

    private readonly Queue<string> _stderrTail = new();

    public string StderrTail
    {
        get { lock (_stderrTail) return string.Join("\n", _stderrTail); }
    }

    private void PushStderr(string line)
    {
        lock (_stderrTail)
        {
            _stderrTail.Enqueue(line);
            while (_stderrTail.Count > 40) _stderrTail.Dequeue();
        }
    }

    public bool IsRunning => _proc is { HasExited: false };

    public static string FindPython()
    {
        foreach (var p in Candidates())
            if (File.Exists(p)) return p;
        return "python.exe";
    }

    private static IEnumerable<string> Candidates()
    {
        // 从发布目录一路往上找：任意一层里的 backend\.venv 都算（dist 里带的是 backend 代码，
        // 而虚拟环境通常留在仓库那一层的 backend\.venv）。
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        for (int i = 0; i < 8 && dir != null; i++, dir = dir.Parent)
        {
            yield return Path.Combine(dir.FullName, "backend", ".venv", "Scripts", "python.exe");
            yield return Path.Combine(dir.FullName, "backend", "python", "python.exe");
            yield return Path.Combine(dir.FullName, ".venv", "Scripts", "python.exe");
            foreach (var extra in new[] { "itest-gui", "itest-cli" })
                yield return Path.Combine(dir.FullName, extra, ".venv", "Scripts", "python.exe");
        }
    }

    public static string FindBackendDir()
    {
        var baseDir = AppContext.BaseDirectory;
        var local = Path.Combine(baseDir, "backend");
        if (File.Exists(Path.Combine(local, "agent.py"))) return local;
        var dev = FindRepoFile(baseDir, "agent.py");
        if (dev != null) return Path.GetDirectoryName(dev);
        return local;
    }

    private static string FindRepoFile(string start, string tail)
    {
        var dir = new DirectoryInfo(start);
        for (int i = 0; i < 6 && dir != null; i++, dir = dir.Parent)
        {
            var probe = tail == null ? Path.Combine(dir.FullName, "backend") : Path.Combine(dir.FullName, "backend", tail);
            if (tail == null)
            {
                if (File.Exists(Path.Combine(probe, "agent.py"))) return dir.FullName;
            }
            else if (File.Exists(probe)) return probe;
        }
        return null;
    }

    private static readonly Regex AnsiRe = new(@"\x1B\[[0-9;]*[A-Za-z]", RegexOptions.Compiled);

    private static string StripAnsi(string s) => AnsiRe.Replace(s, string.Empty);

    private static bool IsNoise(string line)
    {
        var l = line.ToLowerInvariant();
        if (l.Contains("husky_spider_utils") || l.Contains("urllib3.connectionpool")) return true;
        if (l.Contains("init_headers") || l.Contains("init_driver")) return true;
        return l.Contains("[debug]") && l.Contains("selenium_session");
    }

    public void Start(string pythonExe, string backendDir, string configJson, Action<string> log)
    {
        Stop();
        // 配置写在 backend\.tmp 里：%TEMP% 在部分受限进程/沙箱下不可写。
        var tmpDir = Path.Combine(backendDir, ".tmp");
        Directory.CreateDirectory(tmpDir);
        var cfgPath = Path.Combine(tmpDir, $"itest-config-{Environment.ProcessId}.json");
        File.WriteAllText(cfgPath, configJson, new UTF8Encoding(false));

        var psi = new ProcessStartInfo
        {
            FileName = pythonExe,
            Arguments = $"-u \"{Path.Combine(backendDir, "agent.py")}\" --config \"{cfgPath}\"",
            WorkingDirectory = backendDir,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        psi.Environment["PYTHONIOENCODING"] = "utf-8";
        psi.Environment["PYTHONUTF8"] = "1";
        psi.Environment["PYTHONUNBUFFERED"] = "1";
        psi.Environment["TEMP"] = Path.Combine(backendDir, ".tmp");
        psi.Environment["TMP"] = Path.Combine(backendDir, ".tmp");
        Directory.CreateDirectory(Path.Combine(backendDir, ".tmp"));

        log($"启动后端：{pythonExe}");
        _proc = new Process { StartInfo = psi, EnableRaisingEvents = true };
        _proc.OutputDataReceived += (_, e) => { if (e.Data != null) OnLine(e.Data); };
        _proc.ErrorDataReceived += (_, e) =>
        {
            if (string.IsNullOrWhiteSpace(e.Data)) return;
            var text = StripAnsi(e.Data);
            PushStderr(text);
            // 第三方库（husky_spider_utils / urllib3 / selenium）的调试行不进界面日志，只留在 stderr 尾巴里备查
            if (IsNoise(text)) return;
            RawLine?.Invoke(text);
        };
        _proc.Exited += (_, __) =>
        {
            int code = -1;
            try { code = _proc?.ExitCode ?? -1; } catch { }
            Exited?.Invoke(code);
        };
        _proc.Start();
        _proc.BeginOutputReadLine();
        _proc.BeginErrorReadLine();
    }

    private void OnLine(string line)
    {
        RawLine?.Invoke(line);
        JsonElement doc;
        try
        {
            doc = JsonDocument.Parse(line).RootElement.Clone();
        }
        catch
        {
            return;
        }
        if (doc.TryGetProperty("id", out var idEl) && idEl.TryGetInt32(out var id))
        {
            if (_pending.TryRemove(id, out var tcs)) tcs.TrySetResult(doc);
            return;
        }
        AgentEvent?.Invoke(doc);
    }

    public async Task<JsonElement> SendAsync(string cmd, object parameters = null, int timeoutMs = 600000)
    {
        if (!IsRunning)
        {
            var tail = StderrTail;
            throw new AgentException(tail.Length > 0
                ? "后端进程没起来或已退出：\n" + tail
                : "后端没在跑（先点「登录」或「刷新列表」启动它）");
        }
        var id = Interlocked.Increment(ref _seq);
        var tcs = new TaskCompletionSource<JsonElement>(TaskCreationOptions.RunContinuationsAsynchronously);
        _pending[id] = tcs;

        var payload = JsonSerializer.Serialize(new { id, cmd, @params = parameters ?? new { } },
            new JsonSerializerOptions { Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping });
        lock (_writeLock)
        {
            _proc.StandardInput.WriteLine(payload);
            _proc.StandardInput.Flush();
        }

        using var cts = new CancellationTokenSource(timeoutMs);
        try
        {
            var done = await Task.WhenAny(tcs.Task, Task.Delay(Timeout.Infinite, cts.Token)).ConfigureAwait(false);
            if (done != tcs.Task)
            {
                _pending.TryRemove(id, out _);
                throw new TimeoutException($"指令 {cmd} 超时（{timeoutMs / 1000} 秒）");
            }
            var res = await tcs.Task.ConfigureAwait(false);
            if (res.TryGetProperty("ok", out var ok) && ok.ValueKind == JsonValueKind.True)
                return res.TryGetProperty("data", out var data) ? data : default;
            var err = res.TryGetProperty("error", out var e2) ? e2.GetString() : "未知错误";
            throw new AgentException(err ?? "未知错误");
        }
        catch (OperationCanceledException)
        {
            _pending.TryRemove(id, out _);
            throw new TimeoutException($"指令 {cmd} 超时");
        }
    }

    public void Stop()
    {
        if (_proc == null) return;
        try
        {
            if (!_proc.HasExited)
            {
                _proc.StandardInput.WriteLine("{\"id\":0,\"cmd\":\"close\"}");
                _proc.StandardInput.Flush();
                if (!_proc.WaitForExit(2500)) _proc.Kill(true);
            }
        }
        catch { /* 关不干净也不拦退出 */ }
        finally
        {
            _proc.Dispose();
            _proc = null;
        }
        foreach (var kv in _pending) kv.Value.TrySetCanceled();
        _pending.Clear();
    }

    public void Dispose() => Stop();
}

public sealed class AgentException : Exception
{
    public AgentException(string message) : base(message) { }
}
