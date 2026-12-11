"""Askovo package module: ``askovo.delivery.plan_narrative``."""
from __future__ import annotations

from typing import Any
from dataclasses import field
import re

from askovo.chain.render import _gap_or_value
from askovo.chain.schema import REASONING_NODES
from askovo.core.catalog import load_pack


_PLAN_STRENGTH_OBSERVED = {"E2", "E3", "E4+", "E5"}  # observed behavior/acceptance/payment; E4- is counter behavior


_PLAN_STRENGTH_WITH_LEADS = _PLAN_STRENGTH_OBSERVED | {"E1"}


def _plan_strength_level(record: dict[str, Any]) -> str:
    return str(record.get("evidence_level") or "").strip().upper()


def _plan_strength_families(records: list[dict[str, Any]]) -> set:
    families: set = set()
    for record in records:
        families.add(str(record.get("source_family") or "").strip() or "未记录")
    return families


def _plan_observed_levels(node_name: str | None = None) -> set:
    """Which levels count as observed behavior for a node's strength marker.

    Business strength must come from commercial/paid behavior (E4+/E5), never
    from counter-evidence that happens to be E1/E2. Feature/product strength
    must come from acceptance (E3+), not from complaints about substitutes.
    """
    if node_name == "business":
        return {"E4+", "E5"}
    if node_name in {"feature", "product"}:
        return {"E3", "E4+", "E5"}
    return set(_PLAN_STRENGTH_OBSERVED)


def _plan_strength(records: list[dict[str, Any]], node_name: str | None = None) -> tuple:
    """Return (marker, label, why) for one node's cited records.

    ● 已观察到 — at least two observed-level records from at least two source
    families; family-name diversity does not prove statistical independence. The observed levels are node-aware:
    scene/user/pain/need accept E2+, feature/product require E3+, and business
    requires E4+/E5 (commercial evidence), so counter-evidence cannot make a
    commercial node look observed.
    ◐ 有线索 — some node-appropriate lead record exists but the ● bar is not met.
    ○ 假设 — no node-appropriate record at all; the statement is still a hypothesis.
    """
    observed_levels = _plan_observed_levels(node_name)
    lead_levels = observed_levels if node_name in {"business", "feature", "product"} else observed_levels | {"E1"}
    observed = [r for r in records if _plan_strength_level(r) in observed_levels]
    leads = [r for r in records if _plan_strength_level(r) in lead_levels]
    observed_families = _plan_strength_families(observed)
    if len(observed) >= 2 and len(observed_families) >= 2:
        return "●", "已观察到", f"多个来源族观察：{len(observed_families)} 个来源族 · 观察记录 {len(observed)} 条；相关性未证明独立"
    if leads:
        lead_families = _plan_strength_families(leads)
        if node_name == "business":
            return "◐", "有商业线索", f"商业线索 {len(leads)} 条 · {len(lead_families)} 个来源族（未达多个来源族观察；相关性未证明独立）"
        return "◐", "有线索", f"单案例或口头线索：线索记录 {len(leads)} 条 · {len(lead_families)} 个来源族（未达多个来源族观察；相关性未证明独立）"
    if node_name == "business":
        return "○", "假设（商业门未验证）", "尚无成交、付费或可核对的商业行为；商业判断仍待验证"
    return "○", "假设（待验证）", "尚无采集到的直接记录"


def _study_labels(study: dict[str, Any]) -> tuple[str, str]:
    """Best-effort human labels for a study without route.json.

    The bundled sample and imported studies may only carry raw domain/stage
    codes. Prefer the domain pack labels so the first line of a delivered plan
    never reads "产品类型：；阶段：".
    """
    domain = str(study.get("product_domain") or "")
    stage = str(study.get("lifecycle_stage") or "")
    domain_label, stage_label = domain, stage
    if domain:
        try:
            pack = load_pack(domain)
            domain_label = str(pack.get("label") or domain)
            stage_data = (pack.get("stages") or {}).get(stage) or {}
            stage_label = str(stage_data.get("label") or stage)
        except (OSError, ValueError, KeyError):
            pass
    return domain_label, stage_label


def _plan_time_span(records: list[dict[str, Any]]) -> str:
    stamps: list[str] = []
    for record in records:
        for field in ("source_time", "collected_at"):
            value = str(record.get(field) or "").strip()
            if value:
                stamps.append(value[:10])
    if not stamps:
        return ""
    return f"{min(stamps)}–{max(stamps)}"


def _plan_source_label(record: dict[str, Any]) -> str:
    family = str(record.get("source_family") or "").strip()
    family = PLAN_SOURCE_LABELS.get(family, family)
    source_ref = str(record.get("source_ref") or "").strip()
    if source_ref:
        return f"{family}（{source_ref[:40]}）" if family else source_ref[:40]
    return family or "未记录来源"


