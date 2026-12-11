"""Askovo package module: ``askovo.collection.queue``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import json
import math
import sqlite3
import threading
import time
import uuid

from askovo.collection.collectors import collect_platform
from askovo.collection.queue_store import QueueStore, _account_quota_store, _account_view, _rate_for


def run_queue(
    study_dir: Path,
    workers: int = 2,
    min_interval: float | None = None,
    lease_seconds: float = 300,
    account: str = "",
    account_policy_path: Path | None = None,
) -> dict[str, Any]:
    if workers < 1:
        raise ValueError("workers must be at least 1")
    if not math.isfinite(lease_seconds) or lease_seconds <= 0:
        raise ValueError("lease_seconds must be a positive finite number")
    if min_interval is not None and (not math.isfinite(min_interval) or min_interval < 0):
        raise ValueError("min_interval must be a non-negative finite number")
    study_dir = study_dir.resolve()
    store = QueueStore(study_dir / "01-sources" / "queue.db")
    store.init()
    summary = {"workers": workers, "leased": 0, "done": 0, "failed": 0, "records": 0}
    lock = threading.Lock()

    def worker(worker_id: str) -> None:
        while True:
            job = store.lease(worker_id, lease_seconds)
            if job is None:
                if not store.has_work():
                    return
                time.sleep(0.5)
                continue
            with lock:
                summary["leased"] += 1
            stop_heartbeat = threading.Event()
            lease_lost = threading.Event()

            def heartbeat() -> None:
                while not stop_heartbeat.wait(max(0.1, lease_seconds / 3)):
                    try:
                        if not store.renew(job["id"], worker_id, lease_seconds):
                            lease_lost.set()
                            return
                    except sqlite3.Error:
                        lease_lost.set()
                        return

            heartbeat_thread = threading.Thread(target=heartbeat, daemon=True)
            heartbeat_thread.start()
            try:
                account_view = _account_view(
                    job["platform"], account, account_policy_path,
                )
                daily_wait = (_account_quota_store(account_policy_path).acquire_daily(
                    job["platform"], account_view["account_id"] or account,
                    account_view["daily_cap"],
                ) if account_view["daily_cap"] is not None else 0.0)
                if daily_wait > 0:
                    time.sleep(daily_wait)
                if lease_lost.is_set():
                    return
                wait = store.acquire_rate(job["platform"], _rate_for(job["platform"], min_interval))
                if wait > 0:
                    time.sleep(wait)
                if lease_lost.is_set():
                    return
                result = collect_platform(
                    study_dir,
                    job["platform"],
                    job["query"],
                    limit=int(job["limit_n"]),
                    fixture=Path(job["fixture"]) if job["fixture"] else None,
                    run_id=f"job-{job['id']}-attempt-{job['attempts']}",
                    cdp_url=job["cdp_url"],
                    url=job["url"],
                    ack_terms=bool(job["ack_terms"]),
                    lease_valid=lambda: not lease_lost.is_set(),
                    account=account,
                    account_policy_path=account_policy_path,
                    quota_reserved=True,
                )
                status = result.get("status")
                if status == "lease_lost":
                    return
                if status == "collected":
                    records = int(result.get("records", 0))
                    if store.complete(job["id"], records, worker_id):
                        with lock:
                            summary["done"] += 1
                            summary["records"] += records
                else:
                    recorded = store.fail(
                        job["id"], json.dumps(result, ensure_ascii=False), int(job["attempts"]),
                        worker_id, int(job["max_attempts"]),
                    )
                    if recorded:
                        with lock:
                            summary["failed"] += 1
            except Exception as exc:  # keep the queue alive; record the failure
                recorded = store.fail(
                    job["id"], f"{type(exc).__name__}: {exc}", int(job["attempts"]),
                    worker_id, int(job["max_attempts"]),
                )
                if recorded:
                    with lock:
                        summary["failed"] += 1
            finally:
                stop_heartbeat.set()
                heartbeat_thread.join(timeout=1)

    run_id = uuid.uuid4().hex[:12]
    threads = [
        threading.Thread(target=worker, args=(f"{run_id}-worker-{index+1}",), daemon=False)
        for index in range(max(1, workers))
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    summary["status"] = store.status()
    return summary


def queue_add(
    study_dir: Path,
    platform: str,
    query: str,
    limit: int = 100,
    fixture: Path | None = None,
    cdp_url: str | None = None,
    url: str | None = None,
    ack_terms: bool = False,
    max_attempts: int = 3,
) -> dict[str, Any]:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive integer")
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
        raise ValueError("max_attempts must be a positive integer")
    store = QueueStore(study_dir.resolve() / "01-sources" / "queue.db")
    store.init()
    job_id = store.add(platform, query, limit, fixture, cdp_url, url, ack_terms, max_attempts)
    return {"status": "queued", "job_id": job_id, "db": str(store.db_path)}
