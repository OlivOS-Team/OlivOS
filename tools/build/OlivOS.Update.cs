// Windows 单文件包内的 UAC 助手。只负责备份和替换，不启动程序、加载插件或访问用户会话。
using System;
using System.ComponentModel;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Threading;
using Microsoft.Win32.SafeHandles;

[assembly: AssemblyTitle("OlivOS Update")]
[assembly: AssemblyProduct("OlivOS")]

internal static class Update
{
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern SafeWaitHandle OpenProcess(uint access, bool inherit, int pid);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool QueryFullProcessImageName(SafeWaitHandle process, uint flags, StringBuilder path, ref int length);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateFile(string path, uint access, uint share, IntPtr security,
                                                    uint disposition, uint flags, IntPtr template);

    private static string Image(SafeWaitHandle process)
    {
        int length = 32768;
        var path = new StringBuilder(length);
        if (!QueryFullProcessImageName(process, 0, path, ref length))
            throw new Win32Exception();
        string file = path.ToString();
        if (!file.EndsWith(".exe", StringComparison.OrdinalIgnoreCase) || file.StartsWith(@"\\"))
            throw new InvalidDataException();
        for (string part = file; part != null; part = Path.GetDirectoryName(part))
            if ((File.GetAttributes(part) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException();
        return file;
    }

    private static bool CanOpen(string path, uint access)
    {
        // OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT
        using (var handle = CreateFile(path, access, 7, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero))
            return !handle.IsInvalid;
    }

    private static void CheckDestination(string path, bool deleteChild)
    {
        var attributes = File.GetAttributes(path);
        if ((attributes & (FileAttributes.Directory | FileAttributes.ReparsePoint | FileAttributes.ReadOnly)) != 0
            || (!deleteChild && !CanOpen(path, 0x10000)))
            throw new UnauthorizedAccessException();
    }

    private static void Install(string target, string candidate, string id, WaitHandle coordinator)
    {
        string folder = Path.GetDirectoryName(target);
        string backup = target + ".bak";
        bool deleteChild = CanOpen(folder, 0x40);
        CheckDestination(target, deleteChild);
        if (Directory.Exists(backup) || File.Exists(backup)) CheckDestination(backup, deleteChild);
        if ((File.GetAttributes(candidate) & (FileAttributes.Directory | FileAttributes.ReparsePoint)) != 0)
            throw new InvalidDataException();

        string temporary = Path.Combine(folder, ".olivos-candidate-" + id);
        string prefix = @"Local\OlivOS.Update." + id;
        using (var ready = EventWaitHandle.OpenExisting(prefix + ".ready", EventWaitHandleRights.Modify))
        using (var commit = EventWaitHandle.OpenExisting(prefix + ".commit", EventWaitHandleRights.Synchronize))
        using (var guard = new FileStream(target + ".olivos-update-lock", FileMode.CreateNew, FileAccess.Write,
                                          FileShare.None, 4096, FileOptions.DeleteOnClose))
        {
            bool created = false;
            try
            {
                using (var input = File.OpenRead(candidate))
                using (var output = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    created = true;
                    input.CopyTo(output);
                    output.Flush(true);
                }
                // 授权和同目录写入都成功后才允许旧核心停机。协调器退出视为取消。
                ready.Set();
                if (WaitHandle.WaitAny(new WaitHandle[] { coordinator, commit }) != 1) return;
                File.Replace(temporary, target, backup);
                created = false;
            }
            finally
            {
                if (created) File.Delete(temporary);
            }
        }
    }

    private static int Main(string[] args)
    {
        Guid transaction;
        int parent, owner;
        if (args.Length != 3 || !Guid.TryParseExact(args[0], "N", out transaction)
            || !int.TryParse(args[1], out parent) || !int.TryParse(args[2], out owner)
            || !new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))
            return 1;
        try
        {
            // 不接受命令行传入的源路径、目的路径或重启参数。以仍在运行的两个映像为准。
            using (var installed = OpenProcess(0x1000, false, parent))
            using (var coordinator = new ManualResetEvent(false))
            {
                coordinator.SafeWaitHandle = OpenProcess(0x101000, false, owner);
                string target = Image(installed);
                string copy = Image(coordinator.SafeWaitHandle);
                string stage = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
                if (!Path.GetFileName(stage).StartsWith("stage-", StringComparison.Ordinal)
                    || !String.Equals(copy, Path.Combine(stage, "OlivOS.Coordinator.exe"), StringComparison.OrdinalIgnoreCase)
                    || String.Equals(copy, target, StringComparison.OrdinalIgnoreCase)) return 2;
                using (var hash = System.Security.Cryptography.SHA256.Create())
                using (var original = File.OpenRead(target))
                using (var running = File.OpenRead(copy))
                    if (!System.Linq.Enumerable.SequenceEqual(hash.ComputeHash(original), hash.ComputeHash(running))) return 2;
                Install(target, Path.Combine(stage, "OlivOS.exe"), transaction.ToString("N"), coordinator);
            }
            return 0;
        }
        catch (InvalidDataException) { return 2; }
        catch (IOException) { return 3; }
        catch (UnauthorizedAccessException) { return 3; }
        catch (Win32Exception) { return 3; }
        catch (WaitHandleCannotBeOpenedException) { return 3; }
    }
}
