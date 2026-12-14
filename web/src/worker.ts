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
let clearPreviewFn: PyProxy = null;
let previewTimer = 0;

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
  const res = await fetch(url, { mode: "same-origin", redirect: "error" });
  if (!res.ok) throw new BundleError(`Не удалось загрузить ${rel}. Код HTTP ${res.status}.`);
  const buf = await res.arrayBuffer();
  const got = await sha256(buf);
  if (got !== expected) throw new BundleError(`Контрольная сумма ${rel} не совпадает со списком файлов сборки.`);
  return new Uint8Array(buf);
}

const PY_GLUE = `
import json, logging
logging.getLogger("sqlfluff").setLevel(logging.CRITICAL + 10)
from sqlfluff_dbsp.runner import PreviewCache, lint_text, fix_text, meta
CFG = "/bundle/sqlfluff.cfg"
_preview = PreviewCache()
_clear_preview = _preview.clear

def _lint(text, fragment):
    return json.dumps(lint_text(text, CFG, fragment=bool(fragment), preview=_preview), ensure_ascii=False)

def _fix(text, fragment, rename=False):
    result = fix_text(text, CFG, fragment=bool(fragment), rename=bool(rename), preview=_preview)
    return json.dumps(result, ensure_ascii=False)

lint_text("SELECT 1 AS a;\\n", CFG)  # прогреть движок, не занимая память превью
json.dumps(meta(), ensure_ascii=False)
`;

async function init(base: string) {
  const t0 = performance.now();
  if (new URL(base).origin !== self.location.origin) throw new BundleError("Недопустимый адрес сборки.");
  progress("Загрузка manifest.json");
  const mres = await fetch(new URL("manifest.json", base), { cache: "no-cache", mode: "same-origin", redirect: "error" });
  if (!mres.ok) throw new BundleError("Не удалось загрузить manifest.json. Соберите веб-версию по инструкции в README.md.");
  const manifest = (await mres.json()) as Manifest;
  // loadPackage принимает и URL. В офлайн-сборке допустимы только имена локальных пакетов.
  if (!manifest.pyodide_packages.every(name => /^[\w-]+$/.test(name))
      || !manifest.wheels.every(name => /^[\w.+-]+\.whl$/.test(name))) {
    throw new BundleError("Недопустимое имя пакета в manifest.json.");
  }

  progress("Загрузка Pyodide");
  const indexURL = new URL("pyodide/", base).href;
  const pyodideUrl = new URL("pyodide.mjs", indexURL).href;
  const { loadPyodide } = await import(/* @vite-ignore */ pyodideUrl);
  const py = await loadPyodide({
    indexURL,
    packageBaseUrl: indexURL,
    stdout: () => {},
    stderr: () => {},
  });

  progress("Загрузка пакетов Python");
  let failed = false;
  await py.loadPackage(manifest.pyodide_packages, {
    checkIntegrity: true, messageCallback: () => {}, errorCallback: () => { failed = true; },
  });
  if (failed) throw new BundleError("Не удалось загрузить пакеты Python. Проверьте файлы локальной сборки.");

  progress("Установка SQLFluff и плагина");
  py.FS.mkdirTree("/bundle/wheels");
  await Promise.all(manifest.wheels.map(async w => {
    py.FS.writeFile("/bundle/wheels/" + w, await fetchVerified(base, "wheels/" + w, manifest));
  }));
  py.FS.writeFile("/bundle/sqlfluff.cfg", await fetchVerified(base, manifest.config.path, manifest));
  const micropip = py.pyimport("micropip");
  try {
    // Обычный вызов из JS передал бы объект как keep_going и оставил поиск зависимостей в PyPI.
    await micropip.install.callKwargs(manifest.wheels.map(w => "emfs:/bundle/wheels/" + w), { deps: false });
  } finally {
    micropip.destroy();
  }

  progress("Подготовка правил");
  const meta = JSON.parse(await py.runPythonAsync(PY_GLUE));
  lintFn = py.globals.get("_lint");
  fixFn = py.globals.get("_fix");
  clearPreviewFn = py.globals.get("_clear_preview");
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
      // Если превью не запросили, освободить дерево и текст даже при пустом редакторе.
      self.clearTimeout(previewTimer);
      previewTimer = self.setTimeout(() => clearPreviewFn(), 30_000);
      post({ type: "lint", id: msg.id, violations, ms: Math.round(performance.now() - t) });
    } else if (msg.type === "fix") {
      const t = performance.now();
      const result = JSON.parse(fixFn(msg.text, msg.fragment, !!msg.rename));
      self.clearTimeout(previewTimer);
      post({ type: "fix", id: msg.id, result, ms: Math.round(performance.now() - t) });
    }
  } catch (err) {
    if (msg.type !== "init") clearPreviewFn?.();
    const message = err instanceof BundleError ? err.message : msg.type === "init"
      ? "Не удалось подготовить движок. Обновите страницу. Если ошибка повторится, проверьте сборку."
      : "Внутренняя ошибка движка. Попробуйте проверить фрагмент или обновите страницу.";
    post({ type: "error", id: "id" in msg ? msg.id : undefined, message });
  }
};
