"""Askovo package module: ``askovo.collection.collectors``."""
from __future__ import annotations

from typing import Any
from typing import Callable
from pathlib import Path
import base64
import csv
from datetime import datetime
import json
import os
import shlex
import time
from datetime import timezone
import urllib.error
import urllib.parse
import urllib.request

from askovo.collection.cdp_capture import collect_cdp
from askovo.collection.cdp_transport import CDP_TARGET_HOSTS
from askovo.collection.public_collectors import (
    PLATFORM_PUBLIC_DOMAINS,
    collect_bluesky,
    collect_public_web,
    collect_reddit_keyless,
    collect_stackexchange,
    collect_v2ex,
    collect_x_official_api,
)
from askovo.collection.queue_store import _account_quota_store, _account_view
from askovo.collection.storage import _collection_scope_failure, _normalize_platform_record, _run_id, _write_run
from askovo.core.catalog import platform_index
from askovo.core.paths import VERSION, load_json, now, platform_review_expired


def _fetch_api_json(url: str, *, headers: dict[str, str], source: str, access_basis: str, timeout: int = 30) -> Any:
    try:
        import shared_capabilities

        acq = shared_capabilities.runtime_module("acquisition")
        if acq is not None and callable(getattr(acq, "fetch_json", None)):
            req_headers = dict(headers)
            ua = req_headers.pop("User-Agent", "askovo/2.0")
            acquired = acq.fetch_json(
                url,
                access_basis=access_basis,
                source=source,
                headers=req_headers,
                user_agent=ua,
                opener=urllib.request.urlopen,
                timeout=timeout,
            )
            return acquired["metadata"]["value"]
    except ImportError:
        pass
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _collect_github(query: str, limit: int, kind: str = "issues") -> list[dict[str, Any]]:
    token = __import__("os").environ.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "askovo/2.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    endpoint = "issues" if kind == "issues" else "repositories"
    records: list[dict[str, Any]] = []
    page = 1
    while len(records) < limit and page <= 10:
        per_page = min(100, limit - len(records))
        params = urllib.parse.urlencode({"q": query, "per_page": per_page, "page": page, "sort": "created", "order": "desc"})
        url = f"https://api.github.com/search/{endpoint}?{params}"
        try:
            payload = _fetch_api_json(
                url, headers=headers, source="github", access_basis="github_official_rest_api", timeout=30,
            )
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                raise RuntimeError("GitHub rate limit or permission denied; set GITHUB_TOKEN or reduce request volume") from exc
            raise
        items = payload.get("items", [])
        if not items:
            break
        for item in items:
            records.append(
                {
                    "id": f"github:{item.get('id')}",
                    "title": item.get("title") or item.get("full_name") or "",
                    "text": item.get("body") or item.get("description") or "",
                    "url": item.get("html_url") or "",
                    "author": (item.get("user") or {}).get("login") or (item.get("owner") or {}).get("login") or "",
                    "created_at": item.get("created_at") or "",
                    "context": item.get("repository_url") or item.get("full_name") or "",
                    "claim_type": "need",
                    "evidence_form": "self_report",
                }
            )
            if len(records) >= limit:
                break
        page += 1
    return records


