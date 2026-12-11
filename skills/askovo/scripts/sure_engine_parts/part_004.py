# Source fragment 5 of sure_engine.py; executed by the facade.
from __future__ import annotations

def qualify_evidence(record: dict[str, Any]) -> dict[str, Any]:
    """对单条 evidence 记录派生三条正交资格属性（只读，不修改记录）。

    返回 measurement_integrity / behavior_kind / claim_eligibility，以及
    needs_requalification（跨维度冲突，例如注意力指标被标 E5——只标记，
    不改写 evidence_level）与 review_required（高风险关联需人工审核）。
    """
    measurement_integrity = _derive_measurement_integrity(record)
    behavior_kind = _derive_behavior_kind(record)
    claim_eligibility, review_required = _derive_claim_eligibility(measurement_integrity, behavior_kind)
    reasons: list[str] = []
    needs_requalification = False
    level = str(record.get("evidence_level") or "").strip().upper()
    if level == "E5" and claim_eligibility != "commercial":
        needs_requalification = True
        reasons.append(
            f"E5 要求已完成商业/持续使用行为，但该记录资格为 {claim_eligibility}"
            f"（{measurement_integrity} / {behavior_kind}）；原值保留，需人工重审"
        )
    explicit_eligibility = str(record.get("claim_eligibility") or "").strip().lower()
    if explicit_eligibility and explicit_eligibility in CLAIM_ELIGIBILITY_VALUES and explicit_eligibility != claim_eligibility:
        needs_requalification = True
        reasons.append(
            f"记录自带 claim_eligibility={explicit_eligibility} 与派生值 {claim_eligibility} 不一致；以派生规则为准，需人工重审"
        )
    if review_required:
        reasons.append("高风险关联（商业行为 × 来源不可核实）：不授予商业资格，需人工审核")
    return {
        "measurement_integrity": measurement_integrity,
        "behavior_kind": behavior_kind,
        "claim_eligibility": claim_eligibility,
        "needs_requalification": needs_requalification,
        "review_required": review_required,
        "reasons": reasons,
    }
def _source_identity_key(record: dict[str, Any]) -> str:
    """同一外部来源的稳定标识：source_url 优先，退化到采集运行号+来源引用。"""
    url = " ".join(str(record.get("source_url") or "").strip().casefold().split())
    if url:
        return f"url:{url}"
    run_id = str(record.get("collection_run_id") or "").strip()
    source_ref = str(record.get("source_ref") or "").strip()
    if run_id or source_ref:
        return f"ref:{run_id}|{source_ref}"
    return f"record:{str(record.get('record_id') or record.get('normalized_text_hash') or id(record))}"
def independent_source_count(records: list[dict[str, Any]]) -> int:
    """独立来源数：按来源标识去重。同一来源复制 N 条只算一个来源。"""
    return len({_source_identity_key(record) for record in records})
