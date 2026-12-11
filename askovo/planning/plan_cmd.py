"""Askovo package module: ``askovo.planning.plan_cmd``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import argparse
import csv
from datetime import datetime
import hashlib
import json
import shutil
import sys
import tempfile
from datetime import timedelta
from datetime import timezone

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import sure_engine  # noqa: E402

from askovo.audit.models import (
    ASKOVO_VERSION,
    CDP_COLLECTION_MODE,
    CDP_TRANSPORT_ACCESS_BASIS,
    CDP_TRANSPORT_CONNECTOR_ID,
    CDP_TRANSPORT_LICENSE,
    _connector_index,
    _load_connector_registry,
    _load_json,
    _load_platform_map,
)
from askovo.audit.reporting import command_audit
from askovo.core.paths import ASSETS, REPO_ROOT, SKILL_ROOT
from askovo.planning.allocation import (
    CDP_RECOMMENDED_CADENCE,
    CDP_RISK_NOTE,
    HISTORICAL_DEFAULT_WINDOW,
    PLAN_ROLE_WEIGHTS,
    PLAN_SAMPLE_TARGET_CAP,
    _allocate_platform_shares,
    _allocate_whole_targets,
    _api_route,
    _cdp_route,
    _primary_route,
    _scale_route_targets,
    _unavailable_route_summary,
    _write_plan_proposal,
    _write_planned_source_plan,
)


def _cdp_adapter_config() -> dict[str, Any]:
    """Adapter declaration for the first-party CDP transport on any platform."""
    return {
        "enabled": True,
        "researcher_role": "external_third_party",
        "connector_id": CDP_TRANSPORT_CONNECTOR_ID,
        "connector_revision": ASKOVO_VERSION,
        "connector_license": CDP_TRANSPORT_LICENSE,
        "collection_mode": CDP_COLLECTION_MODE,
        "access_basis": CDP_TRANSPORT_ACCESS_BASIS,
        "policy_status": "approved_for_study",
        "terms_reviewed_at": "待填写",
        "data_rights_reviewed_at": "待填写",
        "data_rights_basis": "待填写",
        "retention_rule": "待填写",
        "allow_personal_data": False,
        "min_unique_contexts": 3,
        "max_context_share": 0.5,
        "max_single_day_share": 0.35,
        "require_original_source": True,
        "treat_ai_summaries_as_discovery_only": True,
    }


def _create_workspace(
    target: Path,
    study_id: str,
    title: str,
    decision: str,
    platforms: list[str],
    cdp_platforms: set[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    template = ASSETS / "study-template"
    if not template.is_dir():
        raise FileNotFoundError(f"study template not found: {template}")
    target.mkdir(parents=True, exist_ok=True)
    shutil.copytree(template, target, dirs_exist_ok=True)
    connector_template_files = {
        template.parent / "collection-manifest-template.json": (
            target / "01-sources" / "collection-manifest-template.json"
        ),
        template.parent / "raw-connector-envelope-template.jsonl": (
            target / "02-data" / "raw" / "raw-connector-envelope-template.jsonl"
        ),
    }
    for source, destination in connector_template_files.items():
        if source.is_file():
            shutil.copyfile(source, destination)
    study_path = target / "study.json"
    study = _load_json(study_path)
    study["study_id"] = study_id
    study["title"] = title
    study["method_version"] = ASKOVO_VERSION
    study["decision"]["question"] = decision
    cdp_platforms = set(cdp_platforms or ())
    platform_templates: list[str] = []
    for platform in sorted(set(platforms)):
        source = template.parent / f"{platform}-route-template.csv"
        destination = target / "01-sources" / f"{platform}-routes.csv"
        shutil.copyfile(source, destination)
        platform_templates.append(str(destination))
        adapters = study.get("source_adapters", {})
        if not isinstance(adapters, dict):
            continue
        if platform in cdp_platforms:
            adapters[platform] = _cdp_adapter_config()
            continue
        if isinstance(adapters.get(platform), dict):
            adapters[platform]["enabled"] = True
            if adapters[platform].get("connector_id") == CDP_TRANSPORT_CONNECTOR_ID:
                adapters[platform]["connector_revision"] = ASKOVO_VERSION
    study_path.write_text(json.dumps(study, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return study, platform_templates


def command_init(args: argparse.Namespace) -> int:
    target = Path(args.study_dir).resolve()
    if target.exists() and any(target.iterdir()):
        print(f"refusing to overwrite non-empty directory: {target}", file=sys.stderr)
        return 2
    try:
        _, platform_templates = _create_workspace(
            target, args.study_id, args.title, args.decision, list(args.platform)
        )
    except (FileNotFoundError, OSError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "status": "created",
                "study_dir": str(target),
                "platform_templates": platform_templates,
                "connector_templates": [
                    str(target / "01-sources" / "collection-manifest-template.json"),
                    str(target / "02-data" / "raw" / "raw-connector-envelope-template.jsonl"),
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def command_demo(args: argparse.Namespace) -> int:
    """Run the bundled synthetic sample in a temporary directory."""
    sample_dir = "sample-study-fullstack" if getattr(args, "story", "") == "fullstack" else "sample-study"
    source = next(
        (
            candidate for candidate in (
                REPO_ROOT / "examples" / sample_dir,
                SKILL_ROOT / "examples" / sample_dir,
            )
            if candidate.is_dir()
        ),
        None,
    )
    if source is None:
        print("bundled sample not found in this installation", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / sample_dir
        shutil.copytree(source, target)
        return command_audit(
            argparse.Namespace(study_dir=str(target), claim=None, json=False)
        )


FAMILY_METRIC_CONTRACT = {
    "growovo_metric": "developer_activation_rate",
    "growovo_version": "1.0.0",
    "verovo_criteria": "buyer-acceptance-v1",
}


def _metric_map_payload(study_dir: Path, chain_id: str) -> dict[str, Any]:
    reasoning_path = study_dir / "04-findings" / "product-reasoning.json"
    if not reasoning_path.is_file():
        raise FileNotFoundError(
            f"缺少 {reasoning_path}：先用 `askovo chain {study_dir}` 写入七节点主链，再生成指标映射"
        )
    reasoning = json.loads(reasoning_path.read_text(encoding="utf-8"))
    chains = reasoning.get("chains") if isinstance(reasoning, dict) else None
    if not isinstance(chains, list) or not chains:
        raise ValueError("product-reasoning.json 没有 chains；先用 `askovo chain` 建立主链")
    chain: dict[str, Any] | None = None
    if chain_id:
        for item in chains:
            if isinstance(item, dict) and str(item.get("id")) == chain_id:
                chain = item
                break
        if chain is None:
            available = ", ".join(str(item.get("id")) for item in chains if isinstance(item, dict))
            raise ValueError(f"找不到链 {chain_id!r}；已有：{available}")
    else:
        chain = chains[0] if isinstance(chains[0], dict) else None
        if chain is None:
            raise ValueError("product-reasoning.json 的 chains[0] 不是对象")
    nodes = chain.get("nodes") if isinstance(chain.get("nodes"), dict) else {}
    need = nodes.get("need") if isinstance(nodes.get("need"), dict) else {}
    measure = str(need.get("measure") or "").strip()
    metric_id = str(need.get("metric_id") or "").strip()
    payload: dict[str, Any] = {
        "status": "mapped_with_gap",
        "chain_id": chain.get("id", ""),
        "askovo_metric_text": measure,
        "askovo_has_metric_id": bool(metric_id),
        "askovo_metric_id": metric_id or None,
        **FAMILY_METRIC_CONTRACT,
        "shared_registry": False,
        "consistent": False,
        "gap": "Askovo 只产出自由文本测量口径，无 metric id；三产品无共享注册表",
        "convergence_plan": [
            "统一 metric id 注册表",
            "把 need.measure 绑定到 metric id",
            "重跑映射使 consistent=true",
        ],
    }
    if not measure:
        payload["status"] = "mapped_with_gap"
        payload["gap"] = "need.measure 为空（主链需求节点未填写测量口径）；" + payload["gap"]
    return payload


def command_metric(args: argparse.Namespace) -> int:
    study_dir = Path(args.study_dir).resolve()
    try:
        payload = _metric_map_payload(study_dir, str(getattr(args, "chain", "") or ""))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(
            json.dumps(
                {
                    "status": "error",
                    "reason_code": "INPUT_REQUIRED",
                    "message": str(exc),
                },
                ensure_ascii=False,
                indent=1,
            )
        )
        return 2
    out = Path(args.out) if getattr(args, "out", "") else study_dir / "04-findings" / "metric-map.json"
    if not out.is_absolute():
        out = study_dir / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    payload["metric_map_file"] = str(out)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def command_connectors(args: argparse.Namespace) -> int:
    try:
        registry = _load_connector_registry()
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"cannot load connector registry: {exc}", file=sys.stderr)
        return 2
    connectors = [item for item in registry["connectors"] if isinstance(item, dict)]
    if args.platform:
        connectors = [item for item in connectors if item.get("platform") == args.platform]
    if not args.include_blocked:
        connectors = [item for item in connectors if item.get("decision") != "blocked"]
    connectors.sort(key=lambda item: (str(item.get("platform")), str(item.get("id"))))
    print(
        json.dumps(
            {
                "schema_version": registry.get("schema_version"),
                "reviewed_at": registry.get("reviewed_at"),
                "platform": args.platform,
                "include_blocked": args.include_blocked,
                "count": len(connectors),
                "connectors": connectors,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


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
    assets_dir = ASSETS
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
            source = ASSETS / template_name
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
