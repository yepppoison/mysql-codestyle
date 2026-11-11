"""1.2: алиасы колонок без необходимости."""
from __future__ import annotations

from sqlfluff.core.rules import BaseRule, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import SegmentSeekerCrawler

from sqlfluff_dbsp.segments import IDENT_TYPES, code_children, first_child, unquote


class Rule_FM03(BaseRule):
    """1.2: не нужно задавать колонке алиас, совпадающий с ее именем (`t.id AS id`).

    Сравнение с учетом регистра: `t.Id AS id` меняет регистр имени колонки в результате,
    это не лишний алиас. Правило только сообщает, код не исправляет.
    """

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"select_clause_element"})

    def _eval(self, context: RuleContext):
        code = code_children(context.segment)
        if len(code) != 2 or not code[0].is_type("column_reference") or not code[1].is_type("alias_expression"):
            return None  # an expression, a function call or no alias
        column_idents = [s for s in code[0].segments if s.is_type(*IDENT_TYPES)]
        alias_ident = first_child(code[1], *IDENT_TYPES)
        if not column_idents or alias_ident is None:
            return None
        column = unquote(column_idents[-1].raw)
        if unquote(alias_ident.raw) != column:
            return None
        return LintResult(
            anchor=code[1],
            description=f"1.2: лишний алиас: колонка `{code[0].raw}` и без него называется `{column}`")
