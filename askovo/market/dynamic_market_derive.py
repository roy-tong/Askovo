"""Derived views for the dynamic-market artifact (warnings, overlaps, demand, value map)."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from askovo.market.dynamic_market import (
    _id_set,
    _is_missing,
    _list,
    _overlap,
    _period_index,
    _round,
)


def dynamic_market_warnings(data: Any) -> list[str]:
    """Return soft warnings: mixed metrics, thin evidence, missing links or causal language."""
    if not isinstance(data, dict):
        return []
    warnings: list[str] = []
    scope = data.get("market_scope") if isinstance(data.get("market_scope"), dict) else {}
    offers = [item for item in _list(data.get("offers")) if isinstance(item, dict)]
    sources = _id_set(data.get("sources"), "id")

    price_bases = {
        str((offer.get("price") or {}).get("basis"))
        for offer in offers
        if isinstance(offer.get("price"), dict) and not _is_missing((offer.get("price") or {}).get("basis"))
    }
    if len(price_bases) > 1:
        warnings.append(f"price_basis is mixed across offers: {', '.join(sorted(price_bases))}")

    metrics = {
        str(item.get("metric_type"))
        for item in _list(data.get("demand_observations"))
        if isinstance(item, dict) and not _is_missing(item.get("metric_type"))
    }
    if len(metrics) > 1:
        warnings.append(f"demand_metric is mixed across observations: {', '.join(sorted(metrics))}")
    definitions = {
        str(item.get("metric_definition"))
        for item in _list(data.get("demand_observations"))
        if isinstance(item, dict) and not _is_missing(item.get("metric_definition"))
    }
    if len(definitions) > 1:
        warnings.append("demand observations use multiple metric definitions; do not aggregate without review")

    for offer in offers:
        offer_id = str(offer.get("offer_id") or "")
        series = sorted(
            [
                item for item in _list(data.get("demand_observations"))
                if isinstance(item, dict) and str(item.get("offer_id")) == offer_id
            ],
            key=lambda item: _period_index(item.get("period")) or 0,
        )
        if series and len(series) < 3:
            warnings.append(f"{offer_id} has fewer than 3 demand points; no trend claim")
        launch = _period_index(offer.get("valid_from"))
        first = _period_index(series[0].get("period")) if series else None
        if launch is not None and first is not None and first > launch:
            warnings.append(
                f"{offer_id} first demand point is {series[0].get('period')}, "
                f"not the launch period {offer.get('valid_from')}; do not treat it as a full launch month"
            )
        if launch is not None and first is not None and first < launch:
            warnings.append(
                f"{offer_id} first demand point is before the launch period {offer.get('valid_from')}"
            )
    if (
        str(scope.get("price_basis") or "") in {"msrp_guide_price", "post_subsidy_price"}
        and not any(
            isinstance(item, dict) and str(item.get("price_type")) == "transaction_price"
            for item in _list(data.get("price_observations"))
        )
    ):
        warnings.append("no transaction_price observation; list price is not transaction price")
    totals = [item for item in _list(data.get("market_totals")) if isinstance(item, dict)]
    if not totals:
        warnings.append("no market_totals; absolute demand cannot become share")
    else:
        total_keys = [
            (str(item.get("period")), str(item.get("metric_type")))
            for item in totals
        ]
        if len(total_keys) != len(set(total_keys)):
            warnings.append("market_totals has duplicate period/metric rows; the sum may double-count")
    if len(_list(scope.get("included_offers"))) < 2:
        warnings.append("fewer than 2 offers in scope; gaps are relative, not market gaps")

    choices = [item for item in _list(data.get("customer_choice_evidence")) if isinstance(item, dict)]
    for item in choices:
        sample = item.get("sample") if isinstance(item.get("sample"), dict) else {}
        size = sample.get("size")
        if isinstance(size, int) and 0 <= size < 5:
            warnings.append(f"customer_choice_evidence {item.get('evidence_id')} has a sample smaller than 5")
    for relation in _list(data.get("competitive_relations")):
        if not isinstance(relation, dict):
            continue
        if relation.get("relation") == "direct" and not choices:
            warnings.append(
                f"relation {relation.get('relation_id')} is direct but no customer_choice_evidence is registered"
            )

    for claim in _list(data.get("claims")):
        if not isinstance(claim, dict):
            continue
        text = str(claim.get("statement") or "")
        if any(token in text for token in ("导致", "带动", "因为", "证明", "cause", "drive", "prove")):
            if claim.get("causal_level") in {"not_claimed", None, ""}:
                warnings.append(
                    f"claim {claim.get('id')} uses causal language without a causal_level"
                )
    if not _list((data.get("links") or {}).get("chain_ids")):
        warnings.append("links.chain_ids is empty; the market analysis is not linked to a decision chain")
    if not sources:
        warnings.append("sources is empty; every number must be traceable")
    return warnings


def derive_dynamic_market(data: dict[str, Any]) -> dict[str, Any]:
    """Compute deterministic market views; the input is not mutated."""
    result = deepcopy(data)
    scope = result.get("market_scope") if isinstance(result.get("market_scope"), dict) else {}
    offers = [item for item in _list(result.get("offers")) if isinstance(item, dict)]
    events = [item for item in _list(result.get("offer_events")) if isinstance(item, dict)]
    prices = [item for item in _list(result.get("price_observations")) if isinstance(item, dict)]
    demand = [item for item in _list(result.get("demand_observations")) if isinstance(item, dict)]
    totals = [item for item in _list(result.get("market_totals")) if isinstance(item, dict)]
    choices = [item for item in _list(result.get("customer_choice_evidence")) if isinstance(item, dict)]
    relations = [item for item in _list(result.get("competitive_relations")) if isinstance(item, dict)]

    derived: dict[str, Any] = {
        "offer_count": len(offers),
        "own_offer_count": sum(1 for item in offers if item.get("own")),
        "event_count": len(events),
        "price_observation_count": len(prices),
        "demand_observation_count": len(demand),
        "customer_choice_count": len(choices),
        "timeline": [],
        "price_overlaps": [],
        "own_ladder": [],
        "relative_gaps": [],
        "demand_summary": [],
        "market_performance": [],
        "value_map": {"status": "UNCHECKED", "factors": []},
        "response_map": [],
        "warnings": dynamic_market_warnings(data),
    }

    timeline: list[dict[str, Any]] = []
    for offer in offers:
        start = _period_index(offer.get("valid_from"))
        if start is not None:
            timeline.append(
                {
                    "period": str(offer.get("valid_from")),
                    "type": "offer_start",
                    "offer_id": str(offer.get("offer_id")),
                    "summary": f"{offer.get('company')} {offer.get('product')} enters",
                }
            )
        end = _period_index(offer.get("valid_to"))
        if end is not None:
            timeline.append(
                {
                    "period": str(offer.get("valid_to")),
                    "type": "offer_end",
                    "offer_id": str(offer.get("offer_id")),
                    "summary": f"{offer.get('company')} {offer.get('product')} exits",
                }
            )
    for event in events:
        timeline.append(
            {
                "period": str(event.get("event_time")),
                "type": str(event.get("event_type")),
                "offer_id": str(event.get("offer_id")),
                "event_id": str(event.get("event_id")),
                "summary": str(event.get("summary")),
            }
        )
    timeline.sort(key=lambda item: (_period_index(item.get("period")) or 0, item.get("type", ""), item.get("offer_id", "")))
    derived["timeline"] = timeline

    def _price_band(offer: dict[str, Any]) -> tuple[float, float, str] | None:
        price = offer.get("price") if isinstance(offer.get("price"), dict) else {}
        low, high = price.get("low"), price.get("high")
        if not isinstance(low, (int, float)) or not isinstance(high, (int, float)):
            return None
        return float(low), float(high), str(price.get("basis") or "")

    for index, first in enumerate(offers):
        first_band = _price_band(first)
        if first_band is None:
            continue
        for second in offers[index + 1:]:
            second_band = _price_band(second)
            if second_band is None:
                continue
            low, high, width = _overlap(first_band[0], first_band[1], second_band[0], second_band[1])
            comparable = first_band[2] == second_band[2]
            first_width = first_band[1] - first_band[0]
            second_width = second_band[1] - second_band[0]
            derived["price_overlaps"].append(
                {
                    "offer_a": str(first.get("offer_id")),
                    "offer_b": str(second.get("offer_id")),
                    "own_a": bool(first.get("own")),
                    "own_b": bool(second.get("own")),
                    "comparable": comparable,
                    "overlap_low": _round(low),
                    "overlap_high": _round(high),
                    "overlap_width": _round(width) if comparable else None,
                    "share_of_a": _round(width / first_width) if comparable and first_width else None,
                    "share_of_b": _round(width / second_width) if comparable and second_width else None,
                    "same_subsegment": (
                        first.get("product_segment") == second.get("product_segment")
                        and first.get("body_type") == second.get("body_type")
                        and first.get("powertrain") == second.get("powertrain")
                    ),
                }
            )
    derived["price_overlaps"].sort(
        key=lambda item: (-(item.get("overlap_width") or 0), item["offer_a"], item["offer_b"])
    )

    own = sorted(
        [item for item in offers if item.get("own") and _price_band(item) is not None],
        key=lambda item: (_price_band(item)[0], str(item.get("offer_id"))),
    )
    for first, second in zip(own, own[1:]):
        first_band = _price_band(first)
        second_band = _price_band(second)
        gap = second_band[0] - first_band[1]
        derived["own_ladder"].append(
            {
                "from": str(first.get("offer_id")),
                "to": str(second.get("offer_id")),
                "gap": _round(gap),
                "kind": "relative_white_space" if gap > 0 else "overlap",
            }
        )
    derived["relative_gaps"] = [
        item for item in derived["own_ladder"] if item["kind"] == "relative_white_space"
    ]

    for offer in offers:
        offer_id = str(offer.get("offer_id"))
        by_metric: dict[str, list[dict[str, Any]]] = {}
        for item in demand:
            if str(item.get("offer_id")) != offer_id:
                continue
            by_metric.setdefault(str(item.get("metric_type")), []).append(item)
        for metric, series in sorted(by_metric.items()):
            series.sort(key=lambda item: _period_index(item.get("period")) or 0)
            values = [float(item.get("value")) for item in series if isinstance(item.get("value"), (int, float))]
            derived["demand_summary"].append(
                {
                    "offer_id": offer_id,
                    "metric_type": metric,
                    "metric_definition": str(series[-1].get("metric_definition") or ""),
                    "count": len(values),
                    "latest_period": series[-1].get("period") if series else None,
                    "latest_value": _round(values[-1]) if values else None,
                    "peak_period": max(series, key=lambda item: float(item.get("value") or 0)).get("period") if series else None,
                    "peak_value": _round(max(values)) if values else None,
                    "trend": (
                        "insufficient_points"
                        if len(values) < 3
                        else ("up" if values[-1] > values[0] else "down" if values[-1] < values[0] else "flat")
                    ),
                }
            )

    total_by_period: dict[tuple[str, str], float] = {}
    for item in totals:
        key = (str(item.get("period")), str(item.get("metric_type")))
        value = item.get("value")
        if isinstance(value, (int, float)) and value > 0:
            total_by_period[key] = total_by_period.get(key, 0.0) + float(value)
    grouped: dict[tuple[str, str, str], float] = {}
    for item in demand:
        offer_id = str(item.get("offer_id"))
        key = (offer_id, str(item.get("period")), str(item.get("metric_type")))
        value = item.get("value")
        if isinstance(value, (int, float)) and value >= 0:
            grouped[key] = grouped.get(key, 0.0) + float(value)
    for key in sorted(grouped, key=lambda item: (_period_index(item[1]) or 0, item[0], item[2])):
        total = total_by_period.get((key[1], key[2]))
        derived["market_performance"].append(
            {
                "offer_id": key[0],
                "period": key[1],
                "metric_type": key[2],
                "observed_value": _round(grouped[key]),
                "market_total": _round(total) if total else None,
                "share": _round(grouped[key] / total) if total else None,
            }
        )

    factor_stats: dict[str, dict[str, Any]] = {}
    for item in choices:
        for factor in _list(item.get("decision_factors")):
            if not isinstance(factor, dict):
                continue
            name = str(factor.get("factor") or "")
            if not name:
                continue
            stats = factor_stats.setdefault(
                name, {"factor": name, "mentions": 0, "importance_counts": {}, "numeric_importance": []}
            )
            stats["mentions"] += 1
            importance = factor.get("importance")
            if isinstance(importance, (int, float)):
                stats["numeric_importance"].append(float(importance))
            elif importance:
                stats["importance_counts"][str(importance)] = stats["importance_counts"].get(str(importance), 0) + 1
    if factor_stats:
        factors = []
        for stats in factor_stats.values():
            numeric = stats.pop("numeric_importance")
            stats["numeric_importance_mean"] = _round(sum(numeric) / len(numeric)) if numeric else None
            factors.append(stats)
        factors.sort(key=lambda item: (-item["mentions"], item["factor"]))
        derived["value_map"] = {"status": "observed", "factors": factors}

    event_by_id = {str(item.get("event_id")): item for item in events if item.get("event_id")}
    for event in events:
        response_to = str(event.get("response_to") or "")
        lag = None
        if response_to and response_to in event_by_id:
            source_period = _period_index(event_by_id[response_to].get("event_time"))
            target_period = _period_index(event.get("event_time"))
            if source_period is not None and target_period is not None:
                lag = target_period - source_period
        derived["response_map"].append(
            {
                "event_id": str(event.get("event_id")),
                "offer_id": str(event.get("offer_id")),
                "event_type": str(event.get("event_type")),
                "event_time": str(event.get("event_time")),
                "response_to": response_to or None,
                "lag_periods": lag,
                "summary": str(event.get("summary")),
            }
        )
    derived["response_map"].sort(key=lambda item: (_period_index(item.get("event_time")) or 0, item["event_id"]))

    result["derived"] = derived
    return result
