# Source fragment 9 of sure_engine.py; executed by the facade.
from __future__ import annotations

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
    rows: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    try:
        ws_url = cdp_existing_page(cdp_base, url) if attach_existing else cdp_new_page(cdp_base, url)
        client = CDPClient(_WebSocket(ws_url))
        client.call("Runtime.enable")
        time.sleep(max(0.5, wait_seconds))
        stale_rounds = 0
        for _ in range(max(0, scrolls) + 1):
            guard.check_session()
            value = client.evaluate(extractor)
            page_kind = strategy.classify_page(
                str(value.get("page_title") or "") if isinstance(value, dict) else "",
                str(value.get("page_text") or "") if isinstance(value, dict) else "",
            )
            if page_kind == "challenge":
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
                client.call("Input.dispatchMouseEvent", {
                    "type": "mouseMoved", "x": 640, "y": 360,
                })
                client.call("Input.dispatchMouseEvent", {
                    "type": "mouseWheel", "x": 640, "y": 360,
                    "deltaX": 0, "deltaY": -900 if platform == "discord" else 900,
                })
            else:
                client.evaluate("window.scrollBy(0, Math.max(700, Math.floor(window.innerHeight * 0.85)))")
            time.sleep(max(0.4, wait_seconds / 2))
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
    if entry.get("decision") == "blocked" and not fixture:
        return {
            "status": "blocked",
            "platform": platform,
            "reason": entry.get("notes", "blocked by platform policy"),
            "alternatives": [item["id"] for item in platform_index().values() if item.get("decision") == "supported"][:5],
        }
    if fixture is None and not cdp_url:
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
    if scope_failure is not None:
        return scope_failure
    study = load_json(study_dir / "study.json")
    adapters = study.get("source_adapters", {}) if isinstance(study, dict) else {}
    adapter = adapters.get(platform) if isinstance(adapters, dict) else None
    adapter_disabled = not isinstance(adapter, dict) or not adapter.get("enabled", False)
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
    if cdp_url:
        return collect_cdp(
            study_dir, platform, query, url or "", cdp_url, ack_terms, limit,
            run_id=run_id, lease_valid=lease_valid, attach_existing=attach_existing,
        )
    if fixture:
        raw_records: list[dict[str, Any]] = []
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
            return {"status": "error", "platform": platform, "reason": str(exc)}
    elif entry.get("adapter") == "reddit":
        try:
            raw_records = _collect_reddit(query, limit)
        except (RuntimeError, OSError, json.JSONDecodeError) as exc:
            return {"status": "error", "platform": platform, "reason": str(exc)}
    elif entry.get("adapter") == "youtube":
        try:
            raw_records = _collect_youtube(query, limit)
        except (RuntimeError, OSError, json.JSONDecodeError) as exc:
            return {"status": "error", "platform": platform, "reason": str(exc)}
    elif entry.get("adapter") == "hackernews":
        try:
            raw_records = _collect_hn(query, limit)
        except (RuntimeError, OSError, json.JSONDecodeError) as exc:
            return {"status": "error", "platform": platform, "reason": str(exc)}
    else:
        return {
            "status": "adapter_unavailable",
            "platform": platform,
            "reason": f"{entry.get('name')} has no bundled collector; use an authorized export/local dataset",
            "access_modes": entry.get("access_modes", []),
            "next": f"askovo import {study_dir} <export.jsonl> --source-family {platform}",
        }
    for index, raw in enumerate(raw_records, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"fixture record {index} must be a JSON object")
    if lease_valid is not None and not lease_valid():
        return {"status": "lease_lost", "platform": platform, "reason": "queue lease is no longer owned by this worker"}
    completed_at = now()
    normalized = [_normalize_platform_record(raw, platform, run_id, query) for raw in raw_records[:limit]]
    adapter_config = adapter if isinstance(adapter, dict) else {}
    manifest = {
        "platform": platform,
        "query": query,
        "route_id": query,
        "limit": limit,
        "adapter": entry.get("adapter"),
        "connector_id": "authorized-export" if fixture else adapter_config.get("connector_id") or entry.get("adapter"),
        "connector_revision": "local" if fixture else adapter_config.get("connector_revision") or VERSION,
        "connector_license": "" if fixture else adapter_config.get("connector_license") or "MIT",
        "access_basis": "authorized_export" if fixture else ", ".join(entry.get("access_modes", [])),
        "auth": entry.get("auth"),
        "account": account_view,
        "started_at": started_at,
        "finished_at": completed_at,
        "requested": limit,
        "limits": entry.get("limits", []),
        "bias": entry.get("bias", []),
        "review_status": plan["review_status"],
        "warnings": plan["warnings"],
    }
    written = _write_run(study_dir, platform, run_id, normalized, manifest, raw_records[:limit])
    return {"status": "collected", "platform": platform, "records": len(normalized),
            "review_status": plan["review_status"], "warnings": plan["warnings"], **written}
