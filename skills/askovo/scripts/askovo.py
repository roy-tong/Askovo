"""Initialize and audit an askovo research study.

Usage:
  askovo mode "<需求>" [--mode discover|validate|optimize] [--stage <stage>] [--json]

This CLI intentionally uses only the Python standard library. It validates
research structure and claim eligibility; it does not collect data, call a
model, or prove population-level demand.
"""
from pathlib import Path as _SplitPath

_PARTS_DIR = _SplitPath(__file__).with_name('askovo_parts')
for _part_path in sorted(_PARTS_DIR.glob("part_*.py")):
    exec(compile(_part_path.read_text(encoding="utf-8"), str(_part_path), "exec"), globals())
del _SplitPath, _PARTS_DIR, _part_path
