using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows;
using System.Windows.Threading;
using ItestStudio.Services;

namespace ItestStudio;

public partial class App : Application
{
    [DllImport("kernel32.dll")]
    private static extern bool AttachConsole(int dwProcessId);

    protected override void OnStartup(StartupEventArgs e)
    {
        if (e.Args.Length > 0 && string.Equals(e.Args[0], "--setup", StringComparison.OrdinalIgnoreCase))
        {
            AttachConsole(-1);
            ShutdownMode = ShutdownMode.OnExplicitShutdown;   // 命令行模式不建主窗口
            var code = RunSetup();
            Environment.ExitCode = code;
            Shutdown(code);
            return;
        }

        DispatcherUnhandledException += OnUnhandled;
        AppDomain.CurrentDomain.UnhandledException += (_, args) => LogCrash(args.ExceptionObject as Exception);
        TaskScheduler.UnobservedTaskException += (_, args) =>
        {
            LogCrash(args.Exception);
            args.SetObserved();
        };
        base.OnStartup(e);
        // 主窗口自己建（App.xaml 里已去掉 StartupUri，--setup 模式才不会有窗口）
        MainWindow = new MainWindow();
        MainWindow.Show();
    }

    /// <summary>命令行入口：ItestStudio.exe --setup 一条命令装好运行环境（install.bat 也走这里）。</summary>
    private static int RunSetup()
    {
        var backend = AgentBridge.FindBackendDir();
        var setup = new RuntimeSetup(backend, (msg, _) => Console.WriteLine(msg));
        try
        {
            // 只有重定向（写日志文件 / 管道）时才换成 UTF-8：直接跑在 cmd 里就用系统的 GBK，
            // 硬改 UTF-8 反而会让 cmd 里全是乱码。
            if (Console.IsOutputRedirected)
                Console.OutputEncoding = new System.Text.UTF8Encoding(false);
        }
        catch
        {
            // 没有控制台就安静地跳过
        }
        try
        {
            Console.WriteLine($"后端目录：{backend}");
            var ready = setup.ReadyPython();
            if (ready != null)
            {
                Console.WriteLine($"运行环境已经就绪：{ready}");
                return 0;
            }
            var python = setup.EnsureAsync(new DirectProgress(Console.WriteLine), CancellationToken.None)
                .GetAwaiter().GetResult();
            Console.WriteLine($"完成：{python}");
            Console.WriteLine("现在可以直接双击 ItestStudio.exe 或 启动.bat。");
            return 0;
        }
        catch (Exception ex)
        {
            Console.WriteLine($"失败：{ex.Message}");
            LogCrash(ex);
            return 1;
        }
    }

    private void OnUnhandled(object sender, DispatcherUnhandledExceptionEventArgs e)
    {
        LogCrash(e.Exception);
        MessageBox.Show(e.Exception.Message, "出错了", MessageBoxButton.OK, MessageBoxImage.Warning);
        e.Handled = true;
    }

    private static void LogCrash(Exception? ex)
    {
        if (ex == null) return;
        try
        {
            var dir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "ItestStudio");
            Directory.CreateDirectory(dir);
            File.AppendAllText(
                Path.Combine(dir, "crash.log"),
                $"[{DateTime.Now:yyyy-MM-dd HH:mm:ss}] {ex}\n\n");
        }
        catch
        {
            // 崩溃日志写不进去也不能再抛
        }
    }
}
