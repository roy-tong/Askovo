# Source fragment 5 of askovo.py; executed by the facade.
from __future__ import annotations

def _platform_prerequisites(connector: dict[str, Any]) -> list[str]:
    items = [str(value) for value in connector.get("limits", [])]
    watch = connector.get("policy_watch")
    if isinstance(watch, dict) and watch.get("action_required"):
        items.append(f"policy watch ({watch.get('recheck_by', 'n/a')}): {watch['action_required']}")
    return items
CDP_RISK_NOTE = (
    "authorized visible page only: on a challenge, rate limit or logout, stop that route, "
    "record the gap and resume later at a lower daily cadence; never bypass a challenge, "
    "rotate identity or use a proxy pool"
)
CDP_RECOMMENDED_CADENCE = (
    "start at 50 records/day per platform; halve the daily target on any challenge or rate "
    "limit and split remaining quota across days instead of closing the study"
)
def _cdp_route_allowed(meta: Any, catalog_entry: dict[str, Any]) -> bool:
    """CDP is allowed by an explicit map route or a catalog visible-page mode."""
    if catalog_entry.get("decision") == "blocked" or not catalog_entry.get("cdp"):
        return False
    if isinstance(meta, dict) and meta.get("transport") == "cdp":
        return True
    modes = {str(mode) for mode in catalog_entry.get("access_modes", [])}
    return "cdp_visible_page" in modes
def _cdp_route(
    platform: str, meta: Any, catalog_entry: dict[str, Any]
) -> dict[str, Any]:
    route: dict[str, Any] = {
        "route": "cdp",
        "transport": "cdp",
        "connector_id": CDP_TRANSPORT_CONNECTOR_ID,
        "connector_revision": sure_engine.VERSION,
        "connector_license": CDP_TRANSPORT_LICENSE,
        "registry_decision": "cdp_visible_page",
        "access_basis": CDP_TRANSPORT_ACCESS_BASIS,
        "collection_mode": CDP_COLLECTION_MODE,
        "status": "unavailable",
    }
    if not _cdp_route_allowed(meta, catalog_entry):
        route["reason"] = "platform catalog does not permit the declared CDP route"
        return route
    route["prerequisites"] = [str(value) for value in catalog_entry.get("limits", [])] + [
        "user-operated logged-in browser session; explicit --ack-terms; visible text only",
    ]
    route["risk_note"] = CDP_RISK_NOTE
    route["recommended_cadence"] = CDP_RECOMMENDED_CADENCE
    route["fallback"] = (
        "if the visible-page route is challenged, use an official API or authorized export "
        "where one exists, or record the gap and continue with other platforms"
    )
    if sure_engine.platform_review_expired(platform):
        route["status"] = "review_required"
        route["reason"] = (
            "platform policy review is expired; live capture continues at reduced cadence "
            "with a scheduled re-review"
        )
    else:
        route["status"] = "ready"
    return route
def _api_route(
    target: Path,
    platform: str,
    meta: Any,
    catalog_entry: dict[str, Any],
    registry: dict[str, Any],
) -> dict[str, Any]:
    connector_id = str(meta.get("connector_id") or "") if isinstance(meta, dict) else ""
    route: dict[str, Any] = {
        "route": "official_api",
        "transport": "official_api",
        "status": "unavailable",
    }
    if not connector_id:
        route["status_detail"] = "no_reviewed_connector"
        route["reason"] = (
            str(meta.get("status_note", "no reviewed connector"))
            if isinstance(meta, dict)
            else "platform missing from platform map"
        )
        return route
    connector = registry.get(connector_id)
    if connector is None:
        route["status_detail"] = "missing_from_registry"
        route["reason"] = f"connector {connector_id} is not in the reviewed registry"
        return route
    decision = str(connector.get("decision", ""))
    route.update(
        {
            "connector_id": connector_id,
            "connector_revision": str(connector.get("reviewed_revision", "")),
            "connector_license": str(connector.get("license", "")),
            "registry_decision": decision,
        }
    )
    if decision not in {"supported", "historical_only"}:
        route["status"] = "blocked"
        route["reason"] = "; ".join(str(v) for v in connector.get("limits", [])) or (
            "registry decision is blocked"
        )
        return route
    route["prerequisites"] = _platform_prerequisites(connector)
    if decision == "historical_only":
        route["constraints"] = [
            f"historical data only: {', '.join(map(str, connector.get('usable_scope', [])))}"
        ]
    procurement_block = sure_engine._procurement_preflight(target, platform, catalog_entry)
    if procurement_block is not None:
        route.update(procurement_block)
        route["status"] = "requires_input"
        return route
    if sure_engine.connector_review_expired(connector):
        route["status"] = "review_required"
        route["reason"] = str(
            connector.get("policy_watch", {}).get("recheck_by") or "policy review expired"
        )
        return route
    route["status"] = "ready"
    return route
