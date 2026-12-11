"""Askovo package module: ``askovo.evidence.store``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import json

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import study_context  # noqa: E402

from askovo.chain.schema import REASONING_NODES
from askovo.evidence.qualification import evidence_qualification


EVIDENCE_ORDER = {"E0": 0, "E1": 1, "E2": 2, "E3": 3, "E4-": 4, "E4+": 5, "E5": 6}


IMPORT_LEVEL_ORDER = EVIDENCE_ORDER


EVIDENCE_LEVELS = frozenset(EVIDENCE_ORDER)


COMMERCIAL_EVIDENCE_LEVELS = frozenset({"E4+", "E5"})


def is_qualified_evidence(record: dict[str, Any]) -> bool:
    """The single evidence-validity rule shared by audit (`check`) and delivery.

    A record counts as decision evidence only when it is registered in
    02-data/evidence.jsonl with a valid evidence_level. Collection rows that
    live only in normalized.jsonl are inventory, not basis: collecting is not
    having evidence (review 2026-11-04, A-1).
    """
    record_id = str(record.get("record_id") or "")
    return bool(record_id) and str(record.get("evidence_level") or "") in EVIDENCE_LEVELS


def _read_jsonl_rows(path: Path) -> list[dict[str, Any]]:
    context = study_context.current_study_context()
    if context is not None and context.owns(path):
        if not path.is_file():
            return []
        return context.read_jsonl(path)
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            rows.append(record)
    return rows


def evidence_store_integrity(study_dir: Path) -> dict[str, Any]:
    """Check that evidence.jsonl can be read without losing records.

    A malformed line is not "one bad row": it means the store may be missing a
    record the conclusion depends on. The answer path must refuse a trusted
    conclusion instead of silently skipping it (review 2026-11-18, A-09).
    """
    path = Path(study_dir) / "02-data" / "evidence.jsonl"
    problems: list[dict[str, Any]] = []
    if not path.is_file():
        return {"valid": True, "problems": problems, "path": str(path)}
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            problems.append({"line": lineno, "code": "invalid_json",
                             "detail": str(exc)[:200]})
            continue
        if not isinstance(item, dict):
            problems.append({"line": lineno, "code": "not_an_object",
                             "detail": type(item).__name__})
    return {"valid": not problems, "problems": problems, "path": str(path)}


def load_evidence_store(study_dir: Path) -> dict[str, Any]:
    """One evidence-store definition for audit and delivery (A-1 convergence).

    qualified records come from evidence.jsonl and must pass
    is_qualified_evidence; collected records come from normalized.jsonl and
    are everything not already qualified. Delivery may draw decision basis
    from qualified records only; collected rows must never be rendered as
    basis, so the two commands can no longer disagree on validity.
    """
    study_dir = Path(study_dir)
    qualified: list[dict[str, Any]] = []
    qualified_ids: set[str] = set()
    for record in _read_jsonl_rows(study_dir / "02-data" / "evidence.jsonl"):
        if record.get("retracted"):
            continue
        record_id = str(record.get("record_id") or "")
        if is_qualified_evidence(record) and record_id not in qualified_ids:
            qualified_ids.add(record_id)
            qualified.append(record)
    collected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record in _read_jsonl_rows(study_dir / "02-data" / "normalized.jsonl"):
        key = str(record.get("record_id") or record.get("normalized_text_hash") or "")
        if not key or key in seen or str(record.get("record_id") or "") in qualified_ids:
            continue
        seen.add(key)
        collected.append(record)
    return {
        "count": len(qualified),
        "records": qualified,
        "collected_count": len(collected),
        "collected_records": collected,
    }


def _evidence_summary(study_dir: Path) -> dict[str, Any]:
    # A-1: audit 与 deliver 共用 load_evidence_store 这一条读取路径（唯一有效性规则）
    store = load_evidence_store(study_dir)
    records = store["records"]
    by_form: dict[str, int] = {}
    by_claim: dict[str, int] = {}
    for record in records:
        form = _evidence_form(record)
        claim = _evidence_claim(record)
        by_form[form] = by_form.get(form, 0) + 1
        by_claim[claim] = by_claim.get(claim, 0) + 1
    return {
        "count": len(records),
        "by_form": by_form,
        "by_claim": by_claim,
        "records": records,
        # A-1: 采集库存单独披露（采集 ≠ 证据，不计入依据）
        "collected_count": store.get("collected_count", 0),
        "collected_records": store.get("collected_records", []),
        # A-01 正交资格投影：三属性 + needs_requalification 标记（不改写原值）
        "qualification": evidence_qualification(records),
    }


def _delivery_records(reasoning: dict[str, Any] | None, evidence: dict[str, Any]) -> list[dict[str, Any]]:
    """Keep all chain-cited positive/negative records, then add context up to 20."""
    records = evidence.get("records", [])
    by_id = {str(record.get("record_id")): record for record in records}
    ordered_ids: list[str] = []
    chains = reasoning.get("chains", []) if isinstance(reasoning, dict) else []
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        nodes = chain.get("nodes", {})
        for node_name in REASONING_NODES:
            node = nodes.get(node_name, {}) if isinstance(nodes, dict) else {}
            if isinstance(node, dict):
                ordered_ids.extend(str(value) for value in node.get("evidence_ids", []))
        ordered_ids.extend(str(value) for value in chain.get("counter_evidence_ids", []))
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record_id in ordered_ids:
        if record_id in by_id and record_id not in seen:
            selected.append(by_id[record_id])
            seen.add(record_id)
    for record in records:
        record_id = str(record.get("record_id"))
        if len(selected) >= 20:
            break
        if record_id not in seen:
            selected.append(record)
            seen.add(record_id)
    return selected


def chain_cited_evidence_ids(reasoning: dict[str, Any] | None) -> list[str]:
    """Every evidence id the chains cite, in citation order (nodes + counter)."""
    ordered_ids: list[str] = []
    chains = reasoning.get("chains", []) if isinstance(reasoning, dict) else []
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        nodes = chain.get("nodes", {})
        for node_name in REASONING_NODES:
            node = nodes.get(node_name, {}) if isinstance(nodes, dict) else {}
            if isinstance(node, dict):
                ordered_ids.extend(str(value) for value in node.get("evidence_ids", []) if str(value))
        ordered_ids.extend(
            str(value) for value in chain.get("counter_evidence_ids", []) if str(value)
        )
    return ordered_ids


def _unresolved_chain_references(
    reasoning: dict[str, Any] | None, evidence: dict[str, Any]
) -> list[str]:
    """Chain-cited ids that resolve to no qualified evidence record.

    The audit reports exactly these as `references unknown evidence`; the
    delivery must surface the same set instead of rendering those records as
    basis, so the two commands cannot disagree on evidence validity (A-1).
    """
    qualified_ids = {str(record.get("record_id")) for record in evidence.get("records", [])}
    return [value for value in dict.fromkeys(chain_cited_evidence_ids(reasoning)) if value not in qualified_ids]


def _evidence_text(record: dict[str, Any]) -> str:
    """Canonical evidence stores `text_excerpt`; imported/legacy rows may store text/body/content.

    `title` is deliberately not a fallback here: a title-only issue is not
    reproducible evidence text, even though normalization may preserve the title
    for display.
    """
    return str(
        record.get("text")
        or record.get("text_excerpt")
        or record.get("body")
        or record.get("selftext")
        or record.get("content")
        or record.get("quote")
        or record.get("message")
        or record.get("comment")
        or record.get("evidence_basis")
        or ""
    ).strip()


def _evidence_form(record: dict[str, Any]) -> str:
    """Fall back to corpus_role: canonical records do not carry evidence_form."""
    return str(record.get("evidence_form") or record.get("corpus_role") or "unknown").strip() or "unknown"


_CLAIM_BY_LEVEL = {
    "E0": "context", "E1": "need", "E2": "need", "E3": "acceptance",
    "E4+": "commercial", "E5": "commercial", "E4-": "counter",
}


BUSINESS_CLAIM_WORDS = {
    "need": "需求线索",
    "acceptance": "方案接受",
    "commercial": "付费/使用",
    "counter": "反面信号",
    "context": "背景",
}


BUSINESS_FORM_WORDS = {
    "open_scene": "场景自述",
    "direct_solution": "直接使用",
    "substitute_rejector": "替代或拒绝",
    "post_purchase_support": "已购维护",
    "control": "对照",
    "interview": "访谈",
    "prototype_test": "原型试用",
    "behavior_log": "行为记录",
    "control_survey": "对照问卷",
}


def _business_claim(value: Any) -> str:
    return BUSINESS_CLAIM_WORDS.get(str(value or ""), str(value or "未标注"))


def _business_form(value: Any) -> str:
    return BUSINESS_FORM_WORDS.get(str(value or ""), str(value or "未记录"))


def _evidence_claim(record: dict[str, Any]) -> str:
    """Use an explicit claim_type, else derive a coarse one from the evidence level."""
    explicit = str(record.get("claim_type") or "").strip()
    if explicit:
        return explicit
    level = str(record.get("evidence_level") or "").strip().upper()
    return _CLAIM_BY_LEVEL.get(level, "未标注")
