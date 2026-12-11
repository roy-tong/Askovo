# Source fragment 2 of askovo.py; executed by the facade.
from __future__ import annotations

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
def _check_x_evidence(
    audit: Audit, records: list[dict[str, Any]], study: dict[str, Any] | None
) -> None:
    x_records = [record for record in records if _is_x_record(record)]
    if not x_records:
        return
    errors = _validate_x_config(study)
    conversation_counts: Counter[str] = Counter()
    day_counts: Counter[str] = Counter()
    repost_count = 0
    for record in x_records:
        record_id = str(record.get("record_id", "<unknown>"))
        missing = _missing_fields(record, X_REQUIRED)
        if missing:
            errors.append(f"{record_id} missing X provenance: " + ", ".join(missing))
            continue
        errors.extend(_record_connector_errors(record, study, "x"))
        if str(record.get("source_family", "")).strip().lower() != "x":
            errors.append(f"{record_id} must use source_family=x")
        post_type = str(record.get("x_post_type", "")).strip().lower()
        if post_type not in X_POST_TYPES:
            errors.append(f"{record_id} x_post_type must be one of: " + ", ".join(sorted(X_POST_TYPES)))
        if str(record.get("content_status", "")).strip().lower() != "present":
            errors.append(
                f"{record_id} content_status is not present; remove it from claim-eligible evidence"
            )
        if post_type == "repost":
            repost_count += 1
            if str(record.get("evidence_level", "")) != "E0":
                errors.append(f"{record_id} is a repost and may only be coded E0")
        conversation_counts[str(record["conversation_id"]).strip()] += 1
        day_counts[_source_day(record["created_at"])] += 1

    config = _source_adapter_config(study, "x")
    conversation_share = (
        max(conversation_counts.values()) / len(x_records) if conversation_counts else 0.0
    )
    day_share = max(day_counts.values()) / len(x_records) if day_counts else 0.0
    repost_share = repost_count / len(x_records) if x_records else 0.0
    if config is not None and not _validate_x_config(study):
        min_conversations = int(config["min_unique_conversations"])
        min_days = int(config["min_unique_days"])
        if len(conversation_counts) < min_conversations:
            errors.append(
                f"{len(conversation_counts)} unique X conversations is below configured minimum {min_conversations}"
            )
        if len(day_counts) < min_days:
            errors.append(f"{len(day_counts)} unique X days is below configured minimum {min_days}")
        if conversation_share > float(config["max_conversation_share"]):
            errors.append(
                f"dominant X conversation share {conversation_share:.1%} exceeds "
                f"{float(config['max_conversation_share']):.1%}"
            )
        if repost_share > float(config["max_repost_share"]):
            errors.append(
                f"X repost share {repost_share:.1%} exceeds {float(config['max_repost_share']):.1%}"
            )
        if day_share > float(config["max_single_day_share"]):
            errors.append(
                f"dominant X day share {day_share:.1%} exceeds {float(config['max_single_day_share']):.1%}"
            )
    audit.metrics["x"] = {
        "records": len(x_records),
        "unique_conversations": len(conversation_counts),
        "unique_days": len(day_counts),
        "dominant_conversation_share": round(conversation_share, 6),
        "dominant_day_share": round(day_share, 6),
        "repost_share": round(repost_share, 6),
    }
    audit.add(
        "x_evidence",
        "fail" if errors else "pass",
        "; ".join(errors)
        if errors
        else (
            f"{_count_label(len(x_records), 'record')} with provenance across "
            f"{_count_label(len(conversation_counts), 'conversation')} and "
            f"{_count_label(len(day_counts), 'day')}"
        ),
        "evidence",
    )
