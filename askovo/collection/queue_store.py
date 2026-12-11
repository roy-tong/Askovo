"""Askovo package module: ``askovo.collection.queue_store``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
from datetime import datetime
import sqlite3
import time
from datetime import timezone
import uuid

from askovo.core.paths import now


QUEUE_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    platform TEXT NOT NULL,
    query TEXT NOT NULL,
    limit_n INTEGER NOT NULL DEFAULT 100,
    fixture TEXT,
    cdp_url TEXT,
    url TEXT,
    ack_terms INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    next_at REAL NOT NULL DEFAULT 0,
    lease_until REAL NOT NULL DEFAULT 0,
    worker_id TEXT,
    last_error TEXT,
    record_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_status_next ON jobs(status, next_at);
CREATE TABLE IF NOT EXISTS rate_state (
    platform TEXT PRIMARY KEY,
    next_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS account_quota_state (
    platform TEXT NOT NULL,
    account TEXT NOT NULL,
    day TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(platform, account)
);
"""


class QueueStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def init(self) -> None:
        with self._connect() as conn:
            conn.executescript(QUEUE_SCHEMA)

    def add(
        self,
        platform: str,
        query: str,
        limit: int = 100,
        fixture: Path | None = None,
        cdp_url: str | None = None,
        url: str | None = None,
        ack_terms: bool = False,
        max_attempts: int = 3,
    ) -> str:
        job_id = uuid.uuid4().hex[:12]
        stamp = now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO jobs (id, platform, query, limit_n, fixture, cdp_url, url, ack_terms, max_attempts, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    job_id, platform, query, limit,
                    str(fixture) if fixture else None,
                    cdp_url, url, 1 if ack_terms else 0, max_attempts, stamp, stamp,
                ),
            )
        return job_id

    def lease(self, worker_id: str, lease_seconds: float = 300) -> dict[str, Any] | None:
        now_ts = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT * FROM jobs WHERE "
                    "(status IN ('pending','retry') AND next_at <= ?) "
                    "OR (status = 'running' AND lease_until < ?) "
                    "ORDER BY created_at LIMIT 1",
                    (now_ts, now_ts),
                ).fetchone()
                if row is None:
                    conn.execute("COMMIT")
                    return None
                conn.execute(
                    "UPDATE jobs SET status='running', worker_id=?, lease_until=?, attempts=attempts+1, updated_at=? WHERE id=?",
                    (worker_id, now_ts + lease_seconds, now(), row["id"]),
                )
                conn.execute("COMMIT")
                result = dict(row)
                result["attempts"] = int(result["attempts"]) + 1
                return result
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def renew(self, job_id: str, worker_id: str, lease_seconds: float) -> bool:
        now_ts = time.time()
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE jobs SET lease_until=?, updated_at=? "
                "WHERE id=? AND status='running' AND worker_id=? AND lease_until>?",
                (now_ts + lease_seconds, now(), job_id, worker_id, now_ts),
            )
            return cursor.rowcount == 1

    def complete(self, job_id: str, records: int, worker_id: str) -> bool:
        now_ts = time.time()
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE jobs SET status='done', record_count=?, lease_until=0, worker_id=NULL, updated_at=? "
                "WHERE id=? AND status='running' AND worker_id=? AND lease_until>?",
                (records, now(), job_id, worker_id, now_ts),
            )
            return cursor.rowcount == 1

    def fail(self, job_id: str, error: str, attempts: int, worker_id: str, max_attempts: int = 3) -> bool:
        stamp = now()
        now_ts = time.time()
        with self._connect() as conn:
            if attempts >= max_attempts:
                cursor = conn.execute(
                    "UPDATE jobs SET status='failed', last_error=?, lease_until=0, worker_id=NULL, updated_at=? "
                    "WHERE id=? AND status='running' AND worker_id=? AND lease_until>?",
                    (error[:2000], stamp, job_id, worker_id, now_ts),
                )
            else:
                delay = min(300, 5 * (2 ** max(0, attempts - 1)))
                cursor = conn.execute(
                    "UPDATE jobs SET status='retry', last_error=?, next_at=?, lease_until=0, worker_id=NULL, updated_at=? "
                    "WHERE id=? AND status='running' AND worker_id=? AND lease_until>?",
                    (error[:2000], now_ts + delay, stamp, job_id, worker_id, now_ts),
                )
            return cursor.rowcount == 1

    def retry_failed(self) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE jobs SET status='pending', attempts=0, next_at=0, last_error=NULL, updated_at=? WHERE status='failed'",
                (now(),),
            )
            return int(cursor.rowcount or 0)

    def acquire_rate(self, platform: str, min_interval: float) -> float:
        if min_interval <= 0:
            return 0.0
        now_ts = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT next_at FROM rate_state WHERE platform=?", (platform,)).fetchone()
                slot = now_ts if row is None else max(now_ts, float(row["next_at"]))
                wait = slot - now_ts
                if row is None:
                    conn.execute(
                        "INSERT INTO rate_state (platform, next_at) VALUES (?, ?)",
                        (platform, slot + min_interval),
                    )
                else:
                    conn.execute(
                        "UPDATE rate_state SET next_at=? WHERE platform=?",
                        (slot + min_interval, platform),
                    )
                conn.execute("COMMIT")
                return wait
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def acquire_daily(self, platform: str, account: str, daily_cap: int | None) -> float:
        """Atomically reserve one collection request in this account's UTC day."""
        if daily_cap is None:
            return 0.0
        if type(daily_cap) is not int or daily_cap < 0:
            raise ValueError("daily_cap must be a non-negative integer")
        now_ts = time.time()
        day = datetime.fromtimestamp(now_ts, tz=timezone.utc).date().isoformat()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT day, count FROM account_quota_state WHERE platform=? AND account=?",
                    (platform, account),
                ).fetchone()
                count = int(row["count"]) if row is not None and row["day"] == day else 0
                if count >= daily_cap:
                    moment = datetime.fromtimestamp(now_ts, tz=timezone.utc)
                    tomorrow = datetime.fromtimestamp(now_ts + 86400, tz=timezone.utc).date()
                    reset = datetime.combine(
                        tomorrow, datetime.min.time(), tzinfo=timezone.utc,
                    )
                    conn.execute("COMMIT")
                    return max(0.0, reset.timestamp() - moment.timestamp())
                if row is None:
                    conn.execute(
                        "INSERT INTO account_quota_state(platform, account, day, count) "
                        "VALUES (?, ?, ?, 1)", (platform, account, day),
                    )
                else:
                    conn.execute(
                        "UPDATE account_quota_state SET day=?, count=? "
                        "WHERE platform=? AND account=?",
                        (day, count + 1, platform, account),
                    )
                conn.execute("COMMIT")
                return 0.0
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def has_work(self) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM jobs WHERE status IN ('pending','retry','running')"
            ).fetchone()
            return bool(row and row["n"])

    def status(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, platform, COUNT(*) AS n, SUM(record_count) AS records FROM jobs GROUP BY status, platform ORDER BY status, platform"
            ).fetchall()
            recent = conn.execute(
                "SELECT id, platform, status, attempts, last_error, updated_at FROM jobs WHERE last_error IS NOT NULL ORDER BY updated_at DESC LIMIT 5"
            ).fetchall()
        return {
            "db": str(self.db_path),
            "counts": [dict(row) for row in rows],
            "recent_errors": [dict(row) for row in recent],
            "has_work": self.has_work(),
        }


DEFAULT_RATE_SECONDS = {"github": 6.0, "reddit": 2.0}


def _rate_for(platform: str, override: float | None) -> float:
    if override is not None:
        return override
    return DEFAULT_RATE_SECONDS.get(platform, 5.0)


def _account_view(
    platform: str,
    account: str = "",
    policy_path: Path | None = None,
) -> dict[str, Any]:
    from connectors import account_policy
    return account_policy.view_for(
        platform, "collect", account, path=policy_path,
    )


def _account_quota_store(policy_path: Path | None = None) -> QueueStore:
    from connectors import account_policy
    store = QueueStore(account_policy.quota_db_path(policy_path))
    store.init()
    return store
