# Source fragment 3 of askovo.py; executed by the facade.
from __future__ import annotations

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

    node_statuses = {"hypothesis", "needs-validation", "validated", "rejected", "deprioritized"}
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
def audit_study(root: Path, stage: str) -> Audit:
    root = root.resolve()
    audit = Audit(root, stage)
    if not root.is_dir():
        # A missing directory is a path error, not a study finding: say so
        # instead of reporting "missing study.json" for a study that cannot
        # exist at that path.
        audit.add(
            "study_contract",
            "fail",
            f"study directory not found: {root}; pass the study workspace path created by `askovo do`",
            "design",
        )
        return audit
    paths = _study_paths(root)
    study = _check_design(audit, paths)
    if stage == "design":
        _check_product_reasoning(audit, paths, study, {}, [], design_only=True)
        return audit
    _, evidence_by_id = _check_evidence(audit, paths, study)
    if stage == "evidence":
        return audit
    judgments = _check_decisions(audit, paths, study, evidence_by_id)
    _check_product_reasoning(audit, paths, study, evidence_by_id, judgments)
    _check_role_workplan(audit, root, stage)
    return audit
def _design_gate_failure(study_dir: Path) -> dict[str, Any] | None:
    audit = audit_study(study_dir, "design")
    if audit.status == "pass":
        return None
    return {
        "status": "design_gate_failed",
        "requested_stage": "design",
        "checks": [item.as_dict() for item in audit.findings],
        "next_step": "complete the design contract, then run: askovo check STUDY --stage design",
    }
def command_research(args: argparse.Namespace) -> int:
    """Plan, explicitly authorize and execute a bounded research action list."""
    try:
        study_dir = Path(args.study_dir).resolve()
        if args.action == "plan":
            if not args.actions:
                raise research_run.ResearchRunError("research plan requires --actions FILE")
            state = research_run.prepare(study_dir, Path(args.actions), reset=args.reset)
            print(json.dumps(state, ensure_ascii=False, indent=2))
            return 0
        if args.action == "authorize":
            state = research_run.authorize(study_dir, by=args.by)
            print(json.dumps({"status": "authorized",
                              "authorization": state.get("authorization"),
                              "run_id": state.get("run_id")}, ensure_ascii=False, indent=2))
            return 0
        if args.action == "status":
            print(json.dumps(research_run.status(study_dir), ensure_ascii=False, indent=2))
            return 0
        if args.action != "run":
            raise research_run.ResearchRunError("unknown research action: %s" % args.action)
        if args.actions:
            research_run.prepare(study_dir, Path(args.actions), reset=args.reset)
        state = research_run.load_state(study_dir)
        if args.authorize:
            state = research_run.authorize(study_dir, by=args.by)
        if not state.get("authorization"):
            raise research_run.ResearchRunError(
                "research actions are not authorized; run `askovo research authorize STUDY --by NAME` "
                "or pass --authorize")
        failure = _design_gate_failure(study_dir)
        if failure is not None:
            print(json.dumps(failure, ensure_ascii=False, indent=2))
            return 1
        result = research_run.run(
            study_dir, max_steps=args.max_steps, analyze=args.analyze)
        summary = research_run.status(study_dir)
        payload = {"status": summary["status"], "run_id": summary["run_id"],
                   "counts": summary["counts"], "budget": summary["budget"],
                   "analysis": result.get("analysis") is not None}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 3 if summary["status"] == "blocked" else 0
    except research_run.ResearchRunError as exc:
        print(json.dumps({"status": "error", "reason": str(exc)},
                         ensure_ascii=False, indent=2))
        message = str(exc).lower()
        return 4 if ("not authorized" in message or "authorization" in message) else 2
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" %
                          (type(exc).__name__, exc)}, ensure_ascii=False, indent=2))
        return 2
