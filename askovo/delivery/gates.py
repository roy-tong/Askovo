"""Askovo package module: ``askovo.delivery.gates``."""
from __future__ import annotations

from typing import Any
from typing import Optional
from pathlib import Path
import csv
import json

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import delivery_projection  # noqa: E402
import needs_delivery  # noqa: E402
import role_catalog  # noqa: E402
import web_surface  # noqa: E402

from askovo.chain.render import _gap_or_value, _product_chain_lines, product_reasoning_summary
from askovo.chain.schema import load_product_reasoning
from askovo.core.catalog import methods
from askovo.core.paths import load_json, now
from askovo.delivery.analysis_view import _analysis_lines, _report_decision_lines, _report_risk_lines
from askovo.delivery.decision_view import _decision_package_lines
from askovo.delivery.plan_narrative import (
    _plan_basis,
    _plan_source_label,
    _plan_strength,
    _plan_time_span,
    _study_labels,
)
from askovo.delivery.plan_view import PLAN_AUDIT_STATUS_LABELS, _collection_summary, _plan_lines
from askovo.delivery.projections import (
    _brd_decision_lines,
    _mrd_lines,
    _prd_lines,
    _signoff_page,
    _user_ops_lines,
)
from askovo.evidence.store import (
    _business_claim,
    _business_form,
    _delivery_records,
    _evidence_claim,
    _evidence_form,
    _evidence_summary,
    _evidence_text,
    _unresolved_chain_references,
)


FORMAL_DELIVERY_KINDS = frozenset({
    "memo", "report", "mrd", "prd", "brd", "ops", "decision", "signoff",
    "plan", "needs", "analysis", "web", "role",
})


EVIDENCE_GATE_VERSION = "askovo-evidence-gate/1"


_EVIDENCE_SOURCE_PREFIXES = (
    "01-sources/", "02-data/", "03-analysis/", "04-findings/", "05-audit/", "06-report/",
)


def _study_source_problem(study_dir: Path, source_ref: str) -> str:
    """Return why a study-relative source reference is unreadable, else ''.

    URLs, platform ids and free-text references are not files; only a
    study-relative path can be re-opened and compared with the reviewed record.
    """
    if not source_ref or "://" in source_ref or not source_ref.startswith(_EVIDENCE_SOURCE_PREFIXES):
        return ""
    path = study_dir / source_ref
    try:
        if not path.is_file():
            return "missing"
        with path.open("rb") as handle:
            handle.read(1)
    except OSError as exc:
        return str(exc)[:160]
    return ""


