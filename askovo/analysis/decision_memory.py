"""Decision memory: answer "why was this product decision made, and what changed since" (ASK-171).

Read-only projection over the artifacts a study already keeps: product-reasoning
chains with a decided business gate, decision records, follow-ups, deltas and
the evidence corpus. It never infers a rationale that was not recorded: a
missing rationale stays ``not_recorded``, evidence ids that no longer resolve
are listed as missing, and later changes are reported separately from the
original reasoning.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

SCHEMA = "askovo.decision-memory/1"
VALIDATED_STATES = {"validated", "decided", "accepted", "supported"}


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def _read_dir(directory: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not directory.is_dir():
        return rows
    for path in sorted(directory.glob("*.json")):
        obj = _read_json(path)
        if isinstance(obj, dict):
            obj.setdefault("_file", path.name)
            rows.append(obj)
    return rows


def _evidence_index(study_dir: Path) -> Dict[str, Dict[str, Any]]:
    index: Dict[str, Dict[str, Any]] = {}
    candidates = [study_dir / "02-data" / "evidence.jsonl", study_dir / "03-evidence" / "evidence.jsonl"]
    for sub in ("02-data/normalized", "03-evidence/normalized"):
        if (study_dir / sub).is_dir():
            candidates.extend(sorted((study_dir / sub).glob("*.jsonl")))
    for path in candidates:
        for idx, row in enumerate(_read_jsonl(path)):
            rid = str(row.get("record_id") or row.get("id") or "").strip()
            if rid and rid not in index:
                index[rid] = row
    return index


def _describe_evidence(ids: List[str], index: Mapping[str, Dict[str, Any]]) -> Dict[str, Any]:
    found = []
    missing = []
    for eid in ids:
        row = index.get(eid)
        if row is None:
            missing.append(eid)
            continue
        found.append({
            "record_id": eid,
            "evidence_level": str(row.get("evidence_level") or ""),
            "source_family": str(row.get("source_family") or row.get("source_type") or ""),
            "stance": str(row.get("stance") or ""),
            "summary": str(row.get("statement") or row.get("summary") or row.get("quote") or row.get("title") or "")[:160],
        })
    return {"records": found, "missing_ids": missing}


def _chain_decisions(reasoning: Mapping[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for chain in reasoning.get("chains") or []:
        if not isinstance(chain, Mapping):
            continue
        cid = str(chain.get("id") or "").strip()
        nodes = chain.get("nodes") or {}
        business = nodes.get("business") if isinstance(nodes, Mapping) else None
        gate = (business or {}).get("gate") if isinstance(business, Mapping) else None
        gate = gate if isinstance(gate, Mapping) else {}
        if str(chain.get("status") or "").strip().lower() != "decided" and not gate.get("decision"):
            continue
        evidence_ids: List[str] = []
        for node in (nodes.values() if isinstance(nodes, Mapping) else []):
            if isinstance(node, Mapping):
                evidence_ids.extend(str(x) for x in (node.get("evidence_ids") or []) if str(x).strip())
        out.append({
            "decision_id": f"chain:{cid}",
            "source": "product_reasoning",
            "chain_id": cid,
            "decision": str(gate.get("decision") or chain.get("title") or "").strip(),
            "rationale": str(gate.get("rationale") or gate.get("reason") or "").strip(),
            "evidence_ids": list(dict.fromkeys(evidence_ids)),
            "hypothesis_ids": [str(h) for h in (chain.get("hypothesis_ids") or chain.get("hypotheses") or []) if str(h).strip()],
            "recorded_at": str(chain.get("decided_at") or chain.get("updated_at") or gate.get("decided_at") or "").strip(),
            "decided_by": str(gate.get("decided_by") or gate.get("actor") or "").strip(),
        })
    return out


def _record_decisions(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen = set()
    for rec in records:
        did = str(rec.get("record_id") or rec.get("decision_id") or rec.get("id") or "").strip()
        if not did or did in seen:
            continue
        seen.add(did)
        out.append({
            "decision_id": did,
            "source": "decision_record",
            "chain_id": str(rec.get("chain_id") or "").strip(),
            "decision": str(rec.get("decision") or rec.get("chosen_option") or rec.get("summary") or "").strip(),
            "rationale": str(rec.get("rationale") or rec.get("reason") or rec.get("why") or "").strip(),
            "evidence_ids": [str(x) for x in (rec.get("evidence_ids") or []) if str(x).strip()],
            "hypothesis_ids": [str(x) for x in (rec.get("hypothesis_ids") or rec.get("hypotheses") or []) if str(x).strip()],
            "recorded_at": str(rec.get("decided_at") or rec.get("recorded_at") or rec.get("at") or "").strip(),
            "decided_by": str(rec.get("decided_by") or rec.get("actor") or "").strip(),
        })
    return out


def decision_memory(study_dir: str | Path, decision_id: str = "") -> Dict[str, Any]:
    """Project why each recorded decision was made and what changed after it."""
    root = Path(study_dir).resolve()
    study = _read_json(root / "study.json")
    study = study if isinstance(study, dict) else {}
    reasoning = _read_json(root / "04-findings" / "product-reasoning.json")
    reasoning = reasoning if isinstance(reasoning, dict) else {}
    records = _record_decisions(_read_dir(root / "04-findings" / "decision-records"))
    decisions = _chain_decisions(reasoning)
    for rec in [*(reasoning.get("decision_records") or []), *records]:
        if isinstance(rec, Mapping):
            decisions.extend(_record_decisions([dict(rec)]))
    # de-duplicate by id, records win over chains (they carry the rationale)
    by_id: Dict[str, Dict[str, Any]] = {}
    for item in decisions:
        if item["decision_id"] not in by_id or item["source"] == "decision_record":
            by_id[item["decision_id"]] = item

    followups = _read_jsonl(root / "04-findings" / "decision-followups.jsonl")
    deltas = _read_dir(root / "04-findings" / "deltas")
    evidence = _evidence_index(root)
    hypotheses = {str(h.get("id")): h for h in (study.get("hypotheses") or []) if isinstance(h, Mapping) and h.get("id")}

    items: List[Dict[str, Any]] = []
    for did in sorted(by_id):
        item = by_id[did]
        keys = {did, item.get("chain_id", "")} - {""}
        related_followups = [f for f in followups if str(f.get("decision_id") or f.get("record_id") or f.get("chain_id") or "") in keys]
        changes: List[Dict[str, Any]] = []
        for delta in deltas:
            targets = {str(delta.get("decision_id") or ""), str(delta.get("chain_id") or "")} - {""}
            if not (targets & keys) and did.startswith("chain:") is False:
                continue
            if delta.get("decision_update"):
                changes.append({"delta_id": delta.get("delta_id") or delta.get("_file"), "kind": "conclusion_changed",
                                "summary": str(delta.get("decision_update"))[:200]})
            elif delta.get("invalidated_hypotheses"):
                changes.append({"delta_id": delta.get("delta_id") or delta.get("_file"), "kind": "hypothesis_invalidated",
                                "hypothesis_ids": [str(x) for x in delta.get("invalidated_hypotheses") or []]})
            else:
                changes.append({"delta_id": delta.get("delta_id") or delta.get("_file"), "kind": "new_information",
                                "summary": str(delta.get("summary") or delta.get("note") or "")[:200]})
        superseded = any(c["kind"] == "conclusion_changed" for c in changes)
        latest = related_followups[-1] if related_followups else {}
        ev = _describe_evidence(item["evidence_ids"], evidence)
        status = "superseded" if superseded else "standing"
        rationale_status = "recorded" if item["rationale"] else "not_recorded"
        why_parts = []
        if item["rationale"]:
            why_parts.append("当时记录的理由：%s" % item["rationale"])
        else:
            why_parts.append("当时没有记录决策理由；只能还原决策本身与其引用的证据。")
        if ev["records"]:
            why_parts.append("引用证据 %d 条（%s）" % (len(ev["records"]), "；".join(r["summary"] for r in ev["records"][:3])))
        if ev["missing_ids"]:
            why_parts.append("其中 %d 条证据已无法解析：%s" % (len(ev["missing_ids"]), ", ".join(ev["missing_ids"])))
        if item["hypothesis_ids"]:
            why_parts.append("依据的假设：%s" % ", ".join(item["hypothesis_ids"]))
        if changes:
            why_parts.append("之后的 %d 次变化：%s" % (len(changes), "；".join(c["kind"] for c in changes)))
        items.append({
            "decision_id": did,
            "source": item["source"],
            "chain_id": item.get("chain_id", ""),
            "decision": item["decision"],
            "decided_by": item["decided_by"],
            "recorded_at": item["recorded_at"],
            "why": {
                "rationale": item["rationale"] or None,
                "rationale_status": rationale_status,
                "evidence_at_decision": ev,
                "hypotheses_at_decision": [
                    {"id": hid, "statement": str(hypotheses.get(hid, {}).get("statement") or "")} for hid in item["hypothesis_ids"]
                ],
            },
            "followup": {
                "choice_state": str(latest.get("choice_state") or "unrecorded"),
                "delivery_state": str(latest.get("delivery_state") or "unknown"),
                "outcome_state": str(latest.get("outcome_state") or "unknown"),
            } if latest else {"choice_state": "unrecorded", "delivery_state": "unknown", "outcome_state": "unknown"},
            "later_changes": changes,
            "status": status,
            "answer": " ".join(why_parts),
        })

    selected = [i for i in items if not decision_id or i["decision_id"] == decision_id]
    return {
        "schema": SCHEMA,
        "study_id": str(study.get("study_id") or root.name),
        "decision_id": decision_id,
        "decisions": selected,
        "decision_count": len(items),
        "status": "found" if selected else ("not_found" if decision_id else "no_decisions_recorded"),
        "boundary": (
            "决策记忆只还原当时记录的理由、引用证据和之后的变化；理由未记录时保持 not_recorded，"
            "不从结果反推原因，也不把后续变化当作当时的判断。"
        ),
    }


__all__ = ["SCHEMA", "decision_memory"]
