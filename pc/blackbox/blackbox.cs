// Чёрный ящик домашнего ПК: служба Windows, которая сразу отправляет на homebox всё, что происходит в системе.
// После внезапной перезагрузки последние секунды лежат на homebox, где их не мог стереть сам сбой.
//
// Что пишет: старт и конец каждого процесса (трассировка ядра Windows, без опроса, поэтому короткие процессы не теряются),
// загрузку драйверов, запись в реестр, все события журналов System и ошибки остальных, раз в секунду загрузку, память и диск,
// раз в две секунды видеокарту. Своего драйвера нет: только то, что уже есть в Windows, и nvidia-smi.
// Чего не пишет: содержимое файлов, данные из реестра, клавиши, экран. Торрент-клиент не описывается вообще: только «запущен» и «закрыт».
//
// Служба сидит в объекте Job с жёстким потолком процессора и памяти: больше Windows ей не даст.
//
// Сборка: C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /optimize /platform:x64 /r:System.ServiceProcess.dll /out:blackbox.exe blackbox.cs
// Запуск: blackbox.exe <папка>   в консоли; служба ставится через install.ps1. В папке лежит blackbox.ini: host, port, token.
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Diagnostics.Eventing.Reader;
using System.Globalization;
using System.IO;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

static class Json
{
    // Пары ключ-значение подряд: Json.Obj("k", "ps", "pid", 4). null пропускается.
    public static string Obj(params object[] kv)
    {
        StringBuilder b = new StringBuilder("{");
        for (int i = 0; i + 1 < kv.Length; i += 2)
        {
            if (kv[i + 1] == null) continue;
            if (b.Length > 1) b.Append(',');
            Str(b, (string)kv[i]); b.Append(':'); Val(b, kv[i + 1]);
        }
        return b.Append('}').ToString();
    }

    public sealed class Raw { public readonly string Text; public Raw(string t) { Text = t; } }

    static void Val(StringBuilder b, object v)
    {
        if (v is string) Str(b, (string)v);
        else if (v is Raw) b.Append(((Raw)v).Text);
        else if (v is bool) b.Append((bool)v ? "true" : "false");
        else if (v is double) b.Append(double.IsNaN((double)v) || double.IsInfinity((double)v) ? "null" : Math.Round((double)v, 2).ToString(CultureInfo.InvariantCulture));
        else b.Append(Convert.ToString(v, CultureInfo.InvariantCulture));
    }

    public static void Str(StringBuilder b, string s)
    {
        b.Append('"');
        foreach (char c in s)
        {
            if (c == '"' || c == '\\') b.Append('\\').Append(c);
            else if (c < ' ' || char.IsSurrogate(c) || c == '\u2028' || c == '\u2029') b.Append("\\u").Append(((int)c).ToString("x4"));
            else b.Append(c);
        }
        b.Append('"');
    }
}

// Очередь на отправку. Каждая строка получает номер; то же самое раз в секунду ложится в файл на диске ПК.
// homebox помнит последний номер каждого запуска, поэтому после обрыва связи или сбоя недостающее досылается из файлов.
sealed class Link
{
    const int QUEUE = 60000; const long PART = 32L << 20, KEEP = 256L << 20;
    readonly string host, token, spool, run; readonly int port;
    readonly object gate = new object();
    Queue<KeyValuePair<long, string>> live = new Queue<KeyValuePair<long, string>>();
    readonly StringBuilder disk = new StringBuilder();
    long seq, part; bool connected, overflow; volatile bool stop;
    FileStream file; Thread sender;
    public long Dropped;

    public Link(string dir, string host, int port, string token)
    {
        this.host = host; this.port = port; this.token = token;
        spool = Path.Combine(dir, "spool"); Directory.CreateDirectory(spool);
        run = DateTime.UtcNow.ToString("yyyyMMddHHmmssfff");
        Open();
        sender = new Thread(Loop); sender.IsBackground = true; sender.Start();
        Thread t = new Thread(delegate() { while (!stop) { Thread.Sleep(1000); lock (gate) Save(); } }); t.IsBackground = true; t.Start();
    }

    public static long Now() { return (DateTime.UtcNow.Ticks - 621355968000000000L) / 10000; }

    public void Put(string kind, long at, params object[] kv)
    {
        string body = Json.Obj(kv);
        lock (gate)
        {
            long n = ++seq;
            string line = "{\"s\":" + n + ",\"t\":" + at + ",\"k\":\"" + kind + "\"" + (body == "{}" ? "}" : "," + body.Substring(1));
            // Пульс нужен только в сети: в файле достаточно остальных строк.
            if (kind != "hb") disk.Append(line).Append('\n');
            if (connected)
            {
                live.Enqueue(new KeyValuePair<long, string>(n, line));
                if (live.Count > QUEUE) { overflow = true; connected = false; live.Clear(); }
            }
            Monitor.PulseAll(gate);
        }
    }

    void Open() { part++; file = new FileStream(Path.Combine(spool, run + "-" + part.ToString("d4") + ".jsonl"), FileMode.CreateNew, FileAccess.Write, FileShare.Read, 1, FileOptions.WriteThrough); }

    // Под замком gate.
    void Save()
    {
        if (disk.Length == 0) return;
        byte[] b = Encoding.UTF8.GetBytes(disk.ToString()); disk.Length = 0;
        try
        {
            file.Write(b, 0, b.Length);
            if (file.Length > PART) { file.Dispose(); Open(); Trim(); }
        }
        catch (IOException) { Dropped++; }   // нет места на диске: сеть продолжает работать
    }

    void Trim()
    {
        FileInfo[] all = new DirectoryInfo(spool).GetFiles("*.jsonl");
        Array.Sort(all, delegate(FileInfo a, FileInfo b) { return string.CompareOrdinal(b.Name, a.Name); });
        long sum = 0;
        foreach (FileInfo f in all) { sum += f.Length; if (sum > KEEP) try { f.Delete(); } catch (IOException) { } }
    }

    static string Field(string json, string name)
    {
        Match m = Regex.Match(json, "\"" + name + "\"\\s*:\\s*\"?([^\",}]*)");
        return m.Success ? m.Groups[1].Value : "";
    }

