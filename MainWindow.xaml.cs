using System;
using System.Collections.Generic;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Input;
using System.Windows.Media;
using System.Threading;
using ItestStudio.Services;

namespace ItestStudio;

public partial class MainWindow : Window
{
    private readonly AgentBridge _bridge = new();
    private readonly AppConfig _cfg;
    private readonly RuntimeSetup _setup;
    private readonly Brush _good = new SolidColorBrush(Color.FromRgb(0x43, 0xD1, 0x9E));
    private readonly Brush _warn = new SolidColorBrush(Color.FromRgb(0xF5, 0xB5, 0x44));
    private readonly Brush _bad = new SolidColorBrush(Color.FromRgb(0xF0, 0x6A, 0x6A));
    private readonly Brush _dim = new SolidColorBrush(Color.FromRgb(0x9A, 0xA4, 0xBC));
    private readonly Brush _plain = new SolidColorBrush(Color.FromRgb(0xC8, 0xD0, 0xE2));

    public MainWindow()
    {
        InitializeComponent();
        _cfg = AppConfig.Load();
        BindConfig();
        _bridge.RawLine += line => Dispatcher.Invoke(() => { if (line.StartsWith("[stderr]")) AppendLog(line, "muted"); });
        _bridge.AgentEvent += OnAgentEvent;
        _bridge.Exited += code => Dispatcher.Invoke(() =>
            AppendLog($"后端进程退出（代码 {code}）", code == 0 ? "muted" : "error"));
        Closing += (_, _) =>
        {
            CaptureConfig(silent: true);   // 改完直接关窗口也不丢
            _bridge.Dispose();
        };
        _setup = new RuntimeSetup(AgentBridge.FindBackendDir(),
            (msg, kind) => Dispatcher.Invoke(() => AppendLog(msg, kind)));
        AppendLog("iTEST Studio 2.0 就绪。先填账号与模型 Key，再点「登录」。", "info");
        Loaded += async (_, _) => await AutoPrepareAsync();
    }

    /// <summary>启动时静默检查运行环境：缺 Python 或依赖就自己装，装的时候日志有进度。</summary>
    private async Task AutoPrepareAsync()
    {
        var ready = await Task.Run(() => _setup.ReadyPython());
        if (ready != null)
        {
            AppendLog("运行环境就绪", "muted");
            return;
        }
        TxtStatus.Text = "装运行环境…";
        try
        {
            var python = await _setup.EnsureAsync(new Progress<string>(m => AppendLog(m, "muted")),
                CancellationToken.None);
            AppendLog($"运行环境就绪：{python}", "success");
            TxtStatus.Text = "就绪";
        }
        catch (RuntimeSetupException ex)
        {
            AppendLog(ex.Message, "error");
            TxtStatus.Text = "环境没装好";
        }
        catch (Exception ex)
        {
            AppendLog($"装运行环境出错：{ex.Message}", "error");
            TxtStatus.Text = "环境没装好";
        }
    }

    private void BindConfig()
    {
        TxtUser.Text = _cfg.Username;
        PwdPass.Password = _cfg.Password;
        TxtBaseUrl.Text = _cfg.BaseUrl;
        TxtModel.Text = _cfg.Model;
        PwdKey.Password = _cfg.ApiKey;
        ChkAutoSubmit.IsChecked = _cfg.AutoSubmit;
        ChkHeadless.IsChecked = _cfg.Headless;
        RbEdge.IsChecked = !_cfg.DriverType.StartsWith("chrome", StringComparison.OrdinalIgnoreCase);
        RbChrome.IsChecked = _cfg.DriverType.StartsWith("chrome", StringComparison.OrdinalIgnoreCase);
        TxtPaperCount.Text = "还没读取";
    }

    private bool CaptureConfig(bool silent = false)
    {
        var ok = true;
        _cfg.Username = TxtUser.Text.Trim();
        _cfg.Password = PwdPass.Password;
        _cfg.BaseUrl = string.IsNullOrWhiteSpace(TxtBaseUrl.Text) ? "https://api.deepseek.com/v1" : TxtBaseUrl.Text.Trim();
        _cfg.Model = string.IsNullOrWhiteSpace(TxtModel.Text) ? "deepseek-chat" : TxtModel.Text.Trim();
        _cfg.ApiKey = PwdKey.Password.Trim();
        _cfg.AutoSubmit = ChkAutoSubmit.IsChecked == true;
        _cfg.Headless = ChkHeadless.IsChecked == true;
        _cfg.DriverType = RbChrome.IsChecked == true ? "chrome" : "edge";
        var saved = _cfg.Save(out var err);
        ok = saved;
        if (!saved)
            AppendLog($"配置没存下来：{err}", "warning");
        else if (!silent)
            AppendLog("配置已保存", "muted");
        return ok;
    }

    /// <summary>界面/后端自报的版本号：从程序集读，别再写死一份。</summary>
    private static string AppVersion =>
        typeof(MainWindow).Assembly.GetName().Version is { } v
            ? $"{v.Major}.{v.Minor}.{Math.Max(0, v.Build)}"
            : "2.0.0";

