"""Reserved words of MySQL (words marked (R) in the reference manual).

Source: MySQL Reference Manual, "Keywords and Reserved Words",
https://dev.mysql.com/doc/refman/8.4/en/keywords.html . Only RESERVED words are
listed here: non-reserved keywords (`name`, `level`, `path`, `user`, `text`...)
are legal identifiers. Words the codestyle forbids although they are not reserved
(`user`, `text`) are added via the `extra_words` option of NM05.
Check against `SELECT WORD FROM INFORMATION_SCHEMA.KEYWORDS WHERE RESERVED = 1`
on the target server when upgrading MySQL.
"""

MYSQL_84_RESERVED = frozenset(
    """
ACCESSIBLE ADD ALL ALTER ANALYZE AND AS ASC ASENSITIVE BEFORE BETWEEN BIGINT
BINARY BLOB BOTH BY CALL CASCADE CASE CHANGE CHAR CHARACTER CHECK COLLATE
COLUMN CONDITION CONSTRAINT CONTINUE CONVERT CREATE CROSS CUBE CUME_DIST
CURRENT_DATE CURRENT_TIME CURRENT_TIMESTAMP CURRENT_USER CURSOR DATABASE
DATABASES DAY_HOUR DAY_MICROSECOND DAY_MINUTE DAY_SECOND DEC DECIMAL DECLARE
DEFAULT DELAYED DELETE DENSE_RANK DESC DESCRIBE DETERMINISTIC DISTINCT
DISTINCTROW DIV DOUBLE DROP DUAL EACH ELSE ELSEIF EMPTY ENCLOSED ESCAPED EXCEPT
EXISTS EXIT EXPLAIN FALSE FETCH FIRST_VALUE FLOAT FLOAT4 FLOAT8 FOR FORCE
FOREIGN FROM FULLTEXT FUNCTION GENERATED GET GRANT GROUP GROUPING GROUPS HAVING
HIGH_PRIORITY HOUR_MICROSECOND HOUR_MINUTE HOUR_SECOND IF IGNORE IN INDEX
INFILE INNER INOUT INSENSITIVE INSERT INT INT1 INT2 INT3 INT4 INT8 INTEGER
INTERSECT INTERVAL INTO IO_AFTER_GTIDS IO_BEFORE_GTIDS IS ITERATE JOIN
JSON_TABLE KEY KEYS KILL LAG LAST_VALUE LATERAL LEAD LEADING LEAVE LEFT LIKE
LIMIT LINEAR LINES LOAD LOCALTIME LOCALTIMESTAMP LOCK LONG LONGBLOB LONGTEXT
LOOP LOW_PRIORITY MATCH MAXVALUE MEDIUMBLOB MEDIUMINT MEDIUMTEXT MIDDLEINT
MINUTE_MICROSECOND MINUTE_SECOND MOD MODIFIES NATURAL NOT NO_WRITE_TO_BINLOG
NTH_VALUE NTILE NULL NUMERIC OF ON OPTIMIZE OPTIMIZER_COSTS OPTION OPTIONALLY
OR ORDER OUT OUTER OUTFILE OVER PARTITION PERCENT_RANK PRECISION PRIMARY
PROCEDURE PURGE QUALIFY RANGE RANK READ READS READ_WRITE REAL RECURSIVE
REFERENCES REGEXP RELEASE RENAME REPEAT REPLACE REQUIRE RESIGNAL RESTRICT
RETURN REVOKE RIGHT RLIKE ROW ROWS ROW_NUMBER SCHEMA SCHEMAS SECOND_MICROSECOND
SELECT SENSITIVE SEPARATOR SET SHOW SIGNAL SMALLINT SPATIAL SPECIFIC SQL
SQLEXCEPTION SQLSTATE SQLWARNING SQL_BIG_RESULT SQL_CALC_FOUND_ROWS
SQL_SMALL_RESULT SSL STARTING STORED STRAIGHT_JOIN SYSTEM TABLE TABLESAMPLE
TERMINATED THEN TINYBLOB TINYINT TINYTEXT TO TRAILING TRIGGER TRUE UNDO UNION
UNIQUE UNLOCK UNSIGNED UPDATE USAGE USE USING UTC_DATE UTC_TIME UTC_TIMESTAMP
VALUES VARBINARY VARCHAR VARCHARACTER VARYING VIRTUAL WHEN WHERE WHILE WINDOW
WITH WRITE XOR YEAR_MONTH ZEROFILL
""".split()
)

