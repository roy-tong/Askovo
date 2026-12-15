"""ASK-02: Continuous product & market intelligence tracking over Askovo studies.

Tracks competitor moves, pricing changes and demand shifts via append-only
snapshots, detects conflicts against active assumptions and prior decisions,
and enforces fail-closed authorization schedules via ``ovo.managed-schedule/1``.
Never mutates canonical ``product-reasoning.json`` or decision records.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from askovo.delivery.family_bridge import (
    aggregate_verdict,
    classify_askovo_risk,
    create_managed_schedule,
    evaluate_managed_schedule_due,
    project_askovo_business_view,
)

SCHEMA = "askovo.product-intel/1"
SNAPSHOT_SCHEMA = "askovo.product-intel-snapshot/1"
STATE_RELATIVE = Path("04-findings/product-intel.json")
SNAPSHOTS_RELATIVE = Path("04-findings/product-intel-snapshots.jsonl")

COUNTER_STANCES = frozenset({"contradicts", "counter", "against", "refutes"})
ADVERSE_DIRECTIONS = frozenset({"falling", "declining", "negative", "rejected", "down", "churn", "shrinking"})
ADVERSE_CHANGES = frozenset({"price_drop", "undercut", "free_tier", "churn_spike", "rejection", "regulatory_block"})
_STOP_TOKENS = frozenset({"the", "and", "for", "with", "that", "this", "from", "are", "not", "will", "can", "into"})
_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]{2,}")


def _now_iso(value: Optional[Any] = None) -> str:
    if value is None:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")
    if isinstance(value, datetime):
        dt = value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.isoformat(timespec="seconds")
    text = str(value).strip()
    dt = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    dt = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return dt.isoformat(timespec="seconds")


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", str(text or "").strip().lower()).strip("-")
    return cleaned[:40] or "subject"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _append_jsonl(path: Path, record: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def _tokens(text: Any) -> Set[str]:
    return {t for t in _TOKEN_RE.findall(str(text or "").lower()) if len(t) >= 2 and t not in _STOP_TOKENS}


def _norm_items(raw: Optional[Sequence[Any]], default_key: str) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for idx, entry in enumerate(raw or ()):
        if isinstance(entry, Mapping):
            row = dict(entry)
            key = str(row.get(default_key) or row.get("name") or row.get("entity")
                      or row.get("topic") or row.get("id") or f"item-{idx + 1}").strip()
            row.setdefault(default_key, key)
            items.append(row)
        elif str(entry or "").strip():
            text = str(entry).strip()
            items.append({default_key: text, "summary": text})
    return items


def _index_by_key(items: Sequence[Mapping[str, Any]], key_fields: Tuple[str, ...]) -> Dict[str, Dict[str, Any]]:
    indexed: Dict[str, Dict[str, Any]] = {}
    for idx, item in enumerate(items):
        key = ""
        for field in key_fields:
            val = str(item.get(field) or "").strip()
            if val:
                key = val.lower()
                break
        if not key:
            key = f"item-{idx + 1}"
        indexed[key] = dict(item)
    return indexed


def _diff_competitors(prev: Sequence[Mapping[str, Any]], curr: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    p_map = _index_by_key(prev, ("name", "competitor", "entity", "id"))
    c_map = _index_by_key(curr, ("name", "competitor", "entity", "id"))
    moves: List[Dict[str, Any]] = []
    for key, item in c_map.items():
        if key not in p_map:
            moves.append({"change": "added", "entity": item.get("name") or item.get("competitor") or key,
                          "after": item, "summary": str(item.get("move") or item.get("summary") or f"新监测竞品：{key}")})
        elif p_map[key] != item:
            changed_fields = sorted(k for k in set(p_map[key]) | set(item) if p_map[key].get(k) != item.get(k))
            moves.append({"change": "updated", "entity": item.get("name") or item.get("competitor") or key,
                          "changed_fields": changed_fields, "before": p_map[key], "after": item,
                          "summary": str(item.get("move") or item.get("summary") or f"{key} 变更字段：{', '.join(changed_fields)}")})
    for key, item in p_map.items():
        if key not in c_map:
            moves.append({"change": "removed", "entity": item.get("name") or item.get("competitor") or key,
                          "before": item, "summary": f"竞品移除或下线：{key}"})
    return moves


def _num(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _diff_pricing(prev: Sequence[Mapping[str, Any]], curr: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    p_map = _index_by_key(prev, ("key", "entity", "competitor", "plan", "tier", "name"))
    c_map = _index_by_key(curr, ("key", "entity", "competitor", "plan", "tier", "name"))
    changes: List[Dict[str, Any]] = []
    for key, item in c_map.items():
        if key not in p_map:
            changes.append({"change": "added", "entity": item.get("entity") or item.get("competitor") or key,
                            "after": item, "summary": str(item.get("summary") or f"新增定价信号：{key}")})
        elif p_map[key] != item:
            old_p, new_p = _num(p_map[key].get("price")), _num(item.get("price"))
            entry: Dict[str, Any] = {"change": "updated", "entity": item.get("entity") or item.get("competitor") or key,
                                     "before": p_map[key], "after": item}
            if old_p is not None and new_p is not None and old_p != new_p:
                delta = round(new_p - old_p, 4)
                entry["price_delta"] = delta
                entry["pct_change"] = round((delta / old_p) * 100.0, 2) if old_p else None
                entry["change_type"] = "price_drop" if delta < 0 else "price_increase"
                entry["summary"] = f"{entry['entity']} 价格由 {old_p} 变动为 {new_p}（{delta:+}）"
            else:
                entry["summary"] = str(item.get("summary") or f"{entry['entity']} 定价条件发生变化")
            changes.append(entry)
    for key, item in p_map.items():
        if key not in c_map:
            changes.append({"change": "removed", "entity": item.get("entity") or item.get("competitor") or key,
                            "before": item, "summary": f"定价信号消失：{key}"})
    return changes


def _diff_demand(prev: Sequence[Mapping[str, Any]], curr: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    p_map = _index_by_key(prev, ("topic", "segment", "metric", "signal", "name"))
    c_map = _index_by_key(curr, ("topic", "segment", "metric", "signal", "name"))
    shifts: List[Dict[str, Any]] = []
    for key, item in c_map.items():
        if key not in p_map:
            shifts.append({"change": "added", "topic": item.get("topic") or item.get("segment") or key,
                           "direction": str(item.get("direction") or "").lower(), "after": item,
                           "summary": str(item.get("summary") or f"新增需求信号：{key}")})
        elif p_map[key] != item:
            old_dir = str(p_map[key].get("direction") or "").lower()
            new_dir = str(item.get("direction") or "").lower()
            shifts.append({"change": "updated", "topic": item.get("topic") or item.get("segment") or key,
                           "previous_direction": old_dir, "direction": new_dir,
                           "direction_flipped": bool(old_dir and new_dir and old_dir != new_dir),
                           "before": p_map[key], "after": item,
                           "summary": str(item.get("summary") or f"需求信号「{key}」发生变化")})
    for key, item in p_map.items():
        if key not in c_map:
            shifts.append({"change": "removed", "topic": item.get("topic") or item.get("segment") or key,
                           "before": item, "summary": f"需求信号消失：{key}"})
    return shifts


def _extract_active_assumptions(study_dir: Path) -> List[Dict[str, str]]:
    targets: List[Dict[str, str]] = []
    study = _read_json(study_dir / "study.json")
    if isinstance(study, Mapping):
        for idx, hyp in enumerate(study.get("hypotheses") or []):
            if not isinstance(hyp, Mapping):
                continue
            hid = str(hyp.get("id") or f"H{idx + 1}")
            if hyp.get("statement"):
                targets.append({"ref": f"study.hypotheses.{hid}", "kind": "hypothesis", "text": str(hyp["statement"])})
            if hyp.get("falsified_if"):
                targets.append({"ref": f"study.hypotheses.{hid}.falsified_if", "kind": "falsifier", "text": str(hyp["falsified_if"])})

    reasoning = _read_json(study_dir / "04-findings" / "product-reasoning.json")
    if isinstance(reasoning, Mapping):
        for chain in reasoning.get("chains") or []:
            if not isinstance(chain, Mapping):
                continue
            cid = str(chain.get("id") or "PR")
            nodes = chain.get("nodes") if isinstance(chain.get("nodes"), Mapping) else {}
            for node_name, node in nodes.items():
                if not isinstance(node, Mapping):
                    continue
                for idx, text in enumerate(node.get("assumptions") or []):
                    if str(text).strip():
                        targets.append({"ref": f"{cid}.{node_name}.assumptions[{idx}]", "kind": "assumption", "text": str(text)})
                if node_name == "business":
                    if node.get("pricing_hypothesis"):
                        targets.append({"ref": f"{cid}.business.pricing_hypothesis", "kind": "pricing_hypothesis", "text": str(node["pricing_hypothesis"])})
                    gate = node.get("gate") if isinstance(node.get("gate"), Mapping) else {}
                    if gate.get("revisit_trigger"):
                        targets.append({"ref": f"{cid}.business.gate.revisit_trigger", "kind": "revisit_trigger", "text": str(gate["revisit_trigger"])})
    return targets


def _detect_conflicts(
    study_dir: Path,
    diff: Mapping[str, List[Dict[str, Any]]],
    observations: Mapping[str, Any],
) -> List[Dict[str, Any]]:
    targets = _extract_active_assumptions(study_dir)
    conflicts: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, str]] = set()

    def _add(target_ref: str, target_text: str, dim: str, summary: str, reason: str, severity: str = "high") -> None:
        key = (target_ref, summary)
        if key in seen:
            return
        seen.add(key)
        conflicts.append({
            "conflict_id": f"CONF-{len(conflicts) + 1:03d}",
            "target_ref": target_ref, "target_text": target_text,
            "dimension": dim, "observation_summary": summary,
            "reason": reason, "severity": severity,
        })

    # 1. Explicit counter-evidence entries in observations
    for entry in observations.get("counter_evidence") or []:
        row = dict(entry) if isinstance(entry, Mapping) else {"summary": str(entry)}
        summary = str(row.get("summary") or row.get("statement") or row.get("detail") or "").strip()
        if not summary:
            continue
        target_ref = str(row.get("conflicts_with") or row.get("target_ref") or "active_decision").strip()
        matched_text = next((t["text"] for t in targets if t["ref"] == target_ref), "")
        _add(target_ref, matched_text, "counter_evidence", summary, "explicit_counter_evidence", "high")

    # 2. Check changed items across the 3 dimensions for explicit stance or assumption/falsifier overlap
    for dim, rows in (("competitor_moves", diff.get("competitor_moves") or []),
                      ("pricing_changes", diff.get("pricing_changes") or []),
                      ("demand_shifts", diff.get("demand_shifts") or [])):
        for row in rows:
            after = row.get("after") if isinstance(row.get("after"), Mapping) else {}
            stance = str(after.get("stance") or row.get("stance") or "").strip().lower()
            explicit_target = str(after.get("conflicts_with") or row.get("conflicts_with") or "").strip()
            summary = str(row.get("summary") or after.get("summary") or "").strip()
            direction = str(row.get("direction") or after.get("direction") or "").strip().lower()
            change_type = str(row.get("change_type") or after.get("change_type") or "").strip().lower()
            if stance in COUNTER_STANCES or explicit_target:
                ref = explicit_target or f"active_{dim}"
                matched_text = next((t["text"] for t in targets if t["ref"] == ref), "")
                _add(ref, matched_text, dim, summary, "contradicting_observation", "high")
                continue
            is_adverse = (
                direction in ADVERSE_DIRECTIONS
                or change_type in ADVERSE_CHANGES
                or bool(row.get("direction_flipped"))
                or (isinstance(row.get("price_delta"), (int, float)) and row["price_delta"] < 0)
            )
            if not is_adverse:
                continue
            obs_tokens = _tokens(summary + " " + json.dumps(after, ensure_ascii=False))
            for target in targets:
                overlap = obs_tokens & _tokens(target["text"])
                if len(overlap) >= 2 or (dim == "pricing_changes" and target["kind"] == "pricing_hypothesis"):
                    _add(target["ref"], target["text"], dim, summary,
                         f"adverse_{dim}_conflicts_with_{target['kind']}",
                         "high" if target["kind"] in ("falsifier", "revisit_trigger") else "medium")
    return conflicts


def _build_recommendations(study_dir: Path, diff: Mapping[str, List[Dict[str, Any]]], conflicts: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    recs: List[Dict[str, Any]] = []
    if conflicts:
        recs.append({
            "action": "re_open_decision_gate",
            "priority": "high",
            "reason": f"检测到 {len(conflicts)} 条与现有假设或复核触发条件冲突的反证信号。",
            "targets": [c["target_ref"] for c in conflicts[:5]],
            "suggested_command": f"askovo review {study_dir}",
        })
    if diff.get("pricing_changes"):
        recs.append({
            "action": "re_evaluate_pricing",
            "priority": "medium",
            "reason": f"监测到 {len(diff['pricing_changes'])} 项定价变化，需复核定价假设与支付意愿边界。",
            "suggested_command": f"askovo intel status {study_dir}",
        })
    if diff.get("competitor_moves"):
        recs.append({
            "action": "re_evaluate_positioning",
            "priority": "medium",
            "reason": f"监测到 {len(diff['competitor_moves'])} 项竞品动态，需核对替代方案与差异化定位。",
            "suggested_command": f"askovo intel status {study_dir}",
        })
    if diff.get("demand_shifts"):
        recs.append({
            "action": "re_verify_demand_hypothesis",
            "priority": "medium",
            "reason": f"监测到 {len(diff['demand_shifts'])} 项需求信号变化，需确认目标客群与核心痛点是否漂移。",
            "suggested_command": f"askovo audit {study_dir}",
        })
    return recs


def init_intel_tracker(
    study_dir: str | Path,
    subject: str,
    *,
    competitors: Optional[Sequence[Any]] = None,
    pricing_signals: Optional[Sequence[Any]] = None,
    demand_signals: Optional[Sequence[Any]] = None,
    interval_seconds: int = 86400,
    authorization_id: Optional[str] = None,
    authorization_expires_at: Optional[Any] = None,
    now: Optional[Any] = None,
) -> Dict[str, Any]:
    """Initialize ``04-findings/product-intel.json`` and its ``ovo.managed-schedule/1`` record."""
    root = Path(study_dir).resolve()
    subj = str(subject or "").strip()
    if not subj:
        raise ValueError("subject must be a non-empty string")
    study = _read_json(root / "study.json")
    study_id = str(study.get("study_id") or root.name) if isinstance(study, Mapping) else root.name
    ts = _now_iso(now)
    task_id = f"intel:{study_id}:{_slug(subj)}"
    schedule = create_managed_schedule(
        task_id, interval_seconds, authorization_id=authorization_id,
        authorization_expires_at=authorization_expires_at, now=ts,
    )
    baseline = {
        "competitors": _norm_items(competitors, "name"),
        "pricing_signals": _norm_items(pricing_signals, "entity"),
        "demand_signals": _norm_items(demand_signals, "topic"),
    }
    state: Dict[str, Any] = {
        "schema": SCHEMA,
        "tracker_id": f"INTEL-{hashlib.sha256(task_id.encode('utf-8')).hexdigest()[:8].upper()}",
        "study_id": study_id,
        "subject": subj,
        "status": "active",
        "created_at": ts,
        "updated_at": ts,
        "baseline": baseline,
        "latest_snapshot": None,
        "snapshot_count": 0,
        "needs_re_review": False,
        "last_diff": None,
        "last_conflicts": [],
        "pending_recommendations": [],
        "schedule": schedule,
        "boundary": "仅跟踪并比对已输入的产品情报快照；不自动改写决策、不自动晋升权威证据，也不在授权过期后静默执行。",
    }
    _atomic_write_json(root / STATE_RELATIVE, state)
    return state


def ingest_snapshot(
    study_dir: str | Path,
    observations: Mapping[str, Any],
    *,
    observed_at: Optional[Any] = None,
) -> Dict[str, Any]:
    """Append a timestamped intelligence snapshot, diff against baseline, and detect assumption conflicts."""
    root = Path(study_dir).resolve()
    state = _read_json(root / STATE_RELATIVE)
    if not isinstance(state, dict) or state.get("schema") != SCHEMA:
        raise ValueError("product-intel tracker is not initialized; run init_intel_tracker first")
    if not isinstance(observations, Mapping):
        raise ValueError("observations must be a mapping")

    ts = _now_iso(observed_at)
    prev_obs = (state.get("latest_snapshot") or {}).get("observations") or state.get("baseline") or {}
    curr_comp = _norm_items(observations.get("competitors") if "competitors" in observations else prev_obs.get("competitors"), "name")
    curr_price = _norm_items(observations.get("pricing_signals") if "pricing_signals" in observations else prev_obs.get("pricing_signals"), "entity")
    curr_demand = _norm_items(observations.get("demand_signals") if "demand_signals" in observations else prev_obs.get("demand_signals"), "topic")

    diff = {
        "competitor_moves": _diff_competitors(prev_obs.get("competitors") or [], curr_comp)
        + _norm_items(observations.get("competitor_moves"), "entity"),
        "pricing_changes": _diff_pricing(prev_obs.get("pricing_signals") or [], curr_price)
        + _norm_items(observations.get("pricing_changes"), "entity"),
        "demand_shifts": _diff_demand(prev_obs.get("demand_signals") or [], curr_demand)
        + _norm_items(observations.get("demand_shifts"), "topic"),
    }
    conflicts = _detect_conflicts(root, diff, observations)
    material_change = any(bool(diff[k]) for k in ("competitor_moves", "pricing_changes", "demand_shifts"))
    needs_re_review = bool(material_change or conflicts)
    recommendations = _build_recommendations(root, diff, conflicts)

    normalized_obs = {
        "competitors": curr_comp,
        "pricing_signals": curr_price,
        "demand_signals": curr_demand,
        "counter_evidence": list(observations.get("counter_evidence") or []),
        "source_refs": [str(x) for x in (observations.get("source_refs") or []) if str(x).strip()],
    }
    snap_num = int(state.get("snapshot_count") or 0) + 1
    content_sha = "sha256:" + hashlib.sha256(
        json.dumps(normalized_obs, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    snapshot: Dict[str, Any] = {
        "schema": SNAPSHOT_SCHEMA, "snapshot_id": f"SNAP-{snap_num:04d}", "tracker_id": state["tracker_id"],
        "study_id": state["study_id"], "observed_at": ts, "observations": normalized_obs, "diff": diff,
        "material_change": material_change, "conflicts": conflicts, "needs_re_review": needs_re_review,
        "recommendations": recommendations, "content_sha256": content_sha,
        "verdict": aggregate_verdict(warnings=1 if needs_re_review else 0, canonical=True),
    }
    _append_jsonl(root / SNAPSHOTS_RELATIVE, snapshot)

    state.update(
        snapshot_count=snap_num, updated_at=ts, last_diff=diff, last_conflicts=conflicts,
        needs_re_review=needs_re_review, pending_recommendations=recommendations,
        latest_snapshot={"snapshot_id": snapshot["snapshot_id"], "observed_at": ts,
                         "content_sha256": content_sha, "observations": normalized_obs},
    )
    _atomic_write_json(root / STATE_RELATIVE, state)
    return snapshot


def evaluate_intel_due(study_dir: str | Path, *, now: Optional[Any] = None, authorization_revoked: bool = False) -> Dict[str, Any]:
    """Evaluate schedule due status (fail-closed on auth expiry/revocation) and re-review triggers."""
    root = Path(study_dir).resolve()
    state = _read_json(root / STATE_RELATIVE)
    if not isinstance(state, dict) or state.get("schema") != SCHEMA:
        raise ValueError("product-intel tracker is not initialized; run init_intel_tracker first")

    schedule = dict(state.get("schedule") or {})
    due_eval = evaluate_managed_schedule_due(schedule, now=now, authorization_revoked=authorization_revoked)
    state["schedule"] = schedule
    if schedule.get("paused"):
        state["status"] = "paused"
    state["updated_at"] = due_eval["evaluated_at"]
    _atomic_write_json(root / STATE_RELATIVE, state)

    needs_re_review = bool(state.get("needs_re_review"))
    recs = list(state.get("pending_recommendations") or [])
    blockers: List[str] = [f"授权状态导致跟踪暂停：{due_eval.get('blocked_reason_code')}"] if due_eval.get("escalation_required") else []
    decisions: List[str] = []
    if due_eval.get("escalation_required"):
        decisions.append("请重新授权后再继续运行持续产品情报跟踪")
    if needs_re_review:
        decisions.append("最新产品情报存在实质变化或反证冲突，需要复核产品决策")

    view = project_askovo_business_view({
        "task_id": state["tracker_id"],
        "status": "unable_to_complete" if due_eval.get("escalation_required") else ("needs_decision" if needs_re_review else "running"),
        "blockers": blockers, "decisions_needed": decisions,
        "next_step": decisions[0] if decisions else ("按周期采集新快照" if due_eval["due"] else "等待下一次跟踪窗口"),
        "outcome_summary": f"「{state['subject']}」持续情报评估：{due_eval['reason']}，待复核={needs_re_review}。",
    }, risk_tier=classify_askovo_risk("research_brief"))

    return {
        "schema": SCHEMA, "tracker_id": state["tracker_id"], "study_id": state["study_id"],
        "subject": state["subject"], "due": bool(due_eval["due"]), "verdict": due_eval["verdict"],
        "reason": due_eval["reason"], "escalation_required": bool(due_eval["escalation_required"]),
        "blocked_reason_code": due_eval["blocked_reason_code"], "schedule_status": schedule.get("status", "active"),
        "paused": bool(schedule.get("paused", False)), "needs_re_review": needs_re_review,
        "recommendations": recs, "evaluated_at": due_eval["evaluated_at"], "business_view": view,
    }


def intel_status(study_dir: str | Path, *, now: Optional[Any] = None) -> Dict[str, Any]:
    """Return a business-first summary of what changed since the last decision and whether re-review is needed."""
    root = Path(study_dir).resolve()
    state = _read_json(root / STATE_RELATIVE)
    if not isinstance(state, dict) or state.get("schema") != SCHEMA:
        view = project_askovo_business_view({
            "task_id": root.name, "status": "needs_input", "blockers": ["尚未初始化持续产品情报跟踪器"],
            "next_step": f"运行 askovo intel init {root} --subject <主题> 启动跟踪",
            "outcome_summary": f"研究「{root.name}」尚未启用持续产品情报跟踪。",
        }, risk_tier=classify_askovo_risk("research_brief"))
        return {"schema": SCHEMA, "initialized": False, "study_id": root.name,
                "verdict": aggregate_verdict(unchecked=1, canonical=True),
                "needs_re_review": False, "recommendations": [], "business_view": view}

    diff = state.get("last_diff") or {"competitor_moves": [], "pricing_changes": [], "demand_shifts": []}
    conflicts = list(state.get("last_conflicts") or [])
    recs = list(state.get("pending_recommendations") or [])
    schedule = dict(state.get("schedule") or {})
    due_preview = evaluate_managed_schedule_due(dict(schedule), now=now) if schedule else {"due": False, "verdict": "UNPROVEN", "reason": "no_schedule"}
    needs_re_review = bool(state.get("needs_re_review"))
    counts = {k: len(diff.get(k) or []) for k in ("competitor_moves", "pricing_changes", "demand_shifts")}
    counts["conflicts"] = len(conflicts)
    deliverables = [f"竞品动态：{counts['competitor_moves']} 项", f"定价变化：{counts['pricing_changes']} 项",
                    f"需求偏移：{counts['demand_shifts']} 项", f"假设/决策冲突：{counts['conflicts']} 项"]
    blockers = [f"跟踪暂停：{due_preview['blocked_reason_code']}"] if due_preview.get("escalation_required") else []
    decisions = [r["reason"] for r in recs] if needs_re_review else []
    verdict = due_preview["verdict"] if due_preview.get("escalation_required") else aggregate_verdict(warnings=1 if needs_re_review else 0, canonical=True)
    status = "unable_to_complete" if blockers else ("needs_decision" if needs_re_review else "completed")
    summary = f"「{state['subject']}」共记录 {state.get('snapshot_count', 0)} 次情报快照，" + (
        "存在需复核的变化或反证冲突。" if needs_re_review else "暂无触发决策复核的新变化。"
    )
    view = project_askovo_business_view({
        "task_id": state["tracker_id"], "status": status, "deliverables": deliverables, "blockers": blockers,
        "decisions_needed": decisions, "next_step": recs[0]["reason"] if recs else "继续按周期关注竞品、定价与需求信号",
        "outcome_summary": summary,
    }, risk_tier=classify_askovo_risk("research_brief"))

    return {
        "schema": SCHEMA, "initialized": True, "tracker_id": state["tracker_id"], "study_id": state["study_id"],
        "subject": state["subject"], "status": state.get("status", "active"),
        "snapshot_count": int(state.get("snapshot_count") or 0),
        "last_observed_at": (state.get("latest_snapshot") or {}).get("observed_at"),
        "schedule_status": schedule.get("status", "active"), "due_preview": due_preview,
        "changes_summary": counts, "last_diff": diff, "conflicts": conflicts,
        "needs_re_review": needs_re_review, "recommendations": recs, "verdict": verdict,
        "business_view": view, "boundary": state.get("boundary", ""),
    }
