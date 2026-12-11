"""Askovo package module: ``askovo.collection.storage``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
import uuid
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None

from askovo.core.paths import load_json, now
from askovo.evidence.ingest import (
    _hash_author,
    _raw_author,
    _raw_created_at,
    _raw_source_url,
    _raw_text,
)


def _run_id(platform: str, token: str | None = None) -> str:
    suffix = token or uuid.uuid4().hex[:6]
    return f"{platform}-{datetime.now().strftime('%Y%m%dT%H%M%S')}-{suffix}"


def _normalize_platform_record(raw: dict[str, Any], platform: str, run_id: str, query: str) -> dict[str, Any]:
    text = _raw_text(raw)
    title = str(raw.get("title") or "")
    created_at = _raw_created_at(raw)
    source_url = _raw_source_url(raw)
    record_id = str(raw.get("record_id") or raw.get("id") or raw.get("source_record_id") or "")
    if not record_id:
        # title-only 可以没有正文，但不能把 title 写进 text；用 URL/标题/run_id 稳定去重。
        record_id = source_url or hashlib.sha256((text or title or run_id).encode()).hexdigest()[:16]
    if not record_id.startswith(platform + ":"):
        record_id = f"{platform}:{record_id}"
    record = {
        "record_id": record_id,
        "platform": platform,
        "source_platform": platform,
        "source_url": source_url,
        "source_channel": str(raw.get("source_channel") or raw.get("subreddit") or ""),
        "source_content_type": str(raw.get("source_content_type") or raw.get("content_type") or "unknown"),
        "parent_id": raw.get("parent_id"),
        "thread_id": raw.get("thread_id"),
        "author_hash": str(raw.get("author_hash") or _hash_author(_raw_author(raw))),
        "created_at": created_at,
        "date_precision": str(raw.get("date_precision") or "unknown"),
        "title": title,
        "text": text,
        "rating": raw.get("rating"),
        "context": str(raw.get("context") or ""),
        "query": query,
        "run_id": run_id,
        "collected_at": now(),
        "source_family": platform,
        "evidence_form": str(raw.get("evidence_form") or "self_report"),
        "claim_type": str(raw.get("claim_type") or "need"),
        "language": str(raw.get("language") or "unknown"),
        "normalized_text_hash": "sha256:" + hashlib.sha256((text or record_id).encode("utf-8")).hexdigest(),
    }
    if platform == "youtube":
        source_url = record["source_url"]
        video_id = str(raw.get("youtube_video_id") or
                       urllib.parse.parse_qs(urllib.parse.urlparse(source_url).query).get("v", [""])[0])
        item_id = str(raw.get("youtube_item_id") or raw.get("id") or record.get("record_id") or "")
        source_type = record["source_content_type"]
        content_type = str(raw.get("youtube_content_type") or (
            ("reply" if raw.get("parent_id") else "top_level_comment")
            if source_type == "comment" else source_type))
        record.update({
            "youtube_video_id": video_id,
            "youtube_item_id": item_id,
            "youtube_content_type": content_type,
            "comment_thread_id": str(raw.get("comment_thread_id") or raw.get("thread_id") or
                                      (item_id if content_type in {"top_level_comment", "reply"} else "")),
            "source_query": str(raw.get("source_query") or query),
            "source_order": raw.get("source_order"),
            "last_verified_at": str(raw.get("last_verified_at") or record["collected_at"]),
            "refresh_due_at": str(raw.get("refresh_due_at") or ""),
            "content_status": str(raw.get("content_status") or "present"),
        })
    return record


@contextmanager
def _locked_file(lock_path: Path):
    """Cross-process lock for append-only normalized/evidence files."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+")
    try:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def _write_run(
    study_dir: Path,
    platform: str,
    run_id: str,
    records: list[dict[str, Any]],
    manifest: dict[str, Any],
    raw_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    manifest = dict(manifest)
    source_rows = list(raw_records) if raw_records is not None else list(records)
    try:
        study = load_json(study_dir / "study.json")
    except (OSError, json.JSONDecodeError):
        study = {}
    manifest["study_id"] = str(manifest.get("study_id") or (study.get("study_id") if isinstance(study, dict) else "") or "")
    adapters = study.get("source_adapters", {}) if isinstance(study, dict) else {}
    adapter = adapters.get(platform, {}) if isinstance(adapters, dict) else {}
    if not isinstance(adapter, dict):
        adapter = {}
    for field_name in (
        "connector_id", "connector_repo", "connector_revision", "connector_license",
        "terms_reviewed_at", "data_rights_reviewed_at", "data_rights_basis", "retention_rule",
    ):
        manifest.setdefault(field_name, adapter.get(field_name) or "")
    if not manifest.get("data_rights_basis"):
        manifest["data_rights_basis"] = "See the approved study design; CLI does not verify platform terms"
    connector_id = str(manifest.get("connector_id") or "unknown")
    connector_revision = str(manifest.get("connector_revision") or "unknown")

    raw_dir = study_dir / "02-data" / "raw" / platform
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / f"{run_id}.jsonl"
    manifest_path = study_dir / "01-sources" / "manifests" / f"{run_id}.json"
    if raw_path.exists() or manifest_path.exists():
        raise FileExistsError(f"collection run already exists: {run_id}")
    with raw_path.open("x", encoding="utf-8") as handle:
        for index, raw in enumerate(source_rows):
            normalized = records[index] if index < len(records) else {}
            text = str(raw.get("text") or raw.get("body") or raw.get("selftext") or raw.get("content") or normalized.get("text") or "")
            envelope = {
                "collection_run_id": run_id,
                "connector_id": connector_id,
                "connector_revision": connector_revision,
                "source_platform": platform,
                "source_record_id": str(raw.get("record_id") or raw.get("id") or normalized.get("record_id") or ""),
                "source_parent_id": raw.get("parent_id"),
                "source_url": str(raw.get("source_url") or raw.get("url") or raw.get("html_url") or normalized.get("source_url") or ""),
                "source_channel": str(raw.get("source_channel") or raw.get("subreddit") or ""),
                "source_content_type": str(raw.get("source_content_type") or raw.get("content_type") or "unknown"),
                "created_at": str(raw.get("created_at") or normalized.get("created_at") or ""),
                "collected_at": str(raw.get("collected_at") or now()),
                "content_status": str(raw.get("content_status") or "present"),
                "text": text,
                "source_fields": raw,
            }
            handle.write(json.dumps(envelope, ensure_ascii=False) + "\n")

    normalized_path = study_dir / "02-data" / "normalized.jsonl"
    added = 0
    dropped = {"duplicate_id": 0, "duplicate_text": 0, "id_conflicts": 0}
    conflicts: list[str] = []
    with _locked_file(normalized_path.with_suffix(".lock")):
        existing_ids: dict[str, str] = {}
        existing_hashes: set[str] = set()
        if normalized_path.is_file():
            for line in normalized_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(item, dict):
                    continue
                item_platform = str(item.get("platform") or item.get("source_family") or "unknown")
                item_id = str(item.get("record_id") or "")
                item_hash = str(item.get("normalized_text_hash") or "")
                if item_id:
                    existing_ids[f"{item_platform}:{item_id}"] = item_hash
                if item_hash:
                    existing_hashes.add(f"{item_platform}:{item_hash}")
        with normalized_path.open("a", encoding="utf-8") as handle:
            for record in records:
                record_id = str(record["record_id"])
                text_hash = str(record.get("normalized_text_hash") or "")
                id_key = f"{platform}:{record_id}"
                hash_key = f"{platform}:{text_hash}"
                if id_key in existing_ids:
                    if existing_ids[id_key] != text_hash:
                        dropped["id_conflicts"] += 1
                        conflicts.append(record_id)
                    else:
                        dropped["duplicate_id"] += 1
                    continue
                if text_hash and hash_key in existing_hashes:
                    dropped["duplicate_text"] += 1
                    continue
                record["collection_run_id"] = run_id
                record["connector_id"] = connector_id
                record["connector_revision"] = connector_revision
                record["source_ref"] = str(record.get("source_ref") or record.get("source_url") or "")
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                existing_ids[id_key] = text_hash
                if text_hash:
                    existing_hashes.add(hash_key)
                added += 1

    requested = manifest.get("requested_records", manifest.get("requested", 0))
    for legacy_name in ("requested", "reached", "written"):
        manifest.pop(legacy_name, None)
    previous_dropped = manifest.get("blocked_or_dropped", {})
    blocked_or_dropped = dict(previous_dropped) if isinstance(previous_dropped, dict) else {}
    blocked_or_dropped.update(dropped)
    warnings = list(manifest.get("warnings") or [])
    if conflicts:
        warnings.append("same platform record id with different content: " + ", ".join(conflicts[:20]))
    manifest.update({
        "collection_run_id": run_id,
        "run_id": run_id,
        "requested_records": requested,
        "reached_records": len(source_rows),
        "written_records": added,
        "blocked_or_dropped": blocked_or_dropped,
        "warnings": warnings,
        "stop_reason": manifest.get("stop_reason") or "completed",
        "requested_at": manifest.get("requested_at") or manifest.get("started_at") or now(),
        "completed_at": manifest.get("completed_at") or now(),
        "raw_file": str(raw_path),
    })
    manifest_dir = study_dir / "01-sources" / "manifests"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    with manifest_path.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return {
        "run_id": run_id,
        "raw_file": str(raw_path),
        "normalized_added": added,
        "id_conflicts": dropped["id_conflicts"],
        "manifest": str(manifest_path),
    }


def _collection_scope_failure(study_dir: Path, platform: str, *, fixture: bool = False) -> dict[str, Any] | None:
    study = load_json(study_dir / "study.json")
    scope = study.get("scope", {}) if isinstance(study, dict) else {}
    allowed_sources = scope.get("allowed_sources", []) if isinstance(scope, dict) else []
    if not isinstance(allowed_sources, list) or platform not in allowed_sources:
        return {"status": "scope_blocked", "platform": platform,
                "reason": "platform is not listed in study.scope.allowed_sources"}
    if fixture:
        # 授权离线导出不需要 live adapter；enabled=false 只阻断真实在线采集。
        return None
    adapters = study.get("source_adapters", {}) if isinstance(study, dict) else {}
    adapter = adapters.get(platform) if isinstance(adapters, dict) else None
    if isinstance(adapter, dict) and adapter.get("enabled") is False:
        # 只有显式 enabled=false 才是禁用；缺省配置、fixture 和 CDP 都按原路线放行。
        return {"status": "adapter_disabled", "platform": platform,
                "reason": "live collection requires an enabled platform adapter in study.json"}
    return None