def _analysis_segments(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Descriptive segment counts; small cells stay visible but flagged."""
    dimensions = {
        "platform": lambda record: str(record.get("platform") or record.get("source_family") or "unknown"),
        "claim_type": lambda record: _evidence_claim(record),
        "evidence_form": lambda record: _evidence_form(record),
        "corpus_role": lambda record: str(record.get("corpus_role") or "unknown"),
    }
    total = len(records) or 1
    result: dict[str, Any] = {}
    for name, key in dimensions.items():
        buckets: dict[str, dict[str, Any]] = {}
        for record in records:
            value = key(record)
            bucket = buckets.setdefault(value, {"n": 0, "evidence_levels": {}})
            bucket["n"] += 1
            level = str(record.get("evidence_level") or "unregistered")
            bucket["evidence_levels"][level] = bucket["evidence_levels"].get(level, 0) + 1
        result[name] = [
            {
                "value": value,
                "n": bucket["n"],
                "share": round(bucket["n"] / total, 4),
                "low_n": bucket["n"] < 3,
                "evidence_levels": bucket["evidence_levels"],
            }
            for value, bucket in sorted(buckets.items(), key=lambda item: (-item[1]["n"], item[0]))
        ]
    return result
def _analysis_time_coverage(records: list[dict[str, Any]], study: dict[str, Any]) -> dict[str, Any]:
    months = sorted({
        _record_time(record)[:7]
        for record in records
        if len(_record_time(record)) >= 7
    })
    scope = study.get("scope") if isinstance(study.get("scope"), dict) else {}
    window = scope.get("source_time_window") if isinstance(scope.get("source_time_window"), dict) else {}
    start = str(window.get("start") or "")
    end = str(window.get("end") or "")
    outside = 0
    valid = False
    try:
        start_day = datetime.strptime(start, "%Y-%m-%d").date()
        end_day = datetime.strptime(end, "%Y-%m-%d").date()
        valid = True
    except (TypeError, ValueError):
        start_day = end_day = None
    if valid and start_day and end_day:
        for record in records:
            day = _record_time(record)[:10]
            try:
                parsed = datetime.strptime(day, "%Y-%m-%d").date()
            except (TypeError, ValueError):
                continue
            if parsed < start_day or parsed > end_day:
                outside += 1
    return {
        "months": months,
        "month_count": len(months),
        "window": {"start": start, "end": end} if valid else None,
        "outside_window": outside,
        "boundary": "时间覆盖只说明记录分布；不在窗口内的记录需要单独解释，不能当作总体趋势。",
    }
ANALYSIS_FIELD_CONCEPTS = {
    "record_id": ("record_id", "id"),
    "text": ("text", "body", "normalized_text", "content", "selftext"),
    "source_url": ("source_url", "url", "source_ref"),
    "created_at": ("created_at", "published_at", "source_time", "created", "timestamp", "created_utc", "time", "published_time", "date_text"),
}
ANALYSIS_REQUIRED_FIELDS = ("record_id",)
def _analysis_field_completeness(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Non-empty rates for the fields a downstream join depends on.

    A 0% rate on record_id is a normalization bug. text/source_url/created_at
    can legitimately be absent for first-party or structured material, so they
    are reported but only flagged for review, not declared a bug.
    """
    total = len(records)
    fields: dict[str, dict[str, Any]] = {}
    for concept, keys in ANALYSIS_FIELD_CONCEPTS.items():
        if concept == "text":
            non_empty = sum(1 for record in records if str(_evidence_text(record) or "").strip())
        else:
            non_empty = sum(
                1 for record in records
                if any(str(record.get(key) or "").strip() for key in keys)
            )
        fields[concept] = {
            "non_empty": non_empty,
            "ratio": round(non_empty / total, 3) if total else 0.0,
        }
    zero = [concept for concept, item in fields.items() if total and item["non_empty"] == 0]
    return {
        "fields": fields,
        "zero_rate_fields": zero,
        "required_zero_rate": [concept for concept in zero if concept in ANALYSIS_REQUIRED_FIELDS],
        "note": (
            "0% 的 record_id 是清洗/转换 bug；正文、source_url、created_at 对第一方或结构化材料"
            "可能本来为空，按来源复核后再判断。先修管线，不要改派生结论。"
        ),
    }
def _record_time(record: dict[str, Any]) -> str:
    """First known timestamp on a record; imports and captures use different aliases."""
    return str(
        record.get("created_at") or record.get("published_at") or record.get("source_time")
        or record.get("created") or record.get("timestamp") or record.get("created_utc")
        or record.get("time") or record.get("published_time") or record.get("date_text")
        or record.get("collected_at") or ""
    )
_CHINESE_LEXICON: tuple[set[str], int] | None = None
def _chinese_lexicon() -> tuple[set[str], int]:
    """Load the bundled Chinese lexicon once: (terms, max term length)."""
    global _CHINESE_LEXICON
    if _CHINESE_LEXICON is None:
        terms: set[str] = set()
        try:
            for line in CHINESE_LEXICON_PATH.read_text(encoding="utf-8").splitlines():
                word = line.strip()
                if word and not word.startswith("#"):
                    terms.add(word)
        except OSError:
            terms = set()
        longest = max((len(term) for term in terms), default=0)
        _CHINESE_LEXICON = (terms, longest)
    return _CHINESE_LEXICON
def _cjk_lexicon_terms(run: str) -> list[str]:
    """Greedy longest-match segmentation of one CJK run against the lexicon.

    Unmatched characters are skipped, so the caller never receives character
    fragments: a term appears only when the lexicon knows the word.
    """
    terms, longest = _chinese_lexicon()
    if not terms:
        return []
    found: list[str] = []
    index = 0
    while index < len(run):
        matched = ""
        for size in range(min(longest, len(run) - index), 1, -1):
            candidate = run[index:index + size]
            if candidate in terms:
                matched = candidate
                break
        if matched:
            found.append(matched)
            index += len(matched)
        else:
            index += 1
    return found
def _analysis_terms(text: str, stop: set[str]) -> list[str]:
    """Descriptive terms: Latin words (3+) plus lexicon-matched Chinese words."""
    terms: list[str] = []
    for token in re.findall(r"[A-Za-z]{3,}|[\u4e00-\u9fff]+", text.casefold()):
        if token[0].isascii():
            if token not in stop:
                terms.append(token)
        else:
            terms.extend(_cjk_lexicon_terms(token))
    return terms
def _query_terms(question: str, stop: set[str]) -> list[str]:
    """Match terms for a question; CJK runs with no lexicon hit fall back to
    2-char bigrams so an unseen word still matches records instead of
    silently returning zero hits."""
    terms: list[str] = []
    for token in re.findall(r"[A-Za-z]{3,}|[\u4e00-\u9fff]+", question.casefold()):
        if token[0].isascii():
            if token not in stop:
                terms.append(token)
            continue
        run_terms = _cjk_lexicon_terms(token)
        if run_terms:
            terms.extend(run_terms)
        elif len(token) >= 2:
            terms.extend(token[i:i + 2] for i in range(len(token) - 1))
    return terms
def _topic_counts(records: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        if key == "platform":
            value = str(record.get("platform") or record.get("source_family") or "unknown")
        else:
            value = str(record.get(key) or "unknown").strip() or "unknown"
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))
def _analysis_topics(records: list[dict[str, Any]], stop: set[str], *, max_topics: int = 8) -> list[dict[str, Any]]:
    """Deterministic co-occurrence topics; descriptive candidates, not prevalence claims."""
    doc_terms: list[tuple[dict[str, Any], set[str]]] = []
    df: dict[str, int] = {}
    for record in records:
        terms = {term for term in _analysis_terms(_evidence_text(record), stop) if len(term) >= 2}
        doc_terms.append((record, terms))
        for term in terms:
            df[term] = df.get(term, 0) + 1
    total = len(records)
    if total < 3:
        return []
    candidates = [
        term for term, count in df.items()
        if count >= 2 and count <= max(2, int(total * 0.65))
    ]
    candidates.sort(key=lambda term: (-df[term], term))
    candidates = candidates[:40]
    adjacency: dict[str, set[str]] = {term: set() for term in candidates}
    for _, terms in doc_terms:
        common = sorted(terms.intersection(candidates))
        for index, left in enumerate(common):
            for right in common[index + 1:]:
                adjacency[left].add(right)
                adjacency[right].add(left)
    visited: set[str] = set()
    clusters: list[set[str]] = []
    for term in candidates:
        if term in visited:
            continue
        stack = [term]
        component: set[str] = set()
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            component.add(current)
            for neighbor in adjacency[current]:
                if neighbor not in visited:
                    stack.append(neighbor)
        if len(component) >= 2 or df[term] >= 3:
            clusters.append(component)
    topics: list[dict[str, Any]] = []
    for component in clusters:
        members = [record for record, terms in doc_terms if terms.intersection(component)]
        if not members:
            continue
        terms_sorted = sorted(component, key=lambda term: (-df[term], term))
        topics.append({
            "terms": terms_sorted[:6],
            "record_count": len(members),
            "example_record_ids": [str(record.get("record_id") or "") for record in members[:3]],
            "platforms": _topic_counts(members, "platform"),
            "evidence_levels": _topic_counts(members, "evidence_level"),
            "note": "共现聚合的候选主题，不是总体主题比例；需要人工命名与复核",
        })
    topics.sort(key=lambda item: -item["record_count"])
    return topics[:max_topics]
