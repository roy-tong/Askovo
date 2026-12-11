# Source fragment 2 of sure_engine.py; executed by the facade.
from __future__ import annotations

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
def _slug(text: str) -> str:
    ascii_part = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if ascii_part:
        return ascii_part[:40]
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    return f"study-{stamp}"
def _write_if_missing(path: Path, content: str) -> bool:
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return True
def product_reasoning_template(title: str = "") -> dict[str, Any]:
    """Create a hypothesis-first canvas; it never invents semantic product claims."""
    nodes: dict[str, Any] = {}
    previous = ""
    for node in REASONING_NODES:
        rationale = "待填写：这个场景为什么值得进入当前产品决策"
        if previous:
            rationale = f"待填写：为什么由{REASONING_NODE_LABELS[previous]}推出{REASONING_NODE_LABELS[node]}"
        nodes[node] = {
            "statement": "待填写",
            "rationale": rationale,
            "status": "hypothesis",
            "evidence_ids": [],
            "assumptions": [],
        }
        previous = node
    nodes["scene"].update({"trigger": "待填写", "environment": "待填写", "task_context": "待填写"})
    nodes["user"].update({"role": "待填写", "state": "待填写", "decision_role": "待填写"})
    nodes["pain"].update({"current_substitute": "待填写", "friction_cost": "待填写", "consequence": "待填写"})
    nodes["need"].update({"desired_outcome": "待填写", "constraints": [], "measure": "待填写"})
    nodes["feature"].update({"capability": "待填写", "capabilities": [], "acceptance_conditions": [], "alternatives_considered": []})
    nodes["product"].update({"form": "待填写", "scope": "待填写", "non_goals": [], "acceptance_criteria": []})
    nodes["business"].update(
        {
            "market_definition": "待填写",
            "geographies": [],
            "time_window": "待填写",
            "included_markets": [],
            "excluded_markets": [],
            "target_segment": "待填写",
            "segments": [],
            "payer": "待填写",
            "positioning": "待填写",
            "revenue_model": "待填写",
            "pricing_hypothesis": "待填写",
            "pricing": [],
            "channels": [],
            "competitive_alternatives": [],
            "cost_drivers": [],
            "market_estimates": [],
            "unit_economics_inputs": [],
            "success_metrics": [],
            "non_goals": [],
            "gate": {
                "stage": "G0",
                "decision": "hypothesis",
                "owner": "待填写",
                "resource_commitment": "待填写",
                "revisit_trigger": "待填写",
            },
        }
    )
    return {
        "schema_version": "2.0",
        "flow": list(REASONING_NODES),
        "chains": [
            {
                "id": "PR01",
                "title": title or "待填写",
                "context_key": "",
                "demand_judgment_id": "",
                "status": "hypothesis",
                "confidence": "low",
                "supporting_states": {
                    "delivery": {"status": "unplanned", "release_plan_ref": ""},
                    "outcome": {"status": "unmeasured", "metric_refs": []},
                    "causal": {"status": "not-claimed", "experiment_refs": []},
                },
                "nodes": nodes,
                "alternative_explanations": [],
                "counter_evidence_ids": [],
                "human_review": {"status": "pending", "reviewer": "", "notes": "", "risk_acceptance": ""},
                "prioritization": {"method": "", "factors": {}, "owner": "", "decided_at": "", "rationale": ""},
                "change_log": [],
                "gaps": ["待填写：当前最薄弱的推理节点或推导关系"],
                "next_test": "待填写：能最大幅度降低当前推理不确定性的最小验证",
            }
        ],
    }
FILL_CHECKLIST = {
    "scene": ["statement", "rationale", "trigger", "environment", "task_context"],
    "user": ["statement", "rationale", "role", "state", "decision_role"],
    "pain": ["statement", "rationale", "current_substitute", "friction_cost", "consequence"],
    "need": ["statement", "rationale", "desired_outcome", "constraints", "measure"],
    "feature": ["statement", "rationale", "capability", "capabilities",
                "acceptance_conditions", "alternatives_considered"],
    "product": ["statement", "rationale", "form", "scope", "non_goals",
                "acceptance_criteria"],
    "business": ["statement", "rationale", "market_definition", "target_segment",
                 "payer", "positioning", "revenue_model", "pricing_hypothesis",
                 "channels", "cost_drivers", "market_estimates",
                 "unit_economics_inputs", "success_metrics", "gate"],
}
def fill_checklist_markdown(study: dict[str, Any] | None = None) -> str:
    """The first-version fill guide for a new study.

    The scaffold is intentionally hypothesis-only; this checklist turns the
    JSON wall into an ordered task list. It does not invent any content.
    """
    study = study or {}
    title = str(study.get("title") or "当前研究")
    lines = [
        f"# 填写清单：{title}",
        "",
        "目标：先写出第一版可审主链，不追求“填满”。每个节点先写 `statement`（一句话判断）",
        "和 `rationale`（为什么由上一步推出），再补右侧字段；不知道的保留 `hypothesis`。",
        "",
        "## 1. study.json（先过合同门）",
        "",
        "- `decision.question`：这次到底要决定什么（一句话）",
        "- `decision.options`：至少两个选项，其中一个是“不做/维持现状”",
        "- `decision.owner` / `deadline` / `minimum_evidence`：谁拍板、何时、看到什么证据才敢拍",
        "- `scope.target_users` / `markets` / `languages` / `source_time_window`：研究边界",
        "- `scope.allowed_sources`：允许的来源（没有就留空，但设计门会提示）",
        "- `hypotheses[].statement` / `falsified_if`：至少一条可证伪假设",
        "- `stopping_rules` / `restart_rules`：什么时候停、什么条件下重启",
        "",
        "## 2. product-reasoning.json（七节点，按顺序填）",
        "",
        "| 节点 | 必须填的字段 | 一句话写法 |",
        "|---|---|---|",
        "| 场景 | statement / rationale / trigger / environment / task_context | 当 X 触发时，Y 环境里的 Z 角色要完成 T |",
        "| 用户 | statement / rationale / role / state / decision_role | 是这个角色/状态，而不是泛人口画像；谁做决定 |",
        "| 痛点 | statement / rationale / current_substitute / friction_cost / consequence | 现在用 A 替代，卡在 B，导致 C |",
        "| 需求 | statement / rationale / desired_outcome / constraints / measure | 要的是结果 R，受约束 C，用 M 衡量 |",
        "| 特性 | statement / rationale / capability / capabilities / acceptance_conditions / alternatives_considered | 能力 A 通过机制 M 改变结果 R；替代方案是什么 |",
        "| 产品 | statement / rationale / form / scope / non_goals / acceptance_criteria | 这些特性为什么组合成这个形态；不做什么 |",
        "| 商业 | statement / rationale / market_definition / target_segment / payer / positioning / revenue_model / pricing_hypothesis / channels / cost_drivers / market_estimates / unit_economics_inputs / success_metrics / gate | 市场边界、谁付钱、怎么收钱、成本与 Gate |",
        "",
        "## 3. 最小可审顺序",
        "",
        "1. 先填 `scene → user → pain → need` 四段，跑 `askovo check . --stage design`；",
        "2. 再补 `feature → product → business`，每补一段重跑一次；",
        "3. 商业数字没有总体、时间窗、单位、公式和来源时，保持 `hypothesis`，不要编。",
        "",
        "## 4. 命令",
        "",
        "```bash",
        "askovo check . --stage design",
        "askovo chain .",
        "askovo deliver . --kind plan   # 审计通过后再作为正式交付",
        "```",
        "",
        "字段的机器真值仍是 `04-findings/product-reasoning.json`；本清单只做填写顺序，不产生第二套结论。",
        "",
    ]
    return "\n".join(lines)
