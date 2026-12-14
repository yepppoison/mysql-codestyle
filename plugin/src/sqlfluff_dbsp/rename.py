"""Opt-in renaming of local variables and cursors to the codestyle prefixes (2.4: var_, js_ for JSON, cur_).

Not a SQLFluff fix: renaming changes names, so it runs only when the user asks
for it (checkbox on the page) and the result is shown in the comparison first.

A name is renamed only where it surely means the variable/cursor:
* DECLARE, SET target, INTO, FETCH ... INTO, GET DIAGNOSTICS (`variable` tokens);
* unqualified references in expressions (a local variable shadows a column in MySQL);
* OPEN / FETCH / CLOSE cursor names;
and only inside the BEGIN ... END block of its DECLARE (the variable's scope): the same name
outside the block is a column or something else.
Never touched: qualified columns (t.cnt), INSERT column lists, UPDATE ... SET targets,
column aliases (AS cnt), table / column definitions, parameters (arg_), @session variables.

Safety: a variable is skipped entirely (and reported with the reason) when
* it is declared in more than one BEGIN ... END block (shadowing);
* its name is used in GROUP BY / ORDER BY / HAVING (it may mean a select alias there);
* the new name is already used in the procedure (variable, parameter, column, alias, table...);
* two variables would get the same new name (v_total and l_total -> var_total);
* the name also occurs inside a string literal (dynamic SQL text is not renamed);
* the new name is longer than 64 characters or is a reserved word.
After renaming the text is parsed again; if anything that parsed before does not parse
now, all renames are reverted.
"""
from __future__ import annotations

import re
from typing import Any

from sqlfluff.core import FluffConfig, Linter
from sqlfluff.core.linter.common import ParsedString

from sqlfluff_dbsp.reserved_words import reserved_info
from sqlfluff_dbsp.segments import IDENT_TYPES, Unit, code_children, declared_kind, iter_units, unquote

# prefixes replaced by the codestyle prefix: v_total -> var_total, c_users -> cur_users,
# JSON: json_data -> js_data, var_payload -> js_payload
STRIP = {
    "var": ["v_", "l_", "local_", "js_", "arg_"],
    "cur": ["c_", "cursor_"],
    "json": ["var_", "v_", "l_", "local_", "json_", "j_", "arg_"],
}
# camelCase prefixes stripped only before an upper case letter: jsAmount -> js_Amount, jsonData -> js_Data
CAMEL = {"json": ["json", "js"], "var": [], "cur": []}
MAX_NAME = 64  # MySQL identifier length limit


def _target(name: str, prefix: str, kind: str) -> str:
    base = name
    for s in STRIP[kind]:
        if base.lower().startswith(s.lower()) and len(base) > len(s):
            base = base[len(s):]
            break
    else:
        for s in CAMEL[kind]:
            rest = base[len(s):]
            if base.lower().startswith(s) and rest[:1].isupper():
                base = rest
                break
    return prefix + base


def _scope(unit: Unit, declare) -> Any:
    """The BEGIN ... END block (compound_statement) a DECLARE belongs to, or the unit itself."""
    path = unit.segment.path_to(declare)
    for step in reversed(path):
        if step.segment.is_type("compound_statement"):
            return step.segment
    return unit.segment


def _declared(unit: Unit) -> tuple[dict[str, str], dict[str, list]]:
    """lower name -> kind ('var' | 'json' | 'cur') for DECLAREd variables and cursors of the unit,
    and lower name -> the BEGIN ... END blocks where it is declared (its scopes)."""
    out: dict[str, str] = {}
    scopes: dict[str, list] = {}
    for d in unit.crawl("declare_statement"):
        kind = declared_kind(d)
        if kind in ("handler", "condition"):
            continue
        for s in d.segments:
            if s.is_type("variable", *IDENT_TYPES):
                low = unquote(s.raw).lower()
                out.setdefault(low, kind)
                block = _scope(unit, d)
                if not any(b is block for b in scopes.setdefault(low, [])):
                    scopes[low].append(block)
    return out, scopes


def _classify(path_types: list[str], seg) -> str:
    """'rename' | 'keep' | 'ambiguous' for one occurrence (path_types: ancestors, outermost first)."""
    parent = path_types[-1] if path_types else ""
    if seg.is_type("variable"):
        return "rename"
    if parent in ("cursor_open_close_segment", "cursor_fetch_segment"):
        return "rename"
    if parent == "declare_statement":
        return "rename"
    if parent != "column_reference":
        return "keep"  # alias, table, column definition, label, function name ...
    if any(t in ("groupby_clause", "orderby_clause", "having_clause") for t in path_types):
        return "ambiguous"
    return "rename"