def command_loop(args: argparse.Namespace) -> int:
    """Detect gaps, plan and run bounded research rounds inside an authorized envelope."""
    try:
        study_dir = Path(args.study_dir).resolve()
        if args.action == "plan":
            state = research_loop.plan(
                study_dir,
                max_rounds=args.max_rounds,
                max_actions_per_round=args.max_actions,
                max_records_total=args.max_records,
                reset=args.reset,
            )
            print(json.dumps({
                "status": state["status"],
                "loop_id": state["loop_id"],
                "envelope": state["envelope"],
                "sources": state["sources"],
                "research_mode": state.get("research_mode") or {},
                "gaps": research_loop.gap_counts(state["gaps"]),
                "next_best_actions": research_loop.next_best_actions(state["gaps"]),
                "external_validation_tasks": state.get("external_validation_tasks") or [],
                "state_path": str(research_loop.state_path(study_dir)),
            }, ensure_ascii=False, indent=2))
            return 0
        if args.action == "authorize":
            state = research_loop.authorize(study_dir, by=args.by)
            print(json.dumps({"status": "authorized",
                              "authorization": state.get("authorization"),
                              "loop_id": state.get("loop_id")}, ensure_ascii=False, indent=2))
            return 0
        if args.action == "status":
            print(json.dumps(research_loop.status(study_dir), ensure_ascii=False, indent=2))
            return 0
        if args.action == "report":
            result = research_loop.report(study_dir)
            print(json.dumps({key: value for key, value in result.items() if key != "markdown"},
                             ensure_ascii=False, indent=2))
            return 0
        if args.action == "assess":
            result = research_loop.assess(
                study_dir,
                gap_key=args.gap,
                verdict=args.verdict,
                by=args.by,
                reason=args.reason or "",
                evidence_ids=args.evidence or [],
                hypothesis_id=args.hypothesis or "",
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "strategy":
            planning = getattr(args, "planning", None)
            if getattr(args, "file", ""):
                planning = json.loads(Path(args.file).read_text(encoding="utf-8"))
            print(json.dumps(research_loop.strategy(study_dir, planning), ensure_ascii=False, indent=2))
            return 0
        if args.action == "advise":
            print(json.dumps(research_loop.advise(study_dir), ensure_ascii=False, indent=2))
            return 0
        if args.action == "map":
            if not args.file:
                raise research_loop.LoopError("map requires --file with a mappings JSON")
            document = json.loads(Path(args.file).read_text(encoding="utf-8"))
            items = document.get("mappings") if isinstance(document, dict) else document
            result = research_loop.map_candidates(study_dir, mappings=items, by=args.by)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action != "run":
            raise research_loop.LoopError("unknown loop action: %s" % args.action)
        if args.authorize:
            research_loop.authorize(study_dir, by=args.by)
        result = research_loop.run(study_dir)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 3 if result.get("status") == "blocked" else 0
    except research_loop.InterruptedRunError as exc:
        print(json.dumps({"status": "needs_review", "reason": str(exc)},
                         ensure_ascii=False, indent=2))
        return 3
    except research_loop.DesignGateError as exc:
        print(json.dumps({"status": "design_gate_failed", "reason": str(exc)},
                         ensure_ascii=False, indent=2))
        return 1
    except research_loop.LoopError as exc:
        print(json.dumps({"status": "error", "reason": str(exc)},
                         ensure_ascii=False, indent=2))
        message = str(exc).lower()
        return 4 if "authoriz" in message else 2
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" %
                          (type(exc).__name__, exc)}, ensure_ascii=False, indent=2))
        return 2