def _check_youtube_evidence(
    audit: Audit, records: list[dict[str, Any]], study: dict[str, Any] | None
) -> None:
    youtube_records = [record for record in records if _is_youtube_record(record)]
    if not youtube_records:
        return
    errors = _validate_youtube_config(study)
    channel_counts: Counter[str] = Counter()
    video_counts: Counter[str] = Counter()
    for record in youtube_records:
        record_id = str(record.get("record_id", "<unknown>"))
        missing = _missing_fields(record, YOUTUBE_REQUIRED)
        if missing:
            errors.append(f"{record_id} missing YouTube provenance: " + ", ".join(missing))
            continue
        errors.extend(_record_connector_errors(record, study, "youtube"))
        if str(record.get("source_family", "")).strip().lower() != "youtube":
            errors.append(f"{record_id} must use source_family=youtube")
        content_type = str(record.get("youtube_content_type", "")).strip().lower()
        if content_type not in YOUTUBE_CONTENT_TYPES:
            errors.append(
                f"{record_id} youtube_content_type must be one of: "
                + ", ".join(sorted(YOUTUBE_CONTENT_TYPES))
            )
        if str(record.get("content_status", "")).strip().lower() != "present":
            errors.append(
                f"{record_id} content_status is not present; remove it from claim-eligible evidence"
            )
        if _date_has_expired(record.get("refresh_due_at")):
            errors.append(f"{record_id} refresh_due_at has passed or is invalid")
        if content_type in {"top_level_comment", "reply"} and _is_missing(record.get("comment_thread_id")):
            errors.append(f"{record_id} comment_thread_id is required for comments")
        if content_type == "reply" and _is_missing(record.get("parent_id")):
            errors.append(f"{record_id} parent_id is required for replies")
        if content_type == "transcript_segment" and _is_missing(record.get("transcript_access_basis")):
            errors.append(f"{record_id} transcript_access_basis is required for transcript segments")
        channel_counts[str(record["source_channel"]).strip()] += 1
        video_counts[str(record["youtube_video_id"]).strip()] += 1

    config = _source_adapter_config(study, "youtube")
    channel_share = max(channel_counts.values()) / len(youtube_records) if channel_counts else 0.0
    video_share = max(video_counts.values()) / len(youtube_records) if video_counts else 0.0
    if config is not None and not _validate_youtube_config(study):
        min_channels = int(config["min_unique_channels"])
        min_videos = int(config["min_unique_videos"])
        if len(channel_counts) < min_channels:
            errors.append(
                f"{len(channel_counts)} unique YouTube channels is below configured minimum {min_channels}"
            )
        if len(video_counts) < min_videos:
            errors.append(
                f"{len(video_counts)} unique YouTube videos is below configured minimum {min_videos}"
            )
        if channel_share > float(config["max_channel_share"]):
            errors.append(
                f"dominant YouTube channel share {channel_share:.1%} exceeds "
                f"{float(config['max_channel_share']):.1%}"
            )
        if video_share > float(config["max_video_share"]):
            errors.append(
                f"dominant YouTube video share {video_share:.1%} exceeds "
                f"{float(config['max_video_share']):.1%}"
            )
    audit.metrics["youtube"] = {
        "records": len(youtube_records),
        "unique_channels": len(channel_counts),
        "unique_videos": len(video_counts),
        "dominant_channel_share": round(channel_share, 6),
        "dominant_video_share": round(video_share, 6),
    }
    audit.add(
        "youtube_evidence",
        "fail" if errors else "pass",
        "; ".join(errors)
        if errors
        else (
            f"{_count_label(len(youtube_records), 'record')} with provenance across "
            f"{_count_label(len(channel_counts), 'channel')} and "
            f"{_count_label(len(video_counts), 'video')}"
        ),
        "evidence",
    )