    void Loop()
    {
        while (!stop)
        {
            try { Talk(); }
            catch (IOException) { } catch (SocketException) { } catch (ObjectDisposedException) { } catch (UnauthorizedAccessException) { }
            lock (gate) { connected = false; live.Clear(); }
            for (int i = 0; i < 20 && !stop; i++) Thread.Sleep(100);
        }
    }

    [DllImport("kernel32.dll")] static extern ulong GetTickCount64();

    void Talk()
    {
        using (TcpClient c = new TcpClient())
        {
            IAsyncResult wait = c.BeginConnect(host, port, null, null);
            if (!wait.AsyncWaitHandle.WaitOne(4000)) return;
            c.EndConnect(wait); c.NoDelay = true; c.SendTimeout = 5000; c.ReceiveTimeout = 10000;
            NetworkStream net = c.GetStream(); StreamReader read = new StreamReader(net, Encoding.UTF8);
            string nonce = Field(read.ReadLine() ?? "", "nonce"); if (nonce == "") return;
            string proof; using (HMACSHA256 h = new HMACSHA256(Encoding.UTF8.GetBytes(token))) proof = BitConverter.ToString(h.ComputeHash(Encoding.UTF8.GetBytes(nonce))).Replace("-", "").ToLowerInvariant();
            Send(net, Json.Obj("auth", proof, "run", run, "boot", Now() - (long)GetTickCount64(), "now", Now()) + "\n");
            string have = read.ReadLine() ?? ""; if (!have.Contains("have")) return;

            // Сначала долг из файлов, потом живая очередь: порядок номеров внутри запуска сохраняется.
            List<string> files; long upto;
            lock (gate) { Save(); upto = seq; live.Clear(); overflow = false; connected = true; files = new List<string>(Directory.GetFiles(spool, "*.jsonl")); }
            files.Sort(StringComparer.Ordinal);
            Thread ack = new Thread(delegate() { try { while (read.ReadLine() != null) { } } catch (IOException) { } catch (ObjectDisposedException) { } try { c.Close(); } catch (SocketException) { } });
            ack.IsBackground = true; ack.Start();   // homebox отвечает раз в секунду; молчит 10 секунд, значит связи нет
            foreach (string f in files) Debt(net, f, have, upto);
            Send(net, "{\"k\":\"live\"}\n");

            while (!stop)
            {
                StringBuilder b = new StringBuilder();
                lock (gate)
                {
                    if (live.Count == 0) Monitor.Wait(gate, 500);
                    if (overflow) return;
                    while (live.Count > 0 && b.Length < 65536) b.Append(live.Dequeue().Value).Append('\n');
                }
                if (b.Length > 0) Send(net, b.ToString());
            }
        }
    }

    static void Debt(NetworkStream net, string path, string have, long upto)
    {
        string name = Path.GetFileName(path); string r = name.Substring(0, name.IndexOf('-'));
        long from = 0; long.TryParse(Field(have, r), out from);
        bool said = false; StringBuilder b = new StringBuilder();
        using (StreamReader f = new StreamReader(new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete), Encoding.UTF8))
        {
            string line;
            while ((line = f.ReadLine()) != null)
            {
                // Строка, на которой пропало питание, может быть обрезана или забита нулями.
                long n; if (!line.StartsWith("{\"s\":") || !line.EndsWith("}") || !long.TryParse(Field(line, "s"), out n) || n <= from) continue;
                if (!said) { b.Append("{\"k\":\"debt\",\"run\":\"" + r + "\"}\n"); said = true; }
                b.Append(line).Append('\n');
                if (b.Length > 65536) { Send(net, b.ToString()); b.Length = 0; Thread.Sleep(20); }
            }
        }
        if (b.Length > 0) Send(net, b.ToString());
    }

    static void Send(NetworkStream s, string text) { byte[] b = Encoding.UTF8.GetBytes(text); s.Write(b, 0, b.Length); }

    public void Close() { lock (gate) Save(); for (int i = 0; i < 20; i++) { lock (gate) if (!connected || live.Count == 0) break; Thread.Sleep(50); } Thread.Sleep(100); stop = true; lock (gate) Monitor.PulseAll(gate); }
}

// Трассировка ядра (ETW). Два сеанса: процессы и драйверы отдельно от реестра, чтобы поток реестра не вытеснил процессы.
sealed class Trace
{
    [StructLayout(LayoutKind.Sequential)] struct Wnode { public uint BufferSize, ProviderId; public ulong Historical; public long TimeStamp; public Guid Guid; public uint ClientContext, Flags; }
    [StructLayout(LayoutKind.Sequential)]
    struct Props
    {
        public Wnode Wnode; public uint BufferSize, MinimumBuffers, MaximumBuffers, MaximumFileSize, LogFileMode, FlushTimer, EnableFlags; public int AgeLimit;
        public uint NumberOfBuffers, FreeBuffers, EventsLost, BuffersWritten, LogBuffersLost, RealTimeBuffersLost; public IntPtr LoggerThreadId; public uint LogFileNameOffset, LoggerNameOffset;
    }
    [StructLayout(LayoutKind.Sequential)]
    public struct Header
    {
        public ushort Size, HeaderType, Flags, EventProperty; public uint ThreadId, ProcessId; public long TimeStamp; public Guid ProviderId;
        public ushort Id; public byte Version, Channel, Level, Opcode; public ushort Task; public ulong Keyword; public uint KernelTime, UserTime; public Guid ActivityId;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Record { public Header Header; public uint BufferContext; public ushort ExtendedDataCount, UserDataLength; public IntPtr ExtendedData, UserData, UserContext; }
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate void OnRecord(ref Record r);
    // EVENT_TRACE_LOGFILEW, x64: 448 байт. Нужны только имя сеанса, режим и обработчик, поэтому поля стоят по смещениям.
    [StructLayout(LayoutKind.Explicit, Size = 448)] struct LogFile { [FieldOffset(8)] public IntPtr LoggerName; [FieldOffset(28)] public uint ProcessTraceMode; [FieldOffset(424)] public IntPtr Callback; }