def _plan_basis(records: list[dict[str, Any]]) -> str:
    """Deterministic per-section data basis in business language."""
    if not records:
        return "数据基础：本节判断暂无采集数据支撑（来自导入材料或待验证假设）——这表示还没研究到，不是没有需求。"
    families: list[str] = []
    for record in records:
        family = str(record.get("source_family") or "未记录").strip() or "未记录"
        family = PLAN_SOURCE_LABELS.get(family, family)
        if family not in families:
            families.append(family)
    span = _plan_time_span(records)
    basis = f"数据基础：{len(records)} 条语料 · 来源：{'/'.join(families)}"
    if span:
        basis += f" · 时间：{span}"
    return basis


def _plan_quotes(
    records: list[dict[str, Any]],
    limit: int = 2,
    used: set[str] | None = None,
) -> list[str]:
    """Voices from the corpus in business-report style.

    Prefers verbatim excerpts (原话); falls back to the coded situation fields
    (典型情况) so the section stays concrete without faking a verbatim quote.
    ``used`` carries quote markers already rendered in earlier sections so the
    same voice is not repeated section after section.
    """
    quotes: list[str] = []
    seen: set[str] = set()
    for record in records:
        if len(quotes) >= limit:
            break
        excerpt = str(record.get("text_excerpt") or "").strip()
        kind = "原话"
        text = excerpt
        if len(text) < 8:
            text = str(record.get("friction_cost") or record.get("scene_trigger") or "").strip()
            kind = "典型情况"
        if len(text) < 8:
            continue
        marker = text[:40]
        if marker in seen:
            continue
        if used is not None and marker in used:
            continue
        seen.add(marker)
        if used is not None:
            used.add(marker)
        when = str(record.get("source_time") or record.get("collected_at") or "").strip()
        suffix = f"，{when}" if when else ""
        if kind == "原话":
            quotes.append(f'> {kind}｜“{text}” —— {_plan_source_label(record)}{suffix}')
        else:
            quotes.append(f"> {kind}｜{text} —— {_plan_source_label(record)}{suffix}")
    return quotes


