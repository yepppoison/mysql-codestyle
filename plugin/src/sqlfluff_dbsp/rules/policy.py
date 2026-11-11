"""Политика проверки: директивы `-- sqlfluff:...` в проверяемом коде не действуют.

SQLFluff читает строки `-- sqlfluff:<ключ>:<значение>` прямо из проверяемого файла и меняет по ним
конфиг (диалект, набор правил, настройки). Тогда часть политики проверки задает автор кода.
Плагин отключает такие директивы (`allow_inline_config = False`, см. sqlfluff_dbsp.__init__),
а FM04 сообщает о них, чтобы строка не осталась незамеченной.
"""
from __future__ import annotations

from sqlfluff.core.rules import BaseRule, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import SegmentSeekerCrawler

DIRECTIVE_PREFIXES = ("-- sqlfluff", "--sqlfluff")


class Rule_FM04(BaseRule):
    """0: директива `-- sqlfluff:...` в коде не действует: правила задает только конфиг проверки."""

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"inline_comment", "comment"})
    config_keywords = ["allow_inline_config"]

    def _eval(self, context: RuleContext):
        seg = context.segment
        if seg.segments or not seg.raw.startswith(DIRECTIVE_PREFIXES):
            return None
        if seg.pos_marker is None or seg.pos_marker.source_position()[1] != 1:
            return None  # SQLFluff reads a directive only at the start of a line
        if self.allow_inline_config:
            return None
        return LintResult(anchor=seg, description="0: директива SQLFluff в коде не действует - "
                                                  "правила проверки задает только конфиг, уберите строку")
