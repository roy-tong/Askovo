"""Askovo package module: ``askovo.core.routing``."""
from __future__ import annotations

from typing import Any
import shlex

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import role_catalog  # noqa: E402

from askovo.chain.schema import REASONING_NODES
from askovo.collection.platform_fit import platform_fit
from askovo.core.catalog import (
    _method_view,
    detect_domain,
    detect_intent,
    detect_risks,
    detect_stage,
    load_pack,
    method_catalog,
    methods,
)
from askovo.core.constants import (
    INTERVIEW_BOUNDARY,
    PRICE_EXPERIMENT_BOUNDARY,
    PUBLIC_COMMUNITY_BOUNDARY,
    QUESTION_SHAPES,
    REASONING_STAGE_FOCUS,
    SELECTION_BIAS_FIELDS,
)
from askovo.core.modes import research_entry_contract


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


def route_request(
    text: str,
    domain: str | None = None,
    stage: str | None = None,
    intent: str | None = None,
) -> dict[str, Any]:
    domain_info = detect_domain(text, domain)
    stage_info = detect_stage(text, stage)
    intent_info = detect_intent(text, intent)
    risks = detect_risks(text)
    research_mode = research_entry_contract(
        text, stage=stage_info["stage"], stage_source=stage_info.get("source")
    )
    if domain_info["needs_domain"]:
        questions = ["你要研究的是软件、硬件、消费品、汽车还是手机/可穿戴产品？"]
        lowered_text = str(text or "").casefold()
        if any(word in lowered_text for word in ("全栈", "研发转型", "独立开发", "自己扛产品", "full-stack", "indie dev", "solo builder")):
            questions.append("研发转全栈：描述你的产品（如 CLI 工具、开源项目、SaaS、App）即可自动路由。")
        return {
            "query": text,
            "status": "needs_domain",
            "domain": None,
            "domain_label": None,
            "confidence": 0.0,
            "domain_scores": domain_info.get("scores", {}),
            "domain_options": domain_info.get("options", []),
            "stage": stage_info["stage"],
            "intent": intent_info["intent"],
            "risk_flags": risks,
            "safety_gate": "review" if risks else "clear",
            "product_reasoning": product_reasoning_contract(stage_info["stage"]),
            "research_mode": research_mode,
            "method_selection": research_method_selection(text, [], intent=intent_info["intent"]),
            "questions": questions,
            "next_commands": ['askovo route "<需求>" --domain software'],
        }

    pack = load_pack(str(domain_info["domain"]))
    stage_key = stage_info["stage"]
    stage_data = pack["stages"].get(stage_key) or pack["stages"][pack["default_stage"]]
    catalog = methods()
    selected = []
    for method_id in stage_data.get("methods", []):
        method = catalog.get(method_id)
        if method:
            selected.append(_method_view(method))
    selected_ids = {item["id"] for item in selected}
    alternatives: dict[str, dict[str, Any]] = {}
    for item in selected:
        method = catalog.get(item["id"], {})
        for alt_id in method.get("alternatives", []):
            alt = catalog.get(alt_id)
            if alt and alt_id not in selected_ids:
                alternatives[alt_id] = {
                    "id": alt_id,
                    "name": alt["name"],
                    "why_not": "当前阶段不是首选；当证据形式/约束不匹配时替代",
                }
    requires_ack = bool(risks)
    role_plan = role_catalog.recommend_roles(text, stage=stage_key, base_domain=str(domain_info["domain"]))
    next_commands = []
    slug = f"./askovo-{domain_info['domain']}-{stage_key}"
    intent_name = intent_info["intent"]
    if intent_name == "audit":
        next_commands.append("askovo audit <study>")
    elif intent_name == "sources":
        next_commands.append(shlex.join(["askovo", "platforms", text, "--domain", domain_info["domain"], "--bulk"]))
    elif intent_name == "collect":
        next_commands.append(shlex.join(["askovo", "platforms", text, "--domain", domain_info["domain"], "--bulk"]))
        next_commands.append('askovo collect <study> --platform github --query "<query>" --limit 100')
    elif intent_name == "analyze":
        next_commands.append('askovo analyze <study> --question "<研究问题>"')
    else:
        next_commands.append(shlex.join([
            "askovo", "do", text, "--domain", domain_info["domain"],
            "--stage", stage_key, "--study", slug,
        ]))
    next_commands.append(shlex.join([
        "askovo", "roles", "recommend", text,
        "--industry", role_plan["industry"]["id"], "--stage", stage_key,
        "--base-domain", str(domain_info["domain"]),
    ]))
    if requires_ack:
        next_commands.append("若确需执行，请由负责人完成安全/伦理审查后追加 --ack-risk")
    return {
        "query": text,
        "status": "routed",
        "domain": domain_info["domain"],
        "domain_label": domain_info["label"],
        "confidence": domain_info["confidence"],
        "domain_scores": domain_info["scores"],
        "domain_alternatives": domain_info.get("alternatives", []),
        "stage": stage_key,
        "stage_label": stage_data["label"],
        "stage_confidence": stage_info["confidence"],
        "intent": intent_info["intent"],
        "intent_source": intent_info["source"],
        "product_reasoning": product_reasoning_contract(stage_key),
        "research_mode": research_mode,
        "industry_context": role_plan["industry"],
        "role_recommendation": role_plan,
        "risk_flags": risks,
        "safety_gate": "review" if requires_ack else "clear",
        "risk_notes": pack.get("risk_notes", []),
        "recommended_methods": selected,
        "method_selection": research_method_selection(text, selected, intent=intent_name,
                                                      stage_defaults=True),
        "alternatives": list(alternatives.values()),
        "decisions": stage_data.get("decisions", []),
        "deliverables": stage_data.get("deliverables", []),
        "questions": stage_data.get("decisions", []),
        "claim_boundaries": pack.get("claim_boundaries", []),
        "next_commands": next_commands,
        "catalog_version": method_catalog().get("schema_version", "1.0"),
        "platform_preview": platform_fit(
            text, str(domain_info["domain"]),
            require_bulk=intent_name == "collect",
        )["recommended"][:5],
    }


