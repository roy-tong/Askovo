# Source fragment 1 of askovo.py; executed by the facade.
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))
def find_acceptance_home():
    """找到 `ovo-lab` 运行时的目录，找不到返回 None。

    以前 `case` 子命令硬编码 `_SCRIPT_DIR.parents[3] / "ovo-acceptance"`：只在
    主工作树处于那个固定深度时成立。在 `git worktree` 或 `临时工作区/<agent>/`
    里跑时层级不同，`askovo case` 直接报"运行时未找到"——而那正是资产库要求
    必须能登记的场景。改成从脚本目录逐级向上找真正含
    `ovo_acceptance/casebook.py` 的那一层；`OVO_ACCEPTANCE_HOME` 仍然优先。

    目录名两个都认：族级仓库已从 `ovo-acceptance/` 改名为 `ovo-lab/`，但本工作
    区的 `临时工作区/<agent>/` 里还留着改名前建的整套 checkout（4 个），旧
    checkout 里的产品要能继续登记案例。只认新名等于在那些目录上装作"运行时
    不存在"。
    """
    override = os.environ.get("OVO_ACCEPTANCE_HOME")
    if override:
        return Path(override)
    for ancestor in [_SCRIPT_DIR] + list(_SCRIPT_DIR.parents):
        for name in ("ovo-lab", "ovo-acceptance"):
            candidate = ancestor / name
            if (candidate / "ovo_acceptance" / "casebook.py").is_file():
                return candidate
    return None
import sure_engine  # noqa: E402
import method_acceptance  # noqa: E402
import research_run  # noqa: E402
import research_loop  # noqa: E402
import decision_review  # noqa: E402
import notification_outbox  # noqa: E402
import decide  # noqa: E402
import decision_brief  # noqa: E402
import research_delta  # noqa: E402
import research_watch  # noqa: E402
import research_watch_resolution  # noqa: E402
import issue_structuring  # noqa: E402
import capture_review  # noqa: E402
import capture_plan  # noqa: E402
import experiment_export  # noqa: E402
import primary_candidate_review  # noqa: E402
import participant_screening  # noqa: E402
import landing_experiment  # noqa: E402
import landing_deployment  # noqa: E402
import prototype_experiment  # noqa: E402
import survey_experiment  # noqa: E402
import diary_study  # noqa: E402
import decision_followup  # noqa: E402
import role_catalog  # noqa: E402
import evidence_page  # noqa: E402
import proof_export  # noqa: E402
import observation  # noqa: E402
import semantic_candidates  # noqa: E402
import study_context  # noqa: E402
import write_integrity  # noqa: E402
research_loop.bind_cli(sys.modules[__name__])
def _read_version() -> str:
    """Single source of truth: <repo>/VERSION, shared by CLI, MCP, and packaging."""
    for candidate in (
        Path(__file__).resolve().parents[3] / "VERSION",
        Path(__file__).resolve().parents[1] / "VERSION",
    ):
        try:
            value = candidate.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            return value
    return "dev"
ASKOVO_VERSION = _read_version()
LEVELS = set(sure_engine.EVIDENCE_LEVELS)
CORPUS_ROLES = {
    "direct_solution",
    "open_scene",
    "substitute_rejector",
    "post_purchase_support",
    "control",
}
STAGES = ("design", "evidence", "decision", "full")
REGISTRY_PATH = Path(__file__).resolve().parents[1] / "assets" / "open-source-connectors.json"
PLATFORM_MAP_PATH = Path(__file__).resolve().parents[1] / "assets" / "platform-map.json"
PLAN_TYPE_WEIGHTS = {
    "forum": 0.35,
    "social": 0.30,
    "video": 0.20,
    "ecommerce": 0.30,
    "crowdfunding": 0.10,
}
PLAN_ROLE_WEIGHTS = {
    "direct_solution": 0.30,
    "open_scene": 0.30,
    "substitute_rejector": 0.15,
    "post_purchase_support": 0.15,
    "control": 0.10,
}
PLAN_MAX_PLATFORM_SHARE = 0.65
PLAN_SAMPLE_TARGET_CAP = 100000
PLAN_MODES = ("standard", "unnamed_experience")
GROUNDING_PATHS = {
    "edge_language",
    "substitute_behavior",
    "psychophysical",
    "cross_domain",
    "discipline",
}
LEXICON_TERM_TYPES = {"proto_word", "behavior", "dimension", "analogy", "discipline_term"}
LEXICON_MIN_TERMS = 5
LEXICON_MIN_PATHS = 2
PLAN_PLATFORM_BIAS = {
    "reddit": "Subreddit self-selection and search ranking bias",
    "x": "Public-post reach bias; reposts are distribution, not demand",
    "youtube": "Creator-selection bias; comments skew toward engaged viewers",
    "instagram": "Creator and hashtag sampling bias; visible comments are not all followers",
    "discord": "Server and channel self-selection; engaged owner communities are overrepresented",
    "github": "Developer/OSS self-selection; issue reporters over-represent active users",
    "hackernews": "Technical/early-adopter skew; comment ranking bias",
    "amazon": "Historical reviews through 2023-09 only; purchase-verified skew",
    "jd": "No reviewed connector; route unavailable",
    "taobao": "No reviewed connector; route unavailable",
    "kickstarter": "Authorized visible pages only; creator/backer self-selection",
    "zhihu": "No reviewed connector; route unavailable",
    "weibo": "Authorized visible pages only; moderation and account self-selection bias",
    "bilibili": "No reviewed connector; route unavailable",
    "modian": "No reviewed connector; route unavailable",
}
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
