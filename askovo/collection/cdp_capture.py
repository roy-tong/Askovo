"""Askovo package module: ``askovo.collection.cdp_capture``."""
from __future__ import annotations

from typing import Any
from typing import Callable
from pathlib import Path
import base64
from datetime import datetime
import hashlib
import json
import socket
import time
from datetime import timezone
import urllib.error
import urllib.parse
import urllib.request

from askovo.collection.browser_bridge import browser_not_running_payload
from askovo.collection.cdp_extractors import (
    CDP_EXTRACTOR,
    CDP_EXTRACTORS,
    CDP_PAGE_EXTRACTOR,
    _capture_adapter_failure,
    _capture_scope_failure,
    _ocr_with_vision,
    _platform_for_capture_host,
    _validate_capture_url,
)
from askovo.collection.cdp_transport import (
    CAPTURE_CHALLENGE_WAIT_SECONDS,
    CDPClient,
    _WebSocket,
    _validate_cdp_base,
    _validate_cdp_target,
    cdp_existing_page,
    cdp_new_page,
    challenge_error_types,
    detect_botwall,
    open_cdp_session,
)
from askovo.collection.storage import _collection_scope_failure, _normalize_platform_record, _run_id, _write_run
from askovo.core.catalog import platform_index
from askovo.core.paths import (
    VERSION,
    _cdp_strategy,
    load_json,
    now,
    platform_review_expired,
)
from askovo.evidence.ingest import _hash_author

#: Exact scripts a read-only capture session may execute. The shared runtime
#: refuses any other script instead of trusting a ``mutating=False`` flag.
_READ_SCRIPTS = tuple(dict.fromkeys(
    tuple(CDP_EXTRACTORS.values()) + (
        CDP_EXTRACTOR,
        CDP_PAGE_EXTRACTOR,
        "window.scrollBy(0, Math.max(700, Math.floor(window.innerHeight * 0.85)))",
    )
))


