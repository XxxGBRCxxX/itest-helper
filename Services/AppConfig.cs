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

    public static string Dir => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "ItestStudio");

    public static string SettingsPath => Path.Combine(Dir, "settings.json");
    public static string KeyPath => Path.Combine(Dir, "api-key.bin");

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
                cfg = JsonSerializer.Deserialize<AppConfig>(File.ReadAllText(SettingsPath)) ?? new AppConfig();
        }
        catch { /* 配置坏了就用默认值，不拦启动 */ }
        cfg.ApiKey = SecureKey.ReadFile(KeyPath);
        return cfg;
    }

    public void Save()
    {
        Directory.CreateDirectory(Dir);
        File.WriteAllText(SettingsPath, JsonSerializer.Serialize(this, Opts));
        SecureKey.WriteFile(KeyPath, ApiKey ?? "");
    }
}