def command_decide(args: argparse.Namespace) -> int:
    """A-02 one-question decide orchestrator (PRD §2.4).

    ``start`` defaults to a dry run: it registers the task, writes the loop plan
    and stops before any read. Reading requires ``--run`` *and* a human
    ``askovo loop authorize``; ``decide`` never authorizes and never assesses.
    """
    action = str(getattr(args, "action", "") or "")
    workspace = Path(getattr(args, "workspace", "") or decide.default_workspace()).resolve()
    task_id = str(getattr(args, "task", "") or getattr(args, "task_id", "") or "").strip()
    dry_run = bool(getattr(args, "dry_run", False))
    run = bool(getattr(args, "run", False))
    try:
        if action == "start" and dry_run and run:
            raise decide.DecideError(
                "--run and --dry-run are mutually exclusive; drop --dry-run to execute",
                "INPUT_REQUIRED")
        if action == "start":
            raw_input = getattr(args, "task_input", None)
            input_file = str(getattr(args, "input", "") or "").strip()
            question = str(getattr(args, "question", "") or "").strip()
            if raw_input is not None and input_file:
                raise decide.DecideError(
                    "start takes one input: a task file (--input) or flags (--question/--repo)",
                    "INPUT_REQUIRED")
            if input_file:
                path = Path(input_file).resolve()
                if not path.is_file():
                    raise decide.DecideError(f"task file does not exist: {path}", "INPUT_REQUIRED")
                try:
                    raw_input = json.loads(path.read_text(encoding="utf-8"))
                except json.JSONDecodeError as exc:
                    raise decide.DecideError(
                        f"task file is not valid JSON: {path} ({exc})", "INPUT_REQUIRED")
            elif raw_input is not None:
                pass  # MCP supplies the askovo.decision-task/1 document directly
            elif task_id:
                if question:
                    raise decide.DecideError(
                        "resume takes --input FILE (to re-check the frozen input) or no input "
                        "at all; --question alone cannot be verified", "INPUT_REQUIRED")
            else:
                if not question:
                    raise decide.DecideError(
                        "decide start needs --input TASK.json or --question TEXT",
                        "INPUT_REQUIRED",
                        "the question is the one fact decide cannot invent")
                raw_input = decide.task_from_flags(
                    question=question,
                    repo=str(getattr(args, "repo", "") or ""),
                    decision_type=str(getattr(args, "decision_type", "") or ""),
                    max_records=int(getattr(args, "max_records", decide.DEFAULT_MAX_RECORDS)),
                    fixture=str(getattr(args, "fixture", "") or ""),
                    deadline=str(getattr(args, "deadline", "") or ""),
                    approved_by=str(getattr(args, "approved_by", "") or ""),
                    allowed_sources=list(getattr(args, "allowed_source", []) or []) or None,
                )
            if raw_input is not None:
                raw_input = decide.apply_mode(raw_input, str(getattr(args, "mode", "") or ""))
            document = decide.start(
                workspace, raw_input=raw_input, task_id=task_id or None,
                run=run,
                study_dir=(Path(args.study).resolve()
                           if str(getattr(args, "study", "") or "").strip() else None),
            )
        elif action == "status":
            document = decide.status(workspace, task_id)
        elif action == "brief":
            document = decide.brief(workspace, task_id,
                                    fmt=str(getattr(args, "format", "") or "json"))
        elif action == "result":
            document = decide.result(workspace, task_id)
        elif action == "backlog":
            document = decide.backlog(workspace, task_id,
                                      fmt=str(getattr(args, "format", "") or "json"))
        elif action == "cancel":
            document = decide.cancel(workspace, task_id,
                                     by=str(getattr(args, "by", "") or ""))
        elif action == "review":
            document = decide.review(workspace, task_id,
                                     by=str(getattr(args, "by", "") or ""))
        elif action == "delta":
            document = decide.delta(workspace, task_id,
                                    since=str(getattr(args, "since", "") or ""))
        else:
            raise decide.DecideError(f"unknown decide action {action!r}", "UNSUPPORTED_SCOPE")
    except decide.DecideError as exc:
        print(json.dumps({
            "status": "refused",
            "reason_code": exc.reason_code,
            "reason": str(exc),
            "suggestion": exc.suggestion or None,
            "next_required_action": exc.suggestion or None,
        }, ensure_ascii=False, indent=2))
        return 2
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    output_format = str(getattr(args, "format", "") or "auto")
    if action == "brief" and output_format == "md":
        print(document.get("markdown") or "")
    elif action == "backlog" and output_format == "md":
        print(document.get("markdown") or "")
    elif action == "status" and (output_format == "md" or
                                 (output_format == "auto" and sys.stdout.isatty())):
        print(decide.status_markdown(document))
    else:
        print(json.dumps(document, ensure_ascii=False, indent=2))
    # A-04's stale gate must hold on every entry, not only `askovo brief`:
    # a stale decision is a valid but undeliverable research status (exit 1).
    if action in ("brief", "result", "backlog") and document.get("artifact_status") == "stale":
        return 1
    if action == "review" and document.get("review_status") == "fail":
        return 1
    return 0