def evidence_qualification(records: list[dict[str, Any]]) -> dict[str, Any]:
    """批量资格投影：逐条三属性 + 汇总计数 + 冲突清单 + 独立来源数。"""
    per_record: dict[str, dict[str, Any]] = {}
    integrity_counts: dict[str, int] = {}
    kind_counts: dict[str, int] = {}
    eligibility_counts: dict[str, int] = {}
    needs_requalification: list[str] = []
    review_required: list[str] = []
    for record in records:
        record_id = str(record.get("record_id") or "<unknown>")
        info = qualify_evidence(record)
        per_record[record_id] = info
        integrity_counts[info["measurement_integrity"]] = integrity_counts.get(info["measurement_integrity"], 0) + 1
        kind_counts[info["behavior_kind"]] = kind_counts.get(info["behavior_kind"], 0) + 1
        eligibility_counts[info["claim_eligibility"]] = eligibility_counts.get(info["claim_eligibility"], 0) + 1
        if info["needs_requalification"]:
            needs_requalification.append(record_id)
        if info["review_required"]:
            review_required.append(record_id)
    return {
        "records": per_record,
        "counts": {
            "measurement_integrity": dict(sorted(integrity_counts.items())),
            "behavior_kind": dict(sorted(kind_counts.items())),
            "claim_eligibility": dict(sorted(eligibility_counts.items())),
        },
        "needs_requalification": needs_requalification,
        "review_required": review_required,
        "independent_sources": independent_source_count(records),
        "records_total": len(records),
    }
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
PLAN_NODE_STATUS_LABELS = {
    "hypothesis": "假设",
    "needs-validation": "待验证",
    "validated": "已验证",
    "rejected": "已否决",
    "deprioritized": "已降级",
}
PLAN_AUDIT_STATUS_LABELS = {
    "pass": "通过",
    "fail": "未通过",
    "not_run": "未运行",
}
def _plan_conclusion_gate(
    chain: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Decide whether a chain may render a formal conclusion.

    A formal conclusion needs a validated business node, at least one
    qualified E4+/E5 commercial record bound to it, and a chain context_key.
    A hand-edited ``validated`` status without commercial evidence stays a
    gap: status is a claim, not evidence. The full-audit requirement is
    applied by the caller because it is per delivery, not per chain.
    """
    nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
    business = nodes.get("business", {}) if isinstance(nodes.get("business"), dict) else {}
    feature = nodes.get("feature", {}) if isinstance(nodes.get("feature"), dict) else {}
    product = nodes.get("product", {}) if isinstance(nodes.get("product"), dict) else {}
    business_status = str(business.get("status") or "未设置").strip()
    business_records = _plan_node_records(business, by_id)
    commercial_records = [
        record for record in business_records
        if is_qualified_evidence(record)
        and str(record.get("evidence_level") or "") in COMMERCIAL_EVIDENCE_LEVELS
    ]
    gaps: list[str] = []
    if business_status != "validated":
        status_label = PLAN_NODE_STATUS_LABELS.get(business_status, business_status)
        gaps.append(f"商业环节仍处于「{status_label}」状态，未完成验证")
    if not commercial_records:
        bound = f"当前绑定 {len(business_records)} 条记录" if business_records else "当前没有绑定证据"
        gaps.append(f"商业环节缺少合格的商业证据（成交、付费或可核对的商业行为）；{bound}")
    if not str(chain.get("context_key") or "").strip():
        gaps.append("链缺少研究情境标识，无法把商业证据限定在同一研究情境")

    chain_records = _plan_chain_records(chain, by_id)
    families = {
        str(record.get("source_family") or "")
        for record in chain_records
        if record.get("source_family")
    }
    direction = str(feature.get("statement") or product.get("statement") or "").strip()
    support_parts: list[str] = []
    if chain_records:
        support_parts.append(f"{len(chain_records)} 条可核对记录、{len(families)} 类来源")
    if commercial_records:
        support_parts.append(f"其中商业证据 {len(commercial_records)} 条（成交、付费或可核对的商业行为）")
    if direction and chain_records:
        support_parts.append(f"能支持“{direction}”这一产品方向")
    if not support_parts:
        support = "当前没有绑定任何证据，只能把这条链当作待验证的产品假设"
    elif chain_records:
        support = "；".join(support_parts) + "；这些记录不证明成交、定价、市场规模或因果"
    else:
        support = "；".join(support_parts) + "；这只是待验证的产品假设"
    return {
        "qualified": not gaps,
        "support": support,
        "gaps": gaps,
        "business_status": business_status,
        "commercial_count": len(commercial_records),
    }
def _plan_conclusion_next_step(
    chain: dict[str, Any],
    study: dict[str, Any] | None,
    gate: dict[str, Any],
) -> str:
    study_ref = str((study or {}).get("study_id") or "<study>")
    chain_id = str(chain.get("id") or "").strip()
    chain_arg = f" --chain {chain_id}" if chain_id else ""
    commands: list[str] = []
    if not gate["commercial_count"]:
        commands.append(
            "先补充并注册商业证据（成交、付费或可核对的商业行为），再运行 "
            f"`askovo chain-node {study_ref} bind-evidence --node business --evidence <证据ID>{chain_arg}`"
        )
    if gate["business_status"] != "validated":
        commands.append(
            "完成人工语义复核后运行 "
            f"`askovo chain-node {study_ref} set --node business --status validated{chain_arg}`"
        )
    if not str(chain.get("context_key") or "").strip():
        commands.append("在 04-findings/product-reasoning.json 补齐与关联需求判断一致的研究情境标识")
    commands.append(f"最后运行 `askovo check {study_ref} --stage full`；审计通过前不输出正式结论")
    return "；".join(commands) + "。"
def _plan_conclusion_verdict(
    chain: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
    audit_status: str,
    study: dict[str, Any] | None,
) -> list[str]:
    """Render one status line, not a per-chain disclaimer block.

    The detailed gaps stay in the final boundary block and the method archive;
    the reader sees the conclusion or its verification state, then the action.
    """
    business = (chain.get("nodes") or {}).get("business", {})
    gate = _plan_conclusion_gate(chain, by_id)
    if gate["qualified"] and audit_status == "pass":
        return [f"**结论：{business.get('statement')}**", ""]
    status = str((business or {}).get("status") or "").strip()
    if gate["qualified"]:
        label = "待验证（完整检查未通过）"
    elif status == "validated":
        label = "待验证（缺少商业证据）"
    elif status in {"hypothesis", "draft"}:
        label = "假设（待验证）"
    elif status == "needs-validation":
        label = "待验证（有线索）"
    else:
        label = PLAN_STATUS_LABELS.get(status, status or "待确认")
    return [f"**判断：{label}**", ""]
def _plan_conclusion_lines(
    chains: list[dict[str, Any]],
    records: list[dict[str, Any]] | None = None,
    by_id: dict[str, dict[str, Any]] | None = None,
    audit_status: str = "not_run",
    study: dict[str, Any] | None = None,
) -> list[str]:
    """把七段推理收成可执行的决定：做什么、卖给谁、怎么收钱、先验证什么。

    纯投影：只读链上的 product / business 节点与 next_test、failure_condition，
    不产生新判断，也不引入证据编码。多链时先给比较表，再逐链给结论，避免
    只渲染第一条主链、把其他候选链的结论丢掉。正式结论需 business 节点
    validated、绑定合格的 E4+/E5 商业证据，且 full audit 通过；否则输出
    “当前判断 + 缺口 + 下一步补证动作”，不把假设写成结论。
    """
    by_id = by_id or {}
    entries: list[tuple[dict[str, Any], list[dict[str, Any]], list[str]]] = []
    for chain in chains:
        nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
        business = nodes.get("business", {}) if isinstance(nodes.get("business"), dict) else {}
        statement = str(business.get("statement") or "").strip()
        if not statement:
            continue
        chain_records = _plan_chain_records(chain, by_id) if by_id else list(records or [])
        items = _plan_conclusion_items(chain, chain_records)
        if items:
            entries.append((chain, chain_records, items))
    if not entries:
        return []

    if len(entries) == 1:
        chain, _, items = entries[0]
        return [
            "## 0. 结论与推进建议", "",
            *_plan_conclusion_verdict(chain, by_id, audit_status, study),
            *_plan_narrative(chain),
            *items,
            "",
        ]

    lines: list[str] = [
        "## 0. 多链结论与推进建议", "",
        "| 链路 | 状态 | 先做哪一段 | 下一步验证 | 失败线 | 优先级判断 |",
        "|---|---|---|---|---|---|",
    ]
    for chain, chain_records, _ in entries:
        nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
        feature = nodes.get("feature", {}) if isinstance(nodes.get("feature"), dict) else {}
        product = nodes.get("product", {}) if isinstance(nodes.get("product"), dict) else {}
        priority = str((chain.get("prioritization") or {}).get("rationale") or "未排序").replace("|", "\\|")
        what = _gap_or_value(
            feature.get("statement") or product.get("statement"),
            "无法判断这条链先做什么",
            "补写特性或产品主张",
            compact=True,
        ).replace("|", "\\|")
        next_test = _gap_or_value(
            chain.get("next_test"), "无法安排下一步验证", "补写下一步验证", compact=True
        ).replace("|", "\\|")
        failure = _gap_or_value(
            chain.get("failure_condition"), "无法判断何时止损", "补写失败线", compact=True
        ).replace("|", "\\|")
        status = PLAN_NODE_STATUS_LABELS.get(str(chain.get("status") or ""), "未记录")
        chain_id = str(chain.get("id") or "PR?")
        title_safe = str(chain.get("title") or "").replace("|", "\\|")
        lines.append(
            f"| `{chain_id}` {title_safe} | {status} "
            f"| {what} | {next_test} | {failure} | {priority} |"
        )
    lines.append("")
    for chain, _, items in entries:
        lines.extend([
            f"### 结论 · {chain.get('id', 'PR?')} · {chain.get('title', '未命名主线')}", "",
            *_plan_conclusion_verdict(chain, by_id, audit_status, study),
            *items,
            "",
        ])
    return lines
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
def _capture_provenance_lines(records: list[dict[str, Any]], heading: str = "###") -> list[str]:
    """Project reviewed capture back-links without rendering OCR as a conclusion."""
    captures = [record for record in records
                if str(record.get("source_family") or "") == "capture"]
    if not captures:
        return []

    def cell(value: Any) -> str:
        return str(value or "").replace("|", "\\|").replace("\n", " ").strip()

    lines = [
        f"{heading} 审核导入材料：来源回链", "",
        "| 证据 | 人工审核 | 来源 URL | Capture / 截图 | 来源哈希 |",
        "|---|---|---|---|---|",
    ]
    for record in captures:
        capture_ref = str(record.get("source_ref") or "")
        screenshot_ref = str(record.get("capture_screenshot_ref") or "")
        hashes = (
            f"page={record.get('capture_text_sha256') or '未记录'}; "
            f"OCR={record.get('capture_ocr_text_sha256') or '未记录'}; "
            f"screenshot={record.get('capture_screenshot_sha256') or '未记录'}"
        )
        review = f"{record.get('reviewed_by') or '未记录'} / {record.get('reviewed_at') or '未记录'}"
        source_links = f"capture: `{capture_ref}`; screenshot: `{screenshot_ref}`"
        lines.append(
            f"| `{cell(record.get('record_id'))}` | {cell(review)} | {cell(record.get('source_url'))} "
            f"| {cell(source_links)} | {cell(hashes)} |"
        )
    lines.extend([
        "",
        "这些回链只证明哪份候选经谁审核进入证据；OCR 文本不自动成为需求、七节点或做/缓做/不做结论。",
        "",
    ])
    return lines
def _plan_corpus_profile(records: list[dict[str, Any]]) -> list[str]:
    """语料画像：来源、年份、用途三类分布，只描述“看了多少”，不推人群比例。"""
    if not records:
        return []
    families: dict[str, int] = {}
    years: dict[str, int] = {}
    roles: dict[str, int] = {}
    for record in records:
        family = str(record.get("source_family") or "").strip() or "未记录"
        family = PLAN_SOURCE_LABELS.get(family, family)
        families[family] = families.get(family, 0) + 1
        year = _record_time(record)[:4]
        if year.isdigit():
            years[year] = years.get(year, 0) + 1
        role = str(record.get("corpus_role") or "").strip()
        label = PLAN_ROLE_LABELS.get(role, "其他")
        roles[label] = roles.get(label, 0) + 1
    lines: list[str] = ["### 语料画像", ""]
    lines.append("- 来源构成：" + " · ".join(f"{name} {count} 条" for name, count in sorted(families.items(), key=lambda item: -item[1])))
    if years:
        lines.append("- 年份分布：" + " · ".join(f"{year} 年 {count} 条" for year, count in sorted(years.items())))
    lines.append("- 用途构成：" + " · ".join(f"{label} {count} 条" for label, count in sorted(roles.items(), key=lambda item: -item[1])))
    lines.append("")
    return lines
def _plan_capability_lines(feature: dict[str, Any]) -> list[str]:
    """逐条特性：每个能力做什么、为什么能解决对应痛点、依据是什么。"""
    capabilities = feature.get("capabilities")
    if not isinstance(capabilities, list) or not capabilities:
        return []
    lines: list[str] = ["", "**逐条特性**", ""]
    for capability in capabilities:
        if not isinstance(capability, dict):
            continue
        name = str(capability.get("name") or "").strip()
        what = str(capability.get("what") or "").strip()
        solves = str(capability.get("solves") or "").strip()
        proof = str(capability.get("proof") or "").strip()
        if not name:
            continue
        text = f"- **{name}**：{what}" if what else f"- **{name}**"
        if what and not what.endswith(("。", "；", "！", "？")):
            text += "。"
        if solves:
            text += f"为什么能解决：{solves}"
            if not solves.endswith(("。", "；", "！", "？")):
                text += "。"
        if proof:
            text += f"（依据：{proof}）"
        lines.append(text)
    lines.append("")
    return lines if len(lines) > 2 else []
def _plan_gap_lines(chains: list[dict[str, Any]]) -> list[str]:
    """Aggregate repeated research gaps once, in the method archive."""
    grouped: dict[str, list[str]] = {}
    for chain in chains:
        chain_id = str(chain.get("id") or "PR?")
        gaps = chain.get("gaps", [])
        if not isinstance(gaps, list):
            continue
        for gap in gaps:
            text = str(gap).strip()
            if text:
                grouped.setdefault(text, []).append(chain_id)
    if not grouped:
        return []
    lines = ["### 研究缺口（按链）", ""]
    for text, ids in grouped.items():
        lines.append(f"- {'、'.join(ids)}：{text}")
    lines.append("")
    return lines
def _plan_boundary_lines(
    chains: list[dict[str, Any]],
    records: list[dict[str, Any]],
    by_id: dict[str, dict[str, Any]],
    audit_status: str,
) -> list[str]:
    """One compact risk note at the end; the body carries the argument."""
    total = len(chains)
    validated = needs = hypothesis = 0
    for chain in chains:
        nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
        business = nodes.get("business", {}) if isinstance(nodes.get("business"), dict) else {}
        status = str(business.get("status") or chain.get("status") or "hypothesis")
        if _plan_conclusion_gate(chain, by_id)["qualified"]:
            validated += 1
        elif status in {"needs-validation", "decided"}:
            needs += 1
        else:
            hypothesis += 1
    audit_label = PLAN_AUDIT_STATUS_LABELS.get(audit_status or "not_run", audit_status or "未运行")
    if total:
        first = (f"- {total} 条链中 {validated} 条完成商业验证；"
                 f"{needs} 条待验证、{hypothesis} 条仍是假设，未验证方向不写成产品承诺。")
    else:
        first = "- 尚未建立业务链；本方案不把研究假设写成产品承诺。"
    return [
        "## 证据边界",
        "",
        first,
        "- 记录数不是用户数，市场规模不是订单，报价不是成交，样机指标不是客户验收；每一层分别设停止条件。",
        f"- 各链停止条件见第 9 节；完整检查：{audit_label}，证据等级与缺口见附录。",
    ]
def _plan_lines(
    study: dict[str, Any],
    reasoning: dict[str, Any] | None,
    evidence: dict[str, Any],
    audit_status: str = "not_run",
) -> list[str]:
    """业务方案 Business Plan：同一条七节点推理链的业务用户视图。

    正文只使用业务语言：每个环节给一句话结论与业务字段，判断的支撑以
    “数据基础”（来源/语料量/时间窗）与“用户之声”（原话引语）呈现；
    证据分级与状态枚举只进入文末的研究方法档案。本函数是纯投影：
    全部内容来自 study.json / 04-findings / 02-data，不产生新事实。
    """
    route = study.get("route") or {}
    decision = study.get("decision") or {}
    records = evidence.get("records", [])
    by_id = {str(record.get("record_id")): record for record in records}
    chains = reasoning.get("chains", []) if isinstance(reasoning, dict) else []
    chains = [chain for chain in chains if isinstance(chain, dict)]
    qualification = evidence.get("qualification") if isinstance(evidence.get("qualification"), dict) else {}
    lines: list[str] = [
        f"# 业务方案 Business Plan：{study.get('title', '')}",
        "",
        f"> 状态：草稿（未签收）｜产品类型：{route.get('domain_label') or _study_labels(study)[0]}"
        f"｜阶段：{route.get('stage_label') or _study_labels(study)[1]}"
        f"｜完整检查：{PLAN_AUDIT_STATUS_LABELS.get(audit_status, audit_status)}。",
        "",
    ]

    conclusion = _plan_conclusion_lines(chains, records, by_id, audit_status, study)
    if conclusion:
        lines.extend(conclusion)

    # ── 1. 方案导读 ────────────────────────────────────────────
    lines.extend(["## 1. 方案导读", ""])
    lines.append(
        f"- 研究问题：{_gap_or_value(decision.get('question') or study.get('title'), '读者不知道这份方案回答什么', '补写决策问题或给研究命名', compact=True)}"
    )
    lines.append(
        f"- 负责人：{_gap_or_value(decision.get('owner'), '无法确定谁对结论负责', '补写决策负责人', compact=True)}；"
        f"截止：{_gap_or_value(decision.get('deadline'), '无法判断什么时候必须拍板', '补写截止时间', compact=True)}"
    )
    lines.append("")
    if not chains:
        lines.extend([
            "尚未建立七节点推理（场景 → 用户 → 痛点 → 需求 → 特性 → 产品 → 商业）。"
            "先用 `askovo do` 建立研究框架并采集数据，再输出业务方案。",
            "",
        ])
    for chain in chains[:1]:
        nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
        lines.append(f"**{chain.get('id', 'PR?')} · {chain.get('title', '未命名主线')}**")
        lines.append("")
        lines.append("| 环节 | 结论（一句话） |")
        lines.append("|---|---|")
        for node_name in REASONING_NODES:
            node = nodes.get(node_name, {})
            if not isinstance(node, dict):
                continue
            node_records = _plan_node_records(node, by_id)
            node_marker, _, _ = _plan_strength(node_records, node_name)
            node_marker = PLAN_STRENGTH_WORDS.get(node_marker, node_marker)
            statement = _gap_or_value(
                node.get("statement"),
                "本节判断不完整，无法据此决策",
                "补写该环节的一句话结论",
                compact=True,
            ).replace("|", "\\|")
            lines.append(
                f"| {REASONING_NODE_LABELS.get(node_name, node_name)} | {node_marker} {statement} |"
            )
        lines.append("")

    profile = _plan_corpus_profile(records)
    if profile:
        lines.extend(profile)
    if len(chains) > 1:
        lines.extend([
            "> 多链说明：第 2–8 节只展开优先级最高的一条主线；其余候选链路的状态、下一步与失败线见第 0 节比较表和第 9 节，完整七环节见决策包。",
            "",
        ])

    # ── 2–8. 七节点正文（逐链展开，业务语言） ──────────────────
    detail_chains = chains if len(chains) == 1 else chains[:1]
    for index, chain in enumerate(detail_chains, start=1):
        nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
        chain_records: list[dict[str, Any]] = []
        chain_seen: set[str] = set()
        # One voice per document: quotes already shown in an earlier section
        # are not repeated by a later section citing the same records.
        used_quotes: set[str] = set()
        for node_name in REASONING_NODES:
            candidate = nodes.get(node_name, {})
            if not isinstance(candidate, dict):
                continue
            for record in _plan_node_records(candidate, by_id):
                record_id = str(record.get("record_id"))
                if record_id not in chain_seen:
                    chain_seen.add(record_id)
                    chain_records.append(record)
        if len(chains) > 1:
            lines.extend([f"### 方案主线 {index}：{chain.get('title', '未命名主线')}", ""])
        scene = nodes.get("scene", {}) if isinstance(nodes.get("scene"), dict) else {}
        lines.extend(_plan_section("2. 目标场景：哪些场景值得做", scene, by_id, [
            ("什么时候发生（触发）", scene.get("trigger")),
            ("在什么环境下", scene.get("environment")),
            ("用户当时在做什么（任务背景）", scene.get("task_context")),
        ], used_quotes=used_quotes, qualification=qualification))
        user = nodes.get("user", {}) if isinstance(nodes.get("user"), dict) else {}
        segments = []
        business_node = nodes.get("business", {}) if isinstance(nodes.get("business"), dict) else {}
        for segment in business_node.get("segments", []) if isinstance(business_node.get("segments"), list) else []:
            if isinstance(segment, dict):
                payer_text = _gap_or_value(
                    segment.get("payer"), "无法判断这一层谁掏钱", "补写这一层的付费者", compact=True
                )
                segments.append(f"{segment.get('id', '分层')}：{segment.get('criteria', '')}（付费者：{payer_text}）")
        lines.extend(_plan_section("3. 目标用户：谁有这个需求", user, by_id, [
            ("角色", user.get("role")),
            ("现状", user.get("state")),
            ("在决策中的角色", user.get("decision_role")),
            ("用户分层", segments or None),
        ], used_quotes=used_quotes, qualification=qualification))
        pain = nodes.get("pain", {}) if isinstance(nodes.get("pain"), dict) else {}
        lines.extend(_plan_section("4. 痛点：现在怎么办、痛在哪", pain, by_id, [
            ("现在的替代做法", pain.get("current_substitute")),
            ("代价", pain.get("friction_cost")),
            ("不解决的后果", pain.get("consequence")),
        ], used_quotes=used_quotes, qualification=qualification))
        need = nodes.get("need", {}) if isinstance(nodes.get("need"), dict) else {}
        lines.extend(_plan_section("5. 需求：他们要的到底是什么", need, by_id, [
            ("期望的结果", need.get("desired_outcome")),
            ("约束", need.get("constraints")),
            ("怎么衡量做好了", need.get("measure")),
        ], used_quotes=used_quotes, qualification=qualification))
        feature = nodes.get("feature", {}) if isinstance(nodes.get("feature"), dict) else {}
        lines.extend(_plan_section("6. 产品特性：哪些特性能满足", feature, by_id, [
            ("特性", feature.get("capability")),
            ("生效条件与验收", feature.get("acceptance_conditions")),
            ("考虑过的替代做法", feature.get("alternatives_considered")),
        ], quote_limit=1, used_quotes=used_quotes, extra_lines=_plan_capability_lines(feature),
            qualification=qualification))
        product = nodes.get("product", {}) if isinstance(nodes.get("product"), dict) else {}
        lines.extend(_plan_section("7. 产品形态：推演出的产品", product, by_id, [
            ("形态", product.get("form")),
            ("范围", product.get("scope")),
            ("明确不做", product.get("non_goals")),
            ("上线验收", product.get("acceptance_criteria")),
        ], quote_limit=0, qualification=qualification))
        gate = business_node.get("gate", {}) if isinstance(business_node.get("gate"), dict) else {}
        success_metrics = []
        for metric in business_node.get("success_metrics", []) if isinstance(business_node.get("success_metrics"), list) else []:
            if isinstance(metric, dict):
                success_metrics.append(
                    f"{metric.get('metric_id', '指标')}：{metric.get('definition', '')}"
                    f"（口径：{metric.get('numerator', '—')}/{metric.get('denominator', '—')}，"
                    f"窗口：{_gap_or_value(metric.get('window'), '无法判断指标统计哪段时间', '补写统计窗口', compact=True)}，"
                    f"护栏：{_gap_or_value(metric.get('guardrail'), '无法判断指标恶化时谁叫停', '补写护栏指标', compact=True)}）"
                )
        pricing_points = []
        for price in business_node.get("pricing", []) if isinstance(business_node.get("pricing"), list) else []:
            if isinstance(price, dict):
                parts = [
                    str(price.get(field))
                    for field in ("model", "amount", "currency", "unit", "term", "note")
                    if price.get(field) is not None and str(price.get(field)).strip()
                ]
                pricing_points.append("，".join(parts) if parts else "记录未含金额（见方法档案）")
            else:
                pricing_points.append(str(price))
        lines.extend(_plan_section("8. 商业与 GTM：怎么走向市场", business_node, by_id, [
            ("市场边界", business_node.get("market_definition")),
            ("区域与时间窗", f"{_gap_or_value(business_node.get('geographies'), '无法判断结论适用于哪些地区', '列出覆盖区域', compact=True)}；{_gap_or_value(business_node.get('time_window'), '无法判断数据对应哪段时间', '写明起止时间', compact=True)}"),
            ("目标人群", business_node.get("target_segment")),
            ("付费者", business_node.get("payer")),
            ("定位", business_node.get("positioning")),
            ("渠道", business_node.get("channels")),
            ("定价方向", business_node.get("pricing_hypothesis")),
            ("已验证的价格点", pricing_points or "待验证（尚无成交数据）"),
            ("成本结构", business_node.get("cost_drivers")),
            ("成功指标", success_metrics or None),
            ("资源门禁", f"{gate.get('stage', 'G0')}：{_gap_or_value(gate.get('decision'), '无法判断这一关怎么过', '补写门禁结论', compact=True)}（负责人：{_gap_or_value(gate.get('owner'), '无法确定谁对投入负责', '补写负责人', compact=True)}；复审条件：{_gap_or_value(gate.get('revisit_trigger'), '无法知道何时重新评审', '补写复审触发条件', compact=True)}）" if gate else None),
        ], quote_limit=0, extra_lines=_plan_money_evidence(chain_records), qualification=qualification))

    # ── 9. 风险与下一步 ────────────────────────────────────────
    lines.extend(["## 9. 风险与下一步", ""])
    for chain in chains:
        if len(chains) > 1:
            lines.append(f"**{chain.get('id', 'PR?')} · {chain.get('title', '')}**")
            lines.append("")
        alternatives = chain.get("alternative_explanations", [])
        if isinstance(alternatives, list) and alternatives:
            lines.append("换个角度怎么看（还没被排除的替代解释）：")
            for item in alternatives:
                lines.append(f"- {item}")
            lines.append("")
        counter_ids = chain.get("counter_evidence_ids", [])
        if isinstance(counter_ids, list) and counter_ids:
            lines.append("数据里已经亮红灯的方向（反面信号）：")
            for record_id in counter_ids:
                record = by_id.get(str(record_id))
                if record is None:
                    continue
                excerpt = str(record.get("text_excerpt") or record.get("evidence_basis") or "").strip()
                lines.append(f"- {_plan_source_label(record)}：{excerpt[:100]}")
            lines.append("")
        if chain.get("next_test"):
            lines.append(f"- 下一步最便宜、最能改变决策的验证：{chain.get('next_test')}")
        if chain.get("failure_condition"):
            lines.append(f"- 什么情况说明这个方向错了：{chain.get('failure_condition')}")
        lines.append("")
    if not chains:
        lines.append("（建立七节点推理后，本节给出替代解释、反面信号与下一步验证。）")
        lines.append("")

    # ── 附录：研究方法档案（引擎词汇只出现在这里） ─────────────
    lines.extend(["## 附录：研究方法档案", ""])
    family_counts: dict[str, int] = {}
    review_counts: dict[str, int] = {}
    level_counts: dict[str, int] = {}
    for record in records:
        family = str(record.get("source_family") or "未记录")
        family_counts[family] = family_counts.get(family, 0) + 1
        review = str(record.get("human_review_status") or "未记录")
        review_counts[review] = review_counts.get(review, 0) + 1
        level = str(record.get("evidence_level") or "unclassified")
        level_counts[level] = level_counts.get(level, 0) + 1
    lines.append("| 来源 | 条数 |")
    lines.append("|---|---|")
    for family in sorted(family_counts):
        lines.append(f"| {family} | {family_counts[family]} |")
    lines.append("")
    lines.append(f"- 样本量：{len(records)} 条语料；时间窗：{_plan_time_span(records) or '未记录'}")
    lines.append(f"- 证据等级分布：{json.dumps(level_counts, ensure_ascii=False)}；人工复核状态：{json.dumps(review_counts, ensure_ascii=False)}")
    lines.append("- 依据强度规则（确定性，从各环节引用记录计算，非人工指定）：已观察到 = 观察级记录（E2/E3/E4+/E5："
                 "行为、接受或付费）≥2 条且来自 ≥2 个来源族；有线索 = 存在 E1 及以上记录但未达「已观察到」；"
                 "仍是假设 = 无 E1 及以上记录。E4-（拒绝/退订等反向行为）计入反面信号，不计入强度。"
                 "多个来源族只表示 source_family 字符串不同，相关性未证明独立；强度是阅读辅助，不证明总体比例、市场规模或因果。")
    chain_states = "；".join(f"{chain.get('id', 'PR?')}={chain.get('status', '')}" for chain in chains) or "未建立"
    lines.append(f"- 各链状态（研究口径）：{chain_states}")
    lines.append(f"- 结构复核：{PLAN_AUDIT_STATUS_LABELS.get(audit_status, audit_status)}（`askovo check --stage full`）")
    prohibited = (study.get("scope") or {}).get("prohibited_inferences", [])
    if isinstance(prohibited, list) and prohibited:
        lines.append("- 本方案禁止的推断：")
        for item in prohibited:
            lines.append(f"  - {item}")
    lines.append("")
    lines.extend(_capture_provenance_lines(records))
    lines.extend(_plan_gap_lines(chains))

    lines.extend(_plan_boundary_lines(chains, records, by_id, audit_status))
    return lines
def _collection_summary(study_dir: Path) -> dict[str, Any]:
    """Optional researcher-written funnel totals for multi-wave/multi-study corpora."""
    path = study_dir / "01-sources" / "collection-summary.json"
    if not path.is_file():
        return {}
    try:
        data = load_json(path)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}
