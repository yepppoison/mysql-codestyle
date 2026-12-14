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
const btnCheck = $<HTMLButtonElement>("btn-check");
const btnCopy = $<HTMLButtonElement>("btn-copy");
const btnDownload = $<HTMLButtonElement>("btn-download");
const btnPrepareFix = $<HTMLButtonElement>("btn-prepare-fix");
const btnPrepareMobile = $<HTMLButtonElement>("btn-prepare-mobile");
const previewTitle = $("preview-title");
const previewInfo = $("preview-info");
const changeNav = $("change-nav");
const changePosition = $("change-position");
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
  /** The user asked for a comparison of this particular long document. */
  previewRequested: boolean;
  preparing: boolean;
  lintMs: number;
}

const state: State = {
  fileName: "query.sql", busy: false, violations: null, stale: false, fix: null,
  pending: false, stopped: false, show: "all", previewRequested: false, preparing: false, lintMs: 0,
};
let debounce = 0;
let revision = 0;
let changeIndex = -1;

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
  $("elapsed").textContent = "";
}

function updateButtons() {
  const fix = availableFix();
  btnStop.disabled = !state.busy;
  const empty = !workspace.view.state.doc.length;
  btnCopy.disabled = btnDownload.disabled = empty;
  btnCheck.disabled = state.busy || empty || engine.state === "error";
  btnCopyFixed.disabled = btnDownloadFixed.disabled = !fix;
  changeNav.hidden = !fix || workspace.changeCount === 0;
  btnPrepareMobile.hidden = btnPrepareFix.hidden = !manualFix() || !!state.fix || state.preparing;
  btnPrepareMobile.disabled = btnPrepareFix.disabled = !canPrepareFix();
  if (!state.fix) updatePreviewHint();
  btnReport.disabled = !state.violations || state.stale;
}

function updatePreviewHint() {
  let title = "Здесь появится исправленный код";
  let info = "Оригинал останется слева.";
  if (engine.state === "error") {
    title = "Движок недоступен";
    info = "Обновите страницу, чтобы повторить загрузку.";
  } else if (state.preparing) {
    title = "Готовлю исправленный SQL…";
    if (renameBox.checked) info = "Проверяю переименования переменных и курсоров.";
  } else if (state.stopped && !canPrepareFix()) {
    title = "Проверка остановлена";
    info = "Нажмите Ctrl+Enter для повторной проверки.";
  } else if (manualFix()) {
    title = canPrepareFix() ? "Сравнение по запросу" : "Проверяю исходный код…";
    info = "От 1 000 строк исправления готовятся по кнопке." +
      (renameBox.checked ? " Переименование включено." : "");
  } else if (state.busy) {
    title = "Проверяю исходный код…";
  }
  if (previewTitle.textContent !== title) previewTitle.textContent = title;
  if (previewInfo.textContent !== info) previewInfo.textContent = info;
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
  invalidate();
  scheduleCheck();
}

