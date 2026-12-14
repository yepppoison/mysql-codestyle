"""SQLFluff plugin: MySQL codestyle rules."""
from typing import Any

from sqlfluff.core.config import load_config_resource
from sqlfluff.core.plugin import hookimpl

from sqlfluff_dbsp import dialect_patch

__version__ = "0.8.2"

# Grammar workarounds for SQLFluff 4.5.0 (SAVEPOINT, SELECT modifiers, EXISTS, indent options).
# Applied once, at plugin import.
dialect_patch.apply()


def _block_inline_config() -> None:
    """`-- sqlfluff:...` lines of the checked code change the config (dialect, rules) unless
    `[sqlfluff:rules:FM04] allow_inline_config = True`: the policy belongs to the config only."""
    from sqlfluff.core.config import FluffConfig

    orig = FluffConfig.process_raw_file_for_config
    if getattr(orig, "_dbsp_patched", False):
        return

    def process_raw_file_for_config(self, raw_str, fname):
        if self.get("allow_inline_config", section=["rules", "FM04"]):
            return orig(self, raw_str, fname)
        return None

    process_raw_file_for_config._dbsp_patched = True  # type: ignore[attr-defined]
    FluffConfig.process_raw_file_for_config = process_raw_file_for_config  # type: ignore[method-assign]


_block_inline_config()


@hookimpl
def get_rules():
    from sqlfluff_dbsp.rules import ALL_RULES

    dialect_patch.patch_json_table_alias()
    dialect_patch.patch_into_alias()
    return list(ALL_RULES)


@hookimpl
def load_default_config() -> dict[str, Any]:
    return load_config_resource(package="sqlfluff_dbsp", file_name="plugin_default_config.cfg")


@hookimpl
def get_configs_info() -> dict[str, dict[str, Any]]:
    return {
        "param_prefix": {"definition": "2.4: prefix of IN, INOUT and function parameters"},
        "procedure_actions": {"definition": "2.1: comma-separated actions in procedure names"},
        "out_param_prefix": {"definition": "2.4: prefix of OUT procedure parameters"},
        "var_prefix": {"definition": "2.4: prefix of local variables"},
        "cursor_prefix": {"definition": "2.4: prefix of cursors"},
        "json_prefix": {"definition": "2.4: prefix of local variables of type JSON"},
        "cte_prefix": {"definition": "3.10: prefix of CTE names"},
        "temp_table_prefix": {"definition": "3.5: prefix of temporary table names"},
        "index_prefix": {"definition": "2.3: prefix of non-unique index names"},
        "unique_index_prefix": {"definition": "2.3: prefix of unique index names"},
        "index_name_check": {"definition": "2.3: full | table | prefix - how strictly index names are checked",
                             "validation": ["full", "table", "prefix"]},
        "check_temporary": {"definition": "2.2: require COMMENT on temporary tables too"},
        "max_lines_without_header": {"definition": "3.12: routines longer than this need a header comment"},
        "max_string_length": {"definition": "3.8: max length of a string literal"},
        "ignore_session_vars": {"definition": "3.7: session variables that need no reset, comma separated"},
        "skip_prepare_vars": {"definition": "3.7: skip variables used in PREPARE ... FROM (checked by DS02)"},
        "reusable_tag": {"definition": "3.6: tag in COMMENT marking reusable procedures"},
        "silent_mode_param": {"definition": "3.6: mandatory parameter of reusable procedures"},
        "allow_rollback_in_exit_handler": {"definition": "3.6: allow ROLLBACK in EXIT HANDLER of reusable procedures"},
        "extra_words": {"definition": "2.2: non-reserved words also forbidden as table/column names"},
        "allow_inline_config": {"definition": "let `-- sqlfluff:` lines of the checked code change the config"},
    }
