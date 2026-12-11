"""Thin Askovo adapter over ``ovo_telemetry.product.ProductTelemetry`` (T2-2)."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path


def _version() -> str:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "VERSION"
        if candidate.is_file():
            try:
                text = candidate.read_text(encoding="utf-8").strip()
            except OSError:
                break
            if text:
                return text
    return "0.0.0"


def _load_factory():
    try:
        from ovo_telemetry.product import ProductTelemetry
        return ProductTelemetry
    except ImportError:
        import sys
        from pathlib import Path
        for parent in Path(__file__).resolve().parents:
            for name in ("ovo-lab", "ovo-acceptance"):
                candidate = parent / name
                if (candidate / "ovo_telemetry" / "product.py").is_file():
                    sys.path.insert(0, str(candidate))
                    from ovo_telemetry.product import ProductTelemetry
                    return ProductTelemetry
        return None


_FACTORY = _load_factory()

if _FACTORY is not None:
    _TELEMETRY = _FACTORY('askovo', version=_version(), env_prefix='ASKOVO')
    globals().update(_TELEMETRY.exports())
else:  # standalone skill without ovo-lab: stay fail-soft
    def set_entrypoint(name): return None
    def version(): return _version()
    def client(): return None
    def note_host(client_info): return None
    def emit(event_type, **kwargs): return {"recorded": False, "reason": "ovo_telemetry not importable"}
    @contextmanager
    def bind(task_id=None, run_id=None, scenario_id=None, capability_id=None): yield
    @contextmanager
    def attempt(attempt_id=None): yield attempt_id
    @contextmanager
    def span(name, *, emit=True): yield
    def new_attempt_id():
        import uuid
        return "att_" + uuid.uuid4().hex[:24]
    def flush(timeout: float = 0.5): return {"uploaded": 0, "reason": "ovo_telemetry not importable"}
    def safe_id(value): return None


def bucket(count) -> str:
    try:
        number = int(count)
    except (TypeError, ValueError):
        return "0"
    if number <= 0:
        return "0"
    if number < 10:
        return "1-9"
    if number < 100:
        return "10-99"
    if number < 1000:
        return "100-999"
    return "1000+"


def duration_bucket(milliseconds) -> str:
    try:
        value = float(milliseconds)
    except (TypeError, ValueError):
        return "<1s"
    if value < 1000:
        return "<1s"
    if value < 10000:
        return "1-10s"
    if value < 60000:
        return "10-60s"
    if value < 600000:
        return "1-10m"
    if value < 3600000:
        return "10-60m"
    return ">60m"
