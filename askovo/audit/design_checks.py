"""Askovo package module: ``askovo.audit.design_checks``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import csv
from datetime import datetime
import json

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import sure_engine  # noqa: E402

from askovo.audit.models import (
    Audit,
    CORPUS_ROLES,
    DECISION_REQUIRED,
    GATE_REQUIRED,
    MARKETPLACE_ADAPTERS,
    SCOPE_REQUIRED,
    STUDY_REQUIRED,
    _annotated_missing,
    _is_missing,
    _load_json,
    _missing_fields,
)
from askovo.audit.platform_config import (
    _is_cdp_adapter,
    _source_adapter_config,
    _validate_cdp_source_config,
    _validate_kickstarter_config,
    _validate_marketplace_config,
    _validate_reddit_config,
    _validate_x_config,
    _validate_youtube_config,
)
from askovo.planning.allocation import GROUNDING_PATHS, LEXICON_MIN_PATHS, LEXICON_MIN_TERMS, LEXICON_TERM_TYPES


def _check_design(audit: Audit, paths: dict[str, Path]) -> dict[str, Any] | None:
    if not paths["study"].is_file():
        audit.add("study_contract", "fail", "missing study.json", "design")
        return None
    try:
        study = _load_json(paths["study"])
    except (OSError, json.JSONDecodeError) as exc:
        audit.add("study_contract", "fail", f"cannot parse study.json: {exc}", "design")
        return None

    errors: list[str] = []
    missing = _missing_fields(study, STUDY_REQUIRED)
    if missing:
        errors.append("study missing: " + ", ".join(missing))
    if isinstance(study, dict):
        for key, required in (
            ("decision", DECISION_REQUIRED),
            ("scope", SCOPE_REQUIRED),
            ("quality_gates", GATE_REQUIRED),
        ):
            section = study.get(key)
            if isinstance(section, dict):
                nested_missing = _missing_fields(section, required)
            else:
                # Section absent: list the whole checklist once, with shapes,
                # instead of sending the user through discovery rounds.
                nested_missing = sorted(required)
            if nested_missing:
                errors.append(f"{key} missing: " + _annotated_missing(key, nested_missing))
        hypotheses = study.get("hypotheses", [])
        if isinstance(hypotheses, list):
            for index, hypothesis in enumerate(hypotheses, start=1):
                missing_h = _missing_fields(hypothesis, {"id", "statement", "falsified_if"})
                if missing_h:
                    errors.append(f"hypothesis {index} missing: " + ", ".join(missing_h))
        else:
            errors.append("hypotheses must be an array")
        decision = study.get("decision", {})
        if isinstance(decision, dict):
            for field_name in ("options", "minimum_evidence"):
                if not isinstance(decision.get(field_name), list):
                    errors.append(f"decision.{field_name} must be an array")
            options = decision.get("options")
            if isinstance(options, list):
                if len(options) < 2:
                    errors.append("decision.options must contain at least two choices")
                if any(_is_missing(option) for option in options):
                    errors.append("decision.options cannot contain blank or placeholder choices")
        scope = study.get("scope", {})
        if isinstance(scope, dict):
            for field_name in SCOPE_REQUIRED - {"source_time_window", "unit_of_observation"}:
                if not isinstance(scope.get(field_name), list):
                    errors.append(f"scope.{field_name} must be an array")
            window = scope.get("source_time_window")
            missing_window = _missing_fields(window, {"start", "end"})
            if missing_window:
                errors.append("scope.source_time_window missing: " + ", ".join(missing_window))
            else:
                try:
                    start = datetime.strptime(str(window["start"]), "%Y-%m-%d").date()
                    end = datetime.strptime(str(window["end"]), "%Y-%m-%d").date()
                    if start > end:
                        errors.append("scope.source_time_window start must not be after end")
                except (TypeError, ValueError):
                    errors.append("scope.source_time_window dates must use YYYY-MM-DD")
        gates = study.get("quality_gates", {})
        if isinstance(gates, dict):
            configured_roles = {str(value) for value in gates.get("required_corpus_roles", [])}
            invalid_configured_roles = sorted(configured_roles - CORPUS_ROLES)
            if invalid_configured_roles:
                errors.append("quality_gates has unknown corpus roles: " + ", ".join(invalid_configured_roles))
            try:
                if int(gates.get("min_evidence_records", 0)) < 1:
                    errors.append("quality_gates.min_evidence_records must be at least 1")
                source_share = float(gates.get("max_source_family_share", 0))
                duplicate_rate = float(gates.get("max_normalized_duplicate_rate", -1))
                if not 0 < source_share <= 1:
                    errors.append("quality_gates.max_source_family_share must be in (0, 1]")
                if not 0 <= duplicate_rate <= 1:
                    errors.append("quality_gates.max_normalized_duplicate_rate must be in [0, 1]")
            except (TypeError, ValueError):
                errors.append("quality_gates numeric thresholds must be valid numbers")

    audit.add(
        "study_contract",
        "fail" if errors else "pass",
        "; ".join(errors) if errors else "decision, scope, hypotheses and gates are explicit",
        "design",
    )

    source_errors: list[str] = []
    source_rows: list[dict[str, str]] = []
    if not paths["sources"].is_file():
        source_errors.append("missing 01-sources/source-plan.csv")
    else:
        try:
            with paths["sources"].open(encoding="utf-8-sig", newline="") as handle:
                source_rows = list(csv.DictReader(handle))
        except OSError as exc:
            source_errors.append(str(exc))
        required_columns = {
            "corpus_role",
            "source_family",
            "route_or_query",
            "target_records",
            "cap_share",
            "access_status",
            "known_bias",
        }
        if source_rows:
            missing_columns = sorted(required_columns - set(source_rows[0]))
            if missing_columns:
                source_errors.append("missing columns: " + ", ".join(missing_columns))
            else:
                for index, row in enumerate(source_rows, start=2):
                    for column in ("corpus_role", "source_family", "route_or_query", "access_status", "known_bias"):
                        if not str(row.get(column, "")).strip():
                            source_errors.append(f"row {index} has empty {column}")
                    try:
                        if int(row.get("target_records", "0")) < 1:
                            source_errors.append(f"row {index} target_records must be at least 1")
                    except ValueError:
                        source_errors.append(f"row {index} target_records is not an integer")
                    try:
                        cap_share = float(row.get("cap_share", ""))
                        if not 0 < cap_share <= 1:
                            source_errors.append(f"row {index} cap_share must be in (0, 1]")
                    except ValueError:
                        source_errors.append(f"row {index} cap_share is not a number")
        else:
            source_errors.append("source plan has no routes")

    required_roles = set()
    if isinstance(study, dict):
        gates = study.get("quality_gates", {})
        if isinstance(gates, dict) and isinstance(gates.get("required_corpus_roles"), list):
            required_roles = {str(role) for role in gates["required_corpus_roles"]}
    planned_roles = {row.get("corpus_role", "") for row in source_rows}
    unknown_roles = sorted((planned_roles - {""}) - CORPUS_ROLES)
    missing_roles = sorted(required_roles - planned_roles)
    if unknown_roles:
        source_errors.append("unknown corpus roles: " + ", ".join(unknown_roles))
    if missing_roles:
        source_errors.append("required roles without a route: " + ", ".join(missing_roles))
    audit.metrics["planned_routes"] = len(source_rows)
    audit.add(
        "source_plan",
        "fail" if source_errors else "pass",
        "; ".join(source_errors) if source_errors else f"{len(source_rows)} routes cover configured roles",
        "design",
    )
    reddit_planned = any(
        str(row.get("source_family", "")).strip().lower() == "reddit" for row in source_rows
    )
    if reddit_planned:
        reddit_errors = _validate_reddit_config(study if isinstance(study, dict) else None)
        audit.add(
            "reddit_source_design",
            "fail" if reddit_errors else "pass",
            "; ".join(reddit_errors)
            if reddit_errors
            else "Reddit access basis, retention rule and concentration gates are explicit",
            "design",
        )
    x_planned = any(
        str(row.get("source_family", "")).strip().lower() in {"x", "twitter"}
        for row in source_rows
    )
    if x_planned:
        x_config = _source_adapter_config(study if isinstance(study, dict) else None, "x")
        x_errors = _validate_x_config(study if isinstance(study, dict) else None)
        x_via_cdp = _is_cdp_adapter(x_config)
        audit.add(
            "x_source_design",
            "fail" if x_errors else "pass",
            "; ".join(x_errors)
            if x_errors
            else (
                "X CDP access, retention and concentration gates are explicit"
                if x_via_cdp
                else "X access basis, retention rule and event/conversation gates are explicit"
            ),
            "design",
        )
        if x_via_cdp and not x_errors and sure_engine.platform_review_expired("x"):
            audit.add(
                "x_policy_review",
                "warn",
                "X platform policy review is expired; capture continues at reduced cadence "
                "with a scheduled re-review",
                "design",
            )
    youtube_planned = any(
        str(row.get("source_family", "")).strip().lower() == "youtube" for row in source_rows
    )
    if youtube_planned:
        youtube_errors = _validate_youtube_config(study if isinstance(study, dict) else None)
        audit.add(
            "youtube_source_design",
            "fail" if youtube_errors else "pass",
            "; ".join(youtube_errors)
            if youtube_errors
            else "YouTube access basis, refresh rule and channel/video gates are explicit",
            "design",
        )
    for adapter_name in MARKETPLACE_ADAPTERS:
        adapter_planned = any(
            str(row.get("source_family", "")).strip().lower() == adapter_name
            for row in source_rows
        )
        if not adapter_planned:
            continue
        adapter_errors = _validate_marketplace_config(
            study if isinstance(study, dict) else None, adapter_name
        )
        audit.add(
            f"{adapter_name}_source_design",
            "fail" if adapter_errors else "pass",
            "; ".join(adapter_errors)
            if adapter_errors
            else (
                f"{adapter_name} access basis, product hierarchy, transaction status "
                "and concentration gates are explicit"
            ),
            "design",
        )
    kickstarter_planned = any(
        str(row.get("source_family", "")).strip().lower() == "kickstarter"
        for row in source_rows
    )
    if kickstarter_planned:
        kickstarter_config = _source_adapter_config(
            study if isinstance(study, dict) else None, "kickstarter"
        )
        kickstarter_errors = _validate_kickstarter_config(
            study if isinstance(study, dict) else None
        )
        kickstarter_via_cdp = _is_cdp_adapter(kickstarter_config)
        audit.add(
            "kickstarter_source_design",
            "fail" if kickstarter_errors else "pass",
            "; ".join(kickstarter_errors)
            if kickstarter_errors
            else (
                "Kickstarter CDP access, retention and concentration gates are explicit"
                if kickstarter_via_cdp
                else (
                    "Kickstarter access basis, backer-data boundary, campaign hierarchy "
                    "and concentration gates are explicit"
                )
            ),
            "design",
        )
        if (
            kickstarter_via_cdp
            and not kickstarter_errors
            and sure_engine.platform_review_expired("kickstarter")
        ):
            audit.add(
                "kickstarter_policy_review",
                "warn",
                "Kickstarter platform policy review is expired; capture continues at reduced "
                "cadence with a scheduled re-review",
                "design",
            )

    cdp_adapter_names = sorted(
        {
            str(row.get("source_family", "")).strip().lower()
            for row in source_rows
        }
        - {"", "x", "twitter", "kickstarter"}
    )
    for adapter_name in cdp_adapter_names:
        adapter_config = _source_adapter_config(
            study if isinstance(study, dict) else None, adapter_name
        )
        if not _is_cdp_adapter(adapter_config):
            continue
        adapter_errors = _validate_cdp_source_config(
            study if isinstance(study, dict) else None, adapter_name
        )
        audit.add(
            f"{adapter_name}_source_design",
            "fail" if adapter_errors else "pass",
            "; ".join(adapter_errors)
            if adapter_errors
            else f"{adapter_name} CDP access, retention and concentration gates are explicit",
            "design",
        )
        if (
            not adapter_errors
            and sure_engine.platform_review_expired(adapter_name)
        ):
            audit.add(
                f"{adapter_name}_policy_review",
                "warn",
                f"{adapter_name} platform policy review is expired; capture continues at "
                "reduced cadence with a scheduled re-review",
                "design",
            )

    plan_mode = ""
    if isinstance(study, dict) and isinstance(study.get("plan"), dict):
        plan_mode = str(study["plan"].get("mode", "standard"))
    if plan_mode == "unnamed_experience":
        lexicon_errors: list[str] = []
        lexicon_path = paths["sources"].parent / "lexicon.csv"
        lexicon_rows: list[dict[str, str]] = []
        if not lexicon_path.is_file():
            lexicon_errors.append("missing 01-sources/lexicon.csv")
        else:
            with lexicon_path.open(encoding="utf-8-sig", newline="") as handle:
                lexicon_rows = list(csv.DictReader(handle))
            valid_rows = [
                row
                for row in lexicon_rows
                if all(
                    str(row.get(column, "")).strip()
                    for column in ("term", "term_type", "grounding_path", "expected_signal")
                )
            ]
            unknown_paths = sorted(
                {
                    str(row.get("grounding_path", "")).strip()
                    for row in valid_rows
                }
                - GROUNDING_PATHS
            )
            unknown_types = sorted(
                {str(row.get("term_type", "")).strip() for row in valid_rows} - LEXICON_TERM_TYPES
            )
            if unknown_paths:
                lexicon_errors.append("unknown grounding paths: " + ", ".join(unknown_paths))
            if unknown_types:
                lexicon_errors.append("unknown term types: " + ", ".join(unknown_types))
            if len(valid_rows) < LEXICON_MIN_TERMS:
                lexicon_errors.append(
                    f"{len(valid_rows)} valid terms is below the required {LEXICON_MIN_TERMS}"
                )
            covered_paths = {
                str(row.get("grounding_path", "")).strip() for row in valid_rows
            } & GROUNDING_PATHS
            if len(covered_paths) < LEXICON_MIN_PATHS:
                lexicon_errors.append(
                    f"{len(covered_paths)} grounding path(s) covered; at least "
                    f"{LEXICON_MIN_PATHS} required"
                )
            if "psychophysical" in covered_paths:
                space_path = paths["sources"].parent / "experience-space.csv"
                if not space_path.is_file():
                    lexicon_errors.append(
                        "psychophysical path used but 01-sources/experience-space.csv is missing"
                    )
                else:
                    with space_path.open(encoding="utf-8-sig", newline="") as handle:
                        space_rows = [
                            row
                            for row in csv.DictReader(handle)
                            if str(row.get("dimension", "")).strip()
                        ]
                    if not space_rows:
                        lexicon_errors.append(
                            "experience-space.csv has no stimulus dimensions"
                        )
        audit.metrics["lexicon_terms"] = len(lexicon_rows)
        audit.add(
            "lexicon_grounding",
            "fail" if lexicon_errors else "pass",
            "; ".join(lexicon_errors)
            if lexicon_errors
            else (
                f"{len(lexicon_rows)} lexicon terms ground the study across "
                f"{len({str(row.get('grounding_path', '')).strip() for row in lexicon_rows} & GROUNDING_PATHS)} paths"
            ),
            "design",
        )
    return study if isinstance(study, dict) else None
