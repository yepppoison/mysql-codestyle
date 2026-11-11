// Results panel: summary with the manual/auto filter, technical problems, fixes that were not
// applied (unsafe), and violations grouped by the two-letter rule family (LT, CP, NM ...) and
// then by rule code (LT01, LT02 ...). Violations that need a manual fix are a separate block on top.
import type { BlockedFix, Violation } from "../types";

/** Rule families in display order: plugin rules first, then SQLFluff core rules. */
const FAMILIES: [string, string][] = [
  ["NM", "Имена"],
  ["DC", "Объявления и типы"],
  ["DS", "Динамический SQL и @-переменные"],
  ["TT", "Временные таблицы"],
  ["HD", "Обработчики и процедуры"],
  ["CM", "Комментарии"],
  ["FM", "Прочее оформление"],
  ["LT", "Пробелы, отступы, переносы"],
  ["CP", "Регистр"],
  ["AL", "Алиасы"],
  ["AM", "Неоднозначные конструкции"],
  ["CV", "Единообразие конструкций"],
  ["RF", "Ссылки на объекты"],
  ["ST", "Структура запросов"],
  ["TQ", "Имена процедур"],
  ["JJ", "Шаблоны"],
];
const FAMILY_NAMES = new Map(FAMILIES);
const FAMILY_ORDER = FAMILIES.map(f => f[0]);

export type Show = "all" | "manual" | "auto";

