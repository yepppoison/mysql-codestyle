"""3.3, 3.9–3.11. Переносы строк в GET DIAGNOSTICS, SET, INSERT, REPLACE, CTE и оконных функциях."""
from __future__ import annotations

from sqlfluff.core.parser import NewlineSegment, WhitespaceSegment
from sqlfluff.core.rules import BaseRule, LintFix, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import SegmentSeekerCrawler

from sqlfluff_dbsp.segments import code_children


def _boundaries(parent):
    """Проверяем только промежутки между соседями, не затрагивая вложенные запросы."""
    left = None
    gap = []
    for segment in parent.segments:
        if segment.is_code:
            if left is not None:
                yield left, segment, gap
            left, gap = segment, []
        elif not segment.is_meta:
            gap.append(segment)


def _layout(results, right, gap, description, *, new_line=True):
    if any(s.is_type("newline") for s in gap) == new_line:
        return
    fixes = []
    if all(s.is_whitespace for s in gap):
        # Нужный уровень табуляции добавит LT02. Не трогаем уже стоящие пустые строки.
        separator = NewlineSegment() if new_line else WhitespaceSegment()
        if gap:
            fixes.append(LintFix.replace(gap[0], [separator]))
            fixes.extend(LintFix.delete(s) for s in gap[1:])
        else:
            fixes.append(LintFix.create_before(right, [separator]))
    else:
        description += ". Проверьте положение комментария вручную"
    results.append(LintResult(anchor=right, description=description, fixes=fixes))


class Rule_FM10(BaseRule):
    """3.3: источник строк в INSERT и REPLACE начинается с новой строки."""

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"insert_statement", "replace_statement"})
    is_fix_compatible = True

    def _eval(self, context: RuleContext):
        results = []
        for _, source, gap in _boundaries(context.segment):
            # Скобки у списка столбцов и PARTITION относятся к заголовку.
            if (source.is_type("values_clause", "set_clause_list", "select_statement",
                               "with_compound_statement", "set_expression")
                    or source.is_type("keyword") and source.raw_upper == "TABLE"
                    or source.is_type("bracketed") and "select_statement" in source.descendant_type_set):
                _layout(results, source, gap, "3.3: перенесите источник строк на следующую строку с отступом в один таб")
                break
        return results


class Rule_FM07(BaseRule):
    """3.10: WITH и каждый CTE начинаются с новой строки, AS остаётся у имени."""

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"with_compound_statement"})
    is_fix_compatible = True

    def _eval(self, context: RuleContext):
        results = []
        for left, cte, gap in _boundaries(context.segment):
            if not cte.is_type("common_table_expression"):
                if left.is_type("common_table_expression") and not cte.is_type("comma"):
                    _layout(results, cte, gap, "3.10: начните запрос после CTE с новой строки")
                continue
            _layout(results, cte, gap, "3.10: начните объявление CTE с новой строки")
            for _, token, spaces in _boundaries(cte):
                if token.is_type("keyword") and token.raw_upper == "AS":
                    _layout(results, token, spaces, "3.10: оставьте AS на строке с именем CTE", new_line=False)
                if token.is_type("bracketed"):
                    for start, query, inner in _boundaries(token):
                        if start.is_type("start_bracket"):
                            _layout(results, query, inner, "3.10: перенесите тело CTE на следующую строку")
        return results


class Rule_FM08(BaseRule):
    """3.11: OVER остаётся у функции, части составного окна располагаются на отдельных строках."""

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"over_clause", "window_specification"})
    is_fix_compatible = True

    def _eval(self, context: RuleContext):
        results = []
        parent = context.parent_stack[-1]
        if context.segment.is_type("over_clause"):
            for _, over, gap in _boundaries(parent):
                if over is context.segment:
                    _layout(results, over, gap, "3.11: оставьте OVER на строке вызова функции", new_line=False)
            return results
        parts = code_children(context.segment)
        if len(parts) < 2:
            return None
        desc = "3.11: расположите части составного окна на отдельных строках"
        for _, part, gap in _boundaries(context.segment):
            _layout(results, part, gap, desc)
        if parent.is_type("bracketed"):
            for left, right, gap in _boundaries(parent):
                if left is context.segment or right is context.segment:
                    _layout(results, right, gap, desc)
        return results


class Rule_FM09(BaseRule):
    """3.3: несколько присваиваний после CONDITION n пишутся на отдельных строках."""

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"get_diagnostics_segment"})
    is_fix_compatible = True

    def _eval(self, context: RuleContext):
        if not context.segment.get_child("comma"):
            return None  # Одиночное присваивание разрешено оставить в строке GET.
        results = []
        separator = None
        for left, right, gap in _boundaries(context.segment):
            if left.is_type("keyword") and left.raw_upper == "CONDITION":
                separator = right  # Номер условия или переменная с номером.
            elif separator is not None and right.is_type("comma"):
                # Ведущую запятую перенесёт LT04. Не отделяем её от строки ещё раз.
                if not any(s.is_type("newline") for s in gap):
                    separator = right
            elif left is separator:
                _layout(results, right, gap, "3.3: перенесите каждое присваивание после CONDITION на новую строку")
        return results


class Rule_FM11(BaseRule):
    """3.9: в многострочном списке SET каждое присваивание начинается с новой строки."""

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"set_statement"})
    is_fix_compatible = True

    def _eval(self, context: RuleContext):
        segment = context.segment
        if not segment.get_child("newline"):
            return None
        # Переносы внутри выражений, функций и литералов не разбивают список.
        separators = []
        results = []
        before_comma = None
        multiline = False
        for left, right, gap in _boundaries(segment):
            if right.is_type("comma"):
                before_comma = gap if any(s.is_type("newline") for s in gap) else None
            elif left.is_type("comma") and before_comma is not None:
                # Ведущую запятую переносит LT04, кроме запятой на отдельной строке.
                if any(s.is_type("newline") for s in gap):
                    _layout(results, left, before_comma, "3.9: поставьте запятую в конце присваивания", new_line=False)
                multiline = True
            elif left.is_type("comma") or (left.is_type("keyword") and left.raw_upper == "SET"):
                separators.append((right, gap))
                multiline |= any(s.is_type("newline") for s in gap)
        if not multiline:
            return None
        for target, gap in separators:
            _layout(results, target, gap, "3.9: перенесите каждое присваивание после SET на новую строку")
        return results
