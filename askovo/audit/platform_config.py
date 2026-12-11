"""Askovo package module: ``askovo.audit.platform_config``."""
from __future__ import annotations

from typing import Any
from datetime import datetime
import json
from datetime import timezone

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import sure_engine  # noqa: E402

from askovo.audit.models import (
    CDP_COLLECTION_MODE,
    CDP_CONFIG_REQUIRED,
    CDP_TRANSPORT_ACCESS_BASIS,
    CDP_TRANSPORT_CONNECTOR_ID,
    CDP_TRANSPORT_LICENSE,
    KICKSTARTER_ACCESS_BASES,
    KICKSTARTER_CONFIG_REQUIRED,
    MARKETPLACE_ACCESS_BASES,
    MARKETPLACE_CONFIG_REQUIRED,
    REDDIT_ACCESS_BASES,
    REDDIT_COLLECTION_MODES,
    REDDIT_CONFIG_REQUIRED,
    X_ACCESS_BASES,
    X_CONFIG_REQUIRED,
    YOUTUBE_ACCESS_BASES,
    YOUTUBE_CONFIG_REQUIRED,
    _connector_index,
    _missing_fields,
)


def _reddit_config(study: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(study, dict):
        return None
    adapters = study.get("source_adapters")
    if not isinstance(adapters, dict):
        return None
    reddit = adapters.get("reddit")
    return reddit if isinstance(reddit, dict) else None


def _source_adapter_config(
    study: dict[str, Any] | None, adapter_name: str
) -> dict[str, Any] | None:
    if not isinstance(study, dict):
        return None
    adapters = study.get("source_adapters")
    if not isinstance(adapters, dict):
        return None
    config = adapters.get(adapter_name)
    return config if isinstance(config, dict) else None


def _is_cdp_adapter(config: dict[str, Any] | None) -> bool:
    """First-party CDP transport is identified by form, not by platform name."""
    return isinstance(config, dict) and (
        config.get("access_basis") == CDP_TRANSPORT_ACCESS_BASIS
        and config.get("connector_id") == CDP_TRANSPORT_CONNECTOR_ID
    )


def _validate_reddit_config(study: dict[str, Any] | None) -> list[str]:
    errors = _validate_source_adapter_config(
        study, "reddit", REDDIT_CONFIG_REQUIRED, REDDIT_ACCESS_BASES
    )
    config = _reddit_config(study)
    if errors or config is None:
        return errors
    try:
        if int(config.get("min_unique_subreddits", 0)) < 1:
            errors.append("reddit min_unique_subreddits must be at least 1")
        if int(config.get("min_unique_threads", 0)) < 1:
            errors.append("reddit min_unique_threads must be at least 1")
        max_subreddit_share = float(config.get("max_subreddit_share", 0))
        max_thread_share = float(config.get("max_thread_share", 0))
        if not 0 < max_subreddit_share <= 1:
            errors.append("reddit max_subreddit_share must be in (0, 1]")
        if not 0 < max_thread_share <= 1:
            errors.append("reddit max_thread_share must be in (0, 1]")
    except (TypeError, ValueError):
        errors.append("reddit numeric thresholds must be valid numbers")
    return errors


def _is_reddit_record(record: dict[str, Any]) -> bool:
    source_family = str(record.get("source_family", "")).strip().lower()
    source_platform = str(record.get("source_platform", "")).strip().lower()
    return source_family == "reddit" or source_platform in {
        "reddit",
        "reddit.com",
        "www.reddit.com",
    }


def _validate_connector_selection(
    adapter_name: str, config: dict[str, Any]
) -> list[str]:
    errors: list[str] = []
    try:
        registry = _connector_index()
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return [f"cannot load open-source connector registry: {exc}"]

    connector_id = str(config.get("connector_id", "")).strip()
    selected = registry.get(connector_id)
    if selected is None:
        return [
            f"{adapter_name} connector_id {connector_id or '<empty>'} is not in "
            "assets/open-source-connectors.json"
        ]
    if selected.get("platform") != adapter_name:
        errors.append(
            f"{adapter_name} connector {connector_id} belongs to platform "
            f"{selected.get('platform')}"
        )

    decision = str(selected.get("decision", ""))
    if decision == "blocked":
        errors.append(f"{adapter_name} connector {connector_id} is blocked by the registry")
    elif decision not in {"supported", "historical_only"}:
        errors.append(f"{adapter_name} connector {connector_id} has unknown decision {decision}")

    expected_revision = str(selected.get("reviewed_revision", ""))
    if str(config.get("connector_revision", "")) != expected_revision:
        errors.append(
            f"{adapter_name} connector_revision is not the reviewed revision "
            f"{expected_revision} for {connector_id}"
        )
    expected_license = str(selected.get("license", ""))
    if str(config.get("connector_license", "")) != expected_license:
        errors.append(
            f"{adapter_name} connector_license must be {expected_license} for {connector_id}"
        )

    access_basis = str(config.get("access_basis", ""))
    allowed_access_bases = {
        str(value) for value in selected.get("allowed_access_bases", [])
    }
    if access_basis not in allowed_access_bases:
        expected = ", ".join(sorted(allowed_access_bases)) or "none"
        errors.append(
            f"{adapter_name} access_basis {access_basis or '<empty>'} is not permitted "
            f"for {connector_id}; expected {expected}"
        )

    policy_status = str(config.get("policy_status", ""))
    expected_policy_status = (
        "historical_data_only" if decision == "historical_only" else "approved_for_study"
    )
    if policy_status != expected_policy_status:
        errors.append(
            f"{adapter_name} policy_status must be {expected_policy_status} "
            f"for connector decision {decision}"
        )
    if decision == "historical_only" and config.get("collection_mode") != "historical_search":
        errors.append(
            f"{adapter_name} historical-only connector requires collection_mode=historical_search"
        )

    try:
        datetime.fromisoformat(str(config.get("data_rights_reviewed_at", ""))[:10])
    except ValueError:
        errors.append(f"{adapter_name} data_rights_reviewed_at must be an ISO date")
    return errors


def _validate_cdp_transport_config(adapter_name: str, config: dict[str, Any]) -> list[str]:
    """Validate the first-party CDP transport declaration for one platform.

    Eligibility comes from the platform catalog (cdp: true, not blocked, review
    current); the open-source connector registry is not consulted because the
    CDP transport runs no third-party collection code.
    """
    errors: list[str] = []
    entry = sure_engine.platform_index().get(adapter_name)
    if not entry or not entry.get("cdp") or entry.get("decision") == "blocked":
        errors.append(
            f"{adapter_name} access_basis {CDP_TRANSPORT_ACCESS_BASIS} is not enabled "
            "by the platform catalog (cdp: true required)"
        )
        return errors
    if config.get("collection_mode") != CDP_COLLECTION_MODE:
        errors.append(
            f"{adapter_name} CDP transport requires collection_mode={CDP_COLLECTION_MODE}"
        )
    if config.get("connector_revision") != sure_engine.VERSION:
        errors.append(
            f"{adapter_name} connector_revision must be the engine version "
            f"{sure_engine.VERSION} that stamps CDP run manifests; migrate with "
            f"`askovo study STUDY set --field source_adapters.{adapter_name}.connector_revision "
            f"--value-json '\"current\"'`"
        )
    if config.get("connector_license") != CDP_TRANSPORT_LICENSE:
        errors.append(f"{adapter_name} connector_license must be {CDP_TRANSPORT_LICENSE}")
    if config.get("policy_status") != "approved_for_study":
        errors.append(f"{adapter_name} policy_status must be approved_for_study")
    return errors


def _validate_source_adapter_config(
    study: dict[str, Any] | None,
    adapter_name: str,
    required: set[str],
    access_bases: set[str],
) -> list[str]:
    config = _source_adapter_config(study, adapter_name)
    if config is None:
        return [f"missing study.json source_adapters.{adapter_name}"]
    errors: list[str] = []
    missing = _missing_fields(config, required)
    if missing:
        errors.append(f"{adapter_name} adapter missing: " + ", ".join(missing))
        return errors
    if config.get("enabled") is not True:
        errors.append(f"source_adapters.{adapter_name}.enabled must be true")
    if config.get("researcher_role") != "external_third_party":
        errors.append(f"{adapter_name} researcher_role must be external_third_party")
    is_cdp_transport = (
        config.get("access_basis") == CDP_TRANSPORT_ACCESS_BASIS
        and config.get("connector_id") == CDP_TRANSPORT_CONNECTOR_ID
    )
    if is_cdp_transport:
        # First-party CDP transport: catalog eligibility instead of the
        # scripted-connector enums and registry.
        errors.extend(_validate_cdp_transport_config(adapter_name, config))
    else:
        if config.get("collection_mode") not in REDDIT_COLLECTION_MODES:
            errors.append(
                f"{adapter_name} collection_mode must be one of: "
                + ", ".join(sorted(REDDIT_COLLECTION_MODES))
            )
        if config.get("access_basis") not in access_bases:
            errors.append(
                f"{adapter_name} access_basis must be one of: " + ", ".join(sorted(access_bases))
            )
        errors.extend(_validate_connector_selection(adapter_name, config))
    if config.get("require_original_source") is not True:
        errors.append(f"{adapter_name} require_original_source must be true")
    if config.get("treat_ai_summaries_as_discovery_only") is not True:
        errors.append(f"{adapter_name} AI summaries must be discovery-only")
    try:
        datetime.fromisoformat(str(config.get("terms_reviewed_at", ""))[:10])
    except ValueError:
        errors.append(f"{adapter_name} terms_reviewed_at must be an ISO date")
    return errors


def _validate_cdp_source_config(
    study: dict[str, Any] | None, adapter_name: str
) -> list[str]:
    errors = _validate_source_adapter_config(
        study, adapter_name, CDP_CONFIG_REQUIRED, {CDP_TRANSPORT_ACCESS_BASIS}
    )
    config = _source_adapter_config(study, adapter_name)
    if errors or config is None:
        return errors
    if config.get("allow_personal_data") is not False:
        errors.append(f"{adapter_name} allow_personal_data must be false")
    try:
        if int(config.get("min_unique_contexts", 0)) < 1:
            errors.append(f"{adapter_name} min_unique_contexts must be at least 1")
        for field_name in ("max_context_share", "max_single_day_share"):
            value = float(config.get(field_name, 0))
            if not 0 < value <= 1:
                errors.append(f"{adapter_name} {field_name} must be in (0, 1]")
    except (TypeError, ValueError):
        errors.append(f"{adapter_name} numeric thresholds must be valid numbers")
    return errors


def _record_connector_errors(
    record: dict[str, Any], study: dict[str, Any] | None, adapter_name: str
) -> list[str]:
    config = _source_adapter_config(study, adapter_name)
    if config is None:
        return []
    record_id = str(record.get("record_id", "<unknown>"))
    errors: list[str] = []
    if record.get("connector_id") != config.get("connector_id"):
        errors.append(
            f"{record_id} connector_id does not match source_adapters.{adapter_name}"
        )
    if record.get("connector_revision") != config.get("connector_revision"):
        errors.append(
            f"{record_id} connector_revision does not match source_adapters.{adapter_name}"
        )
    return errors


def _validate_x_config(study: dict[str, Any] | None) -> list[str]:
    config = _source_adapter_config(study, "x")
    if _is_cdp_adapter(config):
        return _validate_cdp_source_config(study, "x")
    errors = _validate_source_adapter_config(study, "x", X_CONFIG_REQUIRED, X_ACCESS_BASES)
    config = _source_adapter_config(study, "x")
    if errors or config is None:
        return errors
    try:
        if int(config.get("min_unique_conversations", 0)) < 1:
            errors.append("x min_unique_conversations must be at least 1")
        if int(config.get("min_unique_days", 0)) < 1:
            errors.append("x min_unique_days must be at least 1")
        for field_name in ("max_conversation_share", "max_repost_share", "max_single_day_share"):
            value = float(config.get(field_name, 0))
            if not 0 < value <= 1:
                errors.append(f"x {field_name} must be in (0, 1]")
    except (TypeError, ValueError):
        errors.append("x numeric thresholds must be valid numbers")
    return errors


def _validate_youtube_config(study: dict[str, Any] | None) -> list[str]:
    config = _source_adapter_config(study, "youtube")
    if _is_cdp_adapter(config):
        return _validate_cdp_source_config(study, "youtube")
    errors = _validate_source_adapter_config(
        study, "youtube", YOUTUBE_CONFIG_REQUIRED, YOUTUBE_ACCESS_BASES
    )
    config = _source_adapter_config(study, "youtube")
    if errors or config is None:
        return errors
    try:
        if int(config.get("min_unique_channels", 0)) < 1:
            errors.append("youtube min_unique_channels must be at least 1")
        if int(config.get("min_unique_videos", 0)) < 1:
            errors.append("youtube min_unique_videos must be at least 1")
        for field_name in ("max_channel_share", "max_video_share"):
            value = float(config.get(field_name, 0))
            if not 0 < value <= 1:
                errors.append(f"youtube {field_name} must be in (0, 1]")
    except (TypeError, ValueError):
        errors.append("youtube numeric thresholds must be valid numbers")
    return errors


def _validate_marketplace_config(
    study: dict[str, Any] | None, adapter_name: str
) -> list[str]:
    errors = _validate_source_adapter_config(
        study,
        adapter_name,
        MARKETPLACE_CONFIG_REQUIRED,
        MARKETPLACE_ACCESS_BASES[adapter_name],
    )
    config = _source_adapter_config(study, adapter_name)
    if errors or config is None:
        return errors
    if config.get("require_variant_id") is not True:
        errors.append(f"{adapter_name} require_variant_id must be true")
    try:
        for field_name in ("min_unique_products", "min_unique_stores", "min_unique_brands"):
            if int(config.get(field_name, 0)) < 1:
                errors.append(f"{adapter_name} {field_name} must be at least 1")
        for field_name in (
            "max_product_share",
            "max_store_share",
            "max_brand_share",
            "max_single_month_share",
        ):
            value = float(config.get(field_name, 0))
            if not 0 < value <= 1:
                errors.append(f"{adapter_name} {field_name} must be in (0, 1]")
    except (TypeError, ValueError):
        errors.append(f"{adapter_name} numeric thresholds must be valid numbers")
    return errors


def _validate_kickstarter_config(study: dict[str, Any] | None) -> list[str]:
    config = _source_adapter_config(study, "kickstarter")
    if _is_cdp_adapter(config):
        return _validate_cdp_source_config(study, "kickstarter")
    errors = _validate_source_adapter_config(
        study,
        "kickstarter",
        KICKSTARTER_CONFIG_REQUIRED,
        KICKSTARTER_ACCESS_BASES,
    )
    config = _source_adapter_config(study, "kickstarter")
    if errors or config is None:
        return errors
    if config.get("allow_personal_data") is not False:
        errors.append("kickstarter allow_personal_data must be false for the evidence workspace")
    try:
        for field_name in ("min_unique_campaigns", "min_unique_creators"):
            if int(config.get(field_name, 0)) < 1:
                errors.append(f"kickstarter {field_name} must be at least 1")
        for field_name in (
            "max_campaign_share",
            "max_creator_share",
            "max_single_day_share",
        ):
            value = float(config.get(field_name, 0))
            if not 0 < value <= 1:
                errors.append(f"kickstarter {field_name} must be in (0, 1]")
    except (TypeError, ValueError):
        errors.append("kickstarter numeric thresholds must be valid numbers")
    return errors


def _is_x_record(record: dict[str, Any]) -> bool:
    source_family = str(record.get("source_family", "")).strip().lower()
    source_platform = str(record.get("source_platform", "")).strip().lower()
    return source_family in {"x", "twitter"} or source_platform in {
        "x",
        "x.com",
        "www.x.com",
        "twitter",
        "twitter.com",
        "www.twitter.com",
    }


def _is_youtube_record(record: dict[str, Any]) -> bool:
    source_family = str(record.get("source_family", "")).strip().lower()
    source_platform = str(record.get("source_platform", "")).strip().lower()
    return source_family == "youtube" or source_platform in {
        "youtube",
        "youtube.com",
        "www.youtube.com",
        "youtu.be",
    }


def _is_marketplace_record(record: dict[str, Any], adapter_name: str) -> bool:
    source_family = str(record.get("source_family", "")).strip().lower()
    source_platform = str(record.get("source_platform", "")).strip().lower()
    aliases = {
        "amazon": {"amazon", "amazon.com", "www.amazon.com"},
        "jd": {"jd", "jd.com", "www.jd.com", "jingdong"},
        "taobao": {"taobao", "taobao.com", "www.taobao.com", "tmall", "tmall.com"},
    }
    return source_family == adapter_name or source_platform in aliases[adapter_name]


def _is_kickstarter_record(record: dict[str, Any]) -> bool:
    source_family = str(record.get("source_family", "")).strip().lower()
    source_platform = str(record.get("source_platform", "")).strip().lower()
    return source_family == "kickstarter" or source_platform in {
        "kickstarter",
        "kickstarter.com",
        "www.kickstarter.com",
    }


def _source_day(value: Any) -> str:
    text = str(value).strip()
    return text[:10] if len(text) >= 10 else text


def _source_month(value: Any) -> str:
    text = str(value).strip()
    return text[:7] if len(text) >= 7 else text


def _date_has_expired(value: Any) -> bool:
    text = str(value).strip()
    if len(text) == 10:
        try:
            return datetime.fromisoformat(text).date() < datetime.now(timezone.utc).date()
        except ValueError:
            return True
    try:
        due = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return True
    if due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    return due < datetime.now(timezone.utc)


def _count_label(count: int, singular: str, plural: str | None = None) -> str:
    word = singular if count == 1 else (plural or singular + "s")
    return f"{count} {word}"
