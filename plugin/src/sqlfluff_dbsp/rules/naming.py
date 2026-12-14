"""2.1–2.4, 3.10. Имена процедур, параметров, переменных, курсоров, CTE, индексов и зарезервированные слова."""
from __future__ import annotations

import re

from sqlfluff.core.rules import BaseRule, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import RootOnlyCrawler, SegmentSeekerCrawler

from sqlfluff_dbsp.reserved_words import reserved_info
from sqlfluff_dbsp.segments import (
    IDENT_TYPES, code_children, column_definitions, csv, declared_kind, first_child, ident_name, is_temporary,
    keywords, unquote,
)


def _procedure_name(statement):
    """Только имя процедуры, без схемы и без вызовов функций внутри аргументов CALL."""
    target = first_child(statement, "function") if statement.is_type("call_statement") else None
    name = first_child(target if target is not None else statement, "function_name")
    if name is not None:
        return next((s for s in reversed(name.segments)
                     if s.is_type("function_name_identifier", *IDENT_TYPES)), None)
    return None


def _procedure_words(name):
    parts = unquote(name.raw).split("_")
    # В старом стиле допускается лишь начальный префикс, за которым остаётся
    # минимум два слова. Названия проектов в конфигурации не храним.
    if len(parts) >= 3 and re.fullmatch(r"[A-Z][A-Za-z0-9]*", parts[0]):
        parts = parts[1:]
    if len(parts) < 2 or not re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+", "_".join(parts)):
        return []
    return parts


class Rule_NM08(BaseRule):
    """2.1: имя процедуры содержит сущность и действие в snake_case."""

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"create_procedure_statement", "call_statement"})

    def _eval(self, context: RuleContext):
        name = _procedure_name(context.segment)
        if name is None or _procedure_words(name):
            return None
        return LintResult(anchor=name, description=(
            "2.1: разделите слова в имени процедуры подчёркиваниями, например order_log_get. "
            "Заглавные буквы допустимы только в старом префиксе"))


class Rule_NM09(BaseRule):
    """2.1: в имени процедуры не распознано действие после сущности."""

    groups = ("all", "dbsp")
    config_keywords = ["procedure_actions"]
    crawl_behaviour = SegmentSeekerCrawler({"create_procedure_statement", "call_statement"})

    def _eval(self, context: RuleContext):
        name = _procedure_name(context.segment)
        if name is None:
            return None
        words = _procedure_words(name)
        if not words:
            return None  # Сначала следует исправить структуру имени по NM08.
        actions = {a.lower() for a in csv(self.procedure_actions)}
        if actions and actions.isdisjoint(words[1:]):
            return LintResult(anchor=name, description=(
                "2.1: после сущности не распознано действие. Для чтения можно добавить _get, "
                "например order_log_get. Проверьте назначение процедуры"))
        return None


class Rule_NM01(BaseRule):
    """2.4: параметры OUT начинаются с out_, остальные параметры — с arg_.

    **Anti-pattern**

    .. code-block:: sql

        CREATE PROCEDURE p_get(IN userId INT)

    **Best practice**

    .. code-block:: sql

        CREATE PROCEDURE p_get(IN arg_user_id INT)
    """

    groups = ("all", "dbsp")
    config_keywords = ["param_prefix", "out_param_prefix"]
    crawl_behaviour = SegmentSeekerCrawler({"parameter"})

    def _eval(self, context: RuleContext):
        # `parameter` is also used for table options (ENGINE, COMMENT = ...)
        if not any(p.is_type("procedure_parameter_list", "function_parameter_list") for p in context.parent_stack):
            return None
        siblings = code_children(context.parent_stack[-1])
        index = next(i for i, segment in enumerate(siblings) if segment is context.segment)
        previous = siblings[index - 1] if index else None
        is_out = previous is not None and previous.is_type("parameter_direction") and previous.raw_upper == "OUT"
        prefix = self.out_param_prefix if is_out else self.param_prefix
        name = unquote(context.segment.raw)
        if not name.lower().startswith(prefix.lower()):
            return LintResult(
                anchor=context.segment,
                description=f"2.4: параметр{' OUT' if is_out else ''} `{name}` должен начинаться с {prefix}",
            )
        return None