# ---------------------------------------------------------------- history 8.0 .. 9.7
# Sources: refman 8.0 / 8.4 / 9.7 "Keywords and Reserved Words" (main list notes and the
# "New" / "Removed" sections), checked 11.11.2026.

# Reserved now (8.4 / 9.x) and first reserved in 8.0 or later: word -> version.
# Every other word of MYSQL_84_RESERVED was already reserved before 8.0.
RESERVED_SINCE: dict[str, str] = {
    "GROUPING": "8.0.1", "OF": "8.0.1", "RECURSIVE": "8.0.1", "CUBE": "8.0.1", "FUNCTION": "8.0.1",
    "CUME_DIST": "8.0.2", "DENSE_RANK": "8.0.2", "FIRST_VALUE": "8.0.2", "GROUPS": "8.0.2",
    "LAG": "8.0.2", "LAST_VALUE": "8.0.2", "LEAD": "8.0.2", "NTH_VALUE": "8.0.2", "NTILE": "8.0.2",
    "OVER": "8.0.2", "PERCENT_RANK": "8.0.2", "RANK": "8.0.2", "ROW_NUMBER": "8.0.2", "WINDOW": "8.0.2",
    "ROW": "8.0.2", "ROWS": "8.0.2",
    "SYSTEM": "8.0.3",
    "EMPTY": "8.0.4", "JSON_TABLE": "8.0.4",
    "LATERAL": "8.0.14",
    "EXCEPT": "8.0", "INTERSECT": "8.0.31",
    "QUALIFY": "8.4 (в 8.0 нет)", "TABLESAMPLE": "8.4 (в 8.0 нет)",
    "EXTERNAL": "9.x (в 8.4 нет)", "LIBRARY": "9.x (в 8.4 нет)",
}

# Reserved only in some versions, not reserved in the current ones: word -> (where reserved, since when not).
RESERVED_EARLIER: dict[str, tuple[str, str]] = {
    "MASTER_BIND": ("до 8.0 и во всех 8.0.x", "удалено в 8.4"),
    "MASTER_SSL_VERIFY_SERVER_CERT": ("до 8.0 и во всех 8.0.x", "удалено в 8.4"),
    "MANUAL": ("8.4.0-8.4.10 и 9.x до 9.7.1", "не зарезервировано с 8.4.11 и 9.7.2"),
    "PARALLEL": ("8.4.0-8.4.10 и 9.x до 9.7.1", "не зарезервировано с 8.4.11 и 9.7.2"),
    "ROLE": ("8.0.0", "не зарезервировано с 8.0.1"),
    "GET_MASTER_PUBLIC_KEY": ("8.0.4-8.0.10", "не зарезервировано с 8.0.11, удалено в 8.4"),
    "ADMIN": ("8.0.0-8.0.11", "не зарезервировано с 8.0.12"),
    "PERSIST": ("8.0.0-8.0.15", "не зарезервировано с 8.0.16"),
    "PERSIST_ONLY": ("8.0.2-8.0.15", "не зарезервировано с 8.0.16"),
    "ARRAY": ("8.0.17-8.0.18", "не зарезервировано с 8.0.19"),
    "MEMBER": ("8.0.17-8.0.18", "не зарезервировано с 8.0.19"),
}

# Everything that is reserved in at least one of the current lines (8.4 LTS, 9.x).
RESERVED_NOW = MYSQL_84_RESERVED | {"EXTERNAL", "LIBRARY"}


def reserved_info(word: str) -> tuple[str, bool] | None:
    """Text about the word's reservation history and whether it is only a warning.

    None - the word was never reserved in 8.0+.
    (text, False) - reserved in current versions (error).
    (text, True) - reserved only in some versions (warning: breaks on those servers).
    """
    w = word.upper()
    if w in RESERVED_NOW:
        since = RESERVED_SINCE.get(w)
        return (f"зарезервировано с {since}" if since else "зарезервировано до 8.0 и во всех версиях 8.0+"), False
    if w in RESERVED_EARLIER:
        where, gone = RESERVED_EARLIER[w]
        return f"было зарезервировано в {where}, {gone}", True
    return None
