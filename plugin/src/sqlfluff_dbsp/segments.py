"""Helpers for walking the SQLFluff parse tree of MySQL stored code.

Shared by the rules (``sqlfluff_dbsp.rules``) and by the opt-in renamer
(``sqlfluff_dbsp.rename``). Nothing here depends on a particular rule.
"""
from __future__ import annotations

from typing import Any, Iterable, Iterator, Optional

ROUTINE_TYPES = ("create_procedure_statement", "create_function_statement")
IDENT_TYPES = ("naked_identifier", "quoted_identifier")
NON_CODE = ("whitespace", "newline", "indent", "dedent", "inline_comment", "block_comment", "comment")
COMMENT_TYPES = ("inline_comment", "block_comment", "comment")


# ---------------------------------------------------------------- generic segment access


def keywords(seg) -> list[str]:
    """Keywords that are direct children of the segment, upper case."""
    return [s.raw.upper() for s in seg.segments if s.is_type("keyword")]


def code_children(seg) -> list:
    """Direct children that are code (no whitespace / comments / meta)."""
    return [s for s in seg.segments if not s.is_type(*NON_CODE) and not s.is_meta]


def into_variables(clause) -> bool:
    """Распознаёт INTO var_a, var_b. Исключает OUTFILE, DUMPFILE и имена без запятой."""
    targets = code_children(clause)[1:]
    return len(targets) % 2 == 1 and all(
        s.is_type("comma" if i % 2 else "variable") for i, s in enumerate(targets)
    )


def unquote(raw: str) -> str:
    return raw.strip().strip("`").strip('"')


def loc(seg) -> tuple[int, int]:
    return seg.get_start_loc()


def first_child(seg, *types: str):
    return next((s for s in seg.segments if s.is_type(*types)), None)


def ident_name(seg) -> Optional[str]:
    """Name from a reference (table_reference, index_reference...): the last identifier."""
    if seg is None:
        return None
    if seg.is_type(*IDENT_TYPES):
        return unquote(seg.raw)
    idents = [s for s in seg.segments if s.is_type(*IDENT_TYPES)]
    if idents:
        return unquote(idents[-1].raw)
    return unquote(seg.raw) if seg.raw.strip() else None


def declared_kind(decl, json_types: tuple[str, ...] = ("JSON",)) -> str:
    """Kind of a DECLARE: 'handler' | 'condition' | 'cur' | 'json' | 'var'."""
    kws = keywords(decl)
    if "HANDLER" in kws:
        return "handler"
    if "CONDITION" in kws:
        return "condition"
    if "CURSOR" in kws:
        return "cur"
    dt = first_child(decl, "data_type")
    if dt is not None and dt.raw.strip().upper().split("(")[0].split()[0] in json_types:
        return "json"
    return "var"


def ident_name_lower(seg) -> str:
    return (ident_name(seg) or "").lower()


# ---------------------------------------------------------------- config values


