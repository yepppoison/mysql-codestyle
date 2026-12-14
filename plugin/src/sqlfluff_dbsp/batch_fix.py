"""Групповое применение правок SQLFluff для больших файлов без шаблонов.

Промежуточные деревья нужны только для расчёта следующих отступов и пробелов.
В результат попадает лишь текст, заново разобранный и проверенный в runner.
"""
from __future__ import annotations

from sqlfluff.core import Linter
from sqlfluff.core.linter.common import ParsedString
from sqlfluff.core.linter.fix import compute_anchor_edit_info
from sqlfluff.core.parser.markers import PositionMarker
from sqlfluff.core.rules.base import RulePack
from sqlfluff.core.rules.fix import LintFix
from sqlfluff.core.templaters import TemplatedFile

Plan = list[tuple[str, list[LintFix]]]


def plan_for(linted, allowed: frozenset[str]) -> Plan:
    """Сохраняем правки целиком по замечаниям, включая обе части переноса."""
    return [(v.rule_code(), v.fixes) for v in linted.get_violations(filter_warning=False)
            if v.rule_code() in allowed and v.fixes]


def _combine(plan: Plan) -> tuple[list[LintFix], set[str]]:
    used = set()
    deferred = set()
    fixes = []
    # Если меняется положение THEN или SET, расчёт новых переносов LT02 по
    # старым строкам уже неактуален. Обычные отступы можно применить сразу.
    moving = any(code.startswith("FM") for code, _ in plan)
    priority = {"LT01": 1, "LT02": 2, "LT15": 3}
    for code, group in sorted(plan, key=lambda pair: priority.get(pair[0], 0)):
        if (any(f.anchor.uuid in used for f in group)
                or moving and code == "LT02" and any(
                    e.is_type("newline") for f in group for e in f.edit or ())):
            deferred.add(code)
            continue
        fixes.extend(group)
        used.update(f.anchor.uuid for f in group)
    return fixes, deferred


def _rebuild(tree, fixes):
    """Копируем дерево один раз на группу. Исходные узлы нужны для fix_guard."""
    anchors = compute_anchor_edit_info(fixes)
    if not all(info.is_valid for info in anchors.values()):
        return None

    def build(node):
        if not node.segments:
            return node.copy()
        children = []
        for child in node.segments:
            info = anchors.pop(child.uuid, None)
            if not info:
                children.append(build(child))
                continue
            # У одного узла допустимы одновременно вставки до и после него.
            for fix in info.fixes:
                if fix.edit_type == "create_before":
                    children.extend(build(e) for e in fix.edit)
            if not info.delete and not info.replace:
                children.append(build(child))
            for fix in info.fixes:
                if fix.edit_type in ("replace", "create_after"):
                    children.extend(build(e) for e in fix.edit)
        if not children:
            raise ValueError("Пустой составной сегмент")
        return node.copy(segments=tuple(children))

    root = build(tree)
    if anchors:
        return None
    # Все координаты относятся к новому тексту. При raw исходные и рабочие
    # срезы совпадают, включая многострочные литералы и нулевые метасегменты.
    file = TemplatedFile.from_string(root.raw)

    def mark(node, offset, line, col):
        span = slice(offset, offset + len(node.raw))
        node.pos_marker = PositionMarker(span, span, file, line, col)
        if not node.segments:
            return node.pos_marker.working_loc_after(node.raw)
        for child in node.segments:
            line, col = mark(child, offset, line, col)
            offset += len(child.raw)
        return line, col

    mark(root, 0, 1, 1)
    return root, file


def candidate_text(parsed: ParsedString, linter: Linter, pack: RulePack, plan: Plan) -> str | None:
    """Одна общая группа и до двух уточнений для зависимых правок."""
    for step in range(3):
        fixes, deferred = _combine(plan)
        if not fixes:
            break
        try:
            result = _rebuild(parsed.tree, fixes)
        except (AssertionError, ValueError):
            return None
        if not result:
            return None
        tree, file = result
        codes = {code for code, _ in plan}
        if step == 2 or not deferred and codes <= {"CP01", "CP04", "CP05", "LT02", "LT15", "LT12"}:
            return tree.raw
        variant = parsed.parsed_variants[0]._replace(tree=tree, templated_file=file)
        parsed = parsed._replace(parsed_variants=[variant], source_str=tree.raw)
        # Переносы влияют на отступы, удаление хвостовых пробелов открывает
        # пустые строки. Новые нарушения других правил поймает итоговая проверка.
        retry = deferred | {"LT02", "LT12", "LT15"}
        if codes - {"LT01", "LT02", "LT12", "LT15"}:
            retry.add("LT01")
        group = RulePack([r for r in pack.rules if r.code in retry], pack.reference_map)
        plan = plan_for(linter.lint_parsed(parsed, group), frozenset(retry))
    return parsed.source_str
