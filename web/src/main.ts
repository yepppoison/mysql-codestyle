// Page controller: wires the engine (Pyodide worker), the editor workspace and the results panel.
// The check runs by itself: after a paste, an opened file or a pause in typing. The fixed variant
// is generated on demand for long documents.
import { Engine, EngineError, EngineState } from "./engine";
import type { FixResult, Violation } from "./types";
import { clearDiagnostics, showDiagnostics } from "./ui/editor";
import { copyText, downloadText, FileTooLargeError, readSqlFile, withSqlExtension } from "./ui/files";
import { applyFilter, renderBlocked, renderMessage, renderResults, reportText, Show } from "./ui/results";
import { initSplitter } from "./ui/splitter";
import { initTheme } from "./ui/theme";
import { toast } from "./ui/toast";
import { Workspace } from "./ui/workspace";
import "./style.css";

const LINT_TIMEOUT_MS = 60_000;
const FIX_TIMEOUT_MS = 180_000;
const MANUAL_FIX_LINES = 1000;
/** pause in typing before the automatic check */
const DEBOUNCE_MS = 700;

// ---------------------------------------------------------------- elements
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const statusEl = $("engine-status");
const resultsEl = $("results");
const resultsHead = $("results-head");
const filterInput = $<HTMLInputElement>("results-filter");
const btnStop = $<HTMLButtonElement>("btn-stop");
const btnApplyAll = $<HTMLButtonElement>("btn-apply-all");
const btnPrepareFix = $<HTMLButtonElement>("btn-prepare-fix");
const btnCopyFixed = $<HTMLButtonElement>("btn-copy-fixed");
const btnDownloadFixed = $<HTMLButtonElement>("btn-download-fixed");
const btnReport = $<HTMLButtonElement>("btn-report");
const renameBox = $<HTMLInputElement>("rename-toggle");
const fileInput = $<HTMLInputElement>("file-input");
const fileNameEl = $("file-name");
const eolEl = $("eol");
const cursorEl = $("cursor");
const compareSummary = $("compare-summary");
const layout = $("layout");

// ---------------------------------------------------------------- state
interface State {
  fileName: string;
  busy: boolean;
  /** result of the last check, null before the first one */
  violations: Violation[] | null;
  /** the code changed after the last check */
  stale: boolean;
  /** last fixed variant shown on the right, null when none / outdated */
  fix: FixResult | null;
  /** a check was requested while another one was running */
  pending: boolean;
  /** stopped by the user: no automatic check until the code changes */
  stopped: boolean;
  show: Show;
  /** the next editor change comes from "apply all fixes": it is already checked */
  skipChange: boolean;
}

const state: State = {
  fileName: "query.sql", busy: false, violations: null, stale: false, fix: null,
  pending: false, stopped: false, show: "all", skipChange: false,
};
let debounce = 0;
let revision = 0;

const isFragment = () => document.querySelector<HTMLInputElement>('input[name="mode"]:checked')?.value === "fragment";

// ---------------------------------------------------------------- workspace (editors)
const workspace = new Workspace($("editor"), $("compare"), {
  onChange: onCodeChange,
  onCursor: (line, col) => (cursorEl.textContent = `${line}:${col}`),
  onEol: eol => (eolEl.textContent = eol === "\r\n" ? "CRLF" : "LF"),
});
workspace.openCompare();
layout.classList.add("comparing");

function setEngineStatus(engineState: EngineState | "busy", text: string) {
  statusEl.dataset.state = engineState;
  statusEl.querySelector(".label")!.textContent = text;
}

function updateButtons() {
  const fix = availableFix();
  btnStop.disabled = !state.busy;
  btnApplyAll.disabled = !fix?.changed;
  btnCopyFixed.disabled = btnDownloadFixed.disabled = !fix;
  btnPrepareFix.hidden = !manualFix() || state.fix !== null;
  btnPrepareFix.disabled = !canPrepareFix();
  btnReport.disabled = !state.violations || state.stale;
}

function manualFix(): boolean {
  return workspace.view.state.doc.lines >= MANUAL_FIX_LINES;
}