function invalidate() {
  const current = ++revision;
  state.previewRequested = false;
  if (state.violations) {
    state.stale = true;
    resultsEl.classList.add("stale");
  }
  state.fix = null;
  compareSummary.textContent = "";
  // The editor callback runs inside a CodeMirror transaction.
  queueMicrotask(() => {
    if (current === revision && !state.fix && workspace.hasPreview) workspace.setFixedText("");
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
  resultsEl.replaceChildren();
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
  const versions = $("versions");
  versions.replaceChildren();
  const parts: [string, string][] = [
    ["Версия приложения", document.querySelector<HTMLMetaElement>('meta[name="application-version"]')!.content],
    ["SQLFluff", m.sqlfluff],
    ["Плагин", `${m.plugin.name} ${m.plugin.version}`],
    ["Pyodide", m.pyodide],
    ["Дата сборки", new Date(m.build_date).toLocaleDateString("ru-RU")],
  ];
  for (const [k, v] of parts) {
    const s = document.createElement("span");
    s.className = "ver";
    s.dataset.key = k;
    s.append(k);
    const b = document.createElement("b");
    b.textContent = v;
    s.append(b);
    versions.append(s);
  }
}

// ---------------------------------------------------------------- check / fix
function showViolations(list: Violation[], ms: number) {
  state.violations = list;
  state.lintMs = ms;
  state.stale = false;
  resultsEl.classList.remove("stale");
  showDiagnostics(workspace.view, list);
  drawResults();
  updateButtons();
}

function drawResults() {
  const list = state.violations;
  if (!list) return;
  state.show = renderResults(resultsEl, list, {
    ms: state.lintMs, fragment: isFragment(), fix: state.fix ?? undefined,
    onJump: (l, c) => workspace.jump(l, c),
  }, state.show);
  resultsHead.hidden = false;
  applyFilter(resultsEl, filterInput.value);
}

function showFix(fix: FixResult, ms: number) {
  // Одни исправления порождают другие на промежуточных проходах SQLFluff.
  // Пользователь видит исходный и конечный списки замечаний, поэтому сравниваем их.
  const countAuto = (list: Violation[]) => list.filter(v => v.kind === "style" && v.fixable).length;
  const resolved = fix.changed && state.violations
    ? Math.max(0, countAuto(state.violations) - countAuto(fix.violations))
    : 0;
  state.fix = fix;
  workspace.setFixedText(fix.fixed);
  changeIndex = -1;
  changePosition.textContent = `Участков: ${workspace.changeCount}`;
  const renamed = fix.renamed?.length ?? 0;
  const warnings = fix.violations.filter(v => v.kind === "style" && v.warning).length;
  const parts = [];
  if (fix.violations.some(v => v.kind === "parse")) {
    parts.push("Автоисправления недоступны из-за ошибки разбора");
  } else {
    if (resolved) parts.push(`исправлено автоматически: ${resolved}`);
    if (renameBox.checked && (renamed || fix.rename_skipped?.length)) parts.push(`переименовано: ${renamed}`);
    if (fix.rename_skipped?.length) parts.push(`пропущено имён: ${fix.rename_skipped.length}`);
    if (fix.blocked?.length) parts.push(`заблокировано: ${fix.blocked.length}`);
    if (!parts.length) parts.push(fix.changed ? "Исправления готовы" : "Без изменений");
    if (fix.remaining) parts.push(`осталось нарушений: ${fix.remaining}`);
    if (warnings) parts.push(`предупреждений: ${warnings}`);
  }
  compareSummary.textContent = parts.join(" · ");
  drawResults();
  const timing = resultsEl.querySelector(".timing");
  if (timing) timing.append(` · Исправления ${(ms / 1000).toFixed(2).replace(".", ",")} с`);
  const blockedList = fix.blocked ?? [];
  if (blockedList.length && state.violations) showDiagnostics(workspace.view, state.violations, blockedList);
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
    $("elapsed").textContent = `${((performance.now() - started) / 1000).toFixed(1).replace(".", ",")} с`;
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
    if (engine.state === "ready") setEngineStatus("ready", "Готово");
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
    if (manualFix() && !state.previewRequested) {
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
  state.preparing = true;
  state.previewRequested = true;
  state.stopped = false;
  compareSummary.textContent = "Готовлю исправленный вариант…";
  const showStatus = (message: string) => {
    if (fixRevision === revision) compareSummary.textContent = message;
  };
  const fix = await withBusy("Исправленный вариант…",
    () => engine.fix(text, fragment, FIX_TIMEOUT_MS, rename),
    message => showStatus("Исправленный вариант " + message),
    () => showStatus("Подготовка исправлений остановлена."));
  state.preparing = false;
  if (fix && fixRevision === revision) {
    // A toggle during a long run supersedes the result without linting the same source again.
    if (rename !== renameBox.checked) return void prepareFix(text, fragment);
    showFix(fix.result, fix.ms);
  } else {
    updateButtons();
  }
  if (!state.stopped && (state.pending || fixRevision !== revision)) scheduleCheck(0);
}

function goToChange(step: number) {
  const total = workspace.changeCount;
  if (!availableFix() || !total) return;
  changeIndex = changeIndex < 0 ? (step > 0 ? 0 : total - 1) : (changeIndex + step + total) % total;
  workspace.goToChange(changeIndex);
  changePosition.textContent = `${changeIndex + 1} из ${total}`;
}

// ---------------------------------------------------------------- events
btnStop.addEventListener("click", () => engine.restart("stopped"));
$("btn-prev").addEventListener("click", () => goToChange(-1));
$("btn-next").addEventListener("click", () => goToChange(1));
for (const btn of [btnPrepareFix, btnPrepareMobile]) btn.addEventListener("click", () => {
  if (!canPrepareFix()) return;
  if (btn === btnPrepareMobile) $<HTMLInputElement>("side-preview").checked = true;
  void prepareFix(workspace.text(), isFragment());
});
function onSettingsChange() {
  invalidate();
  scheduleCheck(0);
}
renameBox.addEventListener("change", () => {
  // Переименование меняет только результат. Для длинного файла сохраняем запрос на сравнение.
  const refresh = state.previewRequested || !manualFix();
  if (state.fix) {
    state.fix = null;
    workspace.setFixedText("");
    compareSummary.textContent = "";
    drawResults();
  }
  updateButtons();
  if (refresh && !state.busy && !state.stale && state.violations && engine.state === "ready") {
    void prepareFix(workspace.text(), isFragment());
  }
});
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

function checkNow() {
  state.stopped = false;
  scheduleCheck(0);
}

btnCheck.addEventListener("click", checkNow);
$("btn-example").addEventListener("click", () => {
  if (workspace.view.state.doc.length) return;
  loadText("select t.id AS id,t.name\nfrom demo AS t\nwhere t.active=1;\n", "example.sql");
});

// Handle this before CodeMirror turns Mod-Enter into an edit (insertBlankLine).
window.addEventListener("keydown", e => {
  if (about.open) return;
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.code === "KeyS") {
    e.preventDefault();
    if (availableFix()) btnDownloadFixed.click();
    else toast(canPrepareFix() ? "Сначала подготовьте исправления" : "Исправленный SQL пока не готов");
    return;
  }
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
    e.preventDefault();
    e.stopPropagation();
    if (!btnCheck.disabled) checkNow();
  }
}, { capture: true });

filterInput.addEventListener("input", () => applyFilter(resultsEl, filterInput.value));
function setFilter(show: Show) {
  state.show = show;
  resultsEl.dataset.show = state.show;
  resultsEl.querySelectorAll<HTMLElement>(".seg-btn").forEach(b =>
    b.setAttribute("aria-pressed", String(b.dataset.show === state.show)));
  if (filterInput.value.trim()) applyFilter(resultsEl, filterInput.value);
}
resultsEl.addEventListener("show", e => setFilter((e as CustomEvent<Show>).detail));

btnReport.addEventListener("click", async () => {
  if (!state.violations || state.stale) return;
  const ok = await copyText(reportText(state.violations, state.fileName, isFragment()));
  toast(ok ? "Отчёт скопирован в буфер обмена" : "Не удалось скопировать отчёт");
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

btnCopy.addEventListener("click", async () => {
  if (await copyText(workspace.text())) toast("Скопировано в буфер обмена");
  else {
    workspace.view.dispatch({ selection: { anchor: 0, head: workspace.view.state.doc.length } });
    toast("Не удалось скопировать автоматически: текст выделен, нажмите Ctrl+C");
  }
});

btnDownload.addEventListener("click", () => downloadText(workspace.text(), withSqlExtension(state.fileName)));

initTheme($<HTMLButtonElement>("btn-theme"));
const about = $<HTMLDialogElement>("about");
$("btn-about").addEventListener("click", () => about.showModal());
$("btn-close-about").addEventListener("click", () => about.close());
initSplitter($("splitter"), layout);

updateButtons();