def capture_page(
    study_dir: Path,
    url: str,
    cdp_base: str,
    ack_terms: bool,
    *,
    ocr: bool = False,
    wait_seconds: float = 2.0,
    attach_existing: bool = False,
) -> dict[str, Any]:
    """Capture a user-authorized visible page through CDP.

    This writes a *candidate capture* under 01-sources/captures/: page text,
    screenshot, optional OCR text, hashes and source metadata. It does not
    register evidence or change the chain; a human must review it first.
    """
    study_dir = Path(study_dir).resolve()
    if not (study_dir / "study.json").is_file():
        return {"status": "error", "reason": f"missing study.json under {study_dir}"}
    if not ack_terms:
        return {"status": "terms_required",
                "reason": "capture needs --ack-terms and a browser session you are authorized to use"}
    try:
        url = _validate_capture_url(url)
        _validate_cdp_base(cdp_base)
    except ValueError as exc:
        return {"status": "error", "reason": str(exc)}
    try:
        study = load_json(study_dir / "study.json")
    except (OSError, json.JSONDecodeError) as exc:
        return {"status": "error", "reason": f"cannot read study.json: {exc}"}
    if not isinstance(study, dict):
        return {"status": "error", "reason": "study.json must be a JSON object"}
    scope_failure = _capture_scope_failure(study, url)
    if scope_failure is not None:
        return scope_failure
    platform = _platform_for_capture_host(urllib.parse.urlparse(url).hostname or "")
    if platform is None:  # defensive: scope validation normally returns first
        return {"status": "cdp_not_allowed", "reason": "capture host is not approved"}
    try:
        _validate_cdp_target(platform, url)
    except ValueError as exc:
        return {"status": "error", "platform": platform, "reason": str(exc)}
    adapter_failure = _capture_adapter_failure(study, platform)
    if adapter_failure is not None:
        return adapter_failure
    strategy = _cdp_strategy()
    policy = strategy.policy_for(platform)
    capture_id = (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                  + "-" + hashlib.sha256(url.encode()).hexdigest()[:8])
    out_dir = study_dir / "01-sources" / "captures"
    out_dir.mkdir(parents=True, exist_ok=True)
    client: CDPClient | None = None
    session: Any = None
    challenge_errors = challenge_error_types()
    try:
        ws_url = cdp_existing_page(cdp_base, url) if attach_existing else cdp_new_page(cdp_base, url)
        client = CDPClient(_WebSocket(ws_url))
        session = open_cdp_session(client, site=url, read_scripts=_READ_SCRIPTS)
        if session is not None:
            session.cdp_call("Runtime.enable")
        else:
            client.call("Runtime.enable")
        # `/json/new` returns before navigation commits. A transient about:blank
        # is still the requested page loading, not evidence of a scope escape.
        deadline = time.monotonic() + max(0.5, wait_seconds)
        initial_challenge = False
        while True:
            time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))
            try:
                value = (
                    session.evaluate(CDP_PAGE_EXTRACTOR).get("value")
                    if session is not None
                    else client.evaluate(CDP_PAGE_EXTRACTOR)
                )
            except challenge_errors as exc:
                value = {"url": url, "title": "", "text": str(exc)}
                final_url = url
                initial_challenge = True
                break
            if not isinstance(value, dict):
                return {"status": "error", "reason": "CDP did not return page content"}
            final_url = str(value.get("url") or url)
            if final_url != "about:blank" or time.monotonic() >= deadline:
                break
        if final_url == "about:blank":
            return {
                "status": "blank_render", "platform": platform,
                "reason": "page navigation did not commit before the capture wait expired; no candidate was written",
                "final_url": final_url, "terminal_state": "BLOCKED_USER_INPUT",
                "next_action": "retry once with a longer --wait after confirming the visible page loaded",
            }
        final_platform = _platform_for_capture_host(
            urllib.parse.urlparse(final_url).hostname or "")
        if final_platform != platform:
            return {
                "status": "scope_blocked", "platform": platform,
                "reason": "final page URL left the approved platform; capture stopped",
                "final_url": final_url,
            }
        try:
            _validate_cdp_target(platform, final_url)
        except ValueError as exc:
            return {"status": "error", "platform": platform, "reason": str(exc)}
        text = str(value.get("text") or "")
        challenge_waited = False
        if initial_challenge or strategy.classify_page("", text) == "challenge" or detect_botwall(text):
            # Passive wait only: a human may complete the challenge in the same
            # browser. Never solve it, reload through a bypass, or alter the page.
            deadline = time.monotonic() + max(0.0, CAPTURE_CHALLENGE_WAIT_SECONDS)
            while time.monotonic() < deadline:
                time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
                try:
                    refreshed = (
                        session.evaluate(CDP_PAGE_EXTRACTOR).get("value")
                        if session is not None
                        else client.evaluate(CDP_PAGE_EXTRACTOR)
                    )
                except challenge_errors:
                    continue
                if not isinstance(refreshed, dict):
                    continue
                refreshed_text = str(refreshed.get("text") or "")
                if strategy.classify_page("", refreshed_text) != "challenge" and not detect_botwall(refreshed_text):
                    value = refreshed
                    text = refreshed_text
                    challenge_waited = True
                    break
            else:
                return {"status": "challenge",
                        "reason": ("page shows a challenge; passive wait expired and "
                                   "human completion was not observed — capture stopped")}
        title = str(value.get("title") or "")
        verdict = strategy.classify_page(title, text)
        if verdict == "challenge":
            # The title can still report the interstitial after the body
            # cleared; never mint a candidate out of a challenge page.
            return {"status": "challenge",
                    "reason": ("page still reports a challenge after the passive wait; "
                               "capture stopped without a candidate")}
        if verdict == "page_not_found":
            # An error page is not research evidence: stop before the
            # screenshot and persist no candidate for it.
            return {
                "status": "page_not_found",
                "platform": platform,
                "reason": ("final page reports a not-found/error state; "
                           "no candidate was written"),
                "final_url": final_url,
                "title": title,
            }
        if verdict == "blank_render":
            # 200 + empty title + empty body is an unsupported rendering stack,
            # not a challenge and not an empty corpus: no candidate, no retry.
            return {
                "status": "blank_render",
                "platform": platform,
                "reason": ("the page returned an empty title and body; this rendering "
                           "stack is unsupported on the CDP channel — pivot to another "
                           "source in the same vertical instead of retrying"),
                "final_url": final_url,
                "title": title,
                "runtime_policy": policy.to_dict(),
            }
        if platform == "discord" and len(text.strip()) < 1500 and strategy.detect_membership_gate(text):
            # Join is not access: a short page that announces a membership gate
            # is a coverage gap, not evidence. Never capture it as a candidate.
            return {
                "status": "membership_gated",
                "platform": platform,
                "reason": ("the page announces a membership verification gate; joining "
                           "a server is not permission to read its history — record the "
                           "gap; no candidate was written"),
                "final_url": final_url,
                "title": title,
                "runtime_policy": policy.to_dict(),
            }
        shot = (
            session.screenshot("")
            if session is not None
            else client.call("Page.captureScreenshot", {"format": "png"})
        )
        raw = shot.get("data") if isinstance(shot, dict) else None
        if not raw:
            return {"status": "error", "reason": "CDP screenshot returned no data"}
        image_path = out_dir / f"{capture_id}.png"
        image_path.write_bytes(base64.b64decode(raw))
        ocr_payload = {"engine": "not_requested", "text": "", "error": ""}
        if ocr:
            ocr_payload = _ocr_with_vision(image_path)
        # 同时保存平台结构化行：整页文本用于人工阅读，结构化行用于 created_at、
        # 作者和后续归一化。只存整页 title/text 会把平台字段全部丢掉。
        structured_expr = CDP_EXTRACTORS.get(platform, CDP_EXTRACTOR)
        structured = (
            session.evaluate(structured_expr).get("value")
            if session is not None
            else client.evaluate(structured_expr)
        )
        structured_rows = structured.get("rows") if isinstance(structured, dict) else []
        if not isinstance(structured_rows, list):
            structured_rows = []
        structured_created_at = next(
            (str(row.get("created_at") or "") for row in structured_rows
             if str(row.get("created_at") or "").strip()), "")
        structured_author = next(
            (str(row.get("author") or "") for row in structured_rows
             if str(row.get("author") or "").strip()), "")
        payload = {
            "schema": "askovo.page-capture/1",
            "capture_id": capture_id,
            "captured_at": now(),
            "collected_at": now(),
            "url": url,
            "final_url": final_url,
            "source_url": final_url,
            "capture_platform": platform,
            "capture_mode": "attach_existing" if attach_existing else "new_page",
            "title": title,
            "text": text,
            "created_at": structured_created_at,
            "author": structured_author,
            "structured_rows": structured_rows[:200],
            "text_length": len(text),
            "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "screenshot": str(image_path),
            "screenshot_sha256": hashlib.sha256(image_path.read_bytes()).hexdigest(),
            "ocr": {
                "engine": ocr_payload.get("engine"),
                "text": ocr_payload.get("text") or "",
                "text_length": len(str(ocr_payload.get("text") or "")),
                "text_sha256": hashlib.sha256(
                    str(ocr_payload.get("text") or "").encode()).hexdigest(),
                "error": ocr_payload.get("error") or "",
            },
            "cdp_endpoint": cdp_base,
            "ack_terms": True,
            "governance": {
                "transport": "cdp",
                "scope": "allowed_sources_matched",
                "adapter": "enabled",
                "registry_review": "expired" if platform_review_expired(platform) else "current",
                "challenge_check": ("waited_then_passed" if challenge_waited else "passed"),
                "cdp_loopback": True,
                "runtime_policy": policy.to_dict(),
            },
            "review_status": "expired" if platform_review_expired(platform) else "current",
            "warning": (
                "platform policy review is expired; capture continues on the authorized "
                "visible-page route at a reduced cadence and the registry re-review is "
                "scheduled rather than closing the route"
            ) if platform_review_expired(platform) else "",
            "evidence_status": "candidate",
            "note": "candidate capture only; named-human accept with an explicit evidence level is required", 
        }
        json_path = out_dir / f"{capture_id}.json"
        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        with (out_dir / "index.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "capture_id": capture_id, "captured_at": payload["captured_at"],
                "url": url, "title": payload["title"],
                "text_sha256": payload["text_sha256"],
                "screenshot": str(image_path),
                "ocr_error": payload["ocr"]["error"],
            }, ensure_ascii=False) + "\n")
        status = "captured"
        if ocr and payload["ocr"]["error"]:
            status = "ocr_failed"
        return {"status": status, "capture_id": capture_id, "capture": str(json_path),
                "screenshot": str(image_path), "ocr": payload["ocr"],
                "platform": platform, "source_url": final_url,
                "review_status": payload["review_status"],
                "evidence_status": "candidate", "text_length": len(text)}
    except (urllib.error.URLError, ConnectionRefusedError) as exc:
        return browser_not_running_payload(platform, cdp_base, exc)
    except (TimeoutError, socket.timeout) as exc:
        # A timeout tears the CDP stream and, on a session platform, is the
        # anti-automation signature itself: stop instead of retrying.
        decision = strategy.classify_failure(exc, platform=platform, policy=policy)
        return {
            "status": "cdp_timeout",
            "platform": platform,
            "reason": str(exc),
            "action": decision["message"],
            "retry_after_seconds": int(policy.timeout_cooldown_minutes * 60),
            "runtime_policy": policy.to_dict(),
        }
    finally:
        if client is not None:
            client.close()


