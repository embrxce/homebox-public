// Запись движения мыши, пока открыт KovaaK's: по ней тренер на homebox считает оверфлики и андерфлики.
// Пишет только сдвиги мыши и левую кнопку, и только когда окно KovaaK's активно. Клавиатуру, экран и память игры не трогает.
// Живёт только вместе с KovaaK's: её запускает aimrec.vbs (задача Claude-AimRec), закрылась игра или открылся VALORANT, и она выходит.
//
// Сборка: C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /optimize /target:winexe /out:aimrec.exe aimrec.cs
// Формат <время>.aim.gz: "AIM1", int64 начало в мс Unix, дальше записи по 7 байт:
//   uint16 мс от прошлой записи, int16 dx, int16 dy, byte события (1 кнопка нажата, 2 отпущена). Сдвиги за одну мс сложены.
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Runtime.InteropServices;
using System.Threading;

static class AimRec
{
    const int WM_INPUT = 0xFF, PM_REMOVE = 1, RID_INPUT = 0x10000003, RIDEV_INPUTSINK = 0x100, RIDEV_REMOVE = 1;
    const long ROLL_MS = 180000, IDLE_MS = 20000;   // новый файл раз в 3 минуты или после 20 секунд без движения

    [StructLayout(LayoutKind.Sequential)] struct Device { public ushort page, usage; public int flags; public IntPtr hwnd; }
    [StructLayout(LayoutKind.Sequential)] struct Msg { public IntPtr hwnd; public uint message; public IntPtr w, l; public uint time; public int x, y; }
    [DllImport("user32.dll", SetLastError = true)] static extern bool RegisterRawInputDevices(Device[] d, uint n, uint size);
    [DllImport("user32.dll")] static extern int GetRawInputData(IntPtr raw, uint cmd, byte[] data, ref uint size, uint header);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateWindowExW(int ex, string cls, string name, int style, int x, int y, int w, int h, IntPtr parent, IntPtr menu, IntPtr inst, IntPtr param);
    [DllImport("user32.dll")] static extern bool DestroyWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool PeekMessageW(out Msg m, IntPtr h, uint a, uint b, uint remove);
    [DllImport("user32.dll")] static extern IntPtr DispatchMessageW(ref Msg m);
    [DllImport("user32.dll")] static extern uint MsgWaitForMultipleObjects(uint n, IntPtr[] h, bool all, uint ms, uint mask);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);

    static string dir; static BinaryWriter file; static string part; static long opened, last, moved; static int sx, sy; static bool dirty;
    static readonly long wall0 = (DateTime.UtcNow.Ticks - new DateTime(1970, 1, 1).Ticks) / TimeSpan.TicksPerMillisecond;
    static readonly Stopwatch clock = Stopwatch.StartNew();
    static long Now() { return wall0 + clock.ElapsedMilliseconds; }

    static bool Running(string start)
    {
        bool found = false;
        foreach (Process p in Process.GetProcesses()) { using (p) { try { if (p.ProcessName.StartsWith(start, StringComparison.OrdinalIgnoreCase)) found = true; } catch (InvalidOperationException) { } } }
        return found;
    }

    static bool InGame()
    {
        uint pid; GetWindowThreadProcessId(GetForegroundWindow(), out pid);
        try { using (Process p = Process.GetProcessById((int)pid)) return p.ProcessName.StartsWith("FPSAimTrainer", StringComparison.OrdinalIgnoreCase); }
        catch (ArgumentException) { return false; } catch (InvalidOperationException) { return false; }
    }

    static void Put(long at, int dx, int dy, byte ev)
    {
        while (at - last > 65535) { file.Write((ushort)65535); file.Write((short)0); file.Write((short)0); file.Write((byte)0); last += 65535; }
        file.Write((ushort)Math.Max(0, at - last)); file.Write((short)Math.Max(-32768, Math.Min(32767, dx))); file.Write((short)Math.Max(-32768, Math.Min(32767, dy))); file.Write(ev);
        last = Math.Max(last, at);
    }

    static long bin;
    static void Flush() { if (dirty && file != null) Put(bin, sx, sy, 0); sx = sy = 0; dirty = false; }

    static void Open(long at)
    {
        part = Path.Combine(dir, DateTime.Now.ToString("yyyyMMdd-HHmmss-fff") + ".part");
        file = new BinaryWriter(new GZipStream(File.Create(part), CompressionMode.Compress));
        file.Write(new[] { (byte)'A', (byte)'I', (byte)'M', (byte)'1' }); file.Write(at); opened = last = at;
    }

    static void Close()
    {
        if (file == null) return;
        Flush(); file.Close(); file = null; File.Move(part, Path.ChangeExtension(part, ".aim.gz"));
    }

    static void OnMouse(int dx, int dy, int buttons)
    {
        long t = Now(); moved = t;
        if (file == null) Open(t);
        if (t != bin) { Flush(); bin = t; }
        sx += dx; sy += dy; dirty = true;
        byte ev = (byte)(((buttons & 1) != 0 ? 1 : 0) | ((buttons & 2) != 0 ? 2 : 0));
        if (ev != 0) { Flush(); Put(t, 0, 0, ev); }
    }

    static void Record()
    {
        IntPtr h = CreateWindowExW(0, "STATIC", "aimrec", 0, 0, 0, 0, 0, new IntPtr(-3), IntPtr.Zero, IntPtr.Zero, IntPtr.Zero);
        Device[] d = { new Device { page = 1, usage = 2, flags = RIDEV_INPUTSINK, hwnd = h } }; uint size = (uint)Marshal.SizeOf(typeof(Device));
        if (h == IntPtr.Zero || !RegisterRawInputDevices(d, 1, size)) return;
        uint header = (uint)(8 + 2 * IntPtr.Size); byte[] buf = new byte[256]; bool on = InGame(); long look = Now(), slow = look; Msg m;
        try
        {
            while (true)
            {
                MsgWaitForMultipleObjects(0, null, false, 200, 0x4FF);
                while (PeekMessageW(out m, IntPtr.Zero, 0, 0, PM_REMOVE))
                {
                    if (m.message == WM_INPUT && on)
                    {
                        uint n = (uint)buf.Length;
                        // после заголовка: ushort флаги, 2 байта пусто, ushort кнопки, ushort колесо, uint, int dx, int dy
                        if (GetRawInputData(m.l, RID_INPUT, buf, ref n, header) > 0 && BitConverter.ToInt32(buf, 0) == 0 && (buf[header] & 1) == 0)
                            OnMouse(BitConverter.ToInt32(buf, (int)header + 12), BitConverter.ToInt32(buf, (int)header + 16), BitConverter.ToUInt16(buf, (int)header + 4));
                    }
                    DispatchMessageW(ref m);
                }
                long t = Now();
                if (t - look >= 250) { look = t; on = InGame(); }
                if (file != null && (t - moved > IDLE_MS || t - opened > ROLL_MS)) Close();
                if (t - slow >= 3000) { slow = t; if (Running("VALORANT") || !Running("FPSAimTrainer")) return; }
            }
        }
        finally { Close(); d[0].flags = RIDEV_REMOVE; d[0].hwnd = IntPtr.Zero; RegisterRawInputDevices(d, 1, size); DestroyWindow(h); }
    }

    static void Main(string[] args)
    {
        bool mine;
        using (Mutex one = new Mutex(true, "Local\\valcoach-aimrec", out mine))
        {
            if (!mine) return;
            dir = args.Length > 0 ? args[0] : Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "aimrec");
            Directory.CreateDirectory(dir);
            if (Running("FPSAimTrainer") && !Running("VALORANT")) Record();
        }
    }
}