def command_delta(args: argparse.Namespace) -> int:
    """A-05 incremental research delta (PRD §3 A-05 / §10.2).

    ``sync`` compares an authorized export with the latest snapshot by source id
    and ``updated_at`` and appends a version only when something changed. History
    is never overwritten and an approved DecisionRecord is never mutated.
    """
    action = str(getattr(args, "action", "") or "")
    study_dir = Path(str(getattr(args, "study_dir", "") or "")).resolve()
    try:
        if action == "sync":
            document = research_delta.sync(
                study_dir, str(getattr(args, "file", "") or ""),
                authorized_by=str(getattr(args, "authorized_by", "") or ""),
                since=str(getattr(args, "since", "") or ""),
                label=str(getattr(args, "label", "") or ""),
                question=str(getattr(args, "question", "") or ""),
            )
        elif action == "show":
            document = research_delta.show(
                study_dir, version=str(getattr(args, "version", "") or ""))
        elif action == "status":
            document = research_delta.status(study_dir)
        elif action == "approve":
            document = research_delta.approve(
                study_dir,
                by=str(getattr(args, "by", "") or ""),
                approval_ref=str(getattr(args, "approval_ref", "") or ""),
                option=str(getattr(args, "option", "") or ""),
                decision_id=str(getattr(args, "decision_id", "") or ""),
            )
        else:
            raise research_delta.DeltaError(
                f"unknown delta action {action!r}", "UNSUPPORTED_SCOPE")
    except research_delta.DeltaError as exc:
        print(json.dumps({
            "status": "refused",
            "reason_code": exc.reason_code,
            "reason": str(exc),
            "suggestion": exc.suggestion or None,
            "next_required_action": exc.suggestion or None,
        }, ensure_ascii=False, indent=2))
        return 4 if exc.reason_code == "AUTH_REQUIRED" else 2
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    if str(getattr(args, "format", "") or "json") == "md":
        print(document.get("markdown") or research_delta.render_markdown(document))
    else:
        print(json.dumps({key: value for key, value in document.items() if key != "markdown"},
                         ensure_ascii=False, indent=2))
    return 1 if document.get("stale") else 0
