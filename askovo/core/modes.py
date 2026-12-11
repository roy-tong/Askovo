"""Askovo package module: ``askovo.core.modes``."""
from __future__ import annotations

from typing import Any

from askovo.chain.schema import REASONING_NODES, REASONING_NODE_LABELS
from askovo.core.constants import (
    RESEARCH_MODES,
    RESEARCH_MODE_BOUNDARY,
    RESEARCH_MODE_BY_STAGE,
    RESEARCH_MODE_KEYWORDS,
    RESEARCH_MODE_LABELS,
)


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