    [DllImport("advapi32.dll", CharSet = CharSet.Unicode)] static extern int StartTraceW(out ulong handle, string name, IntPtr props);
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode)] static extern int ControlTraceW(ulong handle, string name, IntPtr props, uint code);
    [DllImport("advapi32.dll")] static extern int EnableTraceEx2(ulong handle, ref Guid provider, uint code, byte level, ulong any, ulong all, uint timeout, IntPtr p);
    [DllImport("advapi32.dll", SetLastError = true)] static extern ulong OpenTraceW(ref LogFile f);
    [DllImport("advapi32.dll")] static extern int ProcessTrace(ulong[] handles, uint n, IntPtr start, IntPtr end);

    public delegate void Handler(Header h, IntPtr data, int length);
    readonly string name; readonly Handler handler; readonly OnRecord keep;

    public Trace(string name, uint kernelFlags, Guid provider, ulong keywords, Handler handler)
    {
        this.name = name; this.handler = handler; keep = Got;
        Control(1);   // остался сеанс от прошлого запуска
        IntPtr p = Block(kernelFlags); ulong h;
        try { int e = StartTraceW(out h, name, p); if (e != 0) throw new Win32Exception(e, "StartTrace " + name); } finally { Marshal.FreeHGlobal(p); }
        if (kernelFlags == 0) { int e = EnableTraceEx2(h, ref provider, 1, 5, keywords, 0, 0, IntPtr.Zero); if (e != 0) { Control(1); throw new Win32Exception(e, "EnableTrace " + name); } }
        LogFile f = new LogFile(); f.LoggerName = Marshal.StringToHGlobalUni(name); f.ProcessTraceMode = 0x100 | 0x10000000;   // REAL_TIME | EVENT_RECORD
        f.Callback = Marshal.GetFunctionPointerForDelegate(keep);
        ulong t = OpenTraceW(ref f); if (t == ulong.MaxValue) { int e = Marshal.GetLastWin32Error(); Control(1); throw new Win32Exception(e, "OpenTrace " + name); }
        Thread th = new Thread(delegate() { ProcessTrace(new ulong[] { t }, 1, IntPtr.Zero, IntPtr.Zero); }); th.IsBackground = true; th.Start();
    }

    IntPtr Block(uint kernelFlags)
    {
        int size = Marshal.SizeOf(typeof(Props)), all = size + 1024;
        IntPtr p = Marshal.AllocHGlobal(all); for (int i = 0; i < all; i++) Marshal.WriteByte(p, i, 0);
        Props x = new Props(); x.Wnode.BufferSize = (uint)all; x.Wnode.Flags = 0x20000; x.Wnode.ClientContext = 1; x.Wnode.Guid = Guid.NewGuid();
        x.BufferSize = 64; x.MinimumBuffers = 32; x.MaximumBuffers = 96;
        // REAL_TIME | таймер в миллисекундах | для процессов и драйверов: отдельный системный сеанс (Windows 8+), общий NT Kernel Logger не занимаем
        x.LogFileMode = 0x100u | 0x10u | (kernelFlags != 0 ? 0x02000000u : 0); x.FlushTimer = 100; x.EnableFlags = kernelFlags; x.LoggerNameOffset = (uint)size;
        Marshal.StructureToPtr(x, p, false); return p;
    }

    // 0 спросить, 1 остановить, 3 отдать накопленное сейчас. Возвращает число потерянных событий.
    long Control(uint code)
    {
        IntPtr p = Block(0);
        try { if (ControlTraceW(0, name, p, code) != 0) return -1; Props x = (Props)Marshal.PtrToStructure(p, typeof(Props)); return x.EventsLost + x.RealTimeBuffersLost; }
        finally { Marshal.FreeHGlobal(p); }
    }
    public long Lost() { return Control(0); }
    public void Stop() { Control(1); }
    public void Flush() { Control(3); }

    void Got(ref Record r)
    {
        // Исключение отсюда уронило бы всю службу: одно непонятное событие пропускаем, но считаем.
        try { handler(r.Header, r.UserData, r.UserDataLength); } catch (Exception) { Interlocked.Increment(ref Bad); }
    }
    public long Bad;
}

// Чтение полей события из памяти с проверкой границ.
struct Cursor
{
    readonly IntPtr p; readonly int len; public int At;
    public Cursor(IntPtr p, int len, int at) { this.p = p; this.len = len; At = at; }
    void Need(int n) { if (At < 0 || At + n > len) throw new InvalidDataException(); }
    public byte B(int o) { if (o < 0 || o >= len) throw new InvalidDataException(); return Marshal.ReadByte(p, o); }
    public int I() { Need(4); int v = Marshal.ReadInt32(p, At); At += 4; return v; }
    public long L() { Need(8); long v = Marshal.ReadInt64(p, At); At += 8; return v; }
    public string W() { StringBuilder b = new StringBuilder(); while (At + 1 < len) { char c = (char)(ushort)Marshal.ReadInt16(p, At); At += 2; if (c == 0) break; b.Append(c); } return b.ToString(); }
    public string A() { List<byte> b = new List<byte>(); while (At < len) { byte c = Marshal.ReadByte(p, At); At++; if (c == 0) break; b.Add(c); } return Encoding.Default.GetString(b.ToArray()); }
    public byte[] Bytes(int n) { Need(n); byte[] b = new byte[n]; Marshal.Copy(IntPtr.Add(p, At), b, 0, n); At += n; return b; }
}

static class Private
{
    // Что качается, не смотрим: торрент-клиент виден только как «запущен» и «закрыт».
    public static bool Hidden(string image) { return image.IndexOf("torrent", StringComparison.OrdinalIgnoreCase) >= 0; }
    static readonly Regex secret = new Regex("(?i)((?:pass(?:word|wd)?|pwd|token|secret|api[-_]?key|auth[a-z_-]*|credential|riot[a-z-]*auth[a-z-]*|cookie|bearer)[\"']?(?:\\s*[=:]\\s*|\\s+))(\"[^\"]*\"|[^\\s\"&]+)");
    static readonly Regex blob = new Regex("[A-Za-z0-9+/_=-]{40,}");
    static readonly Regex login = new Regex("(://[^/\\s:@]+:)[^@\\s]+@");
    public static string Line(string image, string cmd)
    {
        if (Hidden(image) || cmd.IndexOf("magnet:", StringComparison.OrdinalIgnoreCase) >= 0 || cmd.IndexOf("torrent", StringComparison.OrdinalIgnoreCase) >= 0) return null;
        if (cmd.Length > 1500) cmd = cmd.Substring(0, 1500);
        cmd = login.Replace(secret.Replace(cmd, "$1***"), "$1***@");
        return blob.Replace(cmd, delegate(Match m) { return Regex.IsMatch(m.Value, "[0-9]") && Regex.IsMatch(m.Value, "[A-Za-z]") && m.Value.IndexOf("--") < 0 ? "***" : m.Value; });
    }
}

