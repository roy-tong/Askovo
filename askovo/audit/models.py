"""Askovo package module: ``askovo.audit.models``."""
from __future__ import annotations

from typing import Any
from typing import Iterable
from pathlib import Path
from dataclasses import dataclass
from datetime import datetime
from dataclasses import field
import hashlib
import json
import os
from datetime import timezone

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import study_context  # noqa: E402
import sure_engine  # noqa: E402

from askovo.core.paths import ASSETS, VERSION, _read_version, find_acceptance_home

ASKOVO_VERSION = VERSION


LEVELS = set(sure_engine.EVIDENCE_LEVELS)


CORPUS_ROLES = {
    "direct_solution",
    "open_scene",
    "substitute_rejector",
    "post_purchase_support",
    "control",
}


STAGES = ("design", "evidence", "decision", "full")


REGISTRY_PATH = ASSETS / "open-source-connectors.json"


PLATFORM_MAP_PATH = ASSETS / "platform-map.json"


CONNECTOR_CONFIG_REQUIRED = {
    "connector_id",
    "connector_revision",
    "connector_license",
    "policy_status",
    "data_rights_reviewed_at",
    "data_rights_basis",
}


CONNECTOR_PROVENANCE_REQUIRED = {
    "collection_run_id",
    "connector_id",
    "connector_revision",
}


STUDY_REQUIRED = {
    "study_id",
    "title",
    "decision",
    "scope",
    "hypotheses",
    "quality_gates",
    "stopping_rules",
    "restart_rules",
}


DECISION_REQUIRED = {"question", "owner", "deadline", "options", "minimum_evidence"}


SCOPE_REQUIRED = {
    "target_users",
    "markets",
    "languages",
    "source_time_window",
    "unit_of_observation",
    "allowed_sources",
    "prohibited_inferences",
}


GATE_REQUIRED = {
    "min_evidence_records",
    "required_corpus_roles",
    "max_source_family_share",
    "max_normalized_duplicate_rate",
    "require_counter_evidence_for_validated",
}


EVIDENCE_REQUIRED = {
    "record_id",
    "user_role",
    "scene_trigger",
    "task_outcome",
    "current_substitute",
    "friction_cost",
    "consequence",
    "evidence_level",
    "evidence_basis",
    "corpus_role",
    "source_family",
    "source_ref",
    "normalized_text_hash",
}


JUDGMENT_REQUIRED = {
    "id",
    "title",
    "user_role",
    "scene",
    "task",
    "current_substitute",
    "friction",
    "consequence",
    "solution",
    "acceptance_conditions",
    "problem_evidence_ids",
    "solution_evidence_ids",
    "commercial_evidence_ids",
    "counter_evidence_ids",
    "status",
    "confidence",
    "gaps",
    "next_test",
}


REDDIT_REQUIRED = {
    "source_platform",
    "source_channel",
    "source_url",
    "thread_id",
    "reddit_item_id",
    "source_content_type",
    "source_query",
    "source_sort",
    "source_time_filter",
    "created_at",
    "collected_at",
    "content_status",
} | CONNECTOR_PROVENANCE_REQUIRED


REDDIT_CONFIG_REQUIRED = {
    "enabled",
    "researcher_role",
    "collection_mode",
    "access_basis",
    "terms_reviewed_at",
    "retention_rule",
    "min_unique_subreddits",
    "min_unique_threads",
    "max_subreddit_share",
    "max_thread_share",
    "require_original_source",
    "treat_ai_summaries_as_discovery_only",
} | CONNECTOR_CONFIG_REQUIRED


REDDIT_COLLECTION_MODES = {"historical_search", "live_monitoring", "mixed"}


REDDIT_ACCESS_BASES = {"official_api", "historical_archive"}


CDP_TRANSPORT_CONNECTOR_ID = "cdp-authorized-visible-page"


CDP_TRANSPORT_ACCESS_BASIS = "cdp_authorized_visible_page"


CDP_TRANSPORT_LICENSE = "MIT"


