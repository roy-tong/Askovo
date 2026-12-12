"""IPD-style product portfolio artifact: markets, charters, requirements, capabilities and roadmap."""
from __future__ import annotations

from copy import deepcopy
from typing import Any
import re


SCHEMA = "askovo.product-portfolio/1"

STAGES = {
    "discovery",
    "concept",
    "prototype",
    "validation",
    "pricing",
    "prelaunch",
    "postlaunch",
    "audit",
    "engineering_candidate",
}
STATUSES = {"hypothesis", "needs-validation", "validated", "rejected", "deprioritized"}
PRIORITIES = {"P0", "P1", "P2", "P3"}
MATURITY = {"available", "partial", "planned", "unknown"}
HORIZONS = {"0-3m", "3-6m", "6-12m", "12m+"}
DECISION_STATUSES = {"proposed", "decided", "rejected", "deferred"}
CLAIM_KINDS = {"observed", "derived", "inferred", "unknown"}
CAUSAL_LEVELS = {"not_claimed", "temporal_association", "mechanism_supported", "causally_identified"}

CHARTER_FIELDS = (
    "target_segment",
    "problem",
    "value_proposition",
    "product_boundary",
    "business_model",
    "investment_hypothesis",
)

_PERIOD = re.compile(r"^(\d{4})-(\d{2})$")


def template(study: dict[str, Any] | None = None) -> dict[str, Any]:
    """Create an empty portfolio canvas; it never invents a product or a market."""
    study = study or {}
    return {
        "schema": SCHEMA,
        "study_id": str(study.get("study_id") or ""),
        "portfolio_scope": {
            "portfolio_id": "PORTFOLIO-01",
            "name": "待填写",
            "owner": "待填写",
            "time_window": {"start": "YYYY-MM", "end": "YYYY-MM"},
            "products": [],
            "shared_assets": [],
            "decision_cadence": "待填写",
        },
        "sources": [],
        "markets": [],
        "products": [],
        "requirements": [],
        "capabilities": [],
        "roadmap": [],
        "decisions": [],
        "claims": [],
        "hypotheses": [],
        "claim_boundaries": [],
        "links": {"chain_ids": [], "product_repos": []},
    }


def _missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _period(value: Any) -> int | None:
    match = _PERIOD.match(str(value or "").strip())
    if not match:
        return None
    month = int(match.group(2))
    if not 1 <= month <= 12:
        return None
    return int(match.group(1)) * 12 + month - 1


def _require(obj: dict[str, Any], fields: tuple[str, ...], prefix: str, errors: list[str]) -> None:
    for field in fields:
        if _missing(obj.get(field)):
            errors.append(f"{prefix} missing {field}")


def _ids(items: Any, key: str) -> set[str]:
    return {
        str(item.get(key))
        for item in _list(items)
        if isinstance(item, dict) and not _missing(item.get(key))
    }


def _refs(values: Any, allowed: set[str], prefix: str, field: str, errors: list[str],
          require_non_empty: bool = True) -> None:
    if not isinstance(values, list):
        errors.append(f"{prefix}.{field} must be an array")
        return
    if require_non_empty and not values:
        errors.append(f"{prefix}.{field} must not be empty")
        return
    for value in values:
        if str(value) not in allowed:
            errors.append(f"{prefix}.{field} references unknown id {value!r}")


def _unique(items: list[Any], key: str, prefix: str, errors: list[str]) -> None:
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        value = str(item.get(key) or "")
        if not value:
            continue
        if value in seen:
            errors.append(f"{prefix}.{key} duplicates {value}")
        seen.add(value)


