"""3.7: сессионные переменные сбрасываются в NULL после использования (эвристика, предупреждение)."""
from __future__ import annotations

from sqlfluff.core.rules import BaseRule, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import RootOnlyCrawler

from sqlfluff_dbsp.segments import (
    as_bool, code_children, csv, is_null_value, iter_units, loc, prepare_info, session_var, set_assignments,
)


class Rule_DS03(BaseRule):
    """3.7: сессионной переменной @x, которой присвоено значение, в конце присваивается NULL (эвристика).

    Переменные из PREPARE ... FROM @x проверяются правилами DS01/DS02 и здесь пропускаются.
    Присваивания внутри обработчиков (DECLARE ... HANDLER) не учитываются.
    """

    groups = ("all", "dbsp")
    config_keywords = ["ignore_session_vars", "skip_prepare_vars"]
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        results = []
        ignore = {v.lstrip("@").lower() for v in csv(self.ignore_session_vars)}
        for unit in iter_units(context.segment):
            skip_vars = set(ignore)
            if as_bool(self.skip_prepare_vars):
                prepared, _ = prepare_info(unit)
                skip_vars |= {src for _, src in prepared.values() if src}
            last_set: dict[str, tuple] = {}
            nulls: dict[str, list] = {}
            for pos, var, is_null, seg in sorted(self._assignments(unit), key=lambda a: a[0]):
                if is_null:
                    nulls.setdefault(var, []).append(pos)
                else:
                    last_set[var] = (pos, seg)
            for var, (pos, seg) in sorted(last_set.items()):
                if var in skip_vars:
                    continue
                if not any(p > pos for p in nulls.get(var, [])):
                    results.append(LintResult(
                        anchor=seg,
                        description=f"3.7: сессионная переменная @{var} не сбрасывается после использования "
                                    f"(SET @{var} = NULL)"))
        return results or None

    @staticmethod
    def _assignments(unit) -> list[tuple]:
        """[(position, var, is_null, segment)] for SET @x = ..., SELECT ... INTO @x, @x := ... outside handlers."""
        out = []
        for st in unit.crawl("set_statement", skip=["declare_statement"]):
            for target, values in set_assignments(st):
                var = session_var(target.raw)
                if var:
                    out.append((loc(target), var, is_null_value(values), target))
        for into in unit.crawl("into_clause", skip=["declare_statement"]):
            for v in into.recursive_crawl("variable"):
                var = session_var(v.raw)
                if var:
                    out.append((loc(v), var, False, v))
        for expr in unit.crawl("expression", skip=["declare_statement"]):
            code = code_children(expr)
            for i, s in enumerate(code[:-1]):
                if s.is_type("variable") and code[i + 1].is_type("assignment_operator"):
                    var = session_var(s.raw)
                    if var:
                        out.append((loc(s), var, False, s))
        return out
