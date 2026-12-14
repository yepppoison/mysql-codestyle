"""3.1 и 3.9: положение THEN и списка переменных SELECT ... INTO."""
from __future__ import annotations

from sqlfluff.core.parser import KeywordSegment, WhitespaceSegment
from sqlfluff.core.rules import BaseRule, LintFix, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import SegmentSeekerCrawler

from sqlfluff_dbsp.segments import COMMENT_TYPES, into_variables


def _line_breaks(segment):
    """Соседние части оператора, разделённые переносом на их собственном уровне."""
    previous = None
    gap = []
    for child in segment.segments:
        if child.is_code:
            if previous is not None and any(s.is_type("newline") for s in gap):
                yield previous, child, gap
            gap = []
            previous = child
        elif not child.is_meta:
            gap.append(child)


def _join(gap, *, space=True):
    """Замена только пробельных сегментов. Перед запятой пробел не нужен."""
    newline = next((s for s in gap if s.is_type("newline")), None) if space else None
    return [LintFix.replace(s, [WhitespaceSegment()]) if s is newline else LintFix.delete(s)
            for s in gap]


class Rule_FM05(BaseRule):
    """3.1: THEN остаётся на строке с концом условия IF, ELSEIF или WHEN."""

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"if_then_statement", "when_clause"})
    is_fix_compatible = True

    def _eval(self, context: RuleContext):
        results = []
        # У IF с несколькими ELSEIF все пары «условие — THEN» на одном уровне.
        for condition, child, gap in _line_breaks(context.segment):
            if not (condition.is_type("expression") and child.is_type("keyword") and child.raw_upper == "THEN"):
                continue
            description = "3.1: оставьте THEN на строке с концом условия"
            fixes = []
            if all(s.is_whitespace for s in gap):
                fixes = _join(gap)
            elif all(s.is_whitespace or (
                s.is_type(*COMMENT_TYPES) and s.raw.startswith(("#", "--"))
                and not s.raw[2:].lstrip().lower().startswith("sqlfluff")
            ) for s in gap):
                # Вставляем THEN до однострочного комментария. Его текст не меняется,
                # перевод строки после него обязателен, иначе пропадёт начало тела.
                fixes = [LintFix.create_after(condition, [WhitespaceSegment(), KeywordSegment(child.raw)]),
                         LintFix.delete(child)]
                following = context.segment.segments[context.segment.segments.index(child) + 1:]
                next_token = next((s for s in following if not s.is_meta and not s.is_type("whitespace")), None)
                if next_token and next_token.is_type("newline"):
                    for token in reversed(gap):
                        if not token.is_whitespace:
                            break
                        fixes.append(LintFix.delete(token))
            else:
                description += ", перенесите комментарий вручную"
            results.append(LintResult(anchor=child, description=description, fixes=fixes))
        return results


class Rule_FM06(BaseRule):
    """3.9: переменные SELECT ... INTO перечисляются на строке INTO через запятую и пробел."""

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"into_clause"})
    is_fix_compatible = True

    def _eval(self, context: RuleContext):
        segment = context.segment
        if not into_variables(segment):
            return None
        breaks = list(_line_breaks(segment))
        if not breaks:
            return None
        description = "3.9: укажите переменные в одной строке с INTO через запятую и пробел"
        fixes = []
        if any(s.is_type(*COMMENT_TYPES) for s in segment.segments):
            description += ", перенесите комментарий вручную"
        else:
            for _, child, gap in breaks:
                fixes.extend(_join(gap, space=not child.is_type("comma")))
        return LintResult(anchor=breaks[0][1], description=description, fixes=fixes)
