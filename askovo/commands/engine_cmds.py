"""Askovo package module: ``askovo.commands.engine_cmds``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import json
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import external_bridge  # noqa: E402
import role_catalog  # noqa: E402

from askovo.analysis.answer import answer_study
from askovo.analysis.boundary import boundary_audit, boundary_report, cost_log, cost_report
from askovo.analysis.corpus import analyze_study
from askovo.collection.collectors import collect_platform
from askovo.collection.field_notes import (
    field_note_problems,
    field_notes_catalog,
    field_notes_for,
    field_notes_index,
    field_notes_markdown,
)
from askovo.collection.platform_fit import platform_fit, platform_markdown
from askovo.collection.policies import (
    collection_policies_markdown,
    collection_policy_catalog,
    collection_policy_for,
    collection_policy_problems,
    runtime_policies_markdown,
    runtime_policy_problems,
    strategies_for,
    strategies_markdown,
    strategy_catalog,
    strategy_problems,
)
from askovo.collection.queue import queue_add, run_queue
from askovo.collection.queue_store import QueueStore
from askovo.core.catalog import (
    _method_view,
    detect_domain,
    domain_packs,
    load_pack,
    method_catalog,
    methods,
    platform_catalog,
    platform_index,
)
from askovo.core.instruments import generate_instruments
from askovo.core.modes import opportunity_map_contract, opportunity_map_markdown, research_entry_contract, research_mode_markdown
from askovo.core.paths import (
    ASSETS,
    VERSION,
    _cdp_strategy,
    connector_review_expired,
    load_json,
)
from askovo.core.routing import route_markdown, route_request
from askovo.core.study_init import _write_route, create_study, scaffold_codebook
from askovo.delivery.gates import deliver, delivery_error
from askovo.evidence.ingest import ImportReviewError, import_material


def doctor() -> int:
    checks: list[tuple[str, bool, str]] = []
    try:
        catalog = method_catalog()
        checks.append(("method-catalog", True, f"{len(catalog['methods'])} methods"))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        checks.append(("method-catalog", False, str(exc)))
        catalog = {"methods": []}
    try:
        packs = domain_packs()
        checks.append(("domain-packs", len(packs) == 5, f"{len(packs)} domains"))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        checks.append(("domain-packs", False, str(exc)))
        packs = {}
    role_errors = role_catalog.validate_catalog()
    checks.append((
        "role-catalog",
        not role_errors,
        "80 roles; 10 lifecycles; 11 industries" if not role_errors else "; ".join(role_errors[:5]),
    ))
    try:
        platform_data = platform_catalog()
        platform_ids = {str(item.get("id")) for item in platform_data.get("platforms", [])}
        required = {"github", "reddit", "instagram", "amazon"}
        checks.append(
            (
                "platform-catalog",
                required.issubset(platform_ids),
                f"{len(platform_ids)} sources; missing {sorted(required - platform_ids) or 'none'}",
            )
        )
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        checks.append(("platform-catalog", False, str(exc)))
    try:
        notes = field_notes_catalog()["notes"]
        problems = field_note_problems()
        checks.append((
            "platform-field-notes",
            not problems,
            f"{len(notes)} notes" if not problems else "; ".join(problems[:3]),
        ))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        checks.append(("platform-field-notes", False, str(exc)))
    try:
        strategies = strategy_catalog()
        strategy_issues = strategy_problems()
        checks.append((
            "collection-strategies",
            not strategy_issues,
            f"{len(strategies)} strategies" if not strategy_issues else "; ".join(strategy_issues[:3]),
        ))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        checks.append(("collection-strategies", False, str(exc)))
    try:
        policy_issues = runtime_policy_problems()
        cdp_count = sum(1 for item in platform_index().values() if item.get("cdp"))
        checks.append((
            "cdp-runtime-policies",
            not policy_issues,
            f"{cdp_count} CDP platforms" if not policy_issues else "; ".join(policy_issues[:3]),
        ))
    except (OSError, json.JSONDecodeError, ValueError, RuntimeError) as exc:
        checks.append(("cdp-runtime-policies", False, str(exc)))
    try:
        collection_issues = collection_policy_problems()
        collection_count = len(collection_policy_catalog())
        checks.append((
            "collection-policies",
            not collection_issues,
            f"{collection_count} platforms" if not collection_issues
            else "; ".join(collection_issues[:3]),
        ))
    except (OSError, json.JSONDecodeError, ValueError, RuntimeError) as exc:
        checks.append(("collection-policies", False, str(exc)))
    ids = {str(item.get("id")) for item in catalog.get("methods", []) if isinstance(item, dict)}
    missing: list[str] = []
    for name, pack in packs.items():
        for stage_name, stage in (pack.get("stages") or {}).items():
            for method_id in stage.get("methods", []):
                if method_id not in ids:
                    missing.append(f"{name}.{stage_name}:{method_id}")
    checks.append(("pack-method-refs", not missing, "; ".join(missing[:5]) or "all resolve"))
    try:
        registry = load_json(ASSETS / "open-source-connectors.json")
        expired = [
            str(item.get("id")) for item in registry.get("connectors", [])
            if isinstance(item, dict) and connector_review_expired(item)
        ]
        checks.append(("connector-policy-review", not expired, ", ".join(expired) or "all current"))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        checks.append(("connector-policy-review", False, str(exc)))
    checks.append(("version", bool(VERSION and VERSION != "dev"), VERSION))
    for name, ok, detail in checks:
        print(f"[{'ok' if ok else 'FAIL'}] {name} {detail}".rstrip())
    return 0 if all(ok for _, ok, _ in checks) else 1


def cli_answer(args: Any) -> int:
    try:
        result = answer_study(Path(args.study_dir),
                              question=str(getattr(args, "question", "") or "").strip() or None)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": f"{type(exc).__name__}: {exc}"},
                         ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cli_platforms(args: Any) -> int:
    domain = args.domain
    inferred = None
    if not domain:
        info = detect_domain(args.need)
        if info.get("domain"):
            domain = info["domain"]
            inferred = {"domain": domain, "label": info.get("label"), "confidence": info.get("confidence")}
    plan = platform_fit(args.need, domain, getattr(args, "claim_type", None), getattr(args, "bulk", False))
    if inferred:
        plan["inferred_domain"] = inferred
    platform_filter = getattr(args, "platform", None)
    if platform_filter:
        plan["recommended"] = [item for item in plan["recommended"] if item["id"] == platform_filter]
        plan["blocked"] = [item for item in plan["blocked"] if item["id"] == platform_filter]
        for section in ("runtime_policies", "collection_policies"):
            if isinstance(plan.get(section), dict):
                plan[section] = {
                    key: value for key, value in plan[section].items() if key == platform_filter
                }
        plan["platform_filter"] = platform_filter
        known = sorted(set(platform_index()) | set(field_notes_index()))
        if platform_filter not in known:
            print(
                f"unknown platform: {platform_filter} (known: {', '.join(known)})",
                file=sys.stderr,
            )
            return 2
        if not plan["recommended"] and not plan["blocked"]:
            # A known source can sit outside the top-ranked set; --field-notes,
            # --policies and --json still have a truthful answer for it.
            plan["platform_filter_note"] = (
                f"{platform_filter} is a known source but is not in the current ranked set; "
                "showing its notes/policies only."
            )
        notes = field_notes_for([platform_filter])
    else:
        notes = field_notes_for([item["id"] for item in plan["recommended"]])
    plan["field_notes"] = notes
    strategy_platforms = [platform_filter] if platform_filter else [item["id"] for item in plan["recommended"]]
    plan["strategies"] = strategies_for(strategy_platforms)
    if getattr(args, "policies", False):
        catalog = platform_index()
        declared = set((field_notes_catalog().get("source_types") or {}).keys())
        plan["runtime_policies"] = {
            platform: _cdp_strategy().policy_for(platform).to_dict()
            for platform in strategy_platforms
            if platform in declared or catalog.get(platform, {}).get("cdp")
        }
    if getattr(args, "collection_policies", False):
        catalog = collection_policy_catalog()
        plan["collection_policies"] = {
            platform: collection_policy_for(platform)
            for platform in strategy_platforms
            if platform in catalog
        }
    if getattr(args, "json", False):
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    elif getattr(args, "field_notes", False):
        print(field_notes_markdown(notes=notes, platform=platform_filter))
    elif getattr(args, "strategies", False):
        print(strategies_markdown(plan["strategies"]))
    elif getattr(args, "policies", False):
        print(runtime_policies_markdown(list(plan["runtime_policies"])))
    elif getattr(args, "collection_policies", False):
        print(collection_policies_markdown(list(plan["collection_policies"])))
    else:
        print(platform_markdown(plan))
    return 0


def cli_collect(args: Any) -> int:
    try:
        result = collect_platform(
            Path(args.study_dir),
            args.platform,
            args.query,
            limit=args.limit,
            dry_run=args.dry_run,
            fixture=Path(args.fixture) if args.fixture else None,
            cdp_url=args.cdp_url,
            url=args.url,
            ack_terms=args.ack_terms,
            attach_existing=bool(getattr(args, "attach_existing", False)),
            account=str(getattr(args, "account", "") or ""),
            account_policy_path=(Path(args.account_policy)
                                 if getattr(args, "account_policy", "") else None),
            fallback_public=bool(getattr(args, "fallback_public", False)),
            site=str(getattr(args, "site", "") or ""),
        )
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError, ConnectionError, urllib.error.URLError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    status = result.get("status")
    if status in {"terms_required", "cdp_not_allowed"}:
        return 4
    if status in {"collected", "planned"}:
        return 0
    return 3


def cli_analyze(args: Any) -> int:
    try:
        result = analyze_study(Path(args.study_dir), args.question)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if getattr(args, "semantic", False):
        import semantic_candidates
        study_dir = Path(args.study_dir).resolve()
        try:
            records = semantic_candidates.load_records(study_dir)
            summary = semantic_candidates.run_semantic_analysis(
                study_dir, records,
                question=args.question or "",
                provider=getattr(args, "semantic_provider", "auto"),
                allow_external=bool(getattr(args, "allow_external", False)),
                max_records=int(getattr(args, "semantic_max_records", 120)),
                batch_size=int(getattr(args, "semantic_batch_size", 20)),
                retrieval=getattr(args, "retrieval", "auto"),
            )
        except semantic_candidates.SemanticUnavailable as exc:
            print("%s%s" % (exc, ("\n" + exc.suggestion) if exc.suggestion else ""),
                  file=sys.stderr)
            return 2 if exc.reason_code == "EXTERNAL_NOT_AUTHORIZED" else 1
        except (semantic_candidates.SemanticError, OSError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        result["semantic"] = summary
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if summary.get("status") in ("failed", "partial") else 0
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cli_queue_init(args: Any) -> int:
    store = QueueStore(Path(args.study_dir).resolve() / "01-sources" / "queue.db")
    store.init()
    print(json.dumps({"status": "initialized", "db": str(store.db_path)}, ensure_ascii=False, indent=2))
    return 0


def cli_queue_add(args: Any) -> int:
    try:
        result = queue_add(
            Path(args.study_dir),
            args.platform,
            args.query,
            limit=args.limit,
            fixture=Path(args.fixture) if args.fixture else None,
            cdp_url=args.cdp_url,
            url=args.url,
            ack_terms=args.ack_terms,
            max_attempts=args.max_attempts,
        )
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cli_queue_run(args: Any) -> int:
    try:
        summary = run_queue(
            Path(args.study_dir),
            workers=args.workers,
            min_interval=args.min_interval,
            lease_seconds=args.lease_seconds,
            account=str(getattr(args, "account", "") or ""),
            account_policy_path=(Path(args.account_policy)
                                 if getattr(args, "account_policy", "") else None),
        )
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["failed"] == 0 else 1


def cli_queue_status(args: Any) -> int:
    store = QueueStore(Path(args.study_dir).resolve() / "01-sources" / "queue.db")
    if not store.db_path.is_file():
        print(f"queue not found: {store.db_path}; run `askovo queue init` first", file=sys.stderr)
        return 2
    store.init()
    print(json.dumps(store.status(), ensure_ascii=False, indent=2))
    return 0


def cli_queue_retry(args: Any) -> int:
    store = QueueStore(Path(args.study_dir).resolve() / "01-sources" / "queue.db")
    if not store.db_path.is_file():
        print(f"queue not found: {store.db_path}", file=sys.stderr)
        return 2
    store.init()
    count = store.retry_failed()
    print(json.dumps({"status": "retried", "count": count}, ensure_ascii=False, indent=2))
    return 0


def cli_route(args: Any) -> int:
    try:
        route = route_request(args.need, args.domain, args.stage, args.intent)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        print(json.dumps(route, ensure_ascii=False, indent=2))
    else:
        print(route_markdown(route))
    return 2 if route.get("status") == "needs_domain" else 0


def cli_mode(args: Any) -> int:
    try:
        contract = research_entry_contract(
            args.need,
            mode=args.mode,
            stage=args.stage,
            stage_source="explicit" if args.stage else None,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        print(json.dumps(contract, ensure_ascii=False, indent=2))
    else:
        print(research_mode_markdown(contract))
    return 0


def cli_do(args: Any) -> int:
    try:
        route = route_request(args.need, args.domain, args.stage, args.intent)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if route.get("status") == "needs_domain":
        if getattr(args, "json", False):
            print(json.dumps(route, ensure_ascii=False, indent=2))
        else:
            print(route_markdown(route))
        return 2
    if getattr(args, "dry_run", False):
        if getattr(args, "json", False):
            print(json.dumps(route, ensure_ascii=False, indent=2))
        else:
            print(route_markdown(route))
        return 0
    study_dir = Path(args.study or f"./askovo-{route['domain']}-{route['stage']}").resolve()
    if route.get("safety_gate") == "review" and not getattr(args, "ack_risk", False):
        if study_dir.exists() and any(
            item.name not in {"route.json", "route.md"} for item in study_dir.iterdir()
        ):
            print(f"refusing to write safety route into non-empty directory: {study_dir}", file=sys.stderr)
            return 2
        _write_route(study_dir, route)
        print(
            f"安全/伦理门未通过：检测到 {', '.join(item['flag'] for item in route['risk_flags'])}\n"
            f"已写出路由到 {study_dir / 'route.md'}；完成审查后再加 --ack-risk 生成研究计划。",
            file=sys.stderr,
        )
        return 4
    try:
        result = create_study(
            study_dir,
            route,
            force=getattr(args, "force", False),
            acknowledge=getattr(args, "ack_risk", False),
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"已创建研究：{result['study_dir']}")
        print(f"- 产品：{route['domain_label']} / {route['stage_label']}")
        mode = route.get("research_mode") or {}
        if mode:
            print(f"- 研究模式：{mode.get('mode_label', '')}（从{mode.get('entry_label', '')}进入）")
        print(f"- 方法：{', '.join(item['name'] for item in route['recommended_methods'])}")
        if result["instruments"]:
            print(f"- 工具包：{', '.join(result['instruments'])}")
        print(f"- 产品推理链：{result['product_reasoning']}")
        print(f"- 下一步：先补全产品推理链与 study.json，再运行 askovo check {result['study_dir']} --stage design")
    return 0


def cli_methods(args: Any) -> int:
    try:
        pack = load_pack(args.domain)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    stage = args.stage or pack.get("default_stage", "discovery")
    if stage not in pack["stages"]:
        print(f"unknown stage {stage!r}", file=sys.stderr)
        return 2
    catalog = methods()
    rows = []
    for method_id in pack["stages"][stage].get("methods", []):
        method = catalog.get(method_id)
        if method:
            rows.append(_method_view(method))
    if getattr(args, "json", False):
        print(json.dumps({"domain": args.domain, "stage": stage, "methods": rows}, ensure_ascii=False, indent=2))
    else:
        print(f"{pack['label']} / {pack['stages'][stage]['label']}")
        for item in rows:
            print(f"- {item['name']}（{item['id']}）：{'；'.join(item['answers'])}")
    return 0


def cli_catalog(args: Any) -> int:
    catalog = method_catalog()
    rows = catalog["methods"]
    if getattr(args, "domain", None):
        rows = [item for item in rows if args.domain in item.get("applicable_domains", [])]
    if getattr(args, "stage", None):
        rows = [item for item in rows if args.stage in item.get("lifecycle", [])]
    if getattr(args, "json", False):
        print(json.dumps({"schema_version": catalog.get("schema_version"), "methods": rows}, ensure_ascii=False, indent=2))
    else:
        for item in rows:
            print(f"- {item['id']}: {item['name']}")
    return 0


def cli_explore(args: Any) -> int:
    study_dir = Path(args.study_dir).resolve()
    study_file = study_dir / "study.json"
    if not study_file.is_file():
        print(f"找不到 study.json: {study_file}", file=sys.stderr)
        return 2
    study = load_json(study_file)
    contract = opportunity_map_contract(study)
    target = study_dir / "04-findings" / "opportunity-map.json"
    markdown = study_dir / "04-findings" / "opportunity-map.md"
    if target.exists() and not getattr(args, "force", False):
        print(f"机会空间地图已存在：{target}；如需覆盖请加 --force", file=sys.stderr)
        return 2
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(contract, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    markdown.write_text(opportunity_map_markdown(contract), encoding="utf-8")
    if getattr(args, "json", False):
        print(json.dumps(contract, ensure_ascii=False, indent=2))
    else:
        print(f"已生成机会空间地图：{target}")
        print(f"- 模式：{contract['mode']}；入口：{contract['entry_node']}")
        print(f"- 五层：{', '.join(layer['label'] for layer in contract['layers'].values())}")
        print(f"- 阅读版：{markdown}")
    return 0


def cli_external_research(args: Any) -> int:
    """Run an authorized host adapter and store its output as unverified candidates.

    A-06: the subprocess boundary (env allowlist, signed command registry, bounded
    streams, per-run id, no path escape) lives in :mod:`external_bridge`. Askovo
    never fetches the returned URLs; they stay candidates with no evidence level.
    """
    try:
        record = external_bridge.run(
            Path(str(args.study_dir)),
            str(args.command or ""),
            authorize=bool(getattr(args, "authorize", False)),
            trusted_local=bool(getattr(args, "trusted_local", False)),
            question=str(getattr(args, "question", "") or ""),
            output=str(getattr(args, "output", "") or ""),
            timeout=getattr(args, "timeout", None),
            max_stdout_bytes=getattr(args, "max_stdout_bytes", None),
            max_stderr_bytes=getattr(args, "max_stderr_bytes", None),
        )
    except external_bridge.BridgeError as exc:
        print(json.dumps({
            "status": "refused",
            "reason_code": exc.reason_code,
            "reason": str(exc),
            "suggestion": exc.suggestion or None,
        }, ensure_ascii=False, indent=2))
        return 2
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    if getattr(args, "json", False):
        print(json.dumps(record, ensure_ascii=False, indent=2))
    else:
        for line in external_bridge.summary_lines(record):
            print(line)
    return 0


def cli_domains(args: Any) -> int:
    packs = domain_packs()
    rows = [
        {"domain": name, "label": pack["label"], "stages": list(pack.get("stages", {}))}
        for name, pack in packs.items()
    ]
    if getattr(args, "json", False):
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print(f"- {row['domain']}: {row['label']}（{len(row['stages'])} 个阶段）")
    return 0


def cli_instruments(args: Any) -> int:
    try:
        written = generate_instruments(Path(args.study_dir))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps({"status": "ok", "written": written}, ensure_ascii=False, indent=2))
    return 0


def cli_import(args: Any) -> int:
    path = Path(args.file)
    if not path.is_file():
        print(f"file not found: {path}", file=sys.stderr)
        return 2
    try:
        result = import_material(
            Path(args.study_dir),
            path,
            source_family=args.source_family,
            evidence_form=args.evidence_form,
            claim_type=args.claim_type,
            method_id=args.method_id,
            evidence_level=getattr(args, "evidence_level", "E1"),
            corpus_role=getattr(args, "corpus_role", "open_scene"),
            context_key=getattr(args, "context_key", ""),
            observation_unit=getattr(args, "observation_unit", ""),
            demand_facing=getattr(args, "demand_facing", None),
        )
    except ImportReviewError as exc:
        print(json.dumps({"status": "error", "reason": str(exc),
                          "reason_code": exc.reason_code,
                          "suggestion": exc.suggestion}, ensure_ascii=False, indent=2))
        return 1
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cli_codebook(args: Any) -> int:
    try:
        result = scaffold_codebook(Path(args.study_dir))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cli_deliver(args: Any) -> int:
    try:
        result = deliver(Path(args.study_dir), args.kind, baseline=getattr(args, "baseline", None))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        result = delivery_error(Path(args.study_dir), args.kind, exc)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result.get("status") == "blocked" else 0


def cli_doctor(args: Any) -> int:
    return doctor()


def cli_boundary(args: Any) -> int:
    req = Path(args.requirements)
    out = Path(args.output)
    for path, label in ((req, "--requirements"), (out, "--output")):
        if not path.is_file():
            print(f"{label} file not found: {path}", file=sys.stderr)
            return 2
    result = boundary_audit(req, out, match_threshold=args.match_threshold, inflate_ratio=args.inflate_ratio)
    if args.study_dir:
        report_path = Path(args.study_dir) / "06-report" / "boundary-audit.md"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(boundary_report(result), encoding="utf-8")
        result["report"] = str(report_path)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cli_cost(args: Any) -> int:
    study_dir = Path(args.study_dir)
    if not (study_dir / "study.json").is_file():
        print(f"missing study.json under {study_dir}", file=sys.stderr)
        return 2
    if args.action == "log":
        try:
            rec = cost_log(study_dir, task=args.task, minutes=args.minutes,
                           baseline_minutes=args.baseline_minutes, note=args.note or "")
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(rec, ensure_ascii=False))
        return 0
    print(json.dumps(cost_report(study_dir), ensure_ascii=False, indent=2))
    return 0
