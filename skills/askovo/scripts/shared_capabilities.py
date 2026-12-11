"""Optional OVO Lab runtime discovery; Askovo remains independently installable."""
from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from typing import Any, Optional


def _discover_module(package: str, name: str, marker_rel: tuple[str, str]) -> Optional[Any]:
    full_name = f"{package}.{name}" if name else package
    try:
        return importlib.import_module(full_name)
    except ImportError:
        pass
    roots: list[Path] = []
    env = os.environ.get("OVO_LAB_HOME")
    if env:
        roots.append(Path(env).expanduser())
    for parent in Path(__file__).resolve().parents:
        # 族级仓库改名前的目录名也要认：本工作区 `临时工作区/<agent>/` 里还有
        # 改名前建的整套 checkout，旧 checkout 里的 Askovo 仍要能取到共享层。
        for dirname in ("ovo-lab", "ovo-acceptance"):
            candidate = parent / dirname
            if (candidate / marker_rel[0] / marker_rel[1]).is_file():
                roots.append(candidate)
    for root in roots:
        text = str(root)
        added = text not in sys.path
        if added:
            sys.path.insert(0, text)
        try:
            return importlib.import_module(full_name)
        except ImportError:
            if added and text in sys.path:
                sys.path.remove(text)
    return None


def content_module(name: str) -> Optional[Any]:
    return _discover_module("ovo_content", name, ("ovo_content", "documents.py"))


def runtime_module(name: str) -> Optional[Any]:
    return _discover_module("ovo_runtime", name, ("ovo_runtime", "cdp.py"))