def _plan_node_records(node: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record_id in node.get("evidence_ids", []) if isinstance(node.get("evidence_ids"), list) else []:
        record = by_id.get(str(record_id))
        if record is not None and str(record_id) not in seen:
            records.append(record)
            seen.add(str(record_id))
    return records


def _plan_section(
    title: str,
    node: dict[str, Any] | None,
    by_id: dict[str, dict[str, Any]],
    field_rows: list[tuple[str, Any]],
    quote_limit: int = 2,
    extra_lines: list[str] | None = None,
    used_quotes: set[str] | None = None,
    qualification: dict[str, Any] | None = None,
) -> list[str]:
    lines: list[str] = [f"## {title}", ""]
    if not isinstance(node, dict) or not node:
        lines.extend(["七节点推理中该环节尚未填写；补齐后再进入本节。", ""])
        return lines
    records = _plan_node_records(node, by_id)
    node_key = {"2": "scene", "3": "user", "4": "pain", "5": "need",
                "6": "feature", "7": "product", "8": "business"}.get(title.split(".")[0].strip())
    marker, _, _ = _plan_strength(records, node_key)
    statement = _gap_or_value(
        node.get("statement"),
        "本节判断不完整，无法据此决策",
        "补写该环节的一句话结论",
        compact=True,
    )
    lines.extend([f"**{PLAN_STRENGTH_WORDS.get(marker, marker)}｜{statement}**", ""])
    for label, value in field_rows:
        if value is None:
            continue
        if isinstance(value, list):
            if not value:
                continue
            rendered = "；".join(
                str(item.get("definition") or item.get("criteria") or item) if isinstance(item, dict) else str(item)
                for item in value
            )
        else:
            rendered = str(value)
        if rendered.strip():
            lines.append(f"- {label}：{rendered}")
    if extra_lines:
        lines.extend(extra_lines)
    why = node.get("rationale")
    if why:
        lines.append(f"- 为什么这么判断：{why}")
    lines.append("")
    quotes = _plan_quotes(records, limit=quote_limit, used=used_quotes)
    if quotes:
        lines.append("来自语料的声音：")
        lines.extend(quotes)
    lines.append("")
    return lines


PLAN_STRENGTH_WORDS = {
    "●": "已观察到",
    "◐": "有线索",
    "○": "仍是假设",
}


PLAN_STATUS_LABELS = {
    "draft": "草稿",
    "hypothesis": "假设（还没有采集数据）",
    "needs-validation": "待验证（有线索，证据还不够下结论）",
    "validated": "已验证（证据达到结构门槛，仍需人工复核）",
    "decided": "已定（记录的是选择，不等于已经验证）",
    "rejected": "已否决",
    "deprioritized": "暂缓",
}


MONEY_RE = (
    r"(?:[$€£¥]\s?\d[\d,.]*"
    r"|\d[\d,.]*\s?(?:美元|USD|EUR|欧元|万元|万|%|倍)"
    r"|\d[\d,.]*\s?(?:per month|/month|a month|an hour|/hour|per hour))"
)


def _plan_node_metrics(records: list[dict[str, Any]]) -> str:
    """数据读出：把该环节引用的记录变成一句可读的数量事实。"""
    if not records:
        return ""
    total = len(records)
    observed = sum(1 for record in records if str(record.get("evidence_level") or "") in {"E2", "E3", "E4+", "E5"})
    families = {str(record.get("source_family") or "") for record in records if record.get("source_family")}
    money = sum(1 for record in records if re.search(MONEY_RE, str(record.get("text_excerpt") or ""), re.I))
    parts = [f"{total} 条中有 {observed} 条是观察级记录（做过、接受或付过钱）"]
    if families:
        parts.append(f"来自 {len(families)} 个来源族（相关性未证明独立）")
    if money:
        parts.append(f"{money} 条带金额或比例")
    return "数据读出：" + "，".join(parts) + "。"


def _plan_money_evidence(records: list[dict[str, Any]], limit: int = 5) -> list[str]:
    """把带金额或比例的原文摘成短句，供商业与 GTM 一节引用。"""
    snippets: list[str] = []
    seen: set[str] = set()
    for record in records:
        text = str(record.get("text_excerpt") or "").replace("\n", " ")
        match = re.search(MONEY_RE, text, re.I)
        if not match:
            continue
        start = max(0, match.start() - 50)
        end = min(len(text), match.end() + 50)
        snippet = re.sub(r"\s+", " ", text[start:end]).strip()
        if start > 0:
            cut = snippet.find(" ")
            if 0 <= cut < 40:
                snippet = "…" + snippet[cut + 1:]
        if end < len(text):
            cut = snippet.rfind(" ")
            if cut > len(snippet) - 40:
                snippet = snippet[:cut] + "…"
        snippet = snippet.strip(" ,.;:—-，。；：")
        key = re.sub(r"[^0-9a-zA-Z]", "", snippet)[:60]
        if key in seen:
            continue
        seen.add(key)
        snippets.append(snippet)
        if len(snippets) >= limit:
            break
    if not snippets:
        return []
    lines = ["**金额与比例线索**", ""]
    for snippet in snippets:
        lines.append(f"- {snippet}")
    lines.append("")
    return lines


def _plan_narrative(chain: dict[str, Any]) -> list[str]:
    """推理主线：用短字段把七段串成一段业务叙述，不引入新事实。"""
    nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}

    def node(name: str) -> dict[str, Any]:
        value = nodes.get(name, {})
        return value if isinstance(value, dict) else {}

    def text(value: Any, limit: int = 80) -> str:
        cleaned = re.sub(r"\s+", " ", str(value or "")).strip().rstrip("。；，")
        # Scaffold placeholders are not facts; drop them instead of narrating them.
        if cleaned in {"待填写", "待确认", "tbd", "todo"} or cleaned.startswith(("待填写", "待确认", "tbd:", "todo:")):
            return ""
        return cleaned[:limit]

    scene = node("scene")
    user = node("user")
    pain = node("pain")
    need = node("need")
    feature = node("feature")
    product = node("product")
    business = node("business")
    capabilities = feature.get("capabilities") if isinstance(feature.get("capabilities"), list) else []
    capability = capabilities[0] if capabilities and isinstance(capabilities[0], dict) else {}

    trigger = text(scene.get("trigger")) or text(scene.get("statement"))
    role = text(user.get("role")) or text(user.get("statement"))
    substitute = text(pain.get("current_substitute"), 100)
    friction = text(pain.get("friction_cost"), 100)
    want = text(need.get("desired_outcome")) or text(need.get("statement"))
    name = text(capability.get("name"), 30)
    what = text(capability.get("what"), 100)
    solves = text(capability.get("solves"), 100)
    form = text(product.get("form"), 60)
    revenue = text(business.get("revenue_model"), 60)
    payer = text(business.get("payer"), 40)

    if not any((trigger, role, substitute, friction, want, name, form, revenue)):
        return []
    middle = ""
    if substitute:
        middle = f"现在靠{substitute}"
        if friction:
            middle += f"，代价是{friction}"
    elif friction:
        middle = f"眼下{friction}"
    opening = "，".join(part for part in (f"在{trigger}" if trigger else "", role, middle) if part)
    sentence = f"{opening}。" if opening else ""
    if want:
        sentence += f"他们要的是{want}。"
    if name:
        sentence += f"对应的能力是{name}"
        sentence += f"：{what}。" if what else "。"
        if solves:
            sentence += f"它能成立，是因为{solves}。"
    if form:
        sentence += f"落到产品上，是{form}。"
    if revenue:
        sentence += f"商业上{revenue}"
        sentence += f"，付费者是{payer}。" if payer else "。"
    return ["**推理主线**：" + sentence, ""]


