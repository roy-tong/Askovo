"""Askovo package module: ``askovo.delivery.plan_view``."""
from __future__ import annotations

from typing import Any
from typing import Optional
from pathlib import Path
from dataclasses import field
import json

from askovo.analysis.corpus import _record_time
from askovo.chain.render import PLAN_NODE_STATUS_LABELS, _gap_or_value
from askovo.chain.schema import REASONING_NODES, REASONING_NODE_LABELS
from askovo.core.paths import load_json
from askovo.delivery.plan_narrative import (
    PLAN_ROLE_LABELS,
    PLAN_SOURCE_LABELS,
    PLAN_STATUS_LABELS,
    PLAN_STRENGTH_WORDS,
    _plan_chain_records,
    _plan_conclusion_items,
    _plan_money_evidence,
    _plan_narrative,
    _plan_node_records,
    _plan_section,
    _plan_source_label,
    _plan_strength,
    _plan_time_span,
    _study_labels,
)
from askovo.evidence.store import COMMERCIAL_EVIDENCE_LEVELS, is_qualified_evidence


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