sealed class Recorder
{
    static readonly Guid PROCESS = new Guid("3d6fa8d0-fe05-11d0-9dda-00c04fd7ba7c"), IMAGE = new Guid("2cb15d1d-5fc1-11d2-abe1-00a0c911f518"), REGISTRY = new Guid("70eb4f03-c1de-4f73-a051-33d13d5413bd");
    readonly Link link; readonly string dir; readonly bool registry; volatile bool stop;
    readonly Dictionary<int, string> names = new Dictionary<int, string>(); readonly Dictionary<string, string> users = new Dictionary<string, string>();
    readonly List<Thread> threads = new List<Thread>(); readonly List<EventLogWatcher> watchers = new List<EventLogWatcher>();
    Trace kernel, reg; Process smi;

    public Recorder(string dir, Link link, bool registry) { this.dir = dir; this.link = link; this.registry = registry; }

    public void Start()
    {
        link.Put("start", Link.Now(), "cores", Environment.ProcessorCount, "os", Environment.OSVersion.Version.ToString(), "self", Process.GetCurrentProcess().Id);
        Spawn("пульс", Pulse); Spawn("процессы", Kernel); Spawn("журналы", Logs); Spawn("датчики", Vitals); Spawn("видеокарта", Gpu);
        if (registry) Spawn("реестр", Registry);
    }

    // Отказ одного датчика не останавливает остальные, но виден на homebox.
    void Spawn(string what, ThreadStart body)
    {
        Thread t = new Thread(delegate() { try { body(); } catch (Exception e) { link.Put("fail", Link.Now(), "what", what, "err", e.GetType().Name + ": " + e.Message); } });
        t.IsBackground = true; t.Start(); threads.Add(t);
    }

    public void Stop(string why)
    {
        stop = true; link.Put("bye", Link.Now(), "why", why);
        if (kernel != null) kernel.Stop(); if (reg != null) reg.Stop();
        try { if (smi != null) smi.Kill(); } catch (InvalidOperationException) { } catch (Win32Exception) { }
        link.Close();
    }

    public void Power(string what) { link.Put("power", Link.Now(), "what", what); if (what == "Suspend") Thread.Sleep(300); }

    void Pulse() { while (!stop) { link.Put("hb", Link.Now()); Thread.Sleep(200); } }

    // ---- процессы и драйверы
    void Kernel()
    {
        kernel = new Trace("HomeboxBlackbox", 0x1 | 0x4, Guid.Empty, 0, OnKernel);
        // Сама Windows отдаёт неполный буфер раз в секунду. При мгновенном сбросе это потерянная секунда, поэтому просим 10 раз в секунду.
        while (!stop) { for (int i = 0; i < 600 && !stop; i++) { Thread.Sleep(100); kernel.Flush(); }
            object worst = null, mid = null; lock (lags) if (lags.Count > 0) { lags.Sort(); worst = lags[lags.Count - 1]; mid = lags[lags.Count / 2]; lags.Clear(); }
            link.Put("trace", Link.Now(), "lost", kernel.Lost(), "bad", kernel.Bad, "lag", worst, "mid", mid, "reglost", reg == null ? null : (object)reg.Lost(), "disk", link.Dropped); }
    }

    // Задержки от события в ядре до отправки за минуту, мс: столько ящик может потерять при мгновенном сбросе. Шлём худшую и среднюю по счёту.
    readonly List<long> lags = new List<long>();
    static long Ms(long filetime) { return (filetime - 116444736000000000L) / 10000; }

    void OnKernel(Trace.Header h, IntPtr data, int len)
    {
        if (h.ProviderId == IMAGE)
        {
            if (h.Opcode != 10 && h.Opcode != 2 && h.Opcode != 3) return;
            Cursor d = new Cursor(data, len, 16); int owner = d.I(); if (owner != 0 && owner != 4) return;   // только ядро: драйверы
            d.At = 24; int stamp = d.I(); d.At = 56; string path = d.W(); if (path == "") return;
            link.Put(h.Opcode == 10 ? "drv+" : h.Opcode == 2 ? "drv-" : "drv", Ms(h.TimeStamp), "path", path, "built", (long)(uint)stamp);
            return;
        }
        if (h.ProviderId != PROCESS || h.Version < 3 || (h.Opcode != 1 && h.Opcode != 2 && h.Opcode != 3)) return;
        Cursor c = new Cursor(data, len, 8); int pid = c.I(), parent = c.I(), session = c.I(), exit = c.I(); c.At = h.Version >= 4 ? 36 : 32;
        string user = null; int mark = c.At;
        if (c.I() == 0) c.At = mark + 4; else { int at = mark + 16; int n = 8 + 4 * c.B(at + 1); c.At = at; user = User(new SecurityIdentifier(c.Bytes(n), 0)); }
        string image = c.A(), cmd = c.W();
        if (h.Opcode != 3) lock (lags) if (lags.Count < 5000) lags.Add(Link.Now() - Ms(h.TimeStamp));
        lock (names) { if (h.Opcode == 2) names.Remove(pid); else names[pid] = image; }
        if (h.Opcode == 2) { link.Put("ps-", Ms(h.TimeStamp), "pid", pid, "name", image, "exit", exit); return; }
        bool hidden = Private.Hidden(image);
        link.Put(h.Opcode == 1 ? "ps+" : "ps", Ms(h.TimeStamp), "pid", pid, "ppid", parent, "name", image, "ses", session, "user", user, "path", hidden ? null : PathOf(pid), "cmd", Private.Line(image, cmd));
    }