class Rule_NM02(BaseRule):
    """2.4: локальные переменные начинаются с var_, переменные типа JSON - с js_, курсоры с cur_."""

    groups = ("all", "dbsp")
    config_keywords = ["var_prefix", "cursor_prefix", "json_prefix"]
    crawl_behaviour = SegmentSeekerCrawler({"declare_statement"})

    def _eval(self, context: RuleContext):
        seg = context.segment
        kind = declared_kind(seg)
        if kind in ("handler", "condition"):
            return None
        prefix = {"cur": self.cursor_prefix, "json": self.json_prefix}.get(kind, self.var_prefix)
        what = {"cur": "курсор `{}` должен",
                "json": "переменная `{}` типа JSON должна"}.get(kind, "переменная `{}` должна")
        results = []
        for v in seg.segments:
            if v.is_type("variable", *IDENT_TYPES):
                name = unquote(v.raw)
                if not name.lower().startswith(prefix.lower()):
                    results.append(LintResult(anchor=v,
                                              description=f"2.4: {what.format(name)} начинаться с {prefix}"))
        return results or None


class Rule_NM03(BaseRule):
    """3.10: имена CTE начинаются с cte_."""

    groups = ("all", "dbsp")
    config_keywords = ["cte_prefix"]
    crawl_behaviour = SegmentSeekerCrawler({"common_table_expression"})

    def _eval(self, context: RuleContext):
        ident = first_child(context.segment, *IDENT_TYPES)
        if ident is None:
            return None
        name = unquote(ident.raw)
        if not name.lower().startswith(self.cte_prefix.lower()):
            return LintResult(anchor=ident, description=f"3.10: имя CTE `{name}` должно начинаться с {self.cte_prefix}")
        return None


class Rule_NM04(BaseRule):
    """2.3: имя индекса IDX_<таблица>_<колонки>, уникального - UK_<таблица>_<колонки>.

    Проверяется CREATE INDEX, ALTER TABLE ... ADD INDEX/KEY и KEY/INDEX/UNIQUE в CREATE TABLE.
    Префикс сравнивается без учета регистра. PRIMARY KEY, FOREIGN KEY и временные таблицы не проверяются.
    """

    groups = ("all", "dbsp")
    config_keywords = ["index_prefix", "unique_index_prefix", "index_name_check"]
    crawl_behaviour = RootOnlyCrawler()

    def _expected(self, unique: bool, table: str, cols: list[str]) -> str:
        prefix = self.unique_index_prefix if unique else self.index_prefix
        return "_".join([prefix.rstrip("_"), table] + cols)

    def _check(self, anchor, name_seg, unique: bool, table: str, cols: list[str]):
        prefix = self.unique_index_prefix if unique else self.index_prefix
        expected = self._expected(unique, table, cols) if cols else f"{prefix}{table}_..."
        if name_seg is None:
            return LintResult(anchor=anchor, description=f"2.3: у индекса не задано имя, ожидается {expected}")
        name = ident_name(name_seg) or ""
        mode = str(self.index_name_check).lower()
        ok = name.lower().startswith(prefix.lower())
        if ok and mode in ("table", "full"):
            ok = name.lower().startswith(f"{prefix}{table}".lower())
        if ok and mode == "full" and cols:
            ok = name.lower() == expected.lower()
        if ok:
            return None
        return LintResult(anchor=name_seg,
                          description=f"2.3: имя индекса `{name}` не по шаблону "
                                      f"{prefix}<таблица>_<колонки>: ожидается {expected}")

    @staticmethod
    def _cols(seg) -> list[str]:
        br = first_child(seg, "bracketed")
        if br is None:
            return []
        return [ident_name(c) or "" for c in br.segments if c.is_type("column_reference")]

    def _eval(self, context: RuleContext):
        root = context.segment
        results = []
        for ci in root.recursive_crawl("create_index_statement"):
            table = ident_name(first_child(ci, "table_reference")) or "?"
            unique = "UNIQUE" in keywords(ci)
            r = self._check(ci, first_child(ci, "index_reference"), unique, table, self._cols(ci))
            if r:
                results.append(r)
        for st in root.recursive_crawl("create_table_statement", "alter_table_statement"):
            if is_temporary(st):
                continue
            table = ident_name(first_child(st, "table_reference")) or "?"
            constraints = [s for s in st.segments if s.is_type("table_constraint")]
            br = first_child(st, "bracketed")
            if br is not None:
                constraints += [s for s in br.segments if s.is_type("table_constraint")]
            for tc in constraints:
                kws = set(keywords(tc))
                if kws & {"PRIMARY", "FOREIGN", "CHECK"} or not kws & {"KEY", "INDEX", "UNIQUE"}:
                    continue
                name_seg = first_child(tc, "index_reference")
                if name_seg is None and "CONSTRAINT" in kws:
                    name_seg = first_child(tc, "object_reference")
                r = self._check(tc, name_seg, "UNIQUE" in kws, table, self._cols(tc))
                if r:
                    results.append(r)
        return results or None


