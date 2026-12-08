using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;

namespace ItestStudio.Services;

/// <summary>用 Windows DPAPI 把 API Key 加密存盘，只有当前用户能解。</summary>
public static class SecureKey
{
    public static string Protect(string plain)
    {
        if (string.IsNullOrEmpty(plain)) return string.Empty;
        var data = Encoding.UTF8.GetBytes(plain);
        var enc = ProtectedData.Protect(data, null, DataProtectionScope.CurrentUser);
        return Convert.ToBase64String(enc);
    }

    public static string Unprotect(string cipher)
    {
        if (string.IsNullOrEmpty(cipher)) return string.Empty;
        try
        {
            var data = Convert.FromBase64String(cipher);
            var raw = ProtectedData.Unprotect(data, null, DataProtectionScope.CurrentUser);
            return Encoding.UTF8.GetString(raw);
        }
        catch
        {
            return string.Empty;
        }
    }

    public static void WriteFile(string path, string plain)
    {
        var dir = Path.GetDirectoryName(path);
        if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
        File.WriteAllText(path, Protect(plain), Encoding.UTF8);
    }

    public static string ReadFile(string path)
        => File.Exists(path) ? Unprotect(File.ReadAllText(path, Encoding.UTF8).Trim()) : string.Empty;
}