def _risk_markdown(risks: list[dict[str, str]]) -> str:
    if not risks:
        return "- 未检测到高风险标记。\n"
    lines = ["| 风险标记 | 命中词 | 进入执行前必须 |", "|---|---|---|"]
    for item in risks:
        lines.append(f"| `{item['flag']}` | {', '.join(item['hits'])} | 完成安全/伦理审查并记录批准人 |")
    return "\n".join(lines) + "\n"


def route_markdown(route: dict[str, Any]) -> str:
    if route.get("status") == "needs_domain":
        return "# Askovo 路由\n\n需要先确认产品类型：\n\n" + "\n".join(
            f"- `{item['domain']}` — {item['label']}" for item in route["domain_options"]
        ) + "\n"
    lines = [
        "# Askovo 路由结果",
        "",
        f"- 原始需求：{route['query']}",
        f"- 产品类型：**{route['domain_label']}**（`{route['domain']}`，置信度 {route['confidence']}）",
        f"- 行业上下文：**{route.get('industry_context', {}).get('label_zh', '待确认')}**（`{route.get('industry_context', {}).get('id', 'unknown')}`）",
        f"- 阶段：**{route['stage_label']}**（`{route['stage']}`）",
        f"- 意图：`{route['intent']}`",
        f"- 安全门：`{route['safety_gate']}`",
        "",
        "## 产品推理主链",
        "",
        f"{route['product_reasoning']['flow_label']}",
        "",
        f"本阶段重点：{' → '.join(route['product_reasoning']['focus'])}。先写出节点、推导理由与假设，再选择补证方法。",
        "",
        "## 支撑方法",
        "",
        "| 方法 | 回答什么 | 证据形式 | 不能证明 |",
        "|---|---|---|---|",
    ]
    for item in route["recommended_methods"]:
        lines.append(
            f"| {item['name']} | {'；'.join(item['answers'])} | "
            f"{', '.join(item['evidence_forms'])} | {', '.join(item['does_not_support'])} |"
        )
    role_plan = route.get("role_recommendation", {})
    if role_plan.get("assignments"):
        lines.extend(["", "## 岗位编排（工作分工，不是结论）", ""])
        for item in role_plan["assignments"]:
            lines.append(f"- **{item['id']} {item['name_zh']}**：{item['reason']}；产出：{'、'.join(item['primary_deliverables'])}")
    lines.extend(["", "## 本阶段要回答", ""])
    lines.extend(f"- {item}" for item in route.get("decisions", []))
    lines.extend(["", "## 风险", "", _risk_markdown(route.get("risk_flags", []))])
    lines.extend(["## 下一步", ""])
    lines.extend(f"- `{item}`" for item in route.get("next_commands", []))
    return "\n".join(lines) + "\n"
