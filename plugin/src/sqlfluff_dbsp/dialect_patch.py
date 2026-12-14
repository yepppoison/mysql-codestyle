"""Workarounds for the SQLFluff 4.5.0 mysql grammar.

1. `SAVEPOINT sp`, `ROLLBACK [WORK] TO [SAVEPOINT] sp`, `RELEASE SAVEPOINT sp` are
   not in the grammar: one such statement makes the whole procedure unparsable.
2. SELECT modifiers are accepted only in one fixed order (`DISTINCT STRAIGHT_JOIN`),
   MySQL accepts any order (`SELECT STRAIGHT_JOIN DISTINCT ...` is valid and common).
3. INSERT / REPLACE: the codestyle (example 3.3) indents the row source
   one level under the statement. SQLFluff has no indent point there. We add a
   conditional indent controlled by `indented_insert_source` in
   `[sqlfluff:indentation]` (default False = SQLFluff behaviour).
4. DECLARE ... HANDLER: optional indent of the BEGIN ... END block
   (`indented_handler_block`), codestyle examples 3.2 and 3.3.
5. `SELECT EXISTS (SELECT ...)`: in a select list EXISTS is parsed as a function
   call, so LT06 demands `EXISTS(` without a space. EXISTS is a keyword in MySQL
   and the codestyle (3.9, 1.7) writes `EXISTS (`. We exclude EXISTS from function
   names; the expression grammar then takes the `EXISTS <bracketed>` path, as it
   already does in WHERE.
6. IF / ELSEIF / CASE: keep THEN at the end of the condition when a
   short statement follows on the same line (see FM05).
7. JSON_TABLE in FROM has its own layout and alias style (3.2).
8. Multiline SET assignments use a single level of indentation (3.9, FM11).

Segment classes are replaced as attributes of the `sqlfluff.dialects.dialect_mysql`
module: `load_raw_dialect()` re-reads module attributes every time a dialect is
selected. Grammars (not classes) are replaced on the dialect object itself.
Pinned to SQLFluff 4.5.0.
"""
from sqlfluff.core.parser import (
    AnyNumberOf, AnySetOf, BaseSegment, Conditional, Dedent, ImplicitIndent, Indent, OneOf, Ref, Sequence,
)
from sqlfluff.dialects import dialect_mysql

_PATCHED_FLAG = "_dbsp_patched"
_PATCHED_GRAMMARS: set[str] = set()


def _patch_transaction() -> None:
    base = dialect_mysql.TransactionStatementSegment
    if getattr(base, _PATCHED_FLAG, False):
        return

    class TransactionStatementSegment(base):  # type: ignore[valid-type, misc]
        """Transaction control including SAVEPOINT (patched by sqlfluff-dbsp)."""

        type = "transaction_statement"
        match_grammar = OneOf(
            base.match_grammar,
            Sequence("SAVEPOINT", Ref("ObjectReferenceSegment")),
            Sequence(
                "ROLLBACK",
                Ref.keyword("WORK", optional=True),
                "TO",
                Ref.keyword("SAVEPOINT", optional=True),
                Ref("ObjectReferenceSegment"),
            ),
            Sequence("RELEASE", "SAVEPOINT", Ref("ObjectReferenceSegment")),
        )

    setattr(TransactionStatementSegment, _PATCHED_FLAG, True)
    dialect_mysql.TransactionStatementSegment = TransactionStatementSegment


def _patch_select_modifiers() -> None:
    base = dialect_mysql.SelectClauseModifierSegment
    if getattr(base, _PATCHED_FLAG, False):
        return

    class SelectClauseModifierSegment(base):  # type: ignore[valid-type, misc]
        """SELECT modifiers in any order, each at most once (patched by sqlfluff-dbsp)."""

        type = "select_clause_modifier"
        match_grammar = AnySetOf(
            OneOf("DISTINCT", "ALL", "DISTINCTROW"),
            "HIGH_PRIORITY",
            "STRAIGHT_JOIN",
            "SQL_SMALL_RESULT",
            "SQL_BIG_RESULT",
            "SQL_BUFFER_RESULT",
            "SQL_CACHE",
            "SQL_NO_CACHE",
            "SQL_CALC_FOUND_ROWS",
            min_times=1,
        )

    setattr(SelectClauseModifierSegment, _PATCHED_FLAG, True)
    dialect_mysql.SelectClauseModifierSegment = SelectClauseModifierSegment


