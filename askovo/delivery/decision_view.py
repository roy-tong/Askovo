"""Askovo package module: ``askovo.delivery.decision_view``."""
from __future__ import annotations

from typing import Any
import json
import re

from askovo.chain.render import _gap_or_value, _markdown_cell
from askovo.chain.schema import REASONING_NODES, REASONING_NODE_LABELS
from askovo.delivery.plan_narrative import _study_labels
from askovo.delivery.plan_view import PLAN_AUDIT_STATUS_LABELS


DECISION_CODE_WORDS = (
    ("E4+", "付费/采购"),
    ("E4-", "拒绝/退订"),
    ("E5", "持续使用"),
    ("E3", "方案接受"),
    ("E2", "行为观察"),
    ("E1", "自述"),
    ("E0", "背景"),
)


def _decision_evidence_counts(line: str) -> str:
    """Turn an evidence-id cell into business counts, preserving the row."""
    if not line.startswith("|"):
        return line
    parts = line.split("|")
    if len(parts) < 5:
        return line
    cell = parts[3]
    words = re.findall(r"`[^`]+`（([^）]+)）", cell)
    if not words:
        return line
    counts: dict[str, int] = {}
    for word in words:
        counts[word] = counts.get(word, 0) + 1
    parts[3] = " " + "；".join(f"{word} {count} 条" for word, count in counts.items()) + " "
    return "|".join(parts)


def _businessize_decision_package(lines: list[str]) -> list[str]:
    """Replace research shorthand with business words before the reader sees it."""
    out: list[str] = []
    for line in lines:
        text = _decision_evidence_counts(line)
        text = text.replace("## 1. 机会地图（Opportunity Map）", "## 1. 机会地图")
        text = text.replace("## 2. 证据图（Evidence Graph）", "## 2. 依据图")
        text = text.replace("## 3. 选项与权衡（Options & Trade-offs）", "## 3. 选项与权衡")
        text = text.replace("## 4. 决策备忘（Decision Memo）", "## 4. 决策备忘")
        text = text.replace("## 5. 验证清单（Validation Backlog）", "## 5. 验证清单")
        inline = re.findall(r"`[^`]+`（([^）]+)）", text)
        if inline and (text.startswith("- 反证：") or text.startswith("- 反面信号：")):
            inline_counts: dict[str, int] = {}
            for word in inline:
                inline_counts[word] = inline_counts.get(word, 0) + 1
            text = re.sub(
                r"(?:`[^`]+`（[^）]+）(?:[,，、]\s*)?)+",
                lambda _: "；".join("%s %d 条" % (word, count) for word, count in inline_counts.items()),
                text,
            )
        text = text.replace("单一主链", "单一判断链")
        text = text.replace("证据支撑", "依据")
        text = text.replace("证据等级分布", "依据类型分布")
        text = text.replace("需求判断链接", "关联判断")
        text = text.replace("引用证据（等级）", "引用依据（类型）")
        text = text.replace("`needs-validation`", "待验证").replace("needs-validation", "待验证")
        text = text.replace("`hypothesis`", "仍是假设").replace("hypothesis", "仍是假设")
        text = text.replace("`validated`", "已验证").replace("validated", "已验证")
        text = text.replace("`decided`", "已决定").replace("decided", "已决定")
        text = text.replace("`04-findings/`", "研究判断")
        text = text.replace("`askovo audit`", "研究复核").replace("askovo audit", "研究复核")
        text = text.replace("`askovo check --stage full`", "完整检查")
        text = re.sub(r"context_key `[^`]+`（链/判定/证据三方一致才有效，以 研究复核 判定为准）",
                      "研究情境已记录", text)
        text = re.sub(r"context_key `[^`]+`", "研究情境已记录", text)
        for code, word in DECISION_CODE_WORDS:
            text = re.sub(r"(?<![A-Za-z0-9])%s(?![0-9])" % re.escape(code), word, text)
        text = text.replace("# 决策包 Decision Package：", "# 决策包：")
        text = text.replace("| 主链 | 机会（场景×用户×痛点） | 状态 | 节点就绪 | 需求判断 | 优先级结论 |",
                            "| 判断链 | 机会（场景、用户、痛点） | 当前阶段 | 环节就绪 | 关联判断 | 优先级 |")
        text = text.replace("节点就绪 =", "环节就绪 =")
        text = text.replace("已决定 才进入第 4 节决策备忘", "只有已决定的方向才进入第 4 节决策备忘")
        text = text.replace("- 推荐读法：", "- 怎么读：")
        text = text.replace("商业门：`G0` / ", "投入门槛：")
        text = text.replace("商业门：G0 / ", "投入门槛：")
        text = text.replace("资源承诺", "已承诺资源")
        text = text.replace("置信边界", "判断边界")
        text = text.replace("交付/结果/因果三态（互相独立，不得互推）：", "交付、结果与因果分开看，不能互相推导：")
        text = text.replace("交付 `unplanned`", "交付 未开始").replace("结果 `observing`", "结果 观察中").replace("因果 `not-claimed`", "因果 不主张因果")
        text = text.replace("交付 `planned`", "交付 已计划").replace("交付 `delivered`", "交付 已交付")
        text = text.replace("结果 `observed`", "结果 已观察").replace("因果 `supported`", "因果 有支持")
        text = re.sub(r"排序原则：.*", "排序原则：优先做最便宜且能改变决策的验证；各环节的证据门槛以研究复核为准，本清单不重算。", text)
        out.append(text)
    return out


