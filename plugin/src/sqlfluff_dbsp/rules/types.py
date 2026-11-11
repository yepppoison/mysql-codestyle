"""3.2: типы булевых значений - TINYINT, а не TINYINT(1) / BOOL."""
from __future__ import annotations

from sqlfluff.core.rules import BaseRule, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import SegmentSeekerCrawler


class Rule_DC03(BaseRule):
    """3.2: запрещен TINYINT(1), используйте TINYINT.

    Без автоисправления: для клиентов TINYINT(1) и TINYINT - разные типы (Connector/J с
    tinyInt1isBit отдает TINYINT(1) как boolean), смена типа колонки - миграция, а не оформление.
    """

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"data_type"})

    def _eval(self, context: RuleContext):
        seg = context.segment
        raw = "".join(seg.raw.split()).upper()
        if raw != "TINYINT(1)":
            return None
        return LintResult(anchor=seg, description="3.2: TINYINT(1) запрещен, используйте TINYINT")


class Rule_DC04(BaseRule):
    """3.2: BOOL/BOOLEAN - синоним TINYINT(1), используйте TINYINT (предупреждение)."""

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"data_type"})

    def _eval(self, context: RuleContext):
        raw = "".join(context.segment.raw.split()).upper()
        if raw in ("BOOL", "BOOLEAN"):
            return LintResult(anchor=context.segment,
                              description=f"3.2: {raw} - синоним TINYINT(1), используйте TINYINT")
        return None
