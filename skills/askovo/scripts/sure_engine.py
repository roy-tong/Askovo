"""SURE research engine — the underlying logic behind askovo.

SURE = Structured User Research with Evidence. It owns domain/stage detection,
method selection, evidence rules, claim boundaries and safety gates. askovo is
the product surface (CLI/Skill/MCP) and calls this engine; do not install or
invoke the engine separately.

Standard library only. Python 3.9+.
"""
from pathlib import Path as _SplitPath

_PARTS_DIR = _SplitPath(__file__).with_name('sure_engine_parts')
for _part_path in sorted(_PARTS_DIR.glob("part_*.py")):
    exec(compile(_part_path.read_text(encoding="utf-8"), str(_part_path), "exec"), globals())
del _SplitPath, _PARTS_DIR, _part_path