export interface ResultsInfo {
  ms: number;
  fragment: boolean;
  onJump: (line: number, col: number) => void;
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string, text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

export function pointLabel(v: Violation): string {
  if (v.point === "0") return "общие принципы";
  return v.point && v.point !== "-" ? `п. ${v.point}` : "";
}

export function family(code: string): string {
  const f = code.slice(0, 2).toUpperCase();
  return FAMILY_NAMES.has(f) ? f : "--";
}

function item(v: Violation, info: ResultsInfo): HTMLElement {
  const li = el("li", `viol ${v.kind === "style" ? (v.warning ? "warning" : "error") : v.kind}`);
  li.dataset.code = v.code;
  li.dataset.line = String(v.line);
  li.dataset.search = `${v.code} ${v.point} ${v.title} ${v.description}`.toLowerCase();
  const btn = el("button", "jump");
  btn.type = "button";
  btn.title = "Перейти к строке";
  btn.append(el("span", "loc", `стр. ${v.line}:${v.col}`));
  const desc = el("span", "desc", v.description);
  btn.append(desc);
  btn.addEventListener("click", () => info.onJump(v.line, v.col));
  const meta = el("div", "viol-meta");
  if (pointLabel(v)) meta.append(el("span", "point", pointLabel(v)));
  if (v.warning) meta.append(el("span", "tag warn", "предупреждение"));
  if (v.fixable) meta.append(el("span", "tag fix", "автоисправление"));
  li.append(btn, meta);
  return li;
}

function technicalBlock(tech: Violation[], info: ResultsInfo): HTMLElement {
  const box = el("section", "tech");
  box.id = "tech-problems";
  box.append(el("h3", undefined, "Технические проблемы (не нарушения стиля)"));
  const ul = el("ul");
  for (const v of tech) {
    const li = el("li", v.kind);
    li.dataset.code = v.code;
    if (v.kind === "internal") {
      li.append(
        el("b", undefined, `Внутренняя ошибка правила ${v.code}`),
        el("p", undefined, `Это ошибка SQLFluff, а не вашего кода: правило ${v.code} не смогло проверить файл` +
          (v.code === "LT02" ? " (отступы во всем файле не проверены; известный баг на UPDATE … JOIN … SET)." : ".")),
      );
    } else {
      const b = el("button", "jump");
      b.type = "button";
      b.append(el("b", undefined, `Ошибка разбора, стр. ${v.line}:${v.col}`), el("span", "desc", v.description));
      b.addEventListener("click", () => info.onJump(v.line, v.col));
      li.append(b, el("p", "hint", "Код в этом месте не разобран: правила стиля его не проверяют. Проверьте синтаксис " +
        "(скобки, «;», DELIMITER) или режим «Фрагмент»."));
    }
    ul.append(li);
  }
  box.append(ul);
  return box;
}

/** Fixes that were switched off because they would change the meaning of the code. */
export function blockedBlock(blocked: BlockedFix[], onJump: (line: number, col: number) => void): HTMLElement {
  const box = el("section", "blocked");
  box.id = "blocked-fixes";
  box.append(el("h3", undefined, `Автоисправление не применено: ${blocked.length}`));
  box.append(el("p", "hint", "Исправление этих правил изменило бы код (а не только оформление), поэтому оно отменено. " +
    "Нарушения этих правил остались в списке — исправьте их вручную."));
  const ul = el("ul");
  for (const b of blocked) {
    const li = el("li");
    const btn = el("button", "jump");
    btn.type = "button";
    btn.append(el("b", undefined, `стр. ${b.line} · ${b.codes.join(", ") || "все правила"}`));
    btn.addEventListener("click", () => onJump(b.line, 1));
    li.append(btn);
    if (b.before) li.append(el("div", "was", "было: " + b.before));
    if (b.after) li.append(el("div", "became", "стало бы: " + b.after));
    ul.append(li);
  }
  box.append(ul);
  return box;
}

function codeGroup(code: string, items: Violation[], info: ResultsInfo): HTMLElement {
  const det = el("details", "group sub");
  det.dataset.code = code;
  det.open = items.length <= 10;
  const sum = el("summary");
  const name = el("span", "gname");
  name.append(el("span", "code", code), " ", items[0].title || "");
  sum.append(name, el("span", "gcount", String(items.length)));
  det.append(sum);
  const ul = el("ul");
  items.sort((a, b) => a.line - b.line || a.col - b.col);
  for (const v of items) ul.append(item(v, info));
  det.append(ul);
  return det;
}

function familyGroups(list: Violation[], info: ResultsInfo): HTMLElement[] {
  const byFam = new Map<string, Map<string, Violation[]>>();
  for (const v of list) {
    const f = family(v.code);
    if (!byFam.has(f)) byFam.set(f, new Map());
    const codes = byFam.get(f)!;
    if (!codes.has(v.code)) codes.set(v.code, []);
    codes.get(v.code)!.push(v);
  }
  const out: HTMLElement[] = [];
  for (const f of [...FAMILY_ORDER, "--"]) {
    const codes = byFam.get(f);
    if (!codes) continue;
    const total = [...codes.values()].reduce((n, l) => n + l.length, 0);
    const det = el("details", "group fam");
    det.open = true;
    det.dataset.family = f;
    const sum = el("summary");
    const name = el("span", "gname");
    name.append(el("span", "code", f === "--" ? "" : f), " ", FAMILY_NAMES.get(f) ?? "Прочее");
    sum.append(name, el("span", "gcount", String(total)));
    det.append(sum);
    for (const code of [...codes.keys()].sort()) det.append(codeGroup(code, codes.get(code)!, info));
    out.push(det);
  }
  return out;
}

function block(cls: string, title: string, hint: string, list: Violation[], info: ResultsInfo): HTMLElement {
  const box = el("section", `vblock ${cls}`);
  const head = el("div", "vblock-head");
  head.append(el("h3", undefined, title), el("span", "gcount", String(list.length)));
  box.append(head, el("p", "hint", hint), ...familyGroups(list, info));
  return box;
}

export function renderResults(root: HTMLElement, list: Violation[], info: ResultsInfo, show: Show = "all") {
  root.replaceChildren();
  root.dataset.show = show;
  const style = list.filter(v => v.kind === "style");
  const tech = list.filter(v => v.kind !== "style");
  const errors = style.filter(v => !v.warning).length;
  const warnings = style.length - errors;
  const manual = style.filter(v => !v.fixable);
  const auto = style.filter(v => v.fixable);

  const summary = el("div", "summary");
  summary.dataset.errors = String(errors);
  summary.dataset.warnings = String(warnings);
  const counters = el("div", "counters");
  counters.append(
    el("span", "cnt err", `Нарушений: ${errors}`),
    el("span", "cnt warn", `Предупреждений: ${warnings}`),
  );
  summary.append(counters);
  if (style.length) {
    const seg = el("div", "show-seg");
    seg.setAttribute("role", "radiogroup");
    seg.setAttribute("aria-label", "Что показать");
    const opts: [Show, string, number][] = [
      ["all", "Все", style.length], ["manual", "Вручную", manual.length], ["auto", "Автоисправимые", auto.length]];
    for (const [value, label, n] of opts) {
      const b = el("button", "seg-btn", `${label} · ${n}`);
      b.type = "button";
      b.dataset.show = value;
      b.setAttribute("aria-pressed", String(value === show));
      b.addEventListener("click", () => root.dispatchEvent(new CustomEvent("show", { detail: value, bubbles: true })));
      seg.append(b);
    }
    summary.append(seg);
  }
  summary.append(el("div", "timing",
    `Проверка: ${(info.ms / 1000).toFixed(2)} с · режим «${info.fragment ? "Фрагмент" : "Целый файл"}»`));
  root.append(summary);

  if (tech.length) root.append(technicalBlock(tech, info));
  const slot = el("div", "blocked-slot");
  root.append(slot);

  if (!style.length) {
    root.append(el("div", "empty", tech.length ? "Нарушений стиля не найдено в разобранной части кода."
      : "Нарушений не найдено ✓"));
    return;
  }
  if (manual.length) {
    root.append(block("manual", "Исправить вручную", "Автоматически не исправляются: нужна правка кода.", manual, info));
  }
  if (auto.length) {
    root.append(block("auto", "Исправятся автоматически",
      "Только оформление и регистр: исправленный вариант — справа от кода.", auto, info));
  }
}

/** Put the "fix not applied" block into the results (replaces a previous one). */
export function renderBlocked(root: HTMLElement, blocked: BlockedFix[], onJump: (line: number, col: number) => void) {
  const slot = root.querySelector(".blocked-slot");
  if (!slot) return;
  slot.replaceChildren(...(blocked.length ? [blockedBlock(blocked, onJump)] : []));
}

/** Hide violations that do not match the query (code, point, title or text); updates group counters. */
export function applyFilter(root: HTMLElement, query: string) {
  const q = query.trim().toLowerCase();
  for (const group of root.querySelectorAll<HTMLDetailsElement>("details.group.sub")) {
    let shown = 0;
    const items = group.querySelectorAll<HTMLElement>("li.viol");
    for (const li of items) {
      const hit = !q || (li.dataset.search ?? "").includes(q);
      li.classList.toggle("filtered-out", !hit);
      if (hit) shown++;
    }
    const count = group.querySelector(":scope > summary .gcount");
    if (count) count.textContent = q ? `${shown} из ${items.length}` : String(items.length);
    group.classList.toggle("all-hidden", shown === 0);
    if (q && shown) group.open = true;
  }
  for (const group of root.querySelectorAll<HTMLElement>("details.group.fam, section.vblock")) {
    const items = group.querySelectorAll("li.viol");
    const shown = group.querySelectorAll("li.viol:not(.filtered-out)").length;
    const count = group.querySelector(":scope > summary .gcount, :scope > .vblock-head .gcount");
    if (count) count.textContent = q ? `${shown} из ${items.length}` : String(items.length);
    group.classList.toggle("all-hidden", shown === 0);
  }
  let note = root.querySelector<HTMLElement>(".filter-note");
  if (q && !note) {
    note = el("div", "filter-note");
    root.querySelector(".summary")?.after(note);
  }
  if (note) {
    const total = root.querySelectorAll("li.viol").length;
    const shown = root.querySelectorAll("li.viol:not(.filtered-out)").length;
    note.textContent = q ? `Фильтр «${query.trim()}»: показано ${shown} из ${total}` : "";
    note.hidden = !q;
  }
}

/** Plain-text report of the check (one violation per line), for review comments. */
export function reportText(list: Violation[], fileName: string, fragment: boolean): string {
  const style = list.filter(v => v.kind === "style").sort((a, b) => a.line - b.line || a.col - b.col);
  const tech = list.filter(v => v.kind !== "style");
  const lines = [`${fileName} — проверка кодстайла MySQL (${fragment ? "фрагмент" : "целый файл"})`,
    `Нарушений: ${style.filter(v => !v.warning).length}, предупреждений: ${style.filter(v => v.warning).length}`, ""];
  for (const v of style) {
    const point = pointLabel(v) ? ` [${pointLabel(v)}]` : "";
    const manual = v.fixable ? "" : " (вручную)";
    lines.push(`${v.line}:${v.col}\t${v.code}${point}${v.warning ? " (предупреждение)" : ""}${manual}\t${v.description}`);
  }
  if (tech.length) {
    lines.push("", "Технические проблемы:");
    for (const v of tech) {
      lines.push(v.kind === "internal" ? `внутренняя ошибка правила ${v.code}` : `${v.line}:${v.col}\t${v.code}\t${v.description}`);
    }
  }
  return lines.join("\n") + "\n";
}

export function renderMessage(root: HTMLElement, text: string, cls = "empty") {
  root.replaceChildren(el("div", cls, text));
}
