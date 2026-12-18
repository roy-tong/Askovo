"""CLI handlers for ``askovo intel``, ``askovo execution-verify``, and ``askovo next``."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from askovo.analysis.decision_memory import decision_memory
from askovo.analysis.execution_metrics import evaluate_study_execution
from askovo.delivery.family_bridge import (
    classify_askovo_risk,
    project_askovo_business_view,
    render_askovo_business_markdown,
    resolve_task_verb,
)
from askovo.market.continuous_intel import (
    evaluate_intel_due,
    ingest_snapshot,
    init_intel_tracker,
    intel_status,
)


def _read_json_safe(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def next_step_for_study(study_dir: str | Path) -> Dict[str, Any]:
    """Read-only next-step advisor backing ``askovo next <study_dir>``."""
    root = Path(study_dir).resolve()
    study = _read_json_safe(root / "study.json")
    study_id = str(study.get("study_id") or root.name) if isinstance(study, dict) else root.name
    intel = _read_json_safe(root / "04-findings" / "product-intel.json")
    reasoning = _read_json_safe(root / "04-findings" / "product-reasoning.json")
    review = _read_json_safe(root / "05-audit" / "decision-review.json")
    has_ev = any((root / rel).is_file() and (root / rel).stat().st_size > 0
                 for rel in ("02-data/evidence.jsonl", "03-evidence/evidence.jsonl"))

    blockers: List[str] = []
    decisions: List[str] = []
    if not isinstance(study, dict):
        verb, status, next_step, cmd = "delegate", "needs_input", "初始化研究合同后再收集证据", f"askovo init {root}"
        blockers.append("缺少研究合同（study.json）")
    elif isinstance(intel, dict) and (intel.get("needs_re_review") or (intel.get("schedule") or {}).get("paused")):
        verb, status = "review", "needs_decision"
        sched = intel.get("schedule") or {}
        if sched.get("paused"):
            blockers.append(f"持续情报跟踪已暂停（{sched.get('blocked_reason_code') or 'paused'}）")
            decisions.append("请确认授权后再恢复持续产品情报跟踪")
        if intel.get("needs_re_review"):
            decisions.append("持续产品情报检测到变化或反证，需要复核当前产品决策")
        next_step, cmd = "查看最新产品情报变化并复核决策", f"askovo intel status {root}"
    elif not has_ev:
        verb, status, next_step, cmd = "advance", "needs_input", "采集或导入第一手研究证据", f"askovo collect {root}"
        blockers.append("尚未记录可用研究证据")
    elif not isinstance(reasoning, dict) or not (reasoning.get("chains") or []):
        verb, status, next_step, cmd = "advance", "partial_result", "整理证据并生成产品推演与决策简报", f"askovo deliver {root} --kind decision"
    elif not isinstance(review, dict) or review.get("status") == "fail":
        verb, status, next_step, cmd = "review", "needs_review", "执行研究质量审计与决策复盘", f"askovo audit {root}"
    else:
        verb, status, next_step, cmd = "status", "completed", "运行研究执行能力验证并核对决策跟进", f"askovo execution-verify {root}"

    view = project_askovo_business_view({
        "task_id": study_id, "status": status, "blockers": blockers, "decisions_needed": decisions,
        "next_step": next_step, "outcome_summary": f"研究「{study_id}」下一步建议：{next_step}。",
    }, risk_tier=classify_askovo_risk("research_brief"))
    return {
        "schema": "askovo.next-step/1", "study_id": study_id, "status": status,
        "canonical_verb": verb, "binding": resolve_task_verb(verb),
        "recommended_command": cmd, "next_step": next_step, "business_view": view,
    }


def _emit(payload: Dict[str, Any], fmt: str = "json") -> None:
    if fmt == "md" and isinstance(payload.get("business_view"), dict):
        print(render_askovo_business_markdown(payload["business_view"]), end="")
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))


def command_intel(args: argparse.Namespace) -> int:
    study_dir = Path(args.study_dir).resolve()
    action = str(getattr(args, "intel_action", "") or "")
    try:
        if action == "init":
            result = init_intel_tracker(
                study_dir,
                args.subject,
                competitors=list(getattr(args, "competitor", []) or []),
                pricing_signals=list(getattr(args, "pricing_signal", []) or []),
                demand_signals=list(getattr(args, "demand_signal", []) or []),
                interval_seconds=int(getattr(args, "interval_seconds", 86400)),
                authorization_id=getattr(args, "authorization_id", None) or None,
                authorization_expires_at=getattr(args, "authorization_expires_at", None) or None,
                now=getattr(args, "now", None) or None,
            )
            _emit(result, "json")
            return 0
        if action == "ingest":
            obs_file = getattr(args, "observations_file", "") or ""
            obs_json = getattr(args, "observations_json", "") or ""
            if obs_file:
                observations = json.loads(Path(obs_file).read_text(encoding="utf-8"))
            elif obs_json:
                observations = json.loads(obs_json)
            else:
                raise ValueError("intel ingest requires --observations-file or --observations-json")
            result = ingest_snapshot(
                study_dir, observations, observed_at=getattr(args, "observed_at", None) or None,
            )
            _emit(result, "json")
            return 0
        if action == "status":
            result = intel_status(study_dir, now=getattr(args, "now", None) or None)
            _emit(result, str(getattr(args, "format", "json") or "json"))
            return 0
        if action == "due":
            result = evaluate_intel_due(
                study_dir,
                now=getattr(args, "now", None) or None,
                authorization_revoked=bool(getattr(args, "authorization_revoked", False)),
            )
            _emit(result, str(getattr(args, "format", "json") or "json"))
            return 1 if result.get("escalation_required") else 0
        raise ValueError(f"unknown intel action: {action!r}")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}, ensure_ascii=False, indent=2))
        return 2


def command_decide_why(args: argparse.Namespace) -> int:
    result = decision_memory(Path(args.study_dir).resolve(), str(getattr(args, "decision_id", "") or ""))
    _emit(result, "json")
    return 0 if result["status"] == "found" else 1


def command_execution_verify(args: argparse.Namespace) -> int:
    study_dir = Path(args.study_dir).resolve()
    result = evaluate_study_execution(study_dir)
    _emit(result, str(getattr(args, "format", "json") or "json"))
    return 1 if result.get("verdict") == "FAIL" else 0


def command_next(args: argparse.Namespace) -> int:
    study_dir = Path(args.study_dir).resolve()
    result = next_step_for_study(study_dir)
    _emit(result, str(getattr(args, "format", "json") or "json"))
    return 0