    string User(SecurityIdentifier sid)
    {
        string s; if (users.TryGetValue(sid.Value, out s)) return s;
        try { s = sid.Translate(typeof(NTAccount)).Value; s = s.Substring(s.IndexOf('\\') + 1); } catch (IdentityNotMappedException) { s = sid.Value; } catch (SystemException) { s = sid.Value; }
        users[sid.Value] = s; return s;
    }

    [DllImport("kernel32.dll", SetLastError = true)] static extern IntPtr OpenProcess(uint access, bool inherit, int pid);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern bool QueryFullProcessImageNameW(IntPtr h, uint flags, StringBuilder b, ref uint size);
    static string PathOf(int pid)
    {
        // Самое слабое право: только узнать путь. Память процессов не открывается, античиту это безразлично.
        IntPtr h = OpenProcess(0x1000, false, pid); if (h == IntPtr.Zero) return null;
        try { StringBuilder b = new StringBuilder(1024); uint n = 1024; return QueryFullProcessImageNameW(h, 0, b, ref n) ? b.ToString() : null; } finally { CloseHandle(h); }
    }

    // ---- реестр: кто, какой ключ и какое значение менял. Сами данные не пишутся: там бывают пароли.
    struct Change { public int Pid, Count; public string Op, Key, Value; public long At; }
    readonly Dictionary<string, Change> changes = new Dictionary<string, Change>(); readonly Dictionary<long, string> keys = new Dictionary<long, string>(); long skipped;

    void Registry()
    {
        reg = new Trace("HomeboxBlackboxReg", 0, REGISTRY, 0x100 | 0x200 | 0x1000 | 0x4000, OnRegistry);   // запись, удаление значения, создание и удаление ключа
        while (!stop)
        {
            Thread.Sleep(250); List<Change> now = null; long lost;
            lock (changes) { if (changes.Count > 0) { now = new List<Change>(changes.Values); changes.Clear(); } lost = skipped; skipped = 0; }
            if (now != null) foreach (Change c in now) { string who; lock (names) if (!names.TryGetValue(c.Pid, out who)) who = null; if (who != null && Private.Hidden(who)) continue; link.Put("reg", c.At, "pid", c.Pid, "name", who, "op", c.Op, "key", c.Key, "val", c.Value, "n", c.Count > 1 ? (object)c.Count : null); }
            if (lost > 0) link.Put("regskip", Link.Now(), "n", lost);
        }
    }

    void OnRegistry(Trace.Header h, IntPtr data, int len)
    {
        Cursor c = new Cursor(data, len, 0); string op, key, value = null; long obj;
        if (h.Id == 1)
        {
            long parent = c.L(); obj = c.L(); int status = c.I(); int made = c.I(); string b = c.W(), rel = c.W(), up;
            if (status != 0) return;
            if (b == "" && parent != 0 && keys.TryGetValue(parent, out up)) b = up;
            key = b == "" ? rel : b.TrimEnd('\\') + (rel == "" ? "" : "\\" + rel);
            if (keys.Count > 50000) keys.Clear(); keys[obj] = key;
            if (made != 1) return; op = "new";   // 1: ключ создан, 2: открыт существующий
        }
        else if (h.Id == 5) { obj = c.L(); if (c.I() != 0) return; c.I(); c.I(); key = c.W(); value = c.W(); op = "set"; }
        else if (h.Id == 6) { obj = c.L(); if (c.I() != 0) return; key = c.W(); value = c.W(); op = "delval"; }
        else if (h.Id == 3) { obj = c.L(); if (c.I() != 0) return; key = c.W(); op = "delkey"; }
        else return;
        if (key == "" && !keys.TryGetValue(obj, out key)) key = "?";
        string id = h.ProcessId + op + key + "|" + value; Change x;
        lock (changes)
        {
            if (changes.TryGetValue(id, out x)) { x.Count++; changes[id] = x; return; }
            if (changes.Count >= 200) { skipped++; return; }   // не больше 800 разных изменений в секунду
            x.Pid = (int)h.ProcessId; x.Count = 1; x.Op = op; x.Key = key; x.Value = value; x.At = Ms(h.TimeStamp); changes[id] = x;
        }
    }

    // ---- журналы Windows
    static readonly string[] CHANNELS = { "Application", "Setup", "Microsoft-Windows-Kernel-WHEA/Errors", "Microsoft-Windows-Kernel-WHEA/Operational", "Microsoft-Windows-Kernel-PnP/Configuration",
        "Microsoft-Windows-Kernel-Power/Thermal-Operational", "Microsoft-Windows-Kernel-Boot/Operational", "Microsoft-Windows-DriverFrameworks-UserMode/Operational", "Microsoft-Windows-CodeIntegrity/Operational",
        "Microsoft-Windows-Diagnostics-Performance/Operational", "Microsoft-Windows-Resource-Exhaustion-Detector/Operational", "Microsoft-Windows-Storage-Storport/Operational", "Microsoft-Windows-Ntfs/Operational",
        "Microsoft-Windows-WindowsUpdateClient/Operational", "Microsoft-Windows-Windows Defender/Operational" };

    void Logs()
    {
        // После загрузки сначала догоняем то, что Windows записала до старта службы: там 41, 6008 и код синего экрана.
        string mark = Path.Combine(dir, "logs-seen.txt"); DateTime since = DateTime.UtcNow.AddHours(-1), saved;
        if (File.Exists(mark) && DateTime.TryParse(File.ReadAllText(mark), CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out saved) && saved > DateTime.UtcNow.AddDays(-7)) since = saved;
        Watch("System", "*", since);
        foreach (string ch in CHANNELS) Watch(ch, "*[System[Level=1 or Level=2 or Level=3" + (ch.Contains("WHEA") || ch.Contains("PnP") ? " or Level=4 or Level=0" : "") + "]]", since);
        while (!stop) { DateTime now = DateTime.UtcNow; Thread.Sleep(20000); File.WriteAllText(mark, now.ToString("o")); }
    }