def _patch_insert_indent() -> None:
    """3.3. Отступ у источника строк после списка столбцов, до ON DUPLICATE KEY."""
    insert = dialect_mysql.InsertStatementSegment
    replace = dialect_mysql.ReplaceSegment
    if getattr(insert, _PATCHED_FLAG, False):
        return

    def indented(source):
        return Sequence(
            Conditional(Indent, indented_insert_source=True),
            source,
            Conditional(Dedent, indented_insert_source=True),
        )

    *insert_head, clauses = insert.match_grammar._elements
    source, alias, upsert = clauses._elements

    class InsertStatementSegment(insert):  # type: ignore[valid-type, misc]
        type = "insert_statement"
        match_grammar = Sequence(*insert_head, indented(Sequence(source, alias)), upsert)

    # У REPLACE список столбцов входит в ветки VALUES и SELECT, но отсутствует у SET.
    *replace_head, alternatives = replace.match_grammar._elements
    values, assignments, query = alternatives._elements

    def with_columns(branch):
        columns, rows = branch._elements
        return Sequence(columns, indented(rows))

    class ReplaceSegment(replace):  # type: ignore[valid-type, misc]
        type = "replace_statement"
        match_grammar = Sequence(
            *replace_head, OneOf(with_columns(values), indented(assignments), with_columns(query)),
        )

    setattr(InsertStatementSegment, _PATCHED_FLAG, True)
    dialect_mysql.InsertStatementSegment = InsertStatementSegment
    dialect_mysql.ReplaceSegment = ReplaceSegment


def _patch_set_assignment_indent() -> None:
    """3.9. Отступ у присваиваний после SET. У UPDATE и INSERT отдельная грамматика."""
    base = dialect_mysql.SetAssignmentStatementSegment
    if getattr(base, _PATCHED_FLAG, False):
        return
    keyword, assignments = base.match_grammar._elements

    class SetAssignmentStatementSegment(base):  # type: ignore[valid-type, misc]
        type = "set_statement"
        # Если переносы есть только в аргументах функции, LT02 сохранит её отступ.
        match_grammar = Sequence(keyword, Indent, assignments, Dedent)

    setattr(SetAssignmentStatementSegment, _PATCHED_FLAG, True)
    dialect_mysql.SetAssignmentStatementSegment = SetAssignmentStatementSegment


def _patch_then_layout() -> None:
    """LT02 не должен отделять THEN от многострочного условия перед коротким оператором."""
    if_base = dialect_mysql.IfExpressionStatement
    when_base = dialect_mysql.CaseStatementWhenClauseSegment
    if getattr(if_base, _PATCHED_FLAG, False):
        return

    def branch(keyword):
        # В исходной грамматике Dedent стоит перед THEN, и LT02 разрывает строку.
        return Sequence(
            keyword, ImplicitIndent, Ref("ExpressionSegment"), "THEN", Dedent,
            Indent, Ref("StatementListSegment"), Dedent,
        )

    class IfExpressionStatement(if_base):  # type: ignore[valid-type, misc]
        """IF и ELSEIF с THEN на строке условия."""

        type = "if_then_statement"
        match_grammar = Sequence(
            branch("IF"),
            AnyNumberOf(branch("ELSEIF")),
            *if_base.match_grammar._elements[-3:],  # [ELSE ...] END IF
        )

    class CaseStatementWhenClauseSegment(when_base):  # type: ignore[valid-type, misc]
        """Ветка оператора CASE со списком операторов после THEN."""

        type = "when_clause"
        match_grammar = branch("WHEN")

    class WhenClauseSegment(dialect_mysql.ansi.WhenClauseSegment):
        """Ветка выражения CASE с одним выражением после THEN."""

        type = "when_clause"
        match_grammar = Sequence(
            "WHEN", ImplicitIndent, Ref("ExpressionSegment"),
            Conditional(Dedent, indented_then=True),
            Conditional(Indent, indented_then=True),
            "THEN",
            Conditional(Dedent, indented_then=False),
            Conditional(ImplicitIndent, indented_then_contents=True),
            Ref("ExpressionSegment"),
            Conditional(Dedent, indented_then_contents=True),
            Conditional(Dedent, indented_then=True),
        )

    setattr(IfExpressionStatement, _PATCHED_FLAG, True)
    dialect_mysql.IfExpressionStatement = IfExpressionStatement
    dialect_mysql.CaseStatementWhenClauseSegment = CaseStatementWhenClauseSegment
    dialect_mysql.WhenClauseSegment = WhenClauseSegment