def csv(value: Any) -> list[str]:
    """Comma separated config value -> list of stripped, non-empty strings."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [v.strip() for v in str(value).split(",") if v.strip()]


def as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


# ---------------------------------------------------------------- statement classification


def is_handler(decl, kind: Optional[str] = None) -> bool:
    """DECLARE ... HANDLER; with kind = "EXIT" / "CONTINUE" only that kind."""
    kws = keywords(decl)
    if "HANDLER" not in kws:
        return False
    return kind is None or kind in kws


def is_full_rollback(tx) -> bool:
    kws = keywords(tx)
    return bool(kws) and kws[0] == "ROLLBACK" and "TO" not in kws


def is_start_transaction(tx) -> bool:
    kws = keywords(tx)
    return bool(kws) and kws[0] in ("START", "BEGIN")


def is_temporary(stmt) -> bool:
    return "TEMPORARY" in keywords(stmt)


def session_var(raw: str) -> Optional[str]:
    """`@name` -> "name" (lower case); None for anything else, including @@system vars."""
    raw = raw.strip()
    if raw.startswith("@") and not raw.startswith("@@"):
        return unquote(raw[1:]).lower()
    return None


def is_null_value(values: list) -> bool:
    return "".join(v.raw for v in values).strip().upper() == "NULL"


# ---------------------------------------------------------------- units of analysis


class Unit:
    """Unit of analysis: a routine (CREATE PROCEDURE / FUNCTION) or the rest of the file.

    For a fragment without CREATE PROCEDURE the unit is the whole file.
    """

    def __init__(self, segment, exclude: Optional[tuple] = None, routine: bool = False):
        self.segment = segment
        self.exclude = list(exclude) if exclude else None
        self.routine = routine

    def crawl(self, *types: str, skip: Optional[Iterable[str]] = None) -> Iterator:
        """Segments of the given types inside the unit, not descending into `skip` types."""
        no_rec = list(self.exclude or [])
        if skip:
            no_rec.extend(skip)
        for seg in self.segment.recursive_crawl(*types, no_recursive_seg_type=no_rec or None):
            if self.exclude and seg.is_type(*self.exclude) and seg is not self.segment:
                continue
            yield seg


def iter_units(root) -> list[Unit]:
    routines = list(root.recursive_crawl(*ROUTINE_TYPES))
    units = [Unit(r, routine=True) for r in routines]
    units.append(Unit(root, exclude=ROUTINE_TYPES if routines else None))
    return units


# ---------------------------------------------------------------- routines


def routine_comment(routine) -> str:
    for ch in routine.recursive_crawl("characteristic_statement", no_recursive_seg_type="function_definition"):
        for cc in ch.recursive_crawl("comment_clause"):
            lit = first_child(cc, "quoted_literal")
            if lit is not None:
                return lit.raw
    return ""


def routine_params(routine) -> list:
    plist = next(routine.recursive_crawl("procedure_parameter_list", "function_parameter_list",
                                         no_recursive_seg_type="function_definition"), None)
    if plist is None:
        return []
    return list(plist.recursive_crawl("parameter"))


def main_block(routine):
    """The BEGIN ... END compound statement of a routine."""
    fd = first_child(routine, "function_definition")
    if fd is None:
        return None
    return first_child(fd, "compound_statement")


def block_label(block) -> Optional[str]:
    """`label: BEGIN` -> "label" (lower case)."""
    if block is None:
        return None
    code = code_children(block)
    if len(code) >= 2 and code[0].is_type(*IDENT_TYPES) and code[1].is_type("colon"):
        return unquote(code[0].raw).lower()
    return None


# ---------------------------------------------------------------- SET / PREPARE


def set_assignments(set_stmt) -> list[tuple]:
    """[(target_segment, [value segments])] of a SET statement."""
    groups: list[list] = []
    group: list = []
    for s in code_children(set_stmt):
        if s.is_type("keyword") and s.raw.upper() == "SET" and not groups and not group:
            continue
        if s.is_type("comma"):
            if group:
                groups.append(group)
            group = []
            continue
        group.append(s)
    if group:
        groups.append(group)
    out = []
    for g in groups:
        # target [op] value...
        target = next((x for x in g if x.is_type("variable", "naked_identifier", "column_reference",
                                                 "system_variable")), None)
        if target is None:
            continue
        rest = g[g.index(target) + 1:]
        if rest and rest[0].is_type("comparison_operator", "assignment_operator", "raw_comparison_operator"):
            rest = rest[1:]
        out.append((target, rest))
    return out


def null_assignments(unit: Unit, skip_handlers: bool = False) -> list[tuple]:
    """[(position, session var name)] of `SET @x = NULL` in the unit."""
    out = []
    skip = ["declare_statement"] if skip_handlers else None
    for st in unit.crawl("set_statement", skip=skip):
        for target, values in set_assignments(st):
            var = session_var(target.raw)
            if var and is_null_value(values):
                out.append((loc(target), var))
    return out


def prepare_info(unit: Unit) -> tuple[dict, list]:
    """PREPARE / DEALLOCATE of a unit.

    Returns ({statement name: (prepare segment, source session var or None)},
             [(statement name, deallocate segment)]).
    """
    name_types = ("naked_identifier", "object_reference", "quoted_identifier")
    prepared: dict = {}
    for p in unit.crawl("prepare_segment"):
        code = code_children(p)
        name = next((unquote(s.raw).lower() for s in code if s.is_type(*name_types)), None)
        src = None
        seen_from = False
        for s in code:
            if s.is_type("keyword") and s.raw.upper() == "FROM":
                seen_from = True
            elif seen_from:
                src = session_var(s.raw)
                break
        prepared.setdefault(name, (p, src))
    deallocs = []
    for d in unit.crawl("deallocate_segment"):
        name = next((unquote(s.raw).lower() for s in code_children(d) if s.is_type(*name_types)), None)
        deallocs.append((name, d))
    return prepared, deallocs


# ---------------------------------------------------------------- temporary tables / DDL


def temp_creates(unit: Unit) -> list[tuple]:
    """[(position, lower name, CREATE TEMPORARY TABLE segment)]."""
    out = []
    for c in unit.crawl("create_table_statement"):
        if is_temporary(c):
            t = first_child(c, "table_reference")
            if t is not None:
                out.append((loc(c), ident_name_lower(t), c))
    return out


def temp_drops(segment_iter: Iterable) -> list[tuple]:
    """[(position, lower name, DROP TEMPORARY TABLE segment)] for every table of every DROP."""
    out = []
    for d in segment_iter:
        if is_temporary(d):  # the codestyle requires DROP TEMPORARY TABLE
            for t in d.recursive_crawl("table_reference"):
                out.append((loc(d), ident_name_lower(t), d))
    return out


def column_definitions(stmt) -> list:
    out = [s for s in stmt.segments if s.is_type("column_definition")]
    br = first_child(stmt, "bracketed")
    if br is not None and stmt.is_type("create_table_statement"):
        out += [s for s in br.segments if s.is_type("column_definition")]
    return out
