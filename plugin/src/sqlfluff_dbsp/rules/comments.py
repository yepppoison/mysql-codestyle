"""2.2, 3.12: COMMENT у таблиц и колонок, заголовочный комментарий длинных процедур."""
from __future__ import annotations

from sqlfluff.core.rules import BaseRule, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import RootOnlyCrawler

from sqlfluff_dbsp.segments import (
    COMMENT_TYPES, IDENT_TYPES, ROUTINE_TYPES, as_bool, code_children, column_definitions, first_child, ident_name,
    is_temporary, keywords, main_block, unquote,
)


class Rule_CM01(BaseRule):
    """2.2 и общие принципы: у таблиц и колонок есть COMMENT (CREATE TABLE, ALTER TABLE ADD/MODIFY/CHANGE COLUMN)."""

    groups = ("all", "dbsp")
    config_keywords = ["check_temporary"]
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        results = []
        for st in context.segment.recursive_crawl("create_table_statement", "alter_table_statement"):
            if is_temporary(st) and not as_bool(self.check_temporary):
                continue
            table_ref = first_child(st, "table_reference")
            table = ident_name(table_ref) or "?"
            if st.is_type("create_table_statement"):
                is_like = "LIKE" in keywords(st)
                has_comment = any(s.raw.upper() == "COMMENT" or s.is_type("comment_clause") for s in code_children(st))
                if not is_like and not has_comment:
                    results.append(LintResult(anchor=table_ref or st,
                                              description=f"2.2: у таблицы `{table}` нет COMMENT"))
            for col in column_definitions(st):
                if next(col.recursive_crawl("comment_clause"), None) is None:
                    ident = first_child(col, *IDENT_TYPES) or col
                    results.append(LintResult(anchor=ident,
                                              description=f"2.2: у колонки `{unquote(ident.raw)}` нет COMMENT"))
        return results or None


class Rule_CM02(BaseRule):
    """3.12: у процедур и функций длиннее 250 строк есть заголовочный комментарий.

    Комментарий засчитывается перед CREATE (допускается строка DELIMITER между ними)
    или в начале тела сразу после BEGIN. Содержание комментария не проверяется.
    """

    groups = ("all", "dbsp")
    config_keywords = ["max_lines_without_header"]
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        root = context.segment
        limit = int(self.max_lines_without_header)
        raws = list(root.raw_segments)
        index = {id(s): i for i, s in enumerate(raws)}
        results = []
        for routine in root.recursive_crawl(*ROUTINE_TYPES):
            lines = routine.get_end_loc()[0] - routine.get_start_loc()[0] + 1
            if lines <= limit:
                continue
            if self._comment_before(routine, raws, index) or self._comment_after_begin(routine):
                continue
            results.append(LintResult(
                anchor=first_child(routine, "function_name") or routine,
                description=f"3.12: процедура длиной {lines} строк (больше {limit}) должна иметь заголовочный "
                            "комментарий (пример вызова, описание, ответственный, история изменений)"))
        return results or None

    @staticmethod
    def _comment_before(routine, raws, index) -> bool:
        first = routine.raw_segments[0]
        i = index.get(id(first), 0) - 1
        while i >= 0:
            s = raws[i]
            if s.is_type(*COMMENT_TYPES):
                return True
            if s.is_type("whitespace", "newline") or s.is_meta:
                i -= 1
                continue
            # DELIMITER $$ between the header and CREATE
            if s.raw.upper() == "DELIMITER" or s.is_type("delimiter_argument", "statement_terminator", "delimiter"):
                i -= 1
                continue
            return False
        return False

    @staticmethod
    def _comment_after_begin(routine) -> bool:
        block = main_block(routine)
        if block is None:
            return False
        seen_begin = False
        for s in block.raw_segments:
            if not seen_begin:
                if s.is_type("keyword") and s.raw.upper() == "BEGIN":
                    seen_begin = True
                continue
            if s.is_type("whitespace", "newline") or s.is_meta:
                continue
            return s.is_type(*COMMENT_TYPES)
        return False
