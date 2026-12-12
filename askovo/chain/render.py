"""Askovo package module: ``askovo.chain.render``."""
from __future__ import annotations

from typing import Any
from dataclasses import field
import json

from askovo.chain.schema import REASONING_NODES, REASONING_NODE_LABELS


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
        if business.get("dynamic_market"):
            lines.append("- 动态市场：已关联 `04-findings/dynamic-market.json`，见 MRD。")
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


DELIVERY_PLACEHOLDERS = frozenset(
    {"待填写", "待确认", "未记录", "未关联", "未设置", "tbd", "todo", "none", "null", "n/a"}
)


def _delivery_missing(value: Any) -> bool:
    """True when a delivery value gives the reader nothing to work with."""
    if value is None:
        return True
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return True
        if text.lower() in DELIVERY_PLACEHOLDERS:
            return True
        return text.startswith(("待填写", "待确认"))
    if isinstance(value, dict):
        return not value or all(_delivery_missing(item) for item in value.values())
    if isinstance(value, (list, tuple, set)):
        return not value or all(_delivery_missing(item) for item in value)
    return False


def _delivery_value(value: Any) -> str:
    """Render a value as business text; `[]`, `{}` and `None` never reach the page."""
    if isinstance(value, dict):
        parts = [
            f"{key}：{_delivery_value(item)}" for key, item in value.items() if not _delivery_missing(item)
        ]
        return "；".join(part for part in parts if part)
    if isinstance(value, (list, tuple, set)):
        parts = [_delivery_value(item) for item in value if not _delivery_missing(item)]
        return "；".join(part for part in parts if part)
    if isinstance(value, str):
        return value.strip()
    return str(value)


def _gap_note(impact: str, action: str, compact: bool = False) -> str:
    """State what is missing, why it matters, and how to add it."""
    if compact:
        return f"未提供｜补充方式：{action}"
    return f"未提供｜影响：{impact}｜补充方式：{action}"


def _gap_or_value(value: Any, impact: str, action: str, compact: bool = False) -> str:
    if _delivery_missing(value):
        return _gap_note(impact, action, compact=compact)
    return _delivery_value(value)


def _missing_fields(rows: list[tuple[str, Any]]) -> list[str]:
    return [label for label, value in rows if _delivery_missing(value)]


def _delivery_gap_block(
    chain_id: Any, labels: list[str], guide: dict[str, tuple[str, str]]
) -> list[str]:
    """Per-chain list of what this document could not fill in."""
    if not labels:
        return []
    lines = ["**材料缺口（本篇未提供的内容）**", ""]
    for label in labels:
        impact, action = guide[label]
        lines.append(f"- {chain_id} · {label}：{_gap_note(impact, action)}")
    lines.extend(["", "> 缺口不是结论：补齐前，相应判断保持待验证。", ""])
    return lines


PLAN_NODE_STATUS_LABELS = {
    "hypothesis": "假设",
    "needs-validation": "待验证",
    "validated": "已验证",
    "rejected": "已否决",
    "deprioritized": "已降级",
}
