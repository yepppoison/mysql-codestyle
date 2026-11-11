"""3.8: длинные строковые литералы разбиваются через CONCAT / CONCAT_WS."""
from __future__ import annotations

from sqlfluff.core.rules import BaseRule, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import SegmentSeekerCrawler

from sqlfluff_dbsp.segments import code_children


class Rule_FM01(BaseRule):
    """3.8: строковый литерал длиннее N символов (по умолчанию 120) - разбейте через CONCAT/CONCAT_WS."""

    groups = ("all", "dbsp")
    config_keywords = ["max_string_length"]
    crawl_behaviour = SegmentSeekerCrawler({"quoted_literal"})

    def _eval(self, context: RuleContext):
        seg = context.segment
        limit = int(self.max_string_length)
        length = len(seg.raw) - 2  # without the quotes
        if length <= limit:
            return None
        if self._is_comment_literal(seg, context.parent_stack):
            return None
        return LintResult(
            anchor=seg,
            description=f"3.8: строка длиной {length} символов (больше {limit}), разбейте ее на части через CONCAT/CONCAT_WS")

    @staticmethod
    def _is_comment_literal(seg, parent_stack) -> bool:
        """COMMENT 'text' of tables / columns / procedures is not a message string."""
        if any(p.is_type("comment_clause") for p in parent_stack):
            return True
        parent = parent_stack[-1] if parent_stack else None
        if parent is None:
            return False
        siblings = code_children(parent)
        idx = next((i for i, s in enumerate(siblings) if s is seg), None)
        if not idx:
            return False
        prev = siblings[idx - 1]
        if prev.is_type("comparison_operator") and idx >= 2:  # COMMENT = 'text'
            prev = siblings[idx - 2]
        return prev.raw.upper() == "COMMENT"