    private string ConfigJson() => JsonSerializer.Serialize(new
    {
        username = _cfg.Username,
        password = _cfg.Password,
        api_key = _cfg.ApiKey,
        model = _cfg.Model,
        base_url = _cfg.BaseUrl,
        driver_type = _cfg.DriverType,
        headless = _cfg.Headless,
        version = AppVersion
    }, new JsonSerializerOptions { Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping });

    private async Task EnsureBackendAsync()
    {
        if (_bridge.IsRunning) return;
        var python = await Task.Run(() => _setup.ReadyPython());
        if (python == null)
        {
            TxtStatus.Text = "装运行环境…";
            try
            {
                python = await _setup.EnsureAsync(new Progress<string>(m => AppendLog(m, "muted")),
                    CancellationToken.None);
            }
            catch (RuntimeSetupException ex)
            {
                TxtStatus.Text = "环境没装好";
                throw new InvalidOperationException(ex.Message, ex);
            }
            AppendLog("运行环境就绪", "success");
            TxtStatus.Text = "就绪";
        }
        _bridge.Start(python, _setup.BackendDir, ConfigJson(), m => AppendLog(m, "muted"));
    }

    // ---------------------------------------------------------------- 事件

    private void OnAgentEvent(JsonElement ev)
    {
        Dispatcher.Invoke(() =>
        {
            var kind = ev.TryGetProperty("event", out var k) ? k.GetString() : "";
            switch (kind)
            {
                case "log":
                    AppendLog(ev.GetProperty("msg").GetString() ?? "",
                              ev.TryGetProperty("level", out var lv) ? lv.GetString() : "info");
                    break;
                case "progress":
                    UpdateProgress(ev);
                    break;
                case "ready":
                    AppendLog("后端已就绪", "muted");
                    break;
            }
        });
    }

    private void UpdateProgress(JsonElement ev)
    {
        int page = ev.TryGetProperty("page", out var p) ? p.GetInt32() : 0;
        int total = ev.TryGetProperty("total", out var t) ? t.GetInt32() : 0;
        string phase = ev.TryGetProperty("phase", out var ph) ? ph.GetString() : "";
        if (total > 0)
        {
            Bar.Maximum = total;
            Bar.Value = Math.Min(page, total);
            TxtStatus.Text = phase switch
            {
                "goto" => $"第 {page}/{total} 页",
                "read" => $"第 {page}/{total} 页 · 读题",
                "fill" => $"第 {page}/{total} 页 · 写入",
                "done" => "作答完成",
                _ => $"{page}/{total}"
            };
        }
    }

    private void AppendLog(string msg, string level = "info")
    {
        if (string.IsNullOrWhiteSpace(msg)) return;
        var brush = level switch
        {
            "success" => _good,
            "warning" => _warn,
            "error" => _bad,
            "muted" => new SolidColorBrush(Color.FromRgb(0x5C, 0x66, 0x80)),
            _ => _plain
        };
        var p = new Paragraph(new Run($"{DateTime.Now:HH:mm:ss}  {msg}") { Foreground = brush })
        {
            Margin = new Thickness(0, 0, 0, 2)
        };
        TxtLog.Document.Blocks.Add(p);
        while (TxtLog.Document.Blocks.Count > 600)
            TxtLog.Document.Blocks.Remove(TxtLog.Document.Blocks.FirstBlock);
        TxtLog.ScrollToEnd();
    }

    // ---------------------------------------------------------------- 按钮

    private async void BtnLogin_Click(object sender, RoutedEventArgs e)
    {
        CaptureConfig();
        if (string.IsNullOrWhiteSpace(_cfg.Username) || string.IsNullOrEmpty(_cfg.Password))
        {
            AppendLog("先填学号和密码", "warning");
            return;
        }
        await Guard("登录", async () =>
        {
            await EnsureBackendAsync();
            TxtStatus.Text = "登录中…";
            await _bridge.SendAsync("login", new
            {
                username = _cfg.Username,
                password = _cfg.Password,
                driver_type = _cfg.DriverType,
                headless = _cfg.Headless
            }, 180_000);
            TxtStatus.Text = "已登录";
            BtnStart.IsEnabled = true;
            BtnSubmit.IsEnabled = true;
            await LoadPapers();
        });
    }

    private async void BtnRefresh_Click(object sender, RoutedEventArgs e) => await Guard("刷新列表", LoadPapers);

    private async void BtnSetup_Click(object sender, RoutedEventArgs e) => await Guard("装依赖", async () =>
    {
        TxtStatus.Text = "装运行环境…";
        var python = await _setup.EnsureAsync(new Progress<string>(m => AppendLog(m, "muted")),
            CancellationToken.None, force: true);
        AppendLog($"运行环境就绪：{python}", "success");
        TxtStatus.Text = "就绪";
        if (!_bridge.IsRunning) await EnsureBackendAsync();
    });

    private void BtnSave_Click(object sender, RoutedEventArgs e)
    {
        // 存不下来就别报"已保存"：AppConfig.Save 会给出原因，CaptureConfig 里已经写进日志了。
        TxtStatus.Text = CaptureConfig() ? "配置已保存" : "配置没存下来，看下面的日志";
    }