def collect_cdp(
    study_dir: Path,
    platform: str,
    query: str,
    url: str,
    cdp_base: str,
    ack_terms: bool,
    limit: int = 50,
    scrolls: int = 5,
    wait_seconds: float = 2.5,
    run_id: str | None = None,
    lease_valid: Callable[[], bool] | None = None,
    attach_existing: bool = False,
) -> dict[str, Any]:
    if not ack_terms:
        return {
            "status": "terms_required",
            "platform": platform,
            "reason": "CDP visible-page collection needs explicit --ack-terms and an authorized session",
        }
    entry = platform_index().get(platform)
    if not entry or not entry.get("cdp"):
        return {
            "status": "cdp_not_allowed",
            "platform": platform,
            "reason": "CDP is only enabled for authorized visible pages on the catalog platforms with cdp: true",
        }
    if not url:
        return {"status": "error", "platform": platform, "reason": "CDP requires --url"}
    _validate_cdp_target(platform, url)
    scope_failure = _collection_scope_failure(study_dir, platform)
    if scope_failure is not None:
        return scope_failure
    started_at = now()
    if lease_valid is not None and not lease_valid():
        return {"status": "lease_lost", "platform": platform, "reason": "queue lease is no longer owned by this worker"}
    strategy = _cdp_strategy()
    policy = strategy.policy_for(platform)
    guard = strategy.SessionGuard(platform, policy=policy)
    guard.begin_cell("collect")
    if not attach_existing:
        guard.navigate()  # one goto per cell: the page is opened exactly once
    extractor = CDP_EXTRACTORS.get(platform, CDP_EXTRACTOR)
    client: CDPClient | None = None
    session: Any = None
    challenge_errors = challenge_error_types()
    rows: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    try:
        ws_url = cdp_existing_page(cdp_base, url) if attach_existing else cdp_new_page(cdp_base, url)
        client = CDPClient(_WebSocket(ws_url))
        session = open_cdp_session(client, site=url, read_scripts=_READ_SCRIPTS)
        if session is not None:
            session.cdp_call("Runtime.enable")
        else:
            client.call("Runtime.enable")
        time.sleep(max(0.5, wait_seconds))
        stale_rounds = 0
        for _ in range(max(0, scrolls) + 1):
            guard.check_session()
            try:
                value = (
                    session.evaluate(extractor).get("value")
                    if session is not None
                    else client.evaluate(extractor)
                )
            except challenge_errors:
                guard.record_stop("challenge_page")
                return {
                    "status": "challenge",
                    "platform": platform,
                    "reason": "page title or body shows a challenge; stop without scrolling or writing a run",
                }
            page_title = str(value.get("page_title") or "") if isinstance(value, dict) else ""
            page_text = str(value.get("page_text") or "") if isinstance(value, dict) else ""
            page_kind = strategy.classify_page(page_title, page_text)
            if page_kind == "challenge" or detect_botwall(f"{page_title}\n{page_text}"):
                guard.record_stop("challenge_page")
                return {
                    "status": "challenge",
                    "platform": platform,
                    "reason": "page title or body shows a challenge; stop without scrolling or writing a run",
                }
            if page_kind == "page_not_found":
                guard.record_stop("page_not_found")
                return {"status": "page_not_found", "platform": platform,
                        "reason": "the approved page is not available; do not collect an error page"}
            if isinstance(value, dict):
                final_url = str(value.get("page_url") or url)
                try:
                    _validate_cdp_target(platform, final_url)
                except ValueError:
                    guard.record_stop("scope_violation")
                    return {"status": "scope_violation", "platform": platform,
                            "reason": "final page URL left the authorized platform/host; no run was written"}
            if isinstance(value, dict) and value.get("error") == "challenge_page":
                guard.record_stop("challenge_page")
                return {
                    "status": "challenge",
                    "platform": platform,
                    "reason": "page shows a challenge/robot check; stop and use an authorized export instead",
                }
            if (
                not rows
                and isinstance(value, dict)
                and not value.get("rows")
                and strategy.looks_logged_out(
                    str(value.get("page_url") or url), str(value.get("page_text") or "")
                )
            ):
                guard.record_session_drop("login page after navigation")
                return {
                    "status": "session_drop",
                    "platform": platform,
                    "reason": "the user session is not logged in; a human must log in before retrying",
                }
            if (
                not rows
                and isinstance(value, dict)
                and not value.get("rows")
                and not str(value.get("page_title") or "").strip()
            ):
                # 200 + empty title + empty body is an unsupported stack, not
                # an empty corpus: stop before writing an empty run.
                guard.record_stop("blank_render")
                return {
                    "status": "blank_render",
                    "platform": platform,
                    "reason": ("page returned an empty title and body; unsupported rendering "
                               "stack — pivot to another source in the same vertical"),
                    "runtime_policy": policy.to_dict(),
                }
            before = len(rows)
            if isinstance(value, dict) and isinstance(value.get("rows"), list):
                for row in value["rows"]:
                    key = hashlib.sha256(
                        (str(row.get("source_url", "")) + str(row.get("text", ""))[:500]).encode()
                    ).hexdigest()
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    rows.append(row)
                    if len(rows) >= limit:
                        break
            if len(rows) >= limit:
                break
            stale_rounds = stale_rounds + 1 if len(rows) == before else 0
            if stale_rounds >= 2:
                # The list stopped growing: stop instead of metronome-scrolling
                # a page that is not producing (silent extractor failure triage).
                break
            if platform in {"discord", "instagram", "x", "tiktok"}:
                delta = -900 if platform == "discord" else 900
                if session is not None:
                    session.scroll(delta_y=delta, x=640, y=360)
                else:
                    client.call("Input.dispatchMouseEvent", {
                        "type": "mouseMoved", "x": 640, "y": 360,
                    })
                    client.call("Input.dispatchMouseEvent", {
                        "type": "mouseWheel", "x": 640, "y": 360,
                        "deltaX": 0, "deltaY": delta,
                    })
            else:
                scroll_expr = "window.scrollBy(0, Math.max(700, Math.floor(window.innerHeight * 0.85)))"
                if session is not None:
                    session.evaluate(scroll_expr)
                else:
                    client.evaluate(scroll_expr)
            time.sleep(max(0.4, wait_seconds / 2))
    except (urllib.error.URLError, ConnectionRefusedError) as exc:
        return browser_not_running_payload(platform, cdp_base, exc)
    except (TimeoutError, socket.timeout, strategy.SessionExpired, strategy.CircuitOpen) as exc:
        decision = guard.record_failure(exc, str(exc))
        status = "cdp_timeout" if isinstance(exc, (TimeoutError, socket.timeout)) else (
            "session_expired" if isinstance(exc, strategy.SessionExpired) else "cooldown")
        return {
            "status": status,
            "platform": platform,
            "reason": str(exc),
            "action": decision["message"],
            "retry_after_seconds": int(policy.timeout_cooldown_minutes * 60),
            "runtime_policy": policy.to_dict(),
        }
    finally:
        guard.end_cell("circuit_open" if guard.circuit()["open"] else "ok")
        if client is not None:
            client.close()
    if not rows:
        return {
            "status": "empty_unconfirmed",
            "platform": platform,
            "reason": "no records were extracted; the page may be empty, blocked or using an unsupported selector",
        }
    completed_at = now()
    raw_records = [
        {
            "id": str(row.get("id") or row.get("href") or f"{platform}:{hashlib.sha256((row.get('source_url','') + row.get('text','')[:500]).encode()).hexdigest()[:16]}"),
            "title": row.get("title") or "",
            "text": row.get("text") or "",
            "url": row.get("source_url") or row.get("url") or row.get("href") or url,
            "author": row.get("author") or "",
            "created_at": row.get("created_at") or row.get("published_at") or row.get("time") or "",
            "context": "cdp_visible_page",
            "rating": row.get("rating") or "",
            "source_channel": row.get("source_channel") or "",
            "source_content_type": row.get("source_content_type") or "unknown",
            "parent_id": row.get("parent_id"),
            "thread_id": row.get("thread_id"),
            "claim_type": "need",
            "evidence_form": "self_report",
            "source_order": source_order,
            "date_precision": row.get("date_precision") or "unknown",
            "content_status": row.get("content_status") or "present",
            "last_verified_at": row.get("last_verified_at") or "",
        }
        for source_order, row in enumerate(rows[:limit])
    ]
    try:
        study = load_json(study_dir / "study.json")
        adapter = (study.get("source_adapters") or {}).get(platform) or {}
    except (OSError, json.JSONDecodeError):
        adapter = {}
    if platform == "youtube":
        for raw in raw_records:
            raw["refresh_due_at"] = str(adapter.get("refresh_due_at") or "")
    if adapter.get("allow_personal_data") is False:
        for raw in raw_records:
            author = str(raw.get("author") or "")
            pseudonym = _hash_author(author) if author else ""
            raw["author"] = pseudonym
            raw["author_hash"] = pseudonym or None
            if str(raw.get("source_channel") or "") == author:
                raw["source_channel"] = pseudonym
    if lease_valid is not None and not lease_valid():
        return {"status": "lease_lost", "platform": platform, "reason": "queue lease is no longer owned by this worker"}
    run_id = run_id or _run_id(platform)
    normalized = [_normalize_platform_record(raw, platform, run_id, query) for raw in raw_records]
    manifest = {
        "platform": platform,
        "query": query,
        "route_id": query,
        "limit": limit,
        "adapter": "cdp",
        "connector_id": "cdp-authorized-visible-page",
        "connector_revision": VERSION,
        "connector_license": "MIT",
        "access_basis": "cdp_authorized_visible_page",
        "auth": "user_browser_session",
        "started_at": started_at,
        "finished_at": completed_at,
        "requested": limit,
        "source_url": url,
        "cdp_base": cdp_base,
        "capture_mode": "attach_existing" if attach_existing else "new_page",
        "runtime_policy": policy.to_dict(),
        "limits": entry.get("limits", []),
        "bias": entry.get("bias", []),
        "terms_note": "visible page text only; no challenge bypass; platform terms may still restrict collection",
        "review_status": "expired" if platform_review_expired(platform) else "current",
        "warnings": [
            "platform policy review is expired; capture continues on the authorized "
            "visible-page route at a reduced cadence while the registry re-review is scheduled"
        ] if platform_review_expired(platform) else [],
    }
    written = _write_run(study_dir, platform, run_id, normalized, manifest, raw_records)
    return {"status": "collected", "platform": platform, "transport": "cdp", "records": len(normalized),
            "review_status": manifest["review_status"], "warnings": manifest["warnings"], **written}
