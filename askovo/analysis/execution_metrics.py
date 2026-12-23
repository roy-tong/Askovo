"""ASK-01: Research execution capability verification over Askovo study artifacts.

Quantifies actual research execution value (evidence-backed novel insights,
falsifiable hypothesis resolution, counter-evidence discovery, actionable
decision contribution, and recorded human effort) without fabricating timing
or inflating synthetic fixtures into production proof.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from askovo.delivery.family_bridge import (
    aggregate_verdict,
    classify_askovo_risk,
    project_askovo_business_view,
)

SCHEMA = "askovo.execution-verification/1"
COUNTER_STANCES = frozenset({"contradicts", "counter", "against", "refutes"})
COUNTER_ROLES = frozenset({"substitute_rejector", "control", "counter"})
VALIDATED_STATES = frozenset({"validated", "decided", "confirmed", "supported"})
FALSIFIED_STATES = frozenset({"falsified", "refuted", "invalidated", "rejected"})
_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
NOVELTY_METHOD = "literal_token_jaccard_v2_cjk_bigram"
#: With CJK bigrams a paraphrase that only swaps the subject scores ~0.65 and
#: a different claim about the same topic ~0.1-0.3; 0.6 separates them while a
#: claim that merely embeds the assumption inside new content stays below it.
RESTATED_JACCARD = 0.6


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _read_jsonl(path: Path, *, skipped: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Read a JSONL file; unparsable or non-object lines are reported, never dropped silently (ASK-174)."""
    if not path.is_file():
        return []
    rows: List[Dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        if skipped is not None:
            skipped.append({"file": path.name, "line": None, "error": "unreadable: %s" % exc})
        return rows
    for number, line in enumerate(lines, start=1):
        text = line.strip()
        if not text:
            continue
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            if skipped is not None:
                skipped.append({"file": path.name, "line": number, "error": "invalid json: %s" % exc.msg})
            continue
        if isinstance(obj, dict):
            rows.append(obj)
        elif skipped is not None:
            skipped.append({"file": path.name, "line": number, "error": "not an object"})
    return rows


def _tokens(text: Any) -> Set[str]:
    lowered = str(text or "").lower()
    tokens = {t for t in _TOKEN_RE.findall(lowered) if len(t) > 1 or "\u4e00" <= t <= "\u9fff"}
    # A whole Chinese run is one token to the regex above, so two paraphrases
    # sharing no run would look unrelated. Character bigrams give restated
    # Chinese statements a real overlap signal while staying literal.
    for run in _CJK_RE.findall(lowered):
        tokens.update(run[i:i + 2] for i in range(len(run) - 1))
        if len(run) == 1:
            tokens.add(run)
    return tokens


def _jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return (len(ta & tb) / float(len(ta | tb))) if (ta and tb) else 0.0


def _load_evidence(study_dir: Path) -> Tuple[Dict[str, Dict[str, Any]], List[str], Dict[str, Any]]:
    sources: List[str] = []
    by_id: Dict[str, Dict[str, Any]] = {}
    skipped: List[Dict[str, Any]] = []
    candidates = [study_dir / "02-data" / "evidence.jsonl", study_dir / "03-evidence" / "evidence.jsonl"]
    for sub in ("02-data/normalized", "03-evidence/normalized"):
        norm_dir = study_dir / sub
        if norm_dir.is_dir():
            candidates.extend(sorted(norm_dir.glob("*.jsonl")))
    parsed = 0
    for path in candidates:
        rows = _read_jsonl(path, skipped=skipped)
        if not rows and not any(s["file"] == path.name for s in skipped):
            continue
        if rows:
            sources.append(path.relative_to(study_dir).as_posix())
        parsed += len(rows)
        for idx, row in enumerate(rows):
            rid = str(row.get("record_id") or row.get("id") or f"row-{idx}").strip()
            if rid and rid not in by_id:
                by_id[rid] = row
    coverage = {
        "files": len(sources), "parsed_records": parsed, "skipped_records": len(skipped),
        "skipped": skipped[:50],
        "status": "complete" if not skipped else "partial",
        "boundary": "skipped records are not part of any rate below; a partial corpus cannot be read as fully covered",
    }
    return by_id, sources, coverage


def _load_dir_records(directory: Path) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    if not directory.is_dir():
        return records
    for path in sorted(directory.iterdir()):
        if path.suffix == ".json":
            obj = _read_json(path)
            if isinstance(obj, dict):
                records.append(obj)
            elif isinstance(obj, list):
                records.extend(x for x in obj if isinstance(x, dict))
        elif path.suffix == ".jsonl":
            records.extend(_read_jsonl(path))
    return records


def _is_primary_or_collected(record: Mapping[str, Any]) -> bool:
    if not isinstance(record, Mapping):
        return False
    if str(record.get("origin") or "").strip().lower() in ("prompt_assumption", "unverified_assumption"):
        return False
    has_qualification = bool(
        str(record.get("evidence_level") or "").strip()
        or str(record.get("source_family") or record.get("source_type") or "").strip()
    )
    has_traceable_content = bool(
        str(record.get("source_ref") or record.get("url") or "").strip()
        or record.get("normalized_text_hash")
        or any(str(record.get(key) or "").strip() for key in (
            "statement", "summary", "quote", "title", "content", "text", "scene_trigger",
        ))
    )
    return has_qualification and has_traceable_content


def _classify_action_type(text: str, explicit: str = "") -> str:
    val = str(explicit or "").strip().lower().replace("-", "_").replace(" ", "_")
    if val in ("go", "no_go", "pivot", "reprioritize", "invalidated_hypothesis"):
        return val
    low = str(text or "").strip().lower()
    if any(k in low for k in ("invalidat", "falsif", "推翻", "证伪")):
        return "invalidated_hypothesis"
    if any(k in low for k in ("pivot", "转向", "切换方向")):
        return "pivot"
    if any(k in low for k in ("repriorit", "重排", "调整优先级")):
        return "reprioritize"
    if any(k in low for k in ("no_go", "no-go", "stop", "drop", "reject", "do not", "放弃", "不做", "终止")):
        return "no_go"
    if any(k in low for k in ("go", "pilot", "launch", "build", "enter", "proceed", "推进", "立项", "试点")):
        return "go"
    return "other"


def _compute_novel_insight_rate(
    study: Mapping[str, Any], reasoning: Mapping[str, Any],
    judgments: List[Dict[str, Any]], evidence_by_id: Mapping[str, Dict[str, Any]],
) -> Dict[str, Any]:
    prompt_texts: List[str] = []
    decision = study.get("decision") if isinstance(study.get("decision"), Mapping) else {}
    if decision.get("question"):
        prompt_texts.append(str(decision["question"]))
    prompt_texts.extend(str(h["statement"]) for h in (study.get("hypotheses") or [])
                        if isinstance(h, Mapping) and h.get("statement"))
    prompt_texts.extend(str(a) for a in (study.get("initial_assumptions") or []) if str(a).strip())

    claims: List[Tuple[str, List[str]]] = []
    for chain in reasoning.get("chains") or []:
        if not isinstance(chain, Mapping):
            continue
        for node in (chain.get("nodes") or {}).values():
            if isinstance(node, Mapping) and str(node.get("status") or "").strip().lower() in VALIDATED_STATES:
                ev_ids = [str(x).strip() for x in (node.get("evidence_ids") or []) if str(x).strip()]
                statement = str(node.get("statement") or "").strip()
                if statement:
                    claims.append((statement, ev_ids))
    if not claims:
        for j in judgments:
            if str(j.get("status") or "").strip().lower() in VALIDATED_STATES:
                ev_ids = [str(x).strip() for k in ("problem_evidence_ids", "solution_evidence_ids", "commercial_evidence_ids", "evidence_ids")
                          for x in (j.get(k) or []) if str(x).strip()]
                statement = str(j.get("solution") or j.get("title") or j.get("task") or "").strip()
                if statement:
                    claims.append((statement, ev_ids))

    novel = backed = restated = 0
    restated_statements: List[str] = []
    for statement, ev_ids in claims:
        has_primary = any(_is_primary_or_collected(evidence_by_id[eid]) for eid in ev_ids if eid in evidence_by_id)
        is_restated = bool(statement) and any(_jaccard(statement, p) >= RESTATED_JACCARD for p in prompt_texts)
        backed += int(has_primary)
        restated += int(is_restated)
        novel += int(has_primary and not is_restated)
        if is_restated:
            restated_statements.append(statement[:120])
    total = len(claims)
    return {
        "rate": round(novel / total, 4) if total else None, "novel_count": novel,
        "validated_claim_count": total, "evidence_backed_count": backed,
        "restated_assumption_count": restated, "restated_statements": restated_statements,
        "status": "measured" if total else "uncollected",
        # ASK-173: this is literal restatement detection only. Semantic novelty
        # (same meaning, different wording) and decision increment are not
        # measured here and stay UNCHECKED rather than being implied.
        "method": NOVELTY_METHOD,
        "semantic_novelty": {"status": "UNCHECKED",
                             "reason": "no semantic dedup engine; literal token/bigram restatement only"},
        "decision_increment": {"status": "UNCHECKED",
                               "reason": "whether a claim changed a product decision is tracked in decision_contribution"},
    }


def _compute_hypothesis_validation(
    study: Mapping[str, Any], reasoning: Mapping[str, Any], judgments: List[Dict[str, Any]],
    decision_records: List[Dict[str, Any]], deltas: List[Dict[str, Any]],
    evidence_by_id: Mapping[str, Dict[str, Any]],
) -> Dict[str, Any]:
    raw_hyps = [dict(h) for h in (study.get("hypotheses") or []) if isinstance(h, Mapping)]
    explicit_states: Dict[str, str] = {}
    for rec in [*decision_records, *deltas]:
        for hid in rec.get("invalidated_hypotheses") or []:
            explicit_states[str(hid).strip()] = "falsified"
        for hid in rec.get("validated_hypotheses") or []:
            explicit_states[str(hid).strip()] = "validated"
        if rec.get("hypothesis_id") and rec.get("hypothesis_status"):
            explicit_states[str(rec["hypothesis_id"]).strip()] = str(rec["hypothesis_status"]).strip().lower()

    chains = [c for c in (reasoning.get("chains") or []) if isinstance(c, Mapping)]
    study_validated = any(
        str(c.get("status") or "").strip().lower() in VALIDATED_STATES
        and any(eid in evidence_by_id for n in (c.get("nodes") or {}).values()
                if isinstance(n, Mapping) for eid in (n.get("evidence_ids") or []))
        for c in chains
    ) or any(
        str(j.get("status") or "").strip().lower() in VALIDATED_STATES
        and any(eid in evidence_by_id for k in ("problem_evidence_ids", "solution_evidence_ids", "commercial_evidence_ids")
                for eid in (j.get(k) or []))
        for j in judgments
    )
    study_falsified = any(str(c.get("status") or "").strip().lower() in FALSIFIED_STATES for c in chains) or any(
        str(j.get("status") or "").strip().lower() in FALSIFIED_STATES for j in judgments
    )

    validated = falsified = unproven = with_falsifier = 0
    items: List[Dict[str, Any]] = []
    for idx, hyp in enumerate(raw_hyps):
        hid = str(hyp.get("id") or f"H{idx + 1}").strip()
        has_falsifier = bool(str(hyp.get("falsified_if") or "").strip())
        with_falsifier += int(has_falsifier)
        raw_status = explicit_states.get(hid) or str(hyp.get("status") or hyp.get("verdict") or "").strip().lower()
        if raw_status in FALSIFIED_STATES:
            state = "falsified"
        elif raw_status in VALIDATED_STATES:
            state = "validated"
        elif has_falsifier and study_falsified:
            state = "falsified"
        elif has_falsifier and study_validated:
            state = "validated"
        else:
            state = "unproven"
        if has_falsifier:
            validated += int(state == "validated")
            falsified += int(state == "falsified")
            unproven += int(state == "unproven")
        lifecycle = state if state != "unproven" else "open"
        if hid in {str(x).strip() for rec in deltas for x in (rec.get("invalidated_hypotheses") or [])}:
            lifecycle = "needs_review"
        items.append({"id": hid, "has_falsified_if": has_falsifier, "state": state, "lifecycle": lifecycle})

    resolved = validated + falsified
    needs_review = [item["id"] for item in items if item["lifecycle"] == "needs_review"]
    return {
        "rate": round(resolved / with_falsifier, 4) if with_falsifier else None,
        "total_hypotheses": len(raw_hyps), "with_falsified_if": with_falsifier,
        "validated": validated, "falsified": falsified, "unproven": unproven,
        "resolved_count": resolved, "items": items, "status": "measured" if with_falsifier else "uncollected",
        # ASK-172: hypotheses a later delta invalidated must be re-reviewed
        # against the new evidence before they can count as resolved again.
        "needs_review": needs_review,
    }


def _compute_counter_evidence(
    reasoning: Mapping[str, Any], judgments: List[Dict[str, Any]],
    decision_records: List[Dict[str, Any]], evidence_by_id: Mapping[str, Dict[str, Any]],
) -> Dict[str, Any]:
    explicit_ids: Set[str] = set()
    for item in [*(reasoning.get("chains") or []), *judgments, *decision_records]:
        if isinstance(item, Mapping):
            explicit_ids.update(str(x).strip() for x in (item.get("counter_evidence_ids") or []) if str(x).strip())

    linked_ids: Set[str] = set()
    all_ids: Set[str] = set()
    for rid, rec in evidence_by_id.items():
        stance = str(rec.get("stance") or "").strip().lower()
        role = str(rec.get("corpus_role") or "").strip().lower()
        level = str(rec.get("evidence_level") or "").strip().upper()
        if rid in explicit_ids or stance in COUNTER_STANCES:
            linked_ids.add(rid)
            all_ids.add(rid)
        elif level == "E4-" or role in COUNTER_ROLES:
            all_ids.add(rid)

    total = len(evidence_by_id)
    return {
        "rate": round(len(linked_ids) / total, 4) if total else None,
        "discovery_coverage_rate": round(len(all_ids) / total, 4) if total else None,
        "total_evidence_count": total, "counter_evidence_count": len(all_ids),
        "linked_counter_evidence_count": len(linked_ids),
        "unlinked_counter_evidence_count": len(all_ids - linked_ids),
        "counter_record_ids": sorted(all_ids), "status": "measured" if total else "uncollected",
    }


def _compute_decision_contribution(
    reasoning: Mapping[str, Any], decision_records: List[Dict[str, Any]],
    followups: List[Dict[str, Any]], deltas: List[Dict[str, Any]],
) -> Dict[str, Any]:
    decisions: List[Dict[str, Any]] = []
    seen: Set[str] = set()

    for rec in [*(reasoning.get("decision_records") or []), *decision_records]:
        if not isinstance(rec, Mapping):
            continue
        did = str(rec.get("record_id") or rec.get("decision_id") or rec.get("id") or f"DR-{len(decisions) + 1}").strip()
        if did in seen:
            continue
        seen.add(did)
        text = str(rec.get("decision") or rec.get("chosen_option") or rec.get("summary") or "").strip()
        decisions.append({"decision_id": did, "source": "decision_record",
                          "action_type": _classify_action_type(text, str(rec.get("action_type") or rec.get("direction") or "")),
                          "decision": text})

    for chain in reasoning.get("chains") or []:
        if not isinstance(chain, Mapping):
            continue
        cid = str(chain.get("id") or "").strip()
        gate = ((chain.get("nodes") or {}).get("business") or {}).get("gate") or {}
        gate_decision = str(gate.get("decision") or "").strip() if isinstance(gate, Mapping) else ""
        if str(chain.get("status") or "").strip().lower() == "decided" or gate_decision:
            did = f"chain:{cid or len(decisions) + 1}"
            if did not in seen:
                seen.add(did)
                text = gate_decision or str(chain.get("title") or "")
                decisions.append({"decision_id": did, "chain_id": cid, "source": "product_reasoning",
                                  "action_type": _classify_action_type(text), "decision": text})

    for idx, delta in enumerate(deltas):
        if delta.get("decision_update") or delta.get("invalidated_hypotheses"):
            did = str(delta.get("delta_id") or f"delta:{idx + 1}")
            if did not in seen:
                seen.add(did)
                text = str(delta.get("decision_update") or "invalidated hypothesis").strip()
                atype = "invalidated_hypothesis" if delta.get("invalidated_hypotheses") else _classify_action_type(text)
                decisions.append({"decision_id": did, "source": "delta", "action_type": atype, "decision": text})

    by_id: Dict[str, List[Dict[str, Any]]] = {}
    for row in followups:
        key = str(row.get("decision_id") or row.get("record_id") or row.get("chain_id") or "").strip()
        if key:
            by_id.setdefault(key, []).append(row)

    adopted = 0
    for item in decisions:
        matched = by_id.get(item["decision_id"], []) or by_id.get(item.get("chain_id", ""), [])
        if matched:
            latest = matched[-1]
            choice = str(latest.get("choice_state") or "unknown").strip().lower()
            item["followup_status"] = {
                "choice_state": choice,
                "delivery_state": str(latest.get("delivery_state") or "unknown").strip().lower(),
                "outcome_state": str(latest.get("outcome_state") or "unknown").strip().lower(),
                "entries": len(matched),
            }
            adopted += int(choice == "accepted")
        else:
            item["followup_status"] = {"choice_state": "unrecorded", "delivery_state": "unknown", "outcome_state": "unknown", "entries": 0}

    change_tracking = {"conclusion_changed": 0, "hypothesis_invalidated": 0, "new_information": 0}
    for delta in deltas:
        if delta.get("decision_update"):
            change_tracking["conclusion_changed"] += 1
        elif delta.get("invalidated_hypotheses"):
            change_tracking["hypothesis_invalidated"] += 1
        else:
            change_tracking["new_information"] += 1
    return {
        "has_actionable_decision": bool(decisions), "decision_count": len(decisions),
        "action_types": sorted({d["action_type"] for d in decisions}),
        "followup_count": len(followups), "adopted_count": adopted,
        "adoption_rate": round(adopted / len(decisions), 4) if decisions and followups else None,
        "delta_count": len(deltas), "decisions": decisions,
        # ASK-175: finding new information and changing a conclusion are
        # different events; neither implies the other.
        "change_tracking": change_tracking,
    }


def _compute_human_minutes_per_decision(study_dir: Path, followups: List[Dict[str, Any]], decision_count: int) -> Dict[str, Any]:
    entries: List[float] = []
    sources: List[str] = []
    for rel in ("02-data/verify-log.jsonl", "04-findings/effort-log.jsonl"):
        mins = [float(r["minutes"]) for r in _read_jsonl(study_dir / rel)
                if isinstance(r.get("minutes"), (int, float)) and not isinstance(r.get("minutes"), bool) and r["minutes"] > 0]
        if mins:
            entries.extend(mins)
            sources.append(rel)
    for row in followups:
        val = row.get("human_minutes")
        if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
            entries.append(float(val))
            if "04-findings/decision-followups.jsonl" not in sources:
                sources.append("04-findings/decision-followups.jsonl")
    if not entries:
        return {"status": "uncollected", "value": None, "total_minutes": None, "decision_count": decision_count,
                "entries": 0, "sources": [], "reason": "no_effort_log_recorded"}
    total = round(sum(entries), 2)
    if decision_count <= 0:
        return {"status": "uncollected", "value": None, "total_minutes": total, "decision_count": 0,
                "entries": len(entries), "sources": sources, "reason": "no_actionable_decisions"}
    return {"status": "measured", "value": round(total / decision_count, 2), "total_minutes": total,
            "decision_count": decision_count, "entries": len(entries), "sources": sources}


def evaluate_study_execution(study_dir: str | Path) -> Dict[str, Any]:
    """Evaluate actual research execution capability on an Askovo study directory."""
    root = Path(study_dir).resolve()
    study = _read_json(root / "study.json")
    if not isinstance(study, dict):
        view = project_askovo_business_view({
            "task_id": root.name, "status": "unable_to_complete",
            "blockers": ["缺少有效的研究合同（study.json），无法评估研究执行能力"],
            "next_step": f"初始化研究目录：askovo init {root}",
            "outcome_summary": f"目录 {root.name} 缺少 study.json，无法完成研究执行验证。",
        }, risk_tier=classify_askovo_risk("research_brief"))
        return {"schema": SCHEMA, "study_id": root.name, "evaluated_at": _now_iso(), "verdict": aggregate_verdict(errors=1),
                "checks": [{"check_id": "study_contract", "verdict": "FAIL", "detail": "missing study.json"}],
                "metrics": {}, "business_view": view}

    study_id = str(study.get("study_id") or root.name)
    reasoning = _read_json(root / "04-findings" / "product-reasoning.json")
    reasoning_dict = reasoning if isinstance(reasoning, dict) else {}
    judgments_raw = _read_json(root / "04-findings" / "demand-judgments.json")
    judgments = [j for j in judgments_raw if isinstance(j, dict)] if isinstance(judgments_raw, list) else []
    dynamic_market = _read_json(root / "04-findings" / "dynamic-market.json")
    decision_records = _load_dir_records(root / "04-findings" / "decision-records")
    deltas = _load_dir_records(root / "04-findings" / "deltas")
    followups = _read_jsonl(root / "04-findings" / "decision-followups.jsonl")
    evidence_by_id, evidence_sources, evidence_coverage = _load_evidence(root)

    novel = _compute_novel_insight_rate(study, reasoning_dict, judgments, evidence_by_id)
    hyp = _compute_hypothesis_validation(study, reasoning_dict, judgments, decision_records, deltas, evidence_by_id)
    counter = _compute_counter_evidence(reasoning_dict, judgments, decision_records, evidence_by_id)
    decisions = _compute_decision_contribution(reasoning_dict, decision_records, followups, deltas)
    effort = _compute_human_minutes_per_decision(root, followups, decisions["decision_count"])
    route = _read_json(root / "route.json")
    route_methods = [str(m.get("id") if isinstance(m, Mapping) else m) for m in ((route or {}).get("selected_methods") or [])] if isinstance(route, dict) else []
    study_methods = [str(m) for m in (study.get("selected_methods") or []) if str(m).strip()]
    method_selection = {
        "selected": sorted(set(route_methods) or set(study_methods)),
        "status": "selected" if (route_methods or study_methods) else "not_recorded",
        "boundary": "the route records which methods were chosen for this question; it does not prove the choice was right",
    }
    is_synthetic = "synthetic" in study_id.lower() or any(
        "synthetic" in str((c.get("human_review") or {}).get("status") or "").lower()
        for c in (reasoning_dict.get("chains") or []) if isinstance(c, Mapping)
    )

    checks: List[Dict[str, Any]] = []
    unchecked = warnings = 0
    if not evidence_by_id:
        unchecked += 1
        note = "dynamic-market fixture without evidence corpus" if isinstance(dynamic_market, dict) else "no evidence corpus found"
        checks.append({"check_id": "evidence_corpus", "verdict": "UNCHECKED", "detail": note})
    else:
        checks.append({"check_id": "evidence_corpus", "verdict": "PASS", "detail": f"{len(evidence_by_id)} records loaded"})
    if method_selection["status"] != "selected":
        warnings += 1
        checks.append({"check_id": "method_selection", "verdict": "PASS_WITH_GAP",
                       "detail": "no route.json selected_methods recorded; cannot confirm methods were chosen for this question"})
    else:
        checks.append({"check_id": "method_selection", "verdict": "PASS",
                       "detail": "%d method(s) selected for this question: %s" % (len(method_selection["selected"]), ", ".join(method_selection["selected"]))})
    if evidence_by_id or evidence_coverage["skipped_records"]:
        if evidence_coverage["status"] == "partial":
            warnings += 1
            checks.append({"check_id": "evidence_record_coverage", "verdict": "PASS_WITH_GAP",
                           "detail": f"{evidence_coverage['skipped_records']} record(s) skipped as unreadable or invalid; "
                                     "metrics exclude them"})
        else:
            checks.append({"check_id": "evidence_record_coverage", "verdict": "PASS",
                           "detail": f"{evidence_coverage['parsed_records']} records parsed, none skipped"})

    if novel["status"] == "uncollected":
        unchecked += 1
        checks.append({"check_id": "novel_insight_rate", "verdict": "UNCHECKED", "detail": "no validated claims to score"})
    elif (novel["rate"] or 0.0) < 0.5:
        warnings += 1
        checks.append({"check_id": "novel_insight_rate", "verdict": "PASS_WITH_GAP", "detail": f"novel rate {novel['rate']:.1%} below 50%"})
    else:
        checks.append({"check_id": "novel_insight_rate", "verdict": "PASS", "detail": f"novel rate {novel['rate']:.1%}"})

    if hyp["with_falsified_if"] == 0:
        unchecked += 1
        checks.append({"check_id": "hypothesis_validation", "verdict": "UNCHECKED", "detail": "no falsifiable hypotheses declared"})
    elif hyp["unproven"] > 0:
        warnings += 1
        checks.append({"check_id": "hypothesis_validation", "verdict": "PASS_WITH_GAP", "detail": f"{hyp['unproven']} hypotheses remain unproven"})
    else:
        checks.append({"check_id": "hypothesis_validation", "verdict": "PASS", "detail": f"{hyp['resolved_count']}/{hyp['with_falsified_if']} resolved"})

    if counter["total_evidence_count"] > 0:
        if counter["linked_counter_evidence_count"] == 0:
            warnings += 1
            checks.append({"check_id": "counter_evidence_discovery", "verdict": "PASS_WITH_GAP", "detail": "no explicitly linked counter-evidence"})
        else:
            checks.append({"check_id": "counter_evidence_discovery", "verdict": "PASS", "detail": f"{counter['linked_counter_evidence_count']} linked counter records"})

    if not decisions["has_actionable_decision"]:
        warnings += 1
        checks.append({"check_id": "decision_contribution", "verdict": "PASS_WITH_GAP", "detail": "no actionable decision recorded yet"})
    else:
        checks.append({"check_id": "decision_contribution", "verdict": "PASS", "detail": f"{decisions['decision_count']} actionable decision(s)"})

    if effort["status"] == "uncollected":
        warnings += 1
        checks.append({"check_id": "human_effort_logging", "verdict": "PASS_WITH_GAP", "detail": f"human effort {effort['reason']}"})
    else:
        checks.append({"check_id": "human_effort_logging", "verdict": "PASS", "detail": f"{effort['value']} min/decision"})

    if is_synthetic:
        warnings += 1
        checks.append({"check_id": "synthetic_fixture", "verdict": "PASS_WITH_GAP", "detail": "synthetic study fixture; not real production evidence"})

    verdict = aggregate_verdict(errors=0, unchecked=unchecked, warnings=warnings, canonical=True)
    status_map = {"PASS": "completed", "PASS_WITH_GAP": "partial_result", "UNPROVEN": "needs_input", "FAIL": "failed"}
    deliverables = [
        f"证据支撑的新增洞察率：{novel['rate']:.0%}" if novel["rate"] is not None else "新增洞察率：尚待核实",
        f"关键假设验证率：{hyp['rate']:.0%}（证实 {hyp['validated']} / 证伪 {hyp['falsified']} / 待证 {hyp['unproven']}）" if hyp["rate"] is not None else "关键假设验证率：尚待核实",
        f"反证发现与挂载：{counter['linked_counter_evidence_count']}/{counter['total_evidence_count']} 条",
        f"可行动决策：{decisions['decision_count']} 项（类型：{', '.join(decisions['action_types']) or '无'}）",
    ]
    next_step = (
        "补充研究证据后再复核研究执行能力" if unchecked
        else ("记录人工复核耗时与决策跟进状态以补齐效率读数" if effort["status"] == "uncollected" else "持续跟踪产品情报变化并更新决策跟进")
    )
    view = project_askovo_business_view({
        "task_id": study_id, "status": status_map.get(verdict, "partial_result"),
        "deliverables": deliverables, "blockers": [c["detail"] for c in checks if c["verdict"] in ("FAIL", "UNCHECKED")],
        "next_step": next_step, "human_effort_minutes": effort["total_minutes"] or 0.0,
        "outcome_summary": f"研究「{study_id}」执行验证结论：{verdict}，产出 {decisions['decision_count']} 项可行动决策。",
    }, risk_tier=classify_askovo_risk("research_brief"))

    return {
        "schema": SCHEMA, "study_id": study_id, "evaluated_at": _now_iso(), "verdict": verdict,
        "is_synthetic_fixture": is_synthetic, "evidence_sources": evidence_sources,
        "evidence_record_coverage": evidence_coverage, "method_selection": method_selection,
        "metrics": {
            "novel_insight_rate": novel, "key_hypothesis_validation_rate": hyp,
            "counter_evidence_discovery_rate": counter, "decision_contribution": decisions,
            "human_minutes_per_decision": effort,
        },
        "checks": checks, "business_view": view,
        "boundary": "仅量化本地研究工件的执行指标与缺口，不替代人工语义审核，也不作为商业成功证明。",
    }
