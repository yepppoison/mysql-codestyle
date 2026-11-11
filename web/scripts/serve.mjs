// Minimal dependency-free static server for web/dist with the production headers
// (same set as documented in README for static hosting).
//   node scripts/serve.mjs [dir=dist] [port=8080] [--no-csp] [--open]
// --open: open the page in the browser, only after the server is listening (a busy port is an
// error: the browser must never show a page served by another process).
import { spawn } from "node:child_process";
import http from "node:http";
import fs from "node:fs";
import path from "node:path";

const args = process.argv.slice(2).filter(a => !a.startsWith("--"));
const PORT = Number(args[1] || 8080);
const NO_CSP = process.argv.includes("--no-csp");
const OPEN = process.argv.includes("--open");
// real path: links / junctions inside the served folder must not lead outside of it
let ROOT;
try {
  ROOT = fs.realpathSync(path.resolve(args[0] || "dist"));
} catch {
  console.error("Папка веб-сборки недоступна. Соберите страницу по инструкции в README.md.");
  process.exit(1);
}
const inRoot = p => p === ROOT || p.startsWith(ROOT + path.sep);

// Minimal CSP that Pyodide needs: 'wasm-unsafe-eval' to compile WebAssembly.
// No 'unsafe-eval', no external origins.
export const CSP = [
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
].join("; ");

const MIME = {
  ".txt": "text/plain; charset=utf-8",
  ".md": "text/plain; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".wasm": "application/wasm",
  ".zip": "application/zip",
  ".whl": "application/zip",
  ".cfg": "text/plain; charset=utf-8",
  ".sql": "text/plain; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".ico": "image/x-icon",
};

const server = http.createServer((req, res) => {
  if (req.method !== "GET" && req.method !== "HEAD") {
    res.writeHead(405, { Allow: "GET, HEAD" }).end();
    return;
  }
  let rel;
  try {
    rel = decodeURIComponent(new URL(req.url, "http://localhost").pathname);
  } catch {
    res.writeHead(400).end(); // malformed percent-encoding must not crash the server
    return;
  }
  if (rel.includes("\0")) {
    res.writeHead(400).end();
    return;
  }
  if (rel.endsWith("/")) rel += "index.html";
  let file = path.resolve(ROOT, "." + rel);
  if (!inRoot(file)) {
    res.writeHead(403).end();
    return;
  }
  try {
    file = fs.realpathSync(file);
  } catch {
    res.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" }).end("Not found");
    return;
  }
  if (!inRoot(file)) {
    res.writeHead(403).end();
    return;
  }
  fs.stat(file, (err, st) => {
    if (err || !st.isFile()) {
      res.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" }).end("Not found");
      return;
    }
    const headers = {
      "Content-Type": MIME[path.extname(file).toLowerCase()] || "application/octet-stream",
      "Content-Length": st.size,
      "X-Content-Type-Options": "nosniff",
      "X-Frame-Options": "DENY",
      "Referrer-Policy": "no-referrer",
      "Cross-Origin-Opener-Policy": "same-origin",
      "Cross-Origin-Resource-Policy": "same-origin",
      "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
      "Cache-Control": rel.includes("/pyodide/") || rel.includes("/wheels/") || rel.includes("/assets/")
        ? "public, max-age=86400" : "no-cache",
    };
    if (!NO_CSP) headers["Content-Security-Policy"] = CSP;
    res.writeHead(200, headers);
    if (req.method === "HEAD") return res.end();
    const stream = fs.createReadStream(file);
    stream.on("error", () => res.destroy());
    stream.pipe(res);
  });
});
server.headersTimeout = 15_000;
server.requestTimeout = 60_000;
server.maxConnections = 64;
server.on("error", err => {
  console.error(err.code === "EADDRINUSE"
    ? `Порт ${PORT} занят. Освободите порт или укажите другой при запуске.`
    : `Не удалось запустить локальный сервер (${err.code ?? "код ошибки недоступен"}).`);
  process.exit(1);
});
server.listen(PORT, "127.0.0.1", () => {
  const url = `http://127.0.0.1:${PORT}/`;
  console.log(`Линтер запущен: ${url} (политика безопасности ${NO_CSP ? "отключена" : "включена"})`);
  if (OPEN) {
    const [cmd, cmdArgs] = process.platform === "win32" ? ["cmd", ["/c", "start", "", url]]
      : [process.platform === "darwin" ? "open" : "xdg-open", [url]];
    spawn(cmd, cmdArgs, { stdio: "ignore", detached: true }).on("error", () => {
      console.error(`Не удалось открыть браузер. Вставьте адрес вручную: ${url}`);
    }).unref();
  }
});
