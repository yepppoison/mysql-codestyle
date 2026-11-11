"""Print violations as `file line:col CODE [W] description` (developer helper).

Usage: python scripts/lint_report.py [--config config/.sqlfluff] [--fragment] FILE...
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlfluff_dbsp.runner import lint_file

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config" / ".sqlfluff"))
    ap.add_argument("--fragment", action="store_true")
    ap.add_argument("files", nargs="+")
    args = ap.parse_args()
    for f in args.files:
        for v in lint_file(f, args.config, fragment=args.fragment):
            w = "W" if v["warning"] else " "
            print(f"{Path(f).name} {v['line']}:{v['col']} {v['code']} {w} {v['kind'][:3]} {v['description'][:140]}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