_MECHANISM_RE = re.compile(
    r"因为|由于|所以|因此|导致|于是|才会|就会|because|so that|therefore|due to|as a result",
    re.IGNORECASE,
)
_CONTRAST_RE = re.compile(
    r"但|但是|然而|不过|却|而是|并非|不是|没有|but|however|although|though|instead|rather than",
    re.IGNORECASE,
)
def _analysis_mechanisms(records: list[dict[str, Any]], *, limit: int = 30) -> list[dict[str, Any]]:
    """Candidate mechanism/contrast sentences; markers are not proof of causality."""
    found: list[dict[str, Any]] = []
    for record in records:
        text = _evidence_text(record)
        for sentence in re.split(r"[。！？；\n.!?;]+", text):
            excerpt = sentence.strip()
            if len(excerpt) < 8:
                continue
            if _MECHANISM_RE.search(excerpt):
                kind = "mechanism_candidate"
            elif _CONTRAST_RE.search(excerpt):
                kind = "contrast_candidate"
            else:
                continue
            found.append({
                "kind": kind,
                "record_id": str(record.get("record_id") or ""),
                "platform": str(record.get("platform") or record.get("source_family") or "unknown"),
                "evidence_level": str(record.get("evidence_level") or "unclassified"),
                "text": excerpt[:300],
            })
            if len(found) >= limit:
                return found
    return found
