"""Askovo package module: ``askovo.chain.validator``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import json

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import role_catalog  # noqa: E402
import sure_engine  # noqa: E402

from askovo.audit.models import Audit, LEVELS, _is_missing, _load_json
from askovo.chain.schema import CHAIN_NODE_STATUSES


def _check_product_reasoning(
    audit: Audit,
    paths: dict[str, Path],
    study: dict[str, Any] | None,
    evidence_by_id: dict[str, dict[str, Any]],
    judgments: list[Any],
    design_only: bool = False,
) -> None:
    """Check the product spine without pretending that evidence proves an inference."""
    stage = "design" if design_only else "decision"
    configured = isinstance(study, dict) and isinstance(study.get("product_reasoning"), dict)
    if not paths["reasoning"].is_file():
        if configured:
            audit.add(
                "product_reasoning",
                "fail",
                "missing 04-findings/product-reasoning.json",
                stage,
            )
        else:
            audit.add(
                "product_reasoning",
                "pass",
                "legacy study without a product-reasoning contract; run `askovo chain STUDY` to adopt one",
                stage,
            )
        return
    try:
        data = _load_json(paths["reasoning"])
    except (OSError, json.JSONDecodeError) as exc:
        audit.add("product_reasoning", "fail", f"cannot parse product reasoning: {exc}", stage)
        return
    if not isinstance(data, dict):
        audit.add("product_reasoning", "fail", "product reasoning must be an object", stage)
        return
    audit.metrics["product_reasoning"] = sure_engine.product_reasoning_summary(data)
    errors: list[str] = []
    flow_value = data.get("flow")
    allowed_flows = (list(sure_engine.LEGACY_REASONING_NODES), list(sure_engine.REASONING_NODES))
    if flow_value not in allowed_flows:
        errors.append("flow must be the legacy six-node or current seven-node chain ending in business")
        required_nodes = sure_engine.REASONING_NODES
    else:
        required_nodes = tuple(flow_value)
    chains = data.get("chains")
    if not isinstance(chains, list) or not chains:
        audit.add("product_reasoning", "fail", "chains must be a non-empty array", stage)
        return

    node_statuses = set(CHAIN_NODE_STATUSES)
    chain_statuses = {"draft", "hypothesis", "needs-validation", "decided", "rejected", "deprioritized"}
    allowed_confidence = {"very-low", "low", "medium", "high"}
    judgment_by_id = {
        str(item.get("id")): item for item in judgments if isinstance(item, dict) and item.get("id")
    }
    require_counter = bool(
        (study or {}).get("quality_gates", {}).get("require_counter_evidence_for_validated", True)
    )
    seen_chain_ids: set[str] = set()
    all_chain_ids = {
        str(item.get("id")) for item in chains if isinstance(item, dict) and item.get("id")
    }
    referrable_nodes = set(sure_engine.REASONING_NODES) | set(sure_engine.LEGACY_REASONING_NODES)

    def _unresolved_ref(value: object, prefix: str) -> str | None:
        """Return an error message when a CHAIN.node reference does not resolve."""
        text = str(value or "").strip()
        target_chain, separator, target_node = text.partition(".")
        if not separator or target_chain not in all_chain_ids or target_node not in referrable_nodes:
            return f"{prefix} references unresolved node {text!r} (expected CHAIN_ID.node)"
        return None

    linked_judgment_ids: list[str] = []
    for index, chain in enumerate(chains, start=1):
        if not isinstance(chain, dict):
            errors.append(f"chain {index} must be an object")
            continue
        chain_id = str(chain.get("id") or f"chain-{index}")
        if chain_id in seen_chain_ids:
            errors.append(f"{chain_id} duplicates a chain id")
        seen_chain_ids.add(chain_id)
        for field_name in ("id", "title", "status", "confidence", "next_test"):
            if _is_missing(chain.get(field_name)):
                errors.append(f"{chain_id} missing {field_name}")
        if chain.get("status") not in chain_statuses:
            errors.append(f"{chain_id} has invalid status {chain.get('status')}")
        if chain.get("confidence") not in allowed_confidence:
            errors.append(f"{chain_id} has invalid confidence {chain.get('confidence')}")
        for field_name in ("alternative_explanations", "counter_evidence_ids", "gaps"):
            if not isinstance(chain.get(field_name), list):
                errors.append(f"{chain_id}.{field_name} must be an array")
        if "human_review" in chain and not isinstance(chain.get("human_review"), dict):
            errors.append(f"{chain_id}.human_review must be an object")
        prioritization = chain.get("prioritization", {})
        if not isinstance(prioritization, dict):
            errors.append(f"{chain_id}.prioritization must be an object")
            prioritization = {}
        if chain.get("status") == "decided" and "business" in required_nodes:
            for field_name in ("method", "owner", "rationale"):
                if _is_missing(prioritization.get(field_name)):
                    errors.append(f"{chain_id}.prioritization decided requires {field_name}")
        if "change_log" in chain:
            if not isinstance(chain.get("change_log"), list):
                errors.append(f"{chain_id}.change_log must be an array")
            else:
                for entry in chain.get("change_log", []):
                    if not isinstance(entry, dict):
                        errors.append(f"{chain_id}.change_log entries must be objects")
                        continue
                    for field_name in ("id", "impact", "decision", "projection_sync"):
                        if _is_missing(entry.get(field_name)):
                            errors.append(f"{chain_id}.change_log requires {field_name}")
                    affected = entry.get("affected_refs")
                    if isinstance(affected, list):
                        for ref in affected:
                            problem = _unresolved_ref(ref, f"{chain_id}.change_log[{entry.get('id')}]")
                            if problem:
                                errors.append(problem)
        states = chain.get("supporting_states", {})
        if not isinstance(states, dict):
            errors.append(f"{chain_id}.supporting_states must be an object")
            states = {}
        state_rules = {
            "delivery": ({"unplanned", "in-progress", "release-ready", "rolling-out", "paused", "rolled-back"}, "release_plan_ref"),
            "outcome": ({"unmeasured", "observing", "positive-observed", "no-effect", "negative", "inconclusive"}, "metric_refs"),
            "causal": ({"not-claimed", "supported", "refuted", "inconclusive"}, "experiment_refs"),
        }
        for state_name, (allowed, reference_field) in state_rules.items():
            value = states.get(state_name, {})
            if not isinstance(value, dict):
                errors.append(f"{chain_id}.supporting_states.{state_name} must be an object")
                continue
            status = str(value.get("status") or "")
            if status and status not in allowed:
                errors.append(f"{chain_id}.{state_name} has invalid supporting status {status}")
            needs_reference = (
                state_name == "delivery" and status in {"release-ready", "rolling-out", "paused", "rolled-back"}
            ) or (
                state_name == "outcome" and status not in {"", "unmeasured"}
            ) or (
                state_name == "causal" and status in {"supported", "refuted"}
            )
            reference = value.get(reference_field)
            if needs_reference and _is_missing(reference):
                errors.append(f"{chain_id}.{state_name}.{status} requires {reference_field}")
        nodes = chain.get("nodes")
        if not isinstance(nodes, dict):
            errors.append(f"{chain_id}.nodes must be an object")
            continue

        all_references: set[str] = set()
        node_references: dict[str, set[str]] = {}
        any_validated_node = False
        for node_name in required_nodes:
            node = nodes.get(node_name)
            prefix = f"{chain_id}.{node_name}"
            if not isinstance(node, dict):
                errors.append(f"{prefix} must be an object")
                continue
            for field_name in ("statement", "rationale", "status"):
                if _is_missing(node.get(field_name)):
                    errors.append(f"{prefix} missing {field_name}")
            if node.get("status") not in node_statuses:
                errors.append(f"{prefix} has invalid status {node.get('status')}")
            for field_name in ("evidence_ids", "assumptions"):
                if not isinstance(node.get(field_name), list):
                    errors.append(f"{prefix}.{field_name} must be an array")
            if node_name == "feature" and "capabilities" in node:
                capabilities = node.get("capabilities")
                if not isinstance(capabilities, list):
                    errors.append(f"{prefix}.capabilities must be an array")
                else:
                    for cap_index, capability in enumerate(capabilities):
                        if not isinstance(capability, dict):
                            errors.append(f"{prefix}.capabilities[{cap_index}] must be an object")
                            continue
                        for field_name in ("name", "what", "solves"):
                            if _is_missing(capability.get(field_name)):
                                errors.append(f"{prefix}.capabilities[{cap_index}] missing {field_name}")
                        proof = capability.get("proof")
                        if proof is not None and not isinstance(proof, str):
                            errors.append(f"{prefix}.capabilities[{cap_index}].proof must be a string")
            evidence_ids = node.get("evidence_ids") if isinstance(node.get("evidence_ids"), list) else []
            node_references[node_name] = {str(value) for value in evidence_ids}
            all_references.update(node_references[node_name])
            if node.get("status") != "validated":
                continue
            any_validated_node = True
            detail_fields = {
                "scene": ("trigger", "environment", "task_context"),
                "user": ("role", "state", "decision_role"),
                "pain": ("current_substitute", "friction_cost", "consequence"),
                "need": ("desired_outcome", "measure"),
                "feature": ("capability",),
                "product": ("form", "scope"),
                "business": ("market_definition", "geographies", "time_window", "target_segment", "payer", "positioning", "revenue_model", "pricing_hypothesis"),
            }[node_name]
            for field_name in detail_fields:
                if _is_missing(node.get(field_name)):
                    errors.append(f"{prefix} validated requires {field_name}")
            array_details = {
                "need": ("constraints",),
                "feature": ("acceptance_conditions", "alternatives_considered"),
                "product": ("non_goals", "acceptance_criteria"),
                "business": ("geographies", "segments", "pricing", "channels", "competitive_alternatives", "cost_drivers", "unit_economics_inputs", "success_metrics", "non_goals"),
            }.get(node_name, ())
            for field_name in array_details:
                if not isinstance(node.get(field_name), list):
                    errors.append(f"{prefix}.{field_name} must be an array")
                elif node_name != "need" and not node.get(field_name):
                    errors.append(f"{prefix} validated requires non-empty {field_name}")
            if node_name == "business":
                gate = node.get("gate")
                if not isinstance(gate, dict):
                    errors.append(f"{prefix}.gate must be an object")
                else:
                    for field_name in ("stage", "decision", "owner", "resource_commitment", "revisit_trigger"):
                        if _is_missing(gate.get(field_name)):
                            errors.append(f"{prefix}.gate requires {field_name}")
                for segment in node.get("segments", []):
                    if not isinstance(segment, dict):
                        errors.append(f"{prefix}.segments entries must be objects")
                        continue
                    for field_name in ("id", "criteria", "user_refs", "payer", "evidence_ids"):
                        if field_name not in segment or _is_missing(segment[field_name]):
                            errors.append(f"{prefix}.segments requires {field_name}")
                    segment_refs = segment.get("user_refs")
                    if isinstance(segment_refs, list):
                        for ref in segment_refs:
                            problem = _unresolved_ref(ref, f"{prefix}.segments[{segment.get('id')}]")
                            if problem:
                                errors.append(problem)
                for price in node.get("pricing", []):
                    if not isinstance(price, dict):
                        errors.append(f"{prefix}.pricing entries must be objects")
                        continue
                    for field_name in ("model", "evidence_type", "evidence_ids"):
                        if field_name not in price or _is_missing(price[field_name]):
                            errors.append(f"{prefix}.pricing requires {field_name}")
                for input_item in node.get("unit_economics_inputs", []):
                    if not isinstance(input_item, dict):
                        errors.append(f"{prefix}.unit_economics_inputs entries must be objects")
                        continue
                    for field_name in ("metric", "status"):
                        if _is_missing(input_item.get(field_name)):
                            errors.append(f"{prefix}.unit_economics_inputs requires {field_name}")
                    if not _is_missing(input_item.get("value")) and (
                        _is_missing(input_item.get("unit")) or _is_missing(input_item.get("source_ref"))
                    ):
                        errors.append(f"{prefix}.unit_economics_inputs requires unit and source_ref when value is present")
                for metric in node.get("success_metrics", []):
                    if not isinstance(metric, dict):
                        errors.append(f"{prefix}.success_metrics entries must be objects")
                        continue
                    for field_name in ("metric_id", "definition", "denominator", "window", "guardrail"):
                        if _is_missing(metric.get(field_name)):
                            errors.append(f"{prefix}.success_metrics requires {field_name}")
                estimates = node.get("market_estimates", [])
                if not isinstance(estimates, list):
                    errors.append(f"{prefix}.market_estimates must be an array")
                else:
                    for estimate in estimates:
                        if not isinstance(estimate, dict):
                            errors.append(f"{prefix}.market_estimates entries must be objects")
                            continue
                        for field_name in ("metric", "population_definition", "time_window", "unit", "method", "assumptions"):
                            if field_name not in estimate or _is_missing(estimate[field_name]):
                                errors.append(f"{prefix}.market_estimates requires {field_name}")
                        if not _is_missing(estimate.get("value")):
                            if _is_missing(estimate.get("source_ref")):
                                errors.append(f"{prefix}.market_estimates with a value requires source_ref")
                            if _is_missing(estimate.get("formula")):
                                errors.append(f"{prefix}.market_estimates with a value requires formula")
                dynamic_market = node.get("dynamic_market")
                if dynamic_market is not None:
                    if not isinstance(dynamic_market, dict):
                        errors.append(f"{prefix}.dynamic_market must be an object")
                    else:
                        for field_name in ("ref", "claim_ids", "status"):
                            if _is_missing(dynamic_market.get(field_name)):
                                errors.append(f"{prefix}.dynamic_market requires {field_name}")
                        if not isinstance(dynamic_market.get("claim_ids"), list):
                            errors.append(f"{prefix}.dynamic_market.claim_ids must be an array")
                        status = str(dynamic_market.get("status") or "")
                        if status and status not in {"hypothesis", "supported", "contradicted"}:
                            errors.append(f"{prefix}.dynamic_market has invalid status {status}")
                        ref = str(dynamic_market.get("ref") or "")
                        if ref:
                            ref_path = Path(ref)
                            if ref_path.is_absolute() or ".." in ref_path.parts:
                                errors.append(f"{prefix}.dynamic_market ref must be a study-relative path")
                            else:
                                market_path = paths["study"].parent / ref_path
                                if not market_path.is_file():
                                    errors.append(f"{prefix}.dynamic_market ref does not exist: {ref}")
                                else:
                                    try:
                                        market_data = json.loads(market_path.read_text(encoding="utf-8"))
                                        claim_ids = {
                                            str(item.get("id"))
                                            for item in market_data.get("claims", [])
                                            if isinstance(item, dict) and item.get("id")
                                        }
                                        for claim_id in dynamic_market.get("claim_ids") or []:
                                            if str(claim_id) not in claim_ids:
                                                errors.append(
                                                    f"{prefix}.dynamic_market claim_ids references unknown claim {claim_id!r}"
                                                )
                                    except (OSError, json.JSONDecodeError) as exc:
                                        errors.append(f"{prefix}.dynamic_market cannot read ref: {exc}")
            if design_only:
                continue
            accepted_levels = {
                "scene": LEVELS - {"E4-"},
                "user": LEVELS - {"E4-"},
                "pain": {"E1", "E2"},
                "need": {"E1", "E2"},
                "feature": {"E3"},
                "product": {"E3"},
                "business": {"E4+", "E5"},
            }[node_name]
            observed_levels = {
                str(evidence_by_id[str(value)].get("evidence_level"))
                for value in evidence_ids
                if str(value) in evidence_by_id
            }
            if not observed_levels.intersection(accepted_levels):
                errors.append(
                    f"{prefix} validated lacks direct evidence at {', '.join(sorted(accepted_levels))}; "
                    "a rationale is still required and is not proved by evidence volume"
                )
            elif node_name == "need" and "E2" not in observed_levels:
                errors.append(
                    f"{prefix} validated need requires at least one E2 observed-behavior evidence "
                    "(substitute, workaround, or failure); stated pain alone (E1) stays needs-validation"
                )

        # Nested business evidence is still evidence. A segment/pricing line and
        # a change-log rationale may not cite an unknown record or a record from
        # another context just because they are one level below the node.
        # This is schema-aware: metric_refs/release_plan_ref/experiment_refs are
        # external references, not evidence ids, so they are deliberately excluded.
        segment_refs: set[str] = set()
        pricing_refs: set[str] = set()
        business_node = nodes.get("business") if isinstance(nodes.get("business"), dict) else {}
        for field_name, target_set in (("segments", segment_refs), ("pricing", pricing_refs)):
            entries = business_node.get(field_name) if isinstance(business_node, dict) else []
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                ids = entry.get("evidence_ids", [])
                if not isinstance(ids, list):
                    errors.append(f"{chain_id}.business.{field_name}[].evidence_ids must be an array")
                    continue
                target_set.update(str(value) for value in ids if str(value).strip())
        nested_business_refs = segment_refs | pricing_refs
        nested_change_refs: set[str] = set()
        for entry in chain.get("change_log", []) if isinstance(chain.get("change_log"), list) else []:
            if not isinstance(entry, dict):
                continue
            ids = entry.get("reason_evidence_ids", [])
            if not isinstance(ids, list):
                errors.append(f"{chain_id}.change_log[{entry.get('id')}].reason_evidence_ids must be an array")
                continue
            nested_change_refs.update(str(value) for value in ids if str(value).strip())
        all_references.update(nested_business_refs)
        all_references.update(nested_change_refs)

        counter_ids = chain.get("counter_evidence_ids") if isinstance(chain.get("counter_evidence_ids"), list) else []
        all_references.update(str(value) for value in counter_ids)
        context_key = str(chain.get("context_key") or "").strip()
        if (chain.get("status") == "decided" or any_validated_node or all_references) and not context_key:
            errors.append(f"{chain_id} evidence-backed or decided chains require context_key")
        if not design_only:
            unknown = sorted(value for value in all_references if value not in evidence_by_id)
            if unknown:
                errors.append(f"{chain_id} references unknown evidence: " + ", ".join(unknown))
            if context_key and (chain.get("status") == "decided" or any_validated_node):
                mismatched = sorted(
                    value for value in all_references
                    if value in evidence_by_id
                    and str(evidence_by_id[value].get("context_key") or "").strip() != context_key
                )
                if mismatched:
                    errors.append(f"{chain_id} has evidence from another context_key: " + ", ".join(mismatched))

            judgment_id = str(chain.get("demand_judgment_id") or "").strip()
            judgment = judgment_by_id.get(judgment_id)
            if judgment_id:
                linked_judgment_ids.append(judgment_id)
            if judgment is None:
                if judgment_id or all_references or chain.get("status") == "decided":
                    errors.append(f"{chain_id} must link an existing demand_judgment_id before citing evidence")
            else:
                if context_key and str(judgment.get("context_key") or "").strip() != context_key:
                    errors.append(f"{chain_id} and linked demand judgment have different context_key values")
                allowed_by_node = {
                    "scene": set(judgment.get("problem_evidence_ids", [])) | set(judgment.get("counter_evidence_ids", [])),
                    "user": set(judgment.get("problem_evidence_ids", [])) | set(judgment.get("counter_evidence_ids", [])),
                    "pain": set(judgment.get("problem_evidence_ids", [])) | set(judgment.get("counter_evidence_ids", [])),
                    "need": set(judgment.get("problem_evidence_ids", [])) | set(judgment.get("counter_evidence_ids", [])),
                    "feature": set(judgment.get("solution_evidence_ids", [])) | set(judgment.get("counter_evidence_ids", [])),
                    "product": set(judgment.get("solution_evidence_ids", []))
                    | set(judgment.get("commercial_evidence_ids", []))
                    | set(judgment.get("counter_evidence_ids", [])),
                    "business": set(judgment.get("commercial_evidence_ids", []))
                    | set(judgment.get("counter_evidence_ids", [])),
                }
                registered_classes: dict[str, set[str]] = {}
                for class_name in (
                    "problem_evidence_ids",
                    "solution_evidence_ids",
                    "commercial_evidence_ids",
                    "counter_evidence_ids",
                ):
                    for value in judgment.get(class_name, []):
                        registered_classes.setdefault(str(value), set()).add(class_name)
                accepted_classes = {
                    "scene": ("problem_evidence_ids", "counter_evidence_ids"),
                    "user": ("problem_evidence_ids", "counter_evidence_ids"),
                    "pain": ("problem_evidence_ids", "counter_evidence_ids"),
                    "need": ("problem_evidence_ids", "counter_evidence_ids"),
                    "feature": ("solution_evidence_ids", "counter_evidence_ids"),
                    "product": ("solution_evidence_ids", "commercial_evidence_ids", "counter_evidence_ids"),
                    "business": ("commercial_evidence_ids", "counter_evidence_ids"),
                }
                for node_name, references in node_references.items():
                    escaped = sorted(references - {str(value) for value in allowed_by_node[node_name]})
                    if escaped:
                        misplaced = []
                        unknown = []
                        for ref in escaped:
                            classes = sorted(registered_classes.get(ref, ()))
                            if classes:
                                misplaced.append(f"{ref} (registered in {', '.join(classes)})")
                            else:
                                unknown.append(ref)
                        detail = f"{chain_id}.{node_name} evidence is not registered in the classes this node accepts ({', '.join(accepted_classes[node_name])}): "
                        detail += ", ".join(misplaced + unknown)
                        if misplaced:
                            detail += "; move the ids to the matching evidence class in demand-judgments.json"
                        else:
                            detail += "; register them in the linked demand judgment first"
                        errors.append(detail)
                segment_allowed = (
                    {str(value) for value in allowed_by_node["scene"]}
                    | {str(value) for value in allowed_by_node["business"]}
                )
                escaped_segments = sorted(segment_refs - segment_allowed)
                if escaped_segments:
                    errors.append(
                        f"{chain_id}.business.segments evidence is not registered in the linked demand judgment: "
                        + ", ".join(escaped_segments)
                    )
                pricing_allowed = (
                    {str(value) for value in allowed_by_node["feature"]}
                    | {str(value) for value in allowed_by_node["business"]}
                )
                escaped_pricing = sorted(pricing_refs - pricing_allowed)
                if escaped_pricing:
                    errors.append(
                        f"{chain_id}.business.pricing evidence is not registered in the linked demand judgment: "
                        + ", ".join(escaped_pricing)
                    )
                change_allowed = {
                    str(value)
                    for group in (
                        "problem_evidence_ids", "solution_evidence_ids",
                        "commercial_evidence_ids", "counter_evidence_ids",
                    )
                    for value in (judgment.get(group) or [])
                }
                escaped_change = sorted(nested_change_refs - change_allowed)
                if escaped_change:
                    errors.append(
                        f"{chain_id}.change_log reason_evidence_ids is not registered in the linked demand judgment: "
                        + ", ".join(escaped_change)
                    )
                unregistered_counter = sorted(
                    {str(value) for value in counter_ids} - {str(value) for value in judgment.get("counter_evidence_ids", [])}
                )
                if unregistered_counter:
                    errors.append(f"{chain_id} counter-evidence is not registered in the demand judgment: " + ", ".join(unregistered_counter))
                if chain.get("status") == "decided" and judgment.get("status") != "validated":
                    errors.append(f"{chain_id} decided requires a validated linked demand judgment")

        if chain.get("status") == "decided":
            non_validated = [
                node_name for node_name in required_nodes
                if not isinstance(nodes.get(node_name), dict)
                or nodes[node_name].get("status") != "validated"
            ]
            if non_validated:
                errors.append(f"{chain_id} decided has non-validated nodes: " + ", ".join(non_validated))
            if not chain.get("alternative_explanations"):
                errors.append(f"{chain_id} decided requires at least one alternative explanation")
            if require_counter and not counter_ids:
                errors.append(f"{chain_id} decided lacks counter-evidence")

    if not design_only:
        duplicates = sorted({value for value in linked_judgment_ids if linked_judgment_ids.count(value) > 1})
        if duplicates:
            errors.append("demand judgments linked by more than one product chain: " + ", ".join(duplicates))
        if configured:
            missing_chains = sorted(set(judgment_by_id) - set(linked_judgment_ids))
            if missing_chains:
                errors.append("demand judgments missing a product chain: " + ", ".join(missing_chains))

    audit.add(
        "product_reasoning",
        "fail" if errors else "pass",
        "; ".join(errors)
        if errors
        else f"{len(chains)} product chain(s) make every node and inference rationale explicit",
        stage,
    )

    if not design_only and "business" in required_nodes:
        psm_report_path = paths["study"].parent / "06-report" / "pricing-psm.md"
        if psm_report_path.is_file():
            anchored = False
            for chain_item in chains if isinstance(chains, list) else []:
                if not isinstance(chain_item, dict):
                    continue
                node_map = chain_item.get("nodes") if isinstance(chain_item.get("nodes"), dict) else {}
                business_node = node_map.get("business") if isinstance(node_map.get("business"), dict) else {}
                pricing_entries = business_node.get("pricing") if isinstance(business_node.get("pricing"), list) else []
                for price in pricing_entries:
                    if not isinstance(price, dict):
                        continue
                    if "psm" in str(price.get("evidence_type", "")).casefold():
                        anchored = True
                        break
                    price_evidence = price.get("evidence_ids") if isinstance(price.get("evidence_ids"), list) else []
                    if any(
                        str(evidence_by_id.get(str(evidence_id), {}).get("evidence_level")) == "E4-"
                        for evidence_id in price_evidence
                    ):
                        anchored = True
                        break
                if anchored:
                    break
            if not anchored:
                audit.add(
                    "pricing_psm_link",
                    "warn",
                    "06-report/pricing-psm.md exists but no business.pricing entry cites PSM or stated-intent (E4-) evidence; "
                    "write the findings back into business.pricing with a registered E4- record or drop the orphan report",
                    stage,
                )

        economics_findings: list[str] = []
        for chain_item in chains if isinstance(chains, list) else []:
            if not isinstance(chain_item, dict):
                continue
            node_map = chain_item.get("nodes") if isinstance(chain_item.get("nodes"), dict) else {}
            business_node = node_map.get("business") if isinstance(node_map.get("business"), dict) else {}
            if not business_node:
                continue
            validation = sure_engine.validate_unit_economics(business_node)
            if validation.get("status") != "mismatch":
                continue
            chain_id = str(chain_item.get("id") or "chain")
            for mismatch in validation.get("mismatches") or []:
                economics_findings.append(
                    f"{chain_id} · {mismatch.get('metric')}：应为 {mismatch.get('expected')}，"
                    f"声明 {mismatch.get('actual')}，差 {mismatch.get('delta')}"
                )
        if economics_findings:
            audit.add(
                "unit_economics",
                "warn",
                "；".join(economics_findings[:5]),
                stage,
            )


def _check_role_workplan(audit: Audit, root: Path, stage: str) -> None:
    path = root / "01-sources" / "role-workbench" / "workplan.json"
    if not path.is_file():
        return
    try:
        workplan = json.loads(path.read_text(encoding="utf-8"))
        reasoning = json.loads((root / "04-findings" / "product-reasoning.json").read_text(encoding="utf-8"))
        errors = role_catalog.validate_workplan(workplan, reasoning)
    except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
        errors = [f"{type(exc).__name__}: {exc}"]
    if errors:
        for error in errors[:10]:
            audit.add("role_workplan", "fail", error, stage)
    else:
        audit.add("role_workplan", "pass", "role catalog hashes, references, chain targets and work status are valid", stage)


def _check_product_portfolio(audit: Audit, root: Path, stage: str) -> None:
    """Validate the optional IPD product-portfolio artifact and its decision link."""
    path = root / "04-findings" / "product-portfolio.json"
    if not path.is_file():
        return
    from askovo.portfolio.product_portfolio import validate_product_portfolio, portfolio_warnings

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        audit.add("product_portfolio", "fail", f"cannot parse product portfolio: {exc}", stage)
        return
    errors = validate_product_portfolio(data)
    warnings = portfolio_warnings(data)
    if errors:
        audit.add("product_portfolio", "fail", "; ".join(errors[:10]), stage)
    elif warnings:
        audit.add("product_portfolio", "warn", "; ".join(warnings[:10]), stage)
    else:
        audit.add("product_portfolio", "pass", "product portfolio artifact is structurally valid", stage)

    report = root / "06-report" / "product-portfolio.md"
    if report.is_file() and not (data.get("links") or {}).get("chain_ids"):
        audit.add(
            "product_portfolio_link",
            "warn",
            "06-report/product-portfolio.md exists but the artifact has no links.chain_ids; "
            "link the portfolio to a decision chain or remove the orphan report",
            stage,
        )


def _check_dynamic_market(audit: Audit, root: Path, stage: str) -> None:
    """Validate the optional study-level dynamic-market artifact and its chain link."""
    path = root / "04-findings" / "dynamic-market.json"
    if not path.is_file():
        return
    from askovo.market.dynamic_market import validate_dynamic_market
    from askovo.market.dynamic_market_derive import dynamic_market_warnings

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        audit.add("dynamic_market", "fail", f"cannot parse dynamic market: {exc}", stage)
        return
    errors = validate_dynamic_market(data)
    warnings = dynamic_market_warnings(data)
    if errors:
        audit.add("dynamic_market", "fail", "; ".join(errors[:10]), stage)
    elif warnings:
        audit.add("dynamic_market", "warn", "; ".join(warnings[:10]), stage)
    else:
        audit.add("dynamic_market", "pass", "dynamic market artifact is structurally valid", stage)

    report = root / "06-report" / "dynamic-market.md"
    if not report.is_file():
        return
    linked = False
    reasoning_path = root / "04-findings" / "product-reasoning.json"
    if reasoning_path.is_file():
        try:
            reasoning = json.loads(reasoning_path.read_text(encoding="utf-8"))
            for chain in reasoning.get("chains", []):
                if not isinstance(chain, dict):
                    continue
                nodes = chain.get("nodes") if isinstance(chain.get("nodes"), dict) else {}
                business = nodes.get("business") if isinstance(nodes.get("business"), dict) else {}
                reference = business.get("dynamic_market")
                if isinstance(reference, dict) and reference.get("ref"):
                    linked = True
                    break
        except (OSError, json.JSONDecodeError):
            linked = False
    if not linked:
        audit.add(
            "dynamic_market_link",
            "warn",
            "06-report/dynamic-market.md exists but no business.dynamic_market.ref points to the artifact; "
            "write the findings back into the business node or remove the orphan report",
            stage,
        )
