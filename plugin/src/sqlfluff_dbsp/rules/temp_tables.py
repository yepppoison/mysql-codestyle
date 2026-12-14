"""3.5 (и 3.3): временные таблицы - DROP перед CREATE, в EXIT HANDLER, перед LEAVE и в конце процедуры."""
from __future__ import annotations

import difflib

from sqlfluff.core.rules import BaseRule, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import RootOnlyCrawler, SegmentSeekerCrawler

from sqlfluff_dbsp.segments import (
    IDENT_TYPES, Unit, block_label, code_children, first_child, ident_name, ident_name_lower, is_handler,
    is_temporary, iter_units, loc, main_block, temp_creates, temp_drops, unquote,
)


class Rule_TT04(BaseRule):
    """3.5: имя временной таблицы начинается с tmp_."""

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"create_table_statement"})
    config_keywords = ["temp_table_prefix"]

    def _eval(self, context: RuleContext):
        if not is_temporary(context.segment):
            return None
        table = first_child(context.segment, "table_reference")
        if table is None or ident_name_lower(table).startswith(self.temp_table_prefix.lower()):
            return None
        name = next((s for s in reversed(table.segments) if s.is_type(*IDENT_TYPES)), table)
        return LintResult(anchor=name, description=(
            f"3.5: имя временной таблицы {name.raw} должно начинаться с {self.temp_table_prefix}"))


class Rule_TT01(BaseRule):
    """3.3, 3.5: перед CREATE TEMPORARY TABLE должен быть DROP, EXIT HANDLER удаляет временные таблицы."""

    groups = ("all", "dbsp")
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        results = []
        for unit in iter_units(context.segment):
            creates = temp_creates(unit)
            drops = temp_drops(unit.crawl("drop_table_statement"))
            events = [(pos, "create", name, seg) for pos, name, seg in creates]
            events += [(pos, "drop", name, seg) for pos, name, seg in drops]
            events.sort(key=lambda e: (e[0], 0 if e[1] == "drop" else 1))
            dropped: set[str] = set()
            for _, kind, name, seg in events:
                if kind == "drop":
                    dropped.add(name)
                elif name not in dropped:
                    results.append(LintResult(
                        anchor=seg,
                        description=f"3.5: перед созданием `{name}` нет DROP TEMPORARY TABLE IF EXISTS"))
            temps = {name for _, name, _ in creates}
            if not temps:
                continue
            for handler in unit.crawl("declare_statement"):
                if not is_handler(handler, "EXIT"):
                    continue
                in_handler = {name for _, name, _ in temp_drops(handler.recursive_crawl("drop_table_statement"))}
                missing = temps - in_handler
                if missing:
                    results.append(LintResult(
                        anchor=handler,
                        description=f"3.3/3.5: EXIT HANDLER не удаляет временные таблицы: {', '.join(sorted(missing))}"))
        return results or None


class Rule_TT02(BaseRule):
    """3.5: временные таблицы удаляются перед каждым LEAVE из основного блока и в конце процедуры."""

    groups = ("all", "dbsp")
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        results = []
        for unit in iter_units(context.segment):
            if not unit.routine:
                continue
            block = main_block(unit.segment)
            creates = temp_creates(unit)
            if block is None or not creates:
                continue
            label = block_label(block)
            if label:
                results += self._check_leaves(block, label, creates)
            results += self._check_end(unit, creates)
        return results or None

    @staticmethod
    def _check_leaves(block, label: str, creates: list[tuple]) -> list[LintResult]:
        """Every LEAVE <main label> is preceded (in its statement list) by DROP of the live temporary tables."""
        results = []
        for slist in block.recursive_crawl("statement_list", no_recursive_seg_type="declare_statement"):
            dropped_here: set[str] = set()
            for st in slist.segments:
                if not st.is_type("statement"):
                    continue
                code = code_children(st)
                inner = code[0] if code else None
                if inner is None:
                    continue
                if inner.is_type("drop_table_statement"):
                    dropped_here |= {ident_name_lower(t) for t in inner.recursive_crawl("table_reference")}
                elif inner.is_type("leave_statement"):
                    target = next((unquote(s.raw).lower() for s in code_children(inner) if s.is_type(*IDENT_TYPES)),
                                  None)
                    if target != label:
                        continue
                    alive = {n for pos, n, _ in creates if pos < loc(inner)}
                    missing = alive - dropped_here
                    if missing:
                        results.append(LintResult(
                            anchor=inner,
                            description=f"3.5: перед LEAVE {label} не удалены временные таблицы: "
                                        f"{', '.join(sorted(missing))}"))
        return results

    @staticmethod
    def _check_end(unit: Unit, creates: list[tuple]) -> list[LintResult]:
        """Every created temporary table is dropped after its (last) creation, outside handlers."""
        results = []
        drops = temp_drops(unit.crawl("drop_table_statement", skip=["declare_statement"]))
        last_create: dict[str, tuple] = {}
        for pos, name, seg in creates:
            last_create[name] = (pos, seg)
        for name, (pos, seg) in sorted(last_create.items()):
            if not any(n == name and dpos > pos for dpos, n, _ in drops):
                results.append(LintResult(
                    anchor=seg, description=f"3.5: временная таблица `{name}` не удаляется в конце процедуры"))
        return results


class Rule_TT03(BaseRule):
    """3.5: DROP TEMPORARY TABLE таблицы, которая в процедуре не создается (вероятно, опечатка в имени).

    Предупреждение: временную таблицу может создавать вызывающая процедура.
    """

    groups = ("all", "dbsp")
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        results = []
        for unit in iter_units(context.segment):
            if not unit.routine:
                continue  # a fragment does not show where its temporary tables come from
            originals: dict[str, str] = {}  # lower name -> name as written in CREATE
            for c in unit.crawl("create_table_statement"):
                if is_temporary(c):
                    t = first_child(c, "table_reference")
                    if t is not None:
                        originals[ident_name_lower(t)] = ident_name(t) or ""
            reported: set[str] = set()
            for d in unit.crawl("drop_table_statement"):
                if not is_temporary(d):
                    continue
                for t in d.recursive_crawl("table_reference"):
                    name = ident_name(t) or ""
                    if name.lower() in originals or name.lower() in reported:
                        continue
                    reported.add(name.lower())
                    close = difflib.get_close_matches(name.lower(), list(originals), n=1, cutoff=0.6)
                    hint = (f" Возможно, опечатка: `{originals[close[0]]}`." if close
                            else " Если ее создает вызывающая процедура — это не ошибка.")
                    results.append(LintResult(
                        anchor=t,
                        description=f"3.5: временная таблица `{name}` удаляется, но в процедуре не создается.{hint}"))
        return results or None
