// CodeMirror 6 editor: MySQL highlighting, line numbers, visible tabs (size 3), diagnostics.
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import { sql, MySQL } from "@codemirror/lang-sql";
import { bracketMatching, HighlightStyle, indentUnit, syntaxHighlighting } from "@codemirror/language";
import { Diagnostic, lintGutter, setDiagnostics } from "@codemirror/lint";
import { highlightSelectionMatches, search, searchKeymap, searchPanelOpen } from "@codemirror/search";
import { EditorState, Extension, StateEffect, StateField } from "@codemirror/state";
import {
  Decoration, drawSelection, EditorView, highlightActiveLine, highlightActiveLineGutter, highlightWhitespace, keymap,
  lineNumbers, rectangularSelection,
} from "@codemirror/view";
import { tags as t } from "@lezer/highlight";
import type { BlockedFix, Violation } from "../types";
import { pointLabel } from "./results";

export const highlight = HighlightStyle.define([
  { tag: t.keyword, color: "var(--tok-keyword)", fontWeight: "600" },
  { tag: [t.typeName, t.standard(t.name)], color: "var(--tok-type)" },
  { tag: [t.string, t.special(t.string)], color: "var(--tok-string)" },
  { tag: [t.number, t.bool, t.null], color: "var(--tok-number)" },
  { tag: [t.lineComment, t.blockComment, t.comment], color: "var(--tok-comment)", fontStyle: "italic" },
  { tag: [t.operator, t.punctuation], color: "var(--tok-op)" },
  { tag: [t.special(t.name), t.variableName], color: "var(--tok-var)" },
]);

export const baseTheme = EditorView.theme({
  "&": { height: "100%", fontSize: "13.5px", backgroundColor: "var(--editor-bg)", color: "var(--fg)" },
  ".cm-scroller": { fontFamily: "var(--mono)", lineHeight: "1.5" },
  ".cm-content": { caretColor: "var(--accent)" },
  ".cm-gutters": { backgroundColor: "var(--editor-gutter)", color: "var(--muted)", borderRight: "1px solid var(--border)" },
  ".cm-activeLine": { backgroundColor: "var(--editor-active)" },
  ".cm-activeLineGutter": { backgroundColor: "var(--editor-active)" },
  "&.cm-focused .cm-selectionBackground, .cm-selectionBackground, ::selection": { backgroundColor: "var(--selection) !important" },
  ".cm-highlightTab": { backgroundImage: "none", position: "relative" },
  ".cm-highlightTab::before": { content: "'→'", position: "absolute", left: "1px", color: "var(--ws)", fontSize: "11px" },
  ".cm-highlightSpace": { backgroundImage: "radial-gradient(circle at 50% 55%, var(--ws) 12%, transparent 12%)" },
  ".cm-tooltip": { backgroundColor: "var(--panel)", color: "var(--fg)", border: "1px solid var(--border)", borderRadius: "6px" },
  ".cm-tooltip-lint": { padding: "0" },
  ".cm-diagnostic": { padding: "6px 10px", borderLeftWidth: "4px", maxWidth: "520px" },
  ".cm-diagnostic-error": { borderLeftColor: "var(--err)" },
  ".cm-diagnostic-warning": { borderLeftColor: "var(--warn)" },
  ".cm-lintRange-error": { backgroundImage: "none", textDecoration: "underline wavy var(--err)", textUnderlineOffset: "3px" },
  ".cm-lintRange-warning": { backgroundImage: "none", textDecoration: "underline wavy var(--warn)", textUnderlineOffset: "3px" },
  ".cm-panels": { backgroundColor: "var(--panel)", color: "var(--fg)" },
  ".cm-jump-line": { backgroundColor: "var(--flash) !important", boxShadow: "inset 3px 0 var(--accent)" },
});

const jumpLine = StateEffect.define<number | null>();
const jumpDecoration = Decoration.line({ class: "cm-jump-line" });
const jumpTimers = new WeakMap<EditorView, number>();

export const jumpHighlight = StateField.define({
  create: () => Decoration.none,
  update(value, tr) {
    const jump = tr.effects.find(effect => effect.is(jumpLine));
    if (jump?.is(jumpLine)) {
      return jump.value === null ? Decoration.none : Decoration.set([jumpDecoration.range(jump.value)]);
    }
    return tr.docChanged ? Decoration.none : value;
  },
  provide: field => EditorView.decorations.from(field),
});

export const phrasesRu = EditorState.phrases.of({
  "$ unchanged lines": "$ строк без изменений",
  "Find": "Найти",
  "Replace": "Заменить",
  "next": "далее",
  "previous": "назад",
  "all": "все",
  "match case": "с учетом регистра",
  "regexp": "регулярное выражение",
  "by word": "целое слово",
  "replace": "заменить",
  "replace all": "заменить все",
  "close": "закрыть",
  "Diagnostics": "Нарушения",
  "No diagnostics": "Нарушений нет",
});

const inputPrivacy = {
  autocomplete: "off", spellcheck: "false", autocorrect: "off", autocapitalize: "off",
  writingsuggestions: "false", translate: "no",
};