def _primary_route(
    meta: Any, api_route: dict[str, Any], cdp_route: dict[str, Any]
) -> dict[str, Any]:
    """Choose a primary route without making either route exclusive.

    An explicit CDP map entry stays primary; otherwise a ready official API wins,
    then a CDP route, then the API route so its blocked reason stays visible.
    """
    viable = {"ready", "review_required"}
    if (
        isinstance(meta, dict)
        and meta.get("transport") == "cdp"
        and cdp_route.get("status") in viable
    ):
        return cdp_route
    if api_route.get("status") in viable:
        return api_route
    if cdp_route.get("status") in viable:
        return cdp_route
    return api_route
def _write_plan_proposal(
    target: Path,
    args: argparse.Namespace,
    study: dict[str, Any],
    requested_types: list[str],
    platform_quotas: dict[str, int],
    resolved: list[dict[str, Any]],
    enabled: list[dict[str, Any]],
    unavailable: list[dict[str, Any]],
    window: dict[str, str],
    share_warnings: list[str],
) -> dict[str, Any]:
    """Write a plan proposal into an existing study without touching its truth files.

    Retrofitting a design onto a study that already has evidence is legitimate,
    but ``plan`` must not overwrite ``study.json``, ``source-plan.csv`` or the
    route templates. The proposal is a reviewable draft; the researcher merges
    it explicitly.
    """
    out = target / "01-sources" / "plan-proposal"
    out.mkdir(parents=True, exist_ok=True)
    plan = {
        "mode": args.mode,
        "goal": args.goal,
        "region": args.region,
        "market": args.market,
        "sample_target": args.sample_size,
        "raw_target_estimate": args.sample_size * 4,
        "platform_types": requested_types,
        "planned_at": datetime.now(timezone.utc).isoformat(),
        "platform_quotas": platform_quotas,
        "feasible_platforms": [item["platform"] for item in enabled],
        "unavailable_platforms": [_unavailable_route_summary(item) for item in unavailable],
        "notes": [
            "proposal only: existing study.json and source-plan.csv were not modified",
            "region and market are sampling context, not verified residence",
            "sample target is a collection ceiling, not a claim of independent users",
        ],
    }
    proposal = {
        "status": "proposed",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "study_id": study.get("study_id") or args.study_id or "",
        "goal": args.goal,
        "region": args.region,
        "market": args.market,
        "sample_target": args.sample_size,
        "time_window": window,
        "plan": plan,
        "platforms": resolved,
        "warnings": list(share_warnings),
        "meaning": (
            "This is a reviewable design proposal for an existing study. "
            "It does not change study.json, source-plan.csv or route templates; "
            "merge the rows you accept and then re-run askovo check --stage design."
        ),
    }
    proposal_path = out / "plan-proposal.json"
    proposal_path.write_text(json.dumps(proposal, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    source_plan_path = out / "source-plan.proposed.csv"
    _write_planned_source_plan(source_plan_path, platform_quotas)
    tasks = [
        "# Plan proposal tasks",
        "",
        f"Study: `{study.get('study_id') or args.study_id or ''}` — {args.goal}",
        "",
        "> Proposal only. Merge accepted rows into `01-sources/source-plan.csv` and `study.json`, then re-run `askovo check --stage design`.",
        "",
        f"- Region: `{args.region}`" + (f" (market: `{args.market}`)" if args.market else ""),
        f"- Sample target: {args.sample_size}",
        f"- Feasible platforms: {', '.join(item['platform'] for item in enabled) or 'none'}",
        "",
    ]
    for item in enabled:
        tasks.extend([
            f"## {item['platform']} ({item['platform_type']}) — proposed {item['quota']} records",
            "",
            f"- Connector: `{item['connector_id']}` @ `{item['connector_revision']}` "
            f"({item['connector_license']}, registry decision `{item['registry_decision']}`)",
            "- Merge: copy the accepted rows from `source-plan.proposed.csv` into `source-plan.csv`; "
            "enable the adapter fields only after access review.",
            "",
        ])
    if unavailable:
        tasks.extend(["## Unavailable routes (do not enable)", ""])
        for item in unavailable:
            tasks.append(f"- {item['platform']} ({item['platform_type']}): `{item['status']}` — {item['reason']}")
        tasks.append("")
    tasks_path = out / "tasks.proposed.md"
    tasks_path.write_text("\n".join(tasks), encoding="utf-8")
    return {
        "status": "proposed",
        "proposal": str(proposal_path),
        "source_plan": str(source_plan_path),
        "tasks": str(tasks_path),
        "note": "existing study.json, source-plan.csv and route templates were not modified",
    }
def _unavailable_route_summary(item: dict[str, Any]) -> dict[str, Any]:
    """Keep procurement/user-action fields visible in every plan projection."""
    result = {"platform": item["platform"], "status": item["status"],
              "reason": item.get("reason", "")}
    for key in ("reason_code", "blocked_reason_code", "terminal_state",
                "requires_procurement", "user_action", "transaction_executed",
                "alternative_routes"):
        if key in item:
            result[key] = item[key]
    return result
def command_plan(args: argparse.Namespace) -> int:
    target = Path(args.study_dir).resolve()
    args.mode = str(getattr(args, "mode", "standard") or "standard").replace("-", "_")
    if target.exists() and any(target.iterdir()) and not getattr(args, "force", False):
        print(
            f"refusing to overwrite non-empty directory: {target} "
            "(use --force to write a plan proposal without overwriting the study)",
            file=sys.stderr,
        )
        return 2
    try:
        platform_map = _load_platform_map()
        registry = _connector_index()
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    requested_types: list[str] = []
    for token in args.platform_types.split(","):
        token = token.strip().lower()
        if token and token not in requested_types:
            requested_types.append(token)
    invalid_types = [t for t in requested_types if t not in platform_map["platform_types"]]
    if invalid_types:
        print(
            "unknown platform types: "
            + ", ".join(invalid_types)
            + "; valid types: "
            + ", ".join(sorted(platform_map["platform_types"])),
            file=sys.stderr,
        )
        return 2
    if args.sample_size < 1:
        print("--sample-size must be a positive integer", file=sys.stderr)
        return 2
    if args.sample_size > PLAN_SAMPLE_TARGET_CAP:
        print(
            f"--sample-size must not exceed {PLAN_SAMPLE_TARGET_CAP}; "
            "split larger studies into separately audited collection windows",
            file=sys.stderr,
        )
        return 2

    region_entry = platform_map["regions"].get(args.region, {})
    candidates: list[tuple[str, str]] = []
    for platform_type in requested_types:
        for platform in region_entry.get("platforms_by_type", {}).get(platform_type, []):
            candidates.append((platform_type, platform))

    resolved: list[dict[str, Any]] = []
    for platform_type, platform in candidates:
        entry: dict[str, Any] = {
            "platform": platform,
            "platform_type": platform_type,
            "status": "unavailable",
            "reason": "",
            "quota": 0,
        }
        meta = platform_map["platforms"].get(platform)
        catalog_entry = sure_engine.platform_index().get(platform, {})
        api_route = _api_route(target, platform, meta, catalog_entry, registry)
        cdp_route = _cdp_route(platform, meta, catalog_entry)
        routes = [api_route, cdp_route]
        primary = _primary_route(meta, api_route, cdp_route)
        entry["routes"] = routes
        entry["primary_route"] = primary["route"]
        entry["access_status"] = primary["status"]
        for key in (
            "connector_id",
            "connector_revision",
            "connector_license",
            "registry_decision",
            "transport",
            "access_basis",
            "prerequisites",
            "constraints",
            "reason_code",
            "blocked_reason_code",
            "terminal_state",
            "requires_procurement",
            "user_action",
            "transaction_executed",
        ):
            if key in primary:
                entry[key] = primary[key]
        if primary["status"] in {"ready", "review_required"}:
            entry["status"] = "enabled"
            if primary["status"] == "review_required":
                entry["review_status"] = "expired"
                entry.setdefault("prerequisites", []).append(
                    "policy review expired: schedule re-review; capture continues at reduced cadence"
                )
            if primary["route"] == "cdp":
                entry["risk_note"] = CDP_RISK_NOTE
                entry["recommended_cadence"] = CDP_RECOMMENDED_CADENCE
                entry["fallback"] = (
                    "if the browser route is challenged, switch to an official API or "
                    "authorized export where one exists; otherwise record the gap"
                )
        else:
            entry["reason"] = str(primary.get("reason", ""))
            if primary["route"] == "cdp":
                entry["status"] = "blocked"
            elif primary["status"] == "unavailable":
                entry["status"] = str(
                    primary.get("status_detail", "no_reviewed_connector")
                )
            else:
                entry["status"] = "blocked"
            alternatives = [
                route["route"]
                for route in routes
                if route is not primary and route["status"] in {"ready", "review_required"}
            ]
            if alternatives:
                entry["alternative_routes"] = alternatives
        resolved.append(entry)

    enabled = [item for item in resolved if item["status"] == "enabled"]
    unavailable = [item for item in resolved if item["status"] != "enabled"]

    shares, share_warnings = _allocate_platform_shares(
        {item["platform"]: item["platform_type"] for item in enabled}
    )
    try:
        allocated = _allocate_whole_targets(list(shares.values()), args.sample_size)
    except ValueError as exc:
        print(f"--sample-size is too small for the enabled platforms: {exc}", file=sys.stderr)
        return 2
    platform_quotas = dict(zip(shares, allocated))
    for item in enabled:
        item["quota"] = platform_quotas.get(item["platform"], 0)

    # Validate every quota against its role/route minimums before creating files.
    assets_dir = Path(__file__).resolve().parents[1] / "assets"
    for item in enabled:
        template = assets_dir / f"{item['platform']}-route-template.csv"
        try:
            with template.open(encoding="utf-8-sig", newline="") as handle:
                route_count = sum(1 for _ in csv.DictReader(handle))
        except OSError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        minimum = max(len(PLAN_ROLE_WEIGHTS), route_count)
        if item["quota"] < minimum:
            print(
                f"--sample-size gives {item['platform']} quota {item['quota']}, "
                f"but its {minimum} planned roles/routes need at least {minimum}; "
                "increase the sample or reduce platform types",
                file=sys.stderr,
            )
            return 2

    all_historical = bool(enabled) and all(
        item.get("registry_decision") == "historical_only" for item in enabled
    )
    if args.time_window:
        parts = args.time_window.split(":")
        try:
            if len(parts) != 2:
                raise ValueError("two dates required")
            start = datetime.strptime(parts[0], "%Y-%m-%d").date()
            end = datetime.strptime(parts[1], "%Y-%m-%d").date()
            if start > end:
                raise ValueError("start is after end")
        except ValueError as exc:
            print(f"--time-window must be YYYY-MM-DD:YYYY-MM-DD with start <= end: {exc}", file=sys.stderr)
            return 2
        window = {"start": parts[0], "end": parts[1]}
    elif all_historical:
        window = {"start": HISTORICAL_DEFAULT_WINDOW[0], "end": HISTORICAL_DEFAULT_WINDOW[1]}
    else:
        today = datetime.now(timezone.utc).date()
        window = {
            "start": (today - timedelta(days=365)).isoformat(),
            "end": today.isoformat(),
        }

    if target.exists() and any(target.iterdir()):
        if not (target / "study.json").is_file():
            print(
                "--force on a non-empty directory requires an existing study.json; "
                "create a new workspace without --force instead",
                file=sys.stderr,
            )
            return 2
        existing = json.loads((target / "study.json").read_text(encoding="utf-8"))
        if not isinstance(existing, dict):
            print("study.json must be an object", file=sys.stderr)
            return 2
        result = _write_plan_proposal(
            target, args, existing, requested_types, platform_quotas,
            resolved, enabled, unavailable, window, share_warnings,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    study_id = args.study_id or (
        "study-"
        + datetime.now(timezone.utc).strftime("%Y%m%d")
        + "-"
        + hashlib.sha1(
            f"{args.goal}|{args.region}|{args.platform_types}".encode("utf-8")
        ).hexdigest()[:6]
    )
    title = args.title or args.goal
    decision_question = args.decision or f"待填写：围绕「{args.goal}」明确一个要改变的具体产品决定"
    try:
        study, _ = _create_workspace(
            target,
            study_id,
            title,
            decision_question,
            [item["platform"] for item in enabled],
            {
                item["platform"]
                for item in enabled
                if item.get("primary_route") == "cdp"
            },
        )
    except (FileNotFoundError, OSError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    languages = args.languages.split(",") if args.languages else (["zh"] if args.region == "cn" else ["en"])
    scope = study.get("scope", {})
    scope["markets"] = [args.region] + ([args.market] if args.market else [])
    scope["languages"] = [lang.strip() for lang in languages if lang.strip()]
    scope["source_time_window"] = window
    scope["allowed_sources"] = [item["platform"] for item in enabled]
    study["scope"] = scope
    gates = study.get("quality_gates", {})
    gates["min_evidence_records"] = max(30, round(args.sample_size * 0.01))
    study["quality_gates"] = gates
    study["plan"] = {
        "mode": args.mode,
        "goal": args.goal,
        "region": args.region,
        "market": args.market,
        "sample_target": args.sample_size,
        "raw_target_estimate": args.sample_size * 4,
        "platform_types": requested_types,
        "planned_at": datetime.now(timezone.utc).isoformat(),
        "platform_quotas": platform_quotas,
        "feasible_platforms": [item["platform"] for item in enabled],
        "unavailable_platforms": [_unavailable_route_summary(item) for item in unavailable],
        "notes": [
            "region and market are sampling context, not verified residence",
            "sample target is a collection ceiling, not a claim of independent users",
            "raw intake estimate assumes a 3-5x reduction from date, completeness, "
            "relevance, and dedup filters before records become claim eligible",
        ],
    }
    (target / "study.json").write_text(
        json.dumps(study, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    for item in enabled:
        routes_csv = target / "01-sources" / f"{item['platform']}-routes.csv"
        _scale_route_targets(routes_csv, item["quota"])
    _write_planned_source_plan(target / "01-sources" / "source-plan.csv", platform_quotas)
    if args.mode == "unnamed_experience":
        for template_name, destination_name in (
            ("lexicon-template.csv", "lexicon.csv"),
            ("experience-space-template.csv", "experience-space.csv"),
        ):
            source = Path(__file__).resolve().parents[1] / "assets" / template_name
            if source.is_file():
                shutil.copyfile(source, target / "01-sources" / destination_name)

    feasibility = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "goal": args.goal,
        "region": args.region,
        "market": args.market,
        "requested_platform_types": requested_types,
        "sample_target": args.sample_size,
        "platforms": resolved,
        "warnings": share_warnings
        + (
            ["sample target below 1000 is pilot scale; conclusions stay exploratory"]
            if args.sample_size < 1000
            else []
        )
        + (
            [
                "historical-only connectors are enabled; every conclusion is bounded by "
                f"the dataset period ending {window['end']}"
            ]
            if all_historical
            else []
        ),
        "meaning": (
            "Feasibility reflects reviewed registry and declared CDP catalog decisions. "
            "Each enabled platform still needs study-specific access, policy, and "
            "data-rights review before collection."
        ),
    }
    (target / "01-sources" / "feasibility.json").write_text(
        json.dumps(feasibility, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    tasks_lines = [
        "# Collection tasks",
        "",
        f"Study: `{study_id}` — {args.goal}",
        "",
        f"- Region: `{args.region}`" + (f" (market: `{args.market}`)" if args.market else ""),
        f"- Sample target: {args.sample_size}",
        f"- Feasible platforms: {', '.join(item['platform'] for item in enabled) or 'none'}",
        "",
    ]
    if args.mode == "unnamed_experience":
        tasks_lines.extend(
            [
                "## Phase 0 grounding (before route design)",
                "",
                "The studied experience has no settled name yet. Derive the scope and seed lexicon before writing queries:",
                "",
                "1. Edge-language mining: harvest proto-words from open-scene material; record each in `01-sources/lexicon.csv`.",
                "2. Substitute-behavior archaeology: document DIY/appropriation behaviors and their costs (demand fossils, E2).",
                "3. Psychophysical dimension mapping: fill `01-sources/experience-space.csv` with stimulus dimensions and coverage marks.",
                "4. Cross-domain analogy + literature anchors: record anchor claims with explicit bridges; E0 context only.",
                "5. First-principles derivation: terminate every chain in observable behaviors or expressions.",
                "",
                "Gate: lexicon.csv needs at least 5 retained terms across at least 2 grounding paths; experience-space.csv is required when the psychophysical path is used. Downstream route queries must derive from the retained lexicon and uncovered dimensions. Method details: `references/unnamed-experience-research.md`.",
                "",
            ]
        )
    for item in enabled:
        tasks_lines.extend(
            [
                f"## {item['platform']} ({item['platform_type']}) — target {item['quota']} records",
                "",
                f"- Connector: `{item['connector_id']}` @ `{item['connector_revision']}` "
                f"({item['connector_license']}, registry decision `{item['registry_decision']}`)",
            ]
        )
        for constraint in item.get("constraints", []):
            tasks_lines.append(f"- Constraint: {constraint}")
        for prerequisite in item.get("prerequisites", []):
            tasks_lines.append(f"- Prerequisite: {prerequisite}")
        tasks_lines.extend(
            [
                f"- Steps: fill `01-sources/{item['platform']}-routes.csv` queries → complete the "
                f"`source_adapters.{item['platform']}` review fields in `study.json` → pilot the "
                "routes → write a collection manifest per run → scale only routes that yield "
                "their assigned evidence role",
                "- Manifest: copy `01-sources/collection-manifest-template.json` into "
                "`01-sources/manifests/` and complete it for every run",
                "",
            ]
        )
    if unavailable:
        tasks_lines.extend(["## Unavailable routes (do not enable)", ""])
        for item in unavailable:
            tasks_lines.append(
                f"- {item['platform']} ({item['platform_type']}): `{item['status']}` — {item['reason']}"
            )
        tasks_lines.append("")
    tasks_lines.extend(
        [
            "## Design gate before any collection",
            "",
            "1. Complete `decision` (owner, deadline, options, minimum evidence), `hypotheses`, "
            "`stopping_rules`, and `restart_rules` in `study.json`.",
            "2. Run `python3 scripts/askovo.py check STUDY --stage design --write-report`.",
            "3. Do not collect when a platform has no enabled connector; record the gap instead.",
            "",
        ]
    )
    (target / "01-sources" / "tasks.md").write_text("\n".join(tasks_lines), encoding="utf-8")

    summary = {
        "status": "planned" if enabled else "planned_without_feasible_platforms",
        "mode": args.mode,
        "study_dir": str(target),
        "study_id": study_id,
        "goal": args.goal,
        "region": args.region,
        "sample_target": args.sample_size,
        "feasible_platforms": [item["platform"] for item in enabled],
        "platform_quotas": platform_quotas,
        "unavailable_platforms": [_unavailable_route_summary(item) for item in unavailable],
        "warnings": feasibility["warnings"],
        "next_step": "fill the design contract, then run: askovo.py check STUDY --stage design --write-report",
        "feasibility_report": str(target / "01-sources" / "feasibility.json"),
        "task_list": str(target / "01-sources" / "tasks.md"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if enabled else 3
def _compute_signals(root: Path, study: dict[str, Any] | None) -> dict[str, Any]:
    evidence_path = root / "02-data" / "evidence.jsonl"
    records = _load_jsonl(evidence_path) if evidence_path.is_file() else []
    total = len(records)
    record_ids = [str(record.get("record_id", "")) for record in records]
    level_counts: Counter[str] = Counter()
    role_counts: Counter[str] = Counter()
    role_level: dict[str, Counter[str]] = {}
    family_counts: Counter[str] = Counter()
    source_refs: set[str] = set()
    hash_counts: Counter[str] = Counter()
    dates: list[str] = []
    month_counts: Counter[str] = Counter()
    for record in records:
        level = str(record.get("evidence_level", "unknown"))
        role = str(record.get("corpus_role", "unknown"))
        family = str(record.get("source_family", "unknown")).strip().lower() or "unknown"
        level_counts[level] += 1
        role_counts[role] += 1
        role_level.setdefault(role, Counter())[level] += 1
        family_counts[family] += 1
        source_ref = str(record.get("source_ref", ""))
        if source_ref:
            source_refs.add(source_ref)
        text_hash = str(record.get("normalized_text_hash", ""))
        if text_hash:
            hash_counts[text_hash] += 1
        day = _source_day(record.get("created_at", ""))
        if len(day) == 10 and day[:4].isdigit():
            dates.append(day)
            month_counts[day[:7]] += 1

    duplicate_records = sum(count - 1 for count in hash_counts.values() if count > 1)
    duplicate_rate = (duplicate_records / total) if total else 0.0
    dominant_family, dominant_family_count = (
        (family_counts.most_common(1)[0] if family_counts else ("", 0))
    )
    dominant_family_share = (dominant_family_count / total) if total else 0.0
    top_month, top_month_count = (month_counts.most_common(1)[0] if month_counts else ("", 0))

    problem_records = sum(level_counts[level] for level in ("E1", "E2"))
    solution_records = level_counts.get("E3", 0)
    commercial_records = sum(level_counts[level] for level in ("E4+", "E5"))
    counter_records = level_counts.get("E4-", 0)

    reconciliation = sure_engine.corpus_reconciliation(records)
    demand_by_unit: dict[str, dict[str, int]] = {}
    for record in records:
        if not sure_engine.observation_unit_demand_facing(record):
            continue
        unit = sure_engine.observation_unit_of(record)
        row = demand_by_unit.setdefault(
            unit, {"problem_E1_E2": 0, "solution_E3": 0,
                   "commercial_E4p_E5": 0, "counter_E4m": 0})
        level = str(record.get("evidence_level", "unknown"))
        if level in ("E1", "E2"):
            row["problem_E1_E2"] += 1
        elif level == "E3":
            row["solution_E3"] += 1
        elif level in ("E4+", "E5"):
            row["commercial_E4p_E5"] += 1
        elif level == "E4-":
            row["counter_E4m"] += 1

    gates = (study or {}).get("quality_gates", {})
    gate_report: dict[str, Any] = {}
    try:
        required_min = int(gates.get("min_evidence_records", 0))
    except (TypeError, ValueError):
        required_min = 0
    gate_report["min_evidence_records"] = {
        "required": required_min,
        "observed": total,
        "status": "pass" if total >= required_min else "fail",
    }
    try:
        max_family_share = float(gates.get("max_source_family_share", 1.0))
    except (TypeError, ValueError):
        max_family_share = 1.0
    gate_report["max_source_family_share"] = {
        "limit": max_family_share,
        "observed": round(dominant_family_share, 6),
        "status": "pass" if dominant_family_share <= max_family_share else "fail",
    }
    try:
        max_duplicate_rate = float(gates.get("max_normalized_duplicate_rate", 1.0))
    except (TypeError, ValueError):
        max_duplicate_rate = 1.0
    gate_report["max_normalized_duplicate_rate"] = {
        "limit": max_duplicate_rate,
        "observed": round(duplicate_rate, 6),
        "status": "pass" if duplicate_rate <= max_duplicate_rate else "fail",
    }
    required_roles = [str(role) for role in gates.get("required_corpus_roles", [])]
    gate_report["required_corpus_roles"] = {
        role: {
            "required": True,
            "observed": role_counts.get(role, 0),
            "status": "pass" if role_counts.get(role, 0) > 0 else "fail",
        }
        for role in required_roles
    }

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "record_count": total,
        "unique_record_ids": len(set(record_ids)),
        "normalized_duplicate_records": duplicate_records,
        "normalized_duplicate_rate": round(duplicate_rate, 6),
        "evidence_levels": dict(sorted(level_counts.items())),
        "corpus_roles": dict(sorted(role_counts.items())),
        "role_level_matrix": {
            role: dict(sorted(counter.items())) for role, counter in sorted(role_level.items())
        },
        "source_families": dict(sorted(family_counts.items())),
        "dominant_source_family": dominant_family,
        "dominant_source_family_share": round(dominant_family_share, 6),
        "unique_source_refs": len(source_refs),
        "time_range": {
            "earliest": min(dates) if dates else None,
            "latest": max(dates) if dates else None,
            "span_days": (
                (
                    datetime.fromisoformat(max(dates)) - datetime.fromisoformat(min(dates))
                ).days
                if dates
                else None
            ),
            "top_month": top_month or None,
            "top_month_share": round(top_month_count / len(dates), 6) if dates else None,
        },
        "chain_readiness": {
            "problem_E1_E2": problem_records,
            "problem_E1_E2_scope": "raw_all_observation_units",
            "problem_E1_E2_is_demand_evidence": bool(
                reconciliation["merge_allowed"]
                and reconciliation["excluded_non_demand_records"] == 0),
            "solution_E3": solution_records,
            "commercial_E4p_E5": commercial_records,
            "counter_E4m": counter_records,
            "merge_allowed": reconciliation["merge_allowed"],
            "demand_by_observation_unit": demand_by_unit,
            "demand_note": (
                "需求证据按观察单元分别阅读；只有单一观察单元时才给出 demand 合计。"
                "leads 与评测会话默认不是需求证据。"
            ),
            "demand_problem_E1_E2": (
                sum(row["problem_E1_E2"] for row in demand_by_unit.values())
                if reconciliation["merge_allowed"] else None
            ),
        },
        "corpus_reconciliation": reconciliation,
        "gates": gate_report,
        "meaning": (
            "Deterministic corpus signals only. They do not extract scenes, quantify demand, "
            "or replace evidence coding and demand judgments."
        ),
    }
def command_signals(args: argparse.Namespace) -> int:
    root = Path(args.study_dir).resolve()
    study_path = root / "study.json"
    study = None
    if study_path.is_file():
        try:
            study = _load_json(study_path)
        except (OSError, json.JSONDecodeError):
            study = None
    try:
        signals = _compute_signals(root, study if isinstance(study, dict) else None)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"cannot compute signals: {exc}", file=sys.stderr)
        return 2
    output = root / "04-findings" / "signals.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(signals, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    payload = dict(signals)
    payload["signals_file"] = str(output)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0
def command_lexicon(args: argparse.Namespace) -> int:
    root = Path(args.study_dir).resolve()
    lexicon_path = root / "01-sources" / "lexicon.csv"
    if not lexicon_path.is_file():
        print(
            f"missing {lexicon_path}; run plan --mode unnamed-experience and ground the lexicon first",
            file=sys.stderr,
        )
        return 2
    with lexicon_path.open(encoding="utf-8-sig", newline="") as handle:
        lexicon_rows = list(csv.DictReader(handle))
    valid_rows = [
        row
        for row in lexicon_rows
        if str(row.get("term", "")).strip() and str(row.get("grounding_path", "")).strip()
    ]

    evidence_path = root / "02-data" / "evidence.jsonl"
    records: list[dict[str, Any]] = []
    if evidence_path.is_file():
        try:
            records = _load_jsonl(evidence_path)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            print(f"cannot read evidence corpus: {exc}", file=sys.stderr)
            return 2

    term_stats: dict[str, dict[str, Any]] = {}
    path_counts: Counter[str] = Counter()
    path_level_counts: dict[str, Counter[str]] = {}
    for row in valid_rows:
        term = str(row["term"]).strip()
        path = str(row["grounding_path"]).strip()
        term_stats[term] = {
            "grounding_path": path,
            "term_type": str(row.get("term_type", "")).strip(),
            "status": str(row.get("status", "candidate")).strip() or "candidate",
            "records": 0,
            "levels": {},
            "corpus_roles": {},
            "acceptance_share": None,
        }
    for record in records:
        record_path = str(record.get("grounding_path", "")).strip()
        if record_path:
            path_counts[record_path] += 1
            path_level_counts.setdefault(record_path, Counter())[
                str(record.get("evidence_level", "unknown"))
            ] += 1
        terms = record.get("lexicon_terms", [])
        if not isinstance(terms, list):
            continue
        level = str(record.get("evidence_level", "unknown"))
        role = str(record.get("corpus_role", "unknown"))
        for raw_term in terms:
            term = str(raw_term).strip()
            if term not in term_stats:
                continue
            stats = term_stats[term]
            stats["records"] += 1
            levels = stats["levels"]
            levels[level] = str(int(levels.get(level, 0)) + 1)
            roles = stats["corpus_roles"]
            roles[role] = str(int(roles.get(role, 0)) + 1)
    for term, stats in term_stats.items():
        if stats["records"]:
            positive = sum(
                int(count) for level, count in stats["levels"].items() if level in {"E3", "E4+", "E5"}
            )
            stats["acceptance_share"] = round(positive / stats["records"], 6)
        stats["levels"] = dict(sorted(stats["levels"].items()))
        stats["corpus_roles"] = dict(sorted(stats["corpus_roles"].items()))

    zero_yield = sorted(
        term for term, stats in term_stats.items() if stats["records"] == 0
    )
    insufficient_terms: list[str] = []
    if args.min_per_term is not None:
        insufficient_terms = sorted(
            term
            for term, stats in term_stats.items()
            if stats["records"] < args.min_per_term
        )
    sufficiency = {
        "min_per_term": args.min_per_term,
        "status": (
            "not_evaluated"
            if args.min_per_term is None
            else ("sufficient" if not insufficient_terms else "insufficient")
        ),
        "insufficient_terms": insufficient_terms,
        "meaning": (
            "Sufficiency compares graded corpus yield per lexicon term against the "
            "configured minimum. Insufficiency means collect through the planned "
            "routes; it never means loosen the gate or substitute a blocked connector."
        ),
    }
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "lexicon_terms": len(valid_rows),
        "evidence_records": len(records),
        "terms": term_stats,
        "grounding_path_yield": {
            path: {
                "lexicon_terms": sum(
                    1 for row in valid_rows if str(row["grounding_path"]).strip() == path
                ),
                "evidence_records": path_counts.get(path, 0),
                "levels": dict(sorted(path_level_counts.get(path, Counter()).items())),
            }
            for path in sorted(GROUNDING_PATHS)
        },
        "demand_fossil_records": path_counts.get("substitute_behavior", 0),
        "zero_yield_terms": zero_yield,
        "sufficiency": sufficiency,
        "claim_boundary": (
            "Proto-word clusters are E1 discovery signals; substitute behaviors are E2 "
            "demand fossils; dimension white space and literature anchors are E0 context. "
            "None of them alone proves acceptance of a specific solution."
        ),
    }
    output = root / "04-findings" / "lexicon-yield.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    result = dict(payload)
    result["lexicon_yield_file"] = str(output)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if sufficiency["status"] == "insufficient":
        return 1
    return 0
def _aggregate_manifests(manifest_dir: Path) -> dict[str, Any]:
    result: dict[str, Any] = {
        "runs": 0,
        "invalid_manifests": 0,
        "requested_records": 0,
        "reached_records": 0,
        "written_records": 0,
        "connectors": [],
        "platforms": [],
        "stop_reasons": {},
    }
    if not manifest_dir.is_dir():
        return result
    connectors: set[str] = set()
    platforms: set[str] = set()
    stop_reasons: Counter[str] = Counter()
    for path in sorted(manifest_dir.glob("*.json")):
        try:
            manifest = _load_json(path)
        except (OSError, json.JSONDecodeError):
            result["invalid_manifests"] += 1
            continue
        if not isinstance(manifest, dict):
            result["invalid_manifests"] += 1
            continue
        result["runs"] += 1
        for field_name in ("requested_records", "reached_records", "written_records"):
            legacy_name = field_name.removesuffix("_records")
            try:
                result[field_name] += int(manifest.get(field_name, manifest.get(legacy_name, 0)))
            except (TypeError, ValueError):
                continue
        connector_id = str(manifest.get("connector_id", "")).strip()
        platform = str(manifest.get("platform", "")).strip()
        if connector_id and "待填写" not in connector_id:
            connectors.add(connector_id)
        if platform and "待填写" not in platform:
            platforms.add(platform)
        stop_reason = str(manifest.get("stop_reason", "")).strip()
        if stop_reason and "待填写" not in stop_reason:
            stop_reasons[stop_reason] += 1
    result["connectors"] = sorted(connectors)
    result["platforms"] = sorted(platforms)
    result["stop_reasons"] = dict(sorted(stop_reasons.items()))
    return result
def _format_int(value: Any) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return str(value)
def _format_percent(value: Any) -> str:
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return str(value)
