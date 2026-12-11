"""Askovo package module: ``askovo.evidence.qualification``."""
from __future__ import annotations

from typing import Any


MEASUREMENT_INTEGRITY_VALUES = ("confirmed_source", "self_reported", "unverified", "conflicted")


BEHAVIOR_KIND_VALUES = (
    "statement",
    "problem_behavior",
    "solution_acceptance",
    "commercial_intent",
    "commercial_transaction",
    "attention_metric",
)


CLAIM_ELIGIBILITY_VALUES = ("problem", "solution", "commercial", "descriptive_only", "none")


_COMMERCE_TRANSACTION_CONFIRMING = {"verified_purchase", "transaction_linked"}


_COMMERCE_TRANSACTION_WEAKENING = {"vine_free_product", "incentivized_disclosed", "unknown"}


_KICKSTARTER_TRANSACTION_CONFIRMING = {"charged", "fulfilled", "refunded", "dropped"}


_KICKSTARTER_INTENT_STATUSES = {"pledged", "pledge_adjusted"}


_ATTENTION_CONTENT_TYPES = {"tracker_snapshot", "funding_snapshot", "rating_only"}


def _first_field(record: dict[str, Any], *names: str) -> str:
    """Return the first non-empty normalized value among the given field names."""
    for name in names:
        value = str(record.get(name) or "").strip().lower()
        if value:
            return value
    return ""


def _explicit_measurement_integrity(record: dict[str, Any]) -> str:
    explicit = str(record.get("measurement_integrity") or "").strip().lower()
    return explicit if explicit in MEASUREMENT_INTEGRITY_VALUES else ""


def _derive_measurement_integrity(record: dict[str, Any]) -> str:
    """数值/记录真实性：显式人工标注优先，否则按来源特征确定性派生。"""
    explicit = _explicit_measurement_integrity(record)
    if explicit:
        return explicit
    form = _first_field(record, "evidence_form")
    if "self_report" in form:
        return "self_reported"
    commerce_status = _first_field(record, "commerce_transaction_status")
    if commerce_status:
        if commerce_status in _COMMERCE_TRANSACTION_CONFIRMING:
            return "confirmed_source"
        if commerce_status == "unverified":
            return "unverified"
        if commerce_status in _COMMERCE_TRANSACTION_WEAKENING:
            return "self_reported"
    kickstarter_status = _first_field(record, "commercial_status")
    if kickstarter_status:
        if kickstarter_status in _KICKSTARTER_TRANSACTION_CONFIRMING or kickstarter_status == "public_aggregate":
            return "confirmed_source"
        if kickstarter_status in _KICKSTARTER_INTENT_STATUSES:
            return "self_reported"
    # 采集管线带回可回查定位（来源 URL + 采集运行号）→ 来源可核实
    if str(record.get("source_url") or "").strip() and str(record.get("collection_run_id") or "").strip():
        return "confirmed_source"
    return "unverified"


def _derive_behavior_kind(record: dict[str, Any]) -> str:
    """行为类型：从内容特征派生（显式标注优先），不从 evidence_level 派生。"""
    explicit = str(record.get("behavior_kind") or "").strip().lower()
    if explicit in BEHAVIOR_KIND_VALUES:
        return explicit
    claim_type = _first_field(record, "claim_type")
    form = _first_field(record, "evidence_form")
    if claim_type == "attention_metric" or form == "attention_metric":
        return "attention_metric"
    content_type = _first_field(
        record,
        "content_type",
        "source_content_type",
        "commerce_content_type",
        "kickstarter_content_type",
    )
    if content_type in _ATTENTION_CONTENT_TYPES:
        return "attention_metric"
    if claim_type == "commercial_transaction" or form in {"transaction", "purchase"}:
        return "commercial_transaction"
    if commerce_status := _first_field(record, "commerce_transaction_status"):
        if commerce_status in _COMMERCE_TRANSACTION_CONFIRMING:
            return "commercial_transaction"
    if content_type in {"pledge_record", "refund_record", "fulfillment_record"}:
        return "commercial_transaction"
    if claim_type == "commercial_intent" or form == "commercial_intent":
        return "commercial_intent"
    if _first_field(record, "commercial_status") in _KICKSTARTER_INTENT_STATUSES:
        return "commercial_intent"
    if claim_type in {"acceptance", "solution"} or form in {"acceptance", "solution"}:
        return "solution_acceptance"
    if claim_type in {"problem", "need"} or form in {"problem_behavior", "problem"}:
        return "problem_behavior"
    if str(record.get("corpus_role") or "").strip().lower() in {"substitute_rejector"}:
        return "problem_behavior"
    if str(record.get("corpus_role") or "").strip().lower() in {"direct_solution", "post_purchase_support"}:
        return "solution_acceptance"
    return "statement"