export function editorExtensions(onChange: () => void, onCursor: (line: number, col: number) => void): Extension[] {
  return [
    phrasesRu,
    jumpHighlight,
    lineNumbers(),
    highlightActiveLineGutter(),
    history(),
    drawSelection(),
    rectangularSelection(),
    bracketMatching(),
    highlightActiveLine(),
    highlightSelectionMatches(),
    highlightWhitespace(),
    search({ top: true }),
    lintGutter(),
    EditorState.tabSize.of(3),
    indentUnit.of("\t"),
    sql({ dialect: MySQL, upperCaseKeywords: true }),
    syntaxHighlighting(highlight),
    baseTheme,
    keymap.of([indentWithTab, ...defaultKeymap, ...historyKeymap, ...searchKeymap]),
    EditorView.updateListener.of(u => {
      if (searchPanelOpen(u.state) && !searchPanelOpen(u.startState)) {
        for (const input of u.view.dom.querySelectorAll(".cm-search input.cm-textfield")) {
          for (const [key, value] of Object.entries(inputPrivacy)) input.setAttribute(key, value);
        }
      }
      if (u.docChanged) onChange();
      if (u.selectionSet || u.docChanged) {
        const pos = u.state.selection.main.head;
        const line = u.state.doc.lineAt(pos);
        onCursor(line.number, pos - line.from + 1);
      }
    }),
    EditorView.contentAttributes.of({ "aria-label": "SQL", ...inputPrivacy }),
  ];
}

/** Offset of (line, col) in the editor document (SQLFluff columns are 1-based characters). */
export function offsetOf(view: EditorView, line: number, col: number): number {
  const doc = view.state.doc;
  const l = doc.line(Math.min(Math.max(line, 1), doc.lines));
  let pos = l.from;
  let remaining = Math.max(col - 1, 0);
  for (const char of l.text) {
    if (remaining-- === 0) break;
    pos += char.length;
  }
  return pos;
}

export function toDiagnostics(view: EditorView, list: Violation[]): Diagnostic[] {
  const out: Diagnostic[] = [];
  for (const v of list) {
    if (v.kind === "internal") continue; // shown in the separate block, not a user error
    const from = offsetOf(view, v.line, v.col);
    let to = offsetOf(view, v.end_line || v.line, v.end_col || v.col);
    // underline only the first line of multi-line ranges (DECLARE ... BEGIN ... END)
    to = Math.min(to, view.state.doc.lineAt(from).to);
    if (to <= from) {
      const lineEnd = view.state.doc.lineAt(from).to;
      to = Math.min(from + 1, lineEnd); // may stay equal on an empty line: point diagnostic
    }
    out.push({
      from,
      to: Math.max(to, from),
      severity: v.kind === "parse" ? "error" : v.warning ? "warning" : "error",
      source: v.code,
      message: `${v.code}${pointLabel(v) ? " · " + pointLabel(v) : ""}: ${v.description}`,
      renderMessage: () => {
        const box = document.createElement("div");
        box.className = "diag";
        const head = document.createElement("div");
        head.className = "diag-head";
        const code = document.createElement("span");
        code.className = "code";
        code.textContent = v.code;
        head.append(code);
        if (pointLabel(v)) {
          const a = document.createElement("span");
          a.textContent = pointLabel(v);
          head.append(a);
        }
        if (v.title) {
          const ti = document.createElement("span");
          ti.className = "title";
          ti.textContent = v.title;
          head.append(ti);
        }
        const d = document.createElement("div");
        d.textContent = v.description;
        box.append(head, d);
        return box;
      },
    });
  }
  return out;
}

/** Lines where an automatic fix was switched off by the safety check. */
function blockedDiagnostics(view: EditorView, blocked: BlockedFix[]): Diagnostic[] {
  return blocked.map(b => {
    const line = view.state.doc.line(Math.min(Math.max(b.line, 1), view.state.doc.lines));
    return {
      from: line.from,
      to: Math.max(line.to, line.from),
      severity: "info" as const,
      source: "FIX",
      message: `Автоисправление ${b.codes.join(", ") || ""} не применено: оно изменило бы код.` +
        (b.before ? `\nбыло: ${b.before}` : "") + (b.after ? `\nстало бы: ${b.after}` : ""),
    };
  });
}

export function showDiagnostics(view: EditorView, list: Violation[], blocked: BlockedFix[] = []) {
  view.dispatch(setDiagnostics(view.state, [...toDiagnostics(view, list), ...blockedDiagnostics(view, blocked)]));
}

export function clearDiagnostics(view: EditorView) {
  view.dispatch(setDiagnostics(view.state, []));
}

export function jumpTo(view: EditorView, line: number, col?: number) {
  const pos = offsetOf(view, line, col ?? 1);
  const highlight = jumpLine.of(view.state.doc.lineAt(pos).from);
  if (col === undefined) {
    view.dispatch({ effects: highlight });
  } else {
    view.dispatch({ selection: { anchor: pos }, effects: [EditorView.scrollIntoView(pos, { y: "center" }), highlight] });
    view.focus();
  }
  window.clearTimeout(jumpTimers.get(view));
  jumpTimers.set(view, window.setTimeout(() => {
    view.dispatch({ effects: jumpLine.of(null) });
    jumpTimers.delete(view);
  }, 2400));
}