    void Watch(string channel, string query, DateTime since)
    {
        try
        {
            string from = "TimeCreated[@SystemTime>='" + since.ToString("yyyy-MM-ddTHH:mm:ss.fffZ") + "']";
            string old = query == "*" ? "*[System[" + from + "]]" : query.Replace("*[System[", "*[System[" + from + " and (").Replace("]]", ")]]");
            EventLogWatcher w = new EventLogWatcher(new EventLogQuery(channel, PathType.LogName, query));
            w.EventRecordWritten += delegate(object o, EventRecordWrittenEventArgs a) { if (a.EventRecord != null) using (a.EventRecord) Log(channel, a.EventRecord, false); };
            w.Enabled = true; watchers.Add(w);
            using (EventLogReader r = new EventLogReader(new EventLogQuery(channel, PathType.LogName, old)))
            { EventRecord e; int n = 0; while (n++ < 3000 && (e = r.ReadEvent()) != null) using (e) Log(channel, e, true); }
        }
        catch (EventLogException) { }   // канала нет в этой сборке Windows или он выключен
    }

    void Log(string channel, EventRecord e, bool old)
    {
        string text = null; try { text = e.FormatDescription(); } catch (EventLogException) { }
        StringBuilder data = new StringBuilder("{"); string xml = null; try { xml = e.ToXml(); } catch (EventLogException) { }
        if (xml != null)
        {
            int i = 0;
            foreach (Match m in Regex.Matches(xml, "<Data(?: Name=['\"]([^'\"]*)['\"])?>([^<]*)</Data>"))
            {
                if (i >= 40) break; if (i > 0) data.Append(',');
                string v = System.Net.WebUtility.HtmlDecode(m.Groups[2].Value);
                Json.Str(data, m.Groups[1].Success ? m.Groups[1].Value : "p" + i); data.Append(':'); Json.Str(data, v.Length > 300 ? v.Substring(0, 300) : v); i++;
            }
        }
        data.Append('}');
        if (text != null && text.Length > 900) text = text.Substring(0, 900);
        // Торрент-клиент может попасть в текст ошибки вместе с именем файла.
        if ((text != null && Private.Hidden(text)) || Private.Hidden(data.ToString())) { text = null; data.Length = 0; data.Append("{}"); }
        long at = e.TimeCreated.HasValue ? (e.TimeCreated.Value.ToUniversalTime().Ticks - 621355968000000000L) / 10000 : Link.Now();
        link.Put("log", at, "ch", channel, "rec", e.RecordId, "src", e.ProviderName, "id", e.Id, "lvl", (int)(e.Level ?? 0), "text", text, "data", new Json.Raw(data.ToString()), "old", old ? (object)true : null);
    }

    // ---- раз в секунду: система и самые занятые процессы
    [DllImport("ntdll.dll")] static extern int NtQuerySystemInformation(int cls, IntPtr buf, int len, out int need);
    [StructLayout(LayoutKind.Sequential)] struct Perf { public int cb; public IntPtr CommitTotal, CommitLimit, CommitPeak, PhysTotal, PhysAvail, Cache, KernelTotal, KernelPaged, KernelNonpaged, PageSize; public int Handles, Processes, Threads; }
    [DllImport("psapi.dll")] static extern bool GetPerformanceInfo(out Perf p, int size);
    [DllImport("pdh.dll", CharSet = CharSet.Unicode)] static extern int PdhOpenQueryW(string src, IntPtr user, out IntPtr q);
    [DllImport("pdh.dll", CharSet = CharSet.Unicode)] static extern int PdhAddEnglishCounterW(IntPtr q, string path, IntPtr user, out IntPtr c);
    [DllImport("pdh.dll")] static extern int PdhCollectQueryData(IntPtr q);
    [StructLayout(LayoutKind.Sequential)] struct PdhValue { public int Status; public double Value; }
    [DllImport("pdh.dll")] static extern int PdhGetFormattedCounterValue(IntPtr c, uint fmt, IntPtr type, out PdhValue v);