def _check_marketplace_evidence(
    audit: Audit,
    records: list[dict[str, Any]],
    study: dict[str, Any] | None,
    adapter_name: str,
) -> None:
    marketplace_records = [
        record for record in records if _is_marketplace_record(record, adapter_name)
    ]
    if not marketplace_records:
        return
    errors = _validate_marketplace_config(study, adapter_name)
    product_counts: Counter[str] = Counter()
    store_counts: Counter[str] = Counter()
    brand_counts: Counter[str] = Counter()
    month_counts: Counter[str] = Counter()
    for record in marketplace_records:
        record_id = str(record.get("record_id", "<unknown>"))
        missing = _missing_fields(record, MARKETPLACE_REQUIRED)
        if missing:
            errors.append(
                f"{record_id} missing {adapter_name} commerce provenance: "
                + ", ".join(missing)
            )
            continue
        errors.extend(_record_connector_errors(record, study, adapter_name))
        if str(record.get("source_family", "")).strip().lower() != adapter_name:
            errors.append(f"{record_id} must use source_family={adapter_name}")
        content_type = str(record.get("commerce_content_type", "")).strip().lower()
        transaction_status = str(record.get("commerce_transaction_status", "")).strip().lower()
        completeness = str(record.get("source_completeness", "")).strip().lower()
        evidence_level = str(record.get("evidence_level", ""))
        if content_type not in COMMERCE_CONTENT_TYPES:
            errors.append(
                f"{record_id} commerce_content_type must be one of: "
                + ", ".join(sorted(COMMERCE_CONTENT_TYPES))
            )
        if transaction_status not in COMMERCE_TRANSACTION_STATUSES:
            errors.append(
                f"{record_id} commerce_transaction_status must be one of: "
                + ", ".join(sorted(COMMERCE_TRANSACTION_STATUSES))
            )
        if completeness not in COMMERCE_COMPLETENESS:
            errors.append(
                f"{record_id} source_completeness must be one of: "
                + ", ".join(sorted(COMMERCE_COMPLETENESS))
            )
        if str(record.get("content_status", "")).strip().lower() != "present":
            errors.append(
                f"{record_id} content_status is not present; remove it from claim-eligible evidence"
            )
        if content_type in {"rating_only", "seller_response"} and evidence_level != "E0":
            errors.append(f"{record_id} {content_type} may only be coded E0")
        if content_type in {"review_snippet", "review_topic"} and evidence_level not in {
            "E0",
            "E1",
            "E2",
        }:
            errors.append(f"{record_id} {content_type} may only be coded E0, E1, or E2")
        if content_type == "question" and evidence_level not in {"E0", "E1"}:
            errors.append(f"{record_id} a commerce question may only be coded E0 or E1")
        if completeness == "rating_only" and evidence_level != "E0":
            errors.append(f"{record_id} rating-only evidence may only be coded E0")
        if completeness == "snippet" and evidence_level not in {"E0", "E1", "E2"}:
            errors.append(f"{record_id} a truncated snippet may only be coded E0, E1, or E2")
        if transaction_status in {"vine_free_product", "incentivized_disclosed"} and evidence_level in {
            "E4+",
            "E5",
        }:
            errors.append(
                f"{record_id} {transaction_status} cannot support paid intent or realized purchase"
            )
        product_counts[str(record["commerce_product_id"]).strip()] += 1
        store_counts[str(record["commerce_store_id"]).strip()] += 1
        brand_counts[str(record["commerce_brand"]).strip().lower()] += 1
        month_counts[_source_month(record["created_at"])] += 1

    total = len(marketplace_records)
    product_share = max(product_counts.values()) / total if product_counts else 0.0
    store_share = max(store_counts.values()) / total if store_counts else 0.0
    brand_share = max(brand_counts.values()) / total if brand_counts else 0.0
    month_share = max(month_counts.values()) / total if month_counts else 0.0
    config = _source_adapter_config(study, adapter_name)
    if config is not None and not _validate_marketplace_config(study, adapter_name):
        for label, counts, field_name in (
            ("products", product_counts, "min_unique_products"),
            ("stores", store_counts, "min_unique_stores"),
            ("brands", brand_counts, "min_unique_brands"),
        ):
            minimum = int(config[field_name])
            if len(counts) < minimum:
                errors.append(
                    f"{len(counts)} unique {adapter_name} {label} is below configured minimum {minimum}"
                )
        for label, share, field_name in (
            ("product", product_share, "max_product_share"),
            ("store", store_share, "max_store_share"),
            ("brand", brand_share, "max_brand_share"),
            ("month", month_share, "max_single_month_share"),
        ):
            maximum = float(config[field_name])
            if share > maximum:
                errors.append(
                    f"dominant {adapter_name} {label} share {share:.1%} exceeds {maximum:.1%}"
                )
    audit.metrics[adapter_name] = {
        "records": total,
        "unique_products": len(product_counts),
        "unique_stores": len(store_counts),
        "unique_brands": len(brand_counts),
        "unique_months": len(month_counts),
        "dominant_product_share": round(product_share, 6),
        "dominant_store_share": round(store_share, 6),
        "dominant_brand_share": round(brand_share, 6),
        "dominant_month_share": round(month_share, 6),
    }
    audit.add(
        f"{adapter_name}_evidence",
        "fail" if errors else "pass",
        "; ".join(errors)
        if errors
        else (
            f"{_count_label(total, 'record')} with product/variant provenance across "
            f"{_count_label(len(product_counts), 'product')}, "
            f"{_count_label(len(store_counts), 'store')}, and "
            f"{_count_label(len(brand_counts), 'brand')}"
        ),
        "evidence",
    )
