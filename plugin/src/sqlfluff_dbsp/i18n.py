"""Russian texts for SQLFluff messages.

SQLFluff core rules report in English. `translate()` turns the message into
Russian by templates; anything unknown falls back to the Russian title of the
rule from `rule_map.RULE_POINTS`, so a user never sees English text.
The original text is kept by the runner as `description_en`.
"""
from __future__ import annotations

import re

from sqlfluff_dbsp.rule_map import RULE_POINTS

# ---------------------------------------------------------------- segment names

_TYPES = {
    "comma": "запятая",
    "naked identifier": "идентификатор",
    "quoted identifier": "идентификатор в кавычках",
    "numeric literal": "число",
    "quoted literal": "строка",
    "raw comparison operator": "оператор сравнения",
    "comparison operator": "оператор сравнения",
    "binary operator": "оператор",
    "assignment operator": "оператор присваивания",
    "casting operator": "оператор приведения типа",
    "start bracket": "открывающая скобка",
    "end bracket": "закрывающая скобка",
    "start square bracket": "открывающая квадратная скобка",
    "end square bracket": "закрывающая квадратная скобка",
    "statement terminator": "конец оператора",
    "semicolon": "точка с запятой",
    "function name identifier": "имя функции",
    "function name": "имя функции",
    "data type identifier": "тип данных",
    "keyword": "ключевое слово",
    "dot": "точка",
    "star": "звездочка",
    "colon": "двоеточие",
    "variable": "переменная",
    "parameter": "параметр",
    "inline comment": "комментарий",
    "block comment": "комментарий",
    "comment": "комментарий",
    "at sign literal": "переменная",
    "column path operator": "оператор JSON-пути",
    "set operator": "оператор множеств",
    "join keyword": "JOIN",
    "delimiter": "разделитель",
    "word": "слово",
    "newline": "перевод строки",
    "whitespace": "пробел",
    "numeric": "число",
}


def _seg_name(text: str) -> str:
    """'comma ','' / ''FROM' keyword' / 'naked identifier' -> Russian."""
    text = text.strip()
    m = re.fullmatch(r"('.*') keyword", text)
    if m:
        return f"ключевое слово {m.group(1)}"
    m = re.fullmatch(r"([a-z ]+?)(?: ('.*'))?", text)
    if m:
        name = _TYPES.get(m.group(1).strip(), "элемент")
        return f"{name} {m.group(2)}" if m.group(2) else name
    return text


def _ws(raw: str) -> str:
    """repr of whitespace ('\\t ', ' ') -> words."""
    s = raw.strip("'\"")
    if "\\" in s:  # SQLFluff prints the repr: escaped tabs
        s = s.replace("\\t", "\t").replace("\\n", "\n")
    tabs, spaces = s.count("\t"), s.count(" ")
    parts = []
    if tabs:
        parts.append(f"табуляция ×{tabs}" if tabs > 1 else "табуляция")
    if spaces:
        parts.append(f"{spaces} {_plural(spaces, 'пробел', 'пробела', 'пробелов')}")
    return " + ".join(parts) or raw


def _plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _indent(text: str) -> str:
    if text == "no indent":
        return "без отступа"
    if text == "mixed indent":
        return "отступ (табы и пробелы вперемешку)"
    m = re.fullmatch(r"indent of (\d+) (tabs|spaces)", text)
    if m:
        n = int(m.group(1))
        unit = _plural(n, "таб", "таба", "табов") if m.group(2) == "tabs" else _plural(n, "пробел", "пробела",
                                                                                         "пробелов")
        return f"отступ {n} {unit}"
    return text


_CASE = {
    "Keywords": "Ключевые слова",
    "Datatypes": "Типы данных",
    "Function names": "Имена функций",
    "Boolean/null literals": "NULL/TRUE/FALSE",
    "Unquoted identifiers": "Идентификаторы",
}
_POLICY = {
    "upper case": "в ВЕРХНЕМ регистре",
    "lower case": "в нижнем регистре",
    "capitalised": "с заглавной буквы",
    "pascal case": "в PascalCase",
    "snake case": "в snake_case",
    "camel case": "в camelCase",
}


def _case(m: re.Match) -> str:
    what = _CASE.get(m.group(1), m.group(1))
    policy = m.group(2).replace("consistently ", "")
    return f"{what} должны быть {_POLICY.get(policy, policy)}."


