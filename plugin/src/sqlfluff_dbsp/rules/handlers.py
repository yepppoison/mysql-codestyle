"""3.3, 3.6: обработчики ошибок и процедуры #reusable."""
from __future__ import annotations

from sqlfluff.core.rules import BaseRule, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import RootOnlyCrawler

from sqlfluff_dbsp.segments import (
    as_bool, first_child, is_full_rollback, is_handler, is_start_transaction, iter_units, routine_comment,
    routine_params, unquote,
)


class Rule_HD01(BaseRule):
    """3.3: EXIT HANDLER содержит ROLLBACK, если в процедуре есть START TRANSACTION."""

    groups = ("all", "dbsp")
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        results = []
        for unit in iter_units(context.segment):
            if not any(is_start_transaction(t) for t in unit.crawl("transaction_statement")):
                continue
            for handler in unit.crawl("declare_statement"):
                if not is_handler(handler, "EXIT"):
                    continue
                if not any(is_full_rollback(t) for t in handler.recursive_crawl("transaction_statement")):
                    results.append(LintResult(
                        anchor=handler,
                        description="3.3: в процедуре есть START TRANSACTION, EXIT HANDLER должен делать ROLLBACK"))
        return results or None


class Rule_HD02(BaseRule):
    """3.6: процедура с #reusable в COMMENT имеет параметр arg_silent_mode и не делает ROLLBACK."""

    groups = ("all", "dbsp")
    config_keywords = ["reusable_tag", "silent_mode_param", "allow_rollback_in_exit_handler"]
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        results = []
        tag = self.reusable_tag.lower()
        allow_exit_rollback = as_bool(self.allow_rollback_in_exit_handler)
        for unit in iter_units(context.segment):
            if not unit.routine or tag not in routine_comment(unit.segment).lower():
                continue
            params = [unquote(p.raw).lower() for p in routine_params(unit.segment)]
            name_seg = first_child(unit.segment, "function_name") or unit.segment
            if self.silent_mode_param.lower() not in params:
                results.append(LintResult(
                    anchor=name_seg,
                    description=f"3.6: процедура {self.reusable_tag} должна иметь параметр {self.silent_mode_param}"))
            skip = ["declare_statement"] if allow_exit_rollback else None
            for t in unit.crawl("transaction_statement", skip=skip):
                if is_full_rollback(t):
                    results.append(LintResult(
                        anchor=t,
                        description=f"3.6: в процедуре {self.reusable_tag} полный ROLLBACK запрещен, "
                                    "используйте SAVEPOINT / ROLLBACK TO SAVEPOINT"))
            if not allow_exit_rollback:
                continue
            # rollbacks inside non-EXIT handlers are still forbidden
            for handler in unit.crawl("declare_statement"):
                if is_handler(handler) and not is_handler(handler, "EXIT"):
                    for t in handler.recursive_crawl("transaction_statement"):
                        if is_full_rollback(t):
                            results.append(LintResult(
                                anchor=t, description=f"3.6: в процедуре {self.reusable_tag} полный ROLLBACK запрещен"))
        return results or None
