"""Askovo package module: ``askovo.delivery.projections``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import json

from askovo.chain.render import (
    PLAN_NODE_STATUS_LABELS,
    _delivery_gap_block,
    _delivery_missing,
    _gap_or_value,
    _markdown_cell,
    _missing_fields,
)
from askovo.market.dynamic_market_render import render_mrd_section


BRD_FIELD_GUIDE: dict[str, tuple[str, str]] = {
    "产品→商业结论": ("无法判断这条链是否值得投入", "在商业环节补一句话结论"),
    "产品→商业的推导": ("无法复核这条结论为什么成立", "补写从产品到商业的推导理由"),
    "决策人": ("无法确定谁对投入负责", "补写对这次投入负责的人"),
    "资源承诺": ("无法核对投入的人力和预算", "补写已承诺的人力和预算"),
    "复审触发": ("无法知道什么条件下需要重新评审", "补写触发重新评审的条件"),
    "商业证据": (
        "商业判断没有可核对的成交或付费依据",
        "用 askovo chain-node <study> bind-evidence --node business 绑定证据",
    ),
    "需求判断": ("商业结论无法回溯到需求依据", "关联支撑这条商业判断的需求判断"),
    "下一项商业/产品验证": ("无法安排下一轮降低不确定性的验证", "补写下一项要做的商业或产品验证"),
}


MRD_FIELD_GUIDE: dict[str, tuple[str, str]] = {
    "市场定义": ("无法判断这里说的市场指哪一群人、哪笔支出", "用一句话界定市场边界"),
    "地理范围": ("无法判断结论适用于哪些地区", "列出覆盖的国家或地区"),
    "时间窗": ("无法判断数据对应哪段时间", "写明数据覆盖的起止时间"),
    "纳入市场": ("无法知道这次分析包含哪些市场", "列出纳入分析的市场"),
    "排除市场": ("无法知道这次分析有意排除了什么", "列出排除的市场及原因"),
    "目标细分": ("无法判断先服务哪一群人", "写清最先切入的细分人群"),
    "细分定义": ("无法核对细分人群的边界和规模口径", "给出每个细分的定义与划分依据"),
    "付费者": ("无法判断谁掏钱、谁使用", "写清付费方与使用方是否同一人"),
    "竞争定位": ("无法判断客户为什么选你而不是替代方案", "写清相对替代方案的定位"),
    "竞争与替代": ("无法核对客户现在用什么解决问题", "列出客户当前的替代做法"),
    "渠道": ("无法判断客户从哪里触达和购买", "列出计划使用的触达与成交渠道"),
    "价格假设": ("无法判断这一定价的依据", "写清价格假设及其依据"),
    "价格口径": ("无法复核对账用的价格记录", "按币种、单位、周期列出价格"),
    "市场估计口径": ("无法复核任何市场规模数字", "补总体、时间窗、单位、公式、来源与推断范围"),
}


PRD_FIELD_GUIDE: dict[str, tuple[str, str]] = {
    "特性主张": ("无法判断这次到底要做什么", "补写一句话特性主张"),
    "能力承诺": ("无法判断这项特性承诺到什么程度", "补写能力承诺的边界"),
    "逐条能力说明": ("无法判断每条能力解决哪个需求", "补写每条能力做什么、对应哪个需求"),
    "产品形态": ("无法判断交付物长什么样", "写清产品以什么形态交付"),
    "范围": ("无法判断这次做到哪里为止", "写清本次交付范围"),
    "非目标": ("无法判断明确不做什么", "列出本次明确不做的内容"),
}


def _brd_decision_lines(data: dict[str, Any]) -> list[str]:
    lines = ["## 2. BRD 商业决策", ""]
    chains = data.get("chains", [])
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        nodes = chain.get("nodes", {})
        business = nodes.get("business", {}) if isinstance(nodes, dict) else {}
        if not isinstance(business, dict) or not business:
            lines.append("商业节点尚未建立；先完成市场研究、需求分析和商业验证。")
            continue
        chain_id = chain.get("id", "PR?")
        gate = business.get("gate", {}) if isinstance(business.get("gate"), dict) else {}
        evidence_ids = [f"`{item}`" for item in business.get("evidence_ids", []) if str(item).strip()]
        demand_id = chain.get("demand_judgment_id")
        field_rows = [
            ("产品→商业结论", business.get("statement")),
            ("产品→商业的推导", business.get("rationale")),
            ("决策人", gate.get("owner")),
            ("资源承诺", gate.get("resource_commitment")),
            ("复审触发", gate.get("revisit_trigger")),
            ("商业证据", evidence_ids),
            ("需求判断", f"`{demand_id}`" if not _delivery_missing(demand_id) else demand_id),
            ("下一项商业/产品验证", chain.get("next_test")),
        ]
        statement_impact, statement_action = BRD_FIELD_GUIDE["产品→商业结论"]
        statement = _gap_or_value(
            business.get("statement"), statement_impact, statement_action, compact=True
        )
        lines.extend([f"### {chain_id} · {statement}", ""])
        lines.extend(_delivery_gap_block(chain_id, _missing_fields(field_rows), BRD_FIELD_GUIDE))
        lines.append(f"- 商业门：`{gate.get('stage', 'G0')}` / `{gate.get('decision', 'hypothesis')}`")
        for label, value in field_rows[1:]:
            impact, action = BRD_FIELD_GUIDE[label]
            lines.append(f"- {label}：{_gap_or_value(value, impact, action)}")
        records = [item for item in data.get("decision_records") or []
                   if isinstance(item, dict) and item.get("chain_id") == chain_id]
        if records:
            record = max(records, key=lambda item: int(item.get("version") or 0))
            lines.extend([
                "- 已登记决策（不代表执行或结果已验收）：",
                f"  - 记录：`{record.get('record_id') or '未登记'}`；决策人：{record.get('decision_maker') or '未登记'}",
                f"  - 决定：{record.get('decision') or '未登记'}",
                f"  - 下一动作：{record.get('next_action') or '未登记'}",
            ])
        lines.append("")
    lines.extend(
        [
            "BRD 的 Go/Kill/Hold/Recycle 或试点选择必须同时考虑用户价值、交付约束、市场证据、成本、资源和反证。",
            "市场规模必须有独立抽样框与估计方法；竞品报价、讨论热度、付费意愿和合成样例都不能单独证明商业成立。",
            "",
        ]
    )
    return lines


def _mrd_lines(data: dict[str, Any], study_dir: Path | None = None) -> list[str]:
    lines = ["## 2. MRD 市场研究与分析", ""]
    chains = data.get("chains", [])
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        nodes = chain.get("nodes", {})
        business = nodes.get("business", {}) if isinstance(nodes, dict) else {}
        if not isinstance(business, dict) or not business:
            lines.append("商业节点尚未建立；先完成市场研究、市场分析和 MRD 候选基线。")
            continue
        chain_id = chain.get("id", "PR?")
        field_rows = [
            ("市场定义", business.get("market_definition")),
            ("地理范围", business.get("geographies", [])),
            ("时间窗", business.get("time_window")),
            ("纳入市场", business.get("included_markets", [])),
            ("排除市场", business.get("excluded_markets", [])),
            ("目标细分", business.get("target_segment")),
            ("细分定义", business.get("segments", [])),
            ("付费者", business.get("payer")),
            ("竞争定位", business.get("positioning")),
            ("竞争与替代", business.get("competitive_alternatives", [])),
            ("渠道", business.get("channels", [])),
            ("价格假设", business.get("pricing_hypothesis")),
            ("价格口径", business.get("pricing", [])),
            ("市场估计口径", business.get("market_estimates", [])),
        ]
        lines.extend([f"### {chain_id} 的市场边界与选择", ""])
        lines.extend(_delivery_gap_block(chain_id, _missing_fields(field_rows), MRD_FIELD_GUIDE))
        for label, value in field_rows:
            impact, action = MRD_FIELD_GUIDE[label]
            lines.append(f"- {label}：{_gap_or_value(value, impact, action)}")
        lines.append("")
    if study_dir is not None:
        market_path = study_dir / "04-findings" / "dynamic-market.json"
        if market_path.is_file():
            try:
                market_data = json.loads(market_path.read_text(encoding="utf-8"))
                lines.extend(render_mrd_section(market_data))
            except (OSError, json.JSONDecodeError):
                lines.extend(["### 动态市场结构", "", "动态市场文件无法解析，未纳入 MRD。", ""])
    lines.extend(
        [
            "MRD 是商业节点中市场部分的候选基线与选择视图；它不证明用户需求、产品成功或精确市场规模。",
            "所有数字必须带总体、抽样框、时间窗、单位、公式、来源和推断范围；未知保留为未知，不用 0 或假精确值补齐。",
            "",
        ]
    )
    return lines


def _prd_lines(data: dict[str, Any]) -> list[str]:
    """Project need→feature→product nodes as a requirements view with a
    copy-paste acceptance checklist; a read-only projection of the chain,
    never test-case or release authorship."""
    lines = ["## 2. PRD 需求与验收（开发视图）", ""]
    chains = data.get("chains", [])
    rendered = False
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        nodes = chain.get("nodes", {})
        nodes = nodes if isinstance(nodes, dict) else {}
        feature = nodes.get("feature") if isinstance(nodes.get("feature"), dict) else {}
        product = nodes.get("product") if isinstance(nodes.get("product"), dict) else {}
        if not feature and not product:
            continue
        rendered = True
        chain_id = chain.get("id", "PR?")
        lines.extend([f"### {chain_id} 需求基线", ""])
        field_rows: list[tuple[str, Any]] = []
        capability_lines: list[str] = []
        capability_gaps = False
        capabilities = feature.get("capabilities") if feature else None
        for cap in capabilities if isinstance(capabilities, list) else []:
            if not isinstance(cap, dict):
                continue
            what = cap.get("what")
            if _delivery_missing(what):
                capability_gaps = True
            cap_impact, cap_action = PRD_FIELD_GUIDE["逐条能力说明"]
            entry = f"- 逐条能力 {cap.get('name') or '未命名'}：{_gap_or_value(what, cap_impact, cap_action, compact=True)}"
            if cap.get("solves"):
                entry += f"（对应：{cap.get('solves')}）"
            capability_lines.append(entry)
        if feature:
            field_rows.extend(
                [("特性主张", feature.get("statement")), ("能力承诺", feature.get("capability"))]
            )
        if product:
            field_rows.extend(
                [
                    ("产品形态", product.get("form")),
                    ("范围", product.get("scope")),
                    ("非目标", product.get("non_goals", [])),
                ]
            )
        gap_labels = _missing_fields(field_rows)
        if capability_gaps:
            gap_labels.insert(2 if feature else 0, "逐条能力说明")
        lines.extend(_delivery_gap_block(chain_id, gap_labels, PRD_FIELD_GUIDE))
        values = dict(field_rows)

        def _prd_field(label: str) -> str:
            impact, action = PRD_FIELD_GUIDE[label]
            shown = "非目标（不做什么）" if label == "非目标" else label
            return f"- {shown}：{_gap_or_value(values[label], impact, action)}"

        if feature:
            lines.extend([_prd_field("特性主张"), _prd_field("能力承诺")])
            lines.append(f"- 当前阶段：{PLAN_NODE_STATUS_LABELS.get(str(feature.get('status') or ''), '未记录')}")
            lines.extend(capability_lines)
            lines.append("")
        if product:
            lines.extend([_prd_field(label) for label in ("产品形态", "范围", "非目标")])
            lines.append(f"- 当前阶段：{PLAN_NODE_STATUS_LABELS.get(str(product.get('status') or ''), '未记录')}")
            lines.append("")
        lines.extend(
            [
                f"**{chain_id} 验收清单（可直接粘贴到 issue / 任务列表）**",
                "",
                "来源：产品判断链（只读视图；改验收先改主判断）",
                "",
            ]
        )
        items: list[tuple[str, str]] = []
        feature_conditions = feature.get("acceptance_conditions")
        if isinstance(feature_conditions, list):
            items.extend((str(item), "特性接受条件") for item in feature_conditions)
        product_criteria = product.get("acceptance_criteria")
        if isinstance(product_criteria, list):
            items.extend((str(item), "产品验收标准") for item in product_criteria)
        if items:
            for item, source in items:
                lines.append(f"- [ ] {item}（{source}）")
        else:
            lines.append(
                "- 验收清单为空：主链尚未写 acceptance_conditions / acceptance_criteria；"
                "这是尚未定义，不是没有验收。"
            )
        lines.append("")
    if not rendered:
        lines.append("特性/产品节点尚未建立；先完成需求到特性、特性到产品的推导，再生成 PRD。")
    lines.extend(
        [
            "验收清单只是把研究里的验收条件列出来；勾选完成不等于需求已验证、工程放行或发布就绪。",
            "工程实现标准、测试用例与放行决定由研发与负责人另行制定；每条特性的证据强度与推导理由以主链为准。",
            "",
        ]
    )
    return lines


def _user_ops_lines(data: dict[str, Any]) -> list[str]:
    """Project the same chain for lifecycle operations; never infer audience size."""
    lines = [
        "## 2. 用户运营投影",
        "",
        "| 推理链 | 场景/触发 | 用户与状态 | 痛点/替代语言 | 特性与产品 | 商业接口 |",
        "|---|---|---|---|---|---|",
    ]
    chains = data.get("chains", [])
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        nodes = chain.get("nodes", {})
        if not isinstance(nodes, dict):
            continue
        scene = nodes.get("scene", {})
        user = nodes.get("user", {})
        pain = nodes.get("pain", {})
        feature = nodes.get("feature", {})
        product = nodes.get("product", {})
        business = nodes.get("business", {})
        business_bits = []
        if isinstance(business, dict):
            if business.get("payer"):
                business_bits.append(f"付费者：{business['payer']}")
            if business.get("pricing_hypothesis"):
                business_bits.append(f"价格：{business['pricing_hypothesis']}")
            if business.get("channels"):
                business_bits.append(f"渠道：{json.dumps(business['channels'], ensure_ascii=False)}")
        lines.append(
            f"| {chain.get('id', '')} | {_markdown_cell(scene.get('trigger') or scene.get('statement'))} | "
            f"{_markdown_cell(str(user.get('role') or user.get('statement') or '') + ' / ' + str(user.get('state') or ''))} | "
            f"{_markdown_cell(str(pain.get('statement') or '') + '；替代：' + str(pain.get('current_substitute') or ''))} | "
            f"{_markdown_cell(str(feature.get('statement') or '') + ' / ' + str(product.get('statement') or ''))} | "
            f"{_markdown_cell('；'.join(business_bits))} |"
        )
    lines.extend(
        [
            "",
            "## 3. 生命周期干预与回流",
            "",
            "| 环节 | 行为分群/分母 | 干预假设 | 成功与护栏 | 回流节点 |",
            "|---|---|---|---|---|",
            "| 激活/采用/留存/流失/召回（按项目选择） | 待填：真实行为队列，不能用评论记录数代替 | 待填：改变哪个场景或痛点 | 待填：成功指标、分母、投诉/退订/隐私护栏 | 待填：scene/user/pain/need/feature/product/business |",
            "",
            "- 反馈进入同一 `product-reasoning.json` 的节点、假设或反证；不另建运营结论真值。",
            "- 卖点是主链的下游表达，不能反向替代用户需求和特性推导。",
            "- 分群规模、转化和留存必须来自有分母的一方行为数据；公开反馈只提供语言和假设。",
            "",
        ]
    )
    return lines


def _signoff_page(study: dict[str, Any], reasoning: dict[str, Any],
                  study_dir: Path, audit_status: str = "not_run") -> str:
    """F3 stakeholder sign-off one-pager: conclusion, levels, boundaries, blanks to sign."""
    evidence_levels: dict[str, str] = {}
    reviewed = unreviewed = 0
    evidence_path = Path(study_dir) / "02-data" / "evidence.jsonl"
    if evidence_path.is_file():
        for line in evidence_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue  # 模板注释行等非 JSON 行
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            evidence_levels[str(rec.get("record_id"))] = str(rec.get("evidence_level") or "")
            if rec.get("human_review_status") == "reviewed":
                reviewed += 1
            else:
                unreviewed += 1
    chains = reasoning.get("chains", []) if isinstance(reasoning, dict) else []
    lines = [
        "# 干系人签收页",
        "",
        f"> 研究：{study.get('title', '')}（{study.get('study_id', '')}）",
        f"> 决策问题：{(study.get('decision') or {}).get('question', '')}",
        f"> 责任人：{(study.get('decision') or {}).get('owner', '')} · 截止：{(study.get('decision') or {}).get('deadline', '')}",
        f"> full audit：`{audit_status}`（仅 pass 才可进入签收；签收不替代专业复核）",
        "",
    ]
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        lines += [
            f"## {chain.get('id', '')} · {chain.get('title', '')}",
            "",
            f"- 链状态：`{chain.get('status', '')}`（置信度 {chain.get('confidence', '')}）——**不是需求或商业已证明**",
            f"- 反证 {len(chain.get('counter_evidence_ids') or [])} 条在案；替代解释 {len(chain.get('alternative_explanations') or [])} 条在案",
            "",
            "| 节点 | 判断（摘要） | 状态 | 证据等级 |",
            "| --- | --- | --- | --- |",
        ]
        nodes = chain.get("nodes") if isinstance(chain.get("nodes"), dict) else {}
        for node_name, node in nodes.items():
            if not isinstance(node, dict):
                continue
            ids = [str(v) for v in node.get("evidence_ids", [])] if isinstance(node.get("evidence_ids"), list) else []
            levels = [evidence_levels.get(i, "?") for i in ids]
            level_summary = ", ".join(f"{lv}×{levels.count(lv)}" for lv in sorted(set(levels)) if lv) or "无"
            statement = str(node.get("statement", ""))[:60]
            lines.append(f"| {node_name} | {statement} | `{node.get('status', '')}` | {level_summary} |")
        assumptions = [a for a in (chain.get("gaps") or []) if isinstance(a, str)][:5]
        lines += ["", "**未验证假设（签收前必读）**："]
        lines += [f"- {a}" for a in assumptions] or ["- （无记录）"]
        lines.append("")
    lines += [
        "## 边界声明",
        "",
        "- 本页只汇总研究链现状，不证明总体比例、市场规模、因果或产品成功；",
        f"- 证据复核状态：已复核 {reviewed} 条 / 待复核 {unreviewed} 条——待复核证据不因出现在本页而生效；",
        "- 超出证据等级的表述应被 `askovo check` 拦截；如发现本页与 04-findings 主链不一致，以主链为准。",
        "",
        "## 签收",
        "",
        "| 角色 | 姓名 | 意见（采纳/修改/退回） | 日期 |",
        "| --- | --- | --- | --- |",
        "| 决策人 |  |  |  |",
        "| 复核人 |  |  |  |",
        "",
    ]
    return "\n".join(lines)
