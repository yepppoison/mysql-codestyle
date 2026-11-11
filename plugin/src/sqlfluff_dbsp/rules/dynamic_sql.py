"""3.4: динамический SQL - полный цикл PREPARE -> EXECUTE -> DEALLOCATE PREPARE -> SET @sql = NULL."""
from __future__ import annotations

from sqlfluff.core.rules import BaseRule, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import RootOnlyCrawler

from sqlfluff_dbsp.segments import code_children, iter_units, loc, null_assignments, prepare_info, unquote


def _executes(unit) -> list[tuple[str, int]]:
    """(statement name, position) of every EXECUTE of the unit."""
    out = []
    for e in unit.crawl("execute_segment"):
        name = next((unquote(s.raw).lower() for s in code_children(e)
                     if s.is_type("naked_identifier", "object_reference", "quoted_identifier")), None)
        out.append((name, loc(e)))
    return out


class Rule_DS01(BaseRule):
    """3.4: полный цикл PREPARE -> EXECUTE -> DEALLOCATE PREPARE.

    Проверяется порядок в тексте процедуры (EXECUTE и DEALLOCATE после PREPARE), а не все
    ветки исполнения: PREPARE в одной ветке IF и EXECUTE в другой правило не различит.
    """

    groups = ("all", "dbsp")
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        results = []
        for unit in iter_units(context.segment):
            prepared, deallocs = prepare_info(unit)
            executes = _executes(unit)
            for n, (seg, _) in prepared.items():
                if not any(en == n and pos > loc(seg) for en, pos in executes):
                    results.append(LintResult(anchor=seg, description=f"3.4: PREPARE `{n}` без EXECUTE"))
                if not any(dn == n and loc(d) > loc(seg) for dn, d in deallocs):
                    results.append(LintResult(anchor=seg, description=f"3.4: PREPARE `{n}` без DEALLOCATE PREPARE"))
        return results or None


class Rule_DS02(BaseRule):
    """3.4: после DEALLOCATE PREPARE переменная запроса обнуляется (SET @sql = NULL)."""

    groups = ("all", "dbsp")
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        results = []
        for unit in iter_units(context.segment):
            prepared, deallocs = prepare_info(unit)
            nulls = null_assignments(unit)
            for name, dealloc in deallocs:
                info = prepared.get(name)
                if not info or not info[1]:
                    continue  # PREPARE ... FROM 'literal': nothing to reset
                var = info[1]
                if not any(v == var and pos > loc(dealloc) for pos, v in nulls):
                    results.append(LintResult(
                        anchor=dealloc,
                        description=f"3.4: после DEALLOCATE PREPARE `{name}` обнулите переменную: SET @{var} = NULL",
                    ))
        return results or None