def scaffold_product_reasoning(study_dir: Path) -> dict[str, Any]:
    study_dir = study_dir.resolve()
    path = study_dir / "04-findings" / "product-reasoning.json"
    if path.exists():
        return {"status": "exists", "path": str(path)}
    title = ""
    study_path = study_dir / "study.json"
    if study_path.is_file():
        study = load_json(study_path)
        if isinstance(study, dict):
            title = str(study.get("title") or "")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(product_reasoning_template(title), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {"status": "created", "path": str(path)}
def load_product_reasoning(study_dir: Path) -> dict[str, Any] | None:
    path = study_dir / "04-findings" / "product-reasoning.json"
    if not path.is_file():
        return None
    value = load_json(path)
    if not isinstance(value, dict):
        raise ValueError("product-reasoning.json must contain an object")
    return value
def product_reasoning_summary(data: dict[str, Any] | None) -> dict[str, Any]:
    chains = data.get("chains", []) if isinstance(data, dict) else []
    if not isinstance(chains, list):
        chains = []
    by_status: dict[str, int] = {}
    supporting_summary: dict[str, dict[str, int]] = {
        "delivery": {}, "outcome": {}, "causal": {}
    }
    node_summary = {
        node: {"total": 0, "validated": 0, "with_evidence": 0}
        for node in REASONING_NODES
    }
    for chain in chains:
        if not isinstance(chain, dict):
            continue
        status = str(chain.get("status") or "unknown")
        by_status[status] = by_status.get(status, 0) + 1
        states = chain.get("supporting_states", {})
        if isinstance(states, dict):
            for state_name in supporting_summary:
                state_value = states.get(state_name, {})
                if isinstance(state_value, dict) and state_value.get("status"):
                    state_status = str(state_value["status"])
                    supporting_summary[state_name][state_status] = supporting_summary[state_name].get(state_status, 0) + 1
        nodes = chain.get("nodes", {})
        if not isinstance(nodes, dict):
            continue
        for node in REASONING_NODES:
            value = nodes.get(node, {})
            if not isinstance(value, dict):
                continue
            node_summary[node]["total"] += 1
            if value.get("status") == "validated":
                node_summary[node]["validated"] += 1
            if value.get("evidence_ids"):
                node_summary[node]["with_evidence"] += 1
    return {
        "chains": len(chains),
        "decided": by_status.get("decided", 0),
        "by_status": by_status,
        "supporting_states": supporting_summary,
        "nodes": node_summary,
    }
def _markdown_cell(value: Any) -> str:
    return str(value or "—").replace("|", "\\|").replace("\n", " ")
BUSINESS_STATUS_WORDS = {
    "draft": "草稿",
    "hypothesis": "仍是假设",
    "needs-validation": "待验证",
    "validated": "已验证",
    "decided": "已决定",
    "rejected": "已否决",
    "deprioritized": "暂缓",
    "open": "进行中",
    "unknown": "未记录",
}
BUSINESS_CONFIDENCE_WORDS = {"low": "低", "medium": "中", "high": "高", "unknown": "未评估"}
BUSINESS_STATE_WORDS = {
    "delivery": {"unplanned": "未开始", "planned": "已计划", "in_progress": "进行中", "delivered": "已交付"},
    "outcome": {"unmeasured": "未测量", "observing": "观察中", "observed": "已观察"},
    "causal": {"not-claimed": "不主张因果", "supported": "有支持", "established": "已建立"},
}
def _business_word(mapping: dict, value: Any) -> str:
    text = str(value or "").strip()
    return mapping.get(text, "未记录")
def _business_detail_lines(chain: dict[str, Any], business_view: bool = False) -> list[str]:
    nodes = chain.get("nodes", {})
    business = nodes.get("business", {}) if isinstance(nodes, dict) else {}
    if not isinstance(business, dict) or not business:
        return []
    lines: list[str] = []
    for field, label in (
        ("market_definition", "市场定义"),
        ("target_segment", "目标人群"),
        ("payer", "付费者"),
        ("positioning", "竞争定位"),
        ("revenue_model", "怎么收钱"),
        ("pricing_hypothesis", "定价方向"),
    ):
        if business.get(field):
            lines.append(f"- {label}：{business[field]}")
    for field, label in (
        ("channels", "进入渠道"),
        ("competitive_alternatives", "竞争与替代"),
        ("cost_drivers", "成本结构"),
        ("non_goals", "明确不做"),
    ):
        value = business.get(field, [])
        if value:
            if business_view and isinstance(value, list):
                lines.append(f"- {label}：{'、'.join(str(item) for item in value)}")
            else:
                lines.append(f"- {label}：{json.dumps(value, ensure_ascii=False)}")
    if business_view:
        metrics = business.get("success_metrics", [])
        if isinstance(metrics, list) and metrics:
            labels = [
                str(item.get("definition") or item.get("metric_id") or "")
                for item in metrics if isinstance(item, dict) and (item.get("definition") or item.get("metric_id"))
            ]
            if labels:
                lines.append(f"- 成功指标：{'；'.join(labels)}")
        if business.get("market_estimates"):
            lines.append("- 市场口径：已登记，见附录。")
        if business.get("unit_economics_inputs"):
            lines.append("- 单位经济输入：已登记，见附录。")
    else:
        for field, label in (
            ("market_estimates", "市场估计口径"),
            ("unit_economics_inputs", "单位经济输入"),
            ("success_metrics", "商业成功指标"),
            ("non_goals", "商业非目标"),
        ):
            value = business.get(field, [])
            if value:
                lines.append(f"- {label}：{json.dumps(value, ensure_ascii=False)}")
    gate = business.get("gate", {})
    if isinstance(gate, dict) and gate:
        if business_view:
            lines.append(
                f"- 投入门槛：{_gap_or_value(gate.get('decision'), '无法判断这一关怎么过', '补写投入门槛', compact=True)}；"
                f"负责人：{_gap_or_value(gate.get('owner'), '无法确定谁对投入负责', '补写负责人', compact=True)}；"
                f"已承诺资源：{_gap_or_value(gate.get('resource_commitment'), '无法核对投入的人力和预算', '补写已承诺的人力和预算', compact=True)}；"
                f"什么时候重审：{_gap_or_value(gate.get('revisit_trigger'), '无法知道何时重新评审', '补写重审条件', compact=True)}"
            )
        else:
            lines.append(
                f"- 商业门：`{gate.get('stage', 'G0')}` / `{gate.get('decision', 'hypothesis')}`；"
                f"负责人：{_gap_or_value(gate.get('owner'), '无法确定谁对投入负责', '补写负责人', compact=True)}；"
                f"资源承诺：{_gap_or_value(gate.get('resource_commitment'), '无法核对投入的人力和预算', '补写已承诺的人力和预算', compact=True)}；"
                f"复审触发：{_gap_or_value(gate.get('revisit_trigger'), '无法知道何时重新评审', '补写复审触发条件', compact=True)}"
            )
    return lines
def _product_chain_lines(data: dict[str, Any], include_gaps: bool = True,
                         business_view: bool = False) -> list[str]:
    flow_value = data.get("flow")
    flow = tuple(flow_value) if isinstance(flow_value, list) and flow_value else REASONING_NODES
    flow_label = " → ".join(REASONING_NODE_LABELS[node] for node in flow)
    lines = [
        f"> {'判断路径' if business_view else '主链'}：{flow_label}。"
        f"{'依据支持判断，不替代判断。' if business_view else '证据支撑推理，不替代推理。'}",
        "",
    ]
    chains = data.get("chains", [])
    if not isinstance(chains, list) or not chains:
        lines.append("尚无产品推理链。" if not business_view else "尚无产品判断。")
        return lines
    for chain in chains:
        if not isinstance(chain, dict):
            continue
        states = chain.get("supporting_states", {})
        state_labels = []
        if isinstance(states, dict):
            for key, label in (("delivery", "交付"), ("outcome", "结果"), ("causal", "因果")):
                value = states.get(key, {})
                if isinstance(value, dict) and value.get("status"):
                    word = (_business_word(BUSINESS_STATE_WORDS.get(key, {}), value["status"])
                            if business_view else f"`{value['status']}`")
                    state_labels.append(f"{label} {word}")
        if business_view:
            lines.extend([
                f"### {chain.get('id', 'PR?')} · {chain.get('title', '未命名判断')}",
                "",
                f"- 当前阶段：{_business_word(BUSINESS_STATUS_WORDS, chain.get('status'))}"
                f"；把握：{_business_word(BUSINESS_CONFIDENCE_WORDS, chain.get('confidence'))}",
                f"- 当前进展：{'；'.join(state_labels) if state_labels else '未记录'}",
                f"- 需求判断编号：{chain.get('demand_judgment_id') or '未关联'}",
                "",
                "| 环节 | 结论 | 为什么这么判断 | 当前阶段 | 依据 |",
                "|---|---|---|---|---|",
            ])
        else:
            lines.extend([
                f"### {chain.get('id', 'PR?')} · {chain.get('title', '未命名推理链')}",
                "",
                f"- 状态：`{chain.get('status', 'unknown')}`；置信度：`{chain.get('confidence', 'unknown')}`",
                f"- 独立支撑状态：{'；'.join(state_labels) if state_labels else '未记录'}",
                f"- 需求判断：`{chain.get('demand_judgment_id') or '未关联'}`；上下文：`{chain.get('context_key') or '未设置'}`",
                "",
                "| 节点 | 判断 | 为什么到这一步 | 状态 | 证据 |",
                "|---|---|---|---|---|",
            ])
        nodes = chain.get("nodes", {})
        for node in flow:
            value = nodes.get(node, {}) if isinstance(nodes, dict) else {}
            if not isinstance(value, dict):
                value = {}
            evidence_ids = list(value.get("evidence_ids", []))
            if business_view:
                evidence = f"{len(evidence_ids)} 条记录" if evidence_ids else "未绑定"
                status = _business_word(BUSINESS_STATUS_WORDS, value.get("status"))
            else:
                evidence = ", ".join(f"`{item}`" for item in evidence_ids)
                status = f"`{value.get('status', 'unknown')}`"
            lines.append(
                f"| **{REASONING_NODE_LABELS[node]}** | {_markdown_cell(value.get('statement'))} | "
                f"{_markdown_cell(value.get('rationale'))} | {status} | "
                f"{_markdown_cell(evidence)} |"
            )
        for node in flow:
            value = nodes.get(node, {}) if isinstance(nodes, dict) else {}
            if not isinstance(value, dict):
                continue
            assumptions = value.get("assumptions", [])
            if assumptions:
                label = "前提" if business_view else "假设"
                lines.append(f"- {REASONING_NODE_LABELS[node]}{label}：{'；'.join(str(item) for item in assumptions)}")
        product = nodes.get("product", {}) if isinstance(nodes, dict) else {}
        if isinstance(product, dict):
            non_goals = product.get("non_goals", [])
            acceptance = product.get("acceptance_criteria", [])
            if non_goals:
                label = "明确不做" if business_view else "产品非目标"
                lines.append(f"- {label}：{'；'.join(str(item) for item in non_goals)}")
            if acceptance:
                label = "上线验收" if business_view else "产品验收"
                lines.append(f"- {label}：{'；'.join(str(item) for item in acceptance)}")
        lines.extend(_business_detail_lines(chain, business_view=business_view))
        counter = chain.get("counter_evidence_ids", [])
        alternatives = chain.get("alternative_explanations", [])
        review = chain.get("human_review", {})
        gaps = chain.get("gaps", [])
        lines.append(f"- {'其他解释' if business_view else '替代解释'}："
                     f"{'；'.join(str(item) for item in alternatives) if alternatives else '未记录'}")
        if business_view:
            lines.append(f"- 反面信号：{len(counter)} 条" if counter else "- 反面信号：未记录")
        else:
            lines.append(f"- 反证：{', '.join(f'`{item}`' for item in counter) if counter else '未记录'}")
        if isinstance(review, dict) and review:
            status = _business_word({"pending": "待复核", "reviewed": "已复核", "accepted": "已接受"}, review.get("status"))
            lines.append(f"- 人工复核：{status}；{review.get('notes') or '尚无复核说明'}")
            if review.get("risk_acceptance"):
                lines.append(f"- 风险接受：{review['risk_acceptance']}")
        prioritization = chain.get("prioritization", {})
        if isinstance(prioritization, dict) and any(prioritization.values()):
            owner = _gap_or_value(
                prioritization.get("owner"), "无法确定谁做的优先级判断", "补写优先级负责人", compact=True
            )
            rationale = _gap_or_value(
                prioritization.get("rationale"), "无法复核为什么选这条链路", "补写选择这条链路的理由", compact=True
            )
            if business_view:
                lines.append(f"- 优先级：{rationale}（负责人：{owner}）")
            else:
                method = _gap_or_value(
                    prioritization.get("method"), "无法核对优先级比较方法", "补写优先级比较方法", compact=True
                )
                line = f"- 优先级：方法 {method}；负责人 {owner}；理由 {rationale}"
                factors = prioritization.get("factors", {})
                if not _delivery_missing(factors):
                    line += f"；因素 {_delivery_value(factors)}"
                lines.append(line)
        change_log = chain.get("change_log", [])
        if isinstance(change_log, list) and change_log and not business_view:
            latest = change_log[-1] if isinstance(change_log[-1], dict) else {}
            lines.append(
                f"- 变更：{len(change_log)} 条；最近 {latest.get('id', '未编号')} "
                f"{latest.get('base_version', '?')}→{latest.get('new_version', '?')}；"
                f"投影同步 `{latest.get('projection_sync', 'pending')}`"
            )
        if include_gaps:
            lines.append(f"- {'还缺什么' if business_view else '缺口'}："
                         f"{'；'.join(str(item) for item in gaps) if gaps else '未记录'}")
        lines.append(f"- {'下一步验证' if business_view else '下一验证'}：{chain.get('next_test') or '未记录'}")
        lines.append("")
    return lines
def product_reasoning_markdown(data: dict[str, Any], title: str = "产品推理链") -> str:
    body = _product_chain_lines(data)
    return "\n".join(
        [f"# {title}", ""] + body + [
            "",
            "## 边界",
            "",
            "本文件是七节点链的直接渲染，不证明总体比例、市场规模、因果或产品成功；"
            "节点状态是研究口径，不是发布依据；决定与签收仍由负责人完成并留痕。",
        ]
    ) + "\n"
def _write_route(study_dir: Path, route: dict[str, Any]) -> None:
    study_dir.mkdir(parents=True, exist_ok=True)
    (study_dir / "route.json").write_text(
        json.dumps(route, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (study_dir / "route.md").write_text(route_markdown(route), encoding="utf-8")
def create_study(
    study_dir: Path,
    route: dict[str, Any],
    force: bool = False,
    acknowledge: bool = False,
) -> dict[str, Any]:
    if study_dir.exists() and not force:
        blocking = [
            item for item in study_dir.iterdir()
            if item.name not in {"route.json", "route.md"}
        ]
        if blocking:
            raise ValueError(f"refusing to overwrite non-empty directory: {study_dir}")
    study_dir.mkdir(parents=True, exist_ok=True)
    pack = load_pack(route["domain"])
    selected = route["recommended_methods"]
    study_id = _slug(route["query"])
    method_ids = [item["id"] for item in selected]
    study = {
        "study_id": study_id,
        "title": route["query"][:120],
        "method_version": VERSION,
        "product_domain": route["domain"],
        "industry_context": route.get("industry_context", {}).get("id"),
        "lifecycle_stage": route["stage"],
        "research_mode": route.get("research_mode", {}),
        "recommended_roles": [item["id"] for item in route.get("role_recommendation", {}).get("assignments", [])],
        "product_reasoning_version": "2.0",
        "product_reasoning": product_reasoning_contract(route["stage"]),
        "delivery": {"audiences": list(DELIVERY_AUDIENCES)},
        "decision": {
            "question": route["query"],
            "owner": "待确认",
            "deadline": "待确认",
            "options": [],
            "minimum_evidence": [],
        },
        "scope": {
            "target_users": [],
            "markets": [],
            "languages": [],
            "source_time_window": {"start": "待确认", "end": "待确认"},
            "unit_of_observation": "feedback_record",
            "allowed_sources": [],
            "prohibited_inferences": [
                "Do not infer population prevalence from convenience samples",
                "Do not treat records as unique people without lawful identity resolution",
                "Do not substitute usability, performance, or safety evidence for demand evidence",
            ],
        },
        "hypotheses": [{"id": "H1", "statement": "待确认", "falsified_if": "待确认"}],
        "quality_gates": {
            "min_evidence_records": 8,
            "required_corpus_roles": [
                "direct_solution",
                "open_scene",
                "substitute_rejector",
                "post_purchase_support",
                "control",
            ],
            "max_source_family_share": 0.65,
            "max_normalized_duplicate_rate": 0.02,
            "require_counter_evidence_for_validated": True,
        },
        "stopping_rules": [],
        "restart_rules": [],
        "route": route,
        "selected_methods": method_ids,
        "risk_flags": route.get("risk_flags", []),
        "safety_acknowledged": bool(acknowledge),
        "claim_types": list(CLAIM_TYPES),
    }
    (study_dir / "study.json").write_text(
        json.dumps(study, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _write_route(study_dir, route)
    for sub in ("01-sources/instruments", "01-sources/manifests", "02-data/raw", "03-codebook", "04-findings", "05-audit", "06-report"):
        (study_dir / sub).mkdir(parents=True, exist_ok=True)
    reasoning_scaffold = scaffold_product_reasoning(study_dir)
    (study_dir / "01-sources" / "fill-checklist.md").write_text(
        fill_checklist_markdown(study), encoding="utf-8")
    if (study.get("research_mode") or {}).get("mode") == "discover":
        opportunity = opportunity_map_contract(study)
        (study_dir / "04-findings" / "opportunity-map.json").write_text(
            json.dumps(opportunity, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (study_dir / "04-findings" / "opportunity-map.md").write_text(
            opportunity_map_markdown(opportunity), encoding="utf-8")
    _write_if_missing(study_dir / "04-findings" / "demand-judgments.json", "[]\n")

    rows = [
        ["direct_solution", "prototype_test", "待设计：验证特性/产品节点及方案接受", 2, 0.40, "planned", "自选择/活跃用户偏差", "feature;product"],
        ["open_scene", "field_observation", "待设计：验证场景/用户/痛点/需求节点", 2, 0.40, "planned", "场景覆盖偏差", "scene;user;pain;need"],
        ["substitute_rejector", "interview", "待设计：验证替代、反证与需求成立条件", 2, 0.40, "planned", "难触达/回忆偏差", "pain;need;feature"],
        ["post_purchase_support", "support_ticket", "待设计：验证特性组合与真实产品行为", 1, 0.40, "planned", "沉默用户缺失", "feature;product"],
        ["control", "control_survey", "待设计：验证场景边界、非用户与反例", 1, 0.40, "planned", "相关性低", "scene;user;pain"],
    ]
    with (study_dir / "01-sources" / "source-plan.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["corpus_role", "source_family", "route_or_query", "target_records", "cap_share", "access_status", "known_bias", "reasoning_nodes"])
        writer.writerows(rows)

    (study_dir / "01-sources" / "evidence-plan.json").write_text(
        json.dumps(
            {
                "domain": route["domain"],
                "stage": route["stage"],
                "methods": method_ids,
                "evidence_plan": pack.get("evidence_plan", []),
                "claim_boundaries": pack.get("claim_boundaries", []),
                "risk_flags": route.get("risk_flags", []),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    platform_plan = platform_fit(route["query"], route["domain"])
    (study_dir / "01-sources" / "platform-plan.json").write_text(
        json.dumps(platform_plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (study_dir / "method-choice.json").write_text(
        json.dumps(route, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (study_dir / "01-sources" / "research-plan.md").write_text(
        research_plan_markdown(study, route), encoding="utf-8"
    )
    instruments = generate_instruments(study_dir)
    (study_dir / "README.md").write_text(
        f"""# {study['title']}

- 产品类型：{route['domain_label']} (`{route['domain']}`)
- 行业上下文：{route.get('industry_context', {}).get('label_zh', '待确认')} (`{route.get('industry_context', {}).get('id', 'unknown')}`)
- 阶段：{route['stage_label']} (`{route['stage']}`)
- 研究模式：{(route.get('research_mode') or {}).get('mode_label', '待确认')}（入口：{(route.get('research_mode') or {}).get('entry_label', '待确认')}）
- 方法：{', '.join(item['name'] for item in selected)}
- 安全门：`{route['safety_gate']}`

## 产品推理主链

场景 → 用户 → 痛点 → 需求 → 特性 → 产品 → 商业

先填写 `04-findings/product-reasoning.json`：每个节点都要有判断、推导理由、状态和假设；再针对最薄弱的节点设计采集与分析。字段顺序与最小可审顺序见 [`01-sources/fill-checklist.md`](01-sources/fill-checklist.md)。

## 岗位执行包

确认主链后运行 `askovo roles scaffold .` 原子生成 `01-sources/role-workbench/`：角色分工、KPI 定义（目标为 null）、SOP 质量门和交付模板；它们只组织工作，不替代主链与专业签收。多链时需加 `--chain PRxx`。

## 下一步

```bash
askovo chain .
askovo roles recommend "{route['query']}" --stage {route['stage']}
# 填写 product-reasoning.json 与 study.json 后检查设计门
askovo check . --stage design
askovo instruments .
askovo import . <材料文件> --source-family interview
askovo deliver . --kind prd
```

先补全 `study.json` 的决策、假设、证伪条件、样本理由与停止规则。没有通过设计门前，不启动真实采集。
""",
        encoding="utf-8",
    )
    role_workbench_command = shlex.join(["askovo", "roles", "scaffold", str(study_dir)])
    return {
        "status": "created",
        "study_dir": str(study_dir),
        "study_id": study_id,
        "domain": route["domain"],
        "industry_context": study.get("industry_context"),
        "role_workbench_command": role_workbench_command,
        "stage": route["stage"],
        "risk_flags": route.get("risk_flags", []),
        "safety_gate": route["safety_gate"],
        "methods": method_ids,
        "product_reasoning": reasoning_scaffold["path"],
        "instruments": instruments,
    }
def research_plan_markdown(study: dict[str, Any], route: dict[str, Any]) -> str:
    lines = [
        f"# 研究计划：{study['title']}",
        "",
        "## 1. 决策",
        "",
        f"- 决策问题：{study['decision']['question']}",
        "- 选项：待确认（至少两个，含“不做”）",
        "- 负责人 / 截止日：待确认",
        "- 最低证据：待确认（什么情况下敢拍板）",
        "",
        "## 2. 产品推理主链",
        "",
        "场景 → 用户 → 痛点 → 需求 → 特性 → 产品",
        "",
        "在 `04-findings/product-reasoning.json` 中逐节点填写：判断、为什么由上一步推出、状态、证据、假设。",
        "产品推理是主干；下面的方法、来源和采集只负责修补最薄弱的节点或推导关系。",
        "",
        "| 节点 | 必须回答的推理问题 |",
        "|---|---|",
        "| 场景 | 什么触发、环境和任务边界构成了这个决策场景？ |",
        "| 用户 | 为什么是这个角色/用户状态，而不是泛泛的人口画像？ |",
        "| 痛点 | 当前替代方案在哪里失效，造成什么可观察后果？ |",
        "| 需求 | 为什么这些痛点构成值得满足的任务/结果，而非功能愿望？ |",
        "| 特性 | 为什么这个特性能满足需求？与替代特性相比，关键假设是什么？ |",
        "| 产品 | 为什么这些特性应组合成这个产品/MVP？边界、非目标和验收是什么？ |",
        "",
        "## 3. 产品与研究阶段",
        "",
        f"- 产品类型：{route['domain_label']} (`{route['domain']}`)",
        f"- 阶段：{route['stage_label']} (`{route['stage']}`)",
        f"- 研究模式：{(route.get('research_mode') or {}).get('mode_label', '待确认')}（入口：{(route.get('research_mode') or {}).get('entry_label', '待确认')}）",
        f"- 支撑方法：{', '.join(item['name'] for item in route['recommended_methods'])}",
        "",
        "## 4. 推理假设与证伪",
        "",
        "- H1：待确认（必须落到具体节点或推导关系）",
        "- 证伪条件：待确认",
        "",
        "## 5. 证据计划（服务主链）",
        "",
    ]
    for item in route["recommended_methods"]:
        lines.append(
            f"- **{item['name']}**：{ '；'.join(item['answers']) }；"
            f"证据形式 `{', '.join(item['evidence_forms'])}`；"
            f"不能证明 `{', '.join(item['does_not_support'])}`"
        )
    method_choice = route.get("method_selection") if isinstance(route.get("method_selection"), dict) else {}
    if method_choice:
        lines.extend(["", "## 5A. 研究问题 → 样本形成 → 方法 → 结论边界", ""])
        for profile in method_choice.get("sample_formation_mechanisms") or []:
            lines.append(f"- 样本形成 `{profile.get('id')}`：{profile.get('description')}")
            lines.append("  - 选择偏差：" + "；".join(str(item) for item in profile.get("selection_bias") or []))
        for method in method_choice.get("applicable_methods") or []:
            lines.append(f"- 适用方法 **{method.get('name') or method.get('id')}**：{method.get('research_question')}")
            for boundary in method.get("conclusion_boundary") or []:
                lines.append(f"  - 结论边界：{boundary}")
        for boundary in method_choice.get("conclusion_boundaries") or []:
            lines.append(f"- 总结边界：{boundary}")
        lines.append("- 报价/交付实验的选择偏差登记字段：" + ", ".join(method_choice.get("selection_bias_fields") or []))
    lines.extend(["", "## 6. 本阶段要回答", ""])
    lines.extend(f"- {item}" for item in route.get("decisions", []))
    lines.extend(["", "## 7. 风险与停止规则", "", _risk_markdown(route.get("risk_flags", []))])
    lines.extend(
        [
            "- 采集前检查授权、隐私与参与者保护；高风险研究必须完成 S0。",
            "- 证据不足时输出研究状态与补证计划，不下结论。",
            "",
            "## 8. 交付物",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in route.get("deliverables", []))
    preview = route.get("platform_preview") or []
    if preview:
        lines.extend(["", "## 9. 数据来源预判", "", "| 平台 | 适配分 | 可用性 | 批量 |", "|---|---|---|---|"])
        for item in preview:
            lines.append(f"| {item['name']} | {item['score']} | {item['decision']} | {item['bulk']} |")
        lines.append("")
        lines.append("采集前先跑 `askovo platforms` 并记录访问依据、样本偏差与保留规则。")
    return "\n".join(lines) + "\n"
INSTRUMENT_RULES = {
    "interview-guide.md": ("discovery-interview", "contextual-inquiry", "diary-study", "survey-ua"),
    "observation-sheet.csv": ("contextual-inquiry", "prototype-usability", "clinic-static", "clinic-dynamic", "naturalistic-driving"),
    "task-script.md": ("prototype-usability", "task-analysis", "accessibility-eval"),
    "concept-test.md": ("concept-test", "packaging-test", "clinic-static"),
    "sensory-protocol.md": ("clt", "hut"),
    "pricing-questionnaire.md": ("pricing-vw", "pricing-gg", "conjoint", "maxdiff"),
    "beta-protocol.md": ("beta-soak", "telemetry-monitoring", "ab-test"),
    "field-protocol.md": ("driving-simulator", "closed-course", "on-road", "naturalistic-driving"),
    "test-matrix.csv": ("lab-bench",),
    "rma-review.csv": ("rma-review",),
    "shelf-test.md": ("shelf-test", "price-promo-test"),
    "accessibility-checklist.md": ("accessibility-eval",),
    "expert-review.md": ("expert-review",),
}
def _instrument_content(name: str, study: dict[str, Any], route: dict[str, Any]) -> str:
    title = study.get("title", "")
    domain = route.get("domain_label", "")
    stage = route.get("stage_label", "")
    if name.endswith(".csv"):
        if name == "observation-sheet.csv":
            return (
                "session_id,participant_role,scene,task,step,observation,quote,artifact,friction,timestamp,consent\n"
            )
        if name == "test-matrix.csv":
            return "test_id,protocol,variant,metric,threshold,lab_or_bench,report_ref,status\n"
        if name == "rma-review.csv":
            return "case_id,sku,batch,channel,use_days,reason_code,repair_action,nff,evidence_ref\n"
    if name == "interview-guide.md":
        return f"""# 访谈提纲：{title}

- 产品：{domain}；阶段：{stage}
- 决策问题：{study['decision']['question']}
- 目标角色：待确认（覆盖使用者、购买者/决策者、流失/替代者）

## 开场
- 目的、录音/记录授权、可随时退出、无对错。

## 最近一次真实事件
1. 请回忆最近一次 [场景]，当时发生了什么？
2. 你原本想完成什么？做到哪一步？
3. 你用了什么替代方案？为什么？
4. 最麻烦/最花时间/最担心的点是什么？后果是什么？
5. 如果问题不解决，会发生什么？

## 方案反应（如适用）
6. 你如何理解这个方案？哪里不清楚？
7. 它和现有做法相比，你会保留/放弃什么？
8. 什么条件下你会尝试？什么条件下不会？

## 收尾
- 反例：有没有人/场景不适用？
- 下一步：最便宜的验证是什么？
"""
    if name == "task-script.md":
        return f"""# 任务脚本：{title}

## 任务（按真实顺序，不提示操作）
- T1：
- T2：
- T3：

## 观察
- 是否独立完成；耗时；错误；求助；恢复；情绪/负担
- 出声思维；不引导；主持人只复述问题

## 成功规则
- 成功：
- 部分成功：
- 失败：

## 事后
- 逐任务 SEQ（1–7）
- 最卡的一步与原因
"""
    if name == "concept-test.md":
        return f"""# 概念/包装测试：{title}

- 刺激物版本：
- 随机/平衡顺序：
- 先理解后偏好：理解 → 相关性 → 独特性 → 取舍 → 购买意愿（标注“自述”）
- 与替代方案比较：
- 开放问题：哪里不可信/不清楚？
- 边界：概念胜出不等于实物喜好，购买意愿不换算销量。
"""
    if name == "sensory-protocol.md":
        return f"""# 感官/使用测试协议：{title}

## 样品与设计
- 样品编码、批次、制备、温度、份量
- 盲法/品牌信息、随机/平衡顺序、清洗/间隔
- 单一样品 / 成对 / 序列单一：

## 消费者喜好
- 9 点喜好量表；偏好排序；理由
- 不能证明性能、功效或安全

## HUT 日记
- 使用频率、用量、场景、弃用原因、不良体验
- 免费样品继续使用不等于复购
"""
    if name == "pricing-questionnaire.md":
        return f"""# 价格研究问卷：{title}

## 说明
- 明确产品/规格/竞品/渠道；随机价格；不诱导。
- 声明性价格不等于真实支付。

## Van Westendorp（如使用）
1. 多少钱算太便宜，以至于你怀疑质量？
2. 多少钱算便宜？
3. 多少钱算贵，但仍会考虑？
4. 多少钱算太贵，不会考虑？

## Gabor-Granger（如使用）
- 随机展示价格 P1/P2/P3；购买可能性 1–5。

## 联合分析（如使用）
- 属性与水平：
- 竞争集与“不选”：
- 模型假设与样本理由：
"""
    if name == "beta-protocol.md":
        return f"""# Beta / 遥测协议：{title}

- 版本/固件/OS/App：
- 参与者与招募偏差：
- 数据清单、授权、去标识、保留期：
- 事件与暴露分母：
- 崩溃/功耗/兼容/回归门槛：
- 退出、回滚、紧急停测：
- 边界：志愿者不等于全量；无报告不等于无问题。
"""
    if name == "field-protocol.md":
        return f"""# 现场/驾驶研究协议：{title}

- 环境：模拟器 / 封闭场地 / 实际道路 / 自然驾驶
- 车辆/设备与版本：
- 任务与场景：
- 安全审批、保险、路线、天气、限速、安全员、中止规则：
- 数据：位置/音视频/乘客/路人最小化与保留期：
- 边界：本协议不构成安全认证；零事件不等于安全。
"""
    if name == "shelf-test.md":
        return f"""# 货架/价格促销测试：{title}

- 真实/仿真货架；价格、库存、陈列一致
- 随机位置/陈列图；门店或人随机
- 指标：发现率、查找时间、选择份额、增量销量/毛利
- 混杂：缺货、店周聚类、促销、季节性
- 边界：模拟选择不等于实销；销量同增不等于增量。
"""
    if name == "accessibility-checklist.md":
        return f"""# 无障碍检查：{title}

- 覆盖：视觉、听觉、运动、认知、老年、临时障碍
- 辅助技术：屏幕阅读、放大、语音、开关、键盘
- 任务：核心任务能否独立完成；拒绝权限后的路径
- 人工检查 + 真实用户 + 标准对照（WCAG 等）
- 边界：自动扫描/合规不等于整机可用。
"""
    if name == "expert-review.md":
        return f"""# 专家红队审阅：{title}

- 每条结论：证据 id、证据类型、样本、版本、适用边界
- 反例：谁不适用？什么情况下结论相反？
- 跨层推断：需求/体验/性能/商业/安全是否混用？
- 会被问的 8 个问题与回答边界
- 输出：可说 / 不可说 / 补证 / 阻断项
"""
    return f"""# 授权与记录说明：{title}

- 研究目的与用途：
- 记录方式（笔记/录音/录像/日志）与范围：
- 自愿参与、可随时退出、不提供无关敏感信息：
- 数据访问、保留期、删除方式：
- 联系人：
"""
def generate_instruments(study_dir: Path) -> list[str]:
    study_dir = study_dir.resolve()
    study = load_json(study_dir / "study.json")
    route = study.get("route") or {}
    selected = set(study.get("selected_methods", []))
    out_dir = study_dir / "01-sources" / "instruments"
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for name, methods_for_file in INSTRUMENT_RULES.items():
        if selected.intersection(methods_for_file):
            if _write_if_missing(out_dir / name, _instrument_content(name, study, route)):
                written.append(name)
    if _write_if_missing(out_dir / "consent.md", _instrument_content("consent.md", study, route)):
        written.append("consent.md")
    return written
def _first_nonempty(raw: dict[str, Any], keys: tuple[str, ...]) -> str:
    """Read the first non-empty scalar field, tolerating author objects."""
    for key in keys:
        value = raw.get(key)
        if isinstance(value, dict):
            value = (value.get("name") or value.get("displayName") or value.get("login")
                     or value.get("handle") or value.get("username") or "")
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""
def _raw_text(raw: dict[str, Any]) -> str:
    """Canonical text extraction for imported material.

    A title alone is not reproducible evidence text. Platform normalization may
    deliberately keep title-only posts, but the generic import path must not.
    """
    return _first_nonempty(raw, (
        "text", "text_excerpt", "body", "selftext", "content", "quote",
        "message", "comment", "内容",
    ))
def _raw_created_at(raw: dict[str, Any]) -> str:
    value = _first_nonempty(raw, (
        "created_at", "published_at", "source_time", "created", "timestamp",
        "created_utc", "datetime", "date", "time", "published_time", "date_text",
    ))
    if not value:
        return ""
    try:
        if value.replace(".", "", 1).isdigit():
            return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        pass
    return value
def _raw_source_url(raw: dict[str, Any]) -> str:
    return _first_nonempty(raw, ("source_url", "url", "html_url", "permalink", "link", "href"))
def _raw_author(raw: dict[str, Any]) -> str:
    return _first_nonempty(raw, ("author", "author_name", "username", "handle", "user"))
NON_DEMAND_OBSERVATION_UNITS = frozenset({
    "lead", "leads", "crm", "sales", "prospect", "prospects",
    "evaluation", "eval", "benchmark", "qa", "test", "tests",
    "telemetry", "ops", "operation", "operations",
})
def _boolish(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "是", "需求", "demand", "demand_facing"}:
        return True
    if text in {"0", "false", "no", "n", "否", "非需求", "not_demand"}:
        return False
    return None
def observation_unit_of(record: dict[str, Any]) -> str:
    unit = str(record.get("observation_unit") or record.get("source_family") or "").strip().lower()
    return unit or "unknown"
def observation_unit_demand_facing(record: dict[str, Any]) -> bool:
    explicit = _boolish(record.get("demand_facing"))
    if explicit is not None:
        return explicit
    return observation_unit_of(record) not in NON_DEMAND_OBSERVATION_UNITS
