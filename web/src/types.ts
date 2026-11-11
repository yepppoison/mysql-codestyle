export interface Violation {
  line: number;
  col: number;
  end_line: number;
  end_col: number;
  code: string;
  name: string;
  description: string;
  warning: boolean;
  fixable: boolean;
  kind: "style" | "parse" | "internal";
  point: string;
  section: string;
  title: string;
}

export interface FixResult {
  fixed: string;
  changed: boolean;
  before: number;
  remaining: number;
  fixed_count: number;
  renamed?: [string, string][];
  rename_skipped?: [string, string][];
  /** fixes switched off by the safety check: they would change the code, not only its format */
  blocked?: BlockedFix[];
  violations: Violation[];
}

export interface BlockedFix {
  line: number;
  codes: string[];
  before: string;
  after: string;
}

export interface Manifest {
  build_date: string;
  pyodide: string;
  pyodide_packages: string[];
  sqlfluff: string;
  plugin: { name: string; version: string; wheel: string };
  config: { path: string; sha256: string };
  wheels: string[];
  files: Record<string, { sha256: string; size: number }>;
}

export interface Meta {
  sqlfluff: string;
  plugin: string;
  sections: Record<string, string>;
  points: Record<string, [string, string]>;
}

export type WorkerRequest =
  | { type: "init"; base: string }
  | { type: "lint"; id: number; text: string; fragment: boolean }
  | { type: "fix"; id: number; text: string; fragment: boolean; rename?: boolean };

export type WorkerResponse =
  | { type: "progress"; text: string }
  | { type: "ready"; manifest: Manifest; meta: Meta; ms: number }
  | { type: "lint"; id: number; violations: Violation[]; ms: number }
  | { type: "fix"; id: number; result: FixResult; ms: number }
  | { type: "error"; id?: number; message: string };