def _patch_handler_block_indent() -> None:
    """DECLARE ... HANDLER FOR ...\\n\\tBEGIN ... END: BEGIN one level under DECLARE (codestyle 3.2, 3.3)."""
    base = dialect_mysql.DeclareStatement
    if getattr(base, _PATCHED_FLAG, False):
        return
    variants = list(base.match_grammar._elements)
    idx = next(i for i, v in enumerate(variants)
               if isinstance(v, Sequence)
               and any(getattr(e, "_ref", None) == "HandlerKeywordSegment" for e in v._elements))
    handler = variants[idx]
    body = OneOf(
        Sequence(
            Conditional(Indent, indented_handler_block=True),
            Ref("CompoundStatementSegment"),
            Conditional(Dedent, indented_handler_block=True),
        ),
        Sequence(Indent, Ref("StatementSegment"), Dedent),
    )
    variants[idx] = Sequence(*list(handler._elements)[:-1], body)

    class DeclareStatement(base):  # type: ignore[valid-type, misc]
        """DECLARE with an optional indent of the handler BEGIN block (patched by sqlfluff-dbsp)."""

        type = "declare_statement"
        match_grammar = OneOf(*variants)

    setattr(DeclareStatement, _PATCHED_FLAG, True)
    dialect_mysql.DeclareStatement = DeclareStatement


def _patch_exists_not_a_function() -> None:
    """`EXISTS (...)` in a select list is a keyword + bracketed subquery, not a function call."""
    if "FunctionNameExclusionGrammar" in _PATCHED_GRAMMARS:
        return
    dialect = dialect_mysql.mysql_dialect
    dialect.replace(
        FunctionNameExclusionGrammar=dialect.get_grammar("FunctionNameExclusionGrammar").copy(
            insert=[Ref.keyword("EXISTS")],
        ),
    )
    _PATCHED_GRAMMARS.add("FunctionNameExclusionGrammar")


def _patch_get_diagnostics() -> None:
    """`GET [CURRENT | STACKED] DIAGNOSTICS {statement items | CONDITION n condition items}`.

    SQLFluff 4.5.0 wants `CURRENT STACKED` together (so `GET CURRENT DIAGNOSTICS` fails)
    and always requires CONDITION (so `GET DIAGNOSTICS @n = NUMBER` fails).
    """
    base = dialect_mysql.GetDiagnosticsSegment
    if getattr(base, _PATCHED_FLAG, False):
        return
    # GET, (CURRENT STACKED), DIAGNOSTICS, statement items, CONDITION, number, condition items
    el = list(base.match_grammar._elements)
    statement_items = el[3].copy()
    statement_items.optional = False

    class GetDiagnosticsSegment(base):  # type: ignore[valid-type, misc]
        """GET DIAGNOSTICS (patched by sqlfluff-dbsp)."""

        type = "get_diagnostics_segment"
        match_grammar = Sequence(
            "GET",
            OneOf("CURRENT", "STACKED", optional=True),
            "DIAGNOSTICS",
            # Indent the assignments one level below CONDITION n, including in handlers.
            OneOf(Sequence(*el[4:6], Indent, el[6], Dedent), statement_items),
        )

    setattr(GetDiagnosticsSegment, _PATCHED_FLAG, True)
    dialect_mysql.GetDiagnosticsSegment = GetDiagnosticsSegment


_UNI = "\u0080-￿"  # MySQL: unquoted identifiers may contain U+0080 .. U+FFFF


