#!/usr/bin/env python3
"""Initialize and audit an askovo research study.

Usage:
  askovo mode "<需求>" [--mode discover|validate|optimize] [--stage <stage>] [--json]

This CLI intentionally uses only the Python standard library. It validates
research structure and claim eligibility; it does not collect data, call a
model, or prove population-level demand.
"""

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
# First-party CDP transport contract (must mirror the run manifest stamped by
# sure_engine.cdp_collect): authorized visible pages on catalog cdp:true
# platforms. Governed by the platform catalog, not the open-source connector
# registry, because no third-party collection code is involved.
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


# Expected shapes shown alongside missing nested fields so a user filling the
# design contract from the error message alone knows the required JSON type.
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


def command_decision(args: argparse.Namespace) -> int:
    """Record and replay versioned decisions inside the canonical reasoning chain."""
    study_dir = Path(args.study_dir).resolve()
    try:
        if args.action == "memory":
            result = decision_review.research_memory([study_dir, *(Path(path) for path in args.include_study)])
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "record":
            result = decision_review.record_decision(
                study_dir,
                chain_id=args.chain,
                by=args.by,
                decision=args.decision or "",
                hypothesis_id=args.hypothesis or "",
                observations=args.observation or [],
                evidence_ids=args.evidence or [],
                revision=args.revision or "",
                next_action=args.next_action or "",
                contradiction_ids=args.contradiction or [],
                recommendation=args.recommendation or "",
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "adopt":
            result = decision_review.adopt_decision(
                study_dir,
                record_id=args.record_id or "",
                by=args.by,
                scope=args.scope or "",
                adoption_evidence=args.adoption_evidence or [],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "list":
            result = decision_review.list_decision_records(study_dir, chain_id=args.chain or "")
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        result = decision_review.replay_decision(
            study_dir,
            chain_id=args.chain or "",
            record_id=args.record_id or "",
            version=args.version,
        )
        if getattr(args, "json", False):
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(result["markdown"])
        return 0
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2


def command_followup(args: argparse.Namespace) -> int:
    """Append and project decision follow-ups; never writes canonical reasoning."""
    study_dir = Path(args.study_dir).resolve()
    try:
        if args.action == "add":
            result = decision_followup.append_followup(
                study_dir,
                decision_id=args.decision,
                choice_state=args.choice,
                owner_ref=args.owner,
                source_ref=args.source,
                delivery_state=args.delivery_state or "unknown",
                delivery_refs=args.delivery_ref or [],
                outcome_state=args.outcome_state or "unknown",
                outcome_events=[json.loads(item) for item in args.event or []],
                observation_window=(
                    {"start": args.window_start, "end": args.window_end}
                    if args.window_start or args.window_end else None
                ),
                attribution=args.attribution or "",
                causality_state=args.causality or "not_claimed",
                reviewer=args.reviewer or "",
                reviewed_at=args.reviewed_at or "",
                note=args.note or "",
                notification_authorized=bool(args.notification_authorized),
                notification_ref=args.notification_ref or "",
                at=args.at or "",
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "import":
            payload = json.loads(Path(args.events).read_text(encoding="utf-8"))
            events = payload.get("events") if isinstance(payload, dict) else payload
            result = decision_followup.import_outcome_events(
                study_dir, decision_id=args.decision, events=events or [], at=args.at or "")
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "receipt":
            if getattr(args, "write", False):
                result = decision_followup.write_receipt(
                    study_dir, args.decision, out_dir=args.out_dir or None, at=args.at or "")
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0
            receipt = decision_followup.build_receipt(
                study_dir, args.decision, at=args.at or "")
            if args.html:
                print(decision_followup.render_receipt_html(receipt))
                return 0
            if args.json:
                print(json.dumps(receipt, ensure_ascii=False, indent=2))
                return 0
            print(decision_followup.render_receipt_md(receipt))
            return 0
        result = decision_followup.list_followups(study_dir, decision_id=args.decision or "")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2


def command_deliver(args: argparse.Namespace) -> int:
    """Deliver from a fresh full audit, never from a stale audit.json."""
    study_dir = Path(args.study_dir).resolve()
    try:
        if args.kind != "needs" and getattr(args, "baseline", None):
            raise ValueError("--baseline is only supported for --kind needs")
        context = study_context.StudyContext(study_context.StudyRepository(study_dir))
        with context.activate():
            audit = audit_study(study_dir, "full")
            result = sure_engine.deliver(
                study_dir,
                args.kind,
                audit=audit,
                role_id=getattr(args, "role", None),
                industry=getattr(args, "industry", None),
                deliverable_id=getattr(args, "deliverable", None),
                chain_id=getattr(args, "chain", None),
                baseline=getattr(args, "baseline", None),
            )
    except (OSError, json.JSONDecodeError, ValueError, write_integrity.IntegrityError) as exc:
        result = sure_engine.delivery_error(study_dir, args.kind, exc)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if getattr(args, "strict", False) and (
            result.get("audit_status") not in (None, "pass")
            or result.get("status") in ("blocked", "audit_failed", "no_artifact")):
        return 1
    return 1 if result.get("status") == "blocked" else 0


def _split_choices(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return [item.strip() for item in str(value).split(",") if item.strip()]


def command_capture_plan(args: argparse.Namespace) -> int:
    action = str(getattr(args, "plan_action", "") or "")
    try:
        if action == "build":
            plan = capture_plan.build_plan(
                Path(args.study_dir), args.chain,
                plan_version=args.version or "1",
                objective=args.objective or "",
                research_question=args.research_question or "",
                methods=_split_choices(args.methods),
                target_participants={
                    "segment": args.participant_segment or "",
                    "criteria": args.participant_criteria or "",
                    "count": args.participant_count,
                },
                consent={
                    "boundary": args.consent_boundary or "",
                    "recording": args.consent_recording or "",
                    "withdrawal": args.consent_withdrawal or "",
                    "data_handling": args.consent_data_handling or "",
                },
                stop_conditions=list(args.stop or []),
                triggers=list(args.trigger or []),
                window={"start": args.window_start or "",
                        "end": args.window_end or ""},
                at=args.at)
            out = Path(args.out) if args.out else (
                Path(args.study_dir) / capture_plan.PLANS_SUBDIR
                / plan["plan_id"])
            stored = capture_plan.store_plan(plan, out)
            files = capture_plan.write_plan(stored["plan"], out)
            print(json.dumps({
                "status": "built" if stored["status"] == "created" else "unchanged",
                "plan_id": plan["plan_id"],
                "plan_version": plan["plan_version"],
                "plan_hash": stored["plan_hash"],
                "state": stored["plan"]["state"],
                "path": stored["path"],
                "files": {key: str(value) for key, value in files.items()},
                "effects": plan["effects"],
            }, ensure_ascii=False, indent=2))
            return 0

        plan_path = Path(args.plan)
        plan = capture_plan.load_plan(plan_path)
        if action == "screen":
            document = participant_screening.build(
                plan, capture_plan.load_json(Path(args.file)),
                reviewed_by=args.by, reviewed_at=args.at)
            out = participant_screening.write_new(document, Path(args.out))
            print(json.dumps({"status": "exported", "schema": document["schema"],
                              "participants": len(document["participants"]),
                              "research_ready": document["summary"]["research_ready"],
                              "path": str(out)}, ensure_ascii=False, indent=2))
            return 0
        if action == "invitations":
            invitations = participant_screening.issue_tokens(
                capture_plan.load_json(Path(args.file)), args.experiment_id)
            out = participant_screening.write_new(invitations, Path(args.out))
            print(json.dumps({"status": "created", "schema": invitations["schema"],
                              "invitations": len(invitations["invitations"]),
                              "external_actions": 0, "path": str(out),
                              "boundary": "Private bearer-token file; no invitation was sent."},
                             ensure_ascii=False, indent=2))
            return 0
        if action == "show":
            print(json.dumps({"status": "ok", "plan": plan},
                             ensure_ascii=False, indent=2))
            return 0
        if action == "export-experiment":
            evidence_records = None
            study_dir = None
            if any(str(row.get("state") or "") == "accepted"
                   for row in plan.get("candidates") or [] if isinstance(row, dict)):
                study_dir = primary_candidate_review.study_root_for_plan(plan_path)
                evidence_records = primary_candidate_review.load_evidence_records(study_dir)
            document = experiment_export.from_capture_plan(
                plan, capture_plan.load_json(Path(args.design)), ASKOVO_VERSION,
                evidence_records=evidence_records, study_dir=study_dir)
            out = experiment_export.write_new(document, Path(args.out))
            print(json.dumps({
                "status": "exported", "schema": document["schema"],
                "experiment_id": document["experiment_id"],
                "state": document["state"], "observations": len(document["observations"]),
                "outcome": document["outcome"]["status"], "path": str(out),
            }, ensure_ascii=False, indent=2))
            return 0
        if action == "review-candidate":
            result = primary_candidate_review.review_candidate(
                plan_path, args.candidate, by=args.by, decision=args.decision,
                reason=args.reason, at=args.at, observation=args.observation,
                corpus_role=args.corpus_role, evidence_level=args.evidence_level)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if action == "render":
            out = Path(args.out) if args.out else plan_path.parent
            files = capture_plan.write_plan(plan, out)
            print(json.dumps({
                "status": "ok", "path": str(plan_path),
                "files": {key: str(value) for key, value in files.items()},
            }, ensure_ascii=False, indent=2))
            return 0
        if action == "submit":
            updated = capture_plan.submit_for_review(
                plan, actor=args.actor, at=args.at, note=args.note or "")
        elif action == "review":
            updated = capture_plan.record_review(
                plan, reviewer=args.reviewer, decision=args.decision,
                at=args.at, note=args.note or "", ref=args.ref or "")
        elif action == "authorize":
            updated = capture_plan.authorize(
                plan, authorized_by=args.by, authorized_at=args.at,
                authorization_ref=args.ref or "")
        elif action == "start":
            updated = capture_plan.start_collection(
                plan, actor=args.actor, at=args.at)
        elif action == "import":
            payload = capture_plan.load_json(Path(args.candidates))
            if isinstance(payload, dict):
                payload = payload.get("candidates")
            updated = capture_plan.import_candidates(
                plan, payload, at=args.at)
        elif action == "withdraw":
            updated = capture_plan.withdraw_authorization(
                plan, actor=args.actor, reason=args.reason, at=args.at)
        elif action == "close":
            updated = capture_plan.close_plan(
                plan, actor=args.actor, at=args.at, note=args.note or "")
        elif action == "counter":
            updated = capture_plan.record_counter_evidence(
                plan,
                {"ref": args.ref or "", "summary": args.summary,
                 "source_ref": args.source_ref or "",
                 "observed_at": args.observed_at or ""},
                at=args.at, note=args.note or "")
        else:
            raise capture_plan.CapturePlanError(
                f"unknown capture plan action {action!r}", "ACTION_UNKNOWN")
        capture_plan.save_plan(updated, plan_path)
        result = {
            "status": "ok",
            "action": action,
            "plan_id": updated.get("plan_id"),
            "plan_version": updated.get("plan_version"),
            "plan_hash": capture_plan.plan_hash(updated),
            "state": updated.get("state"),
            "path": str(plan_path),
        }
        if action == "import":
            last = updated.get("last_import") or {}
            result["added"] = last.get("added", 0)
            result["duplicates"] = last.get("duplicates", 0)
        if action == "authorize":
            result["authorization"] = updated["authorization"]["status"]
        if action == "review":
            result["review"] = (updated.get("review") or [{}])[-1]
    except capture_plan.CapturePlanError as exc:
        print(json.dumps({"status": "error", "reason": str(exc),
                          "reason_code": exc.reason_code,
                          "suggestion": exc.suggestion,
                          "missing": getattr(exc, "missing", [])},
                         ensure_ascii=False, indent=2))
        return 1
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(json.dumps({"status": "error",
                          "reason": f"{type(exc).__name__}: {exc}"[:500]},
                         ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def command_capture(args: argparse.Namespace) -> int:
    action = str(getattr(args, "capture_action", "") or "page")
    if action == "plan":
        return command_capture_plan(args)
    if action == "page":
        # P0.4 unified governance: capture goes through the same design gate as
        # collect; a second, laxer collection entrance is not allowed.
        failure = _design_gate_failure(Path(args.study_dir).resolve())
        if failure is not None:
            print(json.dumps(failure, ensure_ascii=False, indent=2))
            return 1
        cdp_base = (args.cdp_url or os.environ.get("MKT_CDP_URL")
                    or "http://127.0.0.1:9222")
        try:
            result = sure_engine.capture_page(
                Path(args.study_dir), args.url, cdp_base, bool(args.ack_terms),
                ocr=bool(args.ocr), wait_seconds=float(args.wait),
                attach_existing=bool(getattr(args, "attach_existing", False)))
        except (OSError, ValueError, RuntimeError, ConnectionError) as exc:
            result = {"status": "error", "reason": str(exc)[:500]}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result.get("status") == "captured":
            return 0
        if result.get("status") == "ocr_failed":
            return 2
        return 1
    # review actions: the only bridge from capture candidates into evidence
    try:
        if action == "list":
            result = capture_review.list_candidates(Path(args.study_dir))
        elif action == "accept":
            result = capture_review.accept(
                Path(args.study_dir), args.capture, by=args.by,
                evidence_level=args.evidence_level, corpus_role=args.corpus_role,
                context_key=args.context_key, from_text=args.from_text,
                concept_test=(Path(args.concept_test)
                              if getattr(args, "concept_test", "") else None),
                observation=getattr(args, "observation", ""))
        elif action == "reject":
            result = capture_review.reject(
                Path(args.study_dir), args.capture, by=args.by, reason=args.reason)
        else:
            result = {"status": "error", "reason": f"unknown capture action {action!r}"}
    except capture_review.CaptureReviewError as exc:
        print(json.dumps({"status": "error", "reason": str(exc),
                          "reason_code": exc.reason_code,
                          "suggestion": exc.suggestion}, ensure_ascii=False, indent=2))
        return 1
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"status": "error",
                          "reason": f"{type(exc).__name__}: {exc}"[:500]},
                         ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def command_collect(args: argparse.Namespace) -> int:
    if not getattr(args, "dry_run", False):
        failure = _design_gate_failure(Path(args.study_dir).resolve())
        if failure is not None:
            print(json.dumps(failure, ensure_ascii=False, indent=2))
            return 1
    return sure_engine.cli_collect(args)


def command_queue_run(args: argparse.Namespace) -> int:
    failure = _design_gate_failure(Path(args.study_dir).resolve())
    if failure is not None:
        print(json.dumps(failure, ensure_ascii=False, indent=2))
        return 1
    return sure_engine.cli_queue_run(args)


def _write_report(audit: Audit) -> tuple[Path, Path]:
    paths = _study_paths(audit.study_dir)
    paths["audit_dir"].mkdir(parents=True, exist_ok=True)
    json_path = paths["audit_dir"] / "latest.json"
    md_path = paths["audit_dir"] / "latest.md"
    payload = audit.as_dict()
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Askovo audit",
        "",
        f"- Status: **{audit.status}**",
        f"- Stage: `{audit.requested_stage}`",
        f"- Study: `{audit.study_dir}`",
        "",
        "## Checks",
        "",
        "| Stage | Check | Status | Detail |",
        "| --- | --- | --- | --- |",
    ]
    for finding in audit.findings:
        detail = finding.detail.replace("|", "\\|")
        lines.append(f"| {finding.stage} | `{finding.check_id}` | {finding.status} | {detail} |")
    lines.extend(
        [
            "",
            "## Interpretation boundary",
            "",
            payload["meaning"],
            "",
        ]
    )
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return json_path, md_path


def _cdp_adapter_config() -> dict[str, Any]:
    """Adapter declaration for the first-party CDP transport on any platform."""
    return {
        "enabled": True,
        "researcher_role": "external_third_party",
        "connector_id": CDP_TRANSPORT_CONNECTOR_ID,
        "connector_revision": ASKOVO_VERSION,
        "connector_license": CDP_TRANSPORT_LICENSE,
        "collection_mode": CDP_COLLECTION_MODE,
        "access_basis": CDP_TRANSPORT_ACCESS_BASIS,
        "policy_status": "approved_for_study",
        "terms_reviewed_at": "待填写",
        "data_rights_reviewed_at": "待填写",
        "data_rights_basis": "待填写",
        "retention_rule": "待填写",
        "allow_personal_data": False,
        "min_unique_contexts": 3,
        "max_context_share": 0.5,
        "max_single_day_share": 0.35,
        "require_original_source": True,
        "treat_ai_summaries_as_discovery_only": True,
    }


def _create_workspace(
    target: Path,
    study_id: str,
    title: str,
    decision: str,
    platforms: list[str],
    cdp_platforms: set[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    template = Path(__file__).resolve().parents[1] / "assets" / "study-template"
    if not template.is_dir():
        raise FileNotFoundError(f"study template not found: {template}")
    target.mkdir(parents=True, exist_ok=True)
    shutil.copytree(template, target, dirs_exist_ok=True)
    connector_template_files = {
        template.parent / "collection-manifest-template.json": (
            target / "01-sources" / "collection-manifest-template.json"
        ),
        template.parent / "raw-connector-envelope-template.jsonl": (
            target / "02-data" / "raw" / "raw-connector-envelope-template.jsonl"
        ),
    }
    for source, destination in connector_template_files.items():
        if source.is_file():
            shutil.copyfile(source, destination)
    study_path = target / "study.json"
    study = _load_json(study_path)
    study["study_id"] = study_id
    study["title"] = title
    study["method_version"] = ASKOVO_VERSION
    study["decision"]["question"] = decision
    cdp_platforms = set(cdp_platforms or ())
    platform_templates: list[str] = []
    for platform in sorted(set(platforms)):
        source = template.parent / f"{platform}-route-template.csv"
        destination = target / "01-sources" / f"{platform}-routes.csv"
        shutil.copyfile(source, destination)
        platform_templates.append(str(destination))
        adapters = study.get("source_adapters", {})
        if not isinstance(adapters, dict):
            continue
        if platform in cdp_platforms:
            adapters[platform] = _cdp_adapter_config()
            continue
        if isinstance(adapters.get(platform), dict):
            adapters[platform]["enabled"] = True
            if adapters[platform].get("connector_id") == CDP_TRANSPORT_CONNECTOR_ID:
                adapters[platform]["connector_revision"] = ASKOVO_VERSION
    study_path.write_text(json.dumps(study, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return study, platform_templates


def command_init(args: argparse.Namespace) -> int:
    target = Path(args.study_dir).resolve()
    if target.exists() and any(target.iterdir()):
        print(f"refusing to overwrite non-empty directory: {target}", file=sys.stderr)
        return 2
    try:
        _, platform_templates = _create_workspace(
            target, args.study_id, args.title, args.decision, list(args.platform)
        )
    except (FileNotFoundError, OSError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "status": "created",
                "study_dir": str(target),
                "platform_templates": platform_templates,
                "connector_templates": [
                    str(target / "01-sources" / "collection-manifest-template.json"),
                    str(target / "02-data" / "raw" / "raw-connector-envelope-template.jsonl"),
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


# ---------------------------------------------------------------------------
# audit: gates + deterministic signals + claim-level verdicts


# 引用正本，不复制取值。这里以前是一份独立的字面量，正好和
# `sure_engine.IMPORT_LEVEL_ORDER` 在 E4-/E4+ 上不一致（旧值 4/4 vs 5/6）。
LEVEL_RANK = sure_engine.EVIDENCE_ORDER
CHAIN_RULES = (
    ("problem", "problem_evidence_ids", {"E1", "E2"}),
    ("solution", "solution_evidence_ids", {"E3"}),
    ("commercial", "commercial_evidence_ids", {"E4+", "E5"}),
)
AUDIT_BOUNDARY = (
    "审计检查产品推理是否断链、现有材料能支持到哪一级：不证明需求或产品成功，不估计总体比例，"
    "不把方案接受当发布就绪，不把观察行为当因果，也不替代人工语义复核与专业签收。"
)


def _load_evidence_by_id(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    try:
        records = _load_jsonl(path)
    except (OSError, json.JSONDecodeError, ValueError):
        return {}
    evidence_by_id: dict[str, dict[str, Any]] = {}
    for record in records:
        # One validity rule with delivery (A-1): audit and deliver must not
        # disagree on whether a record counts as decision evidence.
        if sure_engine.is_qualified_evidence(record):
            evidence_by_id[str(record.get("record_id"))] = record
    return evidence_by_id


def _claim_verdicts(
    judgments: list[Any],
    evidence_by_id: dict[str, dict[str, Any]],
    require_counter: bool,
) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    for index, judgment in enumerate(judgments, start=1):
        if not isinstance(judgment, dict):
            continue
        claim_id = str(judgment.get("id") or index)
        status = str(judgment.get("status") or "")
        reasons: list[str] = []
        chains: dict[str, Any] = {}
        referenced: set[str] = set()

        for name, field, accepted in CHAIN_RULES:
            ids = [str(value) for value in (judgment.get(field) or []) if str(value)]
            referenced.update(ids)
            observed = sorted(
                {str(evidence_by_id[value]["evidence_level"]) for value in ids if value in evidence_by_id},
                key=lambda level: LEVEL_RANK.get(level, -1),
            )
            ok = bool(set(observed) & accepted)
            chains[name] = {"ok": ok, "levels": observed, "evidence_ids": ids}
            if not ok:
                reasons.append(f"缺 {name} 链（需要 {', '.join(sorted(accepted))}）")

        counter_ids = [
            str(value) for value in (judgment.get("counter_evidence_ids") or []) if str(value)
        ]
        referenced.update(counter_ids)
        if require_counter and not counter_ids:
            reasons.append("缺反证")

        unknown = sorted(value for value in referenced if value not in evidence_by_id)
        if unknown:
            reasons.append("引用不存在的证据：" + ", ".join(unknown))

        if status == "validated" and "E2" not in chains["problem"]["levels"]:
            reasons.append(
                "validated 判断缺 E2 行为证据：问题链只有口头陈述或背景，"
                "至少需要一条观察到替代/绕行/失败行为的证据"
            )

        if status == "validated":
            context_key = str(judgment.get("context_key") or "").strip()
            if not context_key:
                reasons.append("validated 判断缺 context_key")
            else:
                mismatched = sorted(
                    value for value in referenced
                    if value in evidence_by_id
                    and str(evidence_by_id[value].get("context_key") or "").strip() != context_key
                )
                if mismatched:
                    reasons.append("证据 context_key 不一致：" + ", ".join(mismatched))

        all_levels = sorted(
            {str(evidence_by_id[value]["evidence_level"]) for value in referenced if value in evidence_by_id},
            key=lambda level: LEVEL_RANK.get(level, -1),
        )
        max_level = all_levels[-1] if all_levels else "none"

        if status == "validated":
            verdict = "supported" if not reasons else "exceeds_evidence"
        elif status == "rejected":
            verdict = "rejected"
        elif status == "deprioritized":
            verdict = "deprioritized"
        else:
            verdict = "open"

        claims.append(
            {
                "id": claim_id,
                "title": str(judgment.get("title") or ""),
                "claimed_status": status,
                "confidence": str(judgment.get("confidence") or ""),
                "verdict": verdict,
                "max_evidence_level": max_level,
                "chains": chains,
                "counter_evidence": len(counter_ids),
                "gaps": [str(value) for value in (judgment.get("gaps") or [])],
                "next_test": str(judgment.get("next_test") or ""),
                "reasons": reasons,
            }
        )
    return claims


def _audit_next_actions(payload: dict[str, Any]) -> list[str]:
    actions: list[str] = []
    for claim in payload["claims"]:
        if claim["verdict"] == "exceeds_evidence":
            actions.append(
                f"把 {claim['id']} 降级为 needs-validation，或补齐：" + "；".join(claim["reasons"])
            )
    failed = {item["id"]: item for item in payload["checks"] if item["status"] == "fail"}
    if "study_contract" in failed:
        actions.append("补全 study.json 的决策问题、假设、证伪条件与停止规则")
    for check_id in sorted(failed):
        if check_id.endswith("_source_design"):
            actions.append(f"补全 {check_id[:-14]} 的 data_rights_basis / retention_rule / terms_reviewed_at")
    if "evidence_records" in failed:
        actions.append("按产品推理节点的缺口补采，不要用无关数据量填补质量门槛")
    if "product_reasoning" in failed:
        detail = failed["product_reasoning"].get("detail", "")
        actions.append("修复产品推理链的节点、推导理由或证据关联：" + detail)
    if "demand_judgments" in failed and not payload["claims"]:
        actions.append("补写 04-findings/demand-judgments.json，并为每条判断挂上证据 id")
    if not payload["claims"]:
        actions.append("先写至少一条 demand judgment，再跑 audit")
    return actions[:8]


def _render_audit_md(payload: dict[str, Any]) -> str:
    verdict_zh = "可支持" if payload["status"] == "pass" else "不可支持（或超出证据）"
    lines = [
        "# Askovo 审计结论",
        "",
        f"- 研究：`{payload['study_id']}` — {payload['study_title']}",
        f"- 方法版本：`{payload['method_version']}`"
        + (f"（⚠ {payload['version_warning']}）" if payload.get("version_warning") else ""),
        f"- 审计时间：{payload['generated_at']}",
        f"- 结论：**{verdict_zh}**",
        "",
    ]
    if payload.get("decision_question"):
        lines.extend(["## 要回答的决定", "", payload["decision_question"], ""])

    reasoning = payload.get("product_reasoning") or {}
    lines.extend(["## 产品推理主链", ""])
    if reasoning.get("chains"):
        lines.append(
            f"- 推理链：{reasoning.get('chains', 0)} 条；已形成产品决策：{reasoning.get('decided', reasoning.get('validated', 0))} 条"
        )
        supporting = reasoning.get("supporting_states", {})
        if supporting:
            lines.append("- 独立支撑状态：" + json.dumps(supporting, ensure_ascii=False))
        lines.append("")
        lines.append("| 节点 | 已填节点 | 证据支持节点 | 有证据引用 |")
        lines.append("| --- | --- | --- | --- |")
        for node in sure_engine.REASONING_NODES:
            item = reasoning.get("nodes", {}).get(node, {})
            lines.append(
                f"| {sure_engine.REASONING_NODE_LABELS[node]} | {item.get('total', 0)} | "
                f"{item.get('validated', 0)} | {item.get('with_evidence', 0)} |"
            )
        lines.append("- 注意：节点有证据不等于推导成立；每条 incoming rationale 与假设仍需人工审查。")
    else:
        lines.append("尚未建立产品推理链；当前结果只是旧版需求证据审计。")
    lines.append("")

    summary = payload["summary"]
    lines.extend(
        [
            "## 材料概况",
            "",
            f"- 证据记录：{summary['records']} 条",
            f"- 重复率：{summary['duplicate_rate']:.1%}",
            f"- 主导来源占比：{summary['dominant_source_share']:.1%}",
            f"- 判断：{summary['claims']} 条（可支持 {summary['supported']}、"
            f"超出证据 {summary['overclaims']}、未定 {summary['open']}）",
            "",
            "## 判断与证据",
            "",
        ]
    )
    if payload["claims"]:
        lines.append("| 判断 | 声称状态 | 最高证据 | 问题链 | 方案链 | 商业链 | 结论 |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        verdict_label = {
            "supported": "可支持",
            "exceeds_evidence": "**超出证据**",
            "open": "未定",
            "rejected": "已否决",
            "deprioritized": "降级",
        }
        for claim in payload["claims"]:
            chains = claim["chains"]
            tick = lambda key: "✓" if chains[key]["ok"] else "✗"
            lines.append(
                f"| {claim['id']} {claim['title']} | {claim['claimed_status']} | "
                f"{claim['max_evidence_level']} | {tick('problem')} | {tick('solution')} | "
                f"{tick('commercial')} | {verdict_label.get(claim['verdict'], claim['verdict'])} |"
            )
    else:
        lines.append("尚无 demand judgment。")
    lines.append("")

    qualification = payload.get("evidence_qualification") or {}
    flagged = qualification.get("needs_requalification") or []
    review_pending = qualification.get("review_required") or []
    if flagged or review_pending:
        lines.extend(["## 证据资格（A-01 正交维度）", ""])
        eligibility_counts = (qualification.get("counts") or {}).get("claim_eligibility") or {}
        lines.append(
            "- 结论资格分布：" + json.dumps(eligibility_counts, ensure_ascii=False)
            + f"；独立来源 {qualification.get('independent_sources', 0)} 个"
            + f"（共 {qualification.get('records_total', 0)} 条记录；复制不提升独立性）"
        )
        per_record = qualification.get("records") or {}
        for record_id in flagged:
            info = per_record.get(record_id) or {}
            reasons = "；".join(info.get("reasons") or []) or "跨维度冲突"
            lines.append(f"- 待重审 `{record_id}`：{reasons}")
        for record_id in review_pending:
            if record_id in flagged:
                continue
            lines.append(f"- 待人工审核 `{record_id}`：商业行为 × 来源不可核实，未授予商业资格")
        lines.append("")

    lines.extend(["## 缺口与下一步", ""])
    actions = payload.get("next_actions") or []
    if actions:
        lines.extend(f"- {action}" for action in actions)
    else:
        lines.append("- 未发现需要阻断的缺口；继续补采或进入写作。")
    lines.extend(["", "## 边界", "", payload["meaning"], ""])
    return "\n".join(lines)


def command_demo(args: argparse.Namespace) -> int:
    """Run the bundled synthetic sample in a temporary directory."""
    sample_dir = "sample-study-fullstack" if getattr(args, "story", "") == "fullstack" else "sample-study"
    source = next(
        (
            candidate for candidate in (
                Path(__file__).resolve().parents[3] / "examples" / sample_dir,
                Path(__file__).resolve().parents[1] / "examples" / sample_dir,
            )
            if candidate.is_dir()
        ),
        None,
    )
    if source is None:
        print("bundled sample not found in this installation", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / sample_dir
        shutil.copytree(source, target)
        return command_audit(
            argparse.Namespace(study_dir=str(target), claim=None, json=False)
        )


def audit_payload(root: Path, *, claim: str = "") -> dict[str, Any]:
    """Build the audit payload shared by `askovo audit` and the research loop.

    Raises ValueError when the study is missing, malformed, or the claim filter
    matches nothing; callers keep their own CLI error surface.
    """
    root = Path(root).resolve()
    study_path = root / "study.json"
    if not study_path.is_file():
        raise ValueError(f"missing study.json under {root}")
    study = _load_json(study_path)
    if not isinstance(study, dict):
        raise ValueError("study.json must contain an object")

    audit = audit_study(root, "full")
    paths = _study_paths(root)
    try:
        signals = _compute_signals(root, study)
    except (OSError, json.JSONDecodeError, ValueError):
        signals = {}
    evidence_by_id = _load_evidence_by_id(paths["evidence"])

    judgments: list[Any] = []
    if paths["judgments"].is_file():
        try:
            loaded = _load_json(paths["judgments"])
            if isinstance(loaded, list):
                judgments = loaded
        except (OSError, json.JSONDecodeError):
            judgments = []
    gates = study.get("quality_gates")
    if not isinstance(gates, dict):
        gates = {}
    require_counter = bool(gates.get("require_counter_evidence_for_validated", True))
    claims = _claim_verdicts(judgments, evidence_by_id, require_counter)

    focus = str(claim or "").strip()
    if focus:
        needle = focus.casefold()
        claims = [
            claim
            for claim in claims
            if needle in " ".join(
                [claim["id"], claim["title"], claim["claimed_status"]]
            ).casefold()
        ]
        if not claims:
            raise ValueError(f"no claim matched {focus!r}")

    overclaims = [claim for claim in claims if claim["verdict"] == "exceeds_evidence"]
    status = "pass" if audit.status == "pass" and not overclaims else "fail"
    # A-01 正交资格投影：不改写 evidence_level，只派生三属性并标记跨维度冲突
    evidence_qualification = sure_engine.evidence_qualification(list(evidence_by_id.values()))
    reasoning_summary = audit.metrics.get("product_reasoning", {})
    summary = {
        "records": int(signals.get("record_count", 0) or 0),
        "duplicate_rate": float(signals.get("normalized_duplicate_rate", 0.0) or 0.0),
        "dominant_source_share": float(signals.get("dominant_source_family_share", 0.0) or 0.0),
        "claims": len(claims),
        "supported": sum(1 for claim in claims if claim["verdict"] == "supported"),
        "overclaims": len(overclaims),
        "open": sum(1 for claim in claims if claim["verdict"] == "open"),
        "product_chains": int(reasoning_summary.get("chains", 0) or 0),
        "decided_product_chains": int(reasoning_summary.get("decided", 0) or 0),
    }
    payload: dict[str, Any] = {
        "status": status,
        "study_id": str(study.get("study_id", "")),
        "study_title": str(study.get("title", "")),
        "method_version": str(study.get("method_version") or ASKOVO_VERSION),
        "version_warning": (
            None
            if str(study.get("method_version") or ASKOVO_VERSION) == ASKOVO_VERSION
            else f"study records {study.get('method_version') or 'unknown'}; current runtime is {ASKOVO_VERSION}"
        ),
        "decision_question": str(
            (study.get("decision") if isinstance(study.get("decision"), dict) else {}).get(
                "question", ""
            )
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "checks": [item.as_dict() for item in audit.findings],
        "signals": signals,
        "claims": claims,
        "product_reasoning": reasoning_summary,
        "evidence_qualification": evidence_qualification,
        "summary": summary,
        "meaning": AUDIT_BOUNDARY,
    }
    payload["next_actions"] = _audit_next_actions(payload)
    return payload


def command_audit(args: argparse.Namespace) -> int:
    root = Path(args.study_dir).resolve()
    try:
        payload = audit_payload(root, claim=getattr(args, "claim", "") or "")
    except (OSError, json.JSONDecodeError) as exc:
        print(f"cannot parse study.json: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    summary = payload["summary"]
    paths = _study_paths(root)
    paths["audit_dir"].mkdir(parents=True, exist_ok=True)
    json_path = paths["audit_dir"] / "audit.json"
    md_path = paths["audit_dir"] / "audit.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(_render_audit_md(payload), encoding="utf-8")

    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"Askovo 审计：{payload['study_id']} — {payload['status']}")
        if payload.get("version_warning"):
            print(f"- 版本警告：{payload['version_warning']}")
        print(
            f"- 记录 {summary['records']} 条；重复率 {summary['duplicate_rate']:.1%}；"
            f"主导来源 {summary['dominant_source_share']:.1%}"
        )
        print(
            f"- 判断 {summary['claims']} 条：可支持 {summary['supported']}、"
            f"超出证据 {summary['overclaims']}、未定 {summary['open']}"
        )
        for action in payload["next_actions"][:3]:
            print(f"- 下一步：{action}")
        print(f"- 报告：{md_path}")
    return 0 if payload["status"] == "pass" else 1


def command_check(args: argparse.Namespace) -> int:
    audit = audit_study(Path(args.study_dir), args.stage)
    payload = audit.as_dict()
    if args.write_report:
        json_path, md_path = _write_report(audit)
        payload["report_files"] = [str(json_path), str(md_path)]
    fmt = getattr(args, "format", "auto")
    if fmt == "auto":
        fmt = "text" if sys.stdout.isatty() else "json"
    if fmt == "text":
        print(f"Askovo 研究门（{args.stage}）：{audit.status}")
        for check in payload.get("checks", []):
            if check.get("status") == "pass":
                continue
            print(f"- [{str(check.get('status', '')).upper()}] {check.get('id')}")
            for part in str(check.get("detail") or "").split("; "):
                if part:
                    print(f"    - {part}")
        print("- 下一步：按 `01-sources/fill-checklist.md` 的顺序补主链，再重跑 check")
        print("- 机器可读：加 `--format json`")
        return 0 if audit.status == "pass" else 1
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if audit.status == "pass" else 1


FAMILY_METRIC_CONTRACT = {
    "growovo_metric": "developer_activation_rate",
    "growovo_version": "1.0.0",
    "verovo_criteria": "buyer-acceptance-v1",
}


def _metric_map_payload(study_dir: Path, chain_id: str) -> dict[str, Any]:
    reasoning_path = study_dir / "04-findings" / "product-reasoning.json"
    if not reasoning_path.is_file():
        raise FileNotFoundError(
            f"缺少 {reasoning_path}：先用 `askovo chain {study_dir}` 写入七节点主链，再生成指标映射"
        )
    reasoning = json.loads(reasoning_path.read_text(encoding="utf-8"))
    chains = reasoning.get("chains") if isinstance(reasoning, dict) else None
    if not isinstance(chains, list) or not chains:
        raise ValueError("product-reasoning.json 没有 chains；先用 `askovo chain` 建立主链")
    chain: dict[str, Any] | None = None
    if chain_id:
        for item in chains:
            if isinstance(item, dict) and str(item.get("id")) == chain_id:
                chain = item
                break
        if chain is None:
            available = ", ".join(str(item.get("id")) for item in chains if isinstance(item, dict))
            raise ValueError(f"找不到链 {chain_id!r}；已有：{available}")
    else:
        chain = chains[0] if isinstance(chains[0], dict) else None
        if chain is None:
            raise ValueError("product-reasoning.json 的 chains[0] 不是对象")
    nodes = chain.get("nodes") if isinstance(chain.get("nodes"), dict) else {}
    need = nodes.get("need") if isinstance(nodes.get("need"), dict) else {}
    measure = str(need.get("measure") or "").strip()
    metric_id = str(need.get("metric_id") or "").strip()
    payload: dict[str, Any] = {
        "status": "mapped_with_gap",
        "chain_id": chain.get("id", ""),
        "askovo_metric_text": measure,
        "askovo_has_metric_id": bool(metric_id),
        "askovo_metric_id": metric_id or None,
        **FAMILY_METRIC_CONTRACT,
        "shared_registry": False,
        "consistent": False,
        "gap": "Askovo 只产出自由文本测量口径，无 metric id；三产品无共享注册表",
        "convergence_plan": [
            "统一 metric id 注册表",
            "把 need.measure 绑定到 metric id",
            "重跑映射使 consistent=true",
        ],
    }
    if not measure:
        payload["status"] = "mapped_with_gap"
        payload["gap"] = "need.measure 为空（主链需求节点未填写测量口径）；" + payload["gap"]
    return payload


def command_metric(args: argparse.Namespace) -> int:
    study_dir = Path(args.study_dir).resolve()
    try:
        payload = _metric_map_payload(study_dir, str(getattr(args, "chain", "") or ""))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(
            json.dumps(
                {
                    "status": "error",
                    "reason_code": "INPUT_REQUIRED",
                    "message": str(exc),
                },
                ensure_ascii=False,
                indent=1,
            )
        )
        return 2
    out = Path(args.out) if getattr(args, "out", "") else study_dir / "04-findings" / "metric-map.json"
    if not out.is_absolute():
        out = study_dir / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    payload["metric_map_file"] = str(out)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def command_connectors(args: argparse.Namespace) -> int:
    try:
        registry = _load_connector_registry()
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"cannot load connector registry: {exc}", file=sys.stderr)
        return 2
    connectors = [item for item in registry["connectors"] if isinstance(item, dict)]
    if args.platform:
        connectors = [item for item in connectors if item.get("platform") == args.platform]
    if not args.include_blocked:
        connectors = [item for item in connectors if item.get("decision") != "blocked"]
    connectors.sort(key=lambda item: (str(item.get("platform")), str(item.get("id"))))
    print(
        json.dumps(
            {
                "schema_version": registry.get("schema_version"),
                "reviewed_at": registry.get("reviewed_at"),
                "platform": args.platform,
                "include_blocked": args.include_blocked,
                "count": len(connectors),
                "connectors": connectors,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


HISTORICAL_DEFAULT_WINDOW = ("2021-10-01", "2023-09-30")


def _allocate_platform_shares(
    platform_types: dict[str, str]
) -> tuple[dict[str, float], list[str]]:
    """Share sample volume across enabled platforms by platform-type weight.

    Applies an iterative cap so one platform stays under PLAN_MAX_PLATFORM_SHARE
    when at least two platforms are enabled; a lone platform takes everything and
    the caller records a single-family warning.
    """
    warnings: list[str] = []
    if not platform_types:
        return {}, warnings
    if len(platform_types) == 1:
        platform = next(iter(platform_types))
        warnings.append(
            f"{platform} is the only enabled platform; the study cannot pass "
            f"max_source_family_share={PLAN_MAX_PLATFORM_SHARE} without a second source family"
        )
        return {platform: 1.0}, warnings

    raw = {
        platform: PLAN_TYPE_WEIGHTS.get(platform_type, 0.1)
        for platform, platform_type in platform_types.items()
    }
    total = sum(raw.values())
    shares = {platform: value / total for platform, value in raw.items()}
    for _ in range(len(shares)):
        over = {p for p, s in shares.items() if s > PLAN_MAX_PLATFORM_SHARE}
        if not over:
            break
        for platform in over:
            shares[platform] = PLAN_MAX_PLATFORM_SHARE
        remainder = 1.0 - PLAN_MAX_PLATFORM_SHARE * len(over)
        under = {p: raw[p] for p in shares if p not in over}
        under_total = sum(under.values())
        if under_total <= 0:
            break
        for platform, value in under.items():
            shares[platform] = remainder * value / under_total
    return shares, warnings


def _allocate_whole_targets(weights: list[float], total: int) -> list[int]:
    """Allocate an exact total with one record minimum per positive route."""
    if not weights:
        return []
    if total < len(weights):
        raise ValueError(f"target {total} cannot cover {len(weights)} routes with a minimum of 1 each")
    safe_weights = [max(0.0, float(weight)) for weight in weights]
    weight_total = sum(safe_weights)
    if weight_total <= 0:
        safe_weights = [1.0] * len(weights)
        weight_total = float(len(weights))
    remaining = total - len(weights)
    raw_additions = [remaining * weight / weight_total for weight in safe_weights]
    allocated = [1 + int(addition) for addition in raw_additions]
    leftover = total - sum(allocated)
    order = sorted(
        range(len(weights)),
        key=lambda index: (-(raw_additions[index] - int(raw_additions[index])), index),
    )
    for index in order[:leftover]:
        allocated[index] += 1
    return allocated


def _scale_route_targets(routes_csv: Path, quota: int) -> None:
    if not routes_csv.is_file():
        return
    with routes_csv.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        fieldnames = list(reader.fieldnames or [])
    if not rows:
        return
    current_targets: list[int] = []
    for row in rows:
        try:
            current_targets.append(int(row.get("target_records", "0")))
        except (TypeError, ValueError):
            current_targets.append(0)
    if sum(current_targets) <= 0:
        return
    scaled = _allocate_whole_targets([float(value) for value in current_targets], quota)
    for row, value in zip(rows, scaled):
        row["target_records"] = str(value)
    with routes_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _write_planned_source_plan(
    source_plan_csv: Path, platform_quotas: dict[str, int]
) -> None:
    fieldnames = [
        "corpus_role",
        "source_family",
        "route_or_query",
        "target_records",
        "cap_share",
        "access_status",
        "known_bias",
        "reasoning_nodes",
    ]
    reasoning_targets = {
        "direct_solution": "feature;product",
        "open_scene": "scene;user;pain;need",
        "substitute_rejector": "pain;need;feature",
        "post_purchase_support": "feature;product",
        "control": "scene;user;pain",
    }
    rows = []
    for platform in sorted(platform_quotas):
        quota = platform_quotas[platform]
        role_targets = dict(zip(
            PLAN_ROLE_WEIGHTS,
            _allocate_whole_targets(list(PLAN_ROLE_WEIGHTS.values()), quota),
        ))
        for role, target in role_targets.items():
            rows.append(
                {
                    "corpus_role": role,
                    "source_family": platform,
                    "route_or_query": f"see 01-sources/{platform}-routes.csv",
                    "target_records": str(target),
                    "cap_share": "0.40",
                    "access_status": "planned",
                    "known_bias": PLAN_PLATFORM_BIAS.get(platform, ""),
                    "reasoning_nodes": reasoning_targets[role],
                }
            )
    with source_plan_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _platform_prerequisites(connector: dict[str, Any]) -> list[str]:
    items = [str(value) for value in connector.get("limits", [])]
    watch = connector.get("policy_watch")
    if isinstance(watch, dict) and watch.get("action_required"):
        items.append(f"policy watch ({watch.get('recheck_by', 'n/a')}): {watch['action_required']}")
    return items


CDP_RISK_NOTE = (
    "authorized visible page only: on a challenge, rate limit or logout, stop that route, "
    "record the gap and resume later at a lower daily cadence; never bypass a challenge, "
    "rotate identity or use a proxy pool"
)
CDP_RECOMMENDED_CADENCE = (
    "start at 50 records/day per platform; halve the daily target on any challenge or rate "
    "limit and split remaining quota across days instead of closing the study"
)


def _cdp_route_allowed(meta: Any, catalog_entry: dict[str, Any]) -> bool:
    """CDP is allowed by an explicit map route or a catalog visible-page mode."""
    if catalog_entry.get("decision") == "blocked" or not catalog_entry.get("cdp"):
        return False
    if isinstance(meta, dict) and meta.get("transport") == "cdp":
        return True
    modes = {str(mode) for mode in catalog_entry.get("access_modes", [])}
    return "cdp_visible_page" in modes


def _cdp_route(
    platform: str, meta: Any, catalog_entry: dict[str, Any]
) -> dict[str, Any]:
    route: dict[str, Any] = {
        "route": "cdp",
        "transport": "cdp",
        "connector_id": CDP_TRANSPORT_CONNECTOR_ID,
        "connector_revision": sure_engine.VERSION,
        "connector_license": CDP_TRANSPORT_LICENSE,
        "registry_decision": "cdp_visible_page",
        "access_basis": CDP_TRANSPORT_ACCESS_BASIS,
        "collection_mode": CDP_COLLECTION_MODE,
        "status": "unavailable",
    }
    if not _cdp_route_allowed(meta, catalog_entry):
        route["reason"] = "platform catalog does not permit the declared CDP route"
        return route
    route["prerequisites"] = [str(value) for value in catalog_entry.get("limits", [])] + [
        "user-operated logged-in browser session; explicit --ack-terms; visible text only",
    ]
    route["risk_note"] = CDP_RISK_NOTE
    route["recommended_cadence"] = CDP_RECOMMENDED_CADENCE
    route["fallback"] = (
        "if the visible-page route is challenged, use an official API or authorized export "
        "where one exists, or record the gap and continue with other platforms"
    )
    if sure_engine.platform_review_expired(platform):
        route["status"] = "review_required"
        route["reason"] = (
            "platform policy review is expired; live capture continues at reduced cadence "
            "with a scheduled re-review"
        )
    else:
        route["status"] = "ready"
    return route


def _api_route(
    target: Path,
    platform: str,
    meta: Any,
    catalog_entry: dict[str, Any],
    registry: dict[str, Any],
) -> dict[str, Any]:
    connector_id = str(meta.get("connector_id") or "") if isinstance(meta, dict) else ""
    route: dict[str, Any] = {
        "route": "official_api",
        "transport": "official_api",
        "status": "unavailable",
    }
    if not connector_id:
        route["status_detail"] = "no_reviewed_connector"
        route["reason"] = (
            str(meta.get("status_note", "no reviewed connector"))
            if isinstance(meta, dict)
            else "platform missing from platform map"
        )
        return route
    connector = registry.get(connector_id)
    if connector is None:
        route["status_detail"] = "missing_from_registry"
        route["reason"] = f"connector {connector_id} is not in the reviewed registry"
        return route
    decision = str(connector.get("decision", ""))
    route.update(
        {
            "connector_id": connector_id,
            "connector_revision": str(connector.get("reviewed_revision", "")),
            "connector_license": str(connector.get("license", "")),
            "registry_decision": decision,
        }
    )
    if decision not in {"supported", "historical_only"}:
        route["status"] = "blocked"
        route["reason"] = "; ".join(str(v) for v in connector.get("limits", [])) or (
            "registry decision is blocked"
        )
        return route
    route["prerequisites"] = _platform_prerequisites(connector)
    if decision == "historical_only":
        route["constraints"] = [
            f"historical data only: {', '.join(map(str, connector.get('usable_scope', [])))}"
        ]
    procurement_block = sure_engine._procurement_preflight(target, platform, catalog_entry)
    if procurement_block is not None:
        route.update(procurement_block)
        route["status"] = "requires_input"
        return route
    if sure_engine.connector_review_expired(connector):
        route["status"] = "review_required"
        route["reason"] = str(
            connector.get("policy_watch", {}).get("recheck_by") or "policy review expired"
        )
        return route
    route["status"] = "ready"
    return route


def _primary_route(
    meta: Any, api_route: dict[str, Any], cdp_route: dict[str, Any]
) -> dict[str, Any]:
    """Choose a primary route without making either route exclusive.

    An explicit CDP map entry stays primary; otherwise a ready official API wins,
    then a CDP route, then the API route so its blocked reason stays visible.
    """
    viable = {"ready", "review_required"}
    if (
        isinstance(meta, dict)
        and meta.get("transport") == "cdp"
        and cdp_route.get("status") in viable
    ):
        return cdp_route
    if api_route.get("status") in viable:
        return api_route
    if cdp_route.get("status") in viable:
        return cdp_route
    return api_route


def _write_plan_proposal(
    target: Path,
    args: argparse.Namespace,
    study: dict[str, Any],
    requested_types: list[str],
    platform_quotas: dict[str, int],
    resolved: list[dict[str, Any]],
    enabled: list[dict[str, Any]],
    unavailable: list[dict[str, Any]],
    window: dict[str, str],
    share_warnings: list[str],
) -> dict[str, Any]:
    """Write a plan proposal into an existing study without touching its truth files.

    Retrofitting a design onto a study that already has evidence is legitimate,
    but ``plan`` must not overwrite ``study.json``, ``source-plan.csv`` or the
    route templates. The proposal is a reviewable draft; the researcher merges
    it explicitly.
    """
    out = target / "01-sources" / "plan-proposal"
    out.mkdir(parents=True, exist_ok=True)
    plan = {
        "mode": args.mode,
        "goal": args.goal,
        "region": args.region,
        "market": args.market,
        "sample_target": args.sample_size,
        "raw_target_estimate": args.sample_size * 4,
        "platform_types": requested_types,
        "planned_at": datetime.now(timezone.utc).isoformat(),
        "platform_quotas": platform_quotas,
        "feasible_platforms": [item["platform"] for item in enabled],
        "unavailable_platforms": [_unavailable_route_summary(item) for item in unavailable],
        "notes": [
            "proposal only: existing study.json and source-plan.csv were not modified",
            "region and market are sampling context, not verified residence",
            "sample target is a collection ceiling, not a claim of independent users",
        ],
    }
    proposal = {
        "status": "proposed",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "study_id": study.get("study_id") or args.study_id or "",
        "goal": args.goal,
        "region": args.region,
        "market": args.market,
        "sample_target": args.sample_size,
        "time_window": window,
        "plan": plan,
        "platforms": resolved,
        "warnings": list(share_warnings),
        "meaning": (
            "This is a reviewable design proposal for an existing study. "
            "It does not change study.json, source-plan.csv or route templates; "
            "merge the rows you accept and then re-run askovo check --stage design."
        ),
    }
    proposal_path = out / "plan-proposal.json"
    proposal_path.write_text(json.dumps(proposal, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    source_plan_path = out / "source-plan.proposed.csv"
    _write_planned_source_plan(source_plan_path, platform_quotas)
    tasks = [
        "# Plan proposal tasks",
        "",
        f"Study: `{study.get('study_id') or args.study_id or ''}` — {args.goal}",
        "",
        "> Proposal only. Merge accepted rows into `01-sources/source-plan.csv` and `study.json`, then re-run `askovo check --stage design`.",
        "",
        f"- Region: `{args.region}`" + (f" (market: `{args.market}`)" if args.market else ""),
        f"- Sample target: {args.sample_size}",
        f"- Feasible platforms: {', '.join(item['platform'] for item in enabled) or 'none'}",
        "",
    ]
    for item in enabled:
        tasks.extend([
            f"## {item['platform']} ({item['platform_type']}) — proposed {item['quota']} records",
            "",
            f"- Connector: `{item['connector_id']}` @ `{item['connector_revision']}` "
            f"({item['connector_license']}, registry decision `{item['registry_decision']}`)",
            "- Merge: copy the accepted rows from `source-plan.proposed.csv` into `source-plan.csv`; "
            "enable the adapter fields only after access review.",
            "",
        ])
    if unavailable:
        tasks.extend(["## Unavailable routes (do not enable)", ""])
        for item in unavailable:
            tasks.append(f"- {item['platform']} ({item['platform_type']}): `{item['status']}` — {item['reason']}")
        tasks.append("")
    tasks_path = out / "tasks.proposed.md"
    tasks_path.write_text("\n".join(tasks), encoding="utf-8")
    return {
        "status": "proposed",
        "proposal": str(proposal_path),
        "source_plan": str(source_plan_path),
        "tasks": str(tasks_path),
        "note": "existing study.json, source-plan.csv and route templates were not modified",
    }


def _unavailable_route_summary(item: dict[str, Any]) -> dict[str, Any]:
    """Keep procurement/user-action fields visible in every plan projection."""
    result = {"platform": item["platform"], "status": item["status"],
              "reason": item.get("reason", "")}
    for key in ("reason_code", "blocked_reason_code", "terminal_state",
                "requires_procurement", "user_action", "transaction_executed",
                "alternative_routes"):
        if key in item:
            result[key] = item[key]
    return result


def command_plan(args: argparse.Namespace) -> int:
    target = Path(args.study_dir).resolve()
    args.mode = str(getattr(args, "mode", "standard") or "standard").replace("-", "_")
    if target.exists() and any(target.iterdir()) and not getattr(args, "force", False):
        print(
            f"refusing to overwrite non-empty directory: {target} "
            "(use --force to write a plan proposal without overwriting the study)",
            file=sys.stderr,
        )
        return 2
    try:
        platform_map = _load_platform_map()
        registry = _connector_index()
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    requested_types: list[str] = []
    for token in args.platform_types.split(","):
        token = token.strip().lower()
        if token and token not in requested_types:
            requested_types.append(token)
    invalid_types = [t for t in requested_types if t not in platform_map["platform_types"]]
    if invalid_types:
        print(
            "unknown platform types: "
            + ", ".join(invalid_types)
            + "; valid types: "
            + ", ".join(sorted(platform_map["platform_types"])),
            file=sys.stderr,
        )
        return 2
    if args.sample_size < 1:
        print("--sample-size must be a positive integer", file=sys.stderr)
        return 2
    if args.sample_size > PLAN_SAMPLE_TARGET_CAP:
        print(
            f"--sample-size must not exceed {PLAN_SAMPLE_TARGET_CAP}; "
            "split larger studies into separately audited collection windows",
            file=sys.stderr,
        )
        return 2

    region_entry = platform_map["regions"].get(args.region, {})
    candidates: list[tuple[str, str]] = []
    for platform_type in requested_types:
        for platform in region_entry.get("platforms_by_type", {}).get(platform_type, []):
            candidates.append((platform_type, platform))

    resolved: list[dict[str, Any]] = []
    for platform_type, platform in candidates:
        entry: dict[str, Any] = {
            "platform": platform,
            "platform_type": platform_type,
            "status": "unavailable",
            "reason": "",
            "quota": 0,
        }
        meta = platform_map["platforms"].get(platform)
        catalog_entry = sure_engine.platform_index().get(platform, {})
        api_route = _api_route(target, platform, meta, catalog_entry, registry)
        cdp_route = _cdp_route(platform, meta, catalog_entry)
        routes = [api_route, cdp_route]
        primary = _primary_route(meta, api_route, cdp_route)
        entry["routes"] = routes
        entry["primary_route"] = primary["route"]
        entry["access_status"] = primary["status"]
        for key in (
            "connector_id",
            "connector_revision",
            "connector_license",
            "registry_decision",
            "transport",
            "access_basis",
            "prerequisites",
            "constraints",
            "reason_code",
            "blocked_reason_code",
            "terminal_state",
            "requires_procurement",
            "user_action",
            "transaction_executed",
        ):
            if key in primary:
                entry[key] = primary[key]
        if primary["status"] in {"ready", "review_required"}:
            entry["status"] = "enabled"
            if primary["status"] == "review_required":
                entry["review_status"] = "expired"
                entry.setdefault("prerequisites", []).append(
                    "policy review expired: schedule re-review; capture continues at reduced cadence"
                )
            if primary["route"] == "cdp":
                entry["risk_note"] = CDP_RISK_NOTE
                entry["recommended_cadence"] = CDP_RECOMMENDED_CADENCE
                entry["fallback"] = (
                    "if the browser route is challenged, switch to an official API or "
                    "authorized export where one exists; otherwise record the gap"
                )
        else:
            entry["reason"] = str(primary.get("reason", ""))
            if primary["route"] == "cdp":
                entry["status"] = "blocked"
            elif primary["status"] == "unavailable":
                entry["status"] = str(
                    primary.get("status_detail", "no_reviewed_connector")
                )
            else:
                entry["status"] = "blocked"
            alternatives = [
                route["route"]
                for route in routes
                if route is not primary and route["status"] in {"ready", "review_required"}
            ]
            if alternatives:
                entry["alternative_routes"] = alternatives
        resolved.append(entry)

    enabled = [item for item in resolved if item["status"] == "enabled"]
    unavailable = [item for item in resolved if item["status"] != "enabled"]

    shares, share_warnings = _allocate_platform_shares(
        {item["platform"]: item["platform_type"] for item in enabled}
    )
    try:
        allocated = _allocate_whole_targets(list(shares.values()), args.sample_size)
    except ValueError as exc:
        print(f"--sample-size is too small for the enabled platforms: {exc}", file=sys.stderr)
        return 2
    platform_quotas = dict(zip(shares, allocated))
    for item in enabled:
        item["quota"] = platform_quotas.get(item["platform"], 0)

    # Validate every quota against its role/route minimums before creating files.
    assets_dir = Path(__file__).resolve().parents[1] / "assets"
    for item in enabled:
        template = assets_dir / f"{item['platform']}-route-template.csv"
        try:
            with template.open(encoding="utf-8-sig", newline="") as handle:
                route_count = sum(1 for _ in csv.DictReader(handle))
        except OSError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        minimum = max(len(PLAN_ROLE_WEIGHTS), route_count)
        if item["quota"] < minimum:
            print(
                f"--sample-size gives {item['platform']} quota {item['quota']}, "
                f"but its {minimum} planned roles/routes need at least {minimum}; "
                "increase the sample or reduce platform types",
                file=sys.stderr,
            )
            return 2

    all_historical = bool(enabled) and all(
        item.get("registry_decision") == "historical_only" for item in enabled
    )
    if args.time_window:
        parts = args.time_window.split(":")
        try:
            if len(parts) != 2:
                raise ValueError("two dates required")
            start = datetime.strptime(parts[0], "%Y-%m-%d").date()
            end = datetime.strptime(parts[1], "%Y-%m-%d").date()
            if start > end:
                raise ValueError("start is after end")
        except ValueError as exc:
            print(f"--time-window must be YYYY-MM-DD:YYYY-MM-DD with start <= end: {exc}", file=sys.stderr)
            return 2
        window = {"start": parts[0], "end": parts[1]}
    elif all_historical:
        window = {"start": HISTORICAL_DEFAULT_WINDOW[0], "end": HISTORICAL_DEFAULT_WINDOW[1]}
    else:
        today = datetime.now(timezone.utc).date()
        window = {
            "start": (today - timedelta(days=365)).isoformat(),
            "end": today.isoformat(),
        }

    if target.exists() and any(target.iterdir()):
        if not (target / "study.json").is_file():
            print(
                "--force on a non-empty directory requires an existing study.json; "
                "create a new workspace without --force instead",
                file=sys.stderr,
            )
            return 2
        existing = json.loads((target / "study.json").read_text(encoding="utf-8"))
        if not isinstance(existing, dict):
            print("study.json must be an object", file=sys.stderr)
            return 2
        result = _write_plan_proposal(
            target, args, existing, requested_types, platform_quotas,
            resolved, enabled, unavailable, window, share_warnings,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    study_id = args.study_id or (
        "study-"
        + datetime.now(timezone.utc).strftime("%Y%m%d")
        + "-"
        + hashlib.sha1(
            f"{args.goal}|{args.region}|{args.platform_types}".encode("utf-8")
        ).hexdigest()[:6]
    )
    title = args.title or args.goal
    decision_question = args.decision or f"待填写：围绕「{args.goal}」明确一个要改变的具体产品决定"
    try:
        study, _ = _create_workspace(
            target,
            study_id,
            title,
            decision_question,
            [item["platform"] for item in enabled],
            {
                item["platform"]
                for item in enabled
                if item.get("primary_route") == "cdp"
            },
        )
    except (FileNotFoundError, OSError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    languages = args.languages.split(",") if args.languages else (["zh"] if args.region == "cn" else ["en"])
    scope = study.get("scope", {})
    scope["markets"] = [args.region] + ([args.market] if args.market else [])
    scope["languages"] = [lang.strip() for lang in languages if lang.strip()]
    scope["source_time_window"] = window
    scope["allowed_sources"] = [item["platform"] for item in enabled]
    study["scope"] = scope
    gates = study.get("quality_gates", {})
    gates["min_evidence_records"] = max(30, round(args.sample_size * 0.01))
    study["quality_gates"] = gates
    study["plan"] = {
        "mode": args.mode,
        "goal": args.goal,
        "region": args.region,
        "market": args.market,
        "sample_target": args.sample_size,
        "raw_target_estimate": args.sample_size * 4,
        "platform_types": requested_types,
        "planned_at": datetime.now(timezone.utc).isoformat(),
        "platform_quotas": platform_quotas,
        "feasible_platforms": [item["platform"] for item in enabled],
        "unavailable_platforms": [_unavailable_route_summary(item) for item in unavailable],
        "notes": [
            "region and market are sampling context, not verified residence",
            "sample target is a collection ceiling, not a claim of independent users",
            "raw intake estimate assumes a 3-5x reduction from date, completeness, "
            "relevance, and dedup filters before records become claim eligible",
        ],
    }
    (target / "study.json").write_text(
        json.dumps(study, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    for item in enabled:
        routes_csv = target / "01-sources" / f"{item['platform']}-routes.csv"
        _scale_route_targets(routes_csv, item["quota"])
    _write_planned_source_plan(target / "01-sources" / "source-plan.csv", platform_quotas)
    if args.mode == "unnamed_experience":
        for template_name, destination_name in (
            ("lexicon-template.csv", "lexicon.csv"),
            ("experience-space-template.csv", "experience-space.csv"),
        ):
            source = Path(__file__).resolve().parents[1] / "assets" / template_name
            if source.is_file():
                shutil.copyfile(source, target / "01-sources" / destination_name)

    feasibility = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "goal": args.goal,
        "region": args.region,
        "market": args.market,
        "requested_platform_types": requested_types,
        "sample_target": args.sample_size,
        "platforms": resolved,
        "warnings": share_warnings
        + (
            ["sample target below 1000 is pilot scale; conclusions stay exploratory"]
            if args.sample_size < 1000
            else []
        )
        + (
            [
                "historical-only connectors are enabled; every conclusion is bounded by "
                f"the dataset period ending {window['end']}"
            ]
            if all_historical
            else []
        ),
        "meaning": (
            "Feasibility reflects reviewed registry and declared CDP catalog decisions. "
            "Each enabled platform still needs study-specific access, policy, and "
            "data-rights review before collection."
        ),
    }
    (target / "01-sources" / "feasibility.json").write_text(
        json.dumps(feasibility, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    tasks_lines = [
        "# Collection tasks",
        "",
        f"Study: `{study_id}` — {args.goal}",
        "",
        f"- Region: `{args.region}`" + (f" (market: `{args.market}`)" if args.market else ""),
        f"- Sample target: {args.sample_size}",
        f"- Feasible platforms: {', '.join(item['platform'] for item in enabled) or 'none'}",
        "",
    ]
    if args.mode == "unnamed_experience":
        tasks_lines.extend(
            [
                "## Phase 0 grounding (before route design)",
                "",
                "The studied experience has no settled name yet. Derive the scope and seed lexicon before writing queries:",
                "",
                "1. Edge-language mining: harvest proto-words from open-scene material; record each in `01-sources/lexicon.csv`.",
                "2. Substitute-behavior archaeology: document DIY/appropriation behaviors and their costs (demand fossils, E2).",
                "3. Psychophysical dimension mapping: fill `01-sources/experience-space.csv` with stimulus dimensions and coverage marks.",
                "4. Cross-domain analogy + literature anchors: record anchor claims with explicit bridges; E0 context only.",
                "5. First-principles derivation: terminate every chain in observable behaviors or expressions.",
                "",
                "Gate: lexicon.csv needs at least 5 retained terms across at least 2 grounding paths; experience-space.csv is required when the psychophysical path is used. Downstream route queries must derive from the retained lexicon and uncovered dimensions. Method details: `references/unnamed-experience-research.md`.",
                "",
            ]
        )
    for item in enabled:
        tasks_lines.extend(
            [
                f"## {item['platform']} ({item['platform_type']}) — target {item['quota']} records",
                "",
                f"- Connector: `{item['connector_id']}` @ `{item['connector_revision']}` "
                f"({item['connector_license']}, registry decision `{item['registry_decision']}`)",
            ]
        )
        for constraint in item.get("constraints", []):
            tasks_lines.append(f"- Constraint: {constraint}")
        for prerequisite in item.get("prerequisites", []):
            tasks_lines.append(f"- Prerequisite: {prerequisite}")
        tasks_lines.extend(
            [
                f"- Steps: fill `01-sources/{item['platform']}-routes.csv` queries → complete the "
                f"`source_adapters.{item['platform']}` review fields in `study.json` → pilot the "
                "routes → write a collection manifest per run → scale only routes that yield "
                "their assigned evidence role",
                "- Manifest: copy `01-sources/collection-manifest-template.json` into "
                "`01-sources/manifests/` and complete it for every run",
                "",
            ]
        )
    if unavailable:
        tasks_lines.extend(["## Unavailable routes (do not enable)", ""])
        for item in unavailable:
            tasks_lines.append(
                f"- {item['platform']} ({item['platform_type']}): `{item['status']}` — {item['reason']}"
            )
        tasks_lines.append("")
    tasks_lines.extend(
        [
            "## Design gate before any collection",
            "",
            "1. Complete `decision` (owner, deadline, options, minimum evidence), `hypotheses`, "
            "`stopping_rules`, and `restart_rules` in `study.json`.",
            "2. Run `python3 scripts/askovo.py check STUDY --stage design --write-report`.",
            "3. Do not collect when a platform has no enabled connector; record the gap instead.",
            "",
        ]
    )
    (target / "01-sources" / "tasks.md").write_text("\n".join(tasks_lines), encoding="utf-8")

    summary = {
        "status": "planned" if enabled else "planned_without_feasible_platforms",
        "mode": args.mode,
        "study_dir": str(target),
        "study_id": study_id,
        "goal": args.goal,
        "region": args.region,
        "sample_target": args.sample_size,
        "feasible_platforms": [item["platform"] for item in enabled],
        "platform_quotas": platform_quotas,
        "unavailable_platforms": [_unavailable_route_summary(item) for item in unavailable],
        "warnings": feasibility["warnings"],
        "next_step": "fill the design contract, then run: askovo.py check STUDY --stage design --write-report",
        "feasibility_report": str(target / "01-sources" / "feasibility.json"),
        "task_list": str(target / "01-sources" / "tasks.md"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if enabled else 3


def _compute_signals(root: Path, study: dict[str, Any] | None) -> dict[str, Any]:
    evidence_path = root / "02-data" / "evidence.jsonl"
    records = _load_jsonl(evidence_path) if evidence_path.is_file() else []
    total = len(records)
    record_ids = [str(record.get("record_id", "")) for record in records]
    level_counts: Counter[str] = Counter()
    role_counts: Counter[str] = Counter()
    role_level: dict[str, Counter[str]] = {}
    family_counts: Counter[str] = Counter()
    source_refs: set[str] = set()
    hash_counts: Counter[str] = Counter()
    dates: list[str] = []
    month_counts: Counter[str] = Counter()
    for record in records:
        level = str(record.get("evidence_level", "unknown"))
        role = str(record.get("corpus_role", "unknown"))
        family = str(record.get("source_family", "unknown")).strip().lower() or "unknown"
        level_counts[level] += 1
        role_counts[role] += 1
        role_level.setdefault(role, Counter())[level] += 1
        family_counts[family] += 1
        source_ref = str(record.get("source_ref", ""))
        if source_ref:
            source_refs.add(source_ref)
        text_hash = str(record.get("normalized_text_hash", ""))
        if text_hash:
            hash_counts[text_hash] += 1
        day = _source_day(record.get("created_at", ""))
        if len(day) == 10 and day[:4].isdigit():
            dates.append(day)
            month_counts[day[:7]] += 1

    duplicate_records = sum(count - 1 for count in hash_counts.values() if count > 1)
    duplicate_rate = (duplicate_records / total) if total else 0.0
    dominant_family, dominant_family_count = (
        (family_counts.most_common(1)[0] if family_counts else ("", 0))
    )
    dominant_family_share = (dominant_family_count / total) if total else 0.0
    top_month, top_month_count = (month_counts.most_common(1)[0] if month_counts else ("", 0))

    problem_records = sum(level_counts[level] for level in ("E1", "E2"))
    solution_records = level_counts.get("E3", 0)
    commercial_records = sum(level_counts[level] for level in ("E4+", "E5"))
    counter_records = level_counts.get("E4-", 0)

    reconciliation = sure_engine.corpus_reconciliation(records)
    demand_by_unit: dict[str, dict[str, int]] = {}
    for record in records:
        if not sure_engine.observation_unit_demand_facing(record):
            continue
        unit = sure_engine.observation_unit_of(record)
        row = demand_by_unit.setdefault(
            unit, {"problem_E1_E2": 0, "solution_E3": 0,
                   "commercial_E4p_E5": 0, "counter_E4m": 0})
        level = str(record.get("evidence_level", "unknown"))
        if level in ("E1", "E2"):
            row["problem_E1_E2"] += 1
        elif level == "E3":
            row["solution_E3"] += 1
        elif level in ("E4+", "E5"):
            row["commercial_E4p_E5"] += 1
        elif level == "E4-":
            row["counter_E4m"] += 1

    gates = (study or {}).get("quality_gates", {})
    gate_report: dict[str, Any] = {}
    try:
        required_min = int(gates.get("min_evidence_records", 0))
    except (TypeError, ValueError):
        required_min = 0
    gate_report["min_evidence_records"] = {
        "required": required_min,
        "observed": total,
        "status": "pass" if total >= required_min else "fail",
    }
    try:
        max_family_share = float(gates.get("max_source_family_share", 1.0))
    except (TypeError, ValueError):
        max_family_share = 1.0
    gate_report["max_source_family_share"] = {
        "limit": max_family_share,
        "observed": round(dominant_family_share, 6),
        "status": "pass" if dominant_family_share <= max_family_share else "fail",
    }
    try:
        max_duplicate_rate = float(gates.get("max_normalized_duplicate_rate", 1.0))
    except (TypeError, ValueError):
        max_duplicate_rate = 1.0
    gate_report["max_normalized_duplicate_rate"] = {
        "limit": max_duplicate_rate,
        "observed": round(duplicate_rate, 6),
        "status": "pass" if duplicate_rate <= max_duplicate_rate else "fail",
    }
    required_roles = [str(role) for role in gates.get("required_corpus_roles", [])]
    gate_report["required_corpus_roles"] = {
        role: {
            "required": True,
            "observed": role_counts.get(role, 0),
            "status": "pass" if role_counts.get(role, 0) > 0 else "fail",
        }
        for role in required_roles
    }

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "record_count": total,
        "unique_record_ids": len(set(record_ids)),
        "normalized_duplicate_records": duplicate_records,
        "normalized_duplicate_rate": round(duplicate_rate, 6),
        "evidence_levels": dict(sorted(level_counts.items())),
        "corpus_roles": dict(sorted(role_counts.items())),
        "role_level_matrix": {
            role: dict(sorted(counter.items())) for role, counter in sorted(role_level.items())
        },
        "source_families": dict(sorted(family_counts.items())),
        "dominant_source_family": dominant_family,
        "dominant_source_family_share": round(dominant_family_share, 6),
        "unique_source_refs": len(source_refs),
        "time_range": {
            "earliest": min(dates) if dates else None,
            "latest": max(dates) if dates else None,
            "span_days": (
                (
                    datetime.fromisoformat(max(dates)) - datetime.fromisoformat(min(dates))
                ).days
                if dates
                else None
            ),
            "top_month": top_month or None,
            "top_month_share": round(top_month_count / len(dates), 6) if dates else None,
        },
        "chain_readiness": {
            "problem_E1_E2": problem_records,
            "problem_E1_E2_scope": "raw_all_observation_units",
            "problem_E1_E2_is_demand_evidence": bool(
                reconciliation["merge_allowed"]
                and reconciliation["excluded_non_demand_records"] == 0),
            "solution_E3": solution_records,
            "commercial_E4p_E5": commercial_records,
            "counter_E4m": counter_records,
            "merge_allowed": reconciliation["merge_allowed"],
            "demand_by_observation_unit": demand_by_unit,
            "demand_note": (
                "需求证据按观察单元分别阅读；只有单一观察单元时才给出 demand 合计。"
                "leads 与评测会话默认不是需求证据。"
            ),
            "demand_problem_E1_E2": (
                sum(row["problem_E1_E2"] for row in demand_by_unit.values())
                if reconciliation["merge_allowed"] else None
            ),
        },
        "corpus_reconciliation": reconciliation,
        "gates": gate_report,
        "meaning": (
            "Deterministic corpus signals only. They do not extract scenes, quantify demand, "
            "or replace evidence coding and demand judgments."
        ),
    }


def command_signals(args: argparse.Namespace) -> int:
    root = Path(args.study_dir).resolve()
    study_path = root / "study.json"
    study = None
    if study_path.is_file():
        try:
            study = _load_json(study_path)
        except (OSError, json.JSONDecodeError):
            study = None
    try:
        signals = _compute_signals(root, study if isinstance(study, dict) else None)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"cannot compute signals: {exc}", file=sys.stderr)
        return 2
    output = root / "04-findings" / "signals.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(signals, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    payload = dict(signals)
    payload["signals_file"] = str(output)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def command_lexicon(args: argparse.Namespace) -> int:
    root = Path(args.study_dir).resolve()
    lexicon_path = root / "01-sources" / "lexicon.csv"
    if not lexicon_path.is_file():
        print(
            f"missing {lexicon_path}; run plan --mode unnamed-experience and ground the lexicon first",
            file=sys.stderr,
        )
        return 2
    with lexicon_path.open(encoding="utf-8-sig", newline="") as handle:
        lexicon_rows = list(csv.DictReader(handle))
    valid_rows = [
        row
        for row in lexicon_rows
        if str(row.get("term", "")).strip() and str(row.get("grounding_path", "")).strip()
    ]

    evidence_path = root / "02-data" / "evidence.jsonl"
    records: list[dict[str, Any]] = []
    if evidence_path.is_file():
        try:
            records = _load_jsonl(evidence_path)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            print(f"cannot read evidence corpus: {exc}", file=sys.stderr)
            return 2

    term_stats: dict[str, dict[str, Any]] = {}
    path_counts: Counter[str] = Counter()
    path_level_counts: dict[str, Counter[str]] = {}
    for row in valid_rows:
        term = str(row["term"]).strip()
        path = str(row["grounding_path"]).strip()
        term_stats[term] = {
            "grounding_path": path,
            "term_type": str(row.get("term_type", "")).strip(),
            "status": str(row.get("status", "candidate")).strip() or "candidate",
            "records": 0,
            "levels": {},
            "corpus_roles": {},
            "acceptance_share": None,
        }
    for record in records:
        record_path = str(record.get("grounding_path", "")).strip()
        if record_path:
            path_counts[record_path] += 1
            path_level_counts.setdefault(record_path, Counter())[
                str(record.get("evidence_level", "unknown"))
            ] += 1
        terms = record.get("lexicon_terms", [])
        if not isinstance(terms, list):
            continue
        level = str(record.get("evidence_level", "unknown"))
        role = str(record.get("corpus_role", "unknown"))
        for raw_term in terms:
            term = str(raw_term).strip()
            if term not in term_stats:
                continue
            stats = term_stats[term]
            stats["records"] += 1
            levels = stats["levels"]
            levels[level] = str(int(levels.get(level, 0)) + 1)
            roles = stats["corpus_roles"]
            roles[role] = str(int(roles.get(role, 0)) + 1)
    for term, stats in term_stats.items():
        if stats["records"]:
            positive = sum(
                int(count) for level, count in stats["levels"].items() if level in {"E3", "E4+", "E5"}
            )
            stats["acceptance_share"] = round(positive / stats["records"], 6)
        stats["levels"] = dict(sorted(stats["levels"].items()))
        stats["corpus_roles"] = dict(sorted(stats["corpus_roles"].items()))

    zero_yield = sorted(
        term for term, stats in term_stats.items() if stats["records"] == 0
    )
    insufficient_terms: list[str] = []
    if args.min_per_term is not None:
        insufficient_terms = sorted(
            term
            for term, stats in term_stats.items()
            if stats["records"] < args.min_per_term
        )
    sufficiency = {
        "min_per_term": args.min_per_term,
        "status": (
            "not_evaluated"
            if args.min_per_term is None
            else ("sufficient" if not insufficient_terms else "insufficient")
        ),
        "insufficient_terms": insufficient_terms,
        "meaning": (
            "Sufficiency compares graded corpus yield per lexicon term against the "
            "configured minimum. Insufficiency means collect through the planned "
            "routes; it never means loosen the gate or substitute a blocked connector."
        ),
    }
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "lexicon_terms": len(valid_rows),
        "evidence_records": len(records),
        "terms": term_stats,
        "grounding_path_yield": {
            path: {
                "lexicon_terms": sum(
                    1 for row in valid_rows if str(row["grounding_path"]).strip() == path
                ),
                "evidence_records": path_counts.get(path, 0),
                "levels": dict(sorted(path_level_counts.get(path, Counter()).items())),
            }
            for path in sorted(GROUNDING_PATHS)
        },
        "demand_fossil_records": path_counts.get("substitute_behavior", 0),
        "zero_yield_terms": zero_yield,
        "sufficiency": sufficiency,
        "claim_boundary": (
            "Proto-word clusters are E1 discovery signals; substitute behaviors are E2 "
            "demand fossils; dimension white space and literature anchors are E0 context. "
            "None of them alone proves acceptance of a specific solution."
        ),
    }
    output = root / "04-findings" / "lexicon-yield.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    result = dict(payload)
    result["lexicon_yield_file"] = str(output)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if sufficiency["status"] == "insufficient":
        return 1
    return 0


def _aggregate_manifests(manifest_dir: Path) -> dict[str, Any]:
    result: dict[str, Any] = {
        "runs": 0,
        "invalid_manifests": 0,
        "requested_records": 0,
        "reached_records": 0,
        "written_records": 0,
        "connectors": [],
        "platforms": [],
        "stop_reasons": {},
    }
    if not manifest_dir.is_dir():
        return result
    connectors: set[str] = set()
    platforms: set[str] = set()
    stop_reasons: Counter[str] = Counter()
    for path in sorted(manifest_dir.glob("*.json")):
        try:
            manifest = _load_json(path)
        except (OSError, json.JSONDecodeError):
            result["invalid_manifests"] += 1
            continue
        if not isinstance(manifest, dict):
            result["invalid_manifests"] += 1
            continue
        result["runs"] += 1
        for field_name in ("requested_records", "reached_records", "written_records"):
            legacy_name = field_name.removesuffix("_records")
            try:
                result[field_name] += int(manifest.get(field_name, manifest.get(legacy_name, 0)))
            except (TypeError, ValueError):
                continue
        connector_id = str(manifest.get("connector_id", "")).strip()
        platform = str(manifest.get("platform", "")).strip()
        if connector_id and "待填写" not in connector_id:
            connectors.add(connector_id)
        if platform and "待填写" not in platform:
            platforms.add(platform)
        stop_reason = str(manifest.get("stop_reason", "")).strip()
        if stop_reason and "待填写" not in stop_reason:
            stop_reasons[stop_reason] += 1
    result["connectors"] = sorted(connectors)
    result["platforms"] = sorted(platforms)
    result["stop_reasons"] = dict(sorted(stop_reasons.items()))
    return result


def _format_int(value: Any) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return str(value)


def _format_percent(value: Any) -> str:
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return str(value)


def _render_report(
    root: Path,
    study: dict[str, Any],
    signals: dict[str, Any],
    manifests: dict[str, Any],
    audit_payload: dict[str, Any] | None,
    judgments: list[Any],
    feasibility: dict[str, Any] | None,
) -> str:
    plan = study.get("plan", {}) if isinstance(study.get("plan"), dict) else {}
    decision = study.get("decision", {})
    scope = study.get("scope", {})
    gates = study.get("quality_gates", {})
    audit_status = (audit_payload or {}).get("status", "missing")
    failed_checks = [
        f"{check.get('id', '?')}: {check.get('detail', '')}"
        for check in (audit_payload or {}).get("checks", [])
        if isinstance(check, dict) and check.get("status") == "fail"
    ]
    lines: list[str] = []
    lines.append(f"# {study.get('title', '用户需求研究')} — 调研报告")
    lines.append("")
    lines.append(
        f"- 研究编号：`{study.get('study_id', '')}`　方法版本：`{study.get('method_version', '')}`"
    )
    lines.append(f"- 生成时间：{datetime.now(timezone.utc).isoformat(timespec='seconds')}")
    if audit_status == "pass":
        lines.append("- 阶段检查：**通过**（结构与证据链门槛通过，不证明总体比例）")
    else:
        lines.append(f"- 阶段检查：**未通过（{audit_status}）**。未通过项：")
        for check in failed_checks[:10]:
            lines.append(f"  - {check}")
        lines.append("  在通过 `check --stage full` 之前，本报告的结论只能停留在研究状态输出。")
    lines.append("")

    lines.append("## 1. 研究定位")
    lines.append("")
    if plan:
        lines.append(f"- 研究目标：{plan.get('goal', '')}")
        region = plan.get("region", "")
        market = plan.get("market", "")
        lines.append(f"- 研究范围：`{region}`" + (f"（标注市场：`{market}`，作为采样语境而非常住地）" if market else "（作为采样语境而非常住地）"))
        lines.append(f"- 样本容量目标：{_format_int(plan.get('sample_target', 0))}（采集上限，不是独立用户数）")
        quotas = plan.get("platform_quotas", {})
        if isinstance(quotas, dict) and quotas:
            quota_text = "、".join(
                f"{platform} {_format_int(value)}" for platform, value in sorted(quotas.items())
            )
            lines.append(f"- 平台配额：{quota_text}")
    lines.append(f"- 决策问题：{decision.get('question', '')}")
    options = decision.get("options", [])
    if options:
        lines.append(f"- 决策选项：{'；'.join(str(option) for option in options)}")
    deadline = decision.get("deadline", "")
    if deadline:
        lines.append(f"- 决策期限：{deadline}")
    window = scope.get("source_time_window", {})
    if isinstance(window, dict) and window.get("start"):
        lines.append(f"- 来源时间窗：{window.get('start', '')} 至 {window.get('end', '')}")
    hypotheses = study.get("hypotheses", [])
    if hypotheses:
        lines.append("")
        lines.append("研究假设：")
        for hypothesis in hypotheses:
            if isinstance(hypothesis, dict):
                lines.append(
                    f"- **{hypothesis.get('id', '')}** {hypothesis.get('statement', '')}"
                    f"（证伪条件：{hypothesis.get('falsified_if', '')}）"
                )
    lines.append("")

    lines.append("## 2. 产品与商业判断")
    lines.append("")
    reasoning_path = root / "04-findings" / "product-reasoning.json"
    reasoning = None
    if reasoning_path.is_file():
        try:
            loaded_reasoning = _load_json(reasoning_path)
            if isinstance(loaded_reasoning, dict):
                reasoning = loaded_reasoning
        except (OSError, json.JSONDecodeError):
            reasoning = None
    if reasoning is not None:
        lines.extend(sure_engine._product_chain_lines(reasoning))
    else:
        lines.append("尚未建立产品推理链；运行 `askovo chain STUDY`，不要用数据量替代产品推导。")
        lines.append("")

    lines.append("## 3. 数据来源与采集（服务推理缺口）")
    lines.append("")
    lines.append("| 证据角色 | 来源平台 | 路线 | 目标量 | 访问状态 | 已知偏差 | 服务节点 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    source_plan_path = root / "01-sources" / "source-plan.csv"
    if source_plan_path.is_file():
        with source_plan_path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                lines.append(
                    f"| {row.get('corpus_role', '')} | {row.get('source_family', '')} | "
                    f"{row.get('route_or_query', '')} | {row.get('target_records', '')} | "
                    f"{row.get('access_status', '')} | {row.get('known_bias', '')} | {row.get('reasoning_nodes', '')} |"
                )
    if manifests.get("runs"):
        lines.append("")
        lines.append(
            f"采集执行：{manifests['runs']} 次运行，请求 {_format_int(manifests['requested_records'])} 条、"
            f"触达 {_format_int(manifests['reached_records'])} 条、写入 {_format_int(manifests['written_records'])} 条。"
        )
        if manifests.get("connectors"):
            lines.append(f"使用连接器：{', '.join(f'`{c}`' for c in manifests['connectors'])}。")
        if manifests.get("stop_reasons"):
            stop_text = "；".join(
                f"{reason} ×{count}" for reason, count in manifests["stop_reasons"].items()
            )
            lines.append(f"停止原因：{stop_text}。")
    else:
        lines.append("")
        lines.append("尚未记录任何采集 manifest；采集量数据缺失。")
    lines.append("")

    lines.append("## 4. 数据质量与关键信号")
    lines.append("")
    total = signals.get("record_count", 0)
    lines.append(
        f"证据库共 {_format_int(total)} 条记录（唯一 ID {_format_int(signals.get('unique_record_ids', 0))} 个，"
        f"唯一来源引用 {_format_int(signals.get('unique_source_refs', 0))} 个）。"
    )
    time_range = signals.get("time_range", {})
    if time_range.get("earliest"):
        lines.append(
            f"来源时间跨度：{time_range.get('earliest')} 至 {time_range.get('latest')}"
            f"（{time_range.get('span_days')} 天）；最大单月占比 {_format_percent(time_range.get('top_month_share'))}"
            f"（{time_range.get('top_month')}）。"
        )
    lines.append("")
    lines.append("证据等级分布：")
    lines.append("")
    lines.append("| 证据等级 | 记录数 | 占比 |")
    lines.append("| --- | --- | --- |")
    for level, count in signals.get("evidence_levels", {}).items():
        share = (count / total) if total else 0
        lines.append(f"| {level} | {_format_int(count)} | {_format_percent(share)} |")
    lines.append("")
    lines.append("证据角色覆盖：")
    lines.append("")
    lines.append("| 证据角色 | 记录数 | 占比 |")
    lines.append("| --- | --- | --- |")
    for role, count in signals.get("corpus_roles", {}).items():
        share = (count / total) if total else 0
        lines.append(f"| {role} | {_format_int(count)} | {_format_percent(share)} |")
    chain = signals.get("chain_readiness", {})
    lines.append("")
    lines.append(
        f"链条就绪度：问题链（E1/E2）{chain.get('problem_E1_E2', 0)} 条；方案链（E3）"
        f"{chain.get('solution_E3', 0)} 条；商业/行为链（E4+/E5）{chain.get('commercial_E4p_E5', 0)} 条；"
        f"反证（E4−）{chain.get('counter_E4m', 0)} 条。"
    )
    gate_report = signals.get("gates", {})
    if gate_report:
        lines.append("")
        lines.append("质量门槛：")
        lines.append("")
        lines.append("| 门槛 | 要求 | 观察 | 状态 |")
        lines.append("| --- | --- | --- | --- |")
        min_gate = gate_report.get("min_evidence_records", {})
        if min_gate:
            lines.append(
                f"| 最小证据量 | {_format_int(min_gate.get('required', 0))} | "
                f"{_format_int(min_gate.get('observed', 0))} | {min_gate.get('status', '')} |"
            )
        family_gate = gate_report.get("max_source_family_share", {})
        if family_gate:
            lines.append(
                f"| 单一来源家族占比上限 | {_format_percent(family_gate.get('limit', 0))} | "
                f"{_format_percent(family_gate.get('observed', 0))} | {family_gate.get('status', '')} |"
            )
        duplicate_gate = gate_report.get("max_normalized_duplicate_rate", {})
        if duplicate_gate:
            lines.append(
                f"| 重复率上限 | {_format_percent(duplicate_gate.get('limit', 0))} | "
                f"{_format_percent(duplicate_gate.get('observed', 0))} | {duplicate_gate.get('status', '')} |"
            )
        for role, item in gate_report.get("required_corpus_roles", {}).items():
            lines.append(
                f"| 角色覆盖：{role} | 需要 ≥1 | {_format_int(item.get('observed', 0))} | {item.get('status', '')} |"
            )
    lexicon_yield_path = root / "04-findings" / "lexicon-yield.json"
    if lexicon_yield_path.is_file():
        try:
            lexicon_yield = _load_json(lexicon_yield_path)
        except (OSError, json.JSONDecodeError):
            lexicon_yield = None
        if isinstance(lexicon_yield, dict):
            lines.append("")
            lines.append("### 命名前研究信号（词表产出）")
            lines.append("")
            path_yield = lexicon_yield.get("grounding_path_yield", {})
            path_bits = []
            for path, item in path_yield.items():
                if isinstance(item, dict) and (
                    item.get("lexicon_terms") or item.get("evidence_records")
                ):
                    path_bits.append(
                        f"{path}（词 {item.get('lexicon_terms', 0)} 个 / 证据 "
                        f"{_format_int(item.get('evidence_records', 0))} 条）"
                    )
            if path_bits:
                lines.append("词表按路径产出：" + "；".join(path_bits) + "。")
            fossils = lexicon_yield.get("demand_fossil_records", 0)
            lines.append(f"需求化石（替代行为 E2 证据）：{_format_int(fossils)} 条。")
            zero_terms = lexicon_yield.get("zero_yield_terms", [])
            if zero_terms:
                lines.append(f"零产出词（需要重设路线或降级状态）：{', '.join(zero_terms)}。")
            sufficiency = lexicon_yield.get("sufficiency", {})
            if isinstance(sufficiency, dict) and sufficiency.get("status") != "not_evaluated":
                insufficient = sufficiency.get("insufficient_terms", [])
                if insufficient:
                    lines.append(
                        f"存量数据充分性：**不足**（低于每词最低 {sufficiency.get('min_per_term')} 条）："
                        + ", ".join(insufficient)
                        + "。需要按计划路线补采。"
                    )
                else:
                    lines.append(
                        f"存量数据充分性：通过（每词 ≥ {sufficiency.get('min_per_term')} 条）。"
                    )
            lines.append(
                "边界：proto-词簇是 E1 发现信号；替代行为是 E2 需求化石；维度白区与文献锚点是 E0 语境，"
                "单独任何一项都不构成对特定方案的接受证据。"
            )
    lines.append("")

    lines.append("## 5. 需求判断")
    lines.append("")
    if judgments:
        lines.append("| 编号 | 判断 | 状态 | 置信 | 问题/方案/商业/反证链 | 缺口 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for judgment in judgments:
            if not isinstance(judgment, dict):
                continue
            chains = (
                f"{len(judgment.get('problem_evidence_ids', []))}/"
                f"{len(judgment.get('solution_evidence_ids', []))}/"
                f"{len(judgment.get('commercial_evidence_ids', []))}/"
                f"{len(judgment.get('counter_evidence_ids', []))}"
            )
            gaps = len(judgment.get("gaps", []))
            lines.append(
                f"| {judgment.get('id', '')} | {judgment.get('title', '')} | "
                f"{judgment.get('status', '')} | {judgment.get('confidence', '')} | {chains} | {gaps} |"
            )
        next_tests = [
            f"- **{judgment.get('id', '')}**：{judgment.get('next_test', '')}"
            for judgment in judgments
            if isinstance(judgment, dict) and judgment.get("next_test")
        ]
        if next_tests:
            lines.append("")
            lines.append("下一步验证：")
            lines.extend(next_tests)
    else:
        lines.append("尚无需求判断；研究还未进入决策阶段。")
    lines.append("")

    lines.append("## 6. 反证与缺口")
    lines.append("")
    blocked = []
    if feasibility and isinstance(feasibility.get("platforms"), list):
        blocked = [
            item
            for item in feasibility["platforms"]
            if isinstance(item, dict) and item.get("status") not in {"enabled"}
        ]
    if blocked:
        lines.append("不可用路线（已审查、保持禁用）：")
        for item in blocked:
            lines.append(
                f"- {item.get('platform', '')}（{item.get('status', '')}）：{item.get('reason', '')}"
            )
        lines.append("")
    missing_roles = [
        role
        for role, item in gate_report.get("required_corpus_roles", {}).items()
        if item.get("status") != "pass"
    ]
    if missing_roles:
        lines.append(f"证据角色缺口：{', '.join(missing_roles)}。")
    if chain.get("counter_E4m", 0) == 0 and total:
        lines.append("证据库中没有 E4− 反证记录；`validated` 判断目前无法通过反证要求。")
    prohibited = scope.get("prohibited_inferences", [])
    if prohibited:
        lines.append("")
        lines.append("禁止推断：")
        for item in prohibited:
            lines.append(f"- {item}")
    lines.append("")

    lines.append("## 7. 结论边界")
    lines.append("")
    insights_path = root / "04-findings" / "insights.md"
    if insights_path.is_file():
        lines.append("### 关键发现（Agent 洞察）")
        lines.append("")
        lines.append(insights_path.read_text(encoding="utf-8").strip())
        lines.append("")
    else:
        lines.append(
            "尚未生成 `04-findings/insights.md`；本报告只包含确定性信号，"
            "场景与语义层发现由 Agent 按 runbook 补充。"
        )
    lines.append("")
    lines.append(
        "本报告基于便利样本与配置门槛。记录数不是用户数，检索地区不是常住地，"
        "任何比例都不能外推为总体市场规模。CLI 通过只说明结构与证据链检查通过，"
        "不证明需求真实性、代表性或因果。"
    )
    return "\n".join(lines) + "\n"


def command_report(args: argparse.Namespace) -> int:
    root = Path(args.study_dir).resolve()
    study_path = root / "study.json"
    if not study_path.is_file():
        print(f"missing study.json under {root}", file=sys.stderr)
        return 2
    try:
        study = _load_json(study_path)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"cannot parse study.json: {exc}", file=sys.stderr)
        return 2
    if not isinstance(study, dict):
        print("study.json must contain an object", file=sys.stderr)
        return 2

    try:
        # Reports must reflect current artifacts, not stale latest.json/signals.json files.
        signals = _compute_signals(root, study)
        audit_payload: dict[str, Any] | None = audit_study(root, "full").as_dict()
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"cannot audit current study artifacts: {exc}", file=sys.stderr)
        return 2

    judgments: list[Any] = []
    judgments_path = root / "04-findings" / "demand-judgments.json"
    if judgments_path.is_file():
        try:
            loaded = _load_json(judgments_path)
            if isinstance(loaded, list):
                judgments = loaded
        except (OSError, json.JSONDecodeError):
            judgments = []

    feasibility = None
    feasibility_path = root / "01-sources" / "feasibility.json"
    if feasibility_path.is_file():
        try:
            loaded_feasibility = _load_json(feasibility_path)
            if isinstance(loaded_feasibility, dict):
                feasibility = loaded_feasibility
        except (OSError, json.JSONDecodeError):
            feasibility = None

    manifests = _aggregate_manifests(root / "01-sources" / "manifests")
    report_text = _render_report(
        root, study, signals, manifests, audit_payload, judgments, feasibility
    )
    output = Path(args.output) if args.output else root / "06-report" / "research-status.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report_text, encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "written",
                "report": str(output),
                "audit_status": audit_payload.get("status"),
                "judgments": len(judgments),
                "manifest_runs": manifests.get("runs", 0),
                "meaning": (
                    "The report assembles configured artifacts. It does not certify truth, "
                    "representativeness, market size, or causality."
                ),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


# Thin forwarder to the consolidated stage toolbox (scripts/stages/).
# The stage scripts own dataset-pipeline behavior (labeling, dataset building,
# audit workbooks); askovo.py only routes and passes the exit code through.
STAGES_DIR = Path(__file__).resolve().parent / "stages"

STAGE_COMMANDS = (
    "import-feedback-export",
    "label-feedback",
    "build-primary-dataset",
    "build-month-balanced-dataset",
    "extract-candidate-signals",
    "export-metadata-detail",
    "audit-workbook",
)


def command_stage(args: argparse.Namespace) -> int:
    stage = str(args.stage_name).replace("_", "-")
    if stage not in STAGE_COMMANDS:
        print(
            json.dumps(
                {"status": "error", "unknown_stage": stage, "known_stages": list(STAGE_COMMANDS)},
                ensure_ascii=False,
            )
        )
        return 2
    script = STAGES_DIR / f"{stage.replace('-', '_')}.py"
    if not script.exists():
        print(json.dumps({"status": "error", "missing_script": str(script)}), ensure_ascii=False)
        return 2
    return _run_stage_script([sys.executable, str(script)] + list(args.stage_args), None)


def _run_stage_script(argv: list, cwd) -> int:
    """Run a stages/ script, re-emitting its output through print/stderr.

    Capturing matters under MCP: the server redirects Python-level stdout,
    so a child writing straight to fd 1 would corrupt the JSON-RPC stream.
    """
    completed = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
    if completed.stdout:
        print(completed.stdout.rstrip())
    if completed.stderr:
        print(completed.stderr.rstrip(), file=sys.stderr)
    return int(completed.returncode)


def _run_stage_project(
    script_name: str, project_dir: Path, passthrough: list, defaults: dict
) -> int:
    """Forward to a stages/ script with project-relative defaults (thin shell).

    First-class wiring for ``askovo label/build <dir>``: the analysis project
    dir maps to ``data/raw -> data/processed`` paths plus a
    ``config/taxonomy.json`` default; any flag the caller passed explicitly
    wins over the default. Relative paths in extra args resolve against the
    project dir (the child runs with ``cwd=project_dir``).
    """
    if not project_dir.is_dir():
        print(f"analysis project directory not found: {project_dir}", file=sys.stderr)
        return 2
    script = STAGES_DIR / script_name
    if not script.exists():
        print(json.dumps({"status": "error", "missing_script": str(script)}), ensure_ascii=False)
        return 2
    provided = set()
    for token in passthrough:
        if token.startswith("--"):
            provided.add(token.split("=", 1)[0])
    if "--taxonomy" not in provided and not (project_dir / "config" / "taxonomy.json").is_file():
        print(
            f"missing {project_dir / 'config' / 'taxonomy.json'}; adapt "
            "scripts/stages/taxonomy.example.json into config/taxonomy.json for this project first",
            file=sys.stderr,
        )
        return 2
    argv = [sys.executable, str(script)]
    for flag, value in defaults.items():
        if flag not in provided:
            argv += [flag, value]
    argv += list(passthrough)
    return _run_stage_script(argv, str(project_dir))


def command_label(args: argparse.Namespace) -> int:
    project_dir = Path(args.project_dir).resolve()
    defaults = {
        "--taxonomy": str(project_dir / "config" / "taxonomy.json"),
        "--raw-dir": str(project_dir / "data" / "raw"),
        "--out": str(project_dir / "data" / "processed" / "feedback_labeled.jsonl.gz"),
        "--summary": str(project_dir / "data" / "processed" / "label_summary.json"),
    }
    return _run_stage_project("label_feedback.py", project_dir, list(args.stage_args), defaults)


def command_build(args: argparse.Namespace) -> int:
    project_dir = Path(args.project_dir).resolve()
    defaults = {
        "--taxonomy": str(project_dir / "config" / "taxonomy.json"),
        "--raw-dir": str(project_dir / "data" / "raw"),
        "--out": str(project_dir / "data" / "processed" / "feedback_primary.jsonl.gz"),
        "--summary": str(project_dir / "data" / "processed" / "primary_summary.json"),
    }
    return _run_stage_project("build_primary_dataset.py", project_dir, list(args.stage_args), defaults)


def command_prototype(args: argparse.Namespace) -> int:
    try:
        if args.prototype_action == "create":
            spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
            result = prototype_experiment.create(spec, Path(args.out))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.prototype_action == "import":
            rows = prototype_experiment.load_observations(Path(args.file))
            result = prototype_experiment.import_observations(
                Path(args.dir), rows, imported_by=args.by)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.prototype_action == "status":
            print(json.dumps(prototype_experiment.status(Path(args.dir)),
                             ensure_ascii=False, indent=2))
            return 0
        if args.prototype_action == "export":
            document = prototype_experiment.export_experiment(Path(args.dir), ASKOVO_VERSION)
            out = prototype_experiment.write_shared_export(document, Path(args.out))
            print(json.dumps({"status": "exported", "schema": document["schema"],
                              "observations": len(document["observations"]),
                              "outcome": document["outcome"]["status"],
                              "path": str(out)}, ensure_ascii=False, indent=2))
            return 0
        raise ValueError("unknown prototype action")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)[:500]}, ensure_ascii=False))
        return 1


def command_diary(args: argparse.Namespace) -> int:
    try:
        if args.diary_action == "create":
            spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
            result = diary_study.create(spec, Path(args.out))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.diary_action == "import":
            rows = diary_study.load_entries(Path(args.file))
            result = diary_study.import_entries(Path(args.dir), rows, imported_by=args.by)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.diary_action == "status":
            print(json.dumps(diary_study.status(Path(args.dir), now=args.at),
                             ensure_ascii=False, indent=2))
            return 0
        if args.diary_action == "export":
            out = diary_study.write_aggregate(Path(args.dir), Path(args.out))
            print(json.dumps({"status": "exported", "schema": diary_study.EXPORT_SCHEMA,
                              "path": str(out)}, ensure_ascii=False, indent=2))
            return 0
        raise ValueError("unknown diary action")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)[:500]}, ensure_ascii=False))
        return 1


def command_experiment(args: argparse.Namespace) -> int:
    if getattr(args, "experiment_kind", "landing") == "prototype":
        return command_prototype(args)
    if getattr(args, "experiment_kind", "landing") == "diary":
        return command_diary(args)
    try:
        if args.landing_action == "create":
            spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
            result = landing_experiment.create(spec, Path(args.out))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.landing_action == "status":
            print(json.dumps(landing_experiment.status(Path(args.dir)),
                             ensure_ascii=False, indent=2))
            return 0
        if args.landing_action == "export":
            export_spec = json.loads(Path(args.design).read_text(encoding="utf-8"))
            document = landing_experiment.export_experiment(
                Path(args.dir), export_spec, ASKOVO_VERSION)
            out = landing_experiment.write_shared_export(document, Path(args.out))
            print(json.dumps({"status": "exported", "schema": document["schema"],
                              "observations": len(document["observations"]),
                              "outcome": document["outcome"]["status"],
                              "path": str(out)}, ensure_ascii=False, indent=2))
            return 0
        if args.landing_action == "deploy":
            adapter = json.loads(Path(args.adapter).read_text(encoding="utf-8"))
            document = landing_deployment.deploy(
                adapter, Path(args.dir), process_runner=landing_deployment.run_process)
            out = landing_deployment.write_new(document, Path(args.out))
            print(json.dumps({"status": document["status"], "url": document["url"],
                              "external_deployment_executed": document["external_deployment_executed"],
                              "path": str(out)}, ensure_ascii=False, indent=2))
            if document["status"] == "DEPLOYMENT_VERIFIED":
                return 0
            if document["status"] == "DEPLOYMENT_REPORTED" and not document["verification_requested"]:
                return 0
            return 1
        if args.landing_action == "serve":
            server = landing_experiment.create_server(
                Path(args.dir), host=args.host, port=args.port)
            print(json.dumps({"status": "serving", "experiment_id": server.spec["experiment_id"],
                              "url": "http://%s:%d/" % (args.host, server.server_port),
                              "network": "loopback_only"}, ensure_ascii=False), flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0
        raise ValueError("unknown landing action")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)[:500]},
                         ensure_ascii=False))
        return 1


def command_survey(args: argparse.Namespace) -> int:
    try:
        if args.survey_action == "create":
            spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
            result = survey_experiment.create(spec, Path(args.out))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.survey_action == "status":
            print(json.dumps(survey_experiment.status(Path(args.dir)),
                             ensure_ascii=False, indent=2))
            return 0
        if args.survey_action == "export-candidates":
            out = survey_experiment.write_candidates(Path(args.dir), Path(args.out))
            print(json.dumps({"status": "exported", "path": str(out)},
                             ensure_ascii=False, indent=2))
            return 0
        if args.survey_action == "serve":
            server = survey_experiment.create_server(
                Path(args.dir), host=args.host, port=args.port)
            print(json.dumps({"status": "serving", "survey_id": server.spec["survey_id"],
                              "url": "http://%s:%d/" % (args.host, server.server_port),
                              "network": "loopback_only"}, ensure_ascii=False), flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0
        raise ValueError("unknown survey action")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)[:500]}, ensure_ascii=False))
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="askovo",
        description="One entry for software/hardware/consumer/automotive/mobile research: route, plan, collect, analyze, deliver.",
    )
    parser.add_argument("--version", action="version", version=f"Askovo {ASKOVO_VERSION}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    init_parser = subparsers.add_parser("init", help="create a study workspace from the bundled template")
    init_parser.add_argument("study_dir")
    init_parser.add_argument("--study-id", required=True)
    init_parser.add_argument("--title", required=True)
    init_parser.add_argument("--decision", required=True)
    init_parser.add_argument(
        "--platform",
        action="append",
        choices=("reddit", "x", "youtube", "amazon", "jd", "taobao", "kickstarter"),
        default=[],
        help="copy and enable a platform route template; repeat for multiple platforms",
    )
    init_parser.set_defaults(func=command_init)

    plan_parser = subparsers.add_parser(
        "plan",
        help="turn goal, region, sample size, and platform types into a study workspace, "
        "quotas, feasibility report, and collection tasks",
    )
    plan_parser.add_argument("study_dir")
    plan_parser.add_argument("--goal", required=True, help="research target: product, user, or scene")
    plan_parser.add_argument(
        "--region",
        required=True,
        choices=("cn", "overseas", "global"),
        help="sampling region; recorded as context, not verified residence",
    )
    plan_parser.add_argument(
        "--sample-size", required=True, type=int, help="target record volume, e.g. 100000"
    )
    plan_parser.add_argument(
        "--platform-types",
        required=True,
        help="comma-separated: forum,social,video,ecommerce,crowdfunding",
    )
    plan_parser.add_argument(
        "--mode",
        choices=("standard", "unnamed_experience", "unnamed-experience"),
        default="standard",
        help="unnamed-experience runs the grounding phase first: edge-language mining, "
        "substitute-behavior archaeology, psychophysical dimensions, and literature anchors "
        "produce the lexicon and scope before keyword routes are designed",
    )
    plan_parser.add_argument("--market", help="optional market label such as us or de")
    plan_parser.add_argument("--languages", help="comma-separated language codes, e.g. en,zh")
    plan_parser.add_argument(
        "--time-window", help="START:END ISO dates, e.g. 2025-01-01:2026-08-31"
    )
    plan_parser.add_argument("--decision", help="decision question this study must inform")
    plan_parser.add_argument("--study-id", help="defaults to a generated dated id")
    plan_parser.add_argument("--title", help="defaults to the goal text")
    plan_parser.add_argument(
        "--force",
        action="store_true",
        help="existing study: write a plan proposal under 01-sources/plan-proposal/ "
        "without overwriting study.json or source-plan.csv",
    )
    plan_parser.set_defaults(func=command_plan)

    signals_parser = subparsers.add_parser(
        "signals", help="compute deterministic corpus signals from evidence.jsonl"
    )
    signals_parser.add_argument("study_dir")
    signals_parser.set_defaults(func=command_signals)

    lexicon_parser = subparsers.add_parser(
        "lexicon",
        help="compute lexicon term yield and stock-corpus sufficiency for an "
        "unnamed-experience study",
    )
    lexicon_parser.add_argument("study_dir")
    lexicon_parser.add_argument(
        "--min-per-term",
        type=int,
        help="minimum graded records per lexicon term for sufficiency; exit 1 when insufficient",
    )
    lexicon_parser.set_defaults(func=command_lexicon)

    report_parser = subparsers.add_parser(
        "report", help="assemble a Chinese research-status report from study artifacts"
    )
    report_parser.add_argument("study_dir")
    report_parser.add_argument(
        "--output", help="report path; defaults to 06-report/research-status.md"
    )
    report_parser.set_defaults(func=command_report)

    demo_parser = subparsers.add_parser(
        "demo", help="run the bundled synthetic sample in a temporary directory"
    )
    demo_parser.add_argument(
        "--story",
        choices=("default", "fullstack"),
        default="default",
        help="default = mobile pet-check sample; fullstack = developer CLI log-triage sample",
    )
    demo_parser.set_defaults(func=command_demo)

    route_parser = subparsers.add_parser(
        "route", help="detect product domain, stage, intent and risk from a request"
    )
    route_parser.add_argument("need", help="natural-language research request")
    route_parser.add_argument("--domain", choices=tuple(sure_engine.domain_packs().keys()))
    route_parser.add_argument("--stage", choices=sure_engine.STAGES)
    route_parser.add_argument("--intent", choices=sure_engine.INTENTS)
    route_parser.add_argument("--json", action="store_true")
    route_parser.set_defaults(func=sure_engine.cli_route)

    mode_parser = subparsers.add_parser(
        "mode",
        help="detect discover/validate/optimize and show the research entry contract",
    )
    mode_parser.add_argument("need", help="natural-language research request")
    mode_parser.add_argument("--mode", choices=sure_engine.RESEARCH_MODES)
    mode_parser.add_argument("--stage", choices=sure_engine.STAGES)
    mode_parser.add_argument("--json", action="store_true")
    mode_parser.set_defaults(func=sure_engine.cli_mode)

    explore_parser = subparsers.add_parser(
        "explore",
        help="scaffold the five-layer opportunity space for a 0->1 study",
    )
    explore_parser.add_argument("study_dir")
    explore_parser.add_argument("--force", action="store_true")
    explore_parser.add_argument("--json", action="store_true")
    explore_parser.set_defaults(func=sure_engine.cli_explore)

    external_parser = subparsers.add_parser(
        "external-research",
        help="run a host-provided research command and store candidate sources",
    )
    external_parser.add_argument("study_dir")
    external_parser.add_argument("--command", required=True,
                                 help="外部研究命令；输出一个 JSON 对象到 stdout")
    external_parser.add_argument("--question", default="")
    external_parser.add_argument("--timeout", type=int, default=900)
    external_parser.add_argument("--authorize", action="store_true",
                                 help="required: the adapter runs with the current user's privileges")
    external_parser.add_argument("--trusted-local", action="store_true",
                                 help="A-06 escape hatch: run an unregistered --command "
                                      "(still needs --authorize; recorded in the run)")
    external_parser.add_argument("--output", default="",
                                 help="output file inside the study "
                                      "(default 04-findings/external-research/<run_id>.json)")
    external_parser.add_argument("--max-stdout-bytes", type=int, default=None,
                                 help="lower the stdout cap (cannot exceed the 256 KiB default)")
    external_parser.add_argument("--max-stderr-bytes", type=int, default=None,
                                 help="lower the stderr cap (cannot exceed the 64 KiB default)")
    external_parser.add_argument("--json", action="store_true")
    external_parser.set_defaults(func=sure_engine.cli_external_research)

    do_parser = subparsers.add_parser(
        "do", help="route and scaffold a study in one step (the single entry point)"
    )
    do_parser.add_argument("need", help="natural-language research request")
    do_parser.add_argument("--study", help="workspace path; defaults to ./askovo-<domain>-<stage>")
    do_parser.add_argument("--domain", choices=tuple(sure_engine.domain_packs().keys()))
    do_parser.add_argument("--stage", choices=sure_engine.STAGES)
    do_parser.add_argument("--intent", choices=sure_engine.INTENTS)
    do_parser.add_argument("--dry-run", action="store_true", help="route only; write nothing")
    do_parser.add_argument("--ack-risk", action="store_true", help="acknowledge safety/ethics review")
    do_parser.add_argument("--force", action="store_true")
    do_parser.add_argument("--json", action="store_true")
    do_parser.set_defaults(func=sure_engine.cli_do)

    domains_parser = subparsers.add_parser("domains", help="list product research packs")
    domains_parser.add_argument("--json", action="store_true")
    domains_parser.set_defaults(func=sure_engine.cli_domains)

    methods_parser = subparsers.add_parser("methods", help="list methods for a domain and stage")
    methods_parser.add_argument("--domain", required=True, choices=tuple(sure_engine.domain_packs().keys()))
    methods_parser.add_argument("--stage", choices=sure_engine.STAGES)
    methods_parser.add_argument("--json", action="store_true")
    methods_parser.set_defaults(func=sure_engine.cli_methods)

    method_check_parser = subparsers.add_parser(
        "method-check",
        help="accept or reject a host-proposed method selection (structure, reason, inputs, claims)",
    )
    method_check_parser.add_argument("question", nargs="?", default="",
                                     help="research question the methods are meant to answer")
    method_check_parser.add_argument("--method", action="append", default=[], metavar="ID",
                                     help="proposed method id from `askovo catalog`（可重复）")
    method_check_parser.add_argument("--reason", default="",
                                     help="why these methods instead of the question-shape default")
    method_check_parser.add_argument("--have", action="append", default=[], metavar="ITEM",
                                     help="inputs/clearances the caller claims to have（声明；可重复）")
    method_check_parser.add_argument("--material-ref", action="append", default=[], nargs=3,
                                     metavar=("METHOD_ID", "STUDY_DIR", "RECORD_ID"),
                                     help="verify an existing method-bound imported/collected record read-only（可重复）")
    method_check_parser.add_argument("--execution-receipt", action="append", default=[], nargs=2,
                                     metavar=("METHOD_ID", "PATH"),
                                     help="verify a collection manifest or local run directory read-only（可重复）")
    method_check_parser.add_argument("--claim", action="append", default=[],
                                     choices=sure_engine.CLAIM_TYPES,
                                     help="claim the selection is meant to support（可重复）")
    method_check_parser.add_argument("--alternate", action="append", default=[], metavar="ID",
                                     help="other method ids considered（可重复）")
    method_check_parser.add_argument("--domain", choices=tuple(sure_engine.domain_packs().keys()))
    method_check_parser.add_argument("--stage", choices=sure_engine.STAGES)
    method_check_parser.add_argument("--decision-impact", choices=("routine", "high"), default="routine",
                                     help="high 影响决策需独立复核；不改变结构/执行状态")
    method_check_parser.add_argument("--independent-review", default="", metavar="FILE",
                                     help="reviewer receipt bound to independent_review_basis")
    method_check_parser.add_argument("--sufficiency-units", type=int, default=None,
                                     help="已声明的材料充分性门槛（材料单元数）；不声明则保持 UNCHECKED")
    method_check_parser.add_argument("--sufficiency-basis", default="",
                                     help="门槛依据，例如样本设计或饱和判断")
    method_check_parser.add_argument("--json", action="store_true")
    method_check_parser.set_defaults(func=method_acceptance.cli_method_check)

    catalog_parser = subparsers.add_parser("catalog", help="show the method catalog")
    catalog_parser.add_argument("--domain", choices=tuple(sure_engine.domain_packs().keys()))
    catalog_parser.add_argument("--stage", choices=sure_engine.STAGES)
    catalog_parser.add_argument("--json", action="store_true")
    catalog_parser.set_defaults(func=sure_engine.cli_catalog)

    platforms_parser = subparsers.add_parser(
        "platforms", help="rank platforms by data availability, access mode and evidence fit"
    )
    platforms_parser.add_argument("need", help="research question or data request")
    platforms_parser.add_argument("--domain", choices=tuple(sure_engine.domain_packs().keys()))
    platforms_parser.add_argument("--claim-type", action="append", choices=sure_engine.CLAIM_TYPES)
    platforms_parser.add_argument("--bulk", action="store_true", help="prefer platforms with bulk access")
    platforms_parser.add_argument(
        "--field-notes", action="store_true",
        help="show the field-verified restriction/solution notes for the ranked platforms",
    )
    platforms_parser.add_argument(
        "--platform", help="filter to one platform id (catalog platform or a field-note source type)",
    )
    platforms_parser.add_argument(
        "--strategies", action="store_true",
        help="show the cross-platform collection strategies (rotation, lanes, quota, cooldowns)",
    )
    platforms_parser.add_argument(
        "--policies", action="store_true",
        help="show the enforced CDP runtime budgets (cell goto, timeout cooldown, session time-box)",
    )
    platforms_parser.add_argument(
        "--collection-policies", action="store_true",
        help="show collection-side policy cards (access modes, budget, stop signals, dated sources)",
    )
    platforms_parser.add_argument("--json", action="store_true")
    platforms_parser.set_defaults(func=sure_engine.cli_platforms)

    collect_parser = subparsers.add_parser(
        "collect", help="run a platform collector with quota, manifest and dedup"
    )
    collect_parser.add_argument("study_dir")
    collect_parser.add_argument("--platform", required=True)
    collect_parser.add_argument("--query", required=True)
    collect_parser.add_argument("--limit", type=int, default=100)
    collect_parser.add_argument("--account", default="", help="persistent account_id or handle")
    collect_parser.add_argument("--account-policy", help="account-quotas.json path; defaults to the persistent user policy")
    collect_parser.add_argument("--dry-run", action="store_true")
    collect_parser.add_argument("--fixture", help="local JSONL/CSV fixture for offline collection")
    collect_parser.add_argument("--cdp-url", help="Chrome DevTools endpoint, e.g. http://127.0.0.1:9222")
    collect_parser.add_argument("--url", help="authorized visible page URL for CDP")
    collect_parser.add_argument("--ack-terms", action="store_true", help="acknowledge platform terms and authorized session")
    collect_parser.add_argument(
        "--attach-existing", action="store_true",
        help="attach to the exact already-open authorized page instead of opening a new tab",
    )
    collect_parser.set_defaults(func=command_collect)

    capture_parser = subparsers.add_parser(
        "capture", help="capture an authorized visible page via CDP, then review the "
                        "candidate: only `accept --by NAME` registers evidence")
    capture_sub = capture_parser.add_subparsers(dest="capture_action", required=True)
    capture_page_parser = capture_sub.add_parser(
        "page", help="capture an authorized visible page (text + screenshot + optional OCR)")
    capture_page_parser.add_argument("study_dir")
    capture_page_parser.add_argument("--url", required=True, help="authorized visible page URL")
    capture_page_parser.add_argument("--cdp-url", default="", help="Chrome DevTools endpoint (default http://127.0.0.1:9222)")
    capture_page_parser.add_argument("--ack-terms", action="store_true", help="acknowledge platform terms and your authorization to view this page")
    capture_page_parser.add_argument("--ocr", action="store_true", help="run local macOS Vision OCR on the screenshot")
    capture_page_parser.add_argument("--wait", type=float, default=2.0, help="seconds to wait before capture")
    capture_page_parser.add_argument("--attach-existing", action="store_true",
                                     help="attach to an exact already-open visible page; do not navigate or create a tab")
    capture_list_parser = capture_sub.add_parser("list", help="list capture candidates and their review status")
    capture_list_parser.add_argument("study_dir")
    capture_accept_parser = capture_sub.add_parser(
        "accept", help="register one reviewed capture into the evidence store (named human required)")
    capture_accept_parser.add_argument("study_dir")
    capture_accept_parser.add_argument("--capture", required=True, help="capture id from `capture list`")
    capture_accept_parser.add_argument("--by", default="", help="named human reviewer")
    capture_accept_parser.add_argument("--evidence-level", default="",
                                       help="requested cap only: E0/E1/E2, or E3 with --concept-test; "
                                            "the registered level is derived from the source "
                                            "structure and the review (a higher request is downgraded)")
    capture_accept_parser.add_argument("--observation", default="", choices=("", "context", "statement", "practice"),
                                       help="what the reviewer actually observed: context/statement/"
                                            "practice; E2 requires practice")
    capture_accept_parser.add_argument("--concept-test", default="",
                                       help="JSON record enabling E3: stimulus/sample_size/"
                                            "response_metric/result")
    capture_accept_parser.add_argument("--corpus-role", default="open_scene")
    capture_accept_parser.add_argument("--context-key", default="")
    capture_accept_parser.add_argument("--from", dest="from_text", default="page", choices=("page", "ocr"),
                                       help="register the page text or the OCR text")
    capture_reject_parser = capture_sub.add_parser(
        "reject", help="mark a candidate rejected; the evidence store is never touched")
    capture_reject_parser.add_argument("study_dir")
    capture_reject_parser.add_argument("--capture", required=True)
    capture_reject_parser.add_argument("--by", default="", help="named human reviewer")
    capture_reject_parser.add_argument("--reason", default="", help="why this page is not evidence")
    plan_parser = capture_sub.add_parser(
        "plan", help="build, authorize and track a bounded evidence capture plan; "
                     "a plan is never evidence and candidates still need named review")
    plan_sub = plan_parser.add_subparsers(dest="plan_action", required=True)

    plan_build_parser = plan_sub.add_parser(
        "build", help="freeze a draft plan from one chain's next_test")
    plan_build_parser.add_argument("study_dir")
    plan_build_parser.add_argument("--chain", required=True)
    plan_build_parser.add_argument("--out", default="", help="output dir (default 04-findings/capture-plans/<plan_id>)")
    plan_build_parser.add_argument("--version", default="1")
    plan_build_parser.add_argument("--objective", default="")
    plan_build_parser.add_argument("--research-question", default="")
    plan_build_parser.add_argument("--methods", default="", help="comma list: interview,survey,diary,task_observation")
    plan_build_parser.add_argument("--participant-segment", default="")
    plan_build_parser.add_argument("--participant-criteria", default="")
    plan_build_parser.add_argument("--participant-count", type=int, default=None)
    plan_build_parser.add_argument("--consent-boundary", default="")
    plan_build_parser.add_argument("--consent-recording", default="")
    plan_build_parser.add_argument("--consent-withdrawal", default="")
    plan_build_parser.add_argument("--consent-data-handling", default="")
    plan_build_parser.add_argument("--stop", action="append", default=[], help="stop condition (repeatable)")
    plan_build_parser.add_argument("--trigger", action="append", default=[], help="re-authorization trigger (repeatable)")
    plan_build_parser.add_argument("--window-start", default="")
    plan_build_parser.add_argument("--window-end", default="")
    plan_build_parser.add_argument("--at", default="")
    plan_build_parser.set_defaults(func=command_capture_plan)

    plan_submit_parser = plan_sub.add_parser("submit", help="submit a draft plan for named review")
    plan_submit_parser.add_argument("plan")
    plan_submit_parser.add_argument("--actor", required=True)
    plan_submit_parser.add_argument("--note", default="")
    plan_submit_parser.add_argument("--at", default="")
    plan_submit_parser.set_defaults(func=command_capture_plan)

    plan_review_parser = plan_sub.add_parser("review", help="record one named human review decision")
    plan_review_parser.add_argument("plan")
    plan_review_parser.add_argument("--reviewer", required=True)
    plan_review_parser.add_argument("--decision", required=True, choices=capture_plan.REVIEW_DECISIONS)
    plan_review_parser.add_argument("--note", default="")
    plan_review_parser.add_argument("--ref", default="")
    plan_review_parser.add_argument("--at", default="")
    plan_review_parser.set_defaults(func=command_capture_plan)

    plan_authorize_parser = plan_sub.add_parser(
        "authorize", help="authorize a reviewed plan; missing stop conditions or consent block it")
    plan_authorize_parser.add_argument("plan")
    plan_authorize_parser.add_argument("--by", required=True)
    plan_authorize_parser.add_argument("--ref", default="")
    plan_authorize_parser.add_argument("--at", default="")
    plan_authorize_parser.set_defaults(func=command_capture_plan)

    plan_start_parser = plan_sub.add_parser("start", help="mark an authorized plan as collecting")
    plan_start_parser.add_argument("plan")
    plan_start_parser.add_argument("--actor", required=True)
    plan_start_parser.add_argument("--at", default="")
    plan_start_parser.set_defaults(func=command_capture_plan)

    plan_import_parser = plan_sub.add_parser(
        "import", help="import notes as candidates (evidence_level stays null)")
    plan_import_parser.add_argument("plan")
    plan_import_parser.add_argument("--candidates", required=True, help="JSON array or {candidates: [...]}")
    plan_import_parser.add_argument("--at", default="")
    plan_import_parser.set_defaults(func=command_capture_plan)

    plan_withdraw_parser = plan_sub.add_parser("withdraw", help="withdraw authorization; candidates become unusable")
    plan_withdraw_parser.add_argument("plan")
    plan_withdraw_parser.add_argument("--actor", required=True)
    plan_withdraw_parser.add_argument("--reason", required=True)
    plan_withdraw_parser.add_argument("--at", default="")
    plan_withdraw_parser.set_defaults(func=command_capture_plan)

    plan_close_parser = plan_sub.add_parser("close", help="close a plan; no further imports")
    plan_close_parser.add_argument("plan")
    plan_close_parser.add_argument("--actor", required=True)
    plan_close_parser.add_argument("--note", default="")
    plan_close_parser.add_argument("--at", default="")
    plan_close_parser.set_defaults(func=command_capture_plan)

    plan_counter_parser = plan_sub.add_parser(
        "counter", help="append counter evidence; the frozen source snapshot is never rewritten")
    plan_counter_parser.add_argument("plan")
    plan_counter_parser.add_argument("--summary", required=True)
    plan_counter_parser.add_argument("--ref", default="")
    plan_counter_parser.add_argument("--source-ref", default="")
    plan_counter_parser.add_argument("--observed-at", default="")
    plan_counter_parser.add_argument("--note", default="")
    plan_counter_parser.add_argument("--at", default="")
    plan_counter_parser.set_defaults(func=command_capture_plan)

    plan_render_parser = plan_sub.add_parser("render", help="re-render the plan documents")
    plan_render_parser.add_argument("plan")
    plan_render_parser.add_argument("--out", default="")
    plan_render_parser.set_defaults(func=command_capture_plan)

    plan_screen_parser = plan_sub.add_parser(
        "screen", help="export named participant eligibility/consent screening without recruiting")
    plan_screen_parser.add_argument("--plan", required=True)
    plan_screen_parser.add_argument("--file", required=True, help="participant screening review JSON")
    plan_screen_parser.add_argument("--by", required=True)
    plan_screen_parser.add_argument("--at", default="")
    plan_screen_parser.add_argument("--out", required=True, help="new roster JSON; never overwritten")
    plan_screen_parser.set_defaults(func=command_capture_plan)

    plan_invitations_parser = plan_sub.add_parser(
        "invitations", help="create private eligibility tokens and a public hash registry; never sends them")
    plan_invitations_parser.add_argument("--plan", required=True)
    plan_invitations_parser.add_argument("--file", required=True, help="participant screening roster JSON")
    plan_invitations_parser.add_argument("--experiment-id", required=True)
    plan_invitations_parser.add_argument("--out", required=True, help="new private invitation JSON")
    plan_invitations_parser.set_defaults(func=command_capture_plan)

    plan_show_parser = plan_sub.add_parser("show", help="print the stored plan JSON")
    plan_show_parser.add_argument("plan")
    plan_show_parser.set_defaults(func=command_capture_plan)

    plan_experiment_parser = plan_sub.add_parser(
        "export-experiment",
        help="project a capture plan and explicit host design into the shared experiment contract")
    plan_experiment_parser.add_argument("--plan", required=True)
    plan_experiment_parser.add_argument("--design", required=True,
                                        help="JSON hypothesis/design/registration; never inferred")
    plan_experiment_parser.add_argument("--out", required=True,
                                        help="new JSON path; existing files are never overwritten")
    plan_experiment_parser.set_defaults(func=command_capture_plan)

    plan_candidate_review = plan_sub.add_parser(
        "review-candidate",
        help="accept one candidate into canonical evidence or reject it, with named review")
    plan_candidate_review.add_argument("--plan", required=True)
    plan_candidate_review.add_argument("--candidate", required=True)
    plan_candidate_review.add_argument("--decision", required=True, choices=("accept", "reject"))
    plan_candidate_review.add_argument("--by", required=True)
    plan_candidate_review.add_argument("--reason", required=True)
    plan_candidate_review.add_argument("--observation", default="statement",
                                       choices=("context", "statement", "practice"))
    plan_candidate_review.add_argument("--corpus-role", default="open_scene")
    plan_candidate_review.add_argument("--evidence-level", default="",
                                       choices=("", "E0", "E1", "E2"))
    plan_candidate_review.add_argument("--at", default="")
    plan_candidate_review.set_defaults(func=command_capture_plan)

    capture_parser.set_defaults(func=command_capture)

    research_parser = subparsers.add_parser(
        "research",
        help="plan, authorize and execute a bounded research action list; no source is "
             "collected until the operator explicitly authorizes the current plan",
    )
    research_parser.add_argument("action", choices=("plan", "authorize", "run", "status"))
    research_parser.add_argument("study_dir")
    research_parser.add_argument("--actions", help="action-list JSON (plan/run)")
    research_parser.add_argument("--reset", action="store_true", help="replace an existing run state")
    research_parser.add_argument("--authorize", action="store_true",
                                 help="authorize the current action-list hash before running")
    research_parser.add_argument("--by", default="operator",
                                 help="named operator recorded in the authorization (default: operator)")
    research_parser.add_argument("--max-steps", type=int, default=1,
                                 help="execute at most N pending actions (default 1, max 20)")
    research_parser.add_argument("--analyze", action="store_true",
                                 help="run descriptive analysis after successful collection")
    research_parser.set_defaults(func=command_research)

    loop_parser = subparsers.add_parser(
        "loop",
        help="detect research gaps and run bounded, re-audited collection rounds inside an "
             "authorized envelope; candidates wait for human evidence review",
    )
    loop_parser.add_argument("action",
                             choices=("plan", "authorize", "run", "status", "report", "assess", "map", "advise", "strategy"))
    loop_parser.add_argument("study_dir")
    loop_parser.add_argument("--reset", action="store_true", help="replace an existing loop state")
    loop_parser.add_argument("--authorize", action="store_true",
                             help="authorize the recorded envelope before running")
    loop_parser.add_argument("--by", default="operator",
                             help="named operator recorded in the authorization (default: operator)")
    loop_parser.add_argument("--max-rounds", type=int, default=3,
                             help="planning cap on rounds (default 3, max 20)")
    loop_parser.add_argument("--max-actions", type=int, default=3,
                             help="planning cap on actions per round (default 3, max 20)")
    loop_parser.add_argument("--max-records", type=int, default=300,
                             help="planning cap on collected records (default 300, max 5000)")
    loop_parser.add_argument("--gap", default="",
                             help="assess: gap key, e.g. claim:D02:commercial")
    loop_parser.add_argument("--verdict", default="",
                             help="assess: resolved or unresolvable")
    loop_parser.add_argument("--reason", default="",
                             help="assess: why the gap is closed or cannot be closed")
    loop_parser.add_argument("--evidence", action="append", default=[],
                             help="assess: evidence id that closes the gap (repeatable)")
    loop_parser.add_argument("--hypothesis", default="",
                             help="assess: optional study hypothesis id this gap tests")
    loop_parser.add_argument("--file", default="",
                             help="map: JSON file with host-supplied evidence mappings")
    loop_parser.set_defaults(func=command_loop)

    decide_parser = subparsers.add_parser(
        "decide",
        help="one-question decide orchestrator: register, plan and track a decision task over "
             "the authorized research loop (dry run by default; never authorizes or assesses)",
    )
    decide_parser.add_argument(
        "action", choices=("start", "status", "result", "brief", "backlog", "review", "delta",
                           "cancel"),
        help="start = register/plan; status = C-01 projection; result = brief + evidence index "
             "+ validation backlog; brief = partial decision brief; backlog = engineering "
             "backlog projection; review/delta = expert entries; cancel = stop reading")
    decide_parser.add_argument("task_id", nargs="?", default="",
                               help="task id for status/review/brief/delta/cancel")
    decide_parser.add_argument("--workspace", default="",
                               help="decide workspace holding tasks/ and studies/ "
                                    "(default: $ASKOVO_DECIDE_HOME or ./askovo-decide)")
    decide_parser.add_argument("--input", "--scope", dest="input", default="",
                               help="start: askovo.decision-task/1 JSON file (PRD §2.2)")
    decide_parser.add_argument("--question", default="",
                               help="start: inline decision question (alternative to --input)")
    decide_parser.add_argument("--repo", default="",
                               help="start: owner/name repository the question is about")
    decide_parser.add_argument("--decision-type", default="",
                               help="start: prioritize_features or validate_hypothesis")
    decide_parser.add_argument("--mode", default="", choices=("", "discover", "validate", "optimize"),
                               help="start: PRD §2.4 research-mode alias "
                                    "(discover -> prioritize_features, validate -> validate_hypothesis)")
    decide_parser.add_argument("--max-records", type=int, default=decide.DEFAULT_MAX_RECORDS,
                               help="start: hard record cap for the run (default 200)")
    decide_parser.add_argument("--fixture", default="",
                               help="start: authorized offline export used instead of a live read")
    decide_parser.add_argument("--deadline", default="", help="start: decision deadline")
    decide_parser.add_argument("--approved-by", default="",
                               help="start: named owner declaring the authorization "
                                    "(a declaration only; the loop still needs its own authorize)")
    decide_parser.add_argument("--allowed-source", action="append", default=[],
                               help="start: approved source platform (repeatable; default github)")
    decide_parser.add_argument("--study", default="",
                               help="start: bind an existing study instead of scaffolding one")
    decide_parser.add_argument("--task", default="",
                               help="start: resume this task id instead of creating one")
    decide_parser.add_argument("--run", action="store_true",
                               help="start: advance past planning, gated by the loop's own "
                                    "human authorization")
    decide_parser.add_argument("--dry-run", action="store_true",
                               help="start: explicit dry run (the default); plans without reading")
    decide_parser.add_argument("--format", default="auto", choices=("auto", "json", "md"),
                               help="status: business summary in a terminal, JSON otherwise; "
                                    "brief: Markdown only with md (default auto)")
    decide_parser.add_argument("--by", default="", help="cancel/review: named operator")
    decide_parser.add_argument("--since", default="", help="delta: baseline, e.g. latest-accepted")
    decide_parser.set_defaults(func=command_decide)

    delta_parser = subparsers.add_parser(
        "delta",
        help="incremental research delta: append-only evidence snapshots, "
             "added/changed/deleted sources, affected nodes, counter-evidence impact "
             "and needs_re_review (never rewrites an approved decision)",
    )
    delta_parser.add_argument("action", choices=("sync", "show", "status", "approve"),
                              help="sync = compare + append a version; show = one delta; "
                                   "status = versions + freshness; approve = human "
                                   "DecisionSnapshot")
    delta_parser.add_argument("study_dir")
    delta_parser.add_argument("--file", default="",
                              help="sync: local authorized issue export (.jsonl/.json); no network")
    delta_parser.add_argument("--authorized-by", default="",
                              help="sync: named human confirming the export's access and data rights")
    delta_parser.add_argument("--since", default="", help="sync: created_at lower bound (YYYY-MM-DD)")
    delta_parser.add_argument("--label", default="", help="sync: keep only issues carrying this label")
    delta_parser.add_argument("--question", default="", help="sync: the decision question")
    delta_parser.add_argument("--version", default="", help="show: delta version (default latest)")
    delta_parser.add_argument("--format", default="json", choices=("json", "md"),
                              help="output format (default json)")
    delta_parser.add_argument("--by", default="", help="approve: named human recorder")
    delta_parser.add_argument("--approval-ref", default="",
                              help="approve: sign-off reference (a declaration, not a proof)")
    delta_parser.add_argument("--option", default="", help="approve: chosen option id, e.g. option-A")
    delta_parser.add_argument("--decision-id", default="", help="approve: decision id (default DS-<nnn>)")
    delta_parser.set_defaults(func=command_delta)

    proof_parser = subparsers.add_parser(
        "proof", help="export a read-only Prove Anything Proof Bundle from the canonical study")
    proof_sub = proof_parser.add_subparsers(dest="proof_action", required=True)
    proof_export_parser = proof_sub.add_parser("export", help="write a new proof-bundle directory")
    proof_export_parser.add_argument("study_dir")
    proof_export_parser.add_argument("--out", required=True, help="new output directory; never overwritten")
    proof_export_parser.add_argument("--by", required=True, help="named artifact reviewer")
    proof_export_parser.add_argument("--task", default="", help="optional decide task id")
    proof_export_parser.add_argument(
        "--classification", choices=("private", "synthetic", "public-redacted"), default="private")
    proof_export_parser.set_defaults(func=command_proof)

    brief_parser = subparsers.add_parser(
        "brief",
        help="decision brief: the nine-section PRD §2.3 projection of the canonical chain, "
             "with a stale gate that blocks formal delivery",
    )
    brief_parser.add_argument("study_dir")
    brief_parser.add_argument("--format", default="json", choices=("json", "md"),
                              help="output format (default json; both are written to 06-report/)")
    brief_parser.add_argument("--task", default="", help="optional decide task id to bind")
    brief_parser.add_argument("--question", default="", help="override the decision question")
    brief_parser.add_argument("--chain", default="",
                              help="chain id to project when the study has several chains")
    brief_parser.add_argument("--output", default="",
                              help="output directory (default: <study>/06-report)")
    brief_parser.set_defaults(func=command_brief)

    page_parser = subparsers.add_parser(
        "page",
        help="single-judgment evidence page: an L0 read-only projection of one chain node "
             "(supporting/counter evidence, reasoning edges, gaps, falsification, review signals)",
    )
    page_parser.add_argument("study_dir")
    page_parser.add_argument("--chain", default="",
                             help="chain id to project when the study has several chains")
    page_parser.add_argument("--node", default="",
                             help="node id (scene/user/pain/need/feature/product/business); "
                                  "default: scene")
    page_parser.add_argument("--html", default="",
                             help="write a self-contained HTML page here (refuses to overwrite)")
    page_parser.add_argument("--json", action="store_true",
                             help="print the full projection as JSON")
    page_parser.set_defaults(func=command_page)

    issues_parser = subparsers.add_parser(
        "issues",
        help="issue -> user task / demand structuring: snapshot an authorized export, "
             "extract machine candidates, and let a named human accept or reject them",
    )
    issues_parser.add_argument(
        "action",
        choices=("import", "extract", "list", "edit", "accept", "reject", "status",
                 "report", "recover"),
        help="import = snapshot + normalize a local export; extract = machine candidates; "
             "list/edit = review; accept/reject = human decision into the canonical chain; "
             "status/report = projections")
    issues_parser.add_argument("study_dir")
    issues_parser.add_argument("--file", default="",
                               help="import: local GitHub issue export (.jsonl or .json); no network")
    issues_parser.add_argument("--authorized-by", default="",
                               help="import: named human confirming the export's access and data rights")
    issues_parser.add_argument("--since", default="", help="import: created_at lower bound (YYYY-MM-DD)")
    issues_parser.add_argument("--label", default="", help="import: keep only issues carrying this label")
    issues_parser.add_argument("--retention-rule", default="",
                               help="import: retention rule recorded in the manifest")
    issues_parser.add_argument("--question", default="", help="import/extract: the decision question")
    issues_parser.add_argument("--candidate", default="", help="edit/accept/reject: candidate id, e.g. IC-01")
    issues_parser.add_argument("--by", default="", help="edit/accept/reject: named human reviewer")
    issues_parser.add_argument("--set", dest="set_values", action="append", default=[],
                               help="edit/accept: field=value override (repeatable)")
    issues_parser.add_argument("--evidence-level", default="",
                               help="accept: E0-E5; capped by the candidate's claim kind")
    issues_parser.add_argument("--status", default="",
                               help="accept/list: judgment status (accept, default hypothesis) "
                                    "or candidate status filter (list)")
    issues_parser.add_argument("--judgment-id", default="", help="accept: demand judgment id (default D<nn>)")
    issues_parser.add_argument("--context-key", default="", help="accept: shared context key for the judgment")
    issues_parser.add_argument("--reason", default="", help="reject: why the candidate is not adoptable")
    issues_parser.add_argument("--claim-kind", default="", help="list: filter by claim kind")
    issues_parser.add_argument("--limit", type=int, default=50, help="list: page size (default 50)")
    issues_parser.add_argument("--apply", action="store_true",
                               help="recover: replay the journal instead of only reporting it")
    issues_parser.set_defaults(func=command_issues)

    review_parser = subparsers.add_parser(
        "review",
        help="deterministic decision review: audit gate, evidence, decision readiness, "
             "falsifiability, bias and deliverable freshness",
    )
    review_parser.add_argument("study_dir")
    review_parser.add_argument("--json", action="store_true", help="machine-readable review")
    review_parser.set_defaults(func=command_review)

    watch_parser = subparsers.add_parser(
        "watch", help="persist recurring research reviews; use run for external ticks or serve for product ticks")
    watch_sub = watch_parser.add_subparsers(dest="watch_action", required=True)
    watch_create = watch_sub.add_parser("create", help="create a due local-review watch")
    watch_create.add_argument("study_dir")
    watch_create.add_argument("--question", required=True)
    watch_create.add_argument("--interval-hours", required=True, type=float)
    watch_create.add_argument("--by", required=True, help="named research owner")
    watch_create.add_argument("--delta-file", default="", help="authorized local issue export for each due run")
    watch_create.add_argument("--delta-authorized-by", default="", help="named export/data-rights authorizer")
    watch_create.add_argument("--now", default="", help=argparse.SUPPRESS)
    watch_create.set_defaults(func=command_watch)
    watch_status = watch_sub.add_parser("status", help="show watches and whether they are due")
    watch_status.add_argument("study_dir")
    watch_status.add_argument("--due", action="store_true", help="show only due active watches")
    watch_status.add_argument("--now", default="", help=argparse.SUPPRESS)
    watch_status.set_defaults(func=command_watch)
    watch_run = watch_sub.add_parser(
        "run", help="run due local decision reviews; never collects or promotes evidence")
    watch_run.add_argument("study_dir")
    watch_run.add_argument("--watch-id", default="")
    watch_run.add_argument("--now", default="", help=argparse.SUPPRESS)
    watch_run.set_defaults(func=command_watch)
    watch_execute = watch_sub.add_parser(
        "execute", help="run an already-authorized research action plan before due local reviews")
    watch_execute.add_argument("study_dir")
    watch_execute.add_argument("--watch-id", default="")
    watch_execute.add_argument("--max-steps", type=int, default=1)
    watch_execute.add_argument("--now", default="", help=argparse.SUPPRESS)
    watch_execute.set_defaults(func=command_watch)
    watch_serve = watch_sub.add_parser(
        "serve", help="run due watches from Askovo without a host agent")
    watch_serve.add_argument("study_dir")
    watch_serve.add_argument("--watch-id", default="")
    watch_serve.add_argument("--once", action="store_true")
    watch_serve.add_argument("--poll-seconds", type=float, default=300.0)
    watch_serve.add_argument("--max-cycles", type=int, default=0)
    watch_serve.add_argument("--now", default="", help=argparse.SUPPRESS)
    watch_serve.set_defaults(func=command_watch)
    watch_notifications = watch_sub.add_parser(
        "notifications", help="list watch events not confirmed delivered")
    watch_notifications.add_argument("study_dir")
    watch_notifications.set_defaults(func=command_watch)
    for action in ("pause", "resume"):
        watch_state = watch_sub.add_parser(action)
        watch_state.add_argument("study_dir")
        watch_state.add_argument("watch_id")
        watch_state.add_argument("--now", default="", help=argparse.SUPPRESS)
        watch_state.set_defaults(func=command_watch)
    watch_resolution = watch_sub.add_parser(
        "resolution", help="project one watch problem into ovo.problem-resolution/1; read-only")
    watch_resolution.add_argument("study_dir")
    watch_resolution.add_argument("watch_id")
    watch_resolution.set_defaults(func=command_watch)

    analyze_parser = subparsers.add_parser(
        "analyze", help="normalize, dedup and describe collected material"
    )
    analyze_parser.add_argument("study_dir")
    analyze_parser.add_argument("--question", help="optional question to match quotes against")
    analyze_parser.add_argument(
        "--semantic", action="store_true",
        help="add constrained LLM candidate themes/mechanisms/counterexamples "
             "(default off; no config falls back to deterministic analysis)")
    analyze_parser.add_argument(
        "--semantic-provider", choices=("auto", "openai", "offline", "host"), default="auto",
        help="auto uses ASKOVO_LLM_* when configured; offline is a deterministic stub; "
             "host writes a task for the host agent instead of calling a model")
    analyze_parser.add_argument(
        "--allow-external", action="store_true",
        help="authorize sending source text to a non-loopback model endpoint")
    analyze_parser.add_argument(
        "--semantic-max-records", type=int, default=120,
        help="cap on records sent to the semantic layer (default 120)")
    analyze_parser.add_argument(
        "--semantic-batch-size", type=int, default=20,
        help="records per model batch (default 20)")
    analyze_parser.add_argument(
        "--retrieval", choices=("auto", "keyword", "embedding"), default="auto",
        help="candidate-record retrieval before batching; embedding falls back to keyword")
    analyze_parser.set_defaults(func=sure_engine.cli_analyze)

    answer_parser = subparsers.add_parser(
        "answer",
        help="answer the decision question from reviewed evidence: conclusion + "
             "decision + back-links, or unanswerable + gap list (never invented)",
    )
    answer_parser.add_argument("study_dir")
    answer_parser.add_argument("--question", default="",
                               help="override the decision question (default: study.decision.question)")
    answer_parser.set_defaults(func=sure_engine.cli_answer)

    instruments_parser = subparsers.add_parser(
        "instruments", help="generate interview/observation/test instruments for a study"
    )
    instruments_parser.add_argument("study_dir")
    instruments_parser.set_defaults(func=sure_engine.cli_instruments)

    import_parser = subparsers.add_parser(
        "import", help="import interviews, CSV, JSONL or text as evidence"
    )
    import_parser.add_argument("study_dir")
    import_parser.add_argument("file")
    import_parser.add_argument("--source-family", default="imported")
    import_parser.add_argument("--evidence-form", default="self_report")
    import_parser.add_argument("--claim-type", default="need", choices=sure_engine.CLAIM_TYPES)
    import_parser.add_argument("--method-id", default="imported")
    import_parser.add_argument("--evidence-level", default="E1",
                               help="reviewed level for the imported material (capped by --evidence-form)")
    import_parser.add_argument("--corpus-role", default="open_scene")
    import_parser.add_argument("--context-key", default="")
    import_parser.add_argument("--observation-unit", default="",
                               help="观察单元；默认取 --source-family。不同单元不合并成样本总数")
    demand_group = import_parser.add_mutually_exclusive_group()
    demand_group.add_argument("--demand-facing", dest="demand_facing", action="store_true",
                              default=None, help="该单元可作为需求证据（默认按来源族判断）")
    demand_group.add_argument("--no-demand-facing", dest="demand_facing", action="store_false",
                              help="该单元不是需求证据（如 leads、评测会话）")
    import_parser.set_defaults(func=sure_engine.cli_import)

    codebook_parser = subparsers.add_parser("codebook", help="scaffold a claim-type codebook")
    codebook_parser.add_argument("study_dir")
    codebook_parser.set_defaults(func=sure_engine.cli_codebook)

    chain_parser = subparsers.add_parser(
        "chain", help="scaffold and render the scene-user-pain-need-feature-product-business reasoning chain"
    )
    chain_parser.add_argument("study_dir")
    chain_parser.set_defaults(func=sure_engine.cli_chain)
    chain_sub = chain_parser.add_subparsers(dest="chain_action")
    chain_set = chain_sub.add_parser("set", help="set a chain-level field and append a change_log entry")
    chain_set.add_argument("--chain", default="", help="chain id or 1-based index; defaults to the first chain")
    chain_set.add_argument("--field", required=True, help="title/context_key/demand_judgment_id/next_test/counter_evidence_ids/gaps/alternative_explanations/human_review")
    chain_set.add_argument("--value-json", required=True, help="JSON value for --field")
    chain_set.add_argument("--note", default="", help="why this edit is made; recorded in change_log.decision")
    chain_set.set_defaults(func=sure_engine.cli_chain)

    demand_parser = subparsers.add_parser("demand-judgment", help="create a traceable demand judgment without hand-editing JSON")
    demand_parser.add_argument("study_dir")
    demand_sub = demand_parser.add_subparsers(dest="judgment_action", required=True)
    demand_create = demand_sub.add_parser("create", help="create one demand judgment with evidence references")
    demand_create.add_argument("--id", required=True)
    demand_create.add_argument("--title", required=True)
    demand_create.add_argument("--user-role", required=True)
    demand_create.add_argument("--scene", required=True)
    demand_create.add_argument("--task", required=True)
    demand_create.add_argument("--current-substitute", required=True)
    demand_create.add_argument("--friction", required=True)
    demand_create.add_argument("--consequence", required=True)
    demand_create.add_argument("--solution", required=True)
    demand_create.add_argument("--acceptance-conditions", required=True)
    demand_create.add_argument("--problem-evidence", action="append", default=[])
    demand_create.add_argument("--solution-evidence", action="append", default=[])
    demand_create.add_argument("--commercial-evidence", action="append", default=[])
    demand_create.add_argument("--counter-evidence", action="append", default=[])
    demand_create.add_argument("--context-key", default="")
    demand_create.add_argument("--next-test", required=True)
    demand_create.set_defaults(func=sure_engine.cli_demand_judgment)

    evidence_parser = subparsers.add_parser("evidence", help="correct imported evidence metadata through an audited path")
    evidence_parser.add_argument("study_dir")
    evidence_sub = evidence_parser.add_subparsers(dest="evidence_action", required=True)
    evidence_set = evidence_sub.add_parser("set", help="correct evidence_form and level, with E3 concept-test evidence")
    evidence_set.add_argument("record_id")
    evidence_set.add_argument("--field", required=True, help="currently only evidence_form")
    evidence_set.add_argument("--value-json", required=True)
    evidence_set.add_argument("--evidence-level", required=True)
    evidence_set.add_argument("--concept-test", default="", help="JSON record required for E3")
    evidence_set.add_argument("--note", default="")
    evidence_set.set_defaults(func=sure_engine.cli_evidence)
    evidence_retract = evidence_sub.add_parser("retract", help="撤销误导入证据；保留原文，不再参与分析或审计")
    evidence_retract.add_argument("record_id")
    evidence_retract.add_argument("--by", required=True)
    evidence_retract.add_argument("--reason", required=True)
    evidence_retract.set_defaults(func=sure_engine.cli_evidence)
    evidence_restore = evidence_sub.add_parser("restore", help="恢复先前撤销的证据及其原文")
    evidence_restore.add_argument("record_id")
    evidence_restore.add_argument("--by", required=True)
    evidence_restore.set_defaults(func=sure_engine.cli_evidence)

    study_parser = subparsers.add_parser("study", help="update explicit study contract fields without hand-editing study.json")
    study_parser.add_argument("study_dir")
    study_sub = study_parser.add_subparsers(dest="study_action", required=True)
    study_set = study_sub.add_parser("set", help="set a supported dotted study contract field")
    study_set.add_argument("--field", required=True, help="for example decision.owner or scope.allowed_sources")
    study_set.add_argument("--value-json", required=True)
    study_set.add_argument("--note", default="")
    study_set.set_defaults(func=sure_engine.cli_study)

    chain_node_parser = subparsers.add_parser(
        "chain-node",
        help="edit one canonical chain node (writes machine truth + change_log; never audits)",
    )
    chain_node_parser.add_argument("study_dir")
    chain_node_sub = chain_node_parser.add_subparsers(dest="chain_node_action", required=True)
    chain_node_show = chain_node_sub.add_parser(
        "show", help="show one node (or the whole chain) and its bound evidence; read-only"
    )
    chain_node_show.add_argument("--chain", default="", help="chain id or 1-based index; defaults to the first chain")
    chain_node_show.add_argument("--node", default="", help=f"one of: {', '.join(sure_engine.REASONING_NODES)}")
    chain_node_show.set_defaults(func=sure_engine.cli_chain_node)

    chain_node_set = chain_node_sub.add_parser(
        "set", help="set statement/rationale/status on one node and append a change_log entry"
    )
    chain_node_set.add_argument("--chain", default="", help="chain id or 1-based index; defaults to the first chain")
    chain_node_set.add_argument("--node", required=True, help=f"one of: {', '.join(sure_engine.REASONING_NODES)}")
    chain_node_set.add_argument("--statement", default=None)
    chain_node_set.add_argument("--rationale", default=None)
    chain_node_set.add_argument("--status", default=None, help=f"one of: {', '.join(sure_engine.CHAIN_NODE_STATUSES)}")
    chain_node_set.add_argument("--field", default=None, help="typed task field; see supported fields in docs/cli.md")
    chain_node_set.add_argument("--value-json", default=None, help="JSON value for --field; arrays for list-valued fields")
    chain_node_set.add_argument("--note", default="", help="why this edit is made; recorded in change_log.decision")
    chain_node_set.set_defaults(func=sure_engine.cli_chain_node)

    for action_name, action_help in (
        ("bind-evidence", "bind existing evidence ids to one node"),
        ("unbind-evidence", "remove evidence ids from one node"),
    ):
        action_parser = chain_node_sub.add_parser(action_name, help=action_help)
        action_parser.add_argument("--chain", default="", help="chain id or 1-based index; defaults to the first chain")
        action_parser.add_argument("--node", required=True, help=f"one of: {', '.join(sure_engine.REASONING_NODES)}")
        action_parser.add_argument(
            "--evidence", action="append", required=True,
            help="evidence id from 02-data/evidence.jsonl; repeat for multiple ids",
        )
        action_parser.add_argument("--note", default="", help="why this edit is made; recorded in change_log.decision")
        action_parser.set_defaults(func=sure_engine.cli_chain_node)

    context_parser = subparsers.add_parser(
        "context",
        help="export a Growovo-verifiable research context (payload file + sha256 envelope)",
    )
    context_sub = context_parser.add_subparsers(dest="context_action", required=True)
    context_export = context_sub.add_parser(
        "export",
        help="write one immutable context version; hypothesis stays hypothesis downstream",
    )
    context_export.add_argument("study_dir")
    context_export.add_argument("--out", required=True, help="output directory for the payload + envelope files")
    context_export.add_argument(
        "--context-id", default="",
        help="defaults to askovo-<study id>; Growovo keys imported contexts on (context_id, version)",
    )
    context_export.add_argument(
        "--version", default="",
        help="defaults to reasoning-<hash12 of product-reasoning.json>; an existing version is never overwritten",
    )
    context_export.add_argument(
        "--approved-by", required=True,
        help="who approved handing this research context to a downstream product",
    )
    context_export.add_argument(
        "--value-event", action="append", required=True,
        help="what counts as a value event downstream; repeatable; the engine never invents it",
    )
    context_export.add_argument(
        "--non-goal", action="append", default=[],
        help="extra non-goal on top of product/business node non_goals; repeatable",
    )
    context_export.add_argument(
        "--chain", default="", help="chain id or 1-based index; default exports every chain",
    )
    context_export.add_argument("--market", default="", help="optional scope.market")
    context_export.add_argument("--time-window", default="", help="optional scope.time_window")
    context_export.set_defaults(func=sure_engine.cli_context_export)

    observation_parser = subparsers.add_parser(
        "observation",
        help="record product behaviour observations with explicit scope and untested conditions",
    )
    observation_sub = observation_parser.add_subparsers(
        dest="observation_action", required=True)
    observation_record = observation_sub.add_parser(
        "record", help="validate one observation file and store it append-only")
    observation_record.add_argument("file")
    observation_record.add_argument("--store", required=True, help="observation store directory")
    observation_record.add_argument("--replace", action="store_true",
                                    help="overwrite an un-reviewed file with the same id")
    observation_record.add_argument("--json", action="store_true")
    observation_record.set_defaults(func=observation.cmd_record)
    observation_list = observation_sub.add_parser(
        "list", help="list stored observations with their scope")
    observation_list.add_argument("--store", required=True)
    observation_list.add_argument("--json", action="store_true")
    observation_list.set_defaults(func=observation.cmd_list)
    observation_validate = observation_sub.add_parser(
        "validate", help="check one observation file without storing it")
    observation_validate.add_argument("file")
    observation_validate.add_argument("--json", action="store_true")
    observation_validate.set_defaults(func=observation.cmd_validate)
    observation_export = observation_sub.add_parser(
        "export", help="append claim lines to STUDY/01-sources/observations.jsonl (E2 only)")
    observation_export.add_argument("--store", required=True)
    observation_export.add_argument("--study", required=True)
    observation_export.add_argument("--json", action="store_true")
    observation_export.set_defaults(func=observation.cmd_export)

    semantic_parser = subparsers.add_parser(
        "semantic",
        help="review constrained semantic candidates; accepted ones export as E2 observations")
    semantic_sub = semantic_parser.add_subparsers(dest="semantic_action", required=True)
    semantic_list = semantic_sub.add_parser(
        "list", help="list candidates with critic findings and review state")
    semantic_list.add_argument("study_dir")
    semantic_list.add_argument("--json", action="store_true")
    semantic_list.set_defaults(func=semantic_candidates.cmd_list)
    semantic_review = semantic_sub.add_parser(
        "review", help="named accept/reject; a candidate with no critic pass is refused")
    semantic_review.add_argument("study_dir")
    semantic_review.add_argument("--candidate", required=True)
    semantic_review.add_argument("--decision", required=True, choices=("accept", "reject"))
    semantic_review.add_argument("--reviewer", required=True)
    semantic_review.add_argument("--note", default="")
    semantic_review.add_argument("--json", action="store_true")
    semantic_review.set_defaults(func=semantic_candidates.cmd_review)
    semantic_support = semantic_sub.add_parser(
        "support", help="record whether the cited quotes entail, partly support or contradict a candidate")
    semantic_support.add_argument("study_dir")
    semantic_support.add_argument("--candidate", required=True)
    semantic_support.add_argument("--entailment", required=True,
                                  choices=semantic_candidates.ENTAILMENTS)
    semantic_support.add_argument("--context", required=True, choices=("intact", "broken"))
    semantic_support.add_argument("--generalization-risk", required=True,
                                  choices=semantic_candidates.GENERALIZATION_RISKS)
    semantic_support.add_argument("--checker", default="human",
                                  choices=semantic_candidates.SUPPORT_CHECKERS)
    semantic_support.add_argument("--reviewer", required=True)
    semantic_support.add_argument("--note", default="")
    semantic_support.add_argument("--override", action="store_true",
                                  help="allow an unsupported claim with a named reason")
    semantic_support.add_argument("--json", action="store_true")
    semantic_support.set_defaults(func=semantic_candidates.cmd_support)
    semantic_import = semantic_sub.add_parser(
        "import", help="validate and import a host-agent semantic response")
    semantic_import.add_argument("study_dir")
    semantic_import.add_argument("--file", required=True)
    semantic_import.add_argument("--by", required=True)
    semantic_import.add_argument("--json", action="store_true")
    semantic_import.set_defaults(func=semantic_candidates.cmd_import)
    semantic_export = semantic_sub.add_parser(
        "export", help="export accepted candidates as E2 collected-statement observations")
    semantic_export.add_argument("study_dir")
    semantic_export.add_argument("--store", default="",
                                 help="observation store (default: STUDY/01-sources/semantic-observations)")
    semantic_export.add_argument("--by", required=True, help="reviewer name; must match the accept record")
    semantic_export.add_argument("--product", default="")
    semantic_export.add_argument("--region", default="")
    semantic_export.add_argument("--export-now", action="store_true",
                                 help="also run observation export into 01-sources/observations.jsonl")
    semantic_export.add_argument("--against-snapshot", default="",
                                 help="allow a clearly labelled historical export bound to this corpus hash")
    semantic_export.add_argument("--json", action="store_true")
    semantic_export.set_defaults(func=semantic_candidates.cmd_export)
    semantic_validate = semantic_sub.add_parser(
        "validate", help="validate a candidate document against a study's records")
    semantic_validate.add_argument("study_dir")
    semantic_validate.add_argument("file")
    semantic_validate.add_argument("--json", action="store_true")
    semantic_validate.set_defaults(func=semantic_candidates.cmd_validate)

    metric_parser = subparsers.add_parser(
        "metric", help="map the chain's need.measure to the OVO Lab metric contract (Growovo gauge + Verovo criteria)"
    )
    metric_sub = metric_parser.add_subparsers(dest="metric_action", required=True)
    metric_map = metric_sub.add_parser("map", help="write metric-map.json from the canonical chain")
    metric_map.add_argument("study_dir")
    metric_map.add_argument("--chain", default="", help="chain id; defaults to the first chain")
    metric_map.add_argument("--out", default="", help="output path; defaults to STUDY/04-findings/metric-map.json")
    metric_map.set_defaults(func=command_metric)

    economics_parser = subparsers.add_parser(
        "economics",
        help="project the business node's unit economics (arithmetic projection; null means unknown, never zero)",
    )
    economics_parser.add_argument("study_dir")
    economics_parser.set_defaults(func=sure_engine.cli_economics)

    psm_parser = subparsers.add_parser(
        "psm",
        help="van Westendorp price-sensitivity projection from a four-question CSV (stated intent, not paid behavior)",
    )
    psm_parser.add_argument("study_dir")
    psm_parser.add_argument("--input", required=True, help="CSV with too_cheap/cheap/expensive/too_expensive columns")
    psm_parser.add_argument("--currency", default="未注明币种", help="currency label for the report only")
    psm_parser.set_defaults(func=sure_engine.cli_psm)

    decision_parser = subparsers.add_parser(
        "decision",
        help="record, adopt, list and replay decisions; adoption is a separate owner receipt",
    )
    decision_parser.add_argument("action", choices=("record", "adopt", "list", "replay", "memory"))
    decision_parser.add_argument("study_dir")
    decision_parser.add_argument("--include-study", action="append", default=[],
                                 help="memory: additional explicitly selected research workspace")
    decision_parser.add_argument("--chain", "--chain-id", dest="chain", default="", help="existing chain id, required for record")
    decision_parser.add_argument("--record-id", default="", help="replay/adopt one DecisionRecord id")
    decision_parser.add_argument("--version", type=int, help="replay a specific version")
    decision_parser.add_argument("--by", "--decision-maker", dest="by", default="", help="record: decision-maker; adopt: accountable owner")
    decision_parser.add_argument("--scope", default="", help="adopt: exact scope the owner adopted")
    decision_parser.add_argument("--adoption-evidence", action="append", default=[],
                                 help="adopt: observable receipt/source; repeatable, never inferred from a brief")
    decision_parser.add_argument("--decision", default="", help="record: chosen action; defaults to the chain gate")
    decision_parser.add_argument("--hypothesis", default="", help="record: declared study hypothesis id")
    decision_parser.add_argument("--observation", action="append", default=[],
                                 help="record: observed note; repeatable, never an automatic evidence upgrade")
    decision_parser.add_argument("--evidence", action="append", default=[],
                                 help="record: registered evidence id supporting the observation; repeatable")
    decision_parser.add_argument(
        "--contradiction", "--contradictory-evidence", dest="contradiction",
        action="append", default=[],
        help=("record: registered evidence id with an existing contradicts/counter mapping; repeatable. "
              "Triggers safe hold + confidence downgrade after an initial record"),
    )
    decision_parser.add_argument(
        "--recommendation", default="",
        help="record: optional replacement recommendation; without it contradiction uses deterministic safe hold",
    )
    decision_parser.add_argument("--revision", default="", help="record: what changed since the parent version")
    decision_parser.add_argument("--next-action", default="", help="record: defaults to chain.next_test")
    decision_parser.add_argument("--json", action="store_true", help="replay JSON instead of readable Markdown")
    decision_parser.set_defaults(func=command_decision)

    followup_parser = subparsers.add_parser(
        "followup",
        help="append decision follow-ups (choice/delivery/outcome) and read the receipt projection",
    )
    followup_parser.add_argument("action", choices=("add", "import", "receipt", "list"))
    followup_parser.add_argument("study_dir")
    followup_parser.add_argument("--decision", default="", help="existing DecisionRecord id, e.g. DR-PR01-001")
    followup_parser.add_argument("--choice", choices=decision_followup.CHOICE_STATES, default="",
                                 help="add: accepted/rejected/deferred")
    followup_parser.add_argument("--owner", default="", help="add: person accountable for following up")
    followup_parser.add_argument("--source", default="", help="add: receipt or note this follow-up comes from")
    followup_parser.add_argument("--delivery-state", choices=decision_followup.DELIVERY_STATES, default="unknown",
                                 help="add: delivery is a separate axis; shipped needs a reference")
    followup_parser.add_argument("--delivery-ref", action="append", default=[],
                                 help="add: local receipt/path; repeatable. External URLs stay unverified")
    followup_parser.add_argument("--outcome-state", choices=decision_followup.OUTCOME_STATES, default="unknown",
                                 help="add: observed requires at least one complete event")
    followup_parser.add_argument("--event", action="append", default=[],
                                 help="add: observed outcome event as JSON; repeatable")
    followup_parser.add_argument("--window-start", default="", help="add: observation window start (ISO time)")
    followup_parser.add_argument("--window-end", default="", help="add: observation window end (ISO time)")
    followup_parser.add_argument("--attribution", default="",
                                 help="add: attribution basis; never turns observation into causality")
    followup_parser.add_argument("--causality", choices=decision_followup.CAUSALITY_STATES, default="not_claimed")
    followup_parser.add_argument("--reviewer", default="")
    followup_parser.add_argument("--reviewed-at", default="")
    followup_parser.add_argument("--note", default="", help="add: reason; required for rejected/deferred")
    followup_parser.add_argument("--notification-authorized", action="store_true",
                                 help="add: record a local authorization only; this CLI has no outbound channel")
    followup_parser.add_argument("--notification-ref", default="",
                                 help="add: authorization reference; required when authorized")
    followup_parser.add_argument("--events", default="",
                                 help='import: JSON file with a list or {"events": [...]}')
    followup_parser.add_argument("--markdown", action="store_true", help="receipt: readable Markdown (default)")
    followup_parser.add_argument("--json", action="store_true", help="receipt: receipt JSON")
    followup_parser.add_argument("--html", action="store_true", help="receipt: self-contained HTML")
    followup_parser.add_argument("--write", action="store_true",
                                 help="receipt: write receipt.json/md/html under 06-report")
    followup_parser.add_argument("--out-dir", default="", help="receipt: override the receipt output directory")
    followup_parser.add_argument("--at", default="", help="deterministic timestamp for tests/replays")
    followup_parser.set_defaults(func=command_followup)

    deliver_parser = subparsers.add_parser(
        "deliver", help="assemble the business plan, decision package, MRD, PRD, BRD, memo and tracker deliverables"
    )
    deliver_parser.add_argument("study_dir")
    deliver_parser.add_argument("--kind", choices=("memo", "report", "mrd", "prd", "brd", "ops", "decision", "tracker", "signoff", "plan", "needs", "analysis", "role", "lifecycle", "web"), default="memo")
    deliver_parser.add_argument("--role", help="kind=role: role id/name whose deliverable is projected from the canonical chain")
    deliver_parser.add_argument("--deliverable", help="kind=role: deliverable id/name; defaults to the role's first")
    deliver_parser.add_argument("--industry", help="kind=role: override the study industry context")
    deliver_parser.add_argument("--chain", help="kind=role: canonical chain id when no bound workplan exists or to select its target")
    deliver_parser.add_argument("--baseline", help="kind=needs: previous study directory or product-reasoning.json for semantic comparison")
    deliver_parser.add_argument("--strict", action="store_true",
                                help="audit_failed 时不返回 0（草稿仍写出，便于自动化拦截）")
    deliver_parser.set_defaults(func=command_deliver)

    boundary_parser = subparsers.add_parser(
        "boundary",
        help="F2 boundary audit: Added/Missing/Inflated between a requirements doc and an AI-produced doc (lexical candidates, human review)",
    )
    boundary_parser.add_argument("study_dir")
    boundary_parser.add_argument("--requirements", required=True, help="path to the original requirements/intent doc")
    boundary_parser.add_argument("--output", required=True, help="path to the AI-produced doc (PRD/spec)")
    boundary_parser.add_argument("--match-threshold", type=float, default=0.30)
    boundary_parser.add_argument("--inflate-ratio", type=float, default=3.0)
    boundary_parser.set_defaults(func=sure_engine.cli_boundary)

    cost_parser = subparsers.add_parser(
        "cost",
        help="F4 verification cost log: manual minutes per task with optional no-tool baseline",
    )
    cost_parser.add_argument("study_dir")
    cost_parser.add_argument("action", choices=("log", "report"))
    cost_parser.add_argument("--task", help="log: task name")
    cost_parser.add_argument("--minutes", type=int, help="log: positive integer minutes")
    cost_parser.add_argument("--baseline-minutes", type=int, help="log: no-tool baseline for the same task")
    cost_parser.add_argument("--note", default="")
    cost_parser.set_defaults(func=sure_engine.cli_cost)

    queue_parser = subparsers.add_parser(
        "queue", help="durable collection queue: init/add/run/status/retry"
    )
    queue_sub = queue_parser.add_subparsers(dest="queue_command", required=True)
    queue_init = queue_sub.add_parser("init", help="create the SQLite queue")
    queue_init.add_argument("study_dir")
    queue_init.set_defaults(func=sure_engine.cli_queue_init)
    queue_add = queue_sub.add_parser("add", help="enqueue a collection job")
    queue_add.add_argument("study_dir")
    queue_add.add_argument("--platform", required=True)
    queue_add.add_argument("--query", required=True)
    queue_add.add_argument("--limit", type=int, default=100)
    queue_add.add_argument("--fixture")
    queue_add.add_argument("--cdp-url")
    queue_add.add_argument("--url", help="CDP target page URL")
    queue_add.add_argument("--ack-terms", action="store_true")
    queue_add.add_argument("--max-attempts", type=int, default=3)
    queue_add.set_defaults(func=sure_engine.cli_queue_add)
    queue_run = queue_sub.add_parser("run", help="run workers until the queue drains")
    queue_run.add_argument("study_dir")
    queue_run.add_argument("--workers", type=int, default=2)
    queue_run.add_argument("--min-interval", type=float, default=None, help="override per-platform seconds")
    queue_run.add_argument("--lease-seconds", type=float, default=300)
    queue_run.add_argument("--account", default="", help="persistent account_id or handle for this run")
    queue_run.add_argument("--account-policy", help="account-quotas.json path; defaults to the persistent user policy")
    queue_run.set_defaults(func=command_queue_run)
    queue_status = queue_sub.add_parser("status", help="show queue counts and recent errors")
    queue_status.add_argument("study_dir")
    queue_status.set_defaults(func=sure_engine.cli_queue_status)
    queue_retry = queue_sub.add_parser("retry", help="move failed jobs back to pending")
    queue_retry.add_argument("study_dir")
    queue_retry.set_defaults(func=sure_engine.cli_queue_retry)

    roles_parser = subparsers.add_parser(
        "roles",
        help="80 role families: responsibilities, KPI definitions, SOPs, handoffs, 11 industry contexts and deliverable templates",
    )
    roles_sub = roles_parser.add_subparsers(dest="action", required=True)
    roles_list = roles_sub.add_parser("list", help="list/search roles and show lifecycle/industry metadata")
    roles_list.add_argument("--lifecycle", choices=[f"L{number:02d}" for number in range(1, 11)])
    roles_list.add_argument("--industry")
    roles_list.add_argument("--query", help="search role names, aliases, responsibilities and deliverables")
    roles_list.add_argument("--json", action="store_true")
    roles_list.set_defaults(func=role_catalog.command_roles)
    roles_show = roles_sub.add_parser("show", help="show one role card with full SOP/KPI/deliverable definitions")
    roles_show.add_argument("role", help="R09, 09, a role name or a common alias")
    roles_show.add_argument("--industry", help="apply one of the 11 industry context overlays")
    roles_show.add_argument("--json", action="store_true")
    roles_show.set_defaults(func=role_catalog.command_roles)
    roles_recommend = roles_sub.add_parser("recommend", help="assemble a role team from goal, industry and study stage")
    roles_recommend.add_argument("goal", help="product/business goal or task")
    roles_recommend.add_argument("--industry", help="11-industry context; inferred from the goal when omitted")
    roles_recommend.add_argument("--stage", choices=sure_engine.STAGES)
    roles_recommend.add_argument("--base-domain", choices=tuple(sure_engine.domain_packs().keys()), help="constrain industry inference to the routed SURE base domain")
    roles_recommend.add_argument("--lifecycle", choices=[f"L{number:02d}" for number in range(1, 11)])
    roles_recommend.add_argument("--task", choices=role_catalog.TASK_TYPES, help="task type; inferred from the goal/stage when omitted")
    roles_recommend.add_argument("--scale", choices=tuple(role_catalog.SCALE_CAPS), help="team size mode: lean/standard/cross_functional")
    roles_recommend.add_argument("--json", action="store_true")
    roles_recommend.set_defaults(func=role_catalog.command_roles)
    roles_scaffold = roles_sub.add_parser("scaffold", help="write a task-sized SOP/KPI/RACI/template workbench")
    roles_scaffold.add_argument("study_dir")
    roles_scaffold.add_argument("--role", action="append", default=[], help="role id/name; repeat to override automatic recommendation")
    roles_scaffold.add_argument("--industry", help="override the study industry context")
    roles_scaffold.add_argument("--chain", help="canonical chain id; required when the study has multiple chains")
    roles_scaffold.add_argument("--task", choices=role_catalog.TASK_TYPES, help="task type; inferred from the decision question when omitted")
    roles_scaffold.add_argument("--scale", choices=tuple(role_catalog.SCALE_CAPS), help="team size mode for automatic selection")
    roles_scaffold.add_argument("--all-templates", action="store_true", help="generate every selected role's templates instead of only this task's outputs")
    roles_scaffold.add_argument("--overwrite", action="store_true", help="existing workbench: preview added/modified/deleted files; writes nothing without --confirm")
    roles_scaffold.add_argument("--confirm", action="store_true", help="with --overwrite: back up the existing workbench, then replace it atomically")
    roles_scaffold.add_argument("--force", action="store_true", help="deprecated: never overwrites an existing workbench; use --overwrite --confirm")
    roles_scaffold.add_argument("--json", action="store_true")
    roles_scaffold.set_defaults(func=role_catalog.command_roles)
    roles_workplan_set = roles_sub.add_parser("workplan-set", help="update role owner, timebox and SOP status without editing workplan.json")
    roles_workplan_set.add_argument("study_dir")
    roles_workplan_set.add_argument("--role", required=True, help="assigned role id, e.g. R09")
    roles_workplan_set.add_argument("--owner", default="", help="named owner for this role")
    roles_workplan_set.add_argument("--timebox", default="", help="human-readable timebox label, e.g. next week")
    roles_workplan_set.add_argument("--start", default="", help="timebox start date")
    roles_workplan_set.add_argument("--end", default="", help="timebox end date")
    roles_workplan_set.add_argument("--step", default="", help="SOP step id, e.g. R09-S01")
    roles_workplan_set.add_argument("--status", default="", choices=["not_started", "in_progress", "blocked", "review_pending", "done"])
    roles_workplan_set.set_defaults(func=role_catalog.command_roles)

    roles_template = roles_sub.add_parser("template", help="render one role deliverable template without creating findings")
    roles_template.add_argument("role")
    roles_template.add_argument("--deliverable", help="deliverable id or name; defaults to the first")
    roles_template.add_argument("--industry")
    roles_template.add_argument("--output", help="write Markdown to this path instead of stdout")
    roles_template.add_argument("--force", action="store_true")
    roles_template.add_argument("--json", action="store_true")
    roles_template.set_defaults(func=role_catalog.command_roles)

    doctor_parser = subparsers.add_parser("doctor", help="check catalog, packs, method refs and version")
    doctor_parser.set_defaults(func=sure_engine.cli_doctor)

    audit_parser = subparsers.add_parser(
        "audit",
        help="audit a study and explain what the evidence can support (gates + signals + claim verdicts)",
    )
    audit_parser.add_argument("study_dir")
    audit_parser.add_argument(
        "--claim", help="limit the report to claims whose id/title/status matches this text"
    )
    audit_parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    audit_parser.set_defaults(func=command_audit)

    check_parser = subparsers.add_parser("check", help="audit one research stage")
    check_parser.add_argument("study_dir")
    check_parser.add_argument("--stage", choices=STAGES, default="full")
    check_parser.add_argument("--write-report", action="store_true")
    check_parser.add_argument("--format", choices=("auto", "json", "text"), default="auto",
                              help="auto=终端用 text、管道用 json（默认 auto）")
    check_parser.set_defaults(func=command_check)

    experiment_parser = subparsers.add_parser(
        "experiment", help="execute registered demand-validation experiments")
    experiment_sub = experiment_parser.add_subparsers(dest="experiment_kind", required=True)
    landing_parser = experiment_sub.add_parser(
        "landing", help="loopback-only randomized landing-page experiment")
    landing_sub = landing_parser.add_subparsers(dest="landing_action", required=True)
    landing_create = landing_sub.add_parser("create")
    landing_create.add_argument("--spec", required=True)
    landing_create.add_argument("--out", required=True)
    landing_create.set_defaults(func=command_experiment)
    landing_status = landing_sub.add_parser("status")
    landing_status.add_argument("--dir", required=True)
    landing_status.set_defaults(func=command_experiment)
    landing_export = landing_sub.add_parser("export")
    landing_export.add_argument("--dir", required=True)
    landing_export.add_argument("--design", required=True)
    landing_export.add_argument("--out", required=True)
    landing_export.set_defaults(func=command_experiment)
    landing_deploy = landing_sub.add_parser(
        "deploy", help="run a named-authorized external deployment adapter bound to the experiment source hash")
    landing_deploy.add_argument("--dir", required=True)
    landing_deploy.add_argument("--adapter", required=True)
    landing_deploy.add_argument("--out", required=True, help="new deployment receipt JSON")
    landing_deploy.set_defaults(func=command_experiment)
    landing_serve = landing_sub.add_parser("serve")
    landing_serve.add_argument("--dir", required=True)
    landing_serve.add_argument("--host", default="127.0.0.1")
    landing_serve.add_argument("--port", type=int, default=8000)
    landing_serve.set_defaults(func=command_experiment)

    prototype_parser = experiment_sub.add_parser(
        "prototype", help="local pre-registered prototype task observation and shared export")
    prototype_sub = prototype_parser.add_subparsers(dest="prototype_action", required=True)
    prototype_create = prototype_sub.add_parser("create")
    prototype_create.add_argument("--spec", required=True)
    prototype_create.add_argument("--out", required=True)
    prototype_create.set_defaults(func=command_experiment)
    prototype_import = prototype_sub.add_parser("import")
    prototype_import.add_argument("--dir", required=True)
    prototype_import.add_argument("--file", required=True, help="local observation JSON array or JSONL")
    prototype_import.add_argument("--by", required=True, help="named observation importer")
    prototype_import.set_defaults(func=command_experiment)
    prototype_status = prototype_sub.add_parser("status")
    prototype_status.add_argument("--dir", required=True)
    prototype_status.set_defaults(func=command_experiment)
    prototype_export = prototype_sub.add_parser("export")
    prototype_export.add_argument("--dir", required=True)
    prototype_export.add_argument("--out", required=True)
    prototype_export.set_defaults(func=command_experiment)

    survey_parser = experiment_sub.add_parser(
        "survey", help="loopback-only primary-research questionnaire")
    survey_sub = survey_parser.add_subparsers(dest="survey_action", required=True)
    survey_create = survey_sub.add_parser("create")
    survey_create.add_argument("--spec", required=True)
    survey_create.add_argument("--out", required=True)
    survey_create.set_defaults(func=command_survey)
    survey_status = survey_sub.add_parser("status")
    survey_status.add_argument("--dir", required=True)
    survey_status.set_defaults(func=command_survey)
    survey_export = survey_sub.add_parser("export-candidates")
    survey_export.add_argument("--dir", required=True)
    survey_export.add_argument("--out", required=True)
    survey_export.set_defaults(func=command_survey)
    survey_serve = survey_sub.add_parser("serve")
    survey_serve.add_argument("--dir", required=True)
    survey_serve.add_argument("--host", default="127.0.0.1")
    survey_serve.add_argument("--port", type=int, default=8000)
    survey_serve.set_defaults(func=command_survey)

    diary_parser = experiment_sub.add_parser(
        "diary", help="local pre-registered longitudinal diary entries and anonymous aggregates")
    diary_sub = diary_parser.add_subparsers(dest="diary_action", required=True)
    diary_create = diary_sub.add_parser("create")
    diary_create.add_argument("--spec", required=True)
    diary_create.add_argument("--out", required=True)
    diary_create.set_defaults(func=command_experiment)
    diary_import = diary_sub.add_parser("import")
    diary_import.add_argument("--dir", required=True)
    diary_import.add_argument("--file", required=True, help="local diary entry JSON array or JSONL")
    diary_import.add_argument("--by", required=True, help="named diary importer")
    diary_import.set_defaults(func=command_experiment)
    diary_status = diary_sub.add_parser("status")
    diary_status.add_argument("--dir", required=True)
    diary_status.add_argument("--at", default="", help="deterministic current timestamp for due cells")
    diary_status.set_defaults(func=command_experiment)
    diary_export = diary_sub.add_parser("export")
    diary_export.add_argument("--dir", required=True)
    diary_export.add_argument("--out", required=True)
    diary_export.set_defaults(func=command_experiment)

    connector_parser = subparsers.add_parser(
        "connectors", help="list reviewed open-source connector decisions"
    )
    connector_parser.add_argument(
        "--platform",
        choices=_connector_platform_choices(),
    )
    connector_parser.add_argument(
        "--include-blocked",
        action="store_true",
        help="include rejected repositories and their reasons",
    )
    connector_parser.set_defaults(func=command_connectors)

    stage_parser = subparsers.add_parser(
        "stage",
        help="forward to a consolidated dataset-pipeline stage script (scripts/stages/); "
        "everything after the stage name is passed through verbatim",
    )
    stage_parser.add_argument(
        "stage_name",
        choices=STAGE_COMMANDS,
        help="label-feedback, build-primary-dataset, audit-workbook, ... (see scripts/stages/README.md)",
    )
    stage_parser.add_argument("stage_args", nargs=argparse.REMAINDER)
    stage_parser.set_defaults(func=command_stage)

    label_parser = subparsers.add_parser(
        "label",
        help="rule-label the raw records of an analysis project (label_feedback stage); "
        "labels are candidate discovery, never gold evidence",
    )
    label_parser.add_argument("project_dir", help="analysis project dir with config/taxonomy.json and data/raw")
    label_parser.add_argument("stage_args", nargs=argparse.REMAINDER)
    label_parser.set_defaults(func=command_label)

    build_parser = subparsers.add_parser(
        "build",
        help="build the primary analysis dataset of an analysis project (build-primary-dataset stage)",
    )
    build_parser.add_argument("project_dir", help="analysis project dir with config/taxonomy.json and data/raw")
    build_parser.add_argument("stage_args", nargs=argparse.REMAINDER)
    build_parser.set_defaults(func=command_build)
    return parser


DECIDE_ACTIONS = ("start", "status", "result", "brief", "backlog", "review", "delta", "cancel")

CLI_COMMANDS = {
    "init", "plan", "signals", "lexicon", "report", "demo", "route", "mode", "explore",
    "external-research", "do", "domains",
    "methods", "method-check", "catalog", "platforms", "capture", "collect", "research", "loop", "analyze", "answer", "instruments", "import", "queue",
    "codebook", "chain", "chain-node", "demand-judgment", "evidence", "study", "context", "observation", "semantic", "metric", "economics", "psm", "decision", "followup", "decide", "issues", "proof", "brief", "delta", "page", "deliver", "boundary", "cost", "roles", "doctor", "audit", "review", "check", "connectors", "experiment",
    "stage", "label", "build", "watch",
}


FIRST_INTERACTION_BANNER = """Askovo 交付合同（首次交互摘要；机器可读全文见 docs/delivery-contract.json）

支持的用户意图：
- 回答一个研究问题并给出结论与决策 —— capture page / import → 具名审核 accept → analyze → answer
- 单问题决策任务 —— askovo decide start --question …
- 结构化公开 issue 语料 —— askovo issues import --authorized-by NAME
- 采集授权可见页候选 —— askovo capture page --url … --ack-terms（design gate + scope 与 collect 同一套规则）

可交付终态：DELIVERED（动作完成且证据已核验）· DELIVERED_WITH_GAP（完成但差距与下一步明确，
如不可回答+缺口清单）· BLOCKED_USER_INPUT（需登录/授权/补证据/确认/采购）· UNSUPPORTED（超出
产品定义，开始前说明并路由）· FAILED_UNRESOLVED（已尝试未确认，保留现场，禁止盲目重试）。

明确排除：替用户发布/投放/销售/收款；物理/人体/道路测试；无证据的市场规模与付费结论；
绕过登录墙或验证码；候选自动成为证据。付费数据源等采购需求走 requires_procurement 分支
（BLOCKED_USER_INPUT，给出替代路径，不代购、不执行交易）。

证据规则：capture/OCR/粘贴候选必须经具名人工审核登记进证据库，等级按证据形式封顶
（可见页 ≤E2）；结论随证据改变、反证不被淹没、关键判断回链采集来源；无证据 = 不可回答+缺口清单。

用法：askovo --help 查看全部命令；askovo do "你的研究问题" 开始一条研究。"""


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if not raw:
        # First interaction: the delivery contract leads, before any capability
        # list or plan can read like an execution promise (review §2.3).
        print(FIRST_INTERACTION_BANNER)
        return 2
    if raw and raw[0] == "case":
        acceptance_home = find_acceptance_home()
        if acceptance_home is None or not acceptance_home.is_dir():
            print("OVO 案例运行时未找到，请设置 OVO_ACCEPTANCE_HOME", file=sys.stderr)
            return 2
        sys.path.insert(0, str(acceptance_home))
        from ovo_acceptance.casebook import main as case_main
        return int(case_main(raw[1:]))
    if (raw and raw[0] == "decide" and len(raw) > 1 and not raw[1].startswith("-")
            and raw[1] not in DECIDE_ACTIONS):
        # PRD §2.4: `askovo decide "question" --repo owner/repo` is the start form.
        raw = ["decide", "start", "--question", raw[1], *raw[2:]]
    if raw and not raw[0].startswith("-") and raw[0] not in CLI_COMMANDS:
        # Bare natural-language request in any language: route it through `do`.
        raw = ["do", *raw]
    args = build_parser().parse_args(raw)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