def command_proof(args: argparse.Namespace) -> int:
    try:
        result = proof_export.export_proof(
            Path(args.study_dir).resolve(), Path(args.out).resolve(),
            by=str(args.by or ""), task_id=str(getattr(args, "task", "") or ""),
            classification=str(getattr(args, "classification", "private") or "private"),
        )
    except proof_export.ProofExportError as exc:
        print(json.dumps({"status": "refused", "reason_code": exc.reason_code,
                          "reason": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason_code": "INPUT_REQUIRED",
                          "reason": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
def command_brief(args: argparse.Namespace) -> int:
    """A-04 Decision Brief: a read-only projection of the canonical chain (PRD §2.3).

    Exit 1 means the brief is `stale`: the reference is broken or the input drifted,
    so only a diagnostic draft is written and formal delivery is blocked.
    """
    study_dir = Path(str(getattr(args, "study_dir", "") or "")).resolve()
    try:
        document = decision_brief.build_and_write(
            study_dir,
            task_id=str(getattr(args, "task", "") or ""),
            question=str(getattr(args, "question", "") or ""),
            chain_id=str(getattr(args, "chain", "") or ""),
            output_dir=(Path(str(args.output)).resolve()
                        if str(getattr(args, "output", "") or "").strip() else None),
        )
    except decision_brief.BriefError as exc:
        print(json.dumps({
            "status": "refused",
            "reason_code": exc.reason_code,
            "reason": str(exc),
            "suggestion": exc.suggestion or None,
        }, ensure_ascii=False, indent=2))
        return 2
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    if str(getattr(args, "format", "") or "json") == "md":
        print(document["markdown"])
    else:
        print(json.dumps({key: value for key, value in document.items() if key != "markdown"},
                         ensure_ascii=False, indent=2))
    return 1 if document.get("artifact_status") == "stale" else 0
def command_page(args: argparse.Namespace) -> int:
    """A-05 single-judgment evidence page: an L0 read-only projection (PRD §3 A-05).

    Exit 1 means the page is `failed`, `stale` or `empty`: a source is
    unreadable, the reference is broken, the inputs drifted, or no chain is
    selected (several candidates without a DecisionRecord). Exit 2 means the
    write was refused (target exists) or the build raised.
    """
    study_dir = Path(str(getattr(args, "study_dir", "") or "")).resolve()
    try:
        page = evidence_page.build_evidence_page(
            study_dir,
            str(getattr(args, "chain", "") or ""),
            str(getattr(args, "node", "") or ""),
        )
        html_path = ""
        target = str(getattr(args, "html", "") or "").strip()
        if target:
            out = Path(target).resolve()
            if out.exists():
                print(json.dumps({
                    "status": "refused",
                    "reason_code": "INPUT_REQUIRED",
                    "detail": "OUTPUT_EXISTS",
                    "reason": "输出文件已存在；页面不覆盖既有文件，请换一个路径。",
                    "path": str(out),
                }, ensure_ascii=False, indent=2))
                return 2
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(evidence_page.render_html(page), encoding="utf-8")
            html_path = str(out)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    if bool(getattr(args, "json", False)):
        payload = dict(page)
        payload["html_path"] = html_path
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(evidence_page.render_summary(page))
        if html_path:
            print("\nHTML：%s" % html_path)
        print("\n命令仅供人工复制执行；本页不执行任何写操作。")
    return 1 if page.get("state") in ("failed", "stale", "empty") else 0
def command_issues(args: argparse.Namespace) -> int:
    """A-03 issue -> user task / demand structuring (PRD §3 A-03).

    ``import`` snapshots an authorized local export (never a live read) and
    normalizes its public issues; ``extract`` writes machine candidates; only a
    named human can ``accept`` one into the canonical evidence/judgment chain.
    """
    action = str(getattr(args, "action", "") or "")
    study_dir = Path(str(getattr(args, "study_dir", "") or "")).resolve()
    try:
        if action == "import":
            document = issue_structuring.import_export(
                study_dir,
                Path(str(getattr(args, "file", "") or "")),
                authorized_by=str(getattr(args, "authorized_by", "") or ""),
                since=str(getattr(args, "since", "") or ""),
                label=str(getattr(args, "label", "") or ""),
                question=str(getattr(args, "question", "") or ""),
                retention_rule=str(getattr(args, "retention_rule", "") or ""),
            )
        elif action == "extract":
            document = issue_structuring.extract_candidates(
                study_dir, question=str(getattr(args, "question", "") or ""))
        elif action == "list":
            document = issue_structuring.list_candidates(
                study_dir,
                status=str(getattr(args, "status", "") or ""),
                claim_kind=str(getattr(args, "claim_kind", "") or ""),
                limit=int(getattr(args, "limit", 50)),
            )
        elif action == "edit":
            document = issue_structuring.edit_candidate(
                study_dir, str(getattr(args, "candidate", "") or ""),
                by=str(getattr(args, "by", "") or ""),
                edits=issue_structuring._parse_edits(getattr(args, "set_values", []) or []),
            )
        elif action == "accept":
            document = issue_structuring.accept_candidate(
                study_dir, str(getattr(args, "candidate", "") or ""),
                by=str(getattr(args, "by", "") or ""),
                judgment_id=str(getattr(args, "judgment_id", "") or ""),
                context_key=str(getattr(args, "context_key", "") or ""),
                evidence_level=str(getattr(args, "evidence_level", "") or ""),
                status=str(getattr(args, "status", "") or "hypothesis"),
                edits=issue_structuring._parse_edits(getattr(args, "set_values", []) or []),
            )
        elif action == "reject":
            document = issue_structuring.reject_candidate(
                study_dir, str(getattr(args, "candidate", "") or ""),
                by=str(getattr(args, "by", "") or ""),
                reason=str(getattr(args, "reason", "") or ""),
            )
        elif action == "status":
            document = issue_structuring.status(study_dir)
        elif action == "recover":
            document = issue_structuring.recover(
                study_dir, apply=bool(getattr(args, "apply", False)))
            print(json.dumps(document, ensure_ascii=False, indent=2))
            return int(document.get("exit_code") or 0)
        elif action == "report":
            document = issue_structuring.report(study_dir)
            print(document["markdown"])
            return 0
        else:
            raise issue_structuring.IssueError(
                f"unknown issues action {action!r}", "UNSUPPORTED_SCOPE")
    except issue_structuring.IssueError as exc:
        print(json.dumps({
            "status": "refused",
            "reason_code": exc.reason_code,
            "reason": str(exc),
            "suggestion": exc.suggestion or None,
        }, ensure_ascii=False, indent=2))
        return 4 if exc.reason_code == "AUTH_REQUIRED" else 2
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(document, ensure_ascii=False, indent=2))
    return 0
def command_review(args: argparse.Namespace) -> int:
    """Deterministic decision review: evidence, readiness, falsifiability, bias, deliverables."""
    study_dir = Path(args.study_dir).resolve()
    try:
        result = decision_review.review(study_dir)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Askovo 决策复盘：{result.get('study_id')} — {result['status']}")
        print(f"- 不通过 {result['counts']['fail']}；待补强 {result['counts']['warn']}；"
              f"通过 {result['counts']['pass']}")
        for item in result["items"]:
            if item["status"] in ("fail", "warn"):
                print(f"- [{item['status']}] {item['detail']}")
                if item.get("next_action"):
                    print(f"  下一步：{item['next_action']}")
        print(f"- 报告：{result['markdown_path']}")
    return 1 if result["status"] == "fail" else 0
def command_watch(args: argparse.Namespace) -> int:
    study_dir = Path(args.study_dir).resolve()
    try:
        if args.watch_action == "resolution":
            result = research_watch_resolution.build(study_dir, args.watch_id)
        elif args.watch_action == "create":
            result = research_watch.create(
                study_dir, question=args.question, interval_hours=args.interval_hours,
                owner=args.by, now=args.now, delta_file=args.delta_file,
                delta_authorized_by=args.delta_authorized_by)
        elif args.watch_action == "status":
            result = research_watch.status(study_dir, now=args.now, due_only=args.due)
        elif args.watch_action == "run":
            result = research_watch.run_due(study_dir, watch_id=args.watch_id or "", now=args.now)
        elif args.watch_action == "execute":
            result = research_watch.execute_due(
                study_dir, watch_id=args.watch_id or "", now=args.now,
                max_steps=args.max_steps)
        elif args.watch_action == "serve":
            result = research_watch.serve(
                study_dir, watch_id=args.watch_id or "", now=args.now,
                once=bool(args.once), poll_seconds=float(args.poll_seconds),
                max_cycles=int(args.max_cycles))
        elif args.watch_action == "notifications":
            items = notification_outbox.pending(study_dir)
            result = {"schema": "askovo.research-watch-notifications/1",
                      "status": "ok", "pending": len(items), "items": items,
                      "outbox": str(notification_outbox._path(study_dir))}
        elif args.watch_action in ("pause", "resume"):
            result = research_watch.set_paused(
                study_dir, args.watch_id, args.watch_action == "pause", now=args.now)
        else:
            raise ValueError("unknown research watch action")
    except (OSError, ValueError, json.JSONDecodeError, write_integrity.IntegrityError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result.get("status") == "failed" else 0