def evidence_delivery_gate(study_dir: Path, evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    """Decide whether a formal deliverable may be rendered from this evidence store.

    Delivery is the moment a report can look authoritative. Zero registered
    evidence, a registered record whose reviewed source file can no longer be
    read, or a store with no decision-grade record (E1+) must stop formal
    deliverables: the honest output is an evidence-gap note, never a
    conclusion-shaped report (review 2026-11-20, P0-A).
    """
    study_dir = Path(study_dir).resolve()
    evidence = evidence if evidence is not None else _evidence_summary(study_dir)
    records = [record for record in evidence.get("records", []) if isinstance(record, dict)]
    level_counts: dict[str, int] = {}
    unreadable: list[dict[str, str]] = []
    for record in records:
        level = str(record.get("evidence_level") or "unknown")
        level_counts[level] = level_counts.get(level, 0) + 1
        source_ref = str(record.get("source_ref") or "").strip()
        problem = _study_source_problem(study_dir, source_ref)
        if problem:
            unreadable.append({
                "record_id": str(record.get("record_id") or "<unknown>"),
                "source_ref": source_ref,
                "problem": problem,
            })
    decision_grade = sum(count for level, count in level_counts.items() if level != "E0")
    gate: dict[str, Any] = {
        "gate_version": EVIDENCE_GATE_VERSION,
        "checked_at": now(),
        "evidence_count": len(records),
        "collected_count": int(evidence.get("collected_count") or 0),
        "level_counts": dict(sorted(level_counts.items())),
        "decision_grade_count": decision_grade,
        "unreadable_sources": unreadable,
        "gaps": [],
        "reason_code": "",
        "reason": "",
        "next_required_action": "",
    }
    if not records:
        gate["reason_code"] = "EVIDENCE_EMPTY"
        gate["reason"] = (
            "02-data/evidence.jsonl 中没有已登记证据；采集库存"
            f"（{gate['collected_count']} 条）不计入依据。"
        )
        gate["gaps"].append("没有任何已登记（人工审核）证据记录")
        gate["next_required_action"] = (
            "先采集并人工核级证据（`askovo capture` / `askovo import`），"
            "再运行 `askovo check --stage full`。"
        )
    elif unreadable:
        gate["reason_code"] = "EVIDENCE_SOURCE_UNREADABLE"
        gate["reason"] = (
            f"{len(unreadable)} 条已登记证据的原始来源文件缺失或不可读，"
            "无法证明交付依据仍是人工审核过的那一份。"
        )
        gate["gaps"].extend(
            f"`{item['record_id']}` 的来源 `{item['source_ref']}` 不可读（{item['problem']}）"
            for item in unreadable
        )
        gate["next_required_action"] = (
            "恢复或重新采集这些来源，重新执行人工审核（`askovo capture accept`），"
            "再运行 `askovo check --stage full`。"
        )
    elif decision_grade == 0:
        gate["reason_code"] = "EVIDENCE_UNQUALIFIED"
        gate["reason"] = (
            f"{len(records)} 条已登记证据全部为 E0（背景/陈述），没有任何 E1+ 可决策证据。"
        )
        gate["gaps"].append("全部证据为 E0；缺少至少一条 E1+（自述/行为/接受/付费/留存）证据")
        gate["next_required_action"] = (
            "补充或升级到至少 E1+ 证据（`askovo capture accept --observation ...`、"
            "`askovo import`），再运行 `askovo check --stage full`。"
        )
    gate["ok"] = not gate["reason_code"]
    return gate


def _write_evidence_gap(study_dir: Path, kind: str, gate: dict[str, Any]) -> Path:
    """Write the only honest artifact when the evidence gate blocks delivery."""
    out_dir = Path(study_dir) / "06-report"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "evidence-gap.md"
    levels = "、".join(f"{level}×{count}" for level, count in gate["level_counts"].items()) or "无"
    lines = [
        "# 证据缺口说明（不是结论）",
        "",
        f"> 交付请求：`{kind}`。状态：**blocked** — 未生成正式交付物。",
        f"> 证据门：`{gate['gate_version']}`；检查时间：{gate['checked_at']}；原因码：`{gate['reason_code']}`。",
        "",
        "## 为什么没有生成交付物",
        "",
        gate["reason"],
        "",
        "## 证据概况",
        "",
        f"- 已登记证据：{gate['evidence_count']} 条（等级分布：{levels}）",
        f"- 可决策证据（E1+）：{gate['decision_grade_count']} 条",
        f"- 仅采集未评级：{gate['collected_count']} 条（采集 ≠ 证据，不计入依据）",
        "",
        "## 缺口",
        "",
        *[f"- {item}" for item in gate["gaps"]],
        "",
        "## 合法下一动作",
        "",
        gate["next_required_action"],
        "",
        "## 边界",
        "",
        "本文件只说明证据缺口，不构成市场、需求、产品、商业、发布或合规结论；"
        "补齐证据并重新运行 `askovo check --stage full` 与 `askovo deliver` 后，才会生成正式交付物。",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _language_review(text: str, kind: str) -> dict[str, Any] | None:
    """Optional shared-language review; absence is reported as None, not a pass."""
    try:
        import shared_capabilities
    except ImportError:
        return None
    module = shared_capabilities.content_module("language")
    if module is None:
        return None
    profile = "technical" if kind in {"analysis", "lifecycle", "role", "tracker"} else "business"
    try:
        result = module.audit_text(text, profile=profile)
    except Exception:
        return None
    return result if isinstance(result, dict) else None


def _apply_language_gate(result: dict[str, Any], language_review: dict[str, Any] | None,
                         kind: str) -> dict[str, Any]:
    """Attach the review; block business narratives that still speak in engine terms."""
    if language_review is None:
        return result
    result["language_review"] = language_review
    result["language_ok"] = bool(language_review.get("ok"))
    if not result["language_ok"] and kind in {"plan", "needs", "memo", "report"}:
        result["status"] = "blocked"
        result["reason_code"] = "BUSINESS_LANGUAGE_BLOCKED"
        result["reason"] = "正文含内部术语或技术表达；先把它们移到附录或改成业务语言。"
    return result


def _deliver_artifact(
    study_dir: Path,
    kind: str = "memo",
    audit: Any | None = None,
    role_id: str | None = None,
    industry: str | None = None,
    deliverable_id: str | None = None,
    chain_id: str | None = None,
    evidence: dict[str, Any] | None = None,
    baseline: str | Path | None = None,
) -> dict[str, Any]:
    study_dir = study_dir.resolve()
    study = load_json(study_dir / "study.json")
    route = study.get("route") or {}
    evidence = evidence if evidence is not None else _evidence_summary(study_dir)
    by_id = {str(record.get("record_id")): record for record in evidence.get("records", [])}
    reasoning = load_product_reasoning(study_dir)
    if audit is not None and hasattr(audit, "as_dict"):
        audit_info = audit.as_dict()
    elif isinstance(audit, dict):
        audit_info = audit
    else:
        # Direct library callers do not get a fresh pass silently: absence of an
        # audit is reported as not_run, not as a successful audit.
        audit_info = {"status": "not_run", "generated_at": "", "checks": []}
    audit_status = str(audit_info.get("status") or "not_run")
    audit_failed = audit_status != "pass"
    out_dir = study_dir / "06-report"
    out_dir.mkdir(parents=True, exist_ok=True)
    if kind in FORMAL_DELIVERY_KINDS:
        gate = evidence_delivery_gate(study_dir, evidence=evidence)
        if not gate["ok"]:
            gap_path = _write_evidence_gap(study_dir, kind, gate)
            return {
                "status": "blocked",
                "kind": kind,
                "audit_status": audit_status,
                "reason_code": gate["reason_code"],
                "reason": gate["reason"],
                "evidence_count": gate["evidence_count"],
                "level_counts": gate["level_counts"],
                "gap_path": str(gap_path),
                "next_required_action": gate["next_required_action"],
                "boundary": "证据门只阻断正式交付物，不评价已有证据质量，也不构成任何结论。",
                "gate": gate,
            }
    if kind == "lifecycle":
        workplan_path = study_dir / "01-sources" / "role-workbench" / "workplan.json"
        workplan = load_json(workplan_path) if workplan_path.is_file() else None
        projection = role_catalog.project_lifecycle(study, reasoning, workplan, audit_status)
        path = out_dir / "lifecycle-board.md"
        path.write_text(projection["markdown"], encoding="utf-8")
        return {
            "status": "written", "path": str(path), "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "workplan_bound": projection["workplan_bound"],
            "catalog_sha256": projection["catalog_sha256"],
            "assignment_count": projection["assignment_count"],
            "handoff_edge_count": projection["handoff_edge_count"],
            "work_status_counts": projection["work_status_counts"],
            "canonical_projection": True,
        }
    if kind == "role":
        if not role_id:
            return {"status": "blocked", "kind": kind, "audit_status": audit_status, "reason": "--role is required for a role projection"}
        if reasoning is None:
            return {"status": "blocked", "kind": kind, "audit_status": audit_status, "reason": "no canonical product-reasoning chain exists; role delivery cannot author one"}
        workplan_path = study_dir / "01-sources" / "role-workbench" / "workplan.json"
        workplan = load_json(workplan_path) if workplan_path.is_file() else None
        projection = role_catalog.project_role_deliverable(
            study, reasoning, evidence, role_id, industry, deliverable_id, audit_status,
            workplan=workplan, chain_id=chain_id,
        )
        path = out_dir / f"role-{projection['deliverable_id']}.md"
        path.write_text(projection["markdown"], encoding="utf-8")
        return {
            "status": "written",
            "path": str(path),
            "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "evidence_count": evidence["count"],
            "role_id": projection["role_id"],
            "deliverable_id": projection["deliverable_id"],
            "industry_id": projection["industry_id"],
            "projected_chain_ids": projection["projected_chain_ids"],
            "chain_id": chain_id or (projection["projected_chain_ids"][0] if len(projection["projected_chain_ids"]) == 1 else None),
            "catalog_sha256": projection["catalog_sha256"],
            "workplan_bound": projection["workplan_bound"],
            "workplan": str(workplan_path) if workplan is not None else None,
            "canonical_projection": True,
            "work_notes_separate": True,
        }
    if kind == "tracker":
        path = out_dir / "postlaunch-tracker.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["version", "metric", "numerator", "denominator", "window", "guardrail", "owner", "status", "note", "chain_id", "node_id", "intervention_id", "learning", "next_action", "delivery_status", "outcome_status", "causal_status"])
            owner = str((study.get("decision") or {}).get("owner") or "待确认")
            chains = reasoning.get("chains", []) if isinstance(reasoning, dict) else []
            for chain in chains if isinstance(chains, list) else []:
                if not isinstance(chain, dict):
                    continue
                states = chain.get("supporting_states", {})
                delivery_status = str(states.get("delivery", {}).get("status", "unplanned")) if isinstance(states, dict) else "unplanned"
                outcome_status = str(states.get("outcome", {}).get("status", "unmeasured")) if isinstance(states, dict) else "unmeasured"
                causal_status = str(states.get("causal", {}).get("status", "not-claimed")) if isinstance(states, dict) else "not-claimed"
                nodes = chain.get("nodes", {})
                if not isinstance(nodes, dict):
                    continue
                for node_name, field_name in (("feature", "acceptance_conditions"), ("product", "acceptance_criteria"), ("business", "success_metrics")):
                    node = nodes.get(node_name, {})
                    if not isinstance(node, dict):
                        continue
                    for criterion in node.get(field_name, []):
                        numerator = ""
                        denominator = ""
                        window = ""
                        guardrail = "反证：" + ",".join(str(item) for item in chain.get("counter_evidence_ids", []))
                        note = node.get("statement", "")
                        if node_name == "business" and isinstance(criterion, dict):
                            numerator = str(criterion.get("numerator") or "")
                            denominator = str(criterion.get("denominator") or "")
                            window = str(criterion.get("window") or "")
                            guardrail = str(criterion.get("guardrail") or guardrail)
                            note = f"{criterion.get('definition', note)}；目标：{criterion.get('target', '待确认')}"
                            criterion = str(criterion.get("metric_id") or criterion.get("definition") or "business_metric")
                        writer.writerow([
                            "planned", criterion, numerator, denominator, window,
                            guardrail, owner, chain.get("status", "planned"), note,
                            chain.get("id", ""), node_name, "", "", chain.get("next_test", ""),
                            delivery_status, outcome_status, causal_status,
                        ])
        return {"status": "written", "path": str(path), "kind": kind}

    if kind == "web":
        delta_status: dict[str, Any] | None = None
        try:
            import research_delta
            delta_status = research_delta.status(study_dir)
        except (OSError, ValueError, ImportError):
            delta_status = None
        rendered = web_surface.render(
            study_dir,
            study=study,
            reasoning=reasoning,
            evidence=evidence,
            audit_info=audit_info,
            delta_status=delta_status,
            funnel=_collection_summary(study_dir),
            helpers={
                "strength": _plan_strength,
                "basis": _plan_basis,
                "source_label": _plan_source_label,
                "time_span": _plan_time_span,
            },
        )
        return {
            "status": "written",
            "path": rendered["path"],
            "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "evidence_count": evidence["count"],
            "product_reasoning": product_reasoning_summary(reasoning),
            "assets_copied": len(rendered["assets"]),
            "warnings": rendered["warnings"],
            "number_stale": rendered["layers"]["number_stale"],
        }
    titles = {"memo": "决策备忘", "report": "产品推理报告", "mrd": "MRD 市场需求文档", "prd": "PRD 产品需求文档", "brd": "BRD 商业需求文档", "ops": "用户运营交付", "decision": "决策包 Decision Package", "signoff": "干系人签收页", "plan": "业务方案 Business Plan", "analysis": "语料分析 Corpus Analysis"}
    title = titles.get(kind, "交付物")
    if kind == "needs":
        baseline_reasoning = None
        baseline_ref = ""
        if baseline:
            baseline_reasoning, baseline_ref = needs_delivery.load_baseline(baseline)
        comparison = (
            needs_delivery.compare(reasoning, baseline_reasoning)
            if baseline_reasoning is not None else None
        )
        path = out_dir / "needs.md"
        text = needs_delivery.render(
            study, reasoning, evidence, audit_status,
            baseline=baseline_reasoning, baseline_ref=baseline_ref,
        )
        language_review = _language_review(text, kind)
        path.write_text(text, encoding="utf-8")
        result = {
            "status": "written",
            "path": str(path),
            "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "evidence_count": evidence["count"],
            "product_reasoning": product_reasoning_summary(reasoning),
            "baseline": baseline_ref or None,
            "comparison": comparison,
        }
        return _apply_language_gate(result, language_review, kind)
    if kind == "plan":
        path = out_dir / "plan.md"
        text = "\n".join(_plan_lines(study, reasoning, evidence, audit_status)) + "\n"
        language_review = _language_review(text, kind)
        path.write_text(text, encoding="utf-8")
        result = {
            "status": "written",
            "path": str(path),
            "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "evidence_count": evidence["count"],
            "product_reasoning": product_reasoning_summary(reasoning),
        }
        return _apply_language_gate(result, language_review, kind)
    if kind == "analysis":
        path = out_dir / "analysis.md"
        text = "\n".join(_analysis_lines(study, reasoning, evidence, study_dir)) + "\n"
        language_review = _language_review(text, kind)
        path.write_text(text, encoding="utf-8")
        result = {
            "status": "written",
            "path": str(path),
            "kind": kind,
            "audit_status": audit_status,
            "evidence_count": evidence["count"],
        }
        return _apply_language_gate(result, language_review, kind)
    if kind == "decision":
        path = out_dir / "decision-package.md"
        text = "\n".join(_decision_package_lines(study, reasoning, evidence, audit_status)) + "\n"
        language_review = _language_review(text, kind)
        path.write_text(text, encoding="utf-8")
        result = {
            "status": "written",
            "path": str(path),
            "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "evidence_count": evidence["count"],
            "product_reasoning": product_reasoning_summary(reasoning),
        }
        return _apply_language_gate(result, language_review, kind)
    if kind == "signoff":
        if reasoning is not None and audit_failed:
            return {
                "status": "blocked",
                "kind": kind,
                "audit_status": audit_status,
                "reason": "full audit failed or was not run; a sign-off page cannot be issued",
                "checks": [c for c in audit_info.get("checks", []) if c.get("status") == "fail"],
            }
        if reasoning is None:
            return {
                "status": "blocked",
                "kind": kind,
                "audit_status": audit_status,
                "reason": "no product-reasoning chain exists; run askovo chain before sign-off",
            }
        path = out_dir / "signoff.md"
        text = _signoff_page(study, reasoning, study_dir, audit_status=audit_status)
        language_review = _language_review(text, kind)
        path.write_text(text, encoding="utf-8")
        result = {
            "status": "written",
            "path": str(path),
            "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "evidence_count": evidence["count"],
            "product_reasoning": product_reasoning_summary(reasoning),
        }
        return _apply_language_gate(result, language_review, kind)
    lines = [
        f"# {title}：{study.get('title', '')}",
        "",
        f"> 状态：草稿（未签收）。产品类型：{route.get('domain_label') or _study_labels(study)[0]}；"
        f"阶段：{route.get('stage_label') or _study_labels(study)[1]}。",
        f"> 复核状态：{PLAN_AUDIT_STATUS_LABELS.get(audit_status, audit_status)}（生成时间：{audit_info.get('generated_at') or '未运行'}）。",
        "",
    ]
    if kind == "report":
        funnel = _collection_summary(study_dir)
        methods = ", ".join(study.get("selected_methods", [])) or "未登记"
        sample_bits = []
        if funnel.get("raw_records"):
            sample_bits.append(f"原始 {funnel.get('raw_records')} 条")
        if funnel.get("screened_records"):
            sample_bits.append(f"筛选 {funnel.get('screened_records')} 条")
        sample_bits.append(f"编码 {evidence.get('count', 0)} 条")
        lines.extend(
            [
                "## 研究方法与样本（支撑层）",
                "",
                f"- 方法：{methods}",
                f"- 样本与流失：{' → '.join(sample_bits)}（漏斗与偏差见语料分析报告）",
                "",
            ]
        )
    lines.extend(["## 1. 产品与商业判断", ""])
    if reasoning is not None:
        lines.extend(_product_chain_lines(reasoning, include_gaps=kind not in {"memo", "report"}, business_view=True))
    else:
        lines.extend(
            [
                "尚未建立 `04-findings/product-reasoning.json`。先补齐“场景 → 用户 → 痛点 → 需求 → 特性 → 产品 → 商业”，再交付产品与商业结论。",
                "",
            ]
        )
    if kind == "brd" and reasoning is not None:
        lines.extend(_brd_decision_lines(reasoning))
    elif kind == "mrd" and reasoning is not None:
        lines.extend(_mrd_lines(reasoning, study_dir=study_dir))
    elif kind == "prd" and reasoning is not None:
        lines.extend(_prd_lines(reasoning))
    elif kind == "ops" and reasoning is not None:
        lines.extend(_user_ops_lines(reasoning))
    elif kind == "report" and reasoning is not None:
        lines.extend(_report_decision_lines(reasoning, by_id))
    else:
        if reasoning is not None:
            chains = reasoning.get("chains", [])
            first = next((item for item in chains if isinstance(item, dict)), {}) if isinstance(chains, list) else {}
            nodes = first.get("nodes", {}) if isinstance(first.get("nodes"), dict) else {}
            product = nodes.get("product", {}) if isinstance(nodes.get("product"), dict) else {}
            business = nodes.get("business", {}) if isinstance(nodes.get("business"), dict) else {}
            lines.extend(
                [
                    "## 2. 产品决策",
                    "",
                    f"- 产品判断：{_gap_or_value(product.get('statement'), '无法判断这次交付什么', '补写产品节点的一句话结论', compact=True)}",
                    f"- 商业判断：{_gap_or_value(business.get('statement'), '无法判断是否值得投入', '补写商业节点的一句话结论', compact=True)}",
                    "- 取舍与代价：以第 1 节推理链与文末的替代解释、缺口为准，本节不另拟结论。",
                    "",
                ]
            )
        else:
            lines.extend(
                [
                    "## 2. 产品决策",
                    "",
                    "本次交付没有可投影的七节点推理链，因此本节不生成建议。"
                    "先建立 `04-findings/product-reasoning.json` 的场景 → 用户 → 痛点 → 需求 → 特性 → 产品 → 商业，再交付决策建议。",
                    "",
                ]
            )
    lines.extend(
        [
            "## 依据清单",
            "",
            "| 依据 | 类型 | 记录形式 | 说明 |",
            "|---|---|---|---|",
        ]
    )
    for record in _delivery_records(reasoning, evidence):
        basis = str(
            record.get("evidence_basis")
            or record.get("title")
            or _evidence_text(record)
            or ""
        )[:120].replace("|", "\\|")
        lines.append(
            f"| `{record.get('record_id')}` | {_business_claim(_evidence_claim(record))} | "
            f"{_business_form(_evidence_form(record))} | {basis} |"
        )
    if not evidence["records"]:
        lines.append("| — | — | — | 尚无导入证据 |")
    unresolved = _unresolved_chain_references(reasoning, evidence)
    if unresolved:
        lines.append("")
        lines.append(
            "链条引用了未评级/未登记的记录（仅存在于采集库或不存在），不得计入依据："
            + ", ".join(f"`{value}`" for value in unresolved)
        )
    if reasoning is not None:
        lines.extend(_report_risk_lines(reasoning, by_id))
    else:
        lines.extend(
            [
                "",
                "## 反面信号、缺口与下一步",
                "",
                "尚未建立推理主链，暂无已登记的反证、缺口与下一验证；先补齐七环节，再回到本节。",
                "",
            ]
        )
    lines.extend(
        [
            "",
            "## 附录：依据概况",
            "",
            f"- 记录数：{evidence['count']}",
            f"- 已采集但未复核的记录：{evidence.get('collected_count', 0)}（采集不等于依据）",
            f"- 按记录形式：{json.dumps(evidence['by_form'], ensure_ascii=False)}",
            f"- 按判断类型：{json.dumps(evidence['by_claim'], ensure_ascii=False)}",
            f"- 复核：{'已运行' if audit else '未运行'}",
            "",
            "## 证据边界",
            "",
            "- 本交付物不证明总体比例、市场规模或因果；证据强度不替代需求到特性、特性到产品的推导理由。",
            "- 可用性、工程性能、商业与安全结论分别有各自证据要求。",
            f"- 完整检查：{PLAN_AUDIT_STATUS_LABELS.get(audit_status, audit_status)}；未通过时本文件不能作为已审核结论或签收依据。",
        ]
    )
    filename = "user-ops" if kind == "ops" else kind
    path = out_dir / f"{filename}.md"
    text = "\n".join(lines) + "\n"
    language_review = _language_review(text, kind)
    path.write_text(text, encoding="utf-8")
    result = {
        "status": "written",
        "path": str(path),
        "kind": kind,
        "evidence_count": evidence["count"],
        "product_reasoning": product_reasoning_summary(reasoning),
    }
    return _apply_language_gate(result, language_review, kind)


def _delivery_audit_info(audit: Any | None) -> dict[str, Any]:
    if audit is not None and hasattr(audit, "as_dict"):
        return audit.as_dict()
    if isinstance(audit, dict):
        return audit
    return {"status": "not_run", "generated_at": "", "checks": []}


def _with_chat_summary(
    study_dir: Path,
    kind: str,
    result: dict[str, Any],
    audit: Any | None,
    evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Attach one canonical, structured and readable projection to every result."""
    study_dir = Path(study_dir).resolve()
    try:
        study = load_json(study_dir / "study.json")
        if not isinstance(study, dict):
            study = {}
    except (OSError, json.JSONDecodeError, ValueError):
        study = {}
    try:
        reasoning = load_product_reasoning(study_dir)
    except (OSError, json.JSONDecodeError, ValueError):
        reasoning = None
    if evidence is None:
        try:
            evidence = _evidence_summary(study_dir)
        except (OSError, ValueError):
            evidence = {"count": 0, "records": [], "collected_count": 0, "collected_records": [], "by_form": {}, "by_claim": {}}
    result["chat_summary"] = delivery_projection.build_chat_summary(
        study_dir,
        kind,
        result,
        study=study,
        reasoning=reasoning,
        evidence=evidence,
        audit_info=_delivery_audit_info(audit),
    )
    return result


def deliver(
    study_dir: Path,
    kind: str = "memo",
    audit: Any | None = None,
    role_id: str | None = None,
    industry: str | None = None,
    deliverable_id: str | None = None,
    chain_id: str | None = None,
    baseline: str | Path | None = None,
) -> dict[str, Any]:
    # One delivery run, one evidence-store read: the artifact and its chat
    # summary must see the same snapshot even if files change mid-run.
    evidence = _evidence_summary(Path(study_dir).resolve())
    result = _deliver_artifact(
        study_dir, kind, audit=audit, role_id=role_id, industry=industry, deliverable_id=deliverable_id, chain_id=chain_id,
        evidence=evidence, baseline=baseline,
    )
    return _with_chat_summary(study_dir, kind, result, audit, evidence=evidence)


def delivery_error(study_dir: Path, kind: str, error: Exception) -> dict[str, Any]:
    """Return an honest no-artifact projection for CLI/MCP execution failures."""
    result = {
        "status": "error",
        "kind": kind,
        "reason": f"{type(error).__name__}: {error}",
    }
    return _with_chat_summary(
        Path(study_dir), kind, result,
        {"status": "error", "generated_at": "", "checks": [
            {"id": "delivery", "status": "fail", "detail": result["reason"]},
        ]},
    )