CDP_COLLECTION_MODE = "authorized_visible_page"


CDP_CONFIG_REQUIRED = {
    "enabled",
    "researcher_role",
    "collection_mode",
    "access_basis",
    "terms_reviewed_at",
    "retention_rule",
    "allow_personal_data",
    "min_unique_contexts",
    "max_context_share",
    "max_single_day_share",
    "require_original_source",
    "treat_ai_summaries_as_discovery_only",
} | CONNECTOR_CONFIG_REQUIRED


X_REQUIRED = {
    "source_platform",
    "source_url",
    "x_post_id",
    "conversation_id",
    "x_post_type",
    "source_query",
    "source_search_mode",
    "created_at",
    "collected_at",
    "last_verified_at",
    "content_status",
} | CONNECTOR_PROVENANCE_REQUIRED


X_CONFIG_REQUIRED = {
    "enabled",
    "researcher_role",
    "collection_mode",
    "access_basis",
    "terms_reviewed_at",
    "retention_rule",
    "min_unique_conversations",
    "min_unique_days",
    "max_conversation_share",
    "max_repost_share",
    "max_single_day_share",
    "require_original_source",
    "treat_ai_summaries_as_discovery_only",
} | CONNECTOR_CONFIG_REQUIRED


X_ACCESS_BASES = {"official_api"}


X_POST_TYPES = {"original", "reply", "quote", "repost"}


YOUTUBE_REQUIRED = {
    "source_platform",
    "source_channel",
    "source_url",
    "youtube_video_id",
    "youtube_item_id",
    "youtube_content_type",
    "source_query",
    "source_order",
    "created_at",
    "collected_at",
    "last_verified_at",
    "refresh_due_at",
    "content_status",
} | CONNECTOR_PROVENANCE_REQUIRED


YOUTUBE_CONFIG_REQUIRED = {
    "enabled",
    "researcher_role",
    "collection_mode",
    "access_basis",
    "terms_reviewed_at",
    "retention_rule",
    "min_unique_channels",
    "min_unique_videos",
    "max_channel_share",
    "max_video_share",
    "require_original_source",
    "treat_ai_summaries_as_discovery_only",
} | CONNECTOR_CONFIG_REQUIRED


YOUTUBE_ACCESS_BASES = {"official_api"}


YOUTUBE_CONTENT_TYPES = {"video", "transcript_segment", "top_level_comment", "reply"}


MARKETPLACE_ADAPTERS = ("amazon", "jd", "taobao")


MARKETPLACE_REQUIRED = {
    "source_platform",
    "source_url",
    "commerce_product_id",
    "commerce_variant_id",
    "commerce_store_id",
    "commerce_brand",
    "commerce_record_id",
    "commerce_content_type",
    "commerce_transaction_status",
    "source_completeness",
    "source_query",
    "created_at",
    "collected_at",
    "content_status",
} | CONNECTOR_PROVENANCE_REQUIRED


MARKETPLACE_CONFIG_REQUIRED = {
    "enabled",
    "researcher_role",
    "collection_mode",
    "access_basis",
    "terms_reviewed_at",
    "retention_rule",
    "min_unique_products",
    "min_unique_stores",
    "min_unique_brands",
    "max_product_share",
    "max_store_share",
    "max_brand_share",
    "max_single_month_share",
    "require_variant_id",
    "require_original_source",
    "treat_ai_summaries_as_discovery_only",
} | CONNECTOR_CONFIG_REQUIRED


MARKETPLACE_ACCESS_BASES = {
    "amazon": {"historical_dataset"},
    "jd": set(),
    "taobao": set(),
}


COMMERCE_CONTENT_TYPES = {
    "review",
    "follow_up_review",
    "review_snippet",
    "question",
    "answer",
    "return_record",
    "review_topic",
    "return_topic",
    "rating_only",
    "seller_response",
}


COMMERCE_TRANSACTION_STATUSES = {
    "verified_purchase",
    "transaction_linked",
    "unverified",
    "vine_free_product",
    "incentivized_disclosed",
    "unknown",
    "not_applicable",
}


