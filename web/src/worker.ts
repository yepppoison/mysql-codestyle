/// <reference lib="webworker" />
// Pyodide + SQLFluff + sqlfluff-dbsp in a Web Worker. Everything is loaded from
// the same origin (web/public, built by scripts/build_bundle.py) and verified
// against sha256 from manifest.json. The SQL text never leaves this worker.
import type { Manifest, WorkerRequest, WorkerResponse } from "./types";

declare const self: DedicatedWorkerGlobalScope;

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type PyProxy = any;

class BundleError extends Error {}

let lintFn: PyProxy = null;
let fixFn: PyProxy = null;

function post(msg: WorkerResponse) {
  self.postMessage(msg);
}

function progress(text: string) {
  post({ type: "progress", text });
}

async function sha256(buf: ArrayBuffer): Promise<string> {
  const d = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(d)).map(b => b.toString(16).padStart(2, "0")).join("");
}

async function fetchVerified(base: string, rel: string, manifest: Manifest): Promise<Uint8Array> {
  const expected = manifest.files[rel]?.sha256;
  if (!expected) throw new BundleError(`${rel} нет в списке файлов сборки.`);
  // The hash in the query string makes the URL unique per content: wheels are cached for a long
  // time, and a rebuilt plugin of the same version must not be taken from the HTTP cache.
  const url = new URL(rel, base);
  url.searchParams.set("h", expected.slice(0, 16));
  const res = await fetch(url);
  if (!res.ok) throw new BundleError(`Не удалось загрузить ${rel}. Код HTTP ${res.status}.`);
  const buf = await res.arrayBuffer();
  const got = await sha256(buf);
  if (got !== expected) throw new BundleError(`Контрольная сумма ${rel} не совпадает со списком файлов сборки.`);
  return new Uint8Array(buf);
}

const PY_GLUE = `
import json, logging
logging.getLogger("sqlfluff").setLevel(logging.CRITICAL + 10)
from sqlfluff_dbsp.runner import lint_text, fix_text, meta
CFG = "/bundle/sqlfluff.cfg"

def _lint(text, fragment):
    return json.dumps(lint_text(text, CFG, fragment=bool(fragment)), ensure_ascii=False)

def _fix(text, fragment, rename=False):
    return json.dumps(fix_text(text, CFG, fragment=bool(fragment), rename=bool(rename)), ensure_ascii=False)

_lint("SELECT 1 AS a;\\n", False)  # warm up: rule pack and dialect are built once
json.dumps(meta(), ensure_ascii=False)
`;

async function init(base: string) {
  const t0 = performance.now();
  progress("Загрузка manifest.json");
  const mres = await fetch(new URL("manifest.json", base), { cache: "no-cache" });
  if (!mres.ok) throw new BundleError("Не удалось загрузить manifest.json. Соберите веб-версию по инструкции в README.md.");
  const manifest = (await mres.json()) as Manifest;

  progress("Загрузка Pyodide");
  const pyodideUrl = new URL("pyodide/pyodide.mjs", base).href;
  const { loadPyodide } = await import(/* @vite-ignore */ pyodideUrl);
  const py = await loadPyodide({
    indexURL: new URL("pyodide/", base).href,
    stdout: () => {},
    stderr: () => {},
  });

  progress("Загрузка пакетов Python");
  await py.loadPackage(manifest.pyodide_packages, { messageCallback: () => {}, errorCallback: () => {} });

  progress("Установка SQLFluff и плагина");
  py.FS.mkdirTree("/bundle/wheels");
  for (const w of manifest.wheels) {
    py.FS.writeFile("/bundle/wheels/" + w, await fetchVerified(base, "wheels/" + w, manifest));
  }
  py.FS.writeFile("/bundle/sqlfluff.cfg", await fetchVerified(base, manifest.config.path, manifest));
  const micropip = py.pyimport("micropip");
  await micropip.install(manifest.wheels.map(w => "emfs:/bundle/wheels/" + w), { deps: false });

  progress("Подготовка правил");
  const meta = JSON.parse(await py.runPythonAsync(PY_GLUE));
  lintFn = py.globals.get("_lint");
  fixFn = py.globals.get("_fix");
  post({ type: "ready", manifest, meta, ms: Math.round(performance.now() - t0) });
}

self.onmessage = async (e: MessageEvent<WorkerRequest>) => {
  const msg = e.data;
  try {
    if (msg.type === "init") {
      await init(msg.base);
    } else if (msg.type === "lint") {
      const t = performance.now();
      const violations = JSON.parse(lintFn(msg.text, msg.fragment));
      post({ type: "lint", id: msg.id, violations, ms: Math.round(performance.now() - t) });
    } else if (msg.type === "fix") {
      const t = performance.now();
      const result = JSON.parse(fixFn(msg.text, msg.fragment, !!msg.rename));
      post({ type: "fix", id: msg.id, result, ms: Math.round(performance.now() - t) });
    }
  } catch (err) {
    const message = err instanceof BundleError ? err.message : msg.type === "init"
      ? "Не удалось подготовить движок. Обновите страницу. Если ошибка повторится, проверьте сборку."
      : "Внутренняя ошибка движка. Попробуйте проверить фрагмент или обновите страницу.";
    post({ type: "error", id: "id" in msg ? msg.id : undefined, message });
  }
};