    private async Task LoadPapers()
    {
        await EnsureBackendAsync();
        var data = await _bridge.SendAsync("list", null, 180_000);
        var items = new List<PaperItem>();
        if (data.ValueKind == JsonValueKind.Object && data.TryGetProperty("papers", out var arr))
        {
            int i = 0;
            foreach (var p in arr.EnumerateArray())
            {
                var kind = p.TryGetProperty("kind", out var k) ? k.GetString() : "exam";
                var name = p.TryGetProperty("name", out var n) ? n.GetString() : "(未命名)";
                var score = p.TryGetProperty("score", out var s) ? s.GetString() : "";
                var need = p.TryGetProperty("need_code", out var c) && c.ValueKind == JsonValueKind.True;
                items.Add(new PaperItem
                {
                    Index = i++,
                    KindValue = kind,
                    KindText = kind == "mock" ? "练习" : "考试",
                    Name = name,
                    Sub = string.IsNullOrWhiteSpace(score) ? "" : $"上次 {score} 分",
                    Flag = need ? "需考试码" : ""
                });
            }
        }
        LstPapers.ItemsSource = items;
        TxtEmpty.Visibility = items.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        TxtPaperCount.Text = $"共 {items.Count} 份";
        if (items.Count > 0) LstPapers.SelectedIndex = 0;
        AppendLog($"试卷列表已更新：{items.Count} 份");
    }

    private async void BtnEnter_Click(object sender, RoutedEventArgs e)
    {
        if (LstPapers.SelectedItem is not PaperItem item)
        {
            AppendLog("先在列表里选一份试卷", "warning");
            return;
        }
        await Guard("进入试卷", async () =>
        {
            var data = await _bridge.SendAsync("enter", new { index = item.Index, kind = "auto" }, 180_000);
            int pages = data.ValueKind == JsonValueKind.Object && data.TryGetProperty("pages", out var pg) ? pg.GetInt32() : 0;
            Bar.Value = 0;
            Bar.Maximum = Math.Max(pages, 1);
            TxtStatus.Text = $"已进入《{item.Name}》，{pages} 页";
            BtnStart.IsEnabled = true;
        });
    }

    private async void BtnStart_Click(object sender, RoutedEventArgs e)
    {
        CaptureConfig();
        BtnStart.IsEnabled = false;
        BtnStop.IsEnabled = true;
        await Guard("作答", async () =>
        {
            TxtStatus.Text = "作答中…";
            await _bridge.SendAsync("run", new { auto_submit = _cfg.AutoSubmit, wait = _cfg.SubmitWait }, 3_600_000);
            TxtStatus.Text = "作答完成";
        });
        BtnStop.IsEnabled = false;
        BtnStart.IsEnabled = true;
    }

    private async void BtnSubmit_Click(object sender, RoutedEventArgs e)
    {
        if (MessageBox.Show("确定现在交卷吗？交卷后不能改答案。", "确认交卷",
                MessageBoxButton.YesNo, MessageBoxImage.Question) != MessageBoxResult.Yes) return;
        await Guard("交卷", async () =>
        {
            await _bridge.SendAsync("submit", new { wait = _cfg.SubmitWait }, 120_000);
            TxtStatus.Text = "已交卷";
        });
    }

    private async void BtnStop_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            await _bridge.SendAsync("stop", null, 10_000);
            AppendLog("已发送停止指令", "warning");
        }
        catch (Exception ex)
        {
            AppendLog($"停止失败：{ex.Message}", "error");
        }
    }

    private void BtnClearLog_Click(object sender, RoutedEventArgs e) => TxtLog.Document.Blocks.Clear();

    private async Task Guard(string label, Func<Task> action)
    {
        try
        {
            await action();
        }
        catch (AgentException ex)
        {
            AppendLog($"{label}失败：{ex.Message}", "error");
            TxtStatus.Text = $"{label}失败";
        }
        catch (Exception ex)
        {
            AppendLog($"{label}出错：{ex.Message}", "error");
            TxtStatus.Text = $"{label}出错";
        }
    }

    // ---------------------------------------------------------------- 窗口

    private void Header_MouseDown(object sender, MouseButtonEventArgs e)
    {
        if (e.ClickCount == 2)
        {
            ToggleMax();
            return;
        }
        if (e.ButtonState == MouseButtonState.Pressed) DragMove();
    }

    private void BtnMin_Click(object sender, RoutedEventArgs e) => WindowState = WindowState.Minimized;

    private void BtnMax_Click(object sender, RoutedEventArgs e) => ToggleMax();

    private void ToggleMax()
        => WindowState = WindowState == WindowState.Maximized ? WindowState.Normal : WindowState.Maximized;

    private void BtnClose_Click(object sender, RoutedEventArgs e) => Close();
}

public sealed class PaperItem
{
    public int Index { get; set; }
    public string KindValue { get; set; } = "";
    public string KindText { get; set; } = "";
    public string Name { get; set; } = "";
    public string Sub { get; set; } = "";
    public string Flag { get; set; } = "";
}