COMMERCE_COMPLETENESS = {"full_text", "snippet", "aggregate", "rating_only"}


KICKSTARTER_REQUIRED = {
    "source_platform",
    "source_url",
    "campaign_id",
    "creator_id",
    "kickstarter_content_type",
    "campaign_status",
    "commercial_status",
    "privacy_status",
    "source_query",
    "created_at",
    "collected_at",
    "content_status",
} | CONNECTOR_PROVENANCE_REQUIRED


KICKSTARTER_CONFIG_REQUIRED = {
    "enabled",
    "researcher_role",
    "collection_mode",
    "access_basis",
    "terms_reviewed_at",
    "retention_rule",
    "backer_data_policy",
    "allow_personal_data",
    "min_unique_campaigns",
    "min_unique_creators",
    "max_campaign_share",
    "max_creator_share",
    "max_single_day_share",
    "require_original_source",
    "treat_ai_summaries_as_discovery_only",
} | CONNECTOR_CONFIG_REQUIRED


KICKSTARTER_ACCESS_BASES: set[str] = set()


KICKSTARTER_CONTENT_TYPES = {
    "campaign_page",
    "funding_snapshot",
    "comment",
    "creator_update",
    "faq",
    "pledge_record",
    "refund_record",
    "fulfillment_record",
    "tracker_snapshot",
}


KICKSTARTER_CAMPAIGN_STATUSES = {
    "prelaunch",
    "live",
    "successful",
    "failed",
    "canceled",
    "suspended",
    "unknown",
}


KICKSTARTER_COMMERCIAL_STATUSES = {
    "none",
    "public_aggregate",
    "pledged",
    "pledge_adjusted",
    "charged",
    "dropped",
    "refunded",
    "fulfilled",
    "not_applicable",
}


KICKSTARTER_PRIVACY_STATUSES = {"public", "deidentified", "aggregate"}


@dataclass
class Finding:
    check_id: str
    status: str
    detail: str
    stage: str

    def as_dict(self) -> dict[str, str]:
        return {
            "id": self.check_id,
            "status": self.status,
            "detail": self.detail,
            "stage": self.stage,
        }


@dataclass
class Audit:
    study_dir: Path
    requested_stage: str
    findings: list[Finding] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    def add(self, check_id: str, status: str, detail: str, stage: str) -> None:
        self.findings.append(Finding(check_id, status, detail, stage))

    @property
    def status(self) -> str:
        return "fail" if any(item.status == "fail" for item in self.findings) else "pass"

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "requested_stage": self.requested_stage,
            "study_dir": str(self.study_dir),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "metrics": self.metrics,
            "checks": [item.as_dict() for item in self.findings],
            "meaning": (
                "A pass confirms configured structural, product-reasoning, and evidence-chain gates only. "
                "It does not prove prevalence, market size, product success, release readiness, or causal demand."
            ),
        }


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, (list, dict)) and not value:
        return True
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if not normalized:
            return True
        if normalized in {"tbd", "todo", "[fill]", "待填写", "待确认"}:
            return True
        if normalized.startswith(("tbd:", "todo:", "待填写", "待确认")):
            return True
    return False


def _missing_fields(value: Any, required: Iterable[str]) -> list[str]:
    if not isinstance(value, dict):
        return ["<object required>"]
    return sorted(field for field in required if field not in value or _is_missing(value[field]))


NESTED_FIELD_SHAPES: dict[str, dict[str, str]] = {
    "decision": {
        "question": "string",
        "owner": "string",
        "deadline": "string YYYY-MM-DD",
        "options": "array with at least 2 choices",
        "minimum_evidence": "array of strings",
    },
    "scope": {
        "target_users": "array of strings",
        "markets": "array of strings",
        "languages": "array of strings",
        "source_time_window": "object with start/end as YYYY-MM-DD",
        "unit_of_observation": "string",
        "allowed_sources": "array of strings",
        "prohibited_inferences": "array of strings",
    },
    "quality_gates": {
        "min_evidence_records": "integer >= 1",
        "required_corpus_roles": "array of corpus roles",
        "max_source_family_share": "number in (0, 1]",
        "max_normalized_duplicate_rate": "number in [0, 1]",
        "require_counter_evidence_for_validated": "boolean",
    },
}