function availableFix(): FixResult | null {
  return state.busy || state.stale ? null : state.fix;
}

function canPrepareFix(): boolean {
  return manualFix() && !state.fix && state.violations !== null && !state.stale
    && !state.busy && engine.state === "ready";
}

function onCodeChange() {
  if (state.skipChange) {
    state.skipChange = false;
    return;
  }
  invalidate();
  scheduleCheck();
}

function invalidate() {
  const current = ++revision;
  if (state.violations) {
    state.stale = true;
    resultsEl.classList.add("stale");
  }
  state.fix = null;
  compareSummary.textContent = "";
  compareSummary.title = "";
  // The editor callback runs inside a CodeMirror transaction.
  queueMicrotask(() => {
    if (current === revision && !state.fix && workspace.fixedText()) workspace.setFixedText("");
  });
  state.stopped = false;
  updateButtons();
}

function scheduleCheck(delay = DEBOUNCE_MS) {
  window.clearTimeout(debounce);
  debounce = window.setTimeout(runCheck, delay);
}

function loadText(text: string, name?: string) {
  if (text.startsWith("﻿")) text = text.slice(1);
  if (name) {
    state.fileName = name;
    fileNameEl.textContent = name;
  }
  invalidate();
  state.violations = null;
  state.stale = false;
  clearDiagnostics(workspace.view);
  resultsEl.classList.remove("stale");
  resultsHead.hidden = true;
  workspace.load(text); // triggers onCodeChange -> automatic check
  scheduleCheck(0);
  updateButtons();
}

// ---------------------------------------------------------------- engine
const base = new URL("./", document.baseURI).href;
const engine = new Engine(base, (engineState, text) => {
  if (!state.busy) setEngineStatus(engineState, text);
  updateButtons();
  if (engineState === "ready" && engine.manifest) {
    renderVersions();
    if ((state.pending || state.stale || !state.violations) && workspace.text().trim() && !state.stopped) {
      scheduleCheck(0);
    }
  }
});

function renderVersions() {
  const m = engine.manifest!;
  const footer = $("versions");
  footer.replaceChildren();
  const parts: [string, string][] = [
    ["версия", document.querySelector<HTMLMetaElement>('meta[name="application-version"]')!.content],
    ["SQLFluff", m.sqlfluff],
    ["плагин", `${m.plugin.name} ${m.plugin.version}`],
    ["конфиг", m.config.sha256.slice(0, 12)],
    ["Pyodide", m.pyodide],
    ["сборка", new Date(m.build_date).toLocaleDateString("ru-RU")],
  ];
  for (const [k, v] of parts) {
    const s = document.createElement("span");
    s.className = "ver";
    s.dataset.key = k;
    s.append(`${k}: `);
    const b = document.createElement("b");
    b.textContent = v;
    s.append(b);
    footer.append(s);
  }
  const notices = document.createElement("a");
  notices.href = "./third-party.html";
  notices.target = "_blank";
  notices.rel = "noopener";
  notices.textContent = "Сторонние компоненты";
  footer.append(notices);
}

// ---------------------------------------------------------------- check / fix
function showViolations(list: Violation[], ms: number) {
  state.violations = list;
  state.stale = false;
  resultsEl.classList.remove("stale");
  showDiagnostics(workspace.view, list);
  renderResults(resultsEl, list, {
    ms, fragment: isFragment(), onJump: (l, c) => workspace.jump(l, c),
  }, state.show);
  resultsHead.hidden = false;
  applyFilter(resultsEl, filterInput.value);
  updateButtons();
}

function showFix(fix: FixResult) {
  state.fix = fix;
  workspace.setFixedText(fix.fixed);
  const renamed = fix.renamed?.length ? `, переименовано: ${fix.renamed.length}` : "";
  const blocked = fix.blocked?.length ? `, не применено (небезопасно): ${fix.blocked.length}` : "";
  compareSummary.textContent = fix.changed
    ? `исправлено автоматически: ${fix.fixed_count}${renamed}${blocked}, осталось вручную: ${fix.remaining}`
    : `автоматически исправлять нечего${blocked}`;
  compareSummary.title = [
    ...(fix.renamed ?? []).map(([a, b]) => `${a} → ${b}`),
    ...(fix.rename_skipped ?? []).map(([a, why]) => `${a}: не переименовано — ${why}`),
  ].join("\n");
  if (fix.rename_skipped?.length) {
    toast(`Не переименовано: ${fix.rename_skipped.map(s => s[0]).join(", ")} (наведите на итог справа)`);
  }
  const blockedList = fix.blocked ?? [];
  if (state.violations) showDiagnostics(workspace.view, state.violations, blockedList);
  renderBlocked(resultsEl, blockedList, (l, c) => workspace.jump(l, c));
  updateButtons();
}