def _decision_package_lines(
    study: dict[str, Any],
    reasoning: dict[str, Any] | None,
    evidence: dict[str, Any],
    audit_status: str = "not_run",
) -> list[str]:
    """Decision Package：同一条推理链/需求判断的五个决策侧视图。

    机会地图 / 证据图 / 选项与权衡 / 决策备忘 / 验证清单——全部字段来自
    04-findings 的链与判定，本函数不产生新事实、不合成数字；决策边界与
    支撑证据表由 deliver() 统一追加。MRD/PRD/BRD 是本包的市场/需求/商业
    投影，不是独立结论来源。
    """
    route = study.get("route") or {}
    decision = study.get("decision") or {}
    chains = reasoning.get("chains", []) if isinstance(reasoning, dict) else []
    chains = [chain for chain in chains if isinstance(chain, dict)]
    levels = {
        str(record.get("record_id")): str(record.get("evidence_level") or "unclassified")
        for record in evidence.get("records", [])
    }
    lines: list[str] = [
        f"# 决策包 Decision Package：{study.get('title', '')}",
        "",
        f"> 状态：草稿（未签收）。产品类型：{route.get('domain_label') or _study_labels(study)[0]}；"
        f"阶段：{route.get('stage_label') or _study_labels(study)[1]}。",
        "",
        f"- 决策问题：{_gap_or_value(decision.get('question') or study.get('decision_question') or study.get('title'), '读者不知道这份决策包回答什么', '补写决策问题', compact=True)}",
        f"- 决策负责人：{_gap_or_value(decision.get('owner'), '无法确定谁对结论负责', '补写决策负责人', compact=True)}；"
        f"截止：{_gap_or_value(decision.get('deadline'), '无法判断什么时候必须拍板', '补写截止时间', compact=True)}",
        f"- 复核状态：{PLAN_AUDIT_STATUS_LABELS.get(audit_status, audit_status)}",
        "",
        "> 本包把研究判断整理成决策视图；判断与依据以研究档案为准，证据强度不等于商业或发布证明。",
        "",
    ]

    # ── 1. 机会地图 ────────────────────────────────────────────
    lines.extend(["## 1. 机会地图（Opportunity Map）", ""])
    if not chains:
        lines.extend(
            [
                "尚无产品推理链。机会地图需要至少一条 `scene → … → business` 主链："
                "先运行 `askovo do` 建立研究工作区并补齐推理链，再生成决策包。",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "| 主链 | 机会（场景×用户×痛点） | 状态 | 节点就绪 | 需求判断 | 优先级结论 |",
                "|---|---|---|---|---|---|",
            ]
        )
        for chain in chains:
            nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
            flow_value = (reasoning or {}).get("flow")
            flow = tuple(flow_value) if isinstance(flow_value, list) and flow_value else REASONING_NODES
            validated = sum(
                1 for name in flow
                if isinstance(nodes.get(name), dict) and nodes.get(name, {}).get("status") == "validated"
            )
            scene = nodes.get("scene", {}) if isinstance(nodes.get("scene"), dict) else {}
            user = nodes.get("user", {}) if isinstance(nodes.get("user"), dict) else {}
            pain = nodes.get("pain", {}) if isinstance(nodes.get("pain"), dict) else {}
            opportunity = "／".join(
                str(part) for part in (
                    scene.get("statement"), user.get("role"), pain.get("statement"),
                ) if part
            ) or chain.get("title", "未命名")
            prioritization = chain.get("prioritization", {})
            priority_bit = ""
            if isinstance(prioritization, dict) and prioritization.get("rationale"):
                priority_bit = str(prioritization.get("rationale"))
            lines.append(
                f"| `{chain.get('id', 'PR?')}` | {_markdown_cell(opportunity)} | "
                f"`{chain.get('status', 'unknown')}` | {validated}/{len(flow)} validated | "
                f"`{chain.get('demand_judgment_id') or '未关联'}` | {_markdown_cell(priority_bit or '未记录')} |"
            )
        lines.extend(
            [
                "",
                "节点就绪 = 已验证节点数 / 主链节点总数；`decided` 才进入第 4 节决策备忘。",
                "",
            ]
        )

    # ── 2. 证据图 ──────────────────────────────────────────────
    lines.extend(["## 2. 证据图（Evidence Graph）", ""])
    if not chains:
        lines.append("无链可引用；证据图随推理链建立生成。")
        lines.append("")
    for chain in chains:
        nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
        flow_value = (reasoning or {}).get("flow")
        flow = tuple(flow_value) if isinstance(flow_value, list) and flow_value else REASONING_NODES
        lines.extend(
            [
                f"### {chain.get('id', 'PR?')} 的证据支撑",
                "",
                "| 节点 | 状态 | 引用证据（等级） |",
                "|---|---|---|",
            ]
        )
        level_counter: dict[str, int] = {}
        for name in flow:
            node = nodes.get(name, {})
            if not isinstance(node, dict):
                node = {}
            ids = [str(item) for item in node.get("evidence_ids", [])]
            rendered = ", ".join(f"`{item}`（{levels.get(item, '?')}）" for item in ids)
            for item in ids:
                level_counter[levels.get(item, "?")] = level_counter.get(levels.get(item, "?"), 0) + 1
            lines.append(
                f"| {REASONING_NODE_LABELS[name]} | `{node.get('status', 'unknown')}` | "
                f"{_markdown_cell(rendered) or '—'} |"
            )
        counter_ids = [str(item) for item in chain.get("counter_evidence_ids", [])]
        for item in counter_ids:
            level_counter[levels.get(item, "?")] = level_counter.get(levels.get(item, "?"), 0) + 1
        counter_rendered = ", ".join(
            "`%s`（%s）" % (item, levels.get(item, "?")) for item in counter_ids
        )
        lines.append(f"- 反证：{counter_rendered or '未记录'}")
        lines.append(
            f"- 证据等级分布（本链引用）：{json.dumps(level_counter, ensure_ascii=False) if level_counter else '无引用'}"
        )
        lines.append(
            f"- 需求判断链接：`{chain.get('demand_judgment_id') or '未关联'}`；"
            f"context_key `{chain.get('context_key') or '未设置'}`（链/判定/证据三方一致才有效，"
            "以 `askovo audit` 判定为准）"
        )
        lines.append("")

    # ── 3. 选项与权衡 ─────────────────────────────────────────
    lines.extend(["## 3. 选项与权衡（Options & Trade-offs）", ""])
    if len(chains) >= 2:
        lines.extend(
            [
                "同一组字段横向比较，不计算综合分，也不把字段齐全当成方案更优：",
                "",
                "| 选项（主链） | 状态 | 节点就绪 | 证据数 | 反证数 | 商业门 | 资源承诺 | 优先级方法与因素 | 关键缺口 | 下一验证 |",
                "|---|---|---|---|---|---|---|---|---|---|",
            ]
        )
        flow_value = (reasoning or {}).get("flow")
        flow = tuple(flow_value) if isinstance(flow_value, list) and flow_value else REASONING_NODES
        for chain in chains:
            nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
            validated = sum(
                1 for name in flow
                if isinstance(nodes.get(name), dict) and nodes.get(name, {}).get("status") == "validated"
            )
            evidence_count = sum(
                len(nodes.get(name, {}).get("evidence_ids", []))
                for name in flow if isinstance(nodes.get(name), dict)
                and isinstance(nodes.get(name, {}).get("evidence_ids"), list)
            )
            business = nodes.get("business", {}) if isinstance(nodes.get("business"), dict) else {}
            gate = business.get("gate", {}) if isinstance(business.get("gate"), dict) else {}
            prioritization = chain.get("prioritization", {})
            if not isinstance(prioritization, dict):
                prioritization = {}
            factors = prioritization.get("factors")
            factors_text = json.dumps(factors, ensure_ascii=False) if factors else "未记录"
            method = prioritization.get("method") or "未记录"
            counter_count = len(chain.get("counter_evidence_ids") or [])
            lines.append(
                f"| `{chain.get('id', 'PR?')}` {_markdown_cell(chain.get('title', ''))} | "
                f"`{chain.get('status', 'unknown')}` | {validated}/{len(flow)} | {evidence_count} | "
                f"{counter_count} | `{gate.get('stage', 'G0')}` / `{gate.get('decision', 'hypothesis')}` | "
                f"{_markdown_cell(gate.get('resource_commitment') or '未记录')} | "
                f"{_markdown_cell(method + '；' + factors_text)} | "
                f"{_markdown_cell('；'.join(str(g) for g in chain.get('gaps', [])) or '未记录')} | "
                f"{_markdown_cell(chain.get('next_test') or '未记录')} |"
            )
        lines.extend([
            "",
            "证据数只表示引用数量，不表示证据质量；反证数只表示记录数量，不表示严重性。"
            "方案取舍仍需逐条阅读证据等级、适用条件和未验证假设。",
            "",
        ])
    elif len(chains) == 1:
        chain = chains[0]
        alternatives = chain.get("alternative_explanations", [])
        lines.append(
            f"当前只有单一主链 `{chain.get('id', 'PR?')}`，尚未形成多方案对比——这不代表它是最优解，"
            "只代表尚未构造竞争选项。该链自身的替代解释："
        )
        lines.append("")
        if alternatives:
            for item in alternatives:
                lines.append(f"- {item}")
        else:
            lines.append("- 未记录替代解释（决策前必须补齐，见产品推理协议）。")
        lines.append("")
    else:
        lines.append("无选项可比。")
        lines.append("")

    # ── 4. 决策备忘 ────────────────────────────────────────────
    lines.extend(["## 4. 决策备忘（Decision Memo）", ""])
    decided = [chain for chain in chains if chain.get("status") == "decided"] \
        if audit_status == "pass" else []
    rejected = [chain for chain in chains if chain.get("status") in ("rejected", "deprioritized")]
    if not decided:
        if audit_status != "pass":
            lines.append("**当前审计未通过，不能形成已决推荐。** 以下为已决链的待修正缺口：")
        else:
            lines.append("**尚无可决策主链**（没有 `decided` 状态的链）。决策备忘降级为缺口清单：")
        lines.append("")
        for chain in chains:
            nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
            flow_value = (reasoning or {}).get("flow")
            flow = tuple(flow_value) if isinstance(flow_value, list) and flow_value else REASONING_NODES
            unvalidated = [
                REASONING_NODE_LABELS[name]
                for name in flow
                if not (isinstance(nodes.get(name), dict) and nodes.get(name, {}).get("status") == "validated")
            ]
            lines.append(
                f"- `{chain.get('id', 'PR?')}`（`{chain.get('status', 'unknown')}`）："
                f"未达标节点 {'、'.join(unvalidated) or '无'}；"
                f"`decided` 需全部节点 validated + 已验证判定 + 替代解释 + 反证 + 优先级记录。"
            )
        if not chains:
            lines.append("- 无推理链：先 `askovo do` 与 `askovo chain`。")
        lines.append("")
    else:
        for chain in decided:
            nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
            business = nodes.get("business", {}) if isinstance(nodes.get("business"), dict) else {}
            gate = business.get("gate", {}) if isinstance(business.get("gate"), dict) else {}
            prioritization = chain.get("prioritization", {})
            states = chain.get("supporting_states", {}) if isinstance(chain.get("supporting_states"), dict) else {}
            state_bits = []
            for key, label in (("delivery", "交付"), ("outcome", "结果"), ("causal", "因果")):
                value = states.get(key, {}) if isinstance(states.get(key), dict) else {}
                if value.get("status"):
                    state_bits.append(f"{label} `{value['status']}`")
            method = _gap_or_value(
                prioritization.get("method"), "无法核对优先级比较方法", "补写优先级比较方法", compact=True
            )
            owner = _gap_or_value(
                prioritization.get("owner"), "无法确定谁做的优先级判断", "补写优先级负责人", compact=True
            )
            rationale = _gap_or_value(
                prioritization.get("rationale"), "无法复核为什么选这条链路", "补写选择这条链路的理由", compact=True
            )
            resource = _gap_or_value(
                gate.get("resource_commitment"),
                "无法核对投入的人力和预算",
                "补写已承诺的人力和预算",
                compact=True,
            )
            lines.extend(
                [
                    f"### {chain.get('id', 'PR?')} · {chain.get('title', '')}",
                    "",
                    f"- 推荐读法：`decided` 是**产品/商业选择记录**，不是发布或商业成功证明。",
                    f"- 优先级：方法 {method}；负责人 {owner}；理由 {rationale}",
                    f"- 商业门：`{gate.get('stage', 'G0')}` / `{gate.get('decision', 'hypothesis')}`；"
                    f"资源承诺 {resource}",
                    f"- 置信边界：反证 {', '.join(f'`{i}`' for i in chain.get('counter_evidence_ids', [])) or '未记录'}；"
                    f"缺口 {'；'.join(str(g) for g in chain.get('gaps', [])) or '未记录'}",
                    f"- 交付/结果/因果三态（互相独立，不得互推）：{'；'.join(state_bits) or '未记录'}",
                    "",
                ]
            )
        if rejected:
            lines.append("未选择的方向及原因：")
            lines.append("")
            for chain in rejected:
                prioritization = chain.get("prioritization", {})
                rationale = (prioritization or {}).get("rationale") if isinstance(prioritization, dict) else ""
                lines.append(
                    f"- `{chain.get('id', 'PR?')}`（`{chain.get('status')}`）："
                    f"{_markdown_cell(str(rationale or '未记录放弃理由'))}"
                )
            lines.append("")

    # ── 5. 验证清单 ────────────────────────────────────────────
    lines.extend(["## 5. 验证清单（Validation Backlog）", ""])
    if not chains:
        lines.append("无链可验证。")
        lines.append("")
    for chain in chains:
        nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
        flow_value = (reasoning or {}).get("flow")
        flow = tuple(flow_value) if isinstance(flow_value, list) and flow_value else REASONING_NODES
        pending = [
            REASONING_NODE_LABELS[name]
            for name in flow
            if (isinstance(nodes.get(name), dict)
                and nodes.get(name, {}).get("status") in ("hypothesis", "needs-validation"))
        ]
        marker = "（已决，交付后回看）" if chain.get("status") == "decided" else ""
        lines.append(
            f"- `{chain.get('id', 'PR?')}`{marker}：待验证节点 "
            f"{'、'.join(pending) or '无'}；缺口 {'；'.join(str(g) for g in chain.get('gaps', [])) or '未记录'}；"
            f"最便宜且能改变决策的下一验证：{chain.get('next_test') or '未记录'}"
        )
    lines.append("")
    lines.append(
        "排序原则：优先做**最便宜且能改变决策**的验证；validated 的等级门槛"
        "（scene/user 任意非 E4−、pain/need E1/E2、feature/product E3、business E4+/E5）"
        "以 `askovo audit` 判定为准，本清单不重算。"
    )
    lines.append("")
    lines.extend(
        [
            "## 证据边界",
            "",
            "- 决策包只把研究判断整理成决策视图，不证明总体比例、市场规模、发布就绪或商业成功。",
            "- MRD、PRD、BRD 和运营视图来自同一条判断链，不产生独立结论。",
            "- 最终产品与商业决定由负责人做出并留痕；完整检查状态见开头。",
            "",
        ]
    )
    return _businessize_decision_package(lines)
