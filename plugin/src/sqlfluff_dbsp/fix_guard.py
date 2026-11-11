"""Safety check of automatic fixes: the fixed code must mean the same as the original.

Both texts are parsed and compared as streams of code tokens. Allowed differences are
only those that cannot change what MySQL executes:

* whitespace, line breaks, indentation (layout rules LT*);
* case of keywords, data types, NULL / TRUE / FALSE (CP01, CP04, CP05);
* `AS` before an alias (AL01, AL02);
* whitespace in ordinary comments (re-indented block comments).

Anything else (a token added, removed or changed, identifier case, literal value...) is
reported as an unsafe change with its line and the text before / after.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlfluff.core import FluffConfig, Linter

CASE_FREE = ("keyword", "data_type_identifier", "null_literal", "boolean_literal", "binary_operator")
SKIP = ("whitespace", "newline", "indent", "dedent", "end_of_file")
IDENTIFIERS = ("variable", "parameter", "naked_identifier", "quoted_identifier")
# MySQL Reference Manual, Function Name Parsing and Resolution (names affected by IGNORE_SPACE).
SPACE_SENSITIVE_FUNCTIONS = frozenset("""
    ADDDATE BIT_AND BIT_OR BIT_XOR CAST COUNT CURDATE CURTIME DATE_ADD DATE_SUB
    EXTRACT GROUP_CONCAT MAX MID MIN NOW POSITION SESSION_USER STD STDDEV
    STDDEV_POP STDDEV_SAMP SUBDATE SUBSTR SUBSTRING SUM SYSDATE SYSTEM_USER
    TRIM VARIANCE VAR_POP VAR_SAMP
""".split())


@dataclass
class Tok:
    key: str  # normalised value used for comparison
    raw: str
    line: int
    pos: int  # offset in the text
    identifier: bool = False


def tokens(tree) -> list[Tok]:
    out: list[Tok] = []

    def walk(seg, parents: tuple[str, ...]):
        if seg.is_meta:
            return
        if seg.segments:
            for ch in seg.segments:
                walk(ch, parents + (seg.get_type(),))
            return
        if seg.is_type(*SKIP):
            return
        raw = seg.raw
        line = seg.pos_marker.source_position()[0] if seg.pos_marker else 0
        pos = seg.pos_marker.source_slice.start if seg.pos_marker else 0
        if seg.is_type("comment", "inline_comment", "block_comment"):
            # MySQL executes or interprets these comments. Their text and position
            # relative to SQL tokens must stay intact.
            special = raw.startswith(("/*!", "/*+")) or raw.lower().startswith(("-- sqlfluff", "--sqlfluff"))
            key = raw if special else "C:" + " ".join(raw.split())
        elif seg.is_type(*CASE_FREE):
            key = raw.upper()
        else:
            key = raw
        if raw == "(" and out and out[-1].raw.upper() in SPACE_SENSITIVE_FUNCTIONS:
            previous = out[-1]
            key = "(" if previous.pos + len(previous.raw) == pos else "(с пробелом"
        if key == "AS" and parents and parents[-1] in ("alias_expression", "alias_operator"):
            return
        out.append(Tok(key, raw, line, pos, seg.is_type(*IDENTIFIERS)))

    walk(tree, ())
    return out


@dataclass
class Unsafe:
    line: int  # line in the original text
    before: str
    after: str


def compare(orig_tree, fixed_tree, orig_text: str, fixed_text: str,
            renames: Optional[dict[str, str]] = None) -> Optional[Unsafe]:
    """First unsafe difference between the two trees, or None.

    Code tokens are compared in order. Comments are compared separately (same texts in the
    same order): moving `AND` to the next line past a `# comment` does not change the code.
    renames: lower old name -> new name of the opt-in variable renaming (rename.py), allowed.
    """
    ta_all, tb_all = tokens(orig_tree), tokens(fixed_tree)
    for keep_comments in (False, True):
        a = [t for t in ta_all if t.key.startswith("C:") == keep_comments]
        b = [t for t in tb_all if t.key.startswith("C:") == keep_comments]
        u = _first_diff(a, b, orig_text, fixed_text, renames or {})
        if u is not None:
            return u
    return None


def _same(a: Tok, b: Tok, renames: dict[str, str]) -> bool:
    if a.key == b.key:
        return True
    if not a.identifier or not b.identifier:
        return False
    new = renames.get(a.key.strip("`").lower())
    return new is not None and b.key.strip("`") == new and a.key.startswith("`") == b.key.startswith("`")


def _first_diff(a: list[Tok], b: list[Tok], orig_text: str, fixed_text: str,
                renames: dict[str, str]) -> Optional[Unsafe]:
    n = min(len(a), len(b))
    i = next((k for k in range(n) if not _same(a[k], b[k], renames)), None)
    if i is None:
        if len(a) == len(b):
            return None
        i = n
    ta = a[i] if i < len(a) else (a[-1] if a else Tok("", "", 1, 0))
    tb = b[i] if i < len(b) else (b[-1] if b else Tok("", "", 1, 0))
    return Unsafe(line=ta.line, before=_line(orig_text, ta.pos), after=_line(fixed_text, tb.pos))


def _line(text: str, pos: int) -> str:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    return text[start:end if end >= 0 else len(text)].strip()[:200]


def parse(text: str, config: FluffConfig):
    try:
        return Linter(config=config).parse_string(text).tree
    except AssertionError:
        return None