/** Run an engine call with the busy indicator; returns undefined when it failed or was stopped. */
async function withBusy<T>(label: string, fn: () => Promise<T>, onError: (text: string) => void,
                           onStopped = () => toast("Проверка остановлена. Чтобы проверить снова, нажмите Ctrl+Enter.")): Promise<T | undefined> {
  state.busy = true;
  updateButtons();
  const started = performance.now();
  setEngineStatus("busy", label);
  const timer = window.setInterval(() => {
    setEngineStatus("busy", `${label} ${((performance.now() - started) / 1000).toFixed(1)} с`);
  }, 200);
  try {
    return await fn();
  } catch (e) {
    const err = e as EngineError;
    if (err.reason === "stopped") {
      state.stopped = true;
      onStopped();
    } else if (err.reason === "timeout") {
      state.stopped = true;  // do not repeat the same heavy request when the engine restarts
      onError("не уложилось в отведенное время и остановлено — проверьте фрагмент или нажмите Ctrl+Enter");
    }
    else onError("ошибка: " + err.message);
    return undefined;
  } finally {
    window.clearInterval(timer);
    state.busy = false;
    if (engine.state === "ready") setEngineStatus("ready", `Готово · ${((performance.now() - started) / 1000).toFixed(2)} с`);
    updateButtons();
  }
}

async function runCheck() {
  if (state.stopped) return;
  if (engine.state !== "ready" || state.busy) {
    state.pending = true;
    return;
  }
  state.pending = false;
  const text = workspace.text();
  if (!text.trim()) {
    state.violations = null;
    state.fix = null;
    state.stale = false;
    clearDiagnostics(workspace.view);
    resultsEl.classList.remove("stale");
    renderMessage(resultsEl, "Вставьте SQL в редактор или откройте файл — проверка начнется сама.");
    resultsHead.hidden = true;
    compareSummary.textContent = "";
    workspace.setFixedText("");
    updateButtons();
    return;
  }
  const checkedRevision = revision;
  const fragment = isFragment();
  const lint = await withBusy("Проверка…", () => engine.lint(text, fragment, LINT_TIMEOUT_MS),
    msg => {
      if (checkedRevision === revision) renderMessage(resultsEl, "Проверка " + msg, "error-box");
    });
  if (lint && checkedRevision === revision) {
    showViolations(lint.violations, lint.ms);
    if (manualFix()) {
      if (!state.fix) compareSummary.textContent = "";
    } else {
      await prepareFix(text, fragment);
    }
  }
  if (!state.stopped && (state.pending || checkedRevision !== revision)) scheduleCheck(0);
}

async function prepareFix(text: string, fragment: boolean) {
  const fixRevision = revision;
  const rename = renameBox.checked;
  state.stopped = false;
  compareSummary.textContent = "Готовлю исправленный вариант…";
  const showStatus = (message: string) => {
    if (fixRevision === revision) compareSummary.textContent = message;
  };
  const fix = await withBusy("Исправленный вариант…",
    () => engine.fix(text, fragment, FIX_TIMEOUT_MS, rename),
    message => showStatus("Исправленный вариант " + message),
    () => showStatus("Подготовка исправлений остановлена."));
  if (fix && fixRevision === revision) showFix(fix.result);
  if (!state.stopped && (state.pending || fixRevision !== revision)) scheduleCheck(0);
}

