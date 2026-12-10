"""Transactional research-watch events and receipt-bound delivery."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import write_integrity
from study_context import StudyRepository


def _load_shared():
    import importlib
    import os
    import sys
    try:
        return importlib.import_module("ovo_acceptance.notification_outbox")
    except ImportError:
        pass
    candidates = []
    env = os.environ.get("OVO_LAB_HOME") or os.environ.get("OVO_ACCEPTANCE_HOME")
    if env:
        candidates.append(Path(env).expanduser())
    for parent in Path(__file__).resolve().parents:
        for name in ("ovo-lab", "ovo-acceptance"):
            candidates.append(parent / name)
    for root in candidates:
        if (root / "ovo_acceptance" / "notification_outbox.py").is_file():
            text = str(root)
            if text not in sys.path:
                sys.path.insert(0, text)
            return importlib.import_module("ovo_acceptance.notification_outbox")
    raise ImportError("notification_outbox requires ovo-lab (ovo_acceptance.notification_outbox)")


_SHARED = _load_shared()

OUTBOX_RELATIVE = Path("04-findings/research-watch-outbox.jsonl")


def _path(study_dir):
    return Path(study_dir).resolve() / OUTBOX_RELATIVE


def _rows(study_dir):
    return write_integrity.read_jsonl(_path(study_dir), missing_ok=True,
                                     label="research watch outbox") or []


def events_for_txn(study_dir, runs):
    existing = {str(row.get("event_id") or "") for row in _rows(study_dir)
                if row.get("kind") == "event"}
    payload = []
    for run in runs:
        event_id = str(run.get("run_id") or "")
        if not event_id or event_id in existing:
            continue
        payload.append(dict(run, kind="event", event_id=event_id,
                            next_action="处理失败复审" if run.get("status") == "failed" else "查看复审结果"))
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in payload)


def pending(study_dir):
    return _SHARED.pending_events(_rows(study_dir))


def deliver_pending(study_dir, sender):
    delivered = 0
    failed = 0
    with StudyRepository(study_dir).transaction("research-watch-delivery") as txn:
        for event in pending(study_dir):
            try:
                receipt = sender(dict(event))
                if not str(receipt or "").strip():
                    raise ValueError("delivery receipt is required")
            except Exception as exc:
                row = _SHARED.delivery_row(
                    event, error="%s: %s" % (type(exc).__name__, str(exc)[:200]),
                    now=datetime.now(timezone.utc).isoformat(timespec="seconds"))
                failed += 1
            else:
                row = _SHARED.delivery_row(
                    event, receipt=receipt,
                    now=datetime.now(timezone.utc).isoformat(timespec="seconds"))
                delivered += 1
            txn.add(OUTBOX_RELATIVE, json.dumps(row, ensure_ascii=False) + "\n", mode="append")
        txn.commit()
    return {"delivered": delivered, "failed": failed,
            "pending": len(pending(study_dir)), "delivery_adapter": "injected"}
