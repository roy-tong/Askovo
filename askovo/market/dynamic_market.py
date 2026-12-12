"""Dynamic market structure research: scope, offer timeline, price/demand evidence.

This module owns the study-level ``askovo.dynamic-market/1`` artifact. It is a
supporting analysis, not a second market truth: observations stay source-linked,
inferences stay explicit, and the seven-node chain remains the decision record.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any
import re


SCHEMA = "askovo.dynamic-market/1"

EVENT_TYPES = {
    "product_launched",
    "product_discontinued",
    "price_changed",
    "feature_released",
    "package_changed",
    "channel_expanded",
    "competitor_response",
    "market_entry",
    "market_exit",
    "funding",
    "acquisition",
    "regulation",
    "technology_change",
    "other",
}

PRICE_TYPES = {
    "list_price",
    "transaction_price",
    "subscription_price",
    "usage_price",
    "total_cost_of_ownership",
    "other",
}

PRICE_BASES = {
    "msrp_guide_price",
    "transaction_price",
    "post_subsidy_price",
    "subscription_price",
    "usage_price",
    "total_cost_of_ownership",
    "estimated",
    "unknown",
}

DEMAND_METRICS = {
    "wholesale",
    "delivery",
    "retail",
    "insurance_registration",
    "revenue",
    "paid_users",
    "active_users",
    "orders",
    "retention",
    "other",
    "unknown",
}

RELATION_TYPES = {"direct", "adjacent", "substitute", "emerging", "status_quo", "unknown"}
HYPOTHESIS_STATUSES = {"hypothesis", "supported", "contradicted", "unknown"}
CLAIM_KINDS = {"observed", "derived", "inferred", "unknown"}
CLAIM_STATUSES = {"hypothesis", "supported", "contradicted", "unknown"}
CAUSAL_LEVELS = {
    "not_claimed",
    "temporal_association",
    "mechanism_supported",
    "causally_identified",
}
CONFIDENCE_LEVELS = {"low", "medium", "high"}
IMPORTANCE_LEVELS = {"low", "medium", "high"}

_PERIOD_PATTERNS = (
    re.compile(r"^(\d{4})-(\d{2})$"),
    re.compile(r"^(\d{4})-Q([1-4])$"),
    re.compile(r"^(\d{4})$"),
)


def template(study: dict[str, Any] | None = None) -> dict[str, Any]:
    """Create a hypothesis-first dynamic-market canvas; it never invents claims."""
    study = study or {}
    return {
        "schema": SCHEMA,
        "study_id": str(study.get("study_id") or ""),
        "market_scope": {
            "market_id": "MKT-01",
            "category": "待填写",
            "definition": "待填写",
            "geography": [],
            "target_segment": "待填写",
            "job_to_be_done": "待填写",
            "time_window": {"start": "YYYY-MM", "end": "YYYY-MM", "granularity": "month"},
            "comparison_unit": "待填写",
            "price_basis": "unknown",
            "price_unit": "unknown",
            "demand_metric": "unknown",
            "demand_unit": "unknown",
            "included_offers": [],
            "excluded_offers": [],
            "selection_rationale": "待填写",
            "focal_product": "",
        },
        "sources": [],
        "offers": [],
        "offer_events": [],
        "price_observations": [],
        "demand_observations": [],
        "market_totals": [],
        "customer_choice_evidence": [],
        "competitive_relations": [],
        "hypotheses": [],
        "claims": [],
        "claim_boundaries": [],
        "links": {"chain_ids": [], "business_node_refs": [], "opportunity_map_refs": []},
    }


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


def _require(obj: dict[str, Any], fields: tuple[str, ...], prefix: str, errors: list[str]) -> None:
    for field in fields:
        if _is_missing(obj.get(field)):
            errors.append(f"{prefix} missing {field}")


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _period_index(value: Any) -> int | None:
    text = str(value or "").strip()
    for pattern in _PERIOD_PATTERNS:
        match = pattern.match(text)
        if not match:
            continue
        year = int(match.group(1))
        if len(match.groups()) == 1:
            return year * 12
        part = int(match.group(2))
        if "-Q" in text:
            return year * 12 + (part - 1) * 3
        if 1 <= part <= 12:
            return year * 12 + (part - 1)
    return None


def _date_index(value: Any) -> int | None:
    """Accept an ISO date or a period; observation time may be finer than event time."""
    text = str(value or "").strip()
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", text)
    if match:
        return int(match.group(1)) * 10000 + int(match.group(2)) * 100 + int(match.group(3))
    return _period_index(text)


def _overlap(a_low: float, a_high: float, b_low: float, b_high: float) -> tuple[float, float, float]:
    low = max(float(a_low), float(b_low))
    high = min(float(a_high), float(b_high))
    return low, high, max(0.0, high - low)


def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(float(value), digits)


def _id_set(items: Any, key: str) -> set[str]:
    return {
        str(item.get(key))
        for item in _list(items)
        if isinstance(item, dict) and not _is_missing(item.get(key))
    }


def _check_refs(
    values: Any,
    allowed: set[str],
    prefix: str,
    field: str,
    errors: list[str],
    require_non_empty: bool = True,
) -> None:
    if not isinstance(values, list):
        errors.append(f"{prefix}.{field} must be an array")
        return
    if require_non_empty and not values:
        errors.append(f"{prefix}.{field} must not be empty")
        return
    for value in values:
        if str(value) not in allowed:
            errors.append(f"{prefix}.{field} references unknown id {value!r}")


def _validate_scope(data: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    scope = data.get("market_scope")
    if not isinstance(scope, dict):
        errors.append("dynamic_market.market_scope must be an object")
        return {}
    _require(
        scope,
        (
            "market_id",
            "category",
            "definition",
            "geography",
            "target_segment",
            "job_to_be_done",
            "time_window",
            "comparison_unit",
            "price_basis",
            "price_unit",
            "demand_metric",
            "demand_unit",
            "included_offers", "selection_rationale",
        ),
        "dynamic_market.market_scope",
        errors,
    )
    window = scope.get("time_window")
    if not isinstance(window, dict):
        errors.append("dynamic_market.market_scope.time_window must be an object")
    else:
        start = _period_index(window.get("start"))
        end = _period_index(window.get("end"))
        if start is None or end is None:
            errors.append("dynamic_market.market_scope.time_window needs valid start/end periods")
        elif start > end:
            errors.append("dynamic_market.market_scope.time_window start is after end")
        if str(window.get("granularity") or "") not in {"month", "quarter", "year"}:
            errors.append("dynamic_market.market_scope.time_window.granularity must be month/quarter/year")
    for field in ("geography", "included_offers", "excluded_offers"):
        if not isinstance(scope.get(field), list):
            errors.append(f"dynamic_market.market_scope.{field} must be an array")
    if not _is_missing(scope.get("price_basis")) and str(scope.get("price_basis")) not in PRICE_BASES:
        errors.append(f"dynamic_market.market_scope.price_basis is not recognized: {scope.get('price_basis')!r}")
    if not _is_missing(scope.get("demand_metric")) and str(scope.get("demand_metric")) not in DEMAND_METRICS:
        errors.append(f"dynamic_market.market_scope.demand_metric is not recognized: {scope.get('demand_metric')!r}")
    return scope


def _validate_offers(
    data: dict[str, Any],
    scope: dict[str, Any],
    errors: list[str],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    offers = data.get("offers")
    if not isinstance(offers, list) or not offers:
        errors.append("dynamic_market.offers must be a non-empty array")
        return [], {}
    seen: set[str] = set()
    by_id: dict[str, dict[str, Any]] = {}
    source_ids = _id_set(data.get("sources"), "id")
    for index, offer in enumerate(offers):
        prefix = f"dynamic_market.offers[{index}]"
        if not isinstance(offer, dict):
            errors.append(f"{prefix} must be an object")
            continue
        _require(
            offer,
            (
                "offer_id",
                "company_id",
                "company",
                "product",
                "own",
                "comparison_unit",
                "product_segment",
                "status",
                "valid_from",
                "price",
                "source_refs",
            ),
            prefix,
            errors,
        )
        offer_id = str(offer.get("offer_id") or "")
        if offer_id:
            if offer_id in seen:
                errors.append(f"{prefix}.offer_id duplicates {offer_id}")
            seen.add(offer_id)
            by_id[offer_id] = offer
        if not isinstance(offer.get("own"), bool):
            errors.append(f"{prefix}.own must be true/false")
        if _period_index(offer.get("valid_from")) is None:
            errors.append(f"{prefix}.valid_from must be YYYY-MM, YYYY-Qn or YYYY")
        valid_to = offer.get("valid_to")
        if not _is_missing(valid_to):
            start = _period_index(offer.get("valid_from"))
            end = _period_index(valid_to)
            if end is None:
                errors.append(f"{prefix}.valid_to must be YYYY-MM, YYYY-Qn or YYYY")
            elif start is not None and end < start:
                errors.append(f"{prefix}.valid_to is before valid_from")
        price = offer.get("price")
        if not isinstance(price, dict):
            errors.append(f"{prefix}.price must be an object")
        else:
            _require(price, ("basis", "low", "high", "unit", "source_ref"), f"{prefix}.price", errors)
            low, high = price.get("low"), price.get("high")
            if not isinstance(low, (int, float)) or not isinstance(high, (int, float)):
                errors.append(f"{prefix}.price.low/high must be numbers")
            elif float(low) > float(high):
                errors.append(f"{prefix}.price.low is greater than high")
            source_ref = str(price.get("source_ref") or "")
            if source_ref and source_ref not in source_ids:
                errors.append(f"{prefix}.price.source_ref references unknown id {source_ref!r}")
            basis = str(price.get("basis") or "")
            scope_basis = str(scope.get("price_basis") or "")
            if (basis and scope_basis not in {"", "unknown"} and basis != scope_basis
                    and _is_missing(price.get("basis_override_reason"))):
                errors.append(
                    f"{prefix}.price.basis {basis!r} differs from market_scope.price_basis {scope_basis!r} "
                    "without basis_override_reason"
                )
        _check_refs(offer.get("source_refs"), source_ids, prefix, "source_refs", errors)
        if "evidence_ids" in offer and not isinstance(offer.get("evidence_ids"), list):
            errors.append(f"{prefix}.evidence_ids must be an array")
    return offers, by_id


def _validate_events(
    data: dict[str, Any],
    offer_ids: set[str],
    errors: list[str],
) -> set[str]:
    events = data.get("offer_events")
    if events is None:
        return set()
    if not isinstance(events, list):
        errors.append("dynamic_market.offer_events must be an array")
        return set()
    seen: set[str] = set()
    all_event_ids = {
        str(item.get("event_id"))
        for item in events
        if isinstance(item, dict) and not _is_missing(item.get("event_id"))
    }
    source_ids = _id_set(data.get("sources"), "id")
    for index, event in enumerate(events):
        prefix = f"dynamic_market.offer_events[{index}]"
        if not isinstance(event, dict):
            errors.append(f"{prefix} must be an object")
            continue
        _require(
            event,
            ("event_id", "offer_id", "event_type", "event_time", "observation_time", "summary", "source_refs"),
            prefix,
            errors,
        )
        event_id = str(event.get("event_id") or "")
        if event_id:
            if event_id in seen:
                errors.append(f"{prefix}.event_id duplicates {event_id}")
            seen.add(event_id)
        if str(event.get("offer_id") or "") not in offer_ids:
            errors.append(f"{prefix}.offer_id references unknown offer {event.get('offer_id')!r}")
        if str(event.get("event_type") or "") not in EVENT_TYPES:
            errors.append(f"{prefix}.event_type is not recognized: {event.get('event_type')!r}")
        if _period_index(event.get("event_time")) is None:
            errors.append(f"{prefix}.event_time must be YYYY-MM, YYYY-Qn or YYYY")
        if _date_index(event.get("observation_time")) is None:
            errors.append(f"{prefix}.observation_time must be an ISO date or period")
        response_to = event.get("response_to")
        if not _is_missing(response_to) and str(response_to) not in all_event_ids:
            errors.append(f"{prefix}.response_to references unknown event {response_to!r}")
        _check_refs(event.get("source_refs"), source_ids, prefix, "source_refs", errors)
    return seen


def _validate_prices(
    data: dict[str, Any],
    offer_ids: set[str],
    errors: list[str],
) -> set[str]:
    observations = data.get("price_observations")
    if observations is None:
        return set()
    if not isinstance(observations, list):
        errors.append("dynamic_market.price_observations must be an array")
        return set()
    seen: set[str] = set()
    source_ids = _id_set(data.get("sources"), "id")
    for index, item in enumerate(observations):
        prefix = f"dynamic_market.price_observations[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object")
            continue
        _require(
            item,
            ("observation_id", "offer_id", "price_type", "amount", "currency", "unit", "valid_from", "source_refs"),
            prefix,
            errors,
        )
        observation_id = str(item.get("observation_id") or "")
        if observation_id:
            if observation_id in seen:
                errors.append(f"{prefix}.observation_id duplicates {observation_id}")
            seen.add(observation_id)
        if str(item.get("offer_id") or "") not in offer_ids:
            errors.append(f"{prefix}.offer_id references unknown offer {item.get('offer_id')!r}")
        if str(item.get("price_type") or "") not in PRICE_TYPES:
            errors.append(f"{prefix}.price_type is not recognized: {item.get('price_type')!r}")
        amount = item.get("amount")
        if not isinstance(amount, dict):
            errors.append(f"{prefix}.amount must be an object with low/high")
        else:
            low, high = amount.get("low"), amount.get("high")
            if not isinstance(low, (int, float)) or not isinstance(high, (int, float)):
                errors.append(f"{prefix}.amount.low/high must be numbers")
            elif float(low) > float(high):
                errors.append(f"{prefix}.amount.low is greater than high")
        if _period_index(item.get("valid_from")) is None:
            errors.append(f"{prefix}.valid_from must be YYYY-MM, YYYY-Qn or YYYY")
        _check_refs(item.get("source_refs"), source_ids, prefix, "source_refs", errors)
    return seen


def _validate_demand(
    data: dict[str, Any],
    offer_ids: set[str],
    scope: dict[str, Any],
    errors: list[str],
) -> set[str]:
    observations = data.get("demand_observations")
    if observations is None:
        return set()
    if not isinstance(observations, list):
        errors.append("dynamic_market.demand_observations must be an array")
        return set()
    seen: set[str] = set()
    source_ids = _id_set(data.get("sources"), "id")
    for index, item in enumerate(observations):
        prefix = f"dynamic_market.demand_observations[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object")
            continue
        _require(
            item,
            ("observation_id", "offer_id", "metric_type", "value", "unit", "period", "metric_definition", "source_refs"),
            prefix,
            errors,
        )
        observation_id = str(item.get("observation_id") or "")
        if observation_id:
            if observation_id in seen:
                errors.append(f"{prefix}.observation_id duplicates {observation_id}")
            seen.add(observation_id)
        if str(item.get("offer_id") or "") not in offer_ids:
            errors.append(f"{prefix}.offer_id references unknown offer {item.get('offer_id')!r}")
        metric = str(item.get("metric_type") or "")
        if metric not in DEMAND_METRICS:
            errors.append(f"{prefix}.metric_type is not recognized: {item.get('metric_type')!r}")
        scope_metric = str(scope.get("demand_metric") or "")
        if metric and scope_metric not in {"", "unknown"} and metric != scope_metric and _is_missing(item.get("metric_override_reason")):
            errors.append(
                f"{prefix}.metric_type {metric!r} differs from market_scope.demand_metric {scope_metric!r} "
                "without metric_override_reason"
            )
        value = item.get("value")
        if not isinstance(value, (int, float)) or float(value) < 0:
            errors.append(f"{prefix}.value must be a non-negative number")
        if _period_index(item.get("period")) is None:
            errors.append(f"{prefix}.period must be YYYY-MM, YYYY-Qn or YYYY")
        _check_refs(item.get("source_refs"), source_ids, prefix, "source_refs", errors)
    return seen


def _validate_totals(data: dict[str, Any], errors: list[str]) -> set[str]:
    totals = data.get("market_totals")
    if totals is None:
        return set()
    if not isinstance(totals, list):
        errors.append("dynamic_market.market_totals must be an array")
        return set()
    seen: set[str] = set()
    source_ids = _id_set(data.get("sources"), "id")
    for index, item in enumerate(totals):
        prefix = f"dynamic_market.market_totals[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object")
            continue
        _require(
            item,
            ("total_id", "period", "metric_type", "value", "unit", "source_refs"),
            prefix,
            errors,
        )
        total_id = str(item.get("total_id") or "")
        if total_id:
            if total_id in seen:
                errors.append(f"{prefix}.total_id duplicates {total_id}")
            seen.add(total_id)
        if str(item.get("metric_type") or "") not in DEMAND_METRICS:
            errors.append(f"{prefix}.metric_type is not recognized: {item.get('metric_type')!r}")
        if not isinstance(item.get("value"), (int, float)) or float(item.get("value")) <= 0:
            errors.append(f"{prefix}.value must be a positive number")
        if _period_index(item.get("period")) is None:
            errors.append(f"{prefix}.period must be YYYY-MM, YYYY-Qn or YYYY")
        _check_refs(item.get("source_refs"), source_ids, prefix, "source_refs", errors)
    return seen


def _validate_choices(
    data: dict[str, Any],
    offer_ids: set[str],
    errors: list[str],
) -> set[str]:
    items = data.get("customer_choice_evidence")
    if items is None:
        return set()
    if not isinstance(items, list):
        errors.append("dynamic_market.customer_choice_evidence must be an array")
        return set()
    seen: set[str] = set()
    source_ids = _id_set(data.get("sources"), "id")
    for index, item in enumerate(items):
        prefix = f"dynamic_market.customer_choice_evidence[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object")
            continue
        _require(
            item,
            ("evidence_id", "method", "sample", "considered_offers", "decision_factors", "source_refs"),
            prefix,
            errors,
        )
        evidence_id = str(item.get("evidence_id") or "")
        if evidence_id:
            if evidence_id in seen:
                errors.append(f"{prefix}.evidence_id duplicates {evidence_id}")
            seen.add(evidence_id)
        sample = item.get("sample")
        if not isinstance(sample, dict):
            errors.append(f"{prefix}.sample must be an object")
        else:
            size = sample.get("size")
            if not isinstance(size, int) or size < 0:
                errors.append(f"{prefix}.sample.size must be a non-negative integer")
            if _is_missing(sample.get("population")):
                errors.append(f"{prefix}.sample.population is required")
        considered = item.get("considered_offers")
        if not isinstance(considered, list):
            errors.append(f"{prefix}.considered_offers must be an array")
        else:
            for offer_id in considered:
                if str(offer_id) not in offer_ids:
                    errors.append(f"{prefix}.considered_offers references unknown offer {offer_id!r}")
        chosen = item.get("chosen_offer")
        if not _is_missing(chosen) and str(chosen) not in offer_ids:
            errors.append(f"{prefix}.chosen_offer references unknown offer {chosen!r}")
        rejected = item.get("rejected_offers")
        if rejected is not None and not isinstance(rejected, list):
            errors.append(f"{prefix}.rejected_offers must be an array")
        elif isinstance(rejected, list):
            for offer_id in rejected:
                if str(offer_id) not in offer_ids:
                    errors.append(f"{prefix}.rejected_offers references unknown offer {offer_id!r}")
        switching_from = item.get("switching_from")
        if not _is_missing(switching_from) and str(switching_from) not in offer_ids:
            errors.append(f"{prefix}.switching_from references unknown offer {switching_from!r}")
        factors = item.get("decision_factors")
        if not isinstance(factors, list):
            errors.append(f"{prefix}.decision_factors must be an array")
        else:
            for factor_index, factor in enumerate(factors):
                factor_prefix = f"{prefix}.decision_factors[{factor_index}]"
                if not isinstance(factor, dict):
                    errors.append(f"{factor_prefix} must be an object")
                    continue
                _require(factor, ("factor", "importance"), factor_prefix, errors)
                importance = factor.get("importance")
                if not (
                    (isinstance(importance, (int, float)) and 0 <= float(importance) <= 1)
                    or str(importance) in IMPORTANCE_LEVELS
                ):
                    errors.append(f"{factor_prefix}.importance must be low/medium/high or 0..1")
        _check_refs(item.get("source_refs"), source_ids, prefix, "source_refs", errors)
    return seen


def _validate_relations(
    data: dict[str, Any],
    offer_ids: set[str],
    observation_ids: set[str],
    errors: list[str],
) -> set[str]:
    items = data.get("competitive_relations")
    if items is None:
        return set()
    if not isinstance(items, list):
        errors.append("dynamic_market.competitive_relations must be an array")
        return set()
    seen: set[str] = set()
    for index, item in enumerate(items):
        prefix = f"dynamic_market.competitive_relations[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object")
            continue
        _require(
            item,
            ("relation_id", "offer_a", "offer_b", "relation", "basis", "evidence_refs", "confidence"),
            prefix,
            errors,
        )
        relation_id = str(item.get("relation_id") or "")
        if relation_id:
            if relation_id in seen:
                errors.append(f"{prefix}.relation_id duplicates {relation_id}")
            seen.add(relation_id)
        for field in ("offer_a", "offer_b"):
            if str(item.get(field) or "") not in offer_ids:
                errors.append(f"{prefix}.{field} references unknown offer {item.get(field)!r}")
        if str(item.get("offer_a")) == str(item.get("offer_b")):
            errors.append(f"{prefix}.offer_a and offer_b must differ")
        if str(item.get("relation") or "") not in RELATION_TYPES:
            errors.append(f"{prefix}.relation is not recognized: {item.get('relation')!r}")
        if not isinstance(item.get("basis"), list) or not item.get("basis"):
            errors.append(f"{prefix}.basis must be a non-empty array")
        _check_refs(item.get("evidence_refs"), observation_ids, prefix, "evidence_refs", errors)
        if str(item.get("confidence") or "") not in CONFIDENCE_LEVELS:
            errors.append(f"{prefix}.confidence must be low/medium/high")
    return seen


def _validate_hypotheses(
    data: dict[str, Any],
    observation_ids: set[str],
    claim_ids: set[str],
    errors: list[str],
) -> set[str]:
    items = data.get("hypotheses")
    if items is None:
        return set()
    if not isinstance(items, list):
        errors.append("dynamic_market.hypotheses must be an array")
        return set()
    seen: set[str] = set()
    allowed = observation_ids | claim_ids
    for index, item in enumerate(items):
        prefix = f"dynamic_market.hypotheses[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object")
            continue
        _require(item, ("id", "statement", "falsified_if", "status"), prefix, errors)
        hypothesis_id = str(item.get("id") or "")
        if hypothesis_id:
            if hypothesis_id in seen:
                errors.append(f"{prefix}.id duplicates {hypothesis_id}")
            seen.add(hypothesis_id)
        if str(item.get("status") or "") not in HYPOTHESIS_STATUSES:
            errors.append(f"{prefix}.status is not recognized: {item.get('status')!r}")
        _check_refs(item.get("evidence_refs", []), allowed, prefix, "evidence_refs", errors, require_non_empty=False)
    return seen


def _validate_claims(
    data: dict[str, Any],
    observation_ids: set[str],
    claim_ids: set[str],
    errors: list[str],
) -> set[str]:
    items = data.get("claims")
    if items is None:
        return set()
    if not isinstance(items, list):
        errors.append("dynamic_market.claims must be an array")
        return set()
    seen: set[str] = set()
    allowed = observation_ids | claim_ids
    for index, item in enumerate(items):
        prefix = f"dynamic_market.claims[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object")
            continue
        _require(
            item,
            ("id", "statement", "kind", "causal_level", "status"),
            prefix,
            errors,
        )
        claim_id = str(item.get("id") or "")
        if claim_id:
            if claim_id in seen:
                errors.append(f"{prefix}.id duplicates {claim_id}")
            seen.add(claim_id)
        kind = str(item.get("kind") or "")
        if kind not in CLAIM_KINDS:
            errors.append(f"{prefix}.kind is not recognized: {item.get('kind')!r}")
        causal_level = str(item.get("causal_level") or "")
        if causal_level not in CAUSAL_LEVELS:
            errors.append(f"{prefix}.causal_level is not recognized: {item.get('causal_level')!r}")
        if str(item.get("status") or "") not in CLAIM_STATUSES:
            errors.append(f"{prefix}.status is not recognized: {item.get('status')!r}")
        _check_refs(item.get("basis", []), allowed, prefix, "basis", errors,
                    require_non_empty=(kind != "unknown"))
        if not isinstance(item.get("assumptions"), list):
            errors.append(f"{prefix}.assumptions must be an array")
        if not isinstance(item.get("counter_evidence"), list):
            errors.append(f"{prefix}.counter_evidence must be an array")
        if kind == "observed":
            _check_refs(item.get("source_refs", []), _id_set(data.get("sources"), "id"), prefix, "source_refs", errors)
        if not isinstance(item.get("assumptions"), list):
            errors.append(f"{prefix}.assumptions must be an array")
        elif kind == "inferred" and not item.get("assumptions"):
            errors.append(f"{prefix}.inferred claim requires assumptions")
        for field_name in ("mechanism_evidence", "identification_refs"):
            if field_name in item and not isinstance(item.get(field_name), list):
                errors.append(f"{prefix}.{field_name} must be an array")
        if causal_level == "mechanism_supported" and not item.get("mechanism_evidence"):
            errors.append(f"{prefix}.mechanism_supported requires mechanism_evidence")
        if causal_level == "causally_identified" and not item.get("identification_refs"):
            errors.append(f"{prefix}.causally_identified requires identification_refs")
    return seen


def validate_dynamic_market(data: Any) -> list[str]:
    """Return hard structural errors; warnings are returned by ``dynamic_market_warnings``."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["dynamic market must be an object"]
    if data.get("schema") != SCHEMA:
        errors.append(f"dynamic_market.schema must be {SCHEMA!r}")
    if _is_missing(data.get("study_id")):
        errors.append("dynamic_market.study_id is required")
    scope = _validate_scope(data, errors)

    sources = data.get("sources")
    if not isinstance(sources, list):
        errors.append("dynamic_market.sources must be an array")
        sources = []
    source_ids: set[str] = set()
    for index, source in enumerate(sources):
        prefix = f"dynamic_market.sources[{index}]"
        if not isinstance(source, dict):
            errors.append(f"{prefix} must be an object")
            continue
        _require(source, ("id", "kind", "title"), prefix, errors)
        source_id = str(source.get("id") or "")
        if source_id:
            if source_id in source_ids:
                errors.append(f"{prefix}.id duplicates {source_id}")
            source_ids.add(source_id)

    offers, offer_by_id = _validate_offers(data, scope, errors)
    offer_ids = set(offer_by_id)
    included = _list(scope.get("included_offers"))
    if included:
        for offer_id in included:
            if str(offer_id) not in offer_ids:
                errors.append(f"dynamic_market.market_scope.included_offers references unknown offer {offer_id!r}")
    elif offer_ids:
        errors.append("dynamic_market.market_scope.included_offers must list the offers in scope")
    focal = str(scope.get("focal_product") or "")
    if focal:
        focal_offer = offer_by_id.get(focal)
        if focal_offer is None:
            errors.append(f"dynamic_market.market_scope.focal_product references unknown offer {focal!r}")
        elif not focal_offer.get("own"):
            errors.append("dynamic_market.market_scope.focal_product must be an own offer")

    event_ids = _validate_events(data, offer_ids, errors)
    price_ids = _validate_prices(data, offer_ids, errors)
    demand_ids = _validate_demand(data, offer_ids, scope, errors)
    total_ids = _validate_totals(data, errors)
    choice_ids = _validate_choices(data, offer_ids, errors)
    observation_ids = event_ids | price_ids | demand_ids | total_ids | choice_ids

    claim_ids = _id_set(data.get("claims"), "id")
    _validate_relations(data, offer_ids, observation_ids, errors)
    _validate_hypotheses(data, observation_ids, claim_ids, errors)
    _validate_claims(data, observation_ids, claim_ids, errors)

    boundaries = data.get("claim_boundaries")
    if not isinstance(boundaries, list) or not boundaries:
        errors.append("dynamic_market.claim_boundaries must be a non-empty array")
    links = data.get("links")
    if not isinstance(links, dict):
        errors.append("dynamic_market.links must be an object")
    else:
        for field in ("chain_ids", "business_node_refs", "opportunity_map_refs"):
            if not isinstance(links.get(field), list):
                errors.append(f"dynamic_market.links.{field} must be an array")
    return errors