_CYR = re.compile(r"[А-Яа-яЁё]")
_LAT = re.compile(r"[A-Za-z]")


class Rule_NM06(BaseRule):
    """0: в имени кириллица вместе с латиницей (`js_doс` с русской «с») - почти всегда опечатка.

    MySQL считает такое имя отдельным: `js_doc` и `js_doс` - две разные переменные.
    Сообщается одно нарушение на имя, в месте первого упоминания.
    """

    groups = ("all", "dbsp")
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        results, seen = [], set()
        for raw in context.segment.raw_segments:
            if not raw.is_type("variable", "parameter", *IDENT_TYPES):
                continue
            name = unquote(raw.raw)
            if not _CYR.search(name) or name in seen:
                continue
            seen.add(name)
            cyr = "".join(sorted(set(_CYR.findall(name))))
            if _LAT.search(name):
                desc = (f"0: в имени `{name}` русские буквы ({cyr}) среди латинских - похоже на опечатку, "
                        f"MySQL считает его другим именем")
            else:
                desc = f"0: имя `{name}` написано кириллицей, имена пишутся латиницей"
            results.append(LintResult(anchor=raw, description=desc))
        return results or None


def _name_targets(root) -> list[tuple[str, object]]:
    """Names we define: tables, columns, aliases, variables, cursors, parameters, CTE (what, ident)."""
    out: list[tuple[str, object]] = []
    for st in root.recursive_crawl("create_table_statement", "alter_table_statement"):
        if st.is_type("create_table_statement"):
            t = first_child(st, "table_reference")
            if t is not None:
                idents = [s for s in t.segments if s.is_type(*IDENT_TYPES)]
                if idents:
                    out.append(("таблицы", idents[-1]))
        for col in column_definitions(st):
            ident = first_child(col, *IDENT_TYPES)
            if ident is not None:
                out.append(("колонки", ident))
    for al in root.recursive_crawl("alias_expression"):
        idents = [s for s in al.segments if s.is_type(*IDENT_TYPES)]
        if idents:
            out.append(("алиаса", idents[-1]))
    for d in root.recursive_crawl("declare_statement"):
        kws = keywords(d)
        if "HANDLER" in kws or "CONDITION" in kws:
            continue
        what = "курсора" if "CURSOR" in kws else "переменной"
        out += [(what, s) for s in d.segments if s.is_type("variable", *IDENT_TYPES)]
    for pl in root.recursive_crawl("procedure_parameter_list", "function_parameter_list"):
        out += [("параметра", p) for p in pl.recursive_crawl("parameter")]
    for cte in root.recursive_crawl("common_table_expression"):
        ident = first_child(cte, *IDENT_TYPES)
        if ident is not None:
            out.append(("CTE", ident))
    seen, uniq = set(), []
    for what, ident in out:
        key = ident.pos_marker.source_slice.start if ident.pos_marker else id(ident)
        if key not in seen:
            seen.add(key)
            uniq.append((what, ident))
    return uniq


class Rule_NM05(BaseRule):
    """2.2: зарезервированные слова MySQL нельзя использовать в именах.

    Проверяются таблицы, колонки, алиасы, переменные, курсоры, параметры и CTE.
    Слова, зарезервированные лишь в части версий, проверяет NM07.
    """

    groups = ("all", "dbsp")
    config_keywords = ["extra_words"]
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        extra = {w.upper() for w in csv(self.extra_words)}
        results = []
        for what, ident in _name_targets(context.segment):
            name = unquote(ident.raw)
            info = reserved_info(name)
            if info is not None and not info[1]:
                results.append(LintResult(anchor=ident, description=(
                    f"2.2: имя {what} `{name}` - зарезервированное слово MySQL")))
            elif name.upper() in extra:
                results.append(LintResult(anchor=ident, description=(
                    f"2.2: имя {what} `{name}` запрещено настройкой extra_words")))
        return results or None


class Rule_NM07(BaseRule):
    """2.2: слово было зарезервировано в части версий MySQL (на таких серверах код не скомпилируется)."""

    groups = ("all", "dbsp")
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        results = []
        for what, ident in _name_targets(context.segment):
            name = unquote(ident.raw)
            info = reserved_info(name)
            if info is not None and info[1]:
                results.append(LintResult(anchor=ident, description=f"2.2: имя {what} `{name}` - {info[0]}"))
        return results or None