def _analysis_duplicates(records: list[dict[str, Any]]) -> dict[str, Any]:
    groups: dict[str, list[str]] = {}
    for record in records:
        text = _evidence_text(record)
        digest = str(record.get("normalized_text_hash") or "")
        if not digest:
            digest = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
        groups.setdefault(digest, []).append(str(record.get("record_id") or ""))
    duplicates = [ids for ids in groups.values() if len(ids) > 1]
    return {
        "duplicate_groups": duplicates[:20],
        "duplicate_records": sum(len(group) for group in duplicates),
        "unique_records": len(groups),
        "note": "按正文哈希归并；近重复改写不会被误判为独立主题",
    }
def analyze_study(study_dir: Path, question: str | None = None) -> dict[str, Any]:
    study_dir = study_dir.resolve()
    records: list[dict[str, Any]] = []
    invalid_records = 0
    for name in ("02-data/normalized.jsonl", "02-data/evidence.jsonl"):
        path = study_dir / name
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                invalid_records += 1
                continue
            if isinstance(item, dict):
                records.append(item)
            else:
                invalid_records += 1
    seen_ids: set[str] = set()
    seen_hashes: set[str] = set()
    unique: list[dict[str, Any]] = []
    for record in records:
        platform = str(record.get("platform") or record.get("source_family") or "unknown")
        record_id = str(record.get("record_id") or "")
        text_hash = str(record.get("normalized_text_hash") or record.get("text_hash") or "")
        id_key = f"{platform}:{record_id}"
        hash_key = f"{platform}:{text_hash}"
        if (record_id and id_key in seen_ids) or (text_hash and hash_key in seen_hashes):
            continue
        if record_id:
            seen_ids.add(id_key)
        if text_hash:
            seen_hashes.add(hash_key)
        unique.append(record)
    by_platform: dict[str, int] = {}
    by_claim: dict[str, int] = {}
    by_month: dict[str, int] = {}
    by_form: dict[str, int] = {}
    lengths: list[int] = []
    text_blob: list[str] = []
    for record in unique:
        platform = str(record.get("platform") or record.get("source_family") or "unknown")
        claim = _evidence_claim(record)
        form = _evidence_form(record)
        by_platform[platform] = by_platform.get(platform, 0) + 1
        by_claim[claim] = by_claim.get(claim, 0) + 1
        by_form[form] = by_form.get(form, 0) + 1
        created = _record_time(record)
        if len(created) >= 7:
            month = created[:7]
            by_month[month] = by_month.get(month, 0) + 1
        text = _evidence_text(record)
        lengths.append(len(text))
        text_blob.append(text)
    stop = set("the and for with that this from are was were you your our not but have has had will can could should about into over under more most some such than then them they their there here what when where which who whom why how all any both each few other own same so too very just also".split())
    tokens: dict[str, int] = {}
    for text in text_blob:
        for token in _analysis_terms(text, stop):
            tokens[token] = tokens.get(token, 0) + 1
    top_terms = sorted(tokens.items(), key=lambda item: (-item[1], item[0]))[:30]
    matches = []
    if question:
        q_terms = _query_terms(question, stop)
        for record in unique:
            text = _evidence_text(record).lower()
            hit = [term for term in q_terms if term in text]
            if hit:
                matches.append({"record_id": record.get("record_id"), "platform": record.get("platform"), "hits": hit, "excerpt": _evidence_text(record)[:300]})
        matches.sort(key=lambda item: (-len(item["hits"]), str(item["record_id"])))
    try:
        study = load_json(study_dir / "study.json")
        if not isinstance(study, dict):
            study = {}
    except (OSError, json.JSONDecodeError):
        study = {}
    level_counts: dict[str, int] = {}
    for record in unique:
        level = str(record.get("evidence_level") or "unregistered")
        level_counts[level] = level_counts.get(level, 0) + 1
    field_completeness = _analysis_field_completeness(unique)
    analysis = {
        "generated_at": now(),
        "question": question,
        "records": len(unique),
        "invalid_records": invalid_records,
        "by_platform": by_platform,
        "by_claim_type": by_claim,
        "by_evidence_level": dict(sorted(level_counts.items())),
        "segments": _analysis_segments(unique),
        "segments_note": "描述性计数，n<3 的分段标记 low_n；不做显著性、因果或总体推断。",
        "time_coverage": _analysis_time_coverage(unique, study),
        "field_completeness": field_completeness,
        "topics": _analysis_topics(unique, stop),
        "mechanisms": _analysis_mechanisms(unique),
        "duplicates": _analysis_duplicates(unique),
        "corpus_reconciliation": corpus_reconciliation(unique),
        "by_evidence_form": by_form,
        "by_month": dict(sorted(by_month.items())),
        "avg_text_length": round(sum(lengths) / len(lengths), 1) if lengths else 0,
        "top_terms": [{"term": term, "count": count} for term, count in top_terms],
        "question_matches": matches[:50],
        "boundary": "描述性统计，不证明总体比例、因果或需求强度；跨平台去重与抽样偏差需人工复核。",
    }
    out_dir = study_dir / "04-findings"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "analysis.json").write_text(json.dumps(analysis, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# 跨平台分析",
        "",
        f"- 记录数：{analysis['records']}",
        f"- 平台分布：{json.dumps(by_platform, ensure_ascii=False)}",
        f"- 结论类型：{json.dumps(by_claim, ensure_ascii=False)}",
        f"- 证据形式：{json.dumps(by_form, ensure_ascii=False)}",
        f"- 平均文本长度：{analysis['avg_text_length']}",
        "",
        "## 字段完整性（管线体检）",
        "",
    ]
    field_labels = {
        "record_id": "记录 id",
        "text": "正文",
        "source_url": "来源 URL",
        "created_at": "发生时间",
    }
    for concept, item in field_completeness["fields"].items():
        lines.append(
            f"- {field_labels.get(concept, concept)}：{item['non_empty']}/{analysis['records']}"
            f"（{item['ratio']:.0%}）"
        )
    if field_completeness["required_zero_rate"]:
        lines.append(
            "- **0% 必填字段：" + "、".join(
                field_labels.get(item, item) for item in field_completeness["required_zero_rate"])
            + "**——先查清洗/转换是否丢字段，不要把 0% 当来源缺口。"
        )
    elif field_completeness["zero_rate_fields"]:
        lines.append(
            "- 0% 字段：" + "、".join(
                field_labels.get(item, item) for item in field_completeness["zero_rate_fields"])
            + "（第一方或结构化材料可能本来为空，按来源复核）。"
        )
    lines.extend([
        "",
        "> " + field_completeness["note"],
        "",
    ])
    stop = set("the and for with that this from are was were you your our not but have has had will can could should about into over under more most some such than then them they their there here what when where which who whom why how all any both each few other own same so too very just also".split())
    topics = _analysis_topics(records, stop)
    if topics:
        lines.extend(["## 候选主题（共现聚合）", ""])
        for index, topic in enumerate(topics, start=1):
            lines.append(
                f"{index}. **{' / '.join(topic['terms'])}**（{topic['record_count']} 条）"
                f" · 例：{', '.join(topic['example_record_ids'])}")
        lines.append("> 共现聚合只是候选主题，不是总体主题比例；需要人工命名与复核。")
        lines.append("")
    mechanisms = _analysis_mechanisms(records)
    if mechanisms:
        lines.extend(["## 机制与转折句（候选）", ""])
        for item in mechanisms[:12]:
            lines.append(
                f"- [{item['kind']}] `{item['record_id']}`（{item['platform']} / {item['evidence_level']}）：{item['text']}")
        lines.append("> 含因果/转折词的句子是候选机制或反证线索，不等于已验证因果。")
        lines.append("")
    duplicates = _analysis_duplicates(records)
    lines.extend([
        "## 重复与独立记录", "",
        f"- 重复组：{len(duplicates['duplicate_groups'])}；重复记录：{duplicates['duplicate_records']}；去重后独立记录：{duplicates['unique_records']}",
        f"> {duplicates['note']}",
        "",
        "## 高频词（候选主题，不是结论）",
        "",
    ])
    lines.extend(f"- {item['term']}：{item['count']}" for item in analysis["top_terms"][:20])
    if question:
        lines.extend(["", "## 与问题的匹配片段", ""])
        for item in matches[:10]:
            lines.append(f"- `{item['record_id']}`（{item['platform']}）：{item['excerpt']}")
    reconciliation = analysis["corpus_reconciliation"]
    lines.extend(["", "## 观察单元对账", ""])
    for unit, row in reconciliation["observation_units"].items():
        lines.append(
            "- %s：%d 条（%s）" % (
                unit, row["records"],
                "需求证据单元" if row["demand_facing"] else "非需求单元，不计入需求证据"))
    if reconciliation["merge_allowed"]:
        lines.append("- 合并判定：single_unit；只有一个观察单元，但记录数仍不等于用户数或需求强度。")
    else:
        lines.append(
            "- 合并判定：keep_separate；不同观察单元不能相加成一个样本总数，"
            "需求证据按单元分别阅读。")
        lines.append(
            "- 非需求记录：%d 条；需求证据单元：%s。" % (
                reconciliation["excluded_non_demand_records"],
                "、".join(reconciliation["demand_facing_units"]) or "无"))
    lines.append("> " + reconciliation["rule"])
    lines.extend(["", "## 分段（描述性）", ""])
    for dimension in ("platform", "claim_type", "corpus_role"):
        values = analysis["segments"].get(dimension) or []
        rendered = "；".join(
            f"{item['value']} {item['n']} 条" + ("（low_n）" if item["low_n"] else "")
            for item in values[:8]
        )
        lines.append(f"- {dimension}：{rendered or '无'}")
    coverage = analysis["time_coverage"]
    lines.extend([
        "",
        "## 时间覆盖",
        "",
        f"- 覆盖月份：{'、'.join(coverage['months']) or '无'}（{coverage['month_count']} 个月）",
        f"- 声明窗口：{json.dumps(coverage['window'], ensure_ascii=False) if coverage['window'] else '未配置'}",
        f"- 窗口外记录：{coverage['outside_window']} 条；窗口外记录需要单独解释。",
    ])
    lines.extend(["", "## 边界", "", analysis["boundary"]])
    (out_dir / "analysis.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"status": "analyzed", "analysis": str(out_dir / "analysis.json"), "markdown": str(out_dir / "analysis.md"), "records": len(unique)}
ANSWER_SCHEMA = "askovo.research-answer/1"
ANSWER_MIN_SUPPORT = 3  # n<3 is low_n everywhere else in the engine; go needs it met
ANSWER_STOPWORDS = set(
    "the and for with that this from are was were you your our not but have has had will "
    "can could should about into over under more most some such than then them they their "
    "there here what when where which who whom why how all any both each few other own same "
    "so too very just also a an of to in on at or be is it as by we do does did".split())
_STATUS_QUO_MARKERS = ("不做", "维持现状", "保持现状", "停止", "放弃", "暂缓",
                       "do nothing", "status quo", "stop the", "cancel the", "postpone")
def _answer_terms(text: str) -> list[str]:
    return [token for token in
            re.findall(r"[A-Za-z]{3,}|[\u4e00-\u9fff]{2,4}", str(text or "").lower())
            if token not in ANSWER_STOPWORDS]
def _cjk_bigrams(text: str) -> set[str]:
    chars = re.findall(r"[\u4e00-\u9fff]", str(text or ""))
    return {chars[i] + chars[i + 1] for i in range(len(chars) - 1)}
def _option_match_keys(options: list[str]) -> list[set[str]]:
    """Distinctive match keys per option: CJK bigrams + latin tokens.

    Bigrams shared by two options (e.g. 「摄像头」in every alternative) cannot
    distinguish anything, so they are dropped; an option whose keys are all
    shared falls back to its full key set instead of matching nothing.
    """
    raw = []
    for option in options:
        keys = set(_answer_terms(option))
        keys |= {bigram.lower() for bigram in _cjk_bigrams(option)}
        raw.append(keys)
    distinctive = []
    for index, keys in enumerate(raw):
        shared = set().union(*(raw[other] for other in range(len(raw)) if other != index)) \
            if len(raw) > 1 else set()
        distinctive.append(keys - shared or keys)
    return distinctive
def _is_counter_record(record: dict[str, Any]) -> bool:
    return (str(record.get("claim_type")) == "counter"
            or str(record.get("corpus_role")) in ("control", "substitute_rejector")
            or str(record.get("evidence_level")) == "E4-")
def _answer_ref(record: dict[str, Any]) -> dict[str, Any]:
    ref = {
        "record_id": str(record.get("record_id") or ""),
        "source_family": str(record.get("source_family") or ""),
        "source_ref": str(record.get("source_ref") or ""),
        "evidence_level": str(record.get("evidence_level") or ""),
        "excerpt": _evidence_text(record)[:120],
    }
    if record.get("capture_id"):
        ref["capture_id"] = str(record.get("capture_id"))
    if record.get("capture_url"):
        ref["url"] = str(record.get("capture_url"))
    return ref
def _chain_node_states(study_dir: Path) -> dict[str, Any]:
    path = study_dir / "04-findings" / "product-reasoning.json"
    try:
        reasoning = load_json(path)
    except (OSError, json.JSONDecodeError):
        return {"available": False, "note": "no readable product-reasoning.json"}
    chains = reasoning.get("chains") if isinstance(reasoning, dict) else None
    if not isinstance(chains, list) or not chains:
        return {"available": False, "note": "no chains written yet; nodes stay hypotheses"}
    states: dict[str, Any] = {}
    for chain in chains:
        if not isinstance(chain, dict):
            continue
        chain_id = str(chain.get("id") or "")
        nodes = chain.get("nodes") if isinstance(chain.get("nodes"), dict) else {}
        states[chain_id] = {
            str(node): str((node_data or {}).get("status") or "hypothesis")
            for node, node_data in nodes.items()
        }
    return {"available": True, "chains": states}
def _decision_option_entries(study: dict[str, Any]) -> list[dict[str, str]]:
    """Normalize declared decision options; direction is explicit data only.

    Supported shapes::

        "options": ["Run a pilot", "Stop"]
        "option_directions": {"option-A": "go", "option-B": "no_go"}
        "options": [{"id": "pilot", "label": "Run a pilot", "direction": "go"}]

    A missing direction stays missing. Guessing polarity from words such as
    "stop" inverts statements like "stop delaying and launch the pilot", so the
    formal answer never reads direction out of free text.
    """
    decision = study.get("decision") if isinstance(study.get("decision"), dict) else {}
    raw = decision.get("options") or []
    directions = decision.get("option_directions") \
        if isinstance(decision.get("option_directions"), dict) else {}
    entries: list[dict[str, str]] = []
    for index, item in enumerate(raw):
        fallback_id = "option-%s" % (chr(ord("A") + index) if index < 26 else index + 1)
        if isinstance(item, dict):
            label = str(item.get("label") or item.get("statement") or "").strip()
            option_id = str(item.get("id") or "").strip() or fallback_id
            direction = str(item.get("direction")
                            or directions.get(option_id) or "").strip().lower()
        else:
            label = str(item).strip()
            option_id = fallback_id
            direction = str(directions.get(option_id) or "").strip().lower()
        entries.append({
            "id": option_id,
            "label": label,
            "direction": direction if direction in ("go", "no_go") else "",
        })
    return entries
def _option_direction(entries: list[dict[str, str]],
                      option_id: str | None) -> tuple[str, str | None]:
    if not option_id:
        return "", None
    for entry in entries:
        if entry["id"] == option_id:
            return entry["direction"], entry["label"]
    return "", None
def _select_canonical_chain(chains: list[dict[str, Any]],
                            records: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str]:
    """Pick the chain the current question is decided on; never default to [0].

    One chain is unambiguous. With several, the latest named DecisionRecord
    names the live chain; without a record the answer asks for an explicit
    choice instead of projecting whichever chain happens to be first.
    """
    if len(chains) == 1:
        return chains[0], ""
    if records:
        latest = max(
            records,
            key=lambda item: (_version_int(item.get("version")),
                              str(item.get("recorded_at") or "")))
        chain_id = str(latest.get("chain_id") or "")
        for chain in chains:
            if str(chain.get("id") or "") == chain_id:
                return chain, ""
        return None, "最新 DecisionRecord 指向的链 %r 不在 chains 里" % chain_id
    return None, ("存在 %d 条推理链，且没有 DecisionRecord 指定当前问题对应哪一条"
                  % len(chains))
def _version_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0
