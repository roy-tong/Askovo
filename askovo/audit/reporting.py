"""Askovo package module: ``askovo.audit.reporting``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import argparse
from datetime import datetime
from dataclasses import field
import json
import sys
from datetime import timezone

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import sure_engine  # noqa: E402

from askovo.audit.models import (
    ASKOVO_VERSION,
    Audit,
    _load_json,
    _load_jsonl,
    _study_paths,
)
from askovo.audit.study_audit import audit_study
from askovo.planning.signals import _compute_signals


def _write_report(audit: Audit) -> tuple[Path, Path]:
    paths = _study_paths(audit.study_dir)
    paths["audit_dir"].mkdir(parents=True, exist_ok=True)
    json_path = paths["audit_dir"] / "latest.json"
    md_path = paths["audit_dir"] / "latest.md"
    payload = audit.as_dict()
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Askovo audit",
        "",
        f"- Status: **{audit.status}**",
        f"- Stage: `{audit.requested_stage}`",
        f"- Study: `{audit.study_dir}`",
        "",
        "## Checks",
        "",
        "| Stage | Check | Status | Detail |",
        "| --- | --- | --- | --- |",
    ]
    for finding in audit.findings:
        detail = finding.detail.replace("|", "\\|")
        lines.append(f"| {finding.stage} | `{finding.check_id}` | {finding.status} | {detail} |")
    lines.extend(
        [
            "",
            "## Interpretation boundary",
            "",
            payload["meaning"],
            "",
        ]
    )
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return json_path, md_path


LEVEL_RANK = sure_engine.EVIDENCE_ORDER


CHAIN_RULES = (
    ("problem", "problem_evidence_ids", {"E1", "E2"}),
    ("solution", "solution_evidence_ids", {"E3"}),
    ("commercial", "commercial_evidence_ids", {"E4+", "E5"}),
)


AUDIT_BOUNDARY = (
    "审计检查产品推理是否断链、现有材料能支持到哪一级：不证明需求或产品成功，不估计总体比例，"
    "不把方案接受当发布就绪，不把观察行为当因果，也不替代人工语义复核与专业签收。"
)


def _load_evidence_by_id(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    try:
        records = _load_jsonl(path)
    except (OSError, json.JSONDecodeError, ValueError):
        return {}
    evidence_by_id: dict[str, dict[str, Any]] = {}
    for record in records:
        # One validity rule with delivery (A-1): audit and deliver must not
        # disagree on whether a record counts as decision evidence.
        if sure_engine.is_qualified_evidence(record):
            evidence_by_id[str(record.get("record_id"))] = record
    return evidence_by_id


def _claim_verdicts(
    judgments: list[Any],
    evidence_by_id: dict[str, dict[str, Any]],
    require_counter: bool,
) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    for index, judgment in enumerate(judgments, start=1):
        if not isinstance(judgment, dict):
            continue
        claim_id = str(judgment.get("id") or index)
        status = str(judgment.get("status") or "")
        reasons: list[str] = []
        chains: dict[str, Any] = {}
        referenced: set[str] = set()

        for name, field, accepted in CHAIN_RULES:
            ids = [str(value) for value in (judgment.get(field) or []) if str(value)]
            referenced.update(ids)
            observed = sorted(
                {str(evidence_by_id[value]["evidence_level"]) for value in ids if value in evidence_by_id},
                key=lambda level: LEVEL_RANK.get(level, -1),
            )
            ok = bool(set(observed) & accepted)
            chains[name] = {"ok": ok, "levels": observed, "evidence_ids": ids}
            if not ok:
                reasons.append(f"缺 {name} 链（需要 {', '.join(sorted(accepted))}）")

        counter_ids = [
            str(value) for value in (judgment.get("counter_evidence_ids") or []) if str(value)
        ]
        referenced.update(counter_ids)
        if require_counter and not counter_ids:
            reasons.append("缺反证")

        unknown = sorted(value for value in referenced if value not in evidence_by_id)
        if unknown:
            reasons.append("引用不存在的证据：" + ", ".join(unknown))

        if status == "validated" and "E2" not in chains["problem"]["levels"]:
            reasons.append(
                "validated 判断缺 E2 行为证据：问题链只有口头陈述或背景，"
                "至少需要一条观察到替代/绕行/失败行为的证据"
            )

        if status == "validated":
            context_key = str(judgment.get("context_key") or "").strip()
            if not context_key:
                reasons.append("validated 判断缺 context_key")
            else:
                mismatched = sorted(
                    value for value in referenced
                    if value in evidence_by_id
                    and str(evidence_by_id[value].get("context_key") or "").strip() != context_key
                )
                if mismatched:
                    reasons.append("证据 context_key 不一致：" + ", ".join(mismatched))

        all_levels = sorted(
            {str(evidence_by_id[value]["evidence_level"]) for value in referenced if value in evidence_by_id},
            key=lambda level: LEVEL_RANK.get(level, -1),
        )
        max_level = all_levels[-1] if all_levels else "none"

        if status == "validated":
            verdict = "supported" if not reasons else "exceeds_evidence"
        elif status == "rejected":
            verdict = "rejected"
        elif status == "deprioritized":
            verdict = "deprioritized"
        else:
            verdict = "open"

        claims.append(
            {
                "id": claim_id,
                "title": str(judgment.get("title") or ""),
                "claimed_status": status,
                "confidence": str(judgment.get("confidence") or ""),
                "verdict": verdict,
                "max_evidence_level": max_level,
                "chains": chains,
                "counter_evidence": len(counter_ids),
                "gaps": [str(value) for value in (judgment.get("gaps") or [])],
                "next_test": str(judgment.get("next_test") or ""),
                "reasons": reasons,
            }
        )
    return claims


def _audit_next_actions(payload: dict[str, Any]) -> list[str]:
    actions: list[str] = []
    for claim in payload["claims"]:
        if claim["verdict"] == "exceeds_evidence":
            actions.append(
                f"把 {claim['id']} 降级为 needs-validation，或补齐：" + "；".join(claim["reasons"])
            )
    failed = {item["id"]: item for item in payload["checks"] if item["status"] == "fail"}
    if "study_contract" in failed:
        actions.append("补全 study.json 的决策问题、假设、证伪条件与停止规则")
    for check_id in sorted(failed):
        if check_id.endswith("_source_design"):
            actions.append(f"补全 {check_id[:-14]} 的 data_rights_basis / retention_rule / terms_reviewed_at")
    if "evidence_records" in failed:
        actions.append("按产品推理节点的缺口补采，不要用无关数据量填补质量门槛")
    if "product_reasoning" in failed:
        detail = failed["product_reasoning"].get("detail", "")
        actions.append("修复产品推理链的节点、推导理由或证据关联：" + detail)
    if "demand_judgments" in failed and not payload["claims"]:
        actions.append("补写 04-findings/demand-judgments.json，并为每条判断挂上证据 id")
    if not payload["claims"]:
        actions.append("先写至少一条 demand judgment，再跑 audit")
    return actions[:8]


def _render_audit_md(payload: dict[str, Any]) -> str:
    verdict_zh = "可支持" if payload["status"] == "pass" else "不可支持（或超出证据）"
    lines = [
        "# Askovo 审计结论",
        "",
        f"- 研究：`{payload['study_id']}` — {payload['study_title']}",
        f"- 方法版本：`{payload['method_version']}`"
        + (f"（⚠ {payload['version_warning']}）" if payload.get("version_warning") else ""),
        f"- 审计时间：{payload['generated_at']}",
        f"- 结论：**{verdict_zh}**",
        "",
    ]
    if payload.get("decision_question"):
        lines.extend(["## 要回答的决定", "", payload["decision_question"], ""])

    reasoning = payload.get("product_reasoning") or {}
    lines.extend(["## 产品推理主链", ""])
    if reasoning.get("chains"):
        lines.append(
            f"- 推理链：{reasoning.get('chains', 0)} 条；已形成产品决策：{reasoning.get('decided', reasoning.get('validated', 0))} 条"
        )
        supporting = reasoning.get("supporting_states", {})
        if supporting:
            lines.append("- 独立支撑状态：" + json.dumps(supporting, ensure_ascii=False))
        lines.append("")
        lines.append("| 节点 | 已填节点 | 证据支持节点 | 有证据引用 |")
        lines.append("| --- | --- | --- | --- |")
        for node in sure_engine.REASONING_NODES:
            item = reasoning.get("nodes", {}).get(node, {})
            lines.append(
                f"| {sure_engine.REASONING_NODE_LABELS[node]} | {item.get('total', 0)} | "
                f"{item.get('validated', 0)} | {item.get('with_evidence', 0)} |"
            )
        lines.append("- 注意：节点有证据不等于推导成立；每条 incoming rationale 与假设仍需人工审查。")
    else:
        lines.append("尚未建立产品推理链；当前结果只是旧版需求证据审计。")
    lines.append("")

    summary = payload["summary"]
    lines.extend(
        [
            "## 材料概况",
            "",
            f"- 证据记录：{summary['records']} 条",
            f"- 重复率：{summary['duplicate_rate']:.1%}",
            f"- 主导来源占比：{summary['dominant_source_share']:.1%}",
            f"- 判断：{summary['claims']} 条（可支持 {summary['supported']}、"
            f"超出证据 {summary['overclaims']}、未定 {summary['open']}）",
            "",
            "## 判断与证据",
            "",
        ]
    )
    if payload["claims"]:
        lines.append("| 判断 | 声称状态 | 最高证据 | 问题链 | 方案链 | 商业链 | 结论 |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        verdict_label = {
            "supported": "可支持",
            "exceeds_evidence": "**超出证据**",
            "open": "未定",
            "rejected": "已否决",
            "deprioritized": "降级",
        }
        for claim in payload["claims"]:
            chains = claim["chains"]
            tick = lambda key: "✓" if chains[key]["ok"] else "✗"
            lines.append(
                f"| {claim['id']} {claim['title']} | {claim['claimed_status']} | "
                f"{claim['max_evidence_level']} | {tick('problem')} | {tick('solution')} | "
                f"{tick('commercial')} | {verdict_label.get(claim['verdict'], claim['verdict'])} |"
            )
    else:
        lines.append("尚无 demand judgment。")
    lines.append("")

    qualification = payload.get("evidence_qualification") or {}
    flagged = qualification.get("needs_requalification") or []
    review_pending = qualification.get("review_required") or []
    if flagged or review_pending:
        lines.extend(["## 证据资格（A-01 正交维度）", ""])
        eligibility_counts = (qualification.get("counts") or {}).get("claim_eligibility") or {}
        lines.append(
            "- 结论资格分布：" + json.dumps(eligibility_counts, ensure_ascii=False)
            + f"；独立来源 {qualification.get('independent_sources', 0)} 个"
            + f"（共 {qualification.get('records_total', 0)} 条记录；复制不提升独立性）"
        )
        per_record = qualification.get("records") or {}
        for record_id in flagged:
            info = per_record.get(record_id) or {}
            reasons = "；".join(info.get("reasons") or []) or "跨维度冲突"
            lines.append(f"- 待重审 `{record_id}`：{reasons}")
        for record_id in review_pending:
            if record_id in flagged:
                continue
            lines.append(f"- 待人工审核 `{record_id}`：商业行为 × 来源不可核实，未授予商业资格")
        lines.append("")

    lines.extend(["## 缺口与下一步", ""])
    actions = payload.get("next_actions") or []
    if actions:
        lines.extend(f"- {action}" for action in actions)
    else:
        lines.append("- 未发现需要阻断的缺口；继续补采或进入写作。")
    lines.extend(["", "## 边界", "", payload["meaning"], ""])
    return "\n".join(lines)


def audit_payload(root: Path, *, claim: str = "") -> dict[str, Any]:
    """Build the audit payload shared by `askovo audit` and the research loop.

    Raises ValueError when the study is missing, malformed, or the claim filter
    matches nothing; callers keep their own CLI error surface.
    """
    root = Path(root).resolve()
    study_path = root / "study.json"
    if not study_path.is_file():
        raise ValueError(f"missing study.json under {root}")
    study = _load_json(study_path)
    if not isinstance(study, dict):
        raise ValueError("study.json must contain an object")

    audit = audit_study(root, "full")
    paths = _study_paths(root)
    try:
        signals = _compute_signals(root, study)
    except (OSError, json.JSONDecodeError, ValueError):
        signals = {}
    evidence_by_id = _load_evidence_by_id(paths["evidence"])

    judgments: list[Any] = []
    if paths["judgments"].is_file():
        try:
            loaded = _load_json(paths["judgments"])
            if isinstance(loaded, list):
                judgments = loaded
        except (OSError, json.JSONDecodeError):
            judgments = []
    gates = study.get("quality_gates")
    if not isinstance(gates, dict):
        gates = {}
    require_counter = bool(gates.get("require_counter_evidence_for_validated", True))
    claims = _claim_verdicts(judgments, evidence_by_id, require_counter)

    focus = str(claim or "").strip()
    if focus:
        needle = focus.casefold()
        claims = [
            claim
            for claim in claims
            if needle in " ".join(
                [claim["id"], claim["title"], claim["claimed_status"]]
            ).casefold()
        ]
        if not claims:
            raise ValueError(f"no claim matched {focus!r}")

    overclaims = [claim for claim in claims if claim["verdict"] == "exceeds_evidence"]
    status = "pass" if audit.status == "pass" and not overclaims else "fail"
    # A-01 正交资格投影：不改写 evidence_level，只派生三属性并标记跨维度冲突
    evidence_qualification = sure_engine.evidence_qualification(list(evidence_by_id.values()))
    reasoning_summary = audit.metrics.get("product_reasoning", {})
    summary = {
        "records": int(signals.get("record_count", 0) or 0),
        "duplicate_rate": float(signals.get("normalized_duplicate_rate", 0.0) or 0.0),
        "dominant_source_share": float(signals.get("dominant_source_family_share", 0.0) or 0.0),
        "claims": len(claims),
        "supported": sum(1 for claim in claims if claim["verdict"] == "supported"),
        "overclaims": len(overclaims),
        "open": sum(1 for claim in claims if claim["verdict"] == "open"),
        "product_chains": int(reasoning_summary.get("chains", 0) or 0),
        "decided_product_chains": int(reasoning_summary.get("decided", 0) or 0),
    }
    payload: dict[str, Any] = {
        "status": status,
        "study_id": str(study.get("study_id", "")),
        "study_title": str(study.get("title", "")),
        "method_version": str(study.get("method_version") or ASKOVO_VERSION),
        "version_warning": (
            None
            if str(study.get("method_version") or ASKOVO_VERSION) == ASKOVO_VERSION
            else f"study records {study.get('method_version') or 'unknown'}; current runtime is {ASKOVO_VERSION}"
        ),
        "decision_question": str(
            (study.get("decision") if isinstance(study.get("decision"), dict) else {}).get(
                "question", ""
            )
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "checks": [item.as_dict() for item in audit.findings],
        "signals": signals,
        "claims": claims,
        "product_reasoning": reasoning_summary,
        "evidence_qualification": evidence_qualification,
        "summary": summary,
        "meaning": AUDIT_BOUNDARY,
    }
    payload["next_actions"] = _audit_next_actions(payload)
    return payload


def command_audit(args: argparse.Namespace) -> int:
    root = Path(args.study_dir).resolve()
    try:
        payload = audit_payload(root, claim=getattr(args, "claim", "") or "")
    except (OSError, json.JSONDecodeError) as exc:
        print(f"cannot parse study.json: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if getattr(args, "execution_verify", False):
        from askovo.analysis.execution_metrics import evaluate_study_execution
        payload["execution_verification"] = evaluate_study_execution(root)
    if getattr(args, "intel_status", False):
        from askovo.market.continuous_intel import intel_status
        payload["product_intel"] = intel_status(root)

    summary = payload["summary"]
    paths = _study_paths(root)
    paths["audit_dir"].mkdir(parents=True, exist_ok=True)
    json_path = paths["audit_dir"] / "audit.json"
    md_path = paths["audit_dir"] / "audit.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(_render_audit_md(payload), encoding="utf-8")

    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"Askovo 审计：{payload['study_id']} — {payload['status']}")
        if payload.get("version_warning"):
            print(f"- 版本警告：{payload['version_warning']}")
        print(
            f"- 记录 {summary['records']} 条；重复率 {summary['duplicate_rate']:.1%}；"
            f"主导来源 {summary['dominant_source_share']:.1%}"
        )
        print(
            f"- 判断 {summary['claims']} 条：可支持 {summary['supported']}、"
            f"超出证据 {summary['overclaims']}、未定 {summary['open']}"
        )
        for action in payload["next_actions"][:3]:
            print(f"- 下一步：{action}")
        print(f"- 报告：{md_path}")
    return 0 if payload["status"] == "pass" else 1


def command_check(args: argparse.Namespace) -> int:
    audit = audit_study(Path(args.study_dir), args.stage)
    payload = audit.as_dict()
    if args.write_report:
        json_path, md_path = _write_report(audit)
        payload["report_files"] = [str(json_path), str(md_path)]
    fmt = getattr(args, "format", "auto")
    if fmt == "auto":
        fmt = "text" if sys.stdout.isatty() else "json"
    if fmt == "text":
        print(f"Askovo 研究门（{args.stage}）：{audit.status}")
        for check in payload.get("checks", []):
            if check.get("status") == "pass":
                continue
            print(f"- [{str(check.get('status', '')).upper()}] {check.get('id')}")
            for part in str(check.get("detail") or "").split("; "):
                if part:
                    print(f"    - {part}")
        print("- 下一步：按 `01-sources/fill-checklist.md` 的顺序补主链，再重跑 check")
        print("- 机器可读：加 `--format json`")
        return 0 if audit.status == "pass" else 1
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if audit.status == "pass" else 1