def _validate_scope(data: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    scope = data.get("portfolio_scope")
    if not isinstance(scope, dict):
        errors.append("portfolio.portfolio_scope must be an object")
        return {}
    _require(
        scope,
        ("portfolio_id", "name", "owner", "time_window", "products", "decision_cadence"),
        "portfolio.portfolio_scope",
        errors,
    )
    window = scope.get("time_window")
    if not isinstance(window, dict):
        errors.append("portfolio.portfolio_scope.time_window must be an object")
    else:
        start, end = _period(window.get("start")), _period(window.get("end"))
        if start is None or end is None:
            errors.append("portfolio.portfolio_scope.time_window needs valid YYYY-MM start/end")
        elif start > end:
            errors.append("portfolio.portfolio_scope.time_window start is after end")
    for field in ("products", "shared_assets"):
        if not isinstance(scope.get(field), list):
            errors.append(f"portfolio.portfolio_scope.{field} must be an array")
    return scope


def validate_product_portfolio(data: Any) -> list[str]:
    """Return hard structural errors; warnings are returned by ``portfolio_warnings``."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["product portfolio must be an object"]
    if data.get("schema") != SCHEMA:
        errors.append(f"portfolio.schema must be {SCHEMA!r}")
    if _missing(data.get("study_id")):
        errors.append("portfolio.study_id is required")
    scope = _validate_scope(data, errors)

    sources = data.get("sources")
    if not isinstance(sources, list):
        errors.append("portfolio.sources must be an array")
        sources = []
    _unique(sources, "id", "portfolio.sources", errors)
    source_ids = _ids(sources, "id")
    for index, source in enumerate(sources):
        prefix = f"portfolio.sources[{index}]"
        if not isinstance(source, dict):
            errors.append(f"{prefix} must be an object")
            continue
        _require(source, ("id", "kind", "title"), prefix, errors)

    markets = [item for item in _list(data.get("markets")) if isinstance(item, dict)]
    _unique(markets, "market_id", "portfolio.markets", errors)
    market_ids = _ids(markets, "market_id")
    for index, market in enumerate(markets):
        prefix = f"portfolio.markets[{index}]"
        _require(
            market,
            ("market_id", "name", "definition", "buyer_roles", "buying_process", "competition", "evidence_status"),
            prefix,
            errors,
        )
        for field in ("buyer_roles", "competition"):
            if not isinstance(market.get(field), list):
                errors.append(f"{prefix}.{field} must be an array")
        if str(market.get("evidence_status") or "") not in STATUSES:
            errors.append(f"{prefix}.evidence_status is not recognized: {market.get('evidence_status')!r}")

    products = [item for item in _list(data.get("products")) if isinstance(item, dict)]
    _unique(products, "product_id", "portfolio.products", errors)
    product_ids = _ids(products, "product_id")
    for index, product in enumerate(products):
        prefix = f"portfolio.products[{index}]"
        _require(
            product,
            ("product_id", "name", "stage", "market_ids", "target_segment", "problem",
             "value_proposition", "product_boundary", "non_goals", "business_model",
             "investment_hypothesis", "evidence_refs", "status"),
            prefix,
            errors,
        )
        if str(product.get("stage") or "") not in STAGES:
            errors.append(f"{prefix}.stage is not recognized: {product.get('stage')!r}")
        if str(product.get("status") or "") not in STATUSES:
            errors.append(f"{prefix}.status is not recognized: {product.get('status')!r}")
        _refs(product.get("market_ids"), market_ids, prefix, "market_ids", errors)
        _refs(product.get("evidence_refs"), source_ids, prefix, "evidence_refs", errors)
        if not isinstance(product.get("non_goals"), list):
            errors.append(f"{prefix}.non_goals must be an array")

    scope_products = _list(scope.get("products"))
    if scope_products:
        for product_id in scope_products:
            if str(product_id) not in product_ids:
                errors.append(f"portfolio.portfolio_scope.products references unknown product {product_id!r}")
    elif product_ids:
        errors.append("portfolio.portfolio_scope.products must list the products in scope")

    requirements = [item for item in _list(data.get("requirements")) if isinstance(item, dict)]
    _unique(requirements, "requirement_id", "portfolio.requirements", errors)
    for index, requirement in enumerate(requirements):
        prefix = f"portfolio.requirements[{index}]"
        _require(
            requirement,
            ("requirement_id", "product_id", "segment", "job", "pain", "need", "priority", "evidence_refs", "status"),
            prefix,
            errors,
        )
        if str(requirement.get("product_id") or "") not in product_ids:
            errors.append(f"{prefix}.product_id references unknown product {requirement.get('product_id')!r}")
        if str(requirement.get("priority") or "") not in PRIORITIES:
            errors.append(f"{prefix}.priority must be P0/P1/P2/P3")
        if str(requirement.get("status") or "") not in STATUSES:
            errors.append(f"{prefix}.status is not recognized: {requirement.get('status')!r}")
        _refs(requirement.get("evidence_refs"), source_ids, prefix, "evidence_refs", errors)

    capabilities = [item for item in _list(data.get("capabilities")) if isinstance(item, dict)]
    _unique(capabilities, "capability_id", "portfolio.capabilities", errors)
    capability_ids = _ids(capabilities, "capability_id")
    for index, capability in enumerate(capabilities):
        prefix = f"portfolio.capabilities[{index}]"
        _require(capability, ("capability_id", "name", "products", "shared", "maturity", "dependency"), prefix, errors)
        if not isinstance(capability.get("shared"), bool):
            errors.append(f"{prefix}.shared must be true/false")
        if str(capability.get("maturity") or "") not in MATURITY:
            errors.append(f"{prefix}.maturity is not recognized: {capability.get('maturity')!r}")
        _refs(capability.get("products"), product_ids, prefix, "products", errors)
        if "evidence_refs" in capability:
            _refs(capability.get("evidence_refs"), source_ids, prefix, "evidence_refs", errors, require_non_empty=False)

    roadmap = [item for item in _list(data.get("roadmap")) if isinstance(item, dict)]
    _unique(roadmap, "item_id", "portfolio.roadmap", errors)
    for index, item in enumerate(roadmap):
        prefix = f"portfolio.roadmap[{index}]"
        _require(
            item,
            ("item_id", "product_id", "horizon", "initiative", "capability_ids",
             "dependency", "success_metric", "investment", "status"),
            prefix,
            errors,
        )
        if str(item.get("product_id") or "") not in product_ids:
            errors.append(f"{prefix}.product_id references unknown product {item.get('product_id')!r}")
        if str(item.get("horizon") or "") not in HORIZONS:
            errors.append(f"{prefix}.horizon must be 0-3m/3-6m/6-12m/12m+")
        if str(item.get("status") or "") not in STATUSES:
            errors.append(f"{prefix}.status is not recognized: {item.get('status')!r}")
        _refs(item.get("capability_ids"), capability_ids, prefix, "capability_ids", errors, require_non_empty=False)

    decisions = [item for item in _list(data.get("decisions")) if isinstance(item, dict)]
    _unique(decisions, "decision_id", "portfolio.decisions", errors)
    for index, decision in enumerate(decisions):
        prefix = f"portfolio.decisions[{index}]"
        _require(
            decision,
            ("decision_id", "decision", "options", "recommendation", "rationale",
             "owner", "date", "status", "evidence_refs"),
            prefix,
            errors,
        )
        if str(decision.get("status") or "") not in DECISION_STATUSES:
            errors.append(f"{prefix}.status must be proposed/decided/rejected/deferred")
        if not isinstance(decision.get("options"), list) or not decision.get("options"):
            errors.append(f"{prefix}.options must be a non-empty array")
        _refs(decision.get("evidence_refs"), source_ids, prefix, "evidence_refs", errors)

    claims = [item for item in _list(data.get("claims")) if isinstance(item, dict)]
    _unique(claims, "id", "portfolio.claims", errors)
    claim_ids = _ids(claims, "id")
    observation_ids = source_ids | market_ids | product_ids | capability_ids
    allowed_basis = observation_ids | claim_ids
    for index, claim in enumerate(claims):
        prefix = f"portfolio.claims[{index}]"
        _require(claim, ("id", "statement", "kind", "causal_level", "status"), prefix, errors)
        kind = str(claim.get("kind") or "")
        causal_level = str(claim.get("causal_level") or "")
        if kind not in CLAIM_KINDS:
            errors.append(f"{prefix}.kind is not recognized: {kind!r}")
        if causal_level not in CAUSAL_LEVELS:
            errors.append(f"{prefix}.causal_level is not recognized: {causal_level!r}")
        if str(claim.get("status") or "") not in STATUSES:
            errors.append(f"{prefix}.status is not recognized: {claim.get('status')!r}")
        _refs(claim.get("basis", []), allowed_basis, prefix, "basis", errors,
              require_non_empty=(kind != "unknown"))
        if not isinstance(claim.get("assumptions"), list):
            errors.append(f"{prefix}.assumptions must be an array")
        elif kind == "inferred" and not claim.get("assumptions"):
            errors.append(f"{prefix}.inferred claim requires assumptions")
        if not isinstance(claim.get("counter_evidence"), list):
            errors.append(f"{prefix}.counter_evidence must be an array")
        if kind == "observed":
            _refs(claim.get("source_refs", []), source_ids, prefix, "source_refs", errors)
        if causal_level == "mechanism_supported" and not claim.get("mechanism_evidence"):
            errors.append(f"{prefix}.mechanism_supported requires mechanism_evidence")
        if causal_level == "causally_identified" and not claim.get("identification_refs"):
            errors.append(f"{prefix}.causally_identified requires identification_refs")

    hypotheses = [item for item in _list(data.get("hypotheses")) if isinstance(item, dict)]
    _unique(hypotheses, "id", "portfolio.hypotheses", errors)
    for index, hypothesis in enumerate(hypotheses):
        prefix = f"portfolio.hypotheses[{index}]"
        _require(hypothesis, ("id", "statement", "falsified_if", "status"), prefix, errors)
        if str(hypothesis.get("status") or "") not in STATUSES:
            errors.append(f"{prefix}.status is not recognized: {hypothesis.get('status')!r}")
        _refs(hypothesis.get("evidence_refs", []), allowed_basis, prefix, "evidence_refs", errors,
              require_non_empty=False)

    boundaries = data.get("claim_boundaries")
    if not isinstance(boundaries, list) or not boundaries:
        errors.append("portfolio.claim_boundaries must be a non-empty array")
    links = data.get("links")
    if not isinstance(links, dict):
        errors.append("portfolio.links must be an object")
    else:
        for field in ("chain_ids", "product_repos"):
            if not isinstance(links.get(field), list):
                errors.append(f"portfolio.links.{field} must be an array")
    return errors


def portfolio_warnings(data: Any) -> list[str]:
    """Return soft warnings: missing links, thin evidence, incomplete charters or roadmap."""
    if not isinstance(data, dict):
        return []
    warnings: list[str] = []
    scope = data.get("portfolio_scope") if isinstance(data.get("portfolio_scope"), dict) else {}
    markets = [item for item in _list(data.get("markets")) if isinstance(item, dict)]
    products = [item for item in _list(data.get("products")) if isinstance(item, dict)]
    requirements = [item for item in _list(data.get("requirements")) if isinstance(item, dict)]
    capabilities = [item for item in _list(data.get("capabilities")) if isinstance(item, dict)]
    roadmap = [item for item in _list(data.get("roadmap")) if isinstance(item, dict)]
    decisions = [item for item in _list(data.get("decisions")) if isinstance(item, dict)]

    market_ids = _ids(markets, "market_id")
    product_ids = _ids(products, "product_id")
    for product in products:
        product_id = str(product.get("product_id"))
        if not product.get("market_ids"):
            warnings.append(f"{product_id} has no market; a product without a market cannot be prioritized")
        missing = [field for field in CHARTER_FIELDS if _missing(product.get(field))]
        if missing:
            warnings.append(f"{product_id} charter is missing: {', '.join(missing)}")
        if not any(str(item.get("product_id")) == product_id for item in requirements):
            warnings.append(f"{product_id} has no customer requirement")
    for market in markets:
        market_id = str(market.get("market_id"))
        if not any(market_id in _list(product.get("market_ids")) for product in products):
            warnings.append(f"{market_id} is not served by any product")
    for capability in capabilities:
        if capability.get("shared") and len(_list(capability.get("products"))) > 1:
            if not capability.get("evidence_refs"):
                warnings.append(f"shared capability {capability.get('capability_id')} has no evidence")
    for item in roadmap:
        if _missing(item.get("success_metric")):
            warnings.append(f"roadmap {item.get('item_id')} has no success metric")
    for decision in decisions:
        if not decision.get("evidence_refs"):
            warnings.append(f"decision {decision.get('decision_id')} has no evidence")
    if len(_list(scope.get("products"))) < 2:
        warnings.append("portfolio has fewer than 2 products; portfolio views are relative")
    if not _list((data.get("links") or {}).get("chain_ids")):
        warnings.append("links.chain_ids is empty; the portfolio is not linked to a decision chain")
    if not data.get("sources"):
        warnings.append("sources is empty; portfolio claims have no traceable source")
    return warnings


def derive_product_portfolio(data: dict[str, Any]) -> dict[str, Any]:
    """Compute deterministic portfolio views; the input is not mutated."""
    result = deepcopy(data)
    scope = result.get("portfolio_scope") if isinstance(result.get("portfolio_scope"), dict) else {}
    markets = [item for item in _list(result.get("markets")) if isinstance(item, dict)]
    products = [item for item in _list(result.get("products")) if isinstance(item, dict)]
    requirements = [item for item in _list(result.get("requirements")) if isinstance(item, dict)]
    capabilities = [item for item in _list(result.get("capabilities")) if isinstance(item, dict)]
    roadmap = [item for item in _list(result.get("roadmap")) if isinstance(item, dict)]
    decisions = [item for item in _list(result.get("decisions")) if isinstance(item, dict)]
    market_by_id = {str(item.get("market_id")): item for item in markets}
    product_by_id = {str(item.get("product_id")): item for item in products}

    derived: dict[str, Any] = {
        "counts": {
            "products": len(products),
            "markets": len(markets),
            "requirements": len(requirements),
            "capabilities": len(capabilities),
            "roadmap": len(roadmap),
            "decisions": len(decisions),
        },
        "portfolio_matrix": [],
        "shared_capabilities": [],
        "charter_gaps": [],
        "roadmap_by_horizon": [],
        "decision_summary": {},
        "warnings": portfolio_warnings(data),
    }

    for product in products:
        product_id = str(product.get("product_id"))
        derived["portfolio_matrix"].append(
            {
                "product_id": product_id,
                "product": product.get("name"),
                "stage": product.get("stage"),
                "markets": [
                    {"market_id": market_id, "name": market_by_id.get(str(market_id), {}).get("name")}
                    for market_id in _list(product.get("market_ids"))
                ],
                "requirement_count": sum(
                    1 for item in requirements if str(item.get("product_id")) == product_id
                ),
                "roadmap_count": sum(
                    1 for item in roadmap if str(item.get("product_id")) == product_id
                ),
            }
        )

    for capability in capabilities:
        if len(_list(capability.get("products"))) > 1:
            derived["shared_capabilities"].append(
                {
                    "capability_id": capability.get("capability_id"),
                    "name": capability.get("name"),
                    "products": capability.get("products"),
                    "maturity": capability.get("maturity"),
                }
            )

    for product in products:
        missing = [field for field in CHARTER_FIELDS if _missing(product.get(field))]
        derived["charter_gaps"].append(
            {
                "product_id": product.get("product_id"),
                "product": product.get("name"),
                "missing": missing,
                "complete": not missing,
            }
        )

    for horizon in ("0-3m", "3-6m", "6-12m", "12m+"):
        items = [
            {
                "item_id": item.get("item_id"),
                "product_id": item.get("product_id"),
                "product": product_by_id.get(str(item.get("product_id")), {}).get("name"),
                "initiative": item.get("initiative"),
                "success_metric": item.get("success_metric"),
                "investment": item.get("investment"),
                "status": item.get("status"),
            }
            for item in roadmap
            if str(item.get("horizon")) == horizon
        ]
        derived["roadmap_by_horizon"].append({"horizon": horizon, "items": items})

    summary: dict[str, int] = {}
    for decision in decisions:
        status = str(decision.get("status") or "unknown")
        summary[status] = summary.get(status, 0) + 1
    derived["decision_summary"] = summary
    result["derived"] = derived
    return result