def _plan_chain_records(chain: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Unique records a chain cites across its seven nodes, in node order."""
    nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
    ordered: list[dict[str, Any]] = []
    seen: set[str] = set()
    for node_name in REASONING_NODES:
        node = nodes.get(node_name, {})
        if not isinstance(node, dict):
            continue
        for record in _plan_node_records(node, by_id):
            record_id = str(record.get("record_id"))
            if record_id not in seen:
                seen.add(record_id)
                ordered.append(record)
    return ordered


GENERIC_PLAN_RATIONALES = (
    "该能力只是改变任务结果的一项候选机制",
    "只有能力能形成边界清晰、可交付和可验收的组合时",
)


def _plan_specific_rationale(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if any(text.startswith(prefix) for prefix in GENERIC_PLAN_RATIONALES):
        return ""
    return text


def _plan_conclusion_items(chain: dict[str, Any], chain_records: list[dict[str, Any]]) -> list[str]:
    nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
    business = nodes.get("business", {}) if isinstance(nodes.get("business"), dict) else {}
    product = nodes.get("product", {}) if isinstance(nodes.get("product"), dict) else {}
    feature = nodes.get("feature", {}) if isinstance(nodes.get("feature"), dict) else {}
    gate = business.get("gate", {}) if isinstance(business.get("gate"), dict) else {}
    items: list[str] = []
    families = {str(record.get("source_family") or "") for record in chain_records if record.get("source_family")}
    if chain_records:
        basis = f"{len(chain_records)} 条可核对记录 · {len(families)} 类来源"
        items.append(f"- **依据**：{basis}")
    what = str(feature.get("statement") or product.get("statement") or "").strip()
    if what:
        items.append(f"- **先做哪一段**：{what}")
    feature_why = _plan_specific_rationale(feature.get("rationale"))
    if feature_why:
        items.append(f"- **为什么是这段特性**：{feature_why}")
    product_why = _plan_specific_rationale(product.get("rationale"))
    if product_why:
        items.append(f"- **为什么是这个形态**：{product_why}")
    segment = str(business.get("target_segment") or "").strip()
    payer = str(business.get("payer") or "").strip()
    if segment or payer:
        items.append(f"- **先卖给谁**：{segment or '未提供目标人群'}" + (f"（付费者：{payer}）" if payer else ""))
    revenue = str(business.get("revenue_model") or "").strip()
    pricing = str(business.get("pricing_hypothesis") or "").strip()
    if revenue or pricing:
        items.append(f"- **怎么收钱**：{revenue or '未提供收钱方式'}" + (f"；定价方向：{pricing}" if pricing else ""))
    next_test = str(chain.get("next_test") or "").strip()
    if next_test:
        items.append(f"- **30 天内怎么验证**：{next_test}")
    gate_decision = str(gate.get("decision") or "").strip()
    if gate_decision and gate_decision.lower() not in set(PLAN_STATUS_LABELS) | {"open", "unknown"}:
        items.append(f"- **什么算过关**：{gate_decision}")
    failure = str(chain.get("failure_condition") or "").strip()
    if failure:
        items.append(f"- **什么算失败**：{failure}")
    non_goals = product.get("non_goals") or ""
    if isinstance(non_goals, list):
        non_goals_text = "；".join(str(item) for item in non_goals if str(item).strip())
    else:
        non_goals_text = str(non_goals).strip()
    if non_goals_text:
        items.append("- **明确不做**：" + non_goals_text)
    return items


PLAN_SOURCE_LABELS = {
    "hackernews": "Hacker News",
    "reddit_arctic_shift": "Reddit（历史归档）",
    "reddit": "Reddit",
    "stackexchange": "Stack Exchange",
}


PLAN_ROLE_LABELS = {
    "open_scene": "场景与问题自述",
    "direct_solution": "解法使用与接受",
    "substitute_rejector": "替代、放弃与拒绝",
    "post_purchase_support": "已购后的使用与维护",
    "control": "对照与不认同",
}