def _collect_reddit(query: str, limit: int) -> list[dict[str, Any]]:
    import base64
    import os

    client_id = os.environ.get("ASKOVO_REDDIT_CLIENT_ID")
    client_secret = os.environ.get("ASKOVO_REDDIT_CLIENT_SECRET")
    user_agent = os.environ.get("ASKOVO_REDDIT_USER_AGENT", "askovo/2.0")
    if not client_id or not client_secret:
        records, _, warnings = collect_reddit_keyless(query, limit)
        if records:
            return records
        detail = "; ".join(warnings) if warnings else "no keyless route returned records"
        raise RuntimeError(
            "Reddit OAuth credentials (ASKOVO_REDDIT_CLIENT_ID/SECRET) not set and keyless "
            f"public fallback failed ({detail}); rerun with `--fallback-public` for public web search index"
        )
    auth = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    token_request = urllib.request.Request(
        "https://www.reddit.com/api/v1/access_token",
        data=urllib.parse.urlencode({"grant_type": "client_credentials"}).encode(),
        headers={"Authorization": f"Basic {auth}", "User-Agent": user_agent},
    )
    with urllib.request.urlopen(token_request, timeout=30) as response:
        token = json.loads(response.read().decode()).get("access_token")
    if not token:
        raise RuntimeError("Reddit token request returned no access_token")
    records: list[dict[str, Any]] = []
    after = ""
    while len(records) < limit:
        params = {"q": query, "limit": min(100, limit - len(records)), "sort": "relevance", "t": "year", "raw_json": 1}
        if after:
            params["after"] = after
        payload = _fetch_api_json(
            "https://oauth.reddit.com/search?" + urllib.parse.urlencode(params),
            headers={"Authorization": f"Bearer {token}", "User-Agent": user_agent},
            source="reddit",
            access_basis="reddit_official_oauth_api",
            timeout=30,
        )
        children = (payload.get("data") or {}).get("children") or []
        if not children:
            break
        for child in children:
            item = child.get("data") or {}
            records.append(
                {
                    "id": f"reddit:{item.get('id')}",
                    "title": item.get("title") or "",
                    "text": item.get("selftext") or "",
                    "url": "https://www.reddit.com" + str(item.get("permalink") or ""),
                    "author": item.get("author") or "",
                    "created_at": datetime.fromtimestamp(float(item.get("created_utc") or 0), tz=timezone.utc).isoformat() if item.get("created_utc") else "",
                    "context": item.get("subreddit") or "",
                    "claim_type": "need",
                    "evidence_form": "self_report",
                }
            )
            if len(records) >= limit:
                break
        after = (payload.get("data") or {}).get("after") or ""
        if not after:
            break
    return records


def _collect_youtube(query: str, limit: int) -> list[dict[str, Any]]:
    from connectors import collect_youtube_innertube as collector

    records: list[dict[str, Any]] = []
    for video_id in collector.search_videos(query, min(4, limit)):
        payload = collector.post("next", dict(collector.CTX, videoId=video_id))
        meta = collector.video_meta(payload)
        token = collector.comment_token(payload)
        pages = 0
        while token and len(records) < limit and pages < 40:
            page = collector.post("next", dict(collector.CTX, continuation=token))
            pages += 1
            for comment in collector.parse_comments(page):
                if len(records) >= limit:
                    break
                if not comment.get("text") or not comment.get("id"):
                    continue
                records.append({
                    "id": f"youtube:{comment['id']}",
                    "title": meta.get("title", ""),
                    "text": comment["text"],
                    "url": f"https://youtu.be/{video_id}",
                    "author": comment.get("author") or "",
                    "created_at": collector.approx_time(comment.get("time_text"), time.time()) or "",
                    "context": meta.get("channel", ""),
                    "source_channel": meta.get("channel", ""),
                    "source_content_type": "comment",
                    "thread_id": video_id,
                    "youtube_video_id": video_id,
                    "youtube_item_id": comment["id"],
                    "date_precision": "approximate",
                    "claim_type": "need",
                    "evidence_form": "self_report",
                })
            token = collector.next_page_token(page)
            time.sleep(1.2)
    return records


def _collect_hn(query: str, limit: int) -> list[dict[str, Any]]:
    from connectors import collect_hn as collector

    rows = collector.collect({"queries": [query]}, limit, 100, 0.25, 12)
    return [{
        "id": row["record_id"],
        "title": row.get("thread_title", ""),
        "text": row["text"],
        "url": row["source_url"],
        "author": "",
        "created_at": row.get("created_at", ""),
        "context": row.get("source_channel", ""),
        "source_channel": row.get("source_channel", ""),
        "source_content_type": "comment",
        "parent_id": row.get("parent_id"),
        "claim_type": "need",
        "evidence_form": "self_report",
    } for row in rows]


