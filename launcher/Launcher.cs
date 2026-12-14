// Single-file launcher: the whole web/dist is embedded as resources, served from memory
// on 127.0.0.1 with the same headers as web/scripts/serve.mjs, and the browser is opened.
// Built by scripts/build_exe.py with the csc.exe that ships with Windows (.NET Framework 4.x).
//   mysql-codestyle.exe [--no-browser]
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

[assembly: AssemblyTitle("mysql-codestyle")]
[assembly: AssemblyProduct("mysql-codestyle")]

static class Launcher
{
    const int FirstPort = 48080;  // stable port keeps the page origin (theme in localStorage) between runs
    const int PortTries = 10;
    const string PingPath = "/__mysql_codestyle_ping";
    const int MaxClients = 64;          // simultaneous connections; a browser uses about 6
    const int HeaderDeadlineMs = 15000; // whole request head (slow clients are dropped)

    // Reuse only this build. A previous build may still have an unsaved document open.
    // The module ID belongs to the compiled EXE, including its embedded UI and rule bundle.
    static readonly string BuildId = typeof(Launcher).Module.ModuleVersionId.ToString("N");
    static byte[] Secret;
    static int active;
    static Icon consoleIcon;

    [DllImport("kernel32.dll")]
    static extern IntPtr GetConsoleWindow();

    [DllImport("user32.dll")]
    static extern IntPtr SendMessage(IntPtr window, uint message, IntPtr wParam, IntPtr lParam);

    sealed class Entry
    {
        public byte[] Data;   // stored bytes (gzip-compressed when Gzip)
        public bool Gzip;
        public string Mime;
        public string ETag;
    }

    static readonly Dictionary<string, Entry> Files = new Dictionary<string, Entry>(StringComparer.Ordinal);

    // Same policy as web/scripts/serve.mjs (Pyodide needs only 'wasm-unsafe-eval').
    static readonly string Csp = string.Join("; ", new[] {
        "default-src 'self'",
        "script-src 'self' 'wasm-unsafe-eval'",
        "worker-src 'self'",
        "connect-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data:",
        "font-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    });

    static readonly Dictionary<string, string> Mime = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase) {
        { ".txt", "text/plain; charset=utf-8" },
        { ".md", "text/plain; charset=utf-8" },
        { ".html", "text/html; charset=utf-8" },
        { ".js", "text/javascript; charset=utf-8" },
        { ".mjs", "text/javascript; charset=utf-8" },
        { ".css", "text/css; charset=utf-8" },
        { ".json", "application/json; charset=utf-8" },
        { ".wasm", "application/wasm" },
        { ".zip", "application/zip" },
        { ".whl", "application/zip" },
        { ".cfg", "text/plain; charset=utf-8" },
        { ".sql", "text/plain; charset=utf-8" },
        { ".svg", "image/svg+xml" },
        { ".png", "image/png" },
        { ".ico", "image/x-icon" },
    };

    static int Main(string[] args)
    {
        try { Console.OutputEncoding = Encoding.UTF8; } catch { }
        try { Console.Title = "mysql-codestyle"; } catch { }
        bool noBrowser = Array.IndexOf(args, "--no-browser") >= 0;

        try { LoadResources(); }
        catch (Exception ex) { return Fail("Не удалось прочитать встроенные файлы страницы (" + ex.GetType().Name + ")."); }
        if (!Files.ContainsKey("index.html")) return Fail("В exe нет index.html: пересоберите (build-exe.cmd).");

        // An earlier build may have released a lower port since our first launch.
        for (int p = FirstPort; p < FirstPort + PortTries; p++)
        {
            if (!IsOurServer(p)) continue;
            Console.WriteLine("Линтер уже запущен: http://127.0.0.1:" + p + "/");
            if (!noBrowser) OpenBrowser(p);
            Thread.Sleep(1500);
            return 0;
        }

        TcpListener listener = null;
        int port = 0;
        for (int i = 0; i < PortTries && listener == null; i++)
        {
            int p = FirstPort + i;
            try
            {
                var l = new TcpListener(IPAddress.Loopback, p);
                l.ExclusiveAddressUse = true;
                l.Start();
                listener = l;
                port = p;
            }
            catch (SocketException) { }  // try the next port
        }
        if (listener == null)
        {
            listener = new TcpListener(IPAddress.Loopback, 0);
            listener.Start();
            port = ((IPEndPoint)listener.LocalEndpoint).Port;
        }
        PublishSecret(port);

        string url = "http://127.0.0.1:" + port + "/";
        Console.WriteLine();
        Console.WriteLine("  mysql-codestyle (кодстайл MySQL) запущен: " + url);
        Console.WriteLine();
        if (noBrowser)
            Console.WriteLine("  Чтобы открыть линтер, вставьте адрес в браузер.");
        Console.WriteLine("  НЕ закрывайте это окно, пока пользуетесь страницей.");
        Console.WriteLine("  Чтобы выключить линтер, закройте окно (или нажмите Ctrl+C).");
        Console.WriteLine();
        Console.WriteLine("  Код проверяется прямо в браузере и никуда не отправляется.");
        if (!noBrowser)
        {
            SetConsoleIcon();
            OpenBrowser(port);
        }

        while (true)
        {
            TcpClient client;
            try { client = listener.AcceptTcpClient(); }
            catch (SocketException) { continue; }
            if (Interlocked.Increment(ref active) > MaxClients)
            {
                Interlocked.Decrement(ref active);
                try { client.Close(); } catch { }
                continue;
            }
            ThreadPool.QueueUserWorkItem(HandleClient, client);
        }
    }

    static void SetConsoleIcon()
    {
        try
        {
            IntPtr window = GetConsoleWindow();
            if (window == IntPtr.Zero) return;
            consoleIcon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location);
            if (consoleIcon == null) return;
            const uint setIcon = 0x0080; // WM_SETICON
            SendMessage(window, setIcon, IntPtr.Zero, consoleIcon.Handle);
            SendMessage(window, setIcon, new IntPtr(1), consoleIcon.Handle);
        }
        catch (ArgumentException) { }
        catch (System.ComponentModel.Win32Exception) { }
    }

