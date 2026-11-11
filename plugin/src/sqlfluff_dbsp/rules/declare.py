"""3.2, 3.9: секция DECLARE - порядок объявлений, запросы в DECLARE DEFAULT / SET / IF."""
from __future__ import annotations

from sqlfluff.core.rules import BaseRule, LintResult, RuleContext
from sqlfluff.core.rules.crawlers import RootOnlyCrawler, SegmentSeekerCrawler

from sqlfluff_dbsp.segments import IDENT_TYPES, code_children, iter_units, keywords, unquote


class Rule_DC05(BaseRule):
    """0: объявленная переменная или курсор нигде не используется - лишний DECLARE.

    Ищется любое упоминание имени в той же процедуре, кроме самого DECLARE. Упоминание `t.name`
    тоже считается использованием (лучше промолчать, чем ошибиться). На фрагменте не проверяется.
    """

    groups = ("all", "dbsp")
    crawl_behaviour = RootOnlyCrawler()

    def _eval(self, context: RuleContext):
        results = []
        for unit in iter_units(context.segment):
            decls: dict[str, tuple[str, object, str]] = {}
            decl_ids: set[int] = set()
            for d in unit.crawl("declare_statement"):
                kws = keywords(d)
                if "HANDLER" in kws or "CONDITION" in kws:
                    continue
                kind = "курсор" if "CURSOR" in kws else "переменная"
                for s in d.segments:
                    if s.is_type("variable", *IDENT_TYPES):
                        decls.setdefault(unquote(s.raw).lower(), (unquote(s.raw), s, kind))
                        decl_ids.add(id(s))
            if not decls:
                continue
            used = {unquote(r.raw).lower() for r in unit.segment.raw_segments
                    if id(r) not in decl_ids and r.is_type("variable", "parameter", *IDENT_TYPES)}
            for low, (name, anchor, kind) in decls.items():
                if low not in used:
                    word = "объявлен, но не используется" if kind == "курсор" else "объявлена, но не используется"
                    results.append(LintResult(anchor=anchor, description=f"0: {kind} `{name}` {word}"))
        return results or None


class Rule_DC02(BaseRule):
    """3.2 и 3.9: запрос внутри DECLARE DEFAULT, SET и условия IF. Используйте SELECT ... INTO."""

    groups = ("all", "dbsp")
    crawl_behaviour = SegmentSeekerCrawler({"declare_statement", "set_statement", "if_then_statement"})

    def _eval(self, context: RuleContext):
        seg = context.segment
        point = "3.9"
        if seg.is_type("if_then_statement"):
            # only the condition: everything before the first THEN
            scope = []
            for s in seg.segments:
                if s.is_type("keyword") and s.raw.upper() == "THEN":
                    break
                scope.append(s)
        elif seg.is_type("declare_statement"):
            if {"HANDLER", "CURSOR"} & set(keywords(seg)):
                return None
            scope = list(seg.segments)
            point = "3.2"
        else:
            scope = list(seg.segments)
        for s in scope:
            for sub in s.recursive_crawl("select_statement"):
                return LintResult(
                    anchor=sub,
                    description=f"{point}: запрос внутри DECLARE/SET/IF, используйте SELECT ... INTO",
                )
        return None


class Rule_DC01(BaseRule):
    """3.2: порядок DECLARE: переменные -> курсоры -> CONTINUE HANDLER -> EXIT HANDLER."""

    groups = ("all", "dbsp")
    crawl_behaviour = RootOnlyCrawler()

    KINDS = ["переменные", "курсоры", "CONTINUE HANDLER", "EXIT HANDLER"]

    @staticmethod
    def _rank(decl) -> int:
        kws = keywords(decl)
        if "HANDLER" in kws:
            return 2 if "CONTINUE" in kws else 3
        if "CURSOR" in kws:
            return 1
        return 0  # variables and CONDITION

    def _eval(self, context: RuleContext):
        root = context.segment
        containers = [root] + list(root.recursive_crawl("statement_list"))
        results = []
        for cont in containers:
            max_rank = -1
            for st in cont.segments:
                if not st.is_type("statement"):
                    continue
                code = code_children(st)
                if not code or not code[0].is_type("declare_statement"):
                    continue
                decl = code[0]
                rank = self._rank(decl)
                if rank < max_rank:
                    results.append(LintResult(
                        anchor=decl,
                        description=f"3.2: порядок DECLARE: {self.KINDS[rank]} объявляются до "
                                    f"{self.KINDS[max_rank]} (переменные -> курсоры -> CONTINUE -> EXIT)"))
                max_rank = max(max_rank, rank)
        return results or None