def _patch_unicode_identifiers() -> None:
    """Non-ASCII letters in unquoted names (`js_doс` with a Cyrillic `с`).

    MySQL accepts them, SQLFluff lexes only [0-9a-zA-Z_$] and reports LXR on the rest,
    which makes the whole procedure unparsable. NM06 then reports the mixed alphabet.
    """
    if "unicode_identifiers" in _PATCHED_GRAMMARS:
        return
    from sqlfluff.core.parser import CodeSegment, RegexLexer, RegexParser, SegmentGenerator, WordSegment
    from sqlfluff.core.parser.segments import IdentifierSegment

    dialect = dialect_mysql.mysql_dialect
    dialect.patch_lexer_matchers([RegexLexer("word", rf"[0-9a-zA-Z_${_UNI}]+", WordSegment)])
    dialect.replace(
        NakedIdentifierSegment=SegmentGenerator(
            lambda d: RegexParser(
                rf"([A-Z0-9_${_UNI}]*[A-Z${_UNI}][A-Z0-9_${_UNI}]*)|_",
                IdentifierSegment,
                type="naked_identifier",
                anti_template=r"^(" + r"|".join(sorted(d.sets("reserved_keywords"))) + r")$",
            )
        ),
        ParameterNameSegment=RegexParser(rf"`?[A-Za-z0-9_${_UNI}]*`?", CodeSegment, type="parameter"),
        LocalVariableNameSegment=RegexParser(rf"`?[a-zA-Z0-9_${_UNI}]*`?", CodeSegment, type="variable"),
    )
    _PATCHED_GRAMMARS.add("unicode_identifiers")


def apply() -> None:
    """Apply all grammar patches (idempotent)."""
    _patch_json_table()
    _patch_transaction()
    _patch_select_modifiers()
    _patch_insert_indent()
    _patch_set_assignment_indent()
    _patch_then_layout()
    _patch_handler_block_indent()
    _patch_exists_not_a_function()
    _patch_unicode_identifiers()
    _patch_get_diagnostics()
    _patch_straight_join()
    _patch_column_datetime_type()
    _patch_decimal_arguments()
    _patch_block_comment()


def _patch_block_comment() -> None:
    """1.1. Пустые строки внутри /* ... */ принадлежат комментарию."""
    from copy import copy
    from sqlfluff.core.parser import NewlineSegment, RegexLexer

    if "block_comment" in _PATCHED_GRAMMARS:
        return
    dialect = dialect_mysql.mysql_dialect
    comment = copy(next(m for m in dialect.get_lexer_matchers() if m.name == "block_comment"))
    # Единый токен для группы переносов защищает её от LT15 и LT01.
    # Строки с текстом остаются раздельными для проверки длины по LT05.
    comment.subdivider = RegexLexer("newline", r"\r?\n(?:[^\S\r\n]*\r?\n)*", NewlineSegment)
    dialect.patch_lexer_matchers([comment])
    _PATCHED_GRAMMARS.add("block_comment")


def _patch_decimal_arguments() -> None:
    """1.1. LT01 убирает пробел после запятой только в типе DECIMAL(p,s)."""
    from sqlfluff.core.parser import Bracketed, CodeSegment, StringParser, SymbolSegment

    base = dialect_mysql.DatatypeSegment
    if getattr(base, _PATCHED_FLAG, False):
        return

    class DecimalArgumentsSegment(BaseSegment):
        type = "bracketed_arguments"
        match_grammar = Bracketed(
            Ref("NumericLiteralSegment"),
            StringParser(",", SymbolSegment, type="decimal_comma"),
            Ref("NumericLiteralSegment"),
        )

    # Сохраняем штатные модификаторы типа и разбор DECIMAL без масштаба.
    modifiers = base.match_grammar._elements[3]._elements[-1]
    decimal = Sequence(
        StringParser("DECIMAL", CodeSegment, type="data_type_identifier"),
        Ref("DecimalArgumentsSegment"),
        modifiers,
    )

    class DatatypeSegment(base):  # type: ignore[valid-type, misc]
        type = "data_type"
        match_grammar = base.match_grammar.copy(insert=[decimal], at=0)

    setattr(DatatypeSegment, _PATCHED_FLAG, True)
    dialect_mysql.DecimalArgumentsSegment = DecimalArgumentsSegment
    dialect_mysql.DatatypeSegment = DatatypeSegment