    static int Fail(string message)
    {
        Console.WriteLine(message);
        Console.WriteLine("Нажмите Enter, чтобы закрыть окно.");
        try { Console.ReadLine(); } catch { }
        return 1;
    }

    static void LoadResources()
    {
        var asm = Assembly.GetExecutingAssembly();
        using (var sha = SHA1.Create())
        {
            foreach (string name in asm.GetManifestResourceNames())
            {
                bool gz;
                string rel;
                if (name.StartsWith("gz/", StringComparison.Ordinal)) { gz = true; rel = name.Substring(3); }
                else if (name.StartsWith("raw/", StringComparison.Ordinal)) { gz = false; rel = name.Substring(4); }
                else continue;
                byte[] data;
                using (var s = asm.GetManifestResourceStream(name))
                using (var ms = new MemoryStream())
                {
                    s.CopyTo(ms);
                    data = ms.ToArray();
                }
                string mime;
                if (!Mime.TryGetValue(Path.GetExtension(rel), out mime)) mime = "application/octet-stream";
                string etag = "\"" + BitConverter.ToString(sha.ComputeHash(data), 0, 10).Replace("-", "").ToLowerInvariant() + "\"";
                Files[rel] = new Entry { Data = data, Gzip = gz, Mime = mime, ETag = etag };
            }
        }
    }