def _derive_claim_eligibility(measurement_integrity: str, behavior_kind: str) -> tuple[str, bool]:
    """结论资格（派生）：返回 (claim_eligibility, review_required)。

    高风险关联（商业交易但来源不可核实）不授予 commercial，必须人工审核。
    """
    if measurement_integrity == "conflicted":
        return "none", True
    if behavior_kind == "attention_metric":
        # 注意力指标只能作描述性观测，任何来源真实都不改变这一点
        return ("descriptive_only" if measurement_integrity == "confirmed_source" else "none"), False
    if behavior_kind == "commercial_transaction":
        if measurement_integrity == "confirmed_source":
            return "commercial", False
        # 「已付款」陈述但来源 unverified/self_reported：不得作为商业证据
        return "none", True
    if behavior_kind == "commercial_intent":
        # 意向/锚点/聚合只支撑描述，不授予商业结论资格
        return ("descriptive_only" if measurement_integrity in {"confirmed_source", "self_reported"} else "none"), False
    if behavior_kind == "problem_behavior":
        return ("problem" if measurement_integrity in {"confirmed_source", "self_reported"} else "none"), False
    if behavior_kind == "solution_acceptance":
        return ("solution" if measurement_integrity in {"confirmed_source", "self_reported"} else "none"), False
    # statement：陈述本身可作描述性事实，但不支撑问题/方案/商业结论
    return ("descriptive_only" if measurement_integrity == "confirmed_source" else "none"), False


def qualify_evidence(record: dict[str, Any]) -> dict[str, Any]:
    """对单条 evidence 记录派生三条正交资格属性（只读，不修改记录）。

    返回 measurement_integrity / behavior_kind / claim_eligibility，以及
    needs_requalification（跨维度冲突，例如注意力指标被标 E5——只标记，
    不改写 evidence_level）与 review_required（高风险关联需人工审核）。
    """
    measurement_integrity = _derive_measurement_integrity(record)
    behavior_kind = _derive_behavior_kind(record)
    claim_eligibility, review_required = _derive_claim_eligibility(measurement_integrity, behavior_kind)
    reasons: list[str] = []
    needs_requalification = False
    level = str(record.get("evidence_level") or "").strip().upper()
    if level == "E5" and claim_eligibility != "commercial":
        needs_requalification = True
        reasons.append(
            f"E5 要求已完成商业/持续使用行为，但该记录资格为 {claim_eligibility}"
            f"（{measurement_integrity} / {behavior_kind}）；原值保留，需人工重审"
        )
    explicit_eligibility = str(record.get("claim_eligibility") or "").strip().lower()
    if explicit_eligibility and explicit_eligibility in CLAIM_ELIGIBILITY_VALUES and explicit_eligibility != claim_eligibility:
        needs_requalification = True
        reasons.append(
            f"记录自带 claim_eligibility={explicit_eligibility} 与派生值 {claim_eligibility} 不一致；以派生规则为准，需人工重审"
        )
    if review_required:
        reasons.append("高风险关联（商业行为 × 来源不可核实）：不授予商业资格，需人工审核")
    return {
        "measurement_integrity": measurement_integrity,
        "behavior_kind": behavior_kind,
        "claim_eligibility": claim_eligibility,
        "needs_requalification": needs_requalification,
        "review_required": review_required,
        "reasons": reasons,
    }


def _source_identity_key(record: dict[str, Any]) -> str:
    """同一外部来源的稳定标识：source_url 优先，退化到采集运行号+来源引用。"""
    url = " ".join(str(record.get("source_url") or "").strip().casefold().split())
    if url:
        return f"url:{url}"
    run_id = str(record.get("collection_run_id") or "").strip()
    source_ref = str(record.get("source_ref") or "").strip()
    if run_id or source_ref:
        return f"ref:{run_id}|{source_ref}"
    return f"record:{str(record.get('record_id') or record.get('normalized_text_hash') or id(record))}"


def independent_source_count(records: list[dict[str, Any]]) -> int:
    """独立来源数：按来源标识去重。同一来源复制 N 条只算一个来源。"""
    return len({_source_identity_key(record) for record in records})


def evidence_qualification(records: list[dict[str, Any]]) -> dict[str, Any]:
    """批量资格投影：逐条三属性 + 汇总计数 + 冲突清单 + 独立来源数。"""
    per_record: dict[str, dict[str, Any]] = {}
    integrity_counts: dict[str, int] = {}
    kind_counts: dict[str, int] = {}
    eligibility_counts: dict[str, int] = {}
    needs_requalification: list[str] = []
    review_required: list[str] = []
    for record in records:
        record_id = str(record.get("record_id") or "<unknown>")
        info = qualify_evidence(record)
        per_record[record_id] = info
        integrity_counts[info["measurement_integrity"]] = integrity_counts.get(info["measurement_integrity"], 0) + 1
        kind_counts[info["behavior_kind"]] = kind_counts.get(info["behavior_kind"], 0) + 1
        eligibility_counts[info["claim_eligibility"]] = eligibility_counts.get(info["claim_eligibility"], 0) + 1
        if info["needs_requalification"]:
            needs_requalification.append(record_id)
        if info["review_required"]:
            review_required.append(record_id)
    return {
        "records": per_record,
        "counts": {
            "measurement_integrity": dict(sorted(integrity_counts.items())),
            "behavior_kind": dict(sorted(kind_counts.items())),
            "claim_eligibility": dict(sorted(eligibility_counts.items())),
        },
        "needs_requalification": needs_requalification,
        "review_required": review_required,
        "independent_sources": independent_source_count(records),
        "records_total": len(records),
    }