function applyAllFixes() {
  const fix = availableFix();
  if (!fix || !fix.changed) return;
  state.skipChange = true;
  workspace.setUserText(fix.fixed);
  // the fixed text was already re-checked by the engine: show that result
  showViolations(fix.violations, 0);
  state.fix = { ...fix, changed: false, fixed_count: 0 };
  compareSummary.textContent = `исправления применены, осталось вручную: ${fix.remaining}`;
  updateButtons();
  toast(`Применено исправлений: ${fix.fixed_count}, осталось вручную: ${fix.remaining}`);
}

// ---------------------------------------------------------------- events
btnStop.addEventListener("click", () => engine.restart("stopped"));
btnApplyAll.addEventListener("click", applyAllFixes);
btnPrepareFix.addEventListener("click", () => {
  if (canPrepareFix()) void prepareFix(workspace.text(), isFragment());
});
function onSettingsChange() {
  invalidate();
  scheduleCheck(0);
}
renameBox.addEventListener("change", onSettingsChange);
document.querySelectorAll('input[name="mode"]').forEach(r => r.addEventListener("change", onSettingsChange));

btnCopyFixed.addEventListener("click", async () => {
  const fix = availableFix();
  if (fix) toast(await copyText(fix.fixed) ? "Исправленный SQL скопирован" : "Не удалось скопировать исправленный SQL");
});
btnDownloadFixed.addEventListener("click", () => {
  const fix = availableFix();
  if (!fix) return;
  const name = withSqlExtension(state.fileName);
  downloadText(fix.fixed, `${name.slice(0, -4)}.fixed.sql`);
});

window.addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
    e.preventDefault();
    state.stopped = false;
    scheduleCheck(0);
  }
});

filterInput.addEventListener("input", () => applyFilter(resultsEl, filterInput.value));
resultsEl.addEventListener("show", e => {
  state.show = (e as CustomEvent<Show>).detail;
  resultsEl.dataset.show = state.show;
  resultsEl.querySelectorAll<HTMLElement>(".seg-btn").forEach(b =>
    b.setAttribute("aria-pressed", String(b.dataset.show === state.show)));
});

btnReport.addEventListener("click", async () => {
  if (!state.violations || state.stale) return;
  const ok = await copyText(reportText(state.violations, state.fileName, isFragment()));
  toast(ok ? "Отчет скопирован в буфер обмена" : "Не удалось скопировать отчет");
});

async function openFile(file: File) {
  let opened;
  try {
    opened = await readSqlFile(file);
  } catch (e) {
    toast(e instanceof FileTooLargeError ? "Файл слишком большой: " + e.message : "Не удалось прочитать файл");
    return;
  }
  if (opened.fallbackEncoding) toast("Файл не в UTF-8, прочитан как Windows-1251");
  loadText(opened.text, opened.name);
}

fileInput.addEventListener("change", () => {
  const f = fileInput.files?.[0];
  if (f) openFile(f);
  fileInput.value = "";
});

const pane = document.querySelector<HTMLElement>(".editor-pane")!;
pane.addEventListener("dragover", e => {
  e.preventDefault();
  pane.classList.add("dragging");
});
pane.addEventListener("dragleave", () => pane.classList.remove("dragging"));
pane.addEventListener("drop", e => {
  e.preventDefault();
  pane.classList.remove("dragging");
  const f = e.dataTransfer?.files?.[0];
  if (f) openFile(f);
});

$("btn-copy").addEventListener("click", async () => {
  if (await copyText(workspace.text())) toast("Скопировано в буфер обмена");
  else {
    workspace.view.dispatch({ selection: { anchor: 0, head: workspace.view.state.doc.length } });
    toast("Не удалось скопировать автоматически: текст выделен, нажмите Ctrl+C");
  }
});

$("btn-download").addEventListener("click", () => downloadText(workspace.text(), withSqlExtension(state.fileName)));

initTheme($<HTMLButtonElement>("btn-theme"));
initSplitter($("splitter"), layout);

// debug hook: load text with exact line endings, read the saved text
Object.assign(window, {
  __linter: {
    load: (text: string, name?: string) => loadText(text, name),
    text: () => workspace.text(),
    fixedText: () => workspace.fixedText(),
    engineState: () => engine.state,
    busy: () => state.busy,
  },
});
updateButtons();
