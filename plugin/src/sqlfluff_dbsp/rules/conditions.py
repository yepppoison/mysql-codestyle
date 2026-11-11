"""1.6: при смешении AND и OR в одном условии AND-группы заключаются в скобки."""
from __future__ import annotations

from sqlfluff.core.rules import BaseRule, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import SegmentSeekerCrawler


class Rule_FM02(BaseRule):
    """1.6: при смешении AND и OR в одном условии AND-группы заключаются в скобки."""

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"expression"})

    def _eval(self, context: RuleContext):
        # only operators of this expression level: bracketed sub-expressions are separate segments
        ops = [s for s in context.segment.segments if s.is_type("binary_operator")]
        ands = [s for s in ops if s.raw.upper() in ("AND", "&&")]
        ors = [s for s in ops if s.raw.upper() in ("OR", "||")]
        if ands and ors:
            return LintResult(anchor=ands[0],
                              description="1.6: условие смешивает AND и OR без скобок, заключите AND-группы в скобки")
        return None