    // Счётчики производительности на этом ПК сломаны, поэтому диск спрашиваем у драйвера диска, а процессор у ядра. Из счётчиков нужна только частота.
    static readonly string[,] COUNTERS = { { "mhz", @"\Processor Information(_Total)\% Processor Performance" } };

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sec, uint how, uint flags, IntPtr t);
    [DllImport("kernel32.dll")] static extern bool DeviceIoControl(IntPtr h, uint code, IntPtr i, int il, byte[] o, int ol, out int got, IntPtr ov);

    // Все физические диски вместе: прочитано, записано, время в запросах, число запросов, очередь.
    static long[] Disks(List<IntPtr> disks)
    {
        long[] sum = new long[5]; byte[] d = new byte[88]; int got; bool any = false;
        foreach (IntPtr h in disks)
        {
            if (!DeviceIoControl(h, 0x70020, IntPtr.Zero, 0, d, d.Length, out got, IntPtr.Zero)) continue;   // IOCTL_DISK_PERFORMANCE
            any = true; sum[0] += BitConverter.ToInt64(d, 0); sum[1] += BitConverter.ToInt64(d, 8); sum[2] += BitConverter.ToInt64(d, 16) + BitConverter.ToInt64(d, 24);
            sum[3] += (long)BitConverter.ToUInt32(d, 40) + BitConverter.ToUInt32(d, 44); sum[4] += BitConverter.ToUInt32(d, 48);
        }
        return any ? sum : null;
    }

    // Время всех ядер в отложенных вызовах драйверов (DPC) и прерываниях, в долях по 100 нс.
    static long[] Drivers(IntPtr buf, int size)
    {
        int got; if (NtQuerySystemInformation(8, buf, size, out got) != 0) return null;
        long[] sum = new long[2]; for (int o = 0; o + 48 <= got; o += 48) { sum[0] += Marshal.ReadInt64(buf, o + 24); sum[1] += Marshal.ReadInt64(buf, o + 32); }
        return sum;
    }

    [DllImport("kernel32.dll")] static extern bool GetSystemTimes(out long idle, out long kernel, out long user);

    struct Last { public long Cpu, Io, Born; }

    void Vitals()
    {
        IntPtr q; List<KeyValuePair<string, IntPtr>> cs = new List<KeyValuePair<string, IntPtr>>();
        if (PdhOpenQueryW(null, IntPtr.Zero, out q) == 0)
        {
            for (int i = 0; i < COUNTERS.GetLength(0); i++) { IntPtr c; if (PdhAddEnglishCounterW(q, COUNTERS[i, 1], IntPtr.Zero, out c) == 0) cs.Add(new KeyValuePair<string, IntPtr>(COUNTERS[i, 0], c)); }
            PdhCollectQueryData(q);
        }
        Dictionary<int, Last> last = new Dictionary<int, Last>(); IntPtr buf = IntPtr.Zero; int size = 0, turn = 0; Stopwatch w = Stopwatch.StartNew(); double before = 0;
        Process me = Process.GetCurrentProcess();
        long idle0, all0, idle1, k1, u1; GetSystemTimes(out idle0, out k1, out u1); all0 = k1 + u1;
        List<IntPtr> disks = new List<IntPtr>();
        for (int i = 0; i < 16; i++) { IntPtr h = CreateFileW(@"\\.\PhysicalDrive" + i, 0, 3, IntPtr.Zero, 3, 0, IntPtr.Zero); if (h != new IntPtr(-1)) disks.Add(h); }
        int cpus = 48 * Environment.ProcessorCount; IntPtr cpuBuf = Marshal.AllocHGlobal(cpus); long[] d0 = Disks(disks), v0 = Drivers(cpuBuf, cpus);
        if (d0 == null) link.Put("fail", Link.Now(), "what", "диск", "err", "драйвер диска не отдаёт показания"); if (v0 == null) link.Put("fail", Link.Now(), "what", "нагрузка от драйверов", "err", "ядро не отдаёт показания");
        while (!stop)
        {
            Thread.Sleep(1000); long at = Link.Now(); double sec = w.Elapsed.TotalSeconds, dt = sec - before; before = sec;
            List<object> kv = new List<object>(); GetSystemTimes(out idle1, out k1, out u1);
            if (k1 + u1 > all0) { kv.Add("cpu"); kv.Add(100.0 - 100.0 * (idle1 - idle0) / (k1 + u1 - all0)); } idle0 = idle1; all0 = k1 + u1;
            if (cs.Count > 0 && PdhCollectQueryData(q) == 0)
                foreach (KeyValuePair<string, IntPtr> c in cs)
                {
                    PdhValue v; if (PdhGetFormattedCounterValue(c.Value, 0x200, IntPtr.Zero, out v) != 0) continue;
                    kv.Add(c.Key); kv.Add(v.Value);
                }
            long[] d1 = Disks(disks), v1 = Drivers(cpuBuf, cpus);
            if (d0 != null && d1 != null)
                kv.AddRange(new object[] { "rd", (d1[0] - d0[0]) / 1048576.0 / dt, "wr", (d1[1] - d0[1]) / 1048576.0 / dt, "lat", d1[3] > d0[3] ? (d1[2] - d0[2]) / 1e4 / (d1[3] - d0[3]) : 0.0, "queue", d1[4] });
            if (v0 != null && v1 != null) { double all = dt * 1e5 * Environment.ProcessorCount; kv.AddRange(new object[] { "dpc", (v1[0] - v0[0]) / all, "irq", (v1[1] - v0[1]) / all }); }
            d0 = d1; v0 = v1;
            Perf p; if (GetPerformanceInfo(out p, Marshal.SizeOf(typeof(Perf))))
            {
                double page = p.PageSize.ToInt64() / 1048576.0;
                kv.AddRange(new object[] { "free", (long)(p.PhysAvail.ToInt64() * page), "ram", (long)(p.PhysTotal.ToInt64() * page), "commit", (long)(p.CommitTotal.ToInt64() * page), "limit", (long)(p.CommitLimit.ToInt64() * page),
                    "pool", (long)(p.KernelNonpaged.ToInt64() * page), "procs", p.Processes, "threads", p.Threads, "handles", p.Handles });
            }
            link.Put("sys", at, kv.ToArray());
            if (turn++ % 2 == 0) try { Busy(ref buf, ref size, last, at, turn == 1 ? 1 : dt * 2, turn % 60 == 1); } catch (OutOfMemoryException) { }
            if (turn % 60 == 0) { me.Refresh(); link.Put("me", at, "cpu", me.TotalProcessorTime.TotalMilliseconds, "mb", me.WorkingSet64 >> 20); }
        }
    }

    // SystemProcessInformation: один вызов ядра на все процессы, без открытия каждого.
    void Busy(ref IntPtr buf, ref int size, Dictionary<int, Last> last, long at, double dt, bool full)
    {
        int need;
        while (true)
        {
            int e = size == 0 ? unchecked((int)0xC0000004) : NtQuerySystemInformation(5, buf, size, out need);
            if (e == 0) break; if (e != unchecked((int)0xC0000004)) return;
            size = size == 0 ? 1 << 20 : size * 2; if (buf != IntPtr.Zero) Marshal.FreeHGlobal(buf); buf = Marshal.AllocHGlobal(size);
        }
        StringBuilder b = new StringBuilder("["); IntPtr p = buf; Dictionary<int, bool> seen = new Dictionary<int, bool>();
        while (true)
        {
            int next = Marshal.ReadInt32(p), threads = Marshal.ReadInt32(p, 4), pid = (int)Marshal.ReadInt64(p, 80), handles = Marshal.ReadInt32(p, 96);
            long born = Marshal.ReadInt64(p, 32), cpu = Marshal.ReadInt64(p, 40) + Marshal.ReadInt64(p, 48), ws = Marshal.ReadInt64(p, 144), priv = Marshal.ReadInt64(p, 200);
            long io = Marshal.ReadInt64(p, 232) + Marshal.ReadInt64(p, 240); Last l; bool known = last.TryGetValue(pid, out l) && l.Born == born;
            double load = known ? (cpu - l.Cpu) / 1e5 / dt / Environment.ProcessorCount : 0, mb = known ? (io - l.Io) / 1048576.0 / dt : 0;
            l.Cpu = cpu; l.Io = io; l.Born = born; last[pid] = l; seen[pid] = true;
            if (pid != 0 && (full || load >= 0.3 || mb >= 1))
            {
                if (b.Length > 1) b.Append(',');
                // pid, процессор %, память МБ, своя память МБ, диск и сеть МБ/с, дескрипторы, потоки
                b.Append('[').Append(pid).Append(',').Append(Math.Round(load, 1).ToString(CultureInfo.InvariantCulture)).Append(',').Append(ws >> 20).Append(',').Append(priv >> 20).Append(',')
                    .Append(Math.Round(mb, 1).ToString(CultureInfo.InvariantCulture)).Append(',').Append(handles).Append(',').Append(threads).Append(']');
            }
            if (next == 0) break; p = IntPtr.Add(p, next);
        }
        List<int> gone = new List<int>(); foreach (int k in last.Keys) if (!seen.ContainsKey(k)) gone.Add(k); foreach (int k in gone) last.Remove(k);
        link.Put("top", at, "full", full ? (object)true : null, "p", new Json.Raw(b.Append(']').ToString()));
    }

    // ---- видеокарта: одна постоянно живущая nvidia-smi, а не новый процесс каждую секунду
    void Gpu()
    {
        string exe = Path.Combine(Environment.SystemDirectory, "nvidia-smi.exe"); if (!File.Exists(exe)) { link.Put("fail", Link.Now(), "what", "видеокарта", "err", "nvidia-smi не найдена"); return; }
        while (!stop)
        {
            ProcessStartInfo i = new ProcessStartInfo(exe, "--query-gpu=temperature.gpu,power.draw,utilization.gpu,clocks.gr,clocks.mem,memory.used,fan.speed,clocks_throttle_reasons.active,pstate --format=csv,noheader,nounits -l 2");
            i.UseShellExecute = false; i.RedirectStandardOutput = true; i.CreateNoWindow = true;
            using (smi = Process.Start(i))
            {
                string line;
                while (!stop && (line = smi.StandardOutput.ReadLine()) != null)
                {
                    string[] f = line.Split(','); if (f.Length < 9) { link.Put("gpuerr", Link.Now(), "text", line.Length > 200 ? line.Substring(0, 200) : line); continue; }
                    link.Put("gpu", Link.Now(), "temp", N(f[0]), "watt", N(f[1]), "load", N(f[2]), "mhz", N(f[3]), "mem", N(f[4]), "vram", N(f[5]), "fan", N(f[6]), "why", f[7].Trim(), "p", f[8].Trim());
                }
            }
            for (int s = 0; s < 30 && !stop; s++) Thread.Sleep(1000);
        }
    }
    static object N(string s) { double d; return double.TryParse(s.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out d) ? (object)d : null; }
}