    static string SecretFile(int port)
    {
        string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "mysql-codestyle");
        return Path.Combine(dir, "instance-" + BuildId + "-" + port + ".key");
    }

    static void PublishSecret(int port)
    {
        Secret = new byte[32];
        using (var rng = RandomNumberGenerator.Create()) rng.GetBytes(Secret);
        string file = SecretFile(port);
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(file));
            File.WriteAllText(file, Hex(Secret));
            EventHandler cleanup = (s, e) => { try { File.Delete(file); } catch { } };
            AppDomain.CurrentDomain.ProcessExit += cleanup;
            Console.CancelKeyPress += (s, e) => cleanup(s, e);
        }
        catch { }  // without the file a second start opens a new instance on the next port
    }

    static string Hex(byte[] b)
    {
        return BitConverter.ToString(b).Replace("-", "").ToLowerInvariant();
    }

    static string Proof(byte[] secret, string nonce)
    {
        using (var h = new HMACSHA256(secret))
            return Hex(h.ComputeHash(Encoding.ASCII.GetBytes(BuildId + ":" + nonce)));
    }

    static bool IsOurServer(int port)
    {
        try
        {
            string file = SecretFile(port);
            if (!File.Exists(file)) return false;
            byte[] secret = new byte[32];
            string hex = File.ReadAllText(file).Trim();
            if (hex.Length != 64) return false;
            for (int i = 0; i < 32; i++) secret[i] = Convert.ToByte(hex.Substring(i * 2, 2), 16);
            byte[] n = new byte[16];
            using (var rng = RandomNumberGenerator.Create()) rng.GetBytes(n);
            string nonce = Hex(n);
            var req = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:" + port + PingPath + "?n=" + nonce);
            req.Proxy = null;
            req.AllowAutoRedirect = false;
            req.Timeout = 1500;
            req.ReadWriteTimeout = 1500;
            using (var resp = (HttpWebResponse)req.GetResponse())
            using (var r = new StreamReader(resp.GetResponseStream()))
                return r.ReadToEnd().Trim() == Proof(secret, nonce);
        }
        catch { return false; }
    }

    static void OpenBrowser(int port)
    {
        try { Process.Start(new ProcessStartInfo("http://127.0.0.1:" + port + "/") { UseShellExecute = true }); }
        catch { Console.WriteLine("  Не удалось открыть браузер. Вставьте адрес вручную: http://127.0.0.1:" + port + "/"); }
    }

    // ---- HTTP/1.1 (GET/HEAD only, keep-alive) ----

    static void HandleClient(object state)
    {
        var client = (TcpClient)state;
        try
        {
            Serve(client);
        }
        finally { Interlocked.Decrement(ref active); }
    }

    static void Serve(TcpClient client)
    {
        try
        {
            using (client)
            using (NetworkStream ns = client.GetStream())
            {
                client.NoDelay = true;
                client.ReceiveTimeout = HeaderDeadlineMs;
                client.SendTimeout = 60000;
                var input = new BufferedStream(ns, 8192);
                while (true)
                {
                    string requestLine = ReadLine(input);
                    if (requestLine == null) return;
                    if (requestLine.Length == 0) continue;
                    var started = Stopwatch.StartNew();
                    var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                    int total = requestLine.Length;
                    while (true)
                    {
                        string h = ReadLine(input);
                        if (h == null) return;
                        if (started.ElapsedMilliseconds > HeaderDeadlineMs) return;
                        if (h.Length == 0) break;
                        total += h.Length;
                        if (total > 65536) return;
                        int c = h.IndexOf(':');
                        if (c > 0) headers[h.Substring(0, c).Trim()] = h.Substring(c + 1).Trim();
                    }
                    if (!Respond(ns, requestLine, headers)) return;
                }
            }
        }
        catch (IOException) { }
        catch (SocketException) { }
        catch (ObjectDisposedException) { }
    }

    static string ReadLine(Stream s)
    {
        var sb = new StringBuilder();
        while (true)
        {
            int b = s.ReadByte();
            if (b < 0) return sb.Length == 0 ? null : sb.ToString();
            if (b == '\n') break;
            if (b != '\r') sb.Append((char)b);
            if (sb.Length > 16384) return null;
        }
        return sb.ToString();
    }

    static string Header(Dictionary<string, string> h, string name)
    {
        string v;
        return h.TryGetValue(name, out v) ? v : "";
    }

    static bool Respond(Stream ns, string requestLine, Dictionary<string, string> headers)
    {
        string[] parts = requestLine.Split(' ');
        if (parts.Length != 3 || !parts[1].StartsWith("/", StringComparison.Ordinal))
        {
            Simple(ns, "400 Bad Request", "", false, false);
            return false;
        }
        string method = parts[0], target = parts[1], version = parts[2];
        string conn = Header(headers, "Connection").ToLowerInvariant();
        bool keepAlive = version == "HTTP/1.1" ? !conn.Contains("close") : conn.Contains("keep-alive");
        bool head = method == "HEAD";
        if (method != "GET" && !head)
        {
            Simple(ns, "405 Method Not Allowed", "Allow: GET, HEAD\r\n", false, false);
            return false;
        }

        string path = target;
        string query = "";
        int q = path.IndexOfAny(new[] { '?', '#' });
        if (q >= 0)
        {
            if (path[q] == '?') query = path.Substring(q + 1);
            path = path.Substring(0, q);
        }
        try { path = Uri.UnescapeDataString(path); }
        catch { Simple(ns, "400 Bad Request", "", keepAlive, head); return keepAlive; }

        if (path == PingPath)
        {
            string nonce = query.StartsWith("n=", StringComparison.Ordinal) ? query.Substring(2) : "";
            if (nonce.Length != 32 || Secret == null)
            {
                Simple(ns, "400 Bad Request", "", keepAlive, head);
                return keepAlive;
            }
            Send(ns, "200 OK", "text/plain; charset=utf-8", Encoding.ASCII.GetBytes(Proof(Secret, nonce)), "Cache-Control: no-store\r\n", keepAlive, head);
            return keepAlive;
        }
        if (path.EndsWith("/", StringComparison.Ordinal)) path += "index.html";

        Entry e;
        if (!Files.TryGetValue(path.Substring(1), out e))
        {
            Send(ns, "404 Not Found", "text/plain; charset=utf-8", Encoding.ASCII.GetBytes("Not found"), "", keepAlive, head);
            return keepAlive;
        }

        var extra = new StringBuilder();
        extra.Append("X-Content-Type-Options: nosniff\r\n");
        extra.Append("X-Frame-Options: DENY\r\n");
        extra.Append("Referrer-Policy: no-referrer\r\n");
        extra.Append("Cross-Origin-Opener-Policy: same-origin\r\n");
        extra.Append("Cross-Origin-Resource-Policy: same-origin\r\n");
        extra.Append("Permissions-Policy: camera=(), microphone=(), geolocation=()\r\n");
        extra.Append("Content-Security-Policy: ").Append(Csp).Append("\r\n");
        // Revalidate every time: a newer exe on the same port must never mix with cached files.
        extra.Append("Cache-Control: no-cache\r\n");
        extra.Append("ETag: ").Append(e.ETag).Append("\r\n");
        if (e.Gzip) extra.Append("Vary: Accept-Encoding\r\n");

        if (Header(headers, "If-None-Match") == e.ETag)
        {
            WriteHead(ns, "304 Not Modified", null, -1, extra.ToString(), keepAlive);
            return keepAlive;
        }

        byte[] body = e.Data;
        if (e.Gzip)
        {
            if (Header(headers, "Accept-Encoding").IndexOf("gzip", StringComparison.OrdinalIgnoreCase) >= 0)
                extra.Append("Content-Encoding: gzip\r\n");
            else
                body = Gunzip(e.Data);
        }
        Send(ns, "200 OK", e.Mime, body, extra.ToString(), keepAlive, head);
        return keepAlive;
    }

    static byte[] Gunzip(byte[] data)
    {
        using (var src = new GZipStream(new MemoryStream(data), CompressionMode.Decompress))
        using (var ms = new MemoryStream())
        {
            src.CopyTo(ms);
            return ms.ToArray();
        }
    }

    static void Simple(Stream ns, string status, string extra, bool keepAlive, bool head)
    {
        Send(ns, status, "text/plain; charset=utf-8", Encoding.ASCII.GetBytes(status), extra, keepAlive, head);
    }

    static void Send(Stream ns, string status, string mime, byte[] body, string extra, bool keepAlive, bool head)
    {
        WriteHead(ns, status, mime, body.Length, extra, keepAlive);
        if (!head) ns.Write(body, 0, body.Length);
        ns.Flush();
    }

    static void WriteHead(Stream ns, string status, string mime, long length, string extra, bool keepAlive)
    {
        var sb = new StringBuilder();
        sb.Append("HTTP/1.1 ").Append(status).Append("\r\n");
        if (mime != null) sb.Append("Content-Type: ").Append(mime).Append("\r\n");
        if (length >= 0) sb.Append("Content-Length: ").Append(length).Append("\r\n");
        sb.Append(extra);
        sb.Append("Connection: ").Append(keepAlive ? "keep-alive" : "close").Append("\r\n\r\n");
        byte[] h = Encoding.ASCII.GetBytes(sb.ToString());
        ns.Write(h, 0, h.Length);
        if (length < 0) ns.Flush();
    }
}