def _patch_column_datetime_type() -> None:
    """`dt datetime` in CREATE TABLE: the type is a bare keyword, not a data_type.

    SQLFluff 4.5.0 parses DATETIME / TIMESTAMP in a column definition with special
    logic (DEFAULT / ON UPDATE) and leaves the type as a plain keyword, so CP01
    ("keywords") reports it instead of CP05 ("data types", codestyle 3.2). We wrap the
    keyword into a `data_type` segment; the rest of the grammar is unchanged.
    """
    base = dialect_mysql.ColumnDefinitionSegment
    if getattr(base, _PATCHED_FLAG, False):
        return

    class DbspDatetimeColumnTypeSegment(BaseSegment):
        """DATETIME / TIMESTAMP as the type of a column (patched by sqlfluff-dbsp)."""

        type = "data_type"
        match_grammar = OneOf("DATETIME", "TIMESTAMP")

    name, col_type, *rest = base.match_grammar._elements
    plain, special = col_type._elements
    special = Sequence(Ref("DbspDatetimeColumnTypeSegment"), *list(special._elements)[1:])

    class ColumnDefinitionSegment(base):  # type: ignore[valid-type, misc]
        """Column definition with DATETIME / TIMESTAMP as data_type (patched by sqlfluff-dbsp)."""

        type = "column_definition"
        match_grammar = Sequence(name, OneOf(plain, special), *rest)

    setattr(ColumnDefinitionSegment, _PATCHED_FLAG, True)
    dialect_mysql.DbspDatetimeColumnTypeSegment = DbspDatetimeColumnTypeSegment
    dialect_mysql.ColumnDefinitionSegment = ColumnDefinitionSegment


def _patch_straight_join() -> None:
    """`t1 STRAIGHT_JOIN t2 ON ...` is a MySQL join (not only a SELECT modifier)."""
    if "JoinKeywordsGrammar" in _PATCHED_GRAMMARS:
        return
    dialect_mysql.mysql_dialect.replace(JoinKeywordsGrammar=OneOf("JOIN", "STRAIGHT_JOIN"))
    _PATCHED_GRAMMARS.add("JoinKeywordsGrammar")


def _patch_json_table() -> None:
    """3.2. JSON_TABLE в FROM имеет пробел перед скобкой и отступ у COLUMNS.

    Выделяем табличное выражение отдельно от обычных функций. LT01 и LT06
    сохраняют свои настройки для всех остальных вызовов, включая COUNT.
    """
    if "json_table" in _PATCHED_GRAMMARS:
        return
    dialect = dialect_mysql.mysql_dialect
    base = dialect.get_segment("TableExpressionSegment")
    arguments = dialect_mysql.JsonTableFunctionContentsSegment.match_grammar._elements

    class JsonTableExpressionSegment(BaseSegment):
        type = "json_table_expression"
        match_grammar = Sequence(
            "JSON_TABLE", Ref("StartBracketSegment"), ImplicitIndent,
            *arguments, Dedent, Ref("EndBracketSegment"),
        )

    class TableExpressionSegment(base):
        type = "table_expression"
        match_grammar = base.match_grammar.copy(insert=[Ref("JsonTableExpressionSegment")], at=0)

    dialect.add(JsonTableExpressionSegment=JsonTableExpressionSegment)
    dialect.replace(TableExpressionSegment=TableExpressionSegment)
    _PATCHED_GRAMMARS.add("json_table")


def patch_json_table_alias() -> None:
    """3.2. У JSON_TABLE требуется AS. Другие таблицы сохраняют политику AL01."""
    from copy import copy
    from sqlfluff.rules.aliasing.AL01 import Rule_AL01

    original = Rule_AL01._eval
    if getattr(original, _PATCHED_FLAG, False):
        return

    def evaluate(rule, context):
        if rule.code == "AL01" and context.dialect.name == "mysql":
            table = context.parent_stack[-1].get_child("table_expression")
            if table and table.get_child("json_table_expression"):
                rule = copy(rule)
                rule.aliasing = "explicit"
                result = original(rule, context)
                if result:
                    result.description = "1.2: укажите алиас JSON_TABLE через AS"
                return result
        return original(rule, context)

    setattr(evaluate, _PATCHED_FLAG, True)
    Rule_AL01._eval = evaluate


def patch_into_alias() -> None:
    """1.2, 3.9. AL03 не требует имён выражений, присваиваемых переменным."""
    from sqlfluff.rules.aliasing.AL03 import Rule_AL03
    from sqlfluff_dbsp.segments import into_variables

    original = Rule_AL03._eval
    if getattr(original, _PATCHED_FLAG, False):
        return

    def evaluate(rule, context):
        if context.dialect.name == "mysql" and len(context.parent_stack) >= 2:
            # Только собственный SELECT этого выражения. У подзапроса свой список полей.
            select = context.parent_stack[-2]
            if select.is_type("select_statement"):
                into = select.get_child("into_clause")
                if into and into_variables(into):
                    return None
        return original(rule, context)

    setattr(evaluate, _PATCHED_FLAG, True)
    Rule_AL03._eval = evaluate
