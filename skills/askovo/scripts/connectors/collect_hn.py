#!/usr/bin/env python3
from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any, Dict, List

import common
from common import (
    author_hash,
    base_quality_flags,
    build_url,
    clean_text,
    is_primary_date,
    month_bucket,
    quality_score,
    stable_text_hash,
    utc_now_iso,
    write_jsonl,
)

HN_SEARCH = "https://hn.algolia.com/api/v1/search"
_DEFAULT_REQUEST_JSON = common.request_json


def normalize_hit(hit: Dict[str, Any], query: str, run_id: str | None = None) -> Dict[str, Any] | None:
    text = clean_text(hit.get("comment_text") or hit.get("story_text") or hit.get("title"))
    if len(text) < 20:
        return None
    object_id = str(hit.get("objectID") or "")
    if not object_id:
        return None
    story_id = hit.get("story_id") or hit.get("parent_id")
    story_title = clean_text(hit.get("story_title") or hit.get("title"))
    created_at = hit.get("created_at")
    flags = base_quality_flags(text, created_at)
    score = hit.get("points")
    row = {
        "record_id": f"hn:{object_id}",
        "source_platform": "hackernews",
        "source_channel": story_title or "hn_comment",
        "source_url": f"https://news.ycombinator.com/item?id={object_id}",
        "source_query": query,
        "created_at": created_at,
        "collected_at": utc_now_iso(),
        "author_hash": author_hash(hit.get("author")),
        "text": text,
        "text_hash": stable_text_hash(text),
        "text_excerpt": text[:320],
        "score": score,
        "reply_count": None,
        "parent_id": f"hn_story:{story_id}" if story_id else None,
        "thread_title": story_title,
        "thread_url": f"https://news.ycombinator.com/item?id={story_id}" if story_id else None,
        "product_hint": story_title,
        "source_role": "motivation",
        "sample_bucket": query,
        "month_bucket": month_bucket(created_at),
        "primary_sample_eligible": is_primary_date(created_at),
        "quality_score": quality_score(text, flags, score),
        "sampling_weight": 1.0,
        "quality_flags": flags,
        "source_tier": "official_public_api",
    }
    return common.with_connector_envelope(row, run_id or "hn-standalone", "hackernews-algolia", "1")


def _fetch_hn_page(query: str, *, hits_per_page: int, page: int, after_utc: Any, timeout: int) -> tuple[List[Dict[str, Any]], int]:
    numeric_filters = f"created_at_i>={after_utc}" if after_utc else ""
    acq = common._runtime_acquisition() if common.request_json is _DEFAULT_REQUEST_JSON else None
    if acq is not None and callable(getattr(acq, "fetch_hn_search", None)):
        records = acq.fetch_hn_search(
            query,
            access_basis="hn_algolia_public_api",
            limit=hits_per_page,
            tags="comment",
            page=page,
            numeric_filters=numeric_filters,
            user_agent=common.USER_AGENT,
            timeout=timeout,
        )
        hits: List[Dict[str, Any]] = []
        nb_pages = 0
        for rec in records:
            meta = rec.get("metadata") or {}
            nb_pages = max(nb_pages, int(meta.get("nb_pages") or 0))
            hits.append({
                "objectID": meta.get("object_id") or "",
                "title": meta.get("title") or "",
                "story_title": meta.get("story_title") or "",
                "story_id": meta.get("story_id"),
                "parent_id": meta.get("parent_id"),
                "author": meta.get("author") or "",
                "points": meta.get("points"),
                "created_at": meta.get("created_at") or "",
                "comment_text": meta.get("comment_text") or rec.get("content") or "",
                "story_text": meta.get("story_text") or "",
            })
        return hits, nb_pages
    url = build_url(
        HN_SEARCH,
        {
            "query": query,
            "tags": "comment",
            "hitsPerPage": hits_per_page,
            "page": page,
            "numericFilters": numeric_filters or None,
        },
    )
    payload = common.request_json(url, timeout=timeout, retries=2)
    return list(payload.get("hits", [])), int(payload.get("nbPages") or 0)


