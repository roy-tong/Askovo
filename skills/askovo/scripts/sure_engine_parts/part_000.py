# Source fragment 1 of sure_engine.py; executed by the facade.
from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import importlib.util
import os
import socket
import struct
import json
import math
import re
import shlex
import subprocess
import shutil
import sqlite3
import sys
import threading
import time
import uuid
from contextlib import contextmanager
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Callable, Iterable, Optional
_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.append(str(_SCRIPT_DIR))
import study_context
import external_bridge
import delivery_projection
import needs_delivery
import role_catalog
import web_surface
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None
HERE = Path(__file__).resolve().parent
SKILL_ROOT = HERE.parent
REPO_ROOT = SKILL_ROOT.parent.parent
ASSETS = SKILL_ROOT / "assets"
CATALOG_PATH = ASSETS / "method-catalog.json"
PACKS_DIR = ASSETS / "domain-packs"
CHINESE_LEXICON_PATH = ASSETS / "chinese-lexicon.txt"
_cdp_strategy_module: Any = None
def _cdp_strategy() -> Any:
    """Load the connectors' CDP strategy module (policy, triage, session guard).

    Loaded by path so the engine does not depend on the connectors directory
    being importable; the module itself resolves its registry and `common.py`
    fallbacks. Cached after the first call.
    """
    global _cdp_strategy_module
    if _cdp_strategy_module is None:
        path = HERE / "connectors" / "cdp_strategy.py"
        spec = importlib.util.spec_from_file_location("askovo_cdp_strategy", path)
        if spec is None or spec.loader is None:  # pragma: no cover
            raise RuntimeError(f"cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules.setdefault("askovo_cdp_strategy", module)
        spec.loader.exec_module(module)
        _cdp_strategy_module = module
    return _cdp_strategy_module
STAGES = (
    "discovery",
    "concept",
    "prototype",
    "validation",
    "pricing",
    "prelaunch",
    "postlaunch",
    "audit",
)
INTENTS = ("route", "plan", "instruments", "import", "sources", "collect", "analyze", "audit", "deliver")
CLAIM_TYPES = ("need", "acceptance", "usability", "performance", "commercial", "safety")
DELIVERY_AUDIENCES = (
    "product_manager",
    "user_researcher",
    "user_operations",
    "market_researcher",
    "market_analyst",
    "requirements_analyst",
    "business_analyst",
    "fullstack_developer",
)
LEGACY_REASONING_NODES = ("scene", "user", "pain", "need", "feature", "product")
REASONING_NODES = (*LEGACY_REASONING_NODES, "business")
REASONING_NODE_LABELS = {
    "scene": "场景",
    "user": "用户",
    "pain": "痛点",
    "need": "需求",
    "feature": "特性",
    "product": "产品",
    "business": "商业",
}
CHAIN_NODE_STATUSES = ("hypothesis", "needs-validation", "validated", "rejected", "deprioritized")
REASONING_STAGE_FOCUS = {
    "discovery": ("scene", "user", "pain", "need"),
    "concept": ("need", "feature"),
    "prototype": ("feature", "product"),
    "validation": ("feature", "product"),
    "pricing": ("product", "business"),
    "prelaunch": ("product", "business"),
    "postlaunch": REASONING_NODES,
    "audit": REASONING_NODES,
}
RESEARCH_MODES = ("discover", "validate", "optimize")
RESEARCH_MODE_LABELS = {
    "discover": "机会发现",
    "validate": "假设验证",
    "optimize": "产品迭代",
}
RESEARCH_MODE_BY_STAGE = {
    "discovery": "discover",
    "concept": "discover",
    "validation": "validate",
    "pricing": "validate",
    "prelaunch": "validate",
    "postlaunch": "optimize",
    "audit": "optimize",
    "operate": "optimize",
}
RESEARCH_MODE_KEYWORDS = {
    "discover": (
        "机会",
        "发现",
        "创业",
        "新想法",
        "新点子",
        "新业务",
        "新品类",
        "从0到1",
        "从零到一",
        "市场空白",
        "空白市场",
        "未满足",
        "切入",
        "idea",
        "opportunity",
        "discover",
        "startup",
        "new product",
        "from scratch",
    ),
    "validate": (
        "验证",
        "假设",
        "待验证",
        "证伪",
        "是否成立",
        "能不能成立",
        "支持证据",
        "反证",
        "反例",
        "试点",
        "beta",
        "pilot",
        "hypothesis",
        "validate",
        "validation",
        "falsif",
    ),
    "optimize": (
        "优化",
        "迭代",
        "诊断",
        "改进",
        "下降",
        "下滑",
        "转化",
        "留存",
        "流失",
        "续费",
        "复购",
        "漏斗",
        "现有产品",
        "已有产品",
        "现有功能",
        "下一轮",
        "产品迭代",
        "上线后",
        "churn",
        "retention",
        "conversion",
        "funnel",
        "optimize",
        "improve",
        "iteration",
        "decline",
    ),
}
RESEARCH_MODE_BOUNDARY = (
    "入口只决定先回答什么，不豁免七节点的证据要求；上游未验证前只能作为假设，不能当作事实。"
)
HIGH_RISK_FLAGS = {
    "road_test",
    "food_ingest",
    "skin_contact",
    "minors",
    "sensitive_data",
    "destructive_test",
    "production_logs",
    "home_recording",
    "bystander_recording",
    "electrical_thermal",
}
def _read_version() -> str:
    for candidate in (
        Path(__file__).resolve().parents[3] / "VERSION",
        Path(__file__).resolve().parents[2] / "VERSION",
        Path(__file__).resolve().parents[1] / "VERSION",
    ):
        try:
            value = candidate.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            return value
    return "dev"
VERSION = _read_version()
def now() -> str:
    return datetime.now(timezone.utc).isoformat()
def load_json(path: Path) -> Any:
    context = study_context.current_study_context()
    if context is not None and context.owns(path):
        return context.read_json(path)
    return json.loads(path.read_text(encoding="utf-8"))
def connector_review_expired(connector: dict[str, Any], today: Any = None) -> bool:
    watch = connector.get("policy_watch")
    if not isinstance(watch, dict) or not watch.get("recheck_by"):
        return False
    try:
        deadline = datetime.strptime(str(watch["recheck_by"]), "%Y-%m-%d").date()
    except ValueError:
        return True
    current = today or datetime.now(timezone.utc).date()
    return current > deadline
def platform_review_expired(platform: str) -> bool:
    registry = load_json(ASSETS / "open-source-connectors.json")
    connectors = registry.get("connectors", []) if isinstance(registry, dict) else []
    return any(
        isinstance(item, dict)
        and item.get("platform") == platform
        and item.get("decision") in {"supported", "historical_only"}
        and connector_review_expired(item)
        for item in connectors
    )
def method_catalog() -> dict[str, Any]:
    catalog = load_json(CATALOG_PATH)
    if not isinstance(catalog, dict) or not isinstance(catalog.get("methods"), list):
        raise ValueError(f"invalid method catalog: {CATALOG_PATH}")
    return catalog
def methods() -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for item in method_catalog()["methods"]:
        if not isinstance(item, dict) or not item.get("id"):
            raise ValueError(f"invalid method entry in {CATALOG_PATH}")
        result[str(item["id"])] = item
    return result
def domain_packs() -> dict[str, dict[str, Any]]:
    packs: dict[str, dict[str, Any]] = {}
    for path in sorted(PACKS_DIR.glob("*.json")):
        pack = load_json(path)
        if not isinstance(pack, dict) or not pack.get("domain"):
            raise ValueError(f"invalid domain pack: {path}")
        packs[str(pack["domain"])] = pack
    return packs
def load_pack(domain: str) -> dict[str, Any]:
    packs = domain_packs()
    if domain not in packs:
        raise ValueError(f"unknown domain {domain!r}; choose from: {', '.join(sorted(packs))}")
    return packs[domain]
def _keyword_score(text: str, keywords: Iterable[str]) -> int:
    low = text.casefold()
    score = 0
    for keyword in keywords:
        key = str(keyword).casefold()
        if key and key in low:
            score += 2 if len(key) >= 4 else 1
    return score
def detect_domain(text: str, explicit: str | None = None) -> dict[str, Any]:
    packs = domain_packs()
    if explicit:
        if explicit not in packs:
            raise ValueError(f"unknown domain {explicit!r}")
        return {
            "domain": explicit,
            "label": packs[explicit]["label"],
            "confidence": 1.0,
            "scores": {explicit: 1.0},
            "needs_domain": False,
        }
    scores = {name: _keyword_score(text, pack.get("keywords", [])) for name, pack in packs.items()}
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    best, best_score = ranked[0]
    total = sum(scores.values())
    if best_score == 0:
        return {
            "domain": None,
            "label": None,
            "confidence": 0.0,
            "scores": scores,
            "needs_domain": True,
            "options": [{"domain": name, "label": packs[name]["label"]} for name in sorted(packs)],
        }
    confidence = round(min(0.98, 0.45 + best_score / max(total, 1) * 0.5), 2)
    alternatives = [
        {"domain": name, "label": packs[name]["label"], "score": score}
        for name, score in ranked[1:]
        if score > 0
    ]
    return {
        "domain": best,
        "label": packs[best]["label"],
        "confidence": confidence,
        "scores": scores,
        "alternatives": alternatives,
        "needs_domain": False,
    }
STAGE_HINTS = (
    ("audit", ("审计", "评估报告", "证据够不够", "能不能支持", "看看这份", "review")),
    ("pricing", ("定价", "价格", "付费", "收费", "多少钱", "willingness to pay", "price")),
    ("postlaunch", ("上市后", "复购", "留存", "流失", "退货", "售后", "维修", "rma", "churn")),
    ("discovery", ("值不值得", "要不要做", "是否值得", "该不该做", "需求是什么", "机会在哪")),
    ("validation", ("验证", "测试", "试验", "beta", "试点", "发布门槛", "soak", "pilot")),
    ("prototype", ("原型", "样机", "可用性", "任务", "安装", "握持", "佩戴", "交互", "prototype")),
    ("concept", ("概念", "包装", "外观", "方案", "卖点", "配置", "concept")),
    ("discovery", ("发现", "需求", "值不值得", "机会", "访谈", "场景", "用户是谁", "discovery")),
)
def detect_stage(text: str, explicit: str | None = None) -> dict[str, Any]:
    if explicit:
        if explicit not in STAGES:
            raise ValueError(f"unknown stage {explicit!r}; choose from: {', '.join(STAGES)}")
        return {"stage": explicit, "confidence": 1.0, "source": "explicit"}
    low = text.casefold()
    for stage, keywords in STAGE_HINTS:
        hits = [keyword for keyword in keywords if keyword in low]
        if hits:
            return {"stage": stage, "confidence": min(0.95, 0.55 + 0.1 * len(hits)), "source": "keywords", "hits": hits}
    return {"stage": "discovery", "confidence": 0.3, "source": "default"}
def detect_intent(text: str, explicit: str | None = None) -> dict[str, Any]:
    if explicit:
        if explicit not in INTENTS:
            raise ValueError(f"unknown intent {explicit!r}; choose from: {', '.join(INTENTS)}")
        return {"intent": explicit, "source": "explicit"}
    low = text.casefold()
    rules = (
        ("audit", ("审计", "评估", "能不能支持", "证据够不够", "复核", "review")),
        ("deliver", ("memo", "报告", "prd", "交付物", "决策纪要", "写一份", "业务方案")),
        ("instruments", ("提纲", "问卷", "协议", "招募", "脚本", "consent")),
        ("sources", ("哪些平台", "在哪里找", "哪里有数据", "数据源", "平台有数据", "在哪找数据")),
        ("collect", ("爬取", "抓取", "采集", "批量获取", "大量数据", "collect", "scrape")),
        ("analyze", ("分析", "归纳", "聚类", "主题", "洞察", "整合", "analyze")),
        ("plan", ("计划", "怎么研究", "研究设计", "方案", "路线", "怎么验证")),
    )
    for intent, keywords in rules:
        if any(keyword in low for keyword in keywords):
            return {"intent": intent, "source": "keywords"}
    return {"intent": "route", "source": "default"}
RISK_RULES = (
    ("road_test", (
        "开放道路", "实车路测", "上路测试", "道路试验", "道路测试", "真实道路", "实车测试",
        "路测", "驾驶分心", "分心驾驶", "试驾测试",
        "on-road", "road test", "road-test", "public road", "test drive",
        "driver distraction", "driving distraction", "behind the wheel",
    )),
    ("food_ingest", ("试吃", "试喝", "摄入", "食用测试", "吃下去", "food ingestion", "ingest", "taste test", "eating", "drinking")),
    ("skin_contact", ("皮肤接触", "涂抹", "上脸", "斑贴", "skin contact", "skin-contact", "topical", "patch test", "on-skin")),
    ("minors", ("儿童", "未成年", "小学生", "幼儿", "children", "child", "minor", "underage", "pediatric")),
    ("sensitive_data", ("健康数据", "生物特征", "位置轨迹", "家庭影像", "医疗记录", "health data", "biometric", "location history", "medical record")),
    ("destructive_test", ("跌落测试", "破坏性", "拆解测试", "针刺", "drop test", "destructive test", "teardown", "nail penetration")),
    ("production_logs", ("生产日志", "全量日志", "用户遥测", "生产环境数据", "production logs", "production data", "user telemetry")),
    ("home_recording", ("入户录像", "家庭录像", "家中拍摄", "home recording", "in-home video", "household recording")),
    ("bystander_recording", ("路人拍摄", "旁观者录像", "公共场所录像", "bystander recording", "public recording")),
    ("electrical_thermal", ("电池测试", "高温测试", "充电异常", "市电测试", "热失控", "battery test", "thermal runaway", "mains voltage", "high temperature test")),
)
def detect_risks(text: str) -> list[dict[str, str]]:
    low = text.casefold()
    found: list[dict[str, str]] = []
    for flag, keywords in RISK_RULES:
        hits = [keyword for keyword in keywords if keyword in low]
        if hits:
            found.append({"flag": flag, "hits": hits})
    return found
def _method_view(method: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": method["id"],
        "name": method["name"],
        "answers": method["answers"],
        "evidence_forms": method["evidence_forms"],
        "supports": method["supports"],
        "does_not_support": method["does_not_support"],
        "misreads": method["common_misreads"],
        "risk_flags": method.get("risk_flags", []),
        "source": method.get("source", ""),
    }
PUBLIC_COMMUNITY_BOUNDARY = (
    "公开社区是发言者自选择的便利样本，只能描述本语料，不能推总体发生率、市场规模或真实付费。"
)
INTERVIEW_BOUNDARY = "访谈用于理解场景、机制与反例，不能推市场规模或总体比例。"
PRICE_EXPERIMENT_BOUNDARY = (
    "公开评论、购买意向和竞品标价都不能证明本品真实付费；优先真实报价、可拒绝的付费试点或交付实验。"
)
SELECTION_BIAS_FIELDS = [
    "target_population",
    "recruitment_frame",
    "exposure_rule",
    "invited_count",
    "responded_count",
    "offer_accepted_count",
    "paid_count",
    "delivered_count",
    "nonresponse_and_attrition",
    "known_confounders",
]
def _sample_mechanism(
    method_id: str,
    question: str,
    *,
    action: str = "",
    intent: str = "",
    sources: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Explain how observations enter a method before claiming what it can answer."""
    low = question.casefold()
    public = bool(sources) or any(
        token in low for token in ("公开社区", "社区评论", "公开评论", "reddit", "论坛", "评论", "community")
    )
    commercial = intent == "commercial" or any(
        token in low for token in ("付费", "价格", "定价", "成交", "报价", "purchase", "pricing", "payment", "paid")
    )
    experiment = (
        action == "experiment"
        or method_id in {"price-promo-test", "ab-test", "beta-soak"}
        or (commercial and any(token in low for token in ("实验", "试验", "试点", "experiment", "pilot")))
    )
    interview = method_id in {"discovery-interview", "contextual-inquiry", "diary-study"} or "访谈" in low
    if experiment:
        mechanism = "recruited_offer_or_delivery_experiment"
        description = "由招募框、曝光规则、报价/交付邀请和实际接受行为形成样本；逐层保留分母与流失。"
        bias = ["招募自选择", "曝光分配不均", "接受者偏差", "未交付与退出偏差"]
    elif interview:
        mechanism = "purposive_self_selected_interviews"
        description = "研究者按场景招募且受访者自愿参与，覆盖机制与反例，不构成总体抽样框。"
        bias = ["招募自选择", "回忆与 social-desirability 偏差", "热心用户过度代表"]
    elif public:
        mechanism = "public_community_self_selection"
        description = "平台可见性、搜索/排序与发言意愿共同决定哪些记录进入语料。"
        bias = ["平台与排序偏差", "发言者自选择", "沉默用户和非购买者缺失"]
    else:
        mechanism = "stage_specific_purposive_sampling"
        description = "按研究问题与生命周期阶段目的抽样；必须另行声明招募框、纳入规则和缺失 strata。"
        bias = ["目的抽样覆盖偏差", "未记录的无回应与缺失 strata"]
    return {
        "id": mechanism,
        "description": description,
        "selection_bias": bias,
        "public_community": public,
        "commercial_question": commercial,
        "interview_method": interview,
        "experiment_method": experiment,
    }
QUESTION_SHAPES: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("churn-and-funnel",
     "行为、流失与漏斗",
     ("激活率", "激活", "流失", "留存", "转化率", "漏斗", "复购率", "回访",
      "activation", "churn", "retention", "funnel", "drop-off", "dropoff", "cohort"),
     ("analytics-cohort", "telemetry-monitoring")),
    ("competitor-change",
     "竞品与品类变化",
     ("竞品", "竞争对手", "对手", "对标", "同类产品", "竞争格局",
      "competitor", "competitive", "rival", "alternative product"),
     ("desk-secondary-research", "expert-review")),
    ("voice-of-customer",
     "用户抱怨与体验问题",
     ("体验问题", "不满", "吐槽", "投诉", "差评", "工单", "客服记录", "用户反馈",
      "complaint", "ticket", "support record", "negative review"),
     ("rma-review", "desk-secondary-research")),
    ("feature-priority",
     "功能优先级",
     ("先做哪个", "做哪个功能", "优先级", "排序", "取舍", "选哪个方向",
      "which feature", "priorit", "rank the features"),
     ("maxdiff", "kano")),
    ("willingness-to-pay",
     "付费意愿",
     ("付费", "价格", "定价", "成交", "报价", "续费", "涨价",
      "purchase", "pricing", "payment", "paid", "willingness to pay"),
     ("price-promo-test", "pricing-gg")),
    ("market-opportunity",
     "市场机会与替代方案",
     ("有没有机会", "市场机会", "值得做", "值不值得", "进入这个市场", "市场空白",
      "market opportunity", "worth entering", "is there demand"),
     ("desk-secondary-research", "contextual-inquiry")),
)
def question_shape(question: str) -> tuple[str, str, list[str]]:
    """按业务问题形态给出默认方法；返回 (形态 id, 中文标签, 方法 id 列表)。

    形态判断只看问句本身，不看方法名：完全没有形态线索时返回空形态，
    由调用方退回目的抽样默认值。
    """
    low = str(question or "").casefold()
    for shape_id, label, keywords, method_ids in QUESTION_SHAPES:
        if any(keyword.casefold() in low for keyword in keywords):
            return shape_id, label, list(method_ids)
    return "", "", []
def research_method_selection(
    question: str,
    selected_methods: list[dict[str, Any]] | None = None,
    *,
    action: str = "",
    intent: str = "",
    sources: list[dict[str, Any]] | None = None,
    stage_defaults: bool = False,
) -> dict[str, Any]:
    """Project question → sample formation → applicable methods → claim boundaries.

    This is deterministic methodological guidance, not a validation verdict. In
    particular, public comments never become payment proof and offer experiments
    always carry an explicit selection-bias register.

    `stage_defaults=True` marks the caller's method list as a lifecycle-stage
    default (e.g. from a domain pack), not the user's explicit choice: a
    recognised question shape then wins, and the stage methods it displaces are
    reported as deferred rather than silently dropped.
    """
    methods_value = selected_methods or []
    deferred_ids: list[str] = []
    method_choice_basis = "explicit" if methods_value else ""
    shape_id = ""
    shape_label = ""
    if methods_value and stage_defaults:
        shape_id, shape_label, shape_ids = question_shape(question)
        if shape_ids:
            catalog = methods()
            stage_ids = [str(item.get("id") or "") for item in methods_value]
            replaced = [_method_view(catalog[item]) for item in shape_ids if item in catalog]
            if replaced:
                deferred_ids = [item for item in stage_ids if item not in shape_ids]
                methods_value = replaced
                method_choice_basis = "question_shape_over_stage_default"
        else:
            method_choice_basis = "stage_default"
    elif methods_value:
        method_choice_basis = "explicit"
    if not methods_value:
        low = question.casefold()
        commercial = intent == "commercial" or any(
            token in low for token in ("付费", "价格", "定价", "成交", "报价", "purchase", "pricing", "payment", "paid")
        )
        shape_id, shape_label, fallback_ids = question_shape(question)
        if action == "experiment":
            fallback_ids = ["price-promo-test", "beta-soak"]
            method_choice_basis = "action"
        elif commercial and shape_id not in ("willingness-to-pay", "churn-and-funnel", "feature-priority"):
            fallback_ids = ["price-promo-test", "beta-soak"]
            method_choice_basis = "commercial_intent"
        elif fallback_ids:
            method_choice_basis = "question_shape"
        elif "访谈" in low:
            fallback_ids = ["discovery-interview"]
            method_choice_basis = "keyword"
        else:
            fallback_ids = ["contextual-inquiry"]
            method_choice_basis = "default"
        catalog = methods()
        methods_value = [_method_view(catalog[item]) for item in fallback_ids if item in catalog]
    profiles: list[dict[str, Any]] = []
    applicable: list[dict[str, Any]] = []
    for method in methods_value:
        method_id = str(method.get("id") or "")
        profile = _sample_mechanism(method_id, question, action=action, intent=intent, sources=sources)
        boundaries = [str(value) for value in method.get("does_not_support", [])]
        if profile["public_community"]:
            boundaries.append(PUBLIC_COMMUNITY_BOUNDARY)
        if profile["interview_method"]:
            boundaries.append(INTERVIEW_BOUNDARY)
        if profile["commercial_question"]:
            boundaries.append(PRICE_EXPERIMENT_BOUNDARY)
        if profile["experiment_method"]:
            boundaries.append("报价/交付实验只适用于实际曝光且满足纳入规则的人群；必须记录选择偏差，不能外推总体。")
        entry = dict(method)
        entry.update({
            "research_question": question,
            "sample_formation_mechanism": profile,
            "conclusion_boundary": list(dict.fromkeys(boundaries)),
            "selection_bias_record_required": bool(profile["experiment_method"]),
            "selection_bias_fields": list(SELECTION_BIAS_FIELDS) if profile["experiment_method"] else [],
        })
        applicable.append(entry)
        profiles.append(profile)
    if not profiles:
        profiles.append(_sample_mechanism("", question, action=action, intent=intent, sources=sources))
    boundaries: list[str] = []
    for profile in profiles:
        if profile["public_community"]:
            boundaries.append(PUBLIC_COMMUNITY_BOUNDARY)
        if profile["interview_method"]:
            boundaries.append(INTERVIEW_BOUNDARY)
        if profile["commercial_question"]:
            boundaries.append(PRICE_EXPERIMENT_BOUNDARY)
    if any(profile["experiment_method"] for profile in profiles):
        boundaries.append("报价实验必须记录招募、曝光、回应、接受、支付、交付与退出各环节的选择偏差。")
    return {
        "research_question": question,
        "question_shape": shape_id,
        "question_shape_label": shape_label,
        "method_choice_basis": method_choice_basis,
        "deferred_method_ids": deferred_ids,
        "sample_formation_mechanisms": profiles,
        "applicable_methods": applicable,
        "conclusion_boundaries": list(dict.fromkeys(boundaries)),
        "selection_bias_fields": list(SELECTION_BIAS_FIELDS),
        "boundary": "方法选择只界定可回答的问题与结论边界，不自动升级任何节点或需求判断为 validated。",
        "scope_note": (
            "默认方法是这一问句的服务入口，不是完整业务方案的承诺："
            "七节点链只在「做什么、值不值得做」时才是默认路径，"
            "问题更窄时按所选方法的交付物收口，并说明未跑的链。"
        ),
    }
def product_reasoning_contract(stage: str) -> dict[str, Any]:
    """Declare the product-facing spine; methods and sources only support it."""
    return {
        "flow": list(REASONING_NODES),
        "flow_label": "场景 → 用户 → 痛点 → 需求 → 特性 → 产品 → 商业",
        "focus": list(REASONING_STAGE_FOCUS.get(stage, REASONING_NODES)),
        "primary_artifact": "04-findings/product-reasoning.json",
        "principle": "先显式写出每个节点及推导理由，再针对薄弱节点收集和分析证据。",
    }
def _research_mode_hits(text: str) -> dict[str, list[str]]:
    low = text.casefold()
    return {
        mode: [keyword for keyword in keywords if keyword.casefold() in low]
        for mode, keywords in RESEARCH_MODE_KEYWORDS.items()
    }
def _research_mode_alternatives(scores: dict[str, int], chosen: str) -> list[dict[str, Any]]:
    ranked = sorted(
        (name for name in RESEARCH_MODES if name != chosen and scores[name] > 0),
        key=lambda name: (-scores[name], RESEARCH_MODES.index(name)),
    )
    return [
        {"mode": name, "label": RESEARCH_MODE_LABELS[name], "score": scores[name]}
        for name in ranked
    ]
def detect_research_mode(
    text: str,
    stage: str | None = None,
    mode: str | None = None,
    stage_source: str | None = None,
) -> dict[str, Any]:
    """Detect discover/validate/optimize for the current task.

    Priority: explicit mode > task text > explicit stage > keyword-inferred
    stage > default. Stage is a background condition (where the product is),
    not the task type; it only decides when the task itself has no signal.
    ``confidence`` is a keyword heuristic score, not a calibrated probability.
    """
    hits_by_mode = _research_mode_hits(text)
    scores = {name: len(hits) for name, hits in hits_by_mode.items()}

    def result(chosen: str, confidence: float, source: str) -> dict[str, Any]:
        return {
            "mode": chosen,
            "label": RESEARCH_MODE_LABELS[chosen],
            "confidence": confidence,
            "score_basis": "keyword_hits" if source in {"text", "stage"} else "rule",
            "calibrated": False,
            "source": source,
            "signals": hits_by_mode[chosen],
            "alternatives": _research_mode_alternatives(scores, chosen),
        }

    if mode:
        if mode not in RESEARCH_MODES:
            raise ValueError(
                f"unknown research mode {mode!r}; choose from: {', '.join(RESEARCH_MODES)}"
            )
        return result(mode, 1.0, "explicit")

    ranked = sorted(
        RESEARCH_MODES, key=lambda name: (-scores[name], RESEARCH_MODES.index(name))
    )
    chosen = ranked[0]
    if scores[chosen] > 0:
        return result(chosen, round(min(0.95, 0.55 + 0.1 * scores[chosen]), 2), "text")

    effective_stage_source = stage_source or ("explicit" if stage else None)
    if stage in RESEARCH_MODE_BY_STAGE and effective_stage_source == "explicit":
        return result(RESEARCH_MODE_BY_STAGE[stage], 0.7, "stage")
    if stage in RESEARCH_MODE_BY_STAGE and effective_stage_source == "keywords":
        return result(RESEARCH_MODE_BY_STAGE[stage], 0.55, "stage")
    return result("discover", 0.3, "default")
def _research_entry_node(text: str, mode: str) -> str:
    low = text.casefold()
    if mode == "discover":
        return "scene"
    if mode == "validate":
        if any(token in low for token in ("付费", "价格", "定价", "商业", "收入")):
            return "business"
        if any(token in low for token in ("功能", "特性", "方案", "形态")):
            return "feature"
        return "need"
    if any(token in low for token in ("付费", "价格", "收入", "续费", "商业")):
        return "business"
    return "product"
def _research_why_entry(mode: str, entry_node: str) -> str:
    if mode == "discover":
        return (
            "Discover 从场景进入：先找到真实发生、可观察的任务与触发条件，"
            "再判断是否值得进入用户、痛点和需求。"
        )
    if mode == "validate":
        reasons = {
            "need": "Validate 从待验证的 need 节点进入：先检验谁在什么场景下有什么未满足结果，再讨论方案。",
            "feature": "Validate 从 feature 节点进入：把功能/形态当假设，检验它是否真的改变用户任务结果。",
            "business": "Validate 从 business 节点进入：先检验付费、价格或收入假设；商业证据不能替代需求与产品证据。",
        }
        return reasons[entry_node]
    reasons = {
        "product": "Optimize 从 product 节点进入：先诊断现有产品在真实使用中的断点，再回到上游修正假设。",
        "business": "Optimize 从 business 节点进入：先诊断商业化断点；商业指标下降不等于需求不存在。",
    }
    return reasons[entry_node]
def _research_questions(mode: str, entry_node: str) -> list[str]:
    if mode == "discover":
        return [
            "哪些真实场景中，用户已经在用替代方案或笨办法完成同一任务？",
            "这个场景的触发条件、频率和失败后果是什么，谁在承担成本？",
            "哪类用户或环境下的场景最值得优先研究，现有替代为什么不够？",
            "这个场景是否稳定、可观察，足以支撑进入用户与痛点研究？",
        ]
    if mode == "validate":
        questions = {
            "need": [
                "待验证的 need 命题具体是什么？支持、反证和未知各有哪些？",
                "哪类用户在哪个场景、完成什么任务时出现了什么未满足结果？",
                "现有替代方案（人工、竞品、不行动）为什么不够，用户付出了什么代价？",
                "哪些新证据会推翻“这是真需求”的判断？",
            ],
            "feature": [
                "这个功能/形态对应哪个尚未验证的 need？",
                "目标用户能否在真实任务中完成任务，完成率、失败点和代价是什么？",
                "与现有替代方案相比，增量价值是什么，在什么条件下不成立？",
                "哪些结果会证明“功能有价值”是错的？",
            ],
            "business": [
                "谁付费、为哪个结果付费、在什么场景下付费？",
                "价格、计费方式或收入假设有哪些可拒绝的真实证据？",
                "即使有人愿意付费，需求与产品证据是否足以支撑商业假设？",
                "哪些反证（不续费、压价、采购周期、替代品）会推翻当前判断？",
            ],
        }
        return questions[entry_node]
    if entry_node == "business":
        return [
            "商业化指标的口径、分母和时间窗是什么，是否存在埋点或归因缺口？",
            "变化集中在哪些客群、套餐/价格、渠道或销售阶段？",
            "断点来自需求、产品体验还是定价/销售机制，哪些替代解释未排除？",
            "上游哪个节点假设需要重新验证？",
            "哪些商业反证会推翻当前判断？",
        ]
    return [
        "指标变差的口径、分母、时间窗和数据完整性是否可信？",
        "变化集中在哪些用户分层、场景、版本或渠道？",
        "真实任务中的断点在哪里，机制假设和替代解释各是什么？",
        "需要回到七节点中的哪个上游假设修正？",
        "改进的预期结果、反例与停止条件是什么？",
    ]
def _research_first_actions(mode: str, entry_node: str) -> list[str]:
    if mode == "discover":
        return [
            "选 3–5 个典型场景做情境访查，记录触发、步骤、替代方案和结果。",
            "用工单、社区讨论、搜索或售后记录三角验证场景线索，只作发现，不作总体推断。",
            "为每个候选场景写清可证伪假设：哪个条件不成立，场景就不成立。",
            "按频率 × 后果 × 替代成本排出候选机会，并标注证据缺口。",
        ]
    if mode == "validate":
        actions = {
            "need": [
                "把待验证命题写成一句可证伪的判断，并预登记支持、反证与未知。",
                "对目标用户做情境访谈，追问最近一次真实发生及替代方案，而非泛问需求。",
                "收集行为或交付证据（使用记录、工单、真实承诺），与访谈分开登记。",
                "做一次最小可拒绝验证（试用、预约、可退押金），记录拒绝与流失。",
            ],
            "feature": [
                "用可点击原型或 concierge 跑真实任务测试，记录完成率、失败点和代价。",
                "设置替代方案对照，判断增量来自功能本身还是场景/人群差异。",
                "预登记证伪条件：出现哪些失败任务或替代更优，就判定功能假设不成立。",
                "把支持、反证、未知写入证据台账，禁止用满意度替代任务结果。",
            ],
            "business": [
                "访谈付费决策人与使用者，分开记录“愿意付”和“实际付”。",
                "设计可拒绝的报价、付费试点或退款承诺，保留邀请、接受、支付、交付分母。",
                "核对价格、成本和收入假设的来源与时间窗，缺数就保留 null。",
                "收集不续费、压价、采购周期和替代品等反证，并预登记推翻条件。",
            ],
        }
        return actions[entry_node]
    if entry_node == "business":
        return [
            "固化转化、续费、收入等指标的口径、分母与时间窗。",
            "按客群、套餐/价格、渠道和销售阶段分层，定位商业断点。",
            "与财务/销售复核价格、成本和收入假设，缺数保留 null。",
            "访谈成交、流失和拒绝客户，区分需求不足、体验断点与定价问题。",
            "设计可拒绝的定价或续费实验，预登记反证与停止条件。",
        ]
    return [
        "先固化指标口径、分母、时间窗和数据完整性，再做比较。",
        "按用户分层、场景、版本、渠道拆解变化，找出最大断点。",
        "走查漏斗、日志与工单，列出机制假设和至少两个替代解释。",
        "访谈流失、未转化和高频用户，验证断点是否发生在真实任务中。",
        "选定最小改进实验，预登记成功指标、反例和回滚条件。",
    ]
def _research_stop_conditions(mode: str) -> list[str]:
    if mode == "discover":
        return [
            "场景只能由二手评论推断，找不到可访谈或可观察的当事人。",
            "场景无法落到具体触发、任务和后果，只剩人群标签或抽象趋势。",
            "继续研究需要不可接受的安全、合规或数据授权风险。",
        ]
    if mode == "validate":
        return [
            "关键命题无法写成可证伪条件，支持与反证无法区分。",
            "现有证据只有态度或意向，缺少行为、交付或真实承诺。",
            "补证成本超过该决策的价值，或所需授权不可获得。",
            "出现清晰的反证而当前假设无法解释或修正。",
        ]
    return [
        "指标口径、分母或埋点不可信，无法做时间窗与分层比较。",
        "分层样本不足，或只能得到相关性而无法识别机制。",
        "改进涉及安全、合规、财务或发布审查，尚未获得责任人批准。",
        "上游假设需要重新验证，当前迭代范围无法覆盖。",
    ]
def research_entry_contract(
    text: str,
    mode: str | None = None,
    stage: str | None = None,
    stage_source: str | None = None,
) -> dict[str, Any]:
    """Return the mode entry contract without waiving any node's evidence requirement."""
    mode_info = detect_research_mode(
        text, stage=stage, mode=mode, stage_source=stage_source
    )
    entry_node = _research_entry_node(text, mode_info["mode"])
    entry_index = REASONING_NODES.index(entry_node)
    node_order = list(REASONING_NODES[entry_index:]) + list(REASONING_NODES[:entry_index])
    return {
        "mode": mode_info["mode"],
        "mode_label": RESEARCH_MODE_LABELS[mode_info["mode"]],
        "mode_source": mode_info["source"],
        "mode_score": mode_info["confidence"],
        "score_basis": mode_info.get("score_basis", "rule"),
        "calibrated": bool(mode_info.get("calibrated", False)),
        "entry_node": entry_node,
        "entry_label": REASONING_NODE_LABELS[entry_node],
        "node_order": node_order,
        "upstream_nodes": list(REASONING_NODES[:entry_index]),
        "why_entry": _research_why_entry(mode_info["mode"], entry_node),
        "questions": _research_questions(mode_info["mode"], entry_node),
        "first_actions": _research_first_actions(mode_info["mode"], entry_node),
        "stop_conditions": _research_stop_conditions(mode_info["mode"]),
        "boundary": RESEARCH_MODE_BOUNDARY,
    }
def opportunity_map_contract(study: dict[str, Any]) -> dict[str, Any]:
    """Scaffold the five-layer opportunity space for a 0→1 study.

    This is a structure, not a finding: every layer starts empty and requires
    source-linked items before it can influence the reasoning chain.
    """
    mode = str((study.get("research_mode") or {}).get("mode") or "discover")
    entry = str((study.get("research_mode") or {}).get("entry_node") or "scene")
    layers = {
        "market_and_alternatives": {
            "label": "市场与替代",
            "questions": [
                "谁已经在用相关方案完成任务？通过什么产品、服务或人工方式？",
                "现有供给最近发生了什么变化（价格、形态、渠道、能力）？",
                "哪些替代方案的成本、失败与退出条件是可观察的？",
                "这个市场里哪些说法只有厂商宣称、没有独立证据？",
            ],
            "items": [],
        },
        "users_and_tasks": {
            "label": "用户与任务",
            "questions": [
                "哪几类人分别为什么任务、在什么触发条件下使用替代方案？",
                "任务的频率、失败后果与约束条件是什么？",
                "哪些人群只是相邻用户，不能被当成目标用户？",
                "现有证据覆盖了哪些人群，缺了哪些人群？",
            ],
            "items": [],
        },
        "opportunity_hypotheses": {
            "label": "机会假设",
            "questions": [
                "哪些需求尚未被充分满足，为什么现有替代难以解决？",
                "这个判断依赖哪条关键假设？它被证伪的条件是什么？",
                "机会来自人群变化、技术变化、渠道变化还是成本结构变化？",
                "如果只能验证一个假设，哪个最能改变是否继续的判断？",
            ],
            "items": [],
        },
        "solution_space": {
            "label": "方案空间",
            "questions": [
                "可能的产品形态、能力边界与交付方式有哪些？",
                "每个方案依赖哪些关键技术、供应、渠道或合规条件？",
                "哪些方案只是功能堆叠，没有对应真实任务？",
                "最小可验证形态是什么，什么可以先不做？",
            ],
            "items": [],
        },
        "validation_paths": {
            "label": "验证路径",
            "questions": [
                "哪些机会可以继续用外部数据验证，哪些必须访谈或观察？",
                "哪些假设需要原型、真实报价、可拒绝的试点或交易测试？",
                "每个验证动作的成功、反证与停止条件是什么？",
                "验证成本与所需授权是否值得，谁来做决定？",
            ],
            "items": [],
        },
    }
    return {
        "schema": "askovo.opportunity-map/1",
        "study_id": study.get("study_id"),
        "domain": study.get("product_domain"),
        "mode": mode,
        "entry_node": entry,
        "fit_for_mode": mode == "discover",
        "layers": layers,
        "item_schema": {
            "id": "O1 / U1 / H1 / S1 / V1",
            "statement": "一句话判断",
            "status": "hypothesis | supported | contradicted | unknown",
            "evidence_ids": ["R01"],
            "counter_evidence_ids": [],
            "source_refs": ["https://…"],
            "assumptions": [],
            "next_test": "",
        },
        "evidence_boundary": (
            "公开讨论只能发现机会与替代，不能证明目标用户愿意购买；"
            "没有真实用户证据时，市场规模与付费意愿保持 unknown。"),
        "boundary": (
            "这是机会空间脚手架，不是研究结论；每个条目必须有来源、状态与反证记录，"
            "未经验证的条目不得进入产品方案或商业判断。"),
    }
def opportunity_map_markdown(contract: dict[str, Any]) -> str:
    lines = ["# 机会空间地图", ""]
    lines.append(f"- 研究模式：`{contract['mode']}`；入口节点：`{contract['entry_node']}`")
    if not contract.get("fit_for_mode"):
        lines.append("- 注意：当前不是 Discover 模式；该地图仍可用，但不应替代迭代诊断。")
    lines.append("")
    for key, layer in contract["layers"].items():
        lines.append(f"## {layer['label']}（`{key}`）")
        lines.append("")
        lines.append("要回答：")
        lines.extend(f"- {question}" for question in layer["questions"])
        lines.append("")
        items = layer.get("items") or []
        if items:
            for item in items:
                lines.append(
                    f"- **{item.get('id', '')}** {item.get('statement', '')}  "
                    f"（{item.get('status', 'unknown')}；证据 {', '.join(item.get('evidence_ids') or []) or '无'}）")
                if item.get("counter_evidence_ids"):
                    lines.append(f"  - 反证：{', '.join(item['counter_evidence_ids'])}")
                if item.get("next_test"):
                    lines.append(f"  - 下一步：{item['next_test']}")
        else:
            lines.append("当前条目：无（待补来源与状态）")
        lines.append("")
    lines.append("## 条目写法")
    lines.append("")
    lines.append("每个条目至少包含：判断、状态（hypothesis/supported/contradicted/unknown）、"
                 "支持证据 ID、反证 ID、来源链接、关键假设与下一步验证。")
    lines.append("")
    lines.append(f"> {contract['evidence_boundary']}")
    return "\n".join(lines) + "\n"
def research_mode_markdown(contract: dict[str, Any]) -> str:
    upstream = contract["upstream_nodes"]
    upstream_text = (
        " → ".join(REASONING_NODE_LABELS[node] for node in upstream)
        if upstream
        else "无（从主链起点进入）"
    )
    lines = [
        "# Askovo 研究模式",
        "",
        "## 模式与入口",
        "",
        f"- 模式：**{contract['mode_label']}**（`{contract['mode']}`，来源 `{contract['mode_source']}`）",
        f"- 判定分数：{contract.get('mode_score')}（{contract.get('score_basis', 'rule')}，未校准，不等于概率）",
        f"- 入口节点：**{contract['entry_label']}**（`{contract['entry_node']}`）",
        f"- 上游节点（未验证前只能是假设）：{upstream_text}",
        "",
        "## 为什么从这里进",
        "",
        contract["why_entry"],
        "",
        "## 节点顺序（从入口开始）",
        "",
        " → ".join(REASONING_NODE_LABELS[node] for node in contract["node_order"]),
        "",
        "## 要回答的问题",
        "",
    ]
    lines.extend(f"{index}. {question}" for index, question in enumerate(contract["questions"], start=1))
    lines.extend(["", "## 先做的动作", ""])
    lines.extend(f"{index}. {action}" for index, action in enumerate(contract["first_actions"], start=1))
    lines.extend(["", "## 停止条件", ""])
    lines.extend(f"- {condition}" for condition in contract["stop_conditions"])
    lines.extend(["", "## 边界", "", contract["boundary"]])
    return "\n".join(lines) + "\n"
