"""Shared lint/fix entry point used by scripts/lint_report.py and the web worker.

The same code runs natively and in Pyodide, so the browser and the CLI behave the same.

* BOM is removed, CRLF is normalised to LF for SQLFluff and restored on output.
* Fragment mode: file-level rules (LT12, LT13, CM02) are disabled and the
  common leading indentation of the fragment is removed before linting
  (columns are shifted back), so a piece copied from the middle of a
  procedure is not reported as "first line should not be indented".
* Violations are classified: style violation / parse error / internal rule error.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Optional

from sqlfluff.api.simple import get_simple_config
from sqlfluff.core import FluffConfig, Linter
from sqlfluff.core.linter.common import ParsedString
from sqlfluff.core.parser.segments.base import BaseSegment
from sqlfluff.core.rules.base import RulePack

from sqlfluff_dbsp import fix_guard
from sqlfluff_dbsp.i18n import translate
from sqlfluff_dbsp.rule_map import RULE_POINTS, SECTIONS, is_internal_error, is_parse_error

# DC05: a fragment may declare a variable that the rest of the procedure uses
FRAGMENT_EXCLUDE = ["LT12", "LT13", "CM02", "DC05"]
# Only the layout, case and optional alias marker changes checked by fix_guard.
# LT05 needs manual line breaking. LT06 can affect function resolution in MySQL.
AUTO_FIX_RULES = frozenset({
    "AL01", "AL02", "CP01", "CP04", "CP05",
    "LT01", "LT02", "LT03", "LT07", "LT08", "LT10", "LT11", "LT12", "LT13", "LT15",
})

_config_cache: dict[tuple, FluffConfig] = {}
_skip_reparse = ContextVar("sqlfluff_dbsp_skip_reparse", default=False)
_validate_segment = BaseSegment.validate_segment_with_reparse


def _validate_unless_deferred(self, *args, **kwargs):
    if _skip_reparse.get():
        return True
    return _validate_segment(self, *args, **kwargs)


BaseSegment.validate_segment_with_reparse = _validate_unless_deferred  # type: ignore[method-assign]


def get_config(config_path: str, fragment: bool = False, extra_exclude: Optional[list[str]] = None) -> FluffConfig:
    key = (config_path, fragment, tuple(extra_exclude or ()))
    cfg = _config_cache.get(key)
    if cfg is not None:
        return cfg
    base = get_simple_config(config_path=config_path)
    exclude = base.get("exclude_rules") or []
    if isinstance(exclude, str):
        exclude = [x.strip() for x in exclude.split(",") if x.strip()]
    exclude = list(exclude)
    add = (FRAGMENT_EXCLUDE if fragment else []) + list(extra_exclude or [])
    if add:
        exclude = exclude + [x for x in add if x not in exclude]
        cfg = get_simple_config(config_path=config_path, exclude_rules=exclude)
    else:
        cfg = base
    _config_cache[key] = cfg
    return cfg


def decode_sql(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1251")


def inner_lines(text: str) -> set[int]:
    """0-based numbers of lines that start inside a multi-line token: a string literal,
    a `quoted` identifier or a /* block comment */. Their leading whitespace is data, not indent."""
    inner: set[int] = set()
    line = 0
    i, n = 0, len(text)
    state = ""  # "", "'", '"', "`", "/*", "--"
    while i < n:
        c = text[i]
        if c == "\n":
            line += 1
            if state == "--":
                state = ""
            elif state:
                inner.add(line)
            i += 1
            continue
        if not state:
            if c in "'\"`":
                state = c
            elif text.startswith("/*", i):
                state = "/*"
                i += 1
            elif c == "#" or text.startswith("-- ", i) or text.startswith("--\t", i) or text.startswith("--\n", i):
                state = "--"
        elif state == "/*":
            if text.startswith("*/", i):
                state = ""
                i += 1
        elif state in "'\"":
            if c == "\\":
                i += 1  # escaped character (an escaped newline still continues the literal)
                if i < n and text[i] == "\n":
                    line += 1
                    inner.add(line)
            elif c == state:
                state = ""
        elif state == "`" and c == "`":
            state = ""
        i += 1
    return inner


def _prepare(sql: str, fragment: bool):
    if sql.startswith("﻿"):
        sql = sql[1:]
    crlf = "\r\n" in sql
    text = sql.replace("\r\n", "\n")
    indent = ""
    if fragment:
        inner = inner_lines(text)
        all_lines = text.split("\n")
        lines = [ln for k, ln in enumerate(all_lines) if ln.strip() and k not in inner]
        if lines:
            indent = re.match(r"[ \t]*", lines[0]).group(0)
            for ln in lines[1:]:
                while indent and not ln.startswith(indent):
                    indent = indent[:-1]
        if indent:
            text = "\n".join(ln if k in inner else (ln[len(indent):] if ln.startswith(indent) else ln.lstrip(" \t"))
                             for k, ln in enumerate(all_lines))
    return text, crlf, indent


def _restore(text: str, crlf: bool, indent: str) -> str:
    if indent:
        inner = inner_lines(text)
        text = "\n".join(indent + ln if ln.strip() and k not in inner else ln
                         for k, ln in enumerate(text.split("\n")))
    if crlf:
        text = text.replace("\n", "\r\n")
    return text


def _kind(v: dict) -> str:
    if is_internal_error(v):
        return "internal"
    if is_parse_error(v):
        return "parse"
    return "style"


def _normalise(records: list[dict], indent: str) -> list[dict[str, Any]]:
    out = []
    for r in records:
        code = r.get("code", "")
        point, title = RULE_POINTS.get(code, ("-", ""))
        line = r.get("start_line_no", 1)
        col = r.get("start_line_pos", 1)
        end_line = r.get("end_line_no", line)
        end_col = r.get("end_line_pos", col)
        if indent:
            col += len(indent)
            end_col += len(indent)
        out.append({
            "line": line,
            "col": col,
            "end_line": end_line,
            "end_col": end_col,
            "code": code,
            "name": r.get("name", ""),
            "description": translate(code, r.get("description", "")),
            "description_en": r.get("description", ""),
            "warning": bool(r.get("warning", False)),
            "fixable": bool(r.get("fixes")) and code in AUTO_FIX_RULES,
            "kind": _kind(r),
            "point": point,
            "section": point.split(".")[0] if point not in ("-", "") else "-",
            "title": title,
        })
    out.sort(key=lambda v: (v["line"], v["col"], v["code"]))
    return out


_DEFINER = re.compile(r"\bDEFINER\s*=\s*(?!CURRENT_USER\b)(\S+?)@(\S+?)(?=\s|$)", re.I)
_PLAIN_ACCOUNT_PART = re.compile(r"[A-Za-z0-9_$.]+|`[^`]*`|'[^']*'|\"[^\"]*\"")


def parse_hints(text: str) -> list[str]:
    """Likely causes of a parse error that SQLFluff itself cannot name.

    Both usually come from copying code through a messenger or a web page: backticks are
    eaten as Markdown, spaces become non-breaking.
    """
    hints = []
    m = _DEFINER.search(text)
    if m and not all(_PLAIN_ACCOUNT_PART.fullmatch(p) for p in m.groups()):
        hints.append(f"в DEFINER={m.group(1)}@{m.group(2)} имя пользователя и хост нужно взять в кавычки: "
                     f"DEFINER=`user`@`%` (обратные кавычки часто теряются при копировании из мессенджера)")
    nbsp = text.find(" ")
    if nbsp >= 0:
        hints.append(f"в тексте есть неразрывные пробелы (U+00A0), первый - в строке {text.count(chr(10), 0, nbsp) + 1}; "
                     f"замените их обычными пробелами или табуляцией")
    return hints


def lint_text(sql: str, config_path: str, fragment: bool = False,
              extra_exclude: Optional[list[str]] = None) -> list[dict[str, Any]]:
    text, _crlf, indent = _prepare(sql, fragment)
    cfg = get_config(config_path, fragment, extra_exclude)
    out = _violations(Linter(config=cfg).lint_string(text), indent)
    if any(v["kind"] == "parse" for v in out):
        hints = parse_hints(text)
        if hints:
            for v in out:
                if v["kind"] == "parse":
                    v["description"] = "Вероятная причина: " + "; ".join(hints) + ". " + v["description"]
    return out


def fix_text(sql: str, config_path: str, fragment: bool = False, rename: bool = False) -> dict[str, Any]:
    """Apply automatic fixes (formatting/case only). Returns fixed text and counters.

    rename=True additionally renames local variables/cursors to var_/cur_ (opt-in, see rename.py).
    """
    text, crlf, indent = _prepare(sql, fragment)
    linter = Linter(config=get_config(config_path, fragment))
    rules = linter.get_rulepack()
    original = linter.parse_string(text)
    parsed = original
    renamed: list = []
    skipped: list = []
    if rename and parsed.root_variant() and not parsed.violations:
        from sqlfluff_dbsp.rename import rename_prefixes

        r = rename_prefixes(text, linter.config, parsed=original)
        renamed, skipped = r["renamed"], r["skipped"]
        parsed = r["parsed"]
    fixed, before_v, blocked = _safe_fix(parsed, linter, rules, indent)
    source = sql.removeprefix("\ufeff").replace("\r\n", "\n")
    final = _restore(fixed.source_str, False, indent)
    unsafe = None
    # Reuse the exact trees already checked in _safe_fix when no other transformation occurred.
    if final != source and (source != parsed.source_str or final != fixed.source_str):
        source_tree = original if source == original.source_str else linter.parse_string(source)
        final_tree = fixed if final == fixed.source_str else linter.parse_string(final)
        unsafe = _compare_parsed(source_tree, final_tree, {o.lower(): n for o, n in renamed})
    if unsafe is None and final != source and crlf and "\n" in sql.replace("\r\n", ""):
        unsafe = fix_guard.Unsafe(1, "", "в файле смешаны окончания строк LF и CRLF")
    if unsafe:
        blocked.append({"line": unsafe.line, "codes": [], "before": unsafe.before, "after": unsafe.after})
        fixed, renamed = original, []
    changed = unsafe is None and final != source
    after_v = _violations(linter.lint_parsed(fixed, rules), indent)
    before_count = _fixable_count(before_v)
    return {
        "fixed": (final.replace("\n", "\r\n") if crlf else final) if changed else sql,
        "changed": changed,
        "before": before_count,
        "remaining": len([v for v in after_v if v["kind"] == "style" and not v["warning"]]),
        "fixed_count": max(0, before_count - _fixable_count(after_v)) if changed else 0,
        "renamed": renamed,
        "rename_skipped": skipped,
        "blocked": blocked,
        "violations": after_v,
    }


def _violations(linted, indent: str) -> list[dict[str, Any]]:
    return _normalise([v.to_dict() for v in linted.get_violations(filter_warning=False)], indent)


def _fixable_count(violations: list[dict[str, Any]]) -> int:
    return sum(v["kind"] == "style" and v["fixable"] and not v["warning"] for v in violations)


def _compare_parsed(source: ParsedString, final: ParsedString, renames: Optional[dict[str, str]] = None):
    if not source.root_variant() or source.violations or not final.root_variant() or final.violations:
        return fix_guard.Unsafe(line=1, before="", after="не удалось полностью разобрать исходный или исправленный код")
    return fix_guard.compare(source.tree, final.tree, source.source_str, final.source_str, renames=renames)


@contextmanager
def _no_partial_reparse():
    """Skip SQLFluff's re-parse of every edited segment while fixing.

    SQLFluff re-parses the parent of each edit to validate it; a stored procedure is one
    BEGIN ... END segment, so every whitespace fix re-parses the whole procedure (half of the
    fix time on long procedures). The result is validated once, completely, by fix_guard.
    """
    token = _skip_reparse.set(True)
    try:
        yield
    finally:
        _skip_reparse.reset(token)


def _safe_fix(original: ParsedString, linter: Linter, rules: RulePack, indent: str):
    """Fix the text; a rule whose fix would change the meaning of the code is not applied.

    Returns (fixed text, violations before fixing, blocked) where blocked lists
    {"line", "codes", "before", "after"} for every rule that was switched off.
    """
    blocked: list[dict[str, Any]] = []
    if not original.root_variant() or original.violations:
        return original, [], blocked
    active = {rule.code for rule in rules.rules if rule.code in AUTO_FIX_RULES}
    before_v: list[dict[str, Any]] = []
    while active:
        pack = RulePack([rule for rule in rules.rules if rule.code in active], rules.reference_map)
        with _no_partial_reparse():
            linted = linter.lint_parsed(original, pack, fix=True)
        v = _violations(linted, indent)
        if not before_v:
            before_v = v
        if linted.templated_file is None:
            break
        fixed, _ok = linted.fix_string()
        if fixed == original.source_str:
            break
        candidate = linter.parse_string(fixed)
        bad = _compare_parsed(original, candidate)
        if bad is None:
            return candidate, before_v, blocked
        fixable = [x for x in v if x["fixable"] and x["code"] in active]
        codes = sorted({x["code"] for x in fixable if x["line"] <= bad.line <= max(x["end_line"], x["line"])})
        if not codes:
            codes = sorted({x["code"] for x in fixable})
        blocked.append({"line": bad.line, "codes": codes, "before": bad.before, "after": bad.after})
        if not codes:
            break
        active.difference_update(codes)
    return original, before_v, blocked


def lint_file(path: str, config_path: str, fragment: bool = False) -> list[dict[str, Any]]:
    with open(path, "rb") as fh:
        return lint_text(decode_sql(fh.read()), config_path, fragment=fragment)


def meta() -> dict[str, Any]:
    import sqlfluff

    from sqlfluff_dbsp import __version__

    return {"sqlfluff": sqlfluff.__version__, "plugin": __version__, "sections": SECTIONS,
            "points": {k: list(v) for k, v in RULE_POINTS.items()}}
