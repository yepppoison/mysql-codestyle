"""Workarounds for the SQLFluff 4.5.0 mysql grammar.

1. `SAVEPOINT sp`, `ROLLBACK [WORK] TO [SAVEPOINT] sp`, `RELEASE SAVEPOINT sp` are
   not in the grammar: one such statement makes the whole procedure unparsable.
2. SELECT modifiers are accepted only in one fixed order (`DISTINCT STRAIGHT_JOIN`),
   MySQL accepts any order (`SELECT STRAIGHT_JOIN DISTINCT ...` is valid and common).
3. INSERT ... SELECT / VALUES: the codestyle (example 3.3) indents the row source
   one level under INSERT. SQLFluff has no indent point there. We add a
   conditional indent controlled by `indented_insert_source` in
   `[sqlfluff:indentation]` (default False = SQLFluff behaviour).
4. DECLARE ... HANDLER: optional indent of the BEGIN ... END block
   (`indented_handler_block`), codestyle examples 3.2 and 3.3.
5. `SELECT EXISTS (SELECT ...)`: in a select list EXISTS is parsed as a function
   call, so LT06 demands `EXISTS(` without a space. EXISTS is a keyword in MySQL
   and the codestyle (3.9, 1.7) writes `EXISTS (`. We exclude EXISTS from function
   names; the expression grammar then takes the `EXISTS <bracketed>` path, as it
   already does in WHERE.

Segment classes are replaced as attributes of the `sqlfluff.dialects.dialect_mysql`
module: `load_raw_dialect()` re-reads module attributes every time a dialect is
selected. Grammars (not classes) are replaced on the dialect object itself.
Pinned to SQLFluff 4.5.0.
"""
from sqlfluff.core.parser import AnySetOf, BaseSegment, Conditional, Dedent, Indent, OneOf, Ref, Sequence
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
    base = dialect_mysql.InsertStatementSegment
    if getattr(base, _PATCHED_FLAG, False):
        return
    elements = list(base.match_grammar._elements)
    # last element is AnySetOf(VALUES | SET | SELECT | TABLE, row alias, ON DUPLICATE KEY ...)
    source = elements.pop()

    class InsertStatementSegment(base):  # type: ignore[valid-type, misc]
        """INSERT with an optional indent before the row source (patched by sqlfluff-dbsp)."""

        type = "insert_statement"
        match_grammar = Sequence(
            *elements,
            Conditional(Indent, indented_insert_source=True),
            source,
            Conditional(Dedent, indented_insert_source=True),
        )

    setattr(InsertStatementSegment, _PATCHED_FLAG, True)
    dialect_mysql.InsertStatementSegment = InsertStatementSegment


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
            OneOf(Sequence(*el[4:]), statement_items),
        )

    setattr(GetDiagnosticsSegment, _PATCHED_FLAG, True)
    dialect_mysql.GetDiagnosticsSegment = GetDiagnosticsSegment


_UNI = "\u0080-￿"  # MySQL: unquoted identifiers may contain U+0080 .. U+FFFF


def _patch_unicode_identifiers() -> None:
    """Non-ASCII letters in unquoted names (`js_OutсomingParams` with a Cyrillic `с`).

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
    _patch_transaction()
    _patch_select_modifiers()
    _patch_insert_indent()
    _patch_handler_block_indent()
    _patch_exists_not_a_function()
    _patch_unicode_identifiers()
    _patch_get_diagnostics()
    _patch_straight_join()
    _patch_column_datetime_type()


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
