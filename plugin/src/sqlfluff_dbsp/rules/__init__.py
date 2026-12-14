"""Правила кодстайла MySQL.

Номер группы связывает сообщение с описанием в docs/RULES.md.
Правила работают и на целом файле (DELIMITER + CREATE PROCEDURE), и на
фрагменте кода процедуры без CREATE PROCEDURE.

Автоисправления оформления в приложении ограничены runner.AUTO_FIX_RULES.
DC03 только сообщает о TINYINT(1).

Модули (по разделам кодстайла):

* ``aliases``      1.2 - алиас, совпадающий с именем колонки
* ``naming``       2.1–2.4, 3.10 - имена процедур, параметров, переменных, курсоров, CTE, индексов,
                   зарезервированные слова
* ``types``        3.2 - TINYINT(1), BOOL
* ``declare``      3.2, 3.9 - порядок DECLARE, запросы в DECLARE/SET/IF
* ``dynamic_sql``  3.4 - PREPARE / EXECUTE / DEALLOCATE / SET @sql = NULL
* ``temp_tables``  3.5 - DROP перед CREATE, перед LEAVE, в конце, в EXIT HANDLER
* ``handlers``     3.3, 3.6 - ROLLBACK в EXIT HANDLER, процедуры #reusable
* ``session_vars`` 3.7 - сброс сессионных переменных
* ``strings``      3.8 - длинные строковые литералы
* ``comments``     2.2, 3.12 - COMMENT у таблиц и колонок, заголовочный комментарий
* ``conditions``   1.6 - скобки при смешении AND и OR
* ``flow_layout``  3.1, 3.9 - положение THEN и списка INTO
* ``query_layout`` 3.3, 3.9–3.11 - переносы в GET DIAGNOSTICS, SET, INSERT, REPLACE, CTE и оконных функциях
* ``policy``       директивы `-- sqlfluff:` в коде не действуют (политика проверки - только конфиг)
"""
from sqlfluff_dbsp.rules.aliases import Rule_FM03
from sqlfluff_dbsp.rules.comments import Rule_CM01, Rule_CM02
from sqlfluff_dbsp.rules.conditions import Rule_FM02
from sqlfluff_dbsp.rules.declare import Rule_DC01, Rule_DC02, Rule_DC05
from sqlfluff_dbsp.rules.dynamic_sql import Rule_DS01, Rule_DS02
from sqlfluff_dbsp.rules.flow_layout import Rule_FM05, Rule_FM06
from sqlfluff_dbsp.rules.handlers import Rule_HD01, Rule_HD02
from sqlfluff_dbsp.rules.naming import (
    Rule_NM01, Rule_NM02, Rule_NM03, Rule_NM04, Rule_NM05, Rule_NM06, Rule_NM07, Rule_NM08, Rule_NM09,
)
from sqlfluff_dbsp.rules.policy import Rule_FM04
from sqlfluff_dbsp.rules.query_layout import Rule_FM07, Rule_FM08, Rule_FM09, Rule_FM10, Rule_FM11
from sqlfluff_dbsp.rules.session_vars import Rule_DS03
from sqlfluff_dbsp.rules.strings import Rule_FM01
from sqlfluff_dbsp.rules.temp_tables import Rule_TT01, Rule_TT02, Rule_TT03, Rule_TT04
from sqlfluff_dbsp.rules.types import Rule_DC03, Rule_DC04

# groups: NM names, DC declarations and types, DS dynamic SQL and @variables, TT temporary tables,
# HD handlers and procedures, CM comments, FM other formatting
ALL_RULES = [
    Rule_NM01, Rule_NM02, Rule_NM03, Rule_NM04, Rule_NM05, Rule_NM06, Rule_NM07, Rule_NM08, Rule_NM09,
    Rule_DC01, Rule_DC02, Rule_DC03, Rule_DC04, Rule_DC05,
    Rule_DS01, Rule_DS02, Rule_DS03,
    Rule_TT01, Rule_TT02, Rule_TT03, Rule_TT04,
    Rule_HD01, Rule_HD02,
    Rule_CM01, Rule_CM02,
    Rule_FM01, Rule_FM02, Rule_FM03, Rule_FM04, Rule_FM05, Rule_FM06, Rule_FM07, Rule_FM08, Rule_FM09, Rule_FM10,
    Rule_FM11,
]

__all__ = ["ALL_RULES"] + [cls.__name__ for cls in ALL_RULES]
