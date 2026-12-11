"""Compatibility helpers: script path discovery and monkeypatch-safe facade sync."""
from __future__ import annotations

import gc
import sys
import types
from pathlib import Path
from typing import Any, Iterable


def package_root() -> Path:
    """Return the Askovo package directory (``Askovo/askovo`` or ``site-packages/askovo``)."""
    return Path(__file__).resolve().parents[1]


def skill_root() -> Path:
    """Resolve the bundled ``skills/askovo`` (checkout) or ``askovo/runtime`` (wheel) root."""
    pkg = package_root()
    packaged = pkg / "runtime"
    if (packaged / "assets" / "method-catalog.json").is_file() or (packaged / "scripts" / "askovo.py").is_file():
        return packaged
    return pkg.parent / "skills" / "askovo"


def scripts_dir() -> Path:
    return skill_root() / "scripts"


def ensure_scripts_on_path() -> Path:
    """Append the Askovo scripts directory to ``sys.path`` without shifting index 0.

    Appending (never inserting at index 0) guarantees that ``import askovo``
    always resolves to the real ``askovo`` package rather than being shadowed by
    ``skills/askovo/scripts/askovo.py``, while sibling scripts (``study_context``,
    ``research_loop``, ``decision_review``, etc.) remain directly importable.
    """
    target = scripts_dir()
    text = str(target)
    if text not in sys.path:
        sys.path.append(text)
    return target


class _PatchSyncModule(types.ModuleType):
    """Facade module whose attribute patches propagate to owning ``askovo.*`` submodules.

    Unit tests and connectors routinely monkeypatch attributes on ``sure_engine``
    or the ``askovo`` CLI module (for example ``sure_engine.CDPClient = ...``,
    ``mock.patch.object(sure_engine, "_write_run")``, ``sure_engine.FIELD_NOTES_PATH = ...``).
    This subclass keeps those patches working identically after the flat
    monolith is decomposed into ``askovo.*`` subpackages, and restores every
    submodule cleanly when ``mock.patch`` exits.
    """

    def __setattr__(self, name: str, value: object) -> None:
        super().__setattr__(name, value)
        if name.startswith("__") and name.endswith("__"):
            return
        if name in ("_patch_sync_modules", "_patch_sync_origins"):
            return
        modules = self.__dict__.get("_patch_sync_modules") or ()
        for mod in modules:
            if name in mod.__dict__:
                setattr(mod, name, value)

    def __delattr__(self, name: str) -> None:
        super().__delattr__(name)
        if name.startswith("__") and name.endswith("__"):
            return
        modules = self.__dict__.get("_patch_sync_modules") or ()
        for mod in modules:
            if name in mod.__dict__:
                delattr(mod, name)


def _resolve_facade_module(
    facade_or_globals: types.ModuleType | dict[str, Any],
) -> tuple[types.ModuleType | None, dict[str, Any]]:
    if isinstance(facade_or_globals, types.ModuleType):
        return facade_or_globals, facade_or_globals.__dict__
    name = facade_or_globals.get("__name__")
    if isinstance(name, str):
        found = sys.modules.get(name)
        if isinstance(found, types.ModuleType) and found.__dict__ is facade_or_globals:
            return found, facade_or_globals
    for obj in gc.get_referrers(facade_or_globals):
        if isinstance(obj, types.ModuleType) and obj.__dict__ is facade_or_globals:
            return obj, facade_or_globals
    return None, facade_or_globals


def install_patch_sync(
    facade_or_globals: types.ModuleType | dict[str, Any],
    submodules: Iterable[types.ModuleType],
    *,
    export_names: Iterable[str] | None = None,
    extra_exports: dict[str, object] | None = None,
) -> types.ModuleType | None:
    """Populate *facade* from *submodules* and enable live monkeypatch propagation."""
    facade, target_dict = _resolve_facade_module(facade_or_globals)
    mods = tuple(submodules)
    target_dict["_patch_sync_modules"] = mods
    if export_names is None:
        for mod in mods:
            for key, val in mod.__dict__.items():
                if key.startswith("__") and key.endswith("__"):
                    continue
                if key == "annotations":
                    continue
                target_dict[key] = val
    else:
        wanted = set(export_names)
        for mod in mods:
            for key, val in mod.__dict__.items():
                if key in wanted:
                    target_dict[key] = val
    if extra_exports:
        target_dict.update(extra_exports)
    if facade is not None:
        facade.__class__ = _PatchSyncModule
    return facade