def _check_kickstarter_evidence(
    audit: Audit, records: list[dict[str, Any]], study: dict[str, Any] | None
) -> None:
    kickstarter_records = [record for record in records if _is_kickstarter_record(record)]
    if not kickstarter_records:
        return
    errors = _validate_kickstarter_config(study)
    campaign_counts: Counter[str] = Counter()
    creator_counts: Counter[str] = Counter()
    day_counts: Counter[str] = Counter()
    for record in kickstarter_records:
        record_id = str(record.get("record_id", "<unknown>"))
        missing = _missing_fields(record, KICKSTARTER_REQUIRED)
        if missing:
            errors.append(
                f"{record_id} missing Kickstarter provenance: " + ", ".join(missing)
            )
            continue
        errors.extend(_record_connector_errors(record, study, "kickstarter"))
        if str(record.get("source_family", "")).strip().lower() != "kickstarter":
            errors.append(f"{record_id} must use source_family=kickstarter")
        content_type = str(record.get("kickstarter_content_type", "")).strip().lower()
        campaign_status = str(record.get("campaign_status", "")).strip().lower()
        commercial_status = str(record.get("commercial_status", "")).strip().lower()
        privacy_status = str(record.get("privacy_status", "")).strip().lower()
        evidence_level = str(record.get("evidence_level", ""))
        if content_type not in KICKSTARTER_CONTENT_TYPES:
            errors.append(
                f"{record_id} kickstarter_content_type must be one of: "
                + ", ".join(sorted(KICKSTARTER_CONTENT_TYPES))
            )
        if campaign_status not in KICKSTARTER_CAMPAIGN_STATUSES:
            errors.append(
                f"{record_id} campaign_status must be one of: "
                + ", ".join(sorted(KICKSTARTER_CAMPAIGN_STATUSES))
            )
        if commercial_status not in KICKSTARTER_COMMERCIAL_STATUSES:
            errors.append(
                f"{record_id} commercial_status must be one of: "
                + ", ".join(sorted(KICKSTARTER_COMMERCIAL_STATUSES))
            )
        if privacy_status not in KICKSTARTER_PRIVACY_STATUSES:
            errors.append(
                f"{record_id} privacy_status must be one of: "
                + ", ".join(sorted(KICKSTARTER_PRIVACY_STATUSES))
            )
        if str(record.get("content_status", "")).strip().lower() != "present":
            errors.append(
                f"{record_id} content_status is not present; remove it from claim-eligible evidence"
            )
        if content_type in {"campaign_page", "creator_update", "faq", "tracker_snapshot"} and evidence_level != "E0":
            errors.append(f"{record_id} {content_type} is creator/aggregate context and may only be coded E0")
        if content_type == "funding_snapshot" and evidence_level not in {"E0", "E4+"}:
            errors.append(f"{record_id} funding_snapshot may only be coded E0 or E4+")
        if content_type == "funding_snapshot" and commercial_status != "public_aggregate":
            errors.append(f"{record_id} funding_snapshot requires commercial_status=public_aggregate")
        if commercial_status in {"pledged", "pledge_adjusted", "public_aggregate"} and evidence_level == "E5":
            errors.append(
                f"{record_id} {commercial_status} is not realized use and cannot be coded E5"
            )
        if content_type in {"pledge_record", "refund_record", "fulfillment_record"} and privacy_status == "public":
            errors.append(
                f"{record_id} private backer records must be deidentified or aggregated before evidence use"
            )
        campaign_counts[str(record["campaign_id"]).strip()] += 1
        creator_counts[str(record["creator_id"]).strip()] += 1
        day_counts[_source_day(record["created_at"])] += 1

    total = len(kickstarter_records)
    campaign_share = max(campaign_counts.values()) / total if campaign_counts else 0.0
    creator_share = max(creator_counts.values()) / total if creator_counts else 0.0
    day_share = max(day_counts.values()) / total if day_counts else 0.0
    config = _source_adapter_config(study, "kickstarter")
    if config is not None and not _validate_kickstarter_config(study):
        min_campaigns = int(config["min_unique_campaigns"])
        min_creators = int(config["min_unique_creators"])
        if len(campaign_counts) < min_campaigns:
            errors.append(
                f"{len(campaign_counts)} unique Kickstarter campaigns is below configured minimum {min_campaigns}"
            )
        if len(creator_counts) < min_creators:
            errors.append(
                f"{len(creator_counts)} unique Kickstarter creators is below configured minimum {min_creators}"
            )
        for label, share, field_name in (
            ("campaign", campaign_share, "max_campaign_share"),
            ("creator", creator_share, "max_creator_share"),
            ("day", day_share, "max_single_day_share"),
        ):
            maximum = float(config[field_name])
            if share > maximum:
                errors.append(
                    f"dominant Kickstarter {label} share {share:.1%} exceeds {maximum:.1%}"
                )
    audit.metrics["kickstarter"] = {
        "records": total,
        "unique_campaigns": len(campaign_counts),
        "unique_creators": len(creator_counts),
        "unique_days": len(day_counts),
        "dominant_campaign_share": round(campaign_share, 6),
        "dominant_creator_share": round(creator_share, 6),
        "dominant_day_share": round(day_share, 6),
    }
    audit.add(
        "kickstarter_evidence",
        "fail" if errors else "pass",
        "; ".join(errors)
        if errors
        else (
            f"{_count_label(total, 'record')} with campaign provenance across "
            f"{_count_label(len(campaign_counts), 'campaign')} and "
            f"{_count_label(len(creator_counts), 'creator')}"
        ),
        "evidence",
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