// Потолок для службы и её nvidia-smi: не больше 3% процессора и 300 МБ памяти. Закрылась служба, закрылось и остальное.
static class Cap
{
    [StructLayout(LayoutKind.Sequential)] struct Basic { public long PerProcess, PerJob; public uint Flags; public UIntPtr MinWs, MaxWs; public uint Active; public UIntPtr Affinity; public uint Priority, Scheduling; }
    [StructLayout(LayoutKind.Sequential)] struct Extended { public Basic Basic; public ulong a, b, c, d, e, f; public UIntPtr ProcessMemory, JobMemory, PeakProcess, PeakJob; }
    [StructLayout(LayoutKind.Sequential)] struct Rate { public uint Flags, Value; }
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateJobObjectW(IntPtr a, string name);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr j, int cls, ref Extended x, int len);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr j, int cls, ref Rate x, int len);
    [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr j, IntPtr p);
    public static bool Set()
    {
        IntPtr j = CreateJobObjectW(IntPtr.Zero, null); Extended x = new Extended(); x.Basic.Flags = 0x2000 | 0x200; x.JobMemory = (UIntPtr)(300UL << 20);
        Rate r = new Rate(); r.Flags = 1 | 4; r.Value = 300;   // сотые доли процента от всего процессора
        return SetInformationJobObject(j, 9, ref x, Marshal.SizeOf(x)) & SetInformationJobObject(j, 15, ref r, Marshal.SizeOf(r)) & AssignProcessToJobObject(j, Process.GetCurrentProcess().Handle);
    }
}

sealed class Service : ServiceBase
{
    readonly string dir; Recorder rec;
    public Service(string dir) { this.dir = dir; ServiceName = "HomeboxBlackbox"; CanShutdown = true; CanStop = true; CanHandlePowerEvent = true; AutoLog = false; }
    protected override void OnStart(string[] args) { rec = Program.Begin(dir); }
    protected override void OnStop() { rec.Stop("stop"); }
    // При быстром запуске выключение похоже на сон: служба замирает вместе с ядром, и пропавший пульс не авария.
    protected override bool OnPowerEvent(PowerBroadcastStatus s) { rec.Power(s.ToString()); return true; }
    protected override void OnShutdown() { rec.Stop("shutdown"); }
}

static class Program
{
    public static Recorder Begin(string dir)
    {
        Dictionary<string, string> ini = new Dictionary<string, string>();
        foreach (string l in File.ReadAllLines(Path.Combine(dir, "blackbox.ini"))) { int i = l.IndexOf('='); if (i > 0) ini[l.Substring(0, i).Trim()] = l.Substring(i + 1).Trim(); }
        bool capped = Cap.Set(); string r;
        Link link = new Link(dir, ini["host"], int.Parse(ini["port"]), ini["token"]);
        Recorder rec = new Recorder(dir, link, !(ini.TryGetValue("registry", out r) && r == "0"));
        if (!capped) link.Put("fail", Link.Now(), "what", "потолок нагрузки", "err", "Windows не приняла ограничение");
        rec.Start(); return rec;
    }

    static int Main(string[] a)
    {
        string dir = a.Length > 0 ? a[0] : AppDomain.CurrentDomain.BaseDirectory;
        if (!Environment.UserInteractive && a.Length < 2) { ServiceBase.Run(new Service(dir)); return 0; }
        Recorder rec = Begin(dir); int sec = a.Length > 1 ? int.Parse(a[1]) : int.MaxValue / 1000;
        Thread.Sleep(sec * 1000); rec.Stop("stop"); return 0;
    }
}
