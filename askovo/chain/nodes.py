"""Explicit 7-node semantic descriptors for the Askovo product/business spine.

The spine is ``scene -> user -> pain -> need -> feature -> product -> business``.
``askovo.chain.schema`` owns the canonical tuple and status vocabularies; this
module exposes per-node semantic contracts, ordering helpers and editable field
type specs used by the chain editor, renderer and validator.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from askovo.chain.schema import (
    CHAIN_NODE_STATUSES,
    REASONING_NODE_LABELS,
    REASONING_NODES,
)


@dataclass(frozen=True)
class NodeSpec:
    """Semantic contract for one node in the seven-node reasoning spine."""

    name: str
    position: int
    label_zh: str
    question: str
    requires_commercial_evidence: bool = False
    requires_acceptance_evidence: bool = False
    required_fields: tuple[str, ...] = ("summary", "status")
    optional_fields: tuple[str, ...] = (
        "evidence_ids",
        "source_refs",
        "assumptions",
        "risks",
        "counter_evidence_ids",
    )


SEVEN_NODE_SPECS: dict[str, NodeSpec] = {
    "scene": NodeSpec(
        name="scene",
        position=1,
        label_zh=REASONING_NODE_LABELS["scene"],
        question="What real situation, trigger, and current workflow/workaround occurs?",
        required_fields=("summary", "status"),
        optional_fields=("trigger", "workflow", "workaround", "evidence_ids", "assumptions", "risks"),
    ),
    "user": NodeSpec(
        name="user",
        position=2,
        label_zh=REASONING_NODE_LABELS["user"],
        question="Who is the target actor, buyer/payer, and non-target boundary?",
        required_fields=("summary", "status"),
        optional_fields=("target_segment", "buyer_or_payer", "non_target", "evidence_ids", "assumptions", "risks"),
    ),
    "pain": NodeSpec(
        name="pain",
        position=3,
        label_zh=REASONING_NODE_LABELS["pain"],
        question="What concrete friction, failure cost, and frequency exist?",
        required_fields=("summary", "status"),
        optional_fields=("failure_cost", "frequency", "severity", "evidence_ids", "assumptions", "risks"),
    ),
    "need": NodeSpec(
        name="need",
        position=4,
        label_zh=REASONING_NODE_LABELS["need"],
        question="What core job, desired outcome, and success criterion must be met?",
        required_fields=("summary", "status"),
        optional_fields=("core_job", "success_criteria", "evidence_ids", "assumptions", "risks"),
    ),
    "feature": NodeSpec(
        name="feature",
        position=5,
        label_zh=REASONING_NODE_LABELS["feature"],
        question="What concrete capability hypothesis, trade-offs, and non-goals fit?",
        requires_acceptance_evidence=True,
        required_fields=("summary", "status"),
        optional_fields=("capability", "trade_offs", "non_goals", "evidence_ids", "assumptions", "risks"),
    ),
    "product": NodeSpec(
        name="product",
        position=6,
        label_zh=REASONING_NODE_LABELS["product"],
        question="What product positioning, form, packaging, and scope boundary apply?",
        requires_acceptance_evidence=True,
        required_fields=("summary", "status"),
        optional_fields=("positioning", "scope_boundary", "packaging", "evidence_ids", "assumptions", "risks"),
    ),
    "business": NodeSpec(
        name="business",
        position=7,
        label_zh=REASONING_NODE_LABELS["business"],
        question="What market estimate, pricing, unit economics, GTM channel, and kill criteria justify building?",
        requires_commercial_evidence=True,
        required_fields=("summary", "status"),
        optional_fields=(
            "market_estimate",
            "pricing",
            "unit_economics",
            "gtm_channel",
            "kill_criteria",
            "evidence_ids",
            "assumptions",
            "risks",
        ),
    ),
}

CHAIN_NODE_FIELD_TYPES = {
    "current_substitute": str, "friction_cost": str, "consequence": str,
    "desired_outcome": str, "measure": str, "capability": str, "form": str, "scope": str,
    "assumptions": list, "constraints": list, "alternatives_considered": list,
    "acceptance_conditions": list, "non_goals": list, "acceptance_criteria": list,
    "market_definition": str, "geographies": list, "time_window": str,
    "included_markets": list, "excluded_markets": list, "target_segment": str,
    "segments": list, "payer": str, "positioning": str,
    "competitive_alternatives": list, "pricing_hypothesis": dict,
    "dynamic_market": dict,
    "cost_drivers": list, "success_metrics": list, "revenue_model": dict,
    "gate": dict, "resource_commitment": str, "revisit_trigger": str,
}

CHAIN_FIELD_TYPES = {
    "title": str, "context_key": str, "demand_judgment_id": str,
    "next_test": dict, "counter_evidence_ids": list, "gaps": list,
    "alternative_explanations": list, "human_review": dict,
}


def get_node_spec(node_name: str) -> NodeSpec:
    """Return the semantic :class:`NodeSpec` for one of the seven chain nodes."""
    if node_name not in SEVEN_NODE_SPECS:
        raise KeyError(f"unknown reasoning node {node_name!r}; expected one of {REASONING_NODES}")
    return SEVEN_NODE_SPECS[node_name]


def node_order() -> tuple[str, ...]:
    """Return the canonical seven-node order."""
    return REASONING_NODES


def is_commercial_node(node_name: str) -> bool:
    return node_name in SEVEN_NODE_SPECS and SEVEN_NODE_SPECS[node_name].requires_commercial_evidence


def is_acceptance_node(node_name: str) -> bool:
    return node_name in SEVEN_NODE_SPECS and SEVEN_NODE_SPECS[node_name].requires_acceptance_evidence


def next_node(node_name: str) -> Optional[str]:
    if node_name not in REASONING_NODES:
        return None
    idx = REASONING_NODES.index(node_name)
    return REASONING_NODES[idx + 1] if idx + 1 < len(REASONING_NODES) else None


def prev_node(node_name: str) -> Optional[str]:
    if node_name not in REASONING_NODES:
        return None
    idx = REASONING_NODES.index(node_name)
    return REASONING_NODES[idx - 1] if idx > 0 else None


def validate_node_status(status: str) -> bool:
    return status in CHAIN_NODE_STATUSES