def rename_prefixes(text: str, config: FluffConfig, *, parsed: ParsedString | None = None) -> dict[str, Any]:
    section = ["rules", "NM02"]
    prefixes = {
        "var": config.get("var_prefix", section=section) or "var_",
        "cur": config.get("cursor_prefix", section=section) or "cur_",
        "json": config.get("json_prefix", section=section) or "js_",
    }
    linter = Linter(config=config)
    parsed = parsed if parsed is not None else linter.parse_string(text)
    if not parsed.root_variant() or parsed.violations:
        return {"text": text, "parsed": parsed, "renamed": [], "skipped": []}
    edits: list[tuple[int, int, str]] = []
    renamed: list[list[str]] = []
    skipped: list[list[str]] = []
    for unit in iter_units(parsed.tree):
        declared, scopes = _declared(unit)
        todo = {n: k for n, k in declared.items() if not n.startswith(prefixes[k].lower())}
        if not todo:
            continue
        # every identifier-like token of the unit with its ancestors
        used_names: set[str] = set()
        strings: list[str] = []
        occurrences: dict[str, list] = {n: [] for n in todo}
        # В SELECT x AS 'alias_x' строка задаёт алиас и не содержит динамического SQL.
        alias_ids = {id(r) for al in unit.crawl("alias_expression") for r in al.raw_segments}
        for raw in unit.segment.raw_segments:
            if raw.is_type("quoted_literal", "single_quote", "double_quote"):
                if id(raw) not in alias_ids:
                    strings.append(raw.raw)
                continue
            if not raw.is_type("variable", "parameter", *IDENT_TYPES):
                continue
            low = unquote(raw.raw).lower()
            used_names.add(low)
            if low not in todo:
                continue
            path = unit.segment.path_to(raw)
            types = [p.segment.get_type() for p in path]
            # outside the BEGIN ... END block of its DECLARE the name is not the variable (a column...)
            block = scopes[low][0]
            if block is not unit.segment and not any(p.segment is block for p in path):
                occurrences[low].append(("keep", raw))
                continue
            # unqualified only: a column_reference with a single identifier
            if types and types[-1] == "column_reference":
                ref = path[-1].segment
                if len([s for s in code_children(ref) if s.is_type(*IDENT_TYPES)]) > 1:
                    occurrences[low].append(("keep", raw))
                    continue
                # INSERT/REPLACE INTO t (col, ...) and UPDATE ... SET col = ...: columns
                if (len(types) >= 3 and types[-2] == "bracketed"
                        and types[-3] in ("insert_statement", "replace_statement")):
                    occurrences[low].append(("keep", raw))
                    continue
                if types[-2:-1] == ["set_clause"] and code_children(path[-2].segment)[0] is ref:
                    occurrences[low].append(("keep", raw))
                    continue
            occurrences[low].append((_classify(types, raw), raw))
        # planned new names, to find two variables mapped to the same name
        plan: dict[str, tuple[str, str]] = {}
        for name, kind in todo.items():
            occ = occurrences[name]
            first = unquote(next((r.raw for c, r in occ if c == "rename"), name))
            plan[name] = (first, _target(first, prefixes[kind], kind))
        targets: dict[str, list[str]] = {}
        for name, (_first, new) in plan.items():
            targets.setdefault(new.lower(), []).append(name)
        for name in todo:
            occ = occurrences[name]
            first, new = plan[name]
            reason = None
            if len(scopes[name]) > 1:
                reason = "объявлена в нескольких блоках BEGIN ... END - переименуйте вручную"
            elif any(c == "ambiguous" for c, _ in occ):
                reason = "используется в GROUP BY / ORDER BY / HAVING - переименуйте вручную"
            elif new.lower() in used_names or new.lower() in declared:
                reason = f"имя {new} уже занято"
            elif len(targets[new.lower()]) > 1:
                others = ", ".join(plan[n][0] for n in targets[new.lower()] if n != name)
                reason = f"{new} получилось бы и у {others} - переименуйте вручную"
            elif len(new) > MAX_NAME:
                reason = f"{new} длиннее {MAX_NAME} символов"
            elif reserved_info(new) is not None:
                reason = f"{new} - зарезервированное слово"
            elif any(re.search(rf"(?<![\w$]){re.escape(first)}(?![\w$])", s, re.IGNORECASE) for s in strings):
                reason = "встречается внутри строки (динамический SQL?) - переименуйте вручную"
            if reason:
                skipped.append([first, reason])
                continue
            for c, raw in occ:
                if c != "rename":
                    continue
                sl = raw.pos_marker.source_slice
                quoted = raw.raw.startswith("`")
                edits.append((sl.start, sl.stop, f"`{new}`" if quoted else new))
            renamed.append([first, new])
    if not edits:
        return {"text": text, "parsed": parsed, "renamed": renamed, "skipped": skipped}
    new_text = text
    for start, stop, new in sorted(edits, reverse=True):
        new_text = new_text[:start] + new + new_text[stop:]
    candidate = linter.parse_string(new_text)
    if not candidate.root_variant() or candidate.violations:
        return {"text": text, "parsed": parsed, "renamed": [],
                "skipped": skipped + [[o, "отменено: после переименования код перестал разбираться"]
                                      for o, _n in renamed]}
    return {"text": new_text, "parsed": candidate, "renamed": renamed, "skipped": skipped}