def collect(cfg: Dict[str, Any], max_records: int, hits_per_page: int, sleep_s: float, timeout: int,
            run_id: str | None = None, per_query: int | None = None) -> List[Dict[str, Any]]:
    cfg = cfg.get("hacker_news", cfg)
    queries = cfg["queries"]
    after_utc = cfg.get("after_utc")
    effective_per_query = per_query
    if effective_per_query is None and len(queries) > 1:
        effective_per_query = max(1, (max_records + len(queries) - 1) // len(queries))
    rows: List[Dict[str, Any]] = []
    seen = set()

    for query in queries:
        page = 0
        query_count = 0
        while len(rows) < max_records and (effective_per_query is None or query_count < effective_per_query):
            try:
                hits, nb_pages = _fetch_hn_page(
                    query, hits_per_page=hits_per_page, page=page, after_utc=after_utc, timeout=timeout,
                )
            except Exception as exc:
                raise RuntimeError(f"HN query={query!r} page={page} failed: {exc}") from exc
            if not hits:
                break
            for hit in hits:
                row = normalize_hit(hit, query, run_id)
                if not row or row["record_id"] in seen:
                    continue
                seen.add(row["record_id"])
                rows.append(row)
                query_count += 1
                if len(rows) >= max_records or (effective_per_query is not None and query_count >= effective_per_query):
                    break
            page += 1
            if len(rows) and len(rows) % 1000 == 0:
                print(f"progress: {len(rows)} HN rows")
            if page >= nb_pages:
                break
            time.sleep(sleep_s)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect Hacker News comments through the Algolia public API.")
    parser.add_argument("--config", type=Path, required=True, help='JSON: {"queries": [...], "after_utc": 1704067200}')
    parser.add_argument("--max-records", type=int, default=2000)
    parser.add_argument(
        "--per-query",
        type=int,
        default=None,
        help="cap records per query so early queries do not starve later ones (auto-balanced when >1 query)",
    )
    parser.add_argument("--hits-per-page", type=int, default=100)
    parser.add_argument("--sleep", type=float, default=0.25)
    parser.add_argument("--timeout", type=int, default=12)
    parser.add_argument("--user-agent", required=True)
    parser.add_argument("--author-salt", default=None)
    parser.add_argument("--primary-after-utc", type=int, default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--out", type=Path, default=Path("data/raw/hn/hn_comments.jsonl"))
    args = parser.parse_args()

    common.configure(
        user_agent=args.user_agent,
        author_salt=args.author_salt,
        primary_after_utc=args.primary_after_utc,
    )
    out_path = Path(__file__).resolve().parents[1] / args.out
    cfg = common.load_json_config(args.config)
    started_at = common.utc_now_iso()
    run_id = args.run_id or f"hn-{int(time.time())}"
    try:
        rows = collect(
            cfg, args.max_records, args.hits_per_page, args.sleep, args.timeout, run_id,
            per_query=args.per_query,
        )
    except Exception as exc:
        common.write_collection_manifest(
            out_path, run_id=run_id, platform="hackernews", connector_id="hackernews-algolia",
            connector_revision="1", access_basis="official_api", query=str(cfg.get("queries") or ""),
            started_at=started_at, completed_at=common.utc_now_iso(), reached_records=0,
            written_records=0, stop_reason="failed", requested_records=args.max_records,
            errors=[str(exc)])
        raise SystemExit(1) from exc
    count = write_jsonl(out_path, rows, append=True)
    common.write_collection_manifest(
        out_path, run_id=run_id, platform="hackernews", connector_id="hackernews-algolia",
        connector_revision="1", access_basis="official_api", query=str(cfg.get("queries") or ""),
        started_at=started_at, completed_at=common.utc_now_iso(), reached_records=len(rows),
        written_records=count, stop_reason="completed", requested_records=args.max_records)
    print(f"wrote {count} Hacker News records to {out_path}")


if __name__ == "__main__":
    main()