def _procurement_preflight(study_dir: Path, platform: str,
                           entry: dict[str, Any]) -> dict[str, Any] | None:
    """Stop routes whose live access requires the user to buy/license a service.

    An authorized local fixture bypasses this preflight because no provider is
    selected. Askovo never purchases a tier, provider, credits, or subscription.
    """
    access_modes = {str(item) for item in entry.get("access_modes", [])}
    paid_api = str(entry.get("auth") or "") == "oauth_paid"
    licensed_provider = "licensed_provider" in access_modes
    if not paid_api and not licensed_provider:
        return None
    import_command = (
        f"askovo import {study_dir} <authorized-export.jsonl> "
        f"--source-family {platform} --evidence-level E1"
    )
    alternatives = [
        {"route": "public_search_fallback",
         "command": (
             f"askovo collect {study_dir} --platform {platform} "
             f"--query \"<QUERY>\" --fallback-public"
         ),
         "note": "discovery-grade publicly indexed search snippets; no paid API key required",
         "requires_procurement": False},
        {"route": "authorized_export_or_paste", "command": import_command,
         "requires_procurement": False},
        {"route": "local_screenshot_transcription",
         "action": "transcribe a screenshot you are authorized to use, import the text, "
                   "and have a named human assign its evidence level; OCR itself assigns none",
         "requires_procurement": False},
    ]
    if entry.get("cdp") and platform in CDP_TARGET_HOSTS:
        alternatives.insert(0, {
            "route": "authorized_visible_page_cdp",
            "setup": f"askovo browser launch --open-platforms {platform}",
            "command": f"askovo capture page {study_dir} --url <approved-visible-url> --ack-terms --ocr",
            "then": "askovo capture accept ... --by NAME --evidence-level E0|E1|E2",
            "requires_procurement": False,
        })
    service = "the official paid API tier" if paid_api else "a licensed data provider"
    return {
        "status": "blocked",
        # C-01 §3 registry vocabulary for the machine-readable reason; the
        # delivery-contract terminal state (BLOCKED_USER_INPUT) travels in its
        # own field so the frozen ten-code registry stays intact.
        "reason_code": "INPUT_REQUIRED",
        "blocked_reason_code": "INPUT_REQUIRED",
        "terminal_state": "BLOCKED_USER_INPUT",
        "platform": platform,
        "reason": f"live {platform} collection selects {service}; user input/procurement is required",
        "requires_procurement": True,
        "user_action": (
            f"Use an authorized export/local paste, or arrange access to {service} yourself. "
            "Askovo cannot buy it or confirm eligibility for you."),
        "transaction_executed": False,
        "alternative_routes": alternatives,
    }


