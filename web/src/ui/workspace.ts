// The editor area: a single CodeMirror editor, or (compare mode) a MergeView with the
// user's code on the left and the automatically fixed variant on the right.
import { MergeView } from "@codemirror/merge";
import { EditorState } from "@codemirror/state";
import { EditorView, highlightWhitespace, lineNumbers } from "@codemirror/view";
import { sql, MySQL } from "@codemirror/lang-sql";
import { syntaxHighlighting } from "@codemirror/language";
import { baseTheme, editorExtensions, highlight, jumpHighlight, jumpTo, offsetOf, phrasesRu } from "./editor";

export type Eol = "\r\n" | "\n";

export interface WorkspaceHooks {
  onChange: () => void;
  onCursor: (line: number, col: number) => void;
  onEol: (eol: Eol) => void;
}

const fixedExtensions = [
  EditorState.readOnly.of(true),
  EditorView.editable.of(false),
  lineNumbers(),
  highlightWhitespace(),
  sql({ dialect: MySQL }),
  syntaxHighlighting(highlight),
  baseTheme,
  EditorState.tabSize.of(3),
  phrasesRu,
  jumpHighlight,
];

export class Workspace {
  private readonly single: EditorView;
  private merge: MergeView | null = null;
  /** Line ending of the opened file; restored on save, copy and when sending text to the engine. */
  eol: Eol = "\n";

  constructor(
    private readonly editorHost: HTMLElement,
    private readonly compareHost: HTMLElement,
    private readonly hooks: WorkspaceHooks,
  ) {
    this.single = new EditorView({
      parent: editorHost,
      state: EditorState.create({ doc: "", extensions: this.mainExtensions() }),
    });
  }

  private mainExtensions() {
    return editorExtensions(this.hooks.onChange, this.hooks.onCursor);
  }

  /** The editor with the user's code: the single editor, or the left side of the comparison. */
  get view(): EditorView {
    return this.merge ? this.merge.a : this.single;
  }

  get comparing(): boolean {
    return this.merge !== null;
  }

  /** Text of the user's code as it would be saved (original line endings). */
  text(): string {
    return this.withEol(this.view.state.doc.toString());
  }

  /** Text of the fixed variant (right side), null when not comparing. */
  fixedText(): string | null {
    return this.merge ? this.withEol(this.merge.b.state.doc.toString()) : null;
  }

  withEol(text: string): string {
    return this.eol === "\r\n" ? text.replace(/\n/g, "\r\n") : text;
  }

  private setDoc(target: EditorView, text: string) {
    target.dispatch({ changes: { from: 0, to: target.state.doc.length, insert: text.replace(/\r\n/g, "\n") } });
  }

  /** Replace the user's code, clear the previous preview and detect CRLF. */
  load(text: string) {
    this.eol = text.includes("\r\n") ? "\r\n" : "\n";
    this.hooks.onEol(this.eol);
    this.setDoc(this.view, text);
    this.setFixedText("");
  }

  /** Replace the user's code only (keeps the line ending). */
  setUserText(text: string) {
    this.setDoc(this.view, text);
  }

  setFixedText(text: string) {
    if (this.merge) this.setDoc(this.merge.b, text);
  }

  jump(line: number, col: number) {
    jumpTo(this.view, line, col);
    if (!this.merge) return;
    const { a, b, chunks } = this.merge;
    const pos = offsetOf(a, line, 1);
    const target = b.state.doc;
    let shift = 0;
    for (const { fromA, toA, fromB, toB } of chunks) {
      if (pos < fromA) break;
      if (pos < toA) {
        const firstLine = target.lineAt(Math.min(fromB, target.length)).number;
        const lastLine = target.lineAt(Math.min(Math.max(fromB, toB - 1), target.length)).number;
        const within = line - a.state.doc.lineAt(fromA).number;
        jumpTo(b, Math.min(firstLine + within, lastLine));
        return;
      }
      shift = toB - toA;
    }
    jumpTo(b, target.lineAt(Math.max(0, Math.min(pos + shift, target.length))).number);
  }

  openCompare() {
    if (this.merge) return;
    const doc = this.single.state.doc.toString();
    this.merge = new MergeView({
      parent: this.compareHost,
      a: { doc, extensions: this.mainExtensions() },
      b: { doc, extensions: fixedExtensions },
      highlightChanges: true,
      gutter: true,
    });
    this.editorHost.hidden = true;
    this.compareHost.hidden = false;
  }

  closeCompare() {
    if (!this.merge) return;
    const doc = this.merge.a.state.doc.toString();
    this.merge.destroy();
    this.merge = null;
    this.setDoc(this.single, doc);
    this.compareHost.hidden = true;
    this.editorHost.hidden = false;
  }
}
