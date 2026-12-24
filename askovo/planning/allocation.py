"""Askovo package module: ``askovo.planning.allocation``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import argparse
import csv
from datetime import datetime
import json
from datetime import timezone

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import sure_engine  # noqa: E402

from askovo.audit.models import CDP_COLLECTION_MODE, CDP_TRANSPORT_ACCESS_BASIS, CDP_TRANSPORT_CONNECTOR_ID, CDP_TRANSPORT_LICENSE


PLAN_TYPE_WEIGHTS = {
    "forum": 0.35,
    "social": 0.30,
    "video": 0.20,
    "ecommerce": 0.30,
    "crowdfunding": 0.10,
    "open_web": 0.25,
}


PLAN_ROLE_WEIGHTS = {
    "direct_solution": 0.30,
    "open_scene": 0.30,
    "substitute_rejector": 0.15,
    "post_purchase_support": 0.15,
    "control": 0.10,
}


PLAN_MAX_PLATFORM_SHARE = 0.65


PLAN_SAMPLE_TARGET_CAP = 100000


PLAN_MODES = ("standard", "unnamed_experience")


GROUNDING_PATHS = {
    "edge_language",
    "substitute_behavior",
    "psychophysical",
    "cross_domain",
    "discipline",
}


LEXICON_TERM_TYPES = {"proto_word", "behavior", "dimension", "analogy", "discipline_term"}


LEXICON_MIN_TERMS = 5


LEXICON_MIN_PATHS = 2


PLAN_PLATFORM_BIAS = {
    "reddit": "Subreddit self-selection and search ranking bias",
    "x": "Public-post reach bias; reposts are distribution, not demand",
    "youtube": "Creator-selection bias; comments skew toward engaged viewers",
    "instagram": "Creator and hashtag sampling bias; visible comments are not all followers",
    "discord": "Server and channel self-selection; engaged owner communities are overrepresented",
    "github": "Developer/OSS self-selection; issue reporters over-represent active users",
    "hackernews": "Technical/early-adopter skew; comment ranking bias",
    "amazon": "Historical reviews through 2023-09 only; purchase-verified skew",
    "jd": "No reviewed connector; route unavailable",
    "taobao": "No reviewed connector; route unavailable",
    "kickstarter": "Authorized visible pages only; creator/backer self-selection",
    "zhihu": "No reviewed connector; route unavailable",
    "weibo": "Authorized visible pages only; moderation and account self-selection bias",
    "bilibili": "Authorized visible pages only; creator and viewer self-selection bias",
    "modian": "No reviewed connector; route unavailable",
    "bluesky": "Global creator and early-adopter skew; reposts are distribution, not demand",
    "stackexchange": "Active help-seeker self-selection; site-specific audience skew",
    "v2ex": "Chinese urban digital-consumer and creator skew",
    "public_web": "Search-engine ranking, SEO, and snippet truncation bias; discovery-grade unless primary text reviewed",
}


HISTORICAL_DEFAULT_WINDOW = ("2021-10-01", "2023-09-30")


def _allocate_platform_shares(
    platform_types: dict[str, str]
) -> tuple[dict[str, float], list[str]]:
    """Share sample volume across enabled platforms by platform-type weight.

    Applies an iterative cap so one platform stays under PLAN_MAX_PLATFORM_SHARE
    when at least two platforms are enabled; a lone platform takes everything and
    the caller records a single-family warning.
    """
    warnings: list[str] = []
    if not platform_types:
        return {}, warnings
    if len(platform_types) == 1:
        platform = next(iter(platform_types))
        warnings.append(
            f"{platform} is the only enabled platform; the study cannot pass "
            f"max_source_family_share={PLAN_MAX_PLATFORM_SHARE} without a second source family"
        )
        return {platform: 1.0}, warnings

    raw = {
        platform: PLAN_TYPE_WEIGHTS.get(platform_type, 0.1)
        for platform, platform_type in platform_types.items()
    }
    total = sum(raw.values())
    shares = {platform: value / total for platform, value in raw.items()}
    for _ in range(len(shares)):
        over = {p for p, s in shares.items() if s > PLAN_MAX_PLATFORM_SHARE}
        if not over:
            break
        for platform in over:
            shares[platform] = PLAN_MAX_PLATFORM_SHARE
        remainder = 1.0 - PLAN_MAX_PLATFORM_SHARE * len(over)
        under = {p: raw[p] for p in shares if p not in over}
        under_total = sum(under.values())
        if under_total <= 0:
            break
        for platform, value in under.items():
            shares[platform] = remainder * value / under_total
    return shares, warnings


def _allocate_whole_targets(weights: list[float], total: int) -> list[int]:
    """Allocate an exact total with one record minimum per positive route."""
    if not weights:
        return []
    if total < len(weights):
        raise ValueError(f"target {total} cannot cover {len(weights)} routes with a minimum of 1 each")
    safe_weights = [max(0.0, float(weight)) for weight in weights]
    weight_total = sum(safe_weights)
    if weight_total <= 0:
        safe_weights = [1.0] * len(weights)
        weight_total = float(len(weights))
    remaining = total - len(weights)
    raw_additions = [remaining * weight / weight_total for weight in safe_weights]
    allocated = [1 + int(addition) for addition in raw_additions]
    leftover = total - sum(allocated)
    order = sorted(
        range(len(weights)),
        key=lambda index: (-(raw_additions[index] - int(raw_additions[index])), index),
    )
    for index in order[:leftover]:
        allocated[index] += 1
    return allocated


def _scale_route_targets(routes_csv: Path, quota: int) -> None:
    if not routes_csv.is_file():
        return
    with routes_csv.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        fieldnames = list(reader.fieldnames or [])
    if not rows:
        return
    current_targets: list[int] = []
    for row in rows:
        try:
            current_targets.append(int(row.get("target_records", "0")))
        except (TypeError, ValueError):
            current_targets.append(0)
    if sum(current_targets) <= 0:
        return
    scaled = _allocate_whole_targets([float(value) for value in current_targets], quota)
    for row, value in zip(rows, scaled):
        row["target_records"] = str(value)
    with routes_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _write_planned_source_plan(
    source_plan_csv: Path, platform_quotas: dict[str, int]
) -> None:
    fieldnames = [
        "corpus_role",
        "source_family",
        "route_or_query",
        "target_records",
        "cap_share",
        "access_status",
        "known_bias",
        "reasoning_nodes",
    ]
    reasoning_targets = {
        "direct_solution": "feature;product",
        "open_scene": "scene;user;pain;need",
        "substitute_rejector": "pain;need;feature",
        "post_purchase_support": "feature;product",
        "control": "scene;user;pain",
    }
    rows = []
    for platform in sorted(platform_quotas):
        quota = platform_quotas[platform]
        role_targets = dict(zip(
            PLAN_ROLE_WEIGHTS,
            _allocate_whole_targets(list(PLAN_ROLE_WEIGHTS.values()), quota),
        ))
        for role, target in role_targets.items():
            rows.append(
                {
                    "corpus_role": role,
                    "source_family": platform,
                    "route_or_query": f"see 01-sources/{platform}-routes.csv",
                    "target_records": str(target),
                    "cap_share": "0.40",
                    "access_status": "planned",
                    "known_bias": PLAN_PLATFORM_BIAS.get(platform, ""),
                    "reasoning_nodes": reasoning_targets[role],
                }
            )
    with source_plan_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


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