def _annotated_missing(section: str, fields: list[str]) -> str:
    shapes = NESTED_FIELD_SHAPES.get(section, {})
    return ", ".join(f"{field} ({shapes[field]})" if field in shapes else field for field in fields)


def _load_json(path: Path) -> Any:
    context = study_context.current_study_context()
    if context is not None and context.owns(path):
        return context.read_json(path)
    return json.loads(path.read_text(encoding="utf-8"))


def _load_connector_registry() -> dict[str, Any]:
    value = _load_json(REGISTRY_PATH)
    if not isinstance(value, dict) or not isinstance(value.get("connectors"), list):
        raise ValueError(f"invalid connector registry: {REGISTRY_PATH}")
    return value


def _connector_platform_choices() -> tuple:
    """Platform filter values for `connectors`, derived from the registry itself."""
    try:
        registry = _load_connector_registry()
        platforms = sorted(
            {
                str(item["platform"])
                for item in registry["connectors"]
                if isinstance(item, dict) and not _is_missing(item.get("platform"))
            }
        )
    except (OSError, json.JSONDecodeError, ValueError):
        platforms = ["amazon", "jd", "kickstarter", "reddit", "taobao", "x", "youtube"]
    return tuple(platforms)


def _connector_index() -> dict[str, dict[str, Any]]:
    registry = _load_connector_registry()
    result: dict[str, dict[str, Any]] = {}
    for item in registry["connectors"]:
        if not isinstance(item, dict) or _is_missing(item.get("id")):
            raise ValueError(f"connector registry contains an invalid entry: {REGISTRY_PATH}")
        connector_id = str(item["id"])
        if connector_id in result:
            raise ValueError(f"duplicate connector id in registry: {connector_id}")
        result[connector_id] = item
    return result


def _load_platform_map() -> dict[str, Any]:
    value = _load_json(PLATFORM_MAP_PATH)
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("regions"), dict)
        or not isinstance(value.get("platforms"), dict)
    ):
        raise ValueError(f"invalid platform map: {PLATFORM_MAP_PATH}")
    return value


_JSONL_PARSE_CACHE = study_context.BoundedJsonlCache(max_entries=32)


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    """读取 JSONL：请求内使用 StudyContext，请求外使用有界内容摘要缓存。

    audit_payload 的证据解析保持一次；活动 StudyContext 还会让审计与交付看到
    同一份字节，下一请求重新读取。兼容缓存最多保留 32 个内容快照，同尺寸改写
    仍以 digest 失效。返回行是浅拷贝，调用方注解不污染缓存。
    """
    context = study_context.current_study_context()
    if context is not None and context.owns(path):
        return context.read_jsonl(path)
    payload = path.read_bytes()
    digest = hashlib.blake2b(payload, digest_size=16).hexdigest()
    cached = _JSONL_PARSE_CACHE.get(digest)
    if cached is None:
        cached = _parse_jsonl_bytes(payload)
        _JSONL_PARSE_CACHE[digest] = cached
    return [dict(record) for record in cached]


def _parse_jsonl_bytes(payload: bytes) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line_number, raw_line in enumerate(payload.decode("utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"line {line_number} must be a JSON object")
        value["_line_number"] = line_number
        records.append(value)
    return records


def _study_paths(root: Path) -> dict[str, Path]:
    return {
        "study": root / "study.json",
        "sources": root / "01-sources" / "source-plan.csv",
        "evidence": root / "02-data" / "evidence.jsonl",
        "codebook": root / "03-codebook" / "codebook.csv",
        "reasoning": root / "04-findings" / "product-reasoning.json",
        "judgments": root / "04-findings" / "demand-judgments.json",
        "audit_dir": root / "05-audit",
    }
