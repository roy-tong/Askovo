"""Askovo package module: ``askovo.audit.study_audit``."""
from __future__ import annotations

from typing import Any
from collections import Counter
from pathlib import Path
import csv
from dataclasses import field
import json

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import capture_review  # noqa: E402
import primary_candidate_review  # noqa: E402

from askovo.audit.design_checks import _check_design
from askovo.audit.models import (
    Audit,
    CORPUS_ROLES,
    EVIDENCE_REQUIRED,
    JUDGMENT_REQUIRED,
    LEVELS,
    MARKETPLACE_ADAPTERS,
    REDDIT_REQUIRED,
    _is_missing,
    _load_json,
    _load_jsonl,
    _missing_fields,
    _study_paths,
)
from askovo.audit.platform_checks import _check_kickstarter_evidence, _check_marketplace_evidence, _check_x_evidence, _check_youtube_evidence
from askovo.audit.platform_config import (
    _count_label,
    _is_reddit_record,
    _record_connector_errors,
    _reddit_config,
    _validate_reddit_config,
)
from askovo.chain.validator import (
    _check_dynamic_market,
    _check_product_portfolio,
    _check_product_reasoning,
    _check_role_workplan,
)


def _check_evidence(
    audit: Audit, paths: dict[str, Path], study: dict[str, Any] | None
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    if paths["codebook"].is_file():
        audit.add("codebook", "pass", "03-codebook/codebook.csv is present", "evidence")
    else:
        audit.add("codebook", "fail", "missing 03-codebook/codebook.csv", "evidence")
    if not paths["evidence"].is_file():
        audit.add("evidence_records", "fail", "missing 02-data/evidence.jsonl", "evidence")
        return [], {}
    try:
        records = _load_jsonl(paths["evidence"])
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        audit.add("evidence_records", "fail", f"cannot parse evidence JSONL: {exc}", "evidence")
        return [], {}

    errors: list[str] = []
    by_id: dict[str, dict[str, Any]] = {}
    normalized_hashes: list[str] = []
    role_counts: Counter[str] = Counter()
    source_counts: Counter[str] = Counter()
    level_counts: Counter[str] = Counter()
    for record in records:
        line_number = record.pop("_line_number")
        missing = _missing_fields(record, EVIDENCE_REQUIRED)
        if missing:
            errors.append(f"line {line_number} missing: " + ", ".join(missing))
            continue
        record_id = str(record["record_id"])
        if record_id in by_id:
            errors.append(f"duplicate record_id: {record_id}")
        by_id[record_id] = record
        level = str(record["evidence_level"])
        if level not in LEVELS:
            errors.append(f"{record_id} has invalid evidence_level {level}")
        role = str(record["corpus_role"])
        if role not in CORPUS_ROLES:
            errors.append(f"{record_id} has invalid corpus_role {role}")
        if str(record.get("source_family") or "") == "capture":
            # Candidate/OCR text cannot be hand-appended as evidence: the source
            # capture, reviewer, timestamp, hashes and accepted join must agree.
            errors.extend(capture_review.validate_evidence_record(audit.study_dir, record))
        if str(record.get("source_family") or "") == primary_candidate_review.SOURCE_FAMILY:
            errors.extend(primary_candidate_review.validate_evidence_record(
                audit.study_dir, record))
        normalized_hashes.append(str(record["normalized_text_hash"]))
        role_counts[role] += 1
        source_counts[str(record["source_family"])] += 1
        level_counts[level] += 1

    gates = study.get("quality_gates", {}) if isinstance(study, dict) else {}
    min_records = int(gates.get("min_evidence_records", 1))
    if len(records) < min_records:
        errors.append(f"{len(records)} records is below configured minimum {min_records}")
    required_roles = {str(value) for value in gates.get("required_corpus_roles", [])}
    missing_roles = sorted(required_roles - set(role_counts))
    if missing_roles:
        errors.append("missing configured corpus roles: " + ", ".join(missing_roles))

    planned_source_families: set[str] = set()
    if paths["sources"].is_file():
        try:
            with paths["sources"].open(encoding="utf-8-sig", newline="") as handle:
                planned_source_families = {
                    str(row.get("source_family", "")).strip()
                    for row in csv.DictReader(handle)
                    if str(row.get("source_family", "")).strip()
                }
        except OSError:
            pass
    unplanned_source_families = sorted(set(source_counts) - planned_source_families)
    if unplanned_source_families:
        errors.append(
            "evidence uses source families absent from source plan: "
            + ", ".join(unplanned_source_families)
        )

    duplicate_count = len(normalized_hashes) - len(set(normalized_hashes))
    duplicate_rate = duplicate_count / len(normalized_hashes) if normalized_hashes else 0.0
    max_duplicate_rate = float(gates.get("max_normalized_duplicate_rate", 1.0))
    if duplicate_rate > max_duplicate_rate:
        errors.append(
            f"normalized duplicate rate {duplicate_rate:.1%} exceeds {max_duplicate_rate:.1%}"
        )
    # A duplicate source means the same external locator (URL) cited twice.
    # Ops documents legitimately back several distinct quotes, so bare
    # source_ref values are not treated as identity.
    source_keys: list[str] = []
    for record in by_id.values():
        key = str(record.get("source_url") or "").strip().casefold()
        if key:
            source_keys.append(" ".join(key.split()))
    source_duplicate_count = len(source_keys) - len(set(source_keys))
    source_duplicate_rate = source_duplicate_count / len(source_keys) if source_keys else 0.0
    max_source_duplicate_rate = float(gates.get("max_source_duplicate_rate", 0.0))
    if source_duplicate_rate > max_source_duplicate_rate:
        seen_keys: set[str] = set()
        examples: list[str] = []
        for record in by_id.values():
            key = " ".join(str(record.get("source_url") or "").strip().casefold().split())
            if key and key in seen_keys and len(examples) < 5:
                examples.append(str(record.get("record_id")))
            if key:
                seen_keys.add(key)
        errors.append(
            f"source duplicate rate {source_duplicate_rate:.1%} exceeds {max_source_duplicate_rate:.1%} "
            "(same source_url cited by multiple records: " + ", ".join(examples) + ")"
        )
    dominant_share = max(source_counts.values()) / len(records) if records and source_counts else 0.0
    max_source_share = float(gates.get("max_source_family_share", 1.0))
    if dominant_share > max_source_share:
        errors.append(f"dominant source-family share {dominant_share:.1%} exceeds {max_source_share:.1%}")

    audit.metrics.update(
        {
            "evidence_records": len(records),
            "evidence_levels": dict(sorted(level_counts.items())),
            "corpus_roles": dict(sorted(role_counts.items())),
            "source_families": dict(sorted(source_counts.items())),
            "normalized_duplicate_rate": round(duplicate_rate, 6),
            "source_duplicate_rate": round(source_duplicate_rate, 6),
            "dominant_source_family_share": round(dominant_share, 6),
        }
    )
    audit.add(
        "evidence_records",
        "fail" if errors else "pass",
        "; ".join(errors) if errors else f"{len(records)} records meet configured evidence gates",
        "evidence",
    )

    reddit_records = [record for record in records if _is_reddit_record(record)]
    if reddit_records:
        reddit_errors = _validate_reddit_config(study)
        subreddit_counts: Counter[str] = Counter()
        thread_counts: Counter[str] = Counter()
        for record in reddit_records:
            record_id = str(record.get("record_id", "<unknown>"))
            missing = _missing_fields(record, REDDIT_REQUIRED)
            if missing:
                reddit_errors.append(f"{record_id} missing Reddit provenance: " + ", ".join(missing))
                continue
            reddit_errors.extend(_record_connector_errors(record, study, "reddit"))
            if str(record.get("source_family", "")).strip().lower() != "reddit":
                reddit_errors.append(f"{record_id} must use source_family=reddit")
            if str(record.get("source_content_type", "")).strip().lower() not in {"post", "comment"}:
                reddit_errors.append(f"{record_id} source_content_type must be post or comment")
            if str(record.get("content_status", "")).strip().lower() != "present":
                reddit_errors.append(
                    f"{record_id} content_status is not present; remove it from claim-eligible evidence"
                )
            subreddit_counts[str(record["source_channel"]).strip().lower()] += 1
            thread_counts[str(record["thread_id"]).strip()] += 1

        config = _reddit_config(study)
        subreddit_share = (
            max(subreddit_counts.values()) / len(reddit_records) if subreddit_counts else 0.0
        )
        thread_share = max(thread_counts.values()) / len(reddit_records) if thread_counts else 0.0
        if config is not None and not _validate_reddit_config(study):
            min_subreddits = int(config["min_unique_subreddits"])
            min_threads = int(config["min_unique_threads"])
            max_subreddit_share = float(config["max_subreddit_share"])
            max_thread_share = float(config["max_thread_share"])
            if len(subreddit_counts) < min_subreddits:
                reddit_errors.append(
                    f"{len(subreddit_counts)} unique subreddits is below configured minimum {min_subreddits}"
                )
            if len(thread_counts) < min_threads:
                reddit_errors.append(
                    f"{len(thread_counts)} unique threads is below configured minimum {min_threads}"
                )
            if subreddit_share > max_subreddit_share:
                reddit_errors.append(
                    f"dominant subreddit share {subreddit_share:.1%} exceeds {max_subreddit_share:.1%}"
                )
            if thread_share > max_thread_share:
                reddit_errors.append(
                    f"dominant Reddit thread share {thread_share:.1%} exceeds {max_thread_share:.1%}"
                )
        audit.metrics["reddit"] = {
            "records": len(reddit_records),
            "unique_subreddits": len(subreddit_counts),
            "unique_threads": len(thread_counts),
            "dominant_subreddit_share": round(subreddit_share, 6),
            "dominant_thread_share": round(thread_share, 6),
        }
        audit.add(
            "reddit_evidence",
            "fail" if reddit_errors else "pass",
            "; ".join(reddit_errors)
            if reddit_errors
            else (
                f"{_count_label(len(reddit_records), 'record')} with route provenance across "
                f"{_count_label(len(subreddit_counts), 'subreddit')} and "
                f"{_count_label(len(thread_counts), 'thread')}"
            ),
            "evidence",
        )
    _check_x_evidence(audit, records, study)
    _check_youtube_evidence(audit, records, study)
    for adapter_name in MARKETPLACE_ADAPTERS:
        _check_marketplace_evidence(audit, records, study, adapter_name)
    _check_kickstarter_evidence(audit, records, study)
    return records, by_id


def _check_decisions(
    audit: Audit,
    paths: dict[str, Path],
    study: dict[str, Any] | None,
    evidence_by_id: dict[str, dict[str, Any]],
) -> list[Any]:
    if not paths["judgments"].is_file():
        audit.add(
            "demand_judgments",
            "fail",
            "missing 04-findings/demand-judgments.json",
            "decision",
        )
        return []
    try:
        judgments = _load_json(paths["judgments"])
    except (OSError, json.JSONDecodeError) as exc:
        audit.add("demand_judgments", "fail", f"cannot parse demand judgments: {exc}", "decision")
        return []
    if not isinstance(judgments, list) or not judgments:
        audit.add("demand_judgments", "fail", "demand judgments must be a non-empty array", "decision")
        return []

    errors: list[str] = []
    allowed_status = {"hypothesis", "needs-validation", "validated", "rejected", "deprioritized"}
    allowed_confidence = {"low", "medium", "high"}
    require_counter = bool(
        (study or {}).get("quality_gates", {}).get("require_counter_evidence_for_validated", True)
    )
    for index, judgment in enumerate(judgments, start=1):
        if not isinstance(judgment, dict):
            errors.append(f"judgment {index} must be an object")
            continue
        judgment_id = str(judgment.get("id") or index)
        array_fields = {
            "problem_evidence_ids",
            "solution_evidence_ids",
            "commercial_evidence_ids",
            "counter_evidence_ids",
            "gaps",
        }
        missing = sorted(field for field in JUDGMENT_REQUIRED if field not in judgment)
        missing.extend(
            sorted(
                field
                for field in JUDGMENT_REQUIRED - array_fields
                if field in judgment and _is_missing(judgment[field])
            )
        )
        if missing:
            errors.append(f"{judgment_id} missing: " + ", ".join(missing))
            continue
        if judgment["status"] not in allowed_status:
            errors.append(f"{judgment_id} has invalid status {judgment['status']}")
        if judgment["confidence"] not in allowed_confidence:
            errors.append(f"{judgment_id} has invalid confidence {judgment['confidence']}")
        reference_groups = {
            "problem": (judgment["problem_evidence_ids"], {"E1", "E2"}),
            "solution": (judgment["solution_evidence_ids"], {"E3"}),
            "commercial": (judgment["commercial_evidence_ids"], {"E4+", "E5"}),
            "counter": (judgment["counter_evidence_ids"], {"E4-", "E0", "E1", "E2", "E3", "E4+", "E5"}),
        }
        all_references = {
            str(value) for values, _ in reference_groups.values() for value in values
        }
        unknown = sorted(all_references - set(evidence_by_id))
        if unknown:
            errors.append(f"{judgment_id} references unknown evidence: " + ", ".join(unknown))
        if judgment["status"] == "validated":
            for chain_name in ("problem", "solution", "commercial"):
                ids, accepted_levels = reference_groups[chain_name]
                observed_levels = {
                    str(evidence_by_id[str(value)]["evidence_level"])
                    for value in ids
                    if str(value) in evidence_by_id
                }
                if not observed_levels.intersection(accepted_levels):
                    errors.append(f"{judgment_id} lacks {chain_name} evidence for validated status")
            if require_counter and not judgment["counter_evidence_ids"]:
                errors.append(f"{judgment_id} lacks counter-evidence for validated status")
            context_key = str(judgment.get("context_key") or "").strip()
            if not context_key:
                errors.append(f"{judgment_id} lacks context_key for validated status")
            else:
                mismatched = sorted(
                    value for value in all_references
                    if value in evidence_by_id
                    and str(evidence_by_id[value].get("context_key") or "").strip() != context_key
                )
                if mismatched:
                    errors.append(
                        f"{judgment_id} has evidence from a different or missing context_key: "
                        + ", ".join(mismatched)
                    )

    audit.metrics["demand_judgments"] = len(judgments)
    audit.metrics["validated_judgments"] = sum(
        1 for item in judgments if isinstance(item, dict) and item.get("status") == "validated"
    )
    audit.add(
        "demand_judgments",
        "fail" if errors else "pass",
        "; ".join(errors)
        if errors
        else (
            "1 judgment has traceable evidence references"
            if len(judgments) == 1
            else f"{len(judgments)} judgments have traceable evidence references"
        ),
        "decision",
    )
    return judgments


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
    _check_dynamic_market(audit, root, stage)
    _check_product_portfolio(audit, root, stage)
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
