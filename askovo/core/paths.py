"""Askovo runtime paths, version discovery, timestamps and JSON helpers."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from askovo.core.compat import ensure_scripts_on_path, package_root, skill_root

ensure_scripts_on_path()

PACKAGE_DIR = package_root()
SKILL_ROOT = skill_root()
HERE = SKILL_ROOT / "scripts"
REPO_ROOT = PACKAGE_DIR.parent
ASSETS = SKILL_ROOT / "assets"
CATALOG_PATH = ASSETS / "method-catalog.json"
PACKS_DIR = ASSETS / "domain-packs"
CHINESE_LEXICON_PATH = ASSETS / "chinese-lexicon.txt"
FIELD_NOTES_PATH = ASSETS / "platform-field-notes.json"

_cdp_strategy_module: Any = None


def _cdp_strategy() -> Any:
    """Load the connectors' CDP strategy module (policy, triage, session guard).

    Loaded by path so the engine does not depend on the connectors directory
    being importable; the module itself resolves its registry and ``common.py``
    fallbacks. Cached after the first call.
    """
    global _cdp_strategy_module
    if _cdp_strategy_module is None:
        path = HERE / "connectors" / "cdp_strategy.py"
        spec = importlib.util.spec_from_file_location("askovo_cdp_strategy", path)
        if spec is None or spec.loader is None:  # pragma: no cover
            raise RuntimeError(f"cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules.setdefault("askovo_cdp_strategy", module)
        spec.loader.exec_module(module)
        _cdp_strategy_module = module
    return _cdp_strategy_module


def _read_version() -> str:
    for candidate in (
        REPO_ROOT / "VERSION",
        PACKAGE_DIR / "VERSION",
        SKILL_ROOT / "VERSION",
    ):
        try:
            value = candidate.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            return value
    return "dev"


VERSION = _read_version()


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path: Path) -> Any:
    import study_context

    ctx = study_context.current_study_context()
    if ctx is not None:
        return ctx.read_json(Path(path))
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_if_missing(path: Path, content: str, force: bool = False) -> bool:
    if path.exists() and not force:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return True


def connector_review_expired(connector: dict[str, Any], today: Any = None) -> bool:
    watch = connector.get("policy_watch")
    if not isinstance(watch, dict) or not watch.get("recheck_by"):
        return False
    try:
        deadline = datetime.strptime(str(watch["recheck_by"]), "%Y-%m-%d").date()
    except ValueError:
        return True
    current = today or datetime.now(timezone.utc).date()
    return current > deadline


def platform_review_expired(platform: str) -> bool:
    registry = load_json(ASSETS / "open-source-connectors.json")
    connectors = registry.get("connectors", []) if isinstance(registry, dict) else []
    return any(
        isinstance(item, dict)
        and item.get("platform") == platform
        and item.get("decision") in {"supported", "historical_only"}
        and connector_review_expired(item)
        for item in connectors
    )


def find_acceptance_home() -> Path | None:
    """Locate the ``ovo-lab`` runtime directory for ``askovo case`` commands."""
    override = os.environ.get("OVO_ACCEPTANCE_HOME")
    if override:
        return Path(override)
    for start in (HERE, REPO_ROOT):
        for ancestor in [start, *start.parents]:
            for dirname in ("ovo-lab", "ovo-acceptance"):
                candidate = ancestor / dirname
                if (candidate / "ovo_acceptance" / "casebook.py").is_file():
                    return candidate
    return None
