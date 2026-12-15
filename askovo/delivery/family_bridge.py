"""Fail-soft bridge between Askovo and shared OVO family contracts (OVO-01/03/04/06 & VER-01)."""
from __future__ import annotations

import hashlib
import importlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from askovo.core.paths import find_acceptance_home

PRODUCT = "askovo"
EXECUTION_USAGE_SCHEMA = "ovo.execution-usage/1"
BUSINESS_VIEW_SCHEMA = "ovo.business-view/1"
RISK_POLICY_SCHEMA = "ovo.risk-policy/1"
TASK_INTERFACE_SCHEMA = "ovo.task-interface/1"
MANAGED_SCHEDULE_SCHEMA = "ovo.managed-schedule/1"

CANONICAL_VERBS: Tuple[str, ...] = ("delegate", "status", "advance", "review", "adjust", "stop")
VERB_ALIASES: Dict[str, str] = {"next": "advance"}
_RISK_ORDER: Dict[str, int] = {"low": 0, "standard": 1, "elevated": 2, "high": 3}
_FALLBACK_BINDINGS: Dict[str, Tuple[str, str, Optional[str], bool, str]] = {
    "delegate": ("askovo do", "askovo_do", None, True, "Start a product-decision research task."),
    "status": ("askovo decide status", "askovo_decide_status", None, False, "Inspect study progress."),
    "advance": ("askovo deliver", "askovo_deliver", None, True, "Advance synthesis and Decision Brief."),
    "review": ("askovo audit", "askovo_audit", None, True, "Audit evidence and semantic review."),
    "adjust": ("askovo research watch", "askovo_research_watch", "adjust", True, "Adjust research watch scope."),
    "stop": ("askovo research watch --stop", "askovo_research_watch", "stop", True, "Stop active watch loop."),
}
_FALLBACK_KIND_TIERS: Dict[str, str] = {
    "private_polish": "low", "internal_deck": "low", "material_organize": "low", "personal_note": "low",
    "industry_analysis": "standard", "public_article": "standard", "product_spec": "standard", "research_brief": "standard",
    "external_marketing": "elevated", "account_ops": "elevated", "product_investment": "elevated", "external_publish": "elevated",
    "payment": "high", "procurement_dispute": "high", "irreversible_action": "high", "contract_signoff": "high",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_dt(value: Any) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    dt = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _load_ovo_module(name: str) -> Any:
    full = f"ovo_acceptance.{name}"
    try:
        return importlib.import_module(full)
    except ImportError:
        home = find_acceptance_home()
        if home is not None and home.is_dir():
            if str(home) not in sys.path:
                sys.path.insert(0, str(home))
            try:
                return importlib.import_module(full)
            except ImportError:
                return None
        return None


def has_ovo_acceptance() -> bool:
    return _load_ovo_module("verdicts") is not None


def aggregate_verdict(errors: int = 0, unchecked: int = 0, warnings: int = 0, *, canonical: bool = True) -> str:
    mod = _load_ovo_module("verdicts")
    if mod is not None:
        raw = mod.aggregate(errors=errors, unchecked=unchecked, warnings=warnings)
        return str(mod.to_canonical(raw) if canonical else raw)
    return "FAIL" if errors else (("UNPROVEN" if canonical else "UNCHECKED") if unchecked else ("PASS_WITH_GAP" if warnings else "PASS"))


def resolve_task_verb(verb: str) -> Dict[str, Any]:
    raw = str(verb or "").strip().lower()
    canonical = VERB_ALIASES.get(raw, raw)
    mod = _load_ovo_module("task_interface")
    if mod is not None:
        binding = dict(mod.resolve_verb(PRODUCT, canonical))
    else:
        if canonical not in _FALLBACK_BINDINGS:
            raise ValueError(f"unknown task verb: {verb!r}")
        cli, mcp, action, mutates, desc = _FALLBACK_BINDINGS[canonical]
        binding = {"product": PRODUCT, "verb": canonical, "cli": cli, "mcp": mcp, "action": action,
                   "mutates_state": mutates, "description": desc,
                   "required_fields": ["goal"] if canonical == "delegate" else ["task_id"]}
    if raw in VERB_ALIASES:
        binding["alias"], binding["alias_of"] = raw, canonical
    return binding


def build_askovo_task_manifest() -> Dict[str, Any]:
    mod = _load_ovo_module("task_interface")
    manifest = mod.build_interface_manifest(PRODUCT) if mod is not None else {
        "schema": TASK_INTERFACE_SCHEMA, "canonical_verbs": list(CANONICAL_VERBS),
        "products": {PRODUCT: {v: resolve_task_verb(v) for v in CANONICAL_VERBS}},
    }
    manifest["aliases"] = dict(VERB_ALIASES)
    return manifest


def normalize_askovo_task_call(
    verb: str, payload: Mapping[str, Any], *, actor: str = "host", now: Optional[str] = None,
) -> Dict[str, Any]:
    raw = str(verb or "").strip().lower()
    canonical = VERB_ALIASES.get(raw, raw)
    mod = _load_ovo_module("task_interface")
    if mod is not None:
        envelope = mod.normalize_task_envelope(PRODUCT, canonical, payload, actor=actor, now=now)
    else:
        binding, clean = resolve_task_verb(canonical), dict(payload)
        req = "goal" if canonical == "delegate" else "task_id"
        if not str(clean.get(req) or "").strip():
            raise ValueError(f"invalid task call: {canonical} requires non-empty {req}")
        digest = "sha256:" + hashlib.sha256(
            json.dumps(clean, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        envelope = {
            "schema": TASK_INTERFACE_SCHEMA, "product": PRODUCT, "verb": canonical,
            "task_id": str(clean.get("task_id") or f"task-{PRODUCT}-{digest[7:19]}"),
            "actor": str(actor or "host"), "normalized_at": str(now or _now_iso()),
            "binding": {k: binding[k] for k in ("cli", "mcp", "action", "mutates_state")},
            "mcp_arguments": dict(clean), "payload": clean, "payload_sha256": digest, "verdict": "PASS", "warnings": [],
        }
    if raw in VERB_ALIASES:
        envelope["alias"] = raw
    return envelope


def classify_askovo_risk(
    task_kind: str = "research_brief", *, external_write: bool = False,
    irreversible: bool = False, financial: bool = False, public_facing: bool = False,
) -> str:
    mod = _load_ovo_module("risk_policy")
    if mod is not None:
        return str(mod.classify_risk(task_kind, external_write=external_write, irreversible=irreversible,
                                     financial=financial, public_facing=public_facing))
    tier = _FALLBACK_KIND_TIERS.get(str(task_kind or "").strip().lower().replace("-", "_"), "standard")
    for cond, floor in ((public_facing, "standard"), (external_write, "elevated"), (financial or irreversible, "high")):
        if cond and _RISK_ORDER[tier] < _RISK_ORDER[floor]:
            tier = floor
    return tier


def evaluate_askovo_risk_gate(
    tier: str, checks: Iterable[Mapping[str, Any]], *, has_confirmation: bool = False,
    has_signed_authorization: bool = False, has_independent_review: bool = False, has_external_receipt: bool = False,
) -> Dict[str, Any]:
    mod = _load_ovo_module("risk_policy")
    if mod is not None:
        return dict(mod.evaluate_risk_gate(
            tier, checks, has_confirmation=has_confirmation, has_signed_authorization=has_signed_authorization,
            has_independent_review=has_independent_review, has_external_receipt=has_external_receipt,
        ))
    t = str(tier or "standard").strip().lower()
    if t not in _RISK_ORDER:
        raise ValueError(f"unknown risk tier: {tier!r}")
    logged, warnings, blockers, err, unchk, warn = [], [], [], 0, 0, 0
    for idx, raw in enumerate(checks or ()):
        v = str((raw or {}).get("verdict") or "UNCHECKED").upper()
        cid, detail = str((raw or {}).get("check_id") or f"check-{idx}"), str((raw or {}).get("detail") or "")
        logged.append({"check_id": cid, "verdict": v, "detail": detail})
        if v in ("FAIL", "EXPIRED", "BLOCKED") and t != "low":
            err += 1; blockers.append({"code": "check_failed", "source": cid, "detail": detail or v})
        elif v in ("UNCHECKED", "INDETERMINATE", "UNPROVEN"):
            unchk += int(t != "low"); warn += int(t == "low")
            warnings.append({"code": "check_unchecked", "source": cid, "detail": detail or v})
            if t != "low":
                blockers.append({"code": "evidence_unproven", "source": cid, "detail": detail or v})
        elif v == "PASS_WITH_GAP":
            warn += 1; warnings.append({"code": "check_warning", "source": cid, "detail": detail or v})
            if t == "high":
                blockers.append({"code": "warning_blocked_by_policy", "source": cid, "detail": detail or v})
    for req, ok, code, msg in (
        (t != "low", has_confirmation, "missing_topic_confirmation", "Topic confirmation required."),
        (t in ("elevated", "high"), has_signed_authorization, "missing_signed_authorization", "Signed authorization required."),
        (t == "high", has_independent_review, "missing_independent_verification", "Independent review required."),
    ):
        if req and not ok:
            blockers.append({"code": code, "source": f"gate:{code}", "detail": msg})
    verdict = "FAIL" if err else ("BLOCKED" if blockers and not unchk else aggregate_verdict(err, unchk, warn))
    return {"schema": RISK_POLICY_SCHEMA, "tier": t, "verdict": verdict, "allowed": not blockers,
            "can_auto_deliver": (not blockers and t == "low"), "logging_items": logged,
            "display_warnings": warnings, "blocking_reasons": blockers}


def project_askovo_business_view(task_result: Mapping[str, Any], *, risk_tier: str = "standard", include_technical: bool = False) -> Dict[str, Any]:
    mod = _load_ovo_module("business_view")
    if mod is not None:
        return dict(mod.project_business_view(task_result, product=PRODUCT, risk_tier=risk_tier, include_technical=include_technical))
    deliverables = [str(x) for x in (task_result.get("deliverables") or []) if str(x).strip()]
    blockers = [str(x) for x in (task_result.get("blockers") or []) if str(x).strip()]
    decisions = [str(x) for x in (task_result.get("decisions_needed") or []) if str(x).strip()]
    view: Dict[str, Any] = {
        "schema": BUSINESS_VIEW_SCHEMA, "product": PRODUCT, "status": str(task_result.get("status") or "running"), "risk_tier": risk_tier,
        "outcome_summary": str(task_result.get("outcome_summary") or task_result.get("summary") or "Askovo 研究任务推进中。"),
        "deliverables": deliverables, "blockers": blockers, "decisions_needed": decisions,
        "next_step": str(task_result.get("next_step") or (decisions[0] if decisions else "按当前进度继续推进下一步")),
        "human_effort_minutes": {"supervision": 0.0, "confirmation": 0.0, "rework": 0.0, "acceptance": 0.0, "total": 0.0},
        "technical_details_ref": f"task:{PRODUCT}:{task_result.get('task_id') or 'unnamed'}",
    }
    if include_technical:
        view["technical_details"] = {k: task_result[k] for k in ("task_id", "checks") if k in task_result}
    return view


def render_askovo_business_markdown(view: Mapping[str, Any]) -> str:
    mod = _load_ovo_module("business_view")
    if mod is not None:
        return str(mod.render_business_markdown(view))
    lines = [f"# Askovo 需求研究：{view.get('status', 'running')}", "", str(view.get("outcome_summary") or ""), ""]
    lines.extend(f"- 成果：{item}" for item in (view.get("deliverables") or []))
    lines.extend(f"- 阻塞：{item}" for item in (view.get("blockers") or []))
    lines.extend(f"- 待确认：{item}" for item in (view.get("decisions_needed") or []))
    return "\n".join(lines + ["", f"下一步：{view.get('next_step') or '继续推进'}"]) + "\n"


def create_managed_schedule(
    task_id: str, interval_seconds: int, *, authorization_id: Optional[str] = None,
    authorization_expires_at: Optional[Any] = None, max_retries: int = 3, now: Optional[Any] = None,
) -> Dict[str, Any]:
    mod = _load_ovo_module("managed_host")
    if mod is not None:
        return dict(mod.create_schedule(task_id, PRODUCT, interval_seconds, authorization_id=authorization_id,
                                        authorization_expires_at=authorization_expires_at, max_retries=max_retries, now=now))
    now_str = _parse_dt(now).isoformat(timespec="seconds")
    exp_str = _parse_dt(authorization_expires_at).isoformat(timespec="seconds") if authorization_expires_at else None
    sched_hash = hashlib.sha256(f"{PRODUCT}:{task_id}".encode("utf-8")).hexdigest()[:12]
    return {
        "schema": MANAGED_SCHEDULE_SCHEMA, "schedule_id": f"sched-{sched_hash}", "task_id": str(task_id).strip(),
        "product": PRODUCT, "interval_seconds": interval_seconds, "authorization_id": str(authorization_id).strip() if authorization_id else None,
        "authorization_expires_at": exp_str, "max_retries": max_retries, "retry_count": 0, "status": "active",
        "paused": False, "blocked_reason_code": "", "escalation_required": False, "created_at": now_str,
        "last_tick_at": None, "next_due_at": now_str, "last_tick_window": None, "resume_checkpoint": None, "completed_windows": [],
    }


def evaluate_managed_schedule_due(schedule: Dict[str, Any], *, now: Optional[Any] = None, authorization_revoked: bool = False) -> Dict[str, Any]:
    mod = _load_ovo_module("managed_host")
    if mod is not None:
        return dict(mod.evaluate_due(schedule, now=now, authorization_revoked=authorization_revoked))
    now_dt = _parse_dt(now)
    now_str = now_dt.isoformat(timespec="seconds")
    window = int(now_dt.timestamp() // float(schedule["interval_seconds"]))
    base = {"evaluated_at": now_str, "tick_window": window, "idempotency_key": f"{schedule['task_id']}:{window}", "next_due_at": schedule.get("next_due_at")}
    if authorization_revoked:
        schedule.update(paused=True, status="paused", escalation_required=True, blocked_reason_code="authorization_revoked")
        return dict(base, due=False, verdict="BLOCKED", reason="authorization_revoked", escalation_required=True, blocked_reason_code="authorization_revoked")
    if schedule.get("authorization_expires_at") and now_dt >= _parse_dt(schedule["authorization_expires_at"]):
        schedule.update(paused=True, status="paused", escalation_required=True, blocked_reason_code="authorization_expired")
        return dict(base, due=False, verdict="EXPIRED", reason="authorization_expired", escalation_required=True, blocked_reason_code="authorization_expired")
    if schedule.get("paused") or schedule.get("status") in ("paused", "cancelled", "completed"):
        reason = str(schedule.get("blocked_reason_code") or f"schedule_{schedule.get('status', 'paused')}")
        return dict(base, due=False, verdict="BLOCKED", reason=reason, escalation_required=bool(schedule.get("escalation_required")), blocked_reason_code=reason)
    if schedule.get("next_due_at") and now_dt < _parse_dt(schedule["next_due_at"]):
        return dict(base, due=False, verdict="NOT_APPLICABLE", reason="not_due", escalation_required=False, blocked_reason_code="")
    return dict(base, due=True, verdict="PASS", reason="due", escalation_required=False, blocked_reason_code="")


def build_execution_usage_record(
    *, task_id: str, run_id: str, step_id: str, capability_id: str, wall_seconds: float,
    status: str = "succeeded", acceptance_state: str = "unreviewed", usage_id: Optional[str] = None,
    occurred_at: Optional[str] = None, provider_ref: str = "askovo-local",
    count: int = 1, retries: int = 0, failures: int = 0, tokens_in: Optional[int] = None,
    tokens_out: Optional[int] = None, cpu_seconds: Optional[float] = None, storage_bytes: Optional[int] = None,
) -> Dict[str, Any]:
    """Build a Verovo-compatible ``ovo.execution-usage/1`` resource usage record (non-financial)."""
    ts = str(occurred_at or _now_iso())
    uid = str(usage_id or "").strip() or ("usage-askovo-" + hashlib.sha256(f"{task_id}:{run_id}:{step_id}:{ts}".encode("utf-8")).hexdigest()[:12])
    resources: Dict[str, Any] = {"wall_seconds": max(0.0, float(wall_seconds))}
    for key, val in (("cpu_seconds", cpu_seconds), ("tokens_in", tokens_in), ("tokens_out", tokens_out), ("storage_bytes", storage_bytes)):
        if val is not None:
            resources[key] = max(0, val)
    return {
        "schema": EXECUTION_USAGE_SCHEMA, "usage_id": uid, "task_id": str(task_id).strip(), "run_id": str(run_id).strip(),
        "step_id": str(step_id).strip(), "product": PRODUCT, "occurred_at": ts, "financialized": False,
        "provider": {"provider_ref": str(provider_ref).strip(), "capability_id": str(capability_id).strip()},
        "resources": resources,
        "attempts": {"count": max(1, int(count)), "retries": max(0, int(retries)), "failures": max(0, int(failures))},
        "outcome": {"status": str(status).strip(), "acceptance_state": str(acceptance_state).strip()},
    }
