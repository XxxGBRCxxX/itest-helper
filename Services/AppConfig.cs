using System;
using System.IO;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace ItestStudio.Services;

public sealed class AppConfig
{
    public string Username { get; set; } = "";
    public string Password { get; set; } = "";
    public string Model { get; set; } = "deepseek-chat";
    public string BaseUrl { get; set; } = "https://api.deepseek.com/v1";
    public string DriverType { get; set; } = "edge";
    public bool Headless { get; set; }
    public bool AutoSubmit { get; set; }
    public int SubmitWait { get; set; } = 8;

    [JsonIgnore] public string ApiKey { get; set; } = "";

    /// <summary>
    /// 配置目录。默认 %APPDATA%\ItestStudio；设了环境变量 ITEST_HOME 就用它
    /// （便携使用、以及排查问题时把配置挪到指定目录）。
    /// </summary>
    public static string Dir
    {
        get
        {
            var home = Environment.GetEnvironmentVariable("ITEST_HOME");
            if (!string.IsNullOrWhiteSpace(home)) return home!;
            return Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "ItestStudio");
        }
    }

    public static string SettingsPath => Path.Combine(Dir, "settings.json");
    public static string KeyPath => Path.Combine(Dir, "api-key.bin");
    public static string PassPath => Path.Combine(Dir, "password.bin");

    private static readonly JsonSerializerOptions Opts = new()
    {
        WriteIndented = true,
        Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping
    };

    public static AppConfig Load()
    {
        AppConfig cfg = new();
        try
        {
            if (File.Exists(SettingsPath))
            {
                var text = File.ReadAllText(SettingsPath);
                if (!string.IsNullOrWhiteSpace(text))
                    cfg = JsonSerializer.Deserialize<AppConfig>(text) ?? new AppConfig();
            }
        }
        catch
        {
            // 配置坏了就退默认值，不拦启动；下次保存会覆盖成好的。
        }

        try
        {
            cfg.ApiKey = SecureKey.ReadFile(KeyPath);
            // 密码优先读加密文件；老配置里那份明文在下次保存时会被清空。
            var pass = SecureKey.ReadFile(PassPath);
            if (!string.IsNullOrEmpty(pass)) cfg.Password = pass;
        }
        catch
        {
            // 密钥文件读不出来也照常启动，用户重填即可
        }
        return cfg;
    }

    /// <summary>
    /// 保存配置。返回是否成功；失败把原因写进 <paramref name="error"/>，不抛异常 ——
    /// 保存失败不该打断登录/作答。
    /// </summary>
    public bool Save(out string? error)
    {
        // 序列化时不含明文密码：临时清空，写完立刻还原
        var plain = Password;
        var key = ApiKey ?? "";
        try
        {
            Directory.CreateDirectory(Dir);
            Password = "";
            var json = JsonSerializer.Serialize(this, Opts);
            Password = plain;
            WriteAtomic(SettingsPath, json);
            SecureKey.WriteFile(KeyPath, key);
            SecureKey.WriteFile(PassPath, plain);
            error = null;
            return true;
        }
        catch (Exception ex)
        {
            Password = plain;
            error = ex.Message;
            return false;
        }
    }

    /// <summary>兼容旧调用点：失败不抛，交给调用方看日志。</summary>
    public void Save() => Save(out _);

    /// <summary>先写临时文件再换名，避免写一半断电把 settings.json 写坏。</summary>
    private static void WriteAtomic(string path, string content)
    {
        var tmp = path + ".tmp";
        File.WriteAllText(tmp, content, new System.Text.UTF8Encoding(false));
        if (File.Exists(path))
        {
            try
            {
                File.Replace(tmp, path, null, true);
                return;
            }
            catch (IOException)
            {
                // 目标被占用（杀软扫描等）：退回普通覆盖
            }
            catch (PlatformNotSupportedException)
            {
                // 极少数文件系统不支持 Replace
            }
        }
        File.Move(tmp, path, true);
    }
}
