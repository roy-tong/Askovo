"""Optional OVO Lab runtime discovery; Askovo remains independently installable."""
from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from typing import Any, Optional


def content_module(name: str) -> Optional[Any]:
    try:
        return importlib.import_module("ovo_content." + name)
    except ImportError:
        pass
    roots = []
    env = os.environ.get("OVO_LAB_HOME")
    if env:
        roots.append(Path(env).expanduser())
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "ovo-lab"
        if (candidate / "ovo_content" / "documents.py").is_file():
            roots.append(candidate)
    for root in roots:
        text = str(root)
        added = text not in sys.path
        if added:
            sys.path.insert(0, text)
        try:
            return importlib.import_module("ovo_content." + name)
        except ImportError:
            if added and text in sys.path:
                sys.path.remove(text)
    return None
