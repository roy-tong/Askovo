"""Askovo package module: ``askovo.audit.platform_checks``."""
from __future__ import annotations

from typing import Any
from collections import Counter

from askovo.audit.models import (
    Audit,
    COMMERCE_COMPLETENESS,
    COMMERCE_CONTENT_TYPES,
    COMMERCE_TRANSACTION_STATUSES,
    KICKSTARTER_CAMPAIGN_STATUSES,
    KICKSTARTER_COMMERCIAL_STATUSES,
    KICKSTARTER_CONTENT_TYPES,
    KICKSTARTER_PRIVACY_STATUSES,
    KICKSTARTER_REQUIRED,
    MARKETPLACE_REQUIRED,
    X_POST_TYPES,
    X_REQUIRED,
    YOUTUBE_CONTENT_TYPES,
    YOUTUBE_REQUIRED,
    _is_missing,
    _missing_fields,
)
from askovo.audit.platform_config import (
    _count_label,
    _date_has_expired,
    _is_kickstarter_record,
    _is_marketplace_record,
    _is_x_record,
    _is_youtube_record,
    _record_connector_errors,
    _source_adapter_config,
    _source_day,
    _source_month,
    _validate_kickstarter_config,
    _validate_marketplace_config,
    _validate_x_config,
    _validate_youtube_config,
)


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