def _unparsable(m: re.Match) -> str:
    out = f"Строка {m.group(1)}, позиция {m.group(2)}: не удалось разобрать фрагмент {m.group(3)}"
    if m.group(4):
        exp = {"Nothing else in FileSegment.": "конец файла", "Nothing else": "конец выражения"}.get(m.group(4).strip())
        if exp:
            out += f". Ожидался {exp}"
    return out + "."


# (pattern, replacement: str with groups or callable)
_RULES: list[tuple[re.Pattern, object]] = [(re.compile(p, re.S), r) for p, r in [
    # ---- indentation / layout (LT01, LT02, reflow)
    (r"Expected (indent of \d+ (?:tabs|spaces)|no indent|mixed indent)\.",
     lambda m: f"Ожидается {_indent(m.group(1))}."),
    (r"Expected line break and (indent of \d+ (?:tabs|spaces)|no indent|mixed indent) (before|after) (.+)\.",
     lambda m: f"Ожидается перенос строки и {_indent(m.group(1))} {'перед' if m.group(2) == 'before' else 'после'} "
               f"{m.group(3)}."),
    (r"Expected line break and (indent of \d+ (?:tabs|spaces)|no indent|mixed indent)\.",
     lambda m: f"Ожидается перенос строки и {_indent(m.group(1))}."),
    (r"First line should not be indented\.", "Первая строка не должна иметь отступа."),
    (r"Line should not be indented\.", "Строка не должна иметь отступа."),
    (r"Expected single whitespace between (.+) and (.+)\.",
     lambda m: f"Нужен один пробел между: {_seg_name(m.group(1))} и {_seg_name(m.group(2))}."),
    (r"Expected single whitespace\.", "Нужен один пробел."),
    (r"Expected only single space before (.+)\. Found (.+)\.",
     lambda m: f"Перед «{_seg_name(m.group(1))}» нужен один пробел, а стоит: {_ws(m.group(2))}."),
    (r"Expected only single space\. Found (.+)\.",
     lambda m: f"Нужен один пробел, а стоит: {_ws(m.group(1))}."),
    (r"Unnecessary trailing whitespace at end of file\.", "Лишние пробелы в конце файла."),
    (r"Unnecessary trailing whitespace\.", "Лишние пробелы в конце строки."),
    (r"Unexpected whitespace before decimal comma ','\.", "Уберите пробел перед запятой в DECIMAL."),
    (r"Unexpected whitespace before numeric literal\.", "Уберите пробел перед числом."),
    (r"Unexpected whitespace before (.+)\.", lambda m: f"Лишний пробел перед: {_seg_name(m.group(1))}."),
    (r"Unexpected whitespace", "Лишний пробел."),
    (r"Unexpected line break\.", "Лишний перенос строки."),
    (r"Removing duplicate whitespace\.", "Лишние пробелы подряд."),
    (r"Found trailing (.+)\. Expected only leading near line breaks\.",
     lambda m: f"{_seg_name(m.group(1)).capitalize()} в конце строки: при переносе ставьте его в начало "
               "следующей строки."),
    (r"Found leading comma ','\. Expected only trailing near line breaks\.",
     "Перенесите запятую в конец предыдущей строки."),
    (r"Found leading (.+)\. Expected only trailing near line breaks\.",
     lambda m: f"{_seg_name(m.group(1)).capitalize()} в начале строки: при переносе ставьте его в конец "
               "предыдущей строки."),
    (r"Found standalone (.+)\. Expected .*", lambda m: f"{_seg_name(m.group(1)).capitalize()} на отдельной строке."),
    (r"(?:The )?(.+?) should always start a new line\.",
     lambda m: f"{_seg_name(m.group(1)).capitalize()} должно начинаться с новой строки."),
    (r"(?:The )?(.+?) should always be at the end of a line\.",
     lambda m: f"{_seg_name(m.group(1)).capitalize()} должно стоять в конце строки."),
    (r"(?:The )?(.+?)s? should always have a line break both before and after\.",
     lambda m: f"{_seg_name(m.group(1)).capitalize()}: нужен перенос строки до и после."),
    (r"Line is too long \((\d+) > (\d+)\)\.", r"Строка слишком длинная: \1 символов (максимум \2)."),
    (r"Too many consecutive blank lines\.", "Уберите пустую строку. Достаточно одного переноса."),
    (r"Files must not begin with newlines or whitespace\.", "Файл не должен начинаться с пустых строк или пробелов."),
    (r"Files must end with a single trailing newline\.", "Файл должен заканчиваться одним переводом строки."),
    (r"Function name not immediately followed by parenthesis\.",
     "Между именем функции и открывающей скобкой не должно быть пробела."),
    (r"Blank line expected but not found after CTE closing bracket\.",
     "После закрывающей скобки CTE нужна пустая строка."),
    (r"Select modifiers \(e\.g\. DISTINCT\) must be on the same line as SELECT\.",
     "Модификаторы SELECT (DISTINCT и т.п.) должны стоять на одной строке с SELECT."),
    (r"Set operators should be surrounded by newlines\.", "UNION/EXCEPT/INTERSECT должны стоять на отдельной строке."),
    # ---- capitalisation
    (r"(Keywords|Datatypes|Function names|Boolean/null literals|Unquoted identifiers) must be (.+?)\.?$", _case),
    # ---- aliasing / references / structure / convention
    (r"Implicit/explicit aliasing of columns\.", "Алиас колонки указывается через AS."),
    (r"Implicit/explicit aliasing of tables?\.", "Алиас таблицы или подзапроса указывается без AS."),
    (r"Column expression without alias\. Use explicit `AS` clause\.",
     "У выражения в SELECT нет алиаса: добавьте AS <имя>."),
    (r"Duplicate table alias '(.+)'\. Table aliases should be unique\.",
     r"Алиас таблицы '\1' повторяется: алиасы должны быть уникальными."),
    (r"Column should not be self-aliased\.", "Колонке задан алиас, совпадающий с ее именем."),
    (r"Inconsistent column references in 'GROUP BY/ORDER BY' clauses\.",
     "GROUP BY / ORDER BY: указывайте имена колонок, а не номера."),
    (r"Ambiguous use of 'DISTINCT' in a 'SELECT' statement with 'GROUP BY'\.",
     "DISTINCT вместе с GROUP BY избыточен."),
    (r"Reference '(.+)' refers to table/view not found in the FROM clause or found in ancestor statement\.",
     r"Ссылка '\1' указывает на таблицу, которой нет в FROM этого запроса."),
    (r"Joined table '(.+)' not referenced elsewhere in query",
     r"Присоединенная таблица '\1' нигде не используется в запросе."),
    (r"Query defines CTE \"(.+)\" but does not use it\.", r"CTE \1 объявлен, но не используется."),
    (r"Use 'COALESCE' instead of '(.+)'\.", r"Используйте COALESCE вместо \1."),
    (r"Use (\S+) instead of (\S+) to express 'count number of rows'\.?", r"Используйте \1 вместо \2 для подсчета строк."),
    (r"Use (.+) instead of (.+)\.", r"Используйте \1 вместо \2."),
    (r"Unnecessary quoted identifier (.+)\.", r"Лишние кавычки у идентификатора \1."),
    (r"Use of blocked word '(.+)'\.", r"Запрещенное слово '\1'."),
    (r"Found USING statement\. Expected only ON statements\.", "Используйте ON вместо USING."),
    # ---- parsing
    (r"Maximum parse node count exceeded \(limit (\d+)\)\..*",
     r"Слишком большой запрос для разбора целиком. Лимит дерева разбора — \1 узлов. Проверьте код по частям."),
    (r"Maximum parse depth exceeded \(limit (\d+)\)\..*",
     r"Превышена предельная глубина разбора (\1). Проверьте вложенные выражения."),
    (r"Line (\d+), Position (\d+): Found unparsable section: ('.*?'|\".*?\")(?:\. Expected: (.*))?$", _unparsable),
    (r"Couldn't find closing bracket for opening bracket\.", "Не найдена закрывающая скобка для открывающей."),
    (r"Found unexpected end bracket!?.*", "Лишняя закрывающая скобка."),
]]


def translate(code: str, description: str) -> str:
    """Russian text of a violation. Plugin messages (start with a codestyle point) are kept."""
    desc = (description or "").strip()
    if re.match(r"^(\d+\.\d+|0:)", desc):  # "0:" - general principles (no point number)
        return desc
    if desc.startswith("Unexpected exception"):
        return f"Внутренняя ошибка правила {code} (ошибка SQLFluff, а не вашего кода)."
    for pattern, repl in _RULES:
        m = pattern.fullmatch(desc)
        if m:
            return repl(m) if callable(repl) else m.expand(repl)
    title = RULE_POINTS.get(code, ("", ""))[1]
    return f"{title}." if title else "Нарушение правила оформления."