def collect_platform(
    study_dir: Path,
    platform: str,
    query: str,
    limit: int = 100,
    dry_run: bool = False,
    fixture: Path | None = None,
    run_id: str | None = None,
    cdp_url: str | None = None,
    url: str | None = None,
    ack_terms: bool = False,
    lease_valid: Callable[[], bool] | None = None,
    attach_existing: bool = False,
    account: str = "",
    account_policy_path: Path | None = None,
    quota_reserved: bool = False,
    fallback_public: bool = False,
    site: str = "",
) -> dict[str, Any]:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive integer")
    study_dir = study_dir.resolve()
    if not (study_dir / "study.json").is_file():
        raise ValueError(f"missing study.json under {study_dir}; run `askovo do` first")
    platforms = platform_index()
    if platform not in platforms:
        raise ValueError(f"unknown platform {platform!r}; choose from: {', '.join(sorted(platforms))}")
    entry = platforms[platform]
    if entry.get("decision") == "blocked" and not fixture and not fallback_public:
        return {
            "status": "blocked",
            "platform": platform,
            "reason": entry.get("notes", "blocked by platform policy"),
            "alternatives": [item["id"] for item in platform_index().values() if item.get("decision") == "supported"][:8],
            "fallback_hint": (
                f"Direct scraping of {platform} stays blocked. To collect publicly indexed "
                f"search snippets (discovery-grade) without halting the study, rerun with `--fallback-public` "
                f"or collect from `public_web`, `bluesky`, `stackexchange`, `v2ex`, `hackernews`, or `github`."
            ),
        }
    has_x_token = platform == "x" and bool(os.environ.get("X_BEARER_TOKEN", "").strip())
    if fixture is None and not cdp_url and not fallback_public and not has_x_token:
        procurement_block = _procurement_preflight(study_dir, platform, entry)
        if procurement_block is not None:
            return procurement_block
    run_id = run_id or _run_id(platform)
    account_view = _account_view(platform, account, account_policy_path)
    review_expired = platform_review_expired(platform)
    review_warnings: list[str] = []
    if review_expired:
        review_warnings.append(
            "platform policy review is expired; collection continues on the authorized "
            "route at a reduced cadence while the registry re-review is scheduled"
        )
    plan = {
        "platform": platform,
        "query": query,
        "limit": limit,
        "adapter": entry.get("adapter", "none"),
        "access_modes": entry.get("access_modes", []),
        "auth": entry.get("auth", "none"),
        "decision": entry.get("decision"),
        "run_id": run_id,
        "dry_run": dry_run,
        "account": account_view,
        "review_status": "expired" if review_expired else "current",
        "warnings": review_warnings,
    }
    if cdp_url:
        plan["transport"] = "cdp"
        plan["adapter"] = "cdp"
        plan["url"] = url
        plan["ack_terms"] = ack_terms
        plan["attach_existing"] = attach_existing
    if dry_run:
        next_command = (
            f"askovo collect {study_dir} --platform {platform} --query {query!r} --limit {limit}"
        )
        if account:
            next_command += f" --account {shlex.quote(str(account))}"
        if account_policy_path:
            next_command += f" --account-policy {shlex.quote(str(account_policy_path))}"
        if cdp_url:
            next_command += f" --cdp-url {cdp_url} --url {str(url or '')!r}"
            if ack_terms:
                next_command += " --ack-terms"
            if attach_existing:
                next_command += " --attach-existing"
        return {"status": "planned", **plan, "next": next_command}
    scope_failure = _collection_scope_failure(study_dir, platform, fixture=fixture is not None)
    if scope_failure is not None and fallback_public:
        # Allow fallback_public when either the requested platform OR public_web is in allowed_sources.
        alt_scope = _collection_scope_failure(study_dir, "public_web", fixture=False)
        if alt_scope is None:
            scope_failure = None
    if scope_failure is not None:
        return scope_failure
    study = load_json(study_dir / "study.json")
    adapters = study.get("source_adapters", {}) if isinstance(study, dict) else {}
    adapter = adapters.get(platform) if isinstance(adapters, dict) else None
    adapter_disabled = not isinstance(adapter, dict) or not adapter.get("enabled", False)
    if adapter_disabled and fallback_public:
        pub_adapter = adapters.get("public_web") if isinstance(adapters, dict) else None
        if isinstance(pub_adapter, dict) and pub_adapter.get("enabled", False):
            adapter_disabled = False
    if adapter_disabled and (fixture is None or adapter is not None):
        return {
            "status": "adapter_disabled",
            "platform": platform,
            "reason": "live collection requires an enabled platform adapter in study.json",
        }
    if lease_valid is not None and not lease_valid():
        return {"status": "lease_lost", "platform": platform, "reason": "queue lease is no longer owned by this worker"}
    daily_cap = account_view.get("daily_cap")
    if not quota_reserved and daily_cap is not None:
        quota_store = _account_quota_store(account_policy_path)
        wait = quota_store.acquire_daily(
            platform, account_view["account_id"] or account, daily_cap,
        )
        if wait > 0:
            return {
                "status": "quota_exhausted", "reason": "daily_cap",
                "platform": platform, "action": "collect",
                "account": account_view, "retry_after_seconds": round(wait, 3),
                "reset": "UTC next day",
            }
    started_at = now()
    fallback_used = False
    actual_access_basis = ""
    fallback_warnings: list[str] = []

    def _run_public_fallback(reason_msg: str) -> list[dict[str, Any]]:
        nonlocal fallback_used, actual_access_basis
        fallback_used = True
        actual_access_basis = "public_web_search_index"
        domain_filter = site or PLATFORM_PUBLIC_DOMAINS.get(platform, "")
        fallback_warnings.append(
            f"Fell back to public web search index ({domain_filter or 'open web'}) because {reason_msg}. "
            "Records are discovery-grade publicly indexed snippets; direct platform access was not bypassed."
        )
        return collect_public_web(query, limit=limit, site_domain=domain_filter)

    if cdp_url:
        cdp_res = collect_cdp(
            study_dir, platform, query, url or "", cdp_url, ack_terms, limit,
            run_id=run_id, lease_valid=lease_valid, attach_existing=attach_existing,
        )
        if cdp_res.get("status") == "collected" or not fallback_public:
            return cdp_res
        raw_records = _run_public_fallback(f"CDP returned {cdp_res.get('status')}: {cdp_res.get('reason', '')}")
    elif fixture:
        raw_records = []
        suffix = fixture.suffix.lower()
        if suffix == ".jsonl":
            for line in fixture.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    raw_records.append(json.loads(line))
        elif suffix == ".csv":
            with fixture.open(encoding="utf-8-sig", newline="") as handle:
                raw_records.extend(dict(row) for row in csv.DictReader(handle))
        else:
            raw_records.append({"text": fixture.read_text(encoding="utf-8", errors="ignore")})
    elif entry.get("adapter") == "github":
        try:
            raw_records = _collect_github(query, limit)
        except (RuntimeError, OSError, json.JSONDecodeError) as exc:
            if not fallback_public:
                return {"status": "error", "platform": platform, "reason": str(exc)}
            raw_records = _run_public_fallback(str(exc))
    elif entry.get("adapter") == "reddit":
        try:
            raw_records = _collect_reddit(query, limit)
        except (RuntimeError, OSError, json.JSONDecodeError) as exc:
            if not fallback_public:
                return {"status": "error", "platform": platform, "reason": str(exc)}
            raw_records = _run_public_fallback(str(exc))
    elif entry.get("adapter") == "youtube":
        try:
            raw_records = _collect_youtube(query, limit)
        except (RuntimeError, OSError, json.JSONDecodeError) as exc:
            if not fallback_public:
                return {"status": "error", "platform": platform, "reason": str(exc)}
            raw_records = _run_public_fallback(str(exc))
    elif entry.get("adapter") == "hackernews":
        try:
            raw_records = _collect_hn(query, limit)
        except (RuntimeError, OSError, json.JSONDecodeError) as exc:
            if not fallback_public:
                return {"status": "error", "platform": platform, "reason": str(exc)}
            raw_records = _run_public_fallback(str(exc))
    elif entry.get("adapter") == "bluesky":
        try:
            raw_records = collect_bluesky(query, limit)
            actual_access_basis = "official_api"
        except (RuntimeError, OSError, json.JSONDecodeError) as exc:
            if not fallback_public:
                return {"status": "error", "platform": platform, "reason": str(exc)}
            raw_records = _run_public_fallback(str(exc))
    elif entry.get("adapter") == "stackexchange":
        try:
            raw_records = collect_stackexchange(query, limit, site=site)
            actual_access_basis = "official_api"
        except (RuntimeError, OSError, json.JSONDecodeError) as exc:
            if not fallback_public:
                return {"status": "error", "platform": platform, "reason": str(exc)}
            raw_records = _run_public_fallback(str(exc))
    elif entry.get("adapter") == "v2ex":
        try:
            raw_records = collect_v2ex(query, limit, node=site)
            actual_access_basis = "official_api"
        except (RuntimeError, OSError, json.JSONDecodeError) as exc:
            if not fallback_public:
                return {"status": "error", "platform": platform, "reason": str(exc)}
            raw_records = _run_public_fallback(str(exc))
    elif entry.get("adapter") == "public_web":
        try:
            raw_records = collect_public_web(query, limit, site_domain=site)
            actual_access_basis = "public_web_search_index"
        except (RuntimeError, OSError, json.JSONDecodeError) as exc:
            return {"status": "error", "platform": platform, "reason": str(exc)}
    elif entry.get("adapter") == "x":
        if has_x_token:
            try:
                raw_records = collect_x_official_api(query, limit)
                actual_access_basis = "official_api"
            except (RuntimeError, OSError, json.JSONDecodeError) as exc:
                if not fallback_public:
                    return {"status": "error", "platform": platform, "reason": str(exc)}
                raw_records = _run_public_fallback(str(exc))
        elif fallback_public:
            raw_records = _run_public_fallback("X_BEARER_TOKEN is not configured and no CDP browser was provided")
        else:
            return _procurement_preflight(study_dir, platform, entry) or {
                "status": "adapter_unavailable",
                "platform": platform,
                "reason": "X requires X_BEARER_TOKEN, a CDP browser session, or --fallback-public",
            }
    elif fallback_public:
        raw_records = _run_public_fallback(f"{entry.get('name')} has no keyless direct API collector")
    else:
        return {
            "status": "adapter_unavailable",
            "platform": platform,
            "reason": f"{entry.get('name')} has no bundled collector; use an authorized export/local dataset or pass --fallback-public",
            "access_modes": entry.get("access_modes", []),
            "next": f"askovo import {study_dir} <export.jsonl> --source-family {platform}",
            "fallback_next": f"askovo collect {study_dir} --platform {platform} --query {query!r} --fallback-public",
        }
    for index, raw in enumerate(raw_records, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"fixture record {index} must be a JSON object")
    if lease_valid is not None and not lease_valid():
        return {"status": "lease_lost", "platform": platform, "reason": "queue lease is no longer owned by this worker"}
    completed_at = now()
    normalized = [_normalize_platform_record(raw, platform, run_id, query) for raw in raw_records[:limit]]
    adapter_config = adapter if isinstance(adapter, dict) else {}
    all_warnings = list(plan["warnings"]) + fallback_warnings
    manifest = {
        "platform": platform,
        "query": query,
        "route_id": query,
        "limit": limit,
        "adapter": "public_web_fallback" if fallback_used else entry.get("adapter"),
        "connector_id": (
            "authorized-export"
            if fixture
            else ("public-web-search" if fallback_used else adapter_config.get("connector_id") or entry.get("adapter"))
        ),
        "connector_revision": "local" if fixture else adapter_config.get("connector_revision") or VERSION,
        "connector_license": "" if fixture else adapter_config.get("connector_license") or "MIT",
        "access_basis": (
            "authorized_export"
            if fixture
            else (actual_access_basis or ", ".join(entry.get("access_modes", [])))
        ),
        "fallback_used": fallback_used,
        "source_tier": "discovery_search" if fallback_used or platform == "public_web" else "primary_connector",
        "auth": "none" if fallback_used else entry.get("auth"),
        "account": account_view,
        "started_at": started_at,
        "finished_at": completed_at,
        "requested": limit,
        "limits": entry.get("limits", []),
        "bias": entry.get("bias", []),
        "review_status": plan["review_status"],
        "warnings": all_warnings,
    }
    written = _write_run(study_dir, platform, run_id, normalized, manifest, raw_records[:limit])
    return {
        "status": "collected",
        "platform": platform,
        "records": len(normalized),
        "fallback_used": fallback_used,
        "access_basis": manifest["access_basis"],
        "review_status": plan["review_status"],
        "warnings": all_warnings,
        **written,
    }
