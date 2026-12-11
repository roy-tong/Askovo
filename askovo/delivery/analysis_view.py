"""Askovo package module: ``askovo.delivery.analysis_view``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import json

from askovo.analysis.corpus import _analysis_duplicates, _analysis_mechanisms, _analysis_topics, _record_time
from askovo.chain.render import PLAN_NODE_STATUS_LABELS, _markdown_cell
from askovo.chain.schema import REASONING_NODES, REASONING_NODE_LABELS
from askovo.core.paths import load_json
from askovo.delivery.plan_narrative import (
    PLAN_ROLE_LABELS,
    PLAN_SOURCE_LABELS,
    PLAN_STRENGTH_WORDS,
    _plan_chain_records,
    _plan_node_records,
    _plan_observed_levels,
    _plan_strength,
    _plan_time_span,
)
from askovo.delivery.plan_view import _capture_provenance_lines, _collection_summary
from askovo.evidence.store import _evidence_text


def _analysis_lines(study: dict[str, Any], reasoning: dict[str, Any] | None, evidence: dict[str, Any], study_dir: Path) -> list[str]:
    """语料分析：采集漏斗、来源与时间、用途、判断覆盖、集中度与反证。

    只做确定性统计，不推断人群比例、市场规模或因果。数字来自 02-data 与
    04-findings，任何缺项都如实显示为 0 或“未采集”。
    """
    records = evidence.get("records", []) if isinstance(evidence, dict) else []
    by_id = {str(record.get("record_id")): record for record in records}
    chains = reasoning.get("chains", []) if isinstance(reasoning, dict) else []
    chains = [chain for chain in chains if isinstance(chain, dict)]
    lines: list[str] = [
        f"# 语料分析：{study.get('title', '')}",
        "",
        "> 这份报告只描述采集到什么、覆盖到谁，不推算人群比例或市场规模；判断是否成立仍以证据链与人工复核为准。",
        "",
    ]

    # 1. 漏斗
    raw_ids: set[str] = set()
    raw_total = 0
    raw_files = sorted((study_dir / "02-data" / "raw").glob("**/*.jsonl"))
    for path in raw_files:
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                raw_total += 1
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                key = str(item.get("id") or item.get("record_id") or item.get("objectID") or "")
                if key:
                    raw_ids.add(key)
        except OSError:
            continue
    raw_lines = len(raw_ids) or raw_total
    funnel_source = "原始材料去重后的条数（跨批次重复已合并）"
    summary = _collection_summary(study_dir)
    if summary.get("raw_records"):
        try:
            raw_lines = int(summary["raw_records"])
            funnel_source = "采集汇总登记的五批累计口径"
        except (TypeError, ValueError):
            pass
    screened_ids: set[str] = set()
    for path in sorted((study_dir / "02-data").glob("screened-*.jsonl")):
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    screened_ids.add(str(json.loads(line).get("id") or ""))
                except json.JSONDecodeError:
                    continue
        except OSError:
            continue
    judged: set[str] = set()
    judgments = load_json(study_dir / "04-findings" / "demand-judgments.json")
    if isinstance(judgments, list):
        for judgment in judgments:
            if not isinstance(judgment, dict):
                continue
            for key in ("problem_evidence_ids", "solution_evidence_ids", "commercial_evidence_ids", "counter_evidence_ids"):
                for value in judgment.get(key) or []:
                    judged.add(str(value))
    screened_count = len([value for value in screened_ids if value])
    if summary.get("screened_records"):
        try:
            screened_count = int(summary["screened_records"])
        except (TypeError, ValueError):
            pass
    lines.extend([
        "## 1. 采集漏斗", "",
        "| 阶段 | 数量 | 口径 |",
        "|---|---|---|",
        f"| 原始记录 | {raw_lines} | {funnel_source} |",
        f"| 关键词筛选 | {screened_count} | 筛选后去重条数 |",
        f"| 已登记依据 | {len(records)} | 已登记的依据条数 |",
        f"| 进入判断 | {len(judged)} | 判断引用的唯一条数 |",
        "",
    ])

    # 2. 来源与时间
    families: dict[str, int] = {}
    years: dict[str, int] = {}
    channels: dict[str, int] = {}
    for record in records:
        family = str(record.get("source_family") or "未记录").strip() or "未记录"
        families[family] = families.get(family, 0) + 1
        year = _record_time(record)[:4]
        if year.isdigit():
            years[year] = years.get(year, 0) + 1
        channel = str(record.get("source_channel") or "").strip()
        if channel:
            channels[channel] = channels.get(channel, 0) + 1
    total = len(records) or 1
    lines.extend(["## 2. 来源与时间", "", "| 来源 | 条数 | 占比 |", "|---|---|---|"])
    for name, count in sorted(families.items(), key=lambda item: -item[1]):
        lines.append(f"| {PLAN_SOURCE_LABELS.get(name, name)} | {count} | {count / total:.0%} |")
    lines.append("")
    if years:
        lines.append("- 年份分布：" + " · ".join(f"{year} 年 {count} 条" for year, count in sorted(years.items())))
    span = _plan_time_span(records)
    if span:
        lines.append(f"- 时间窗：{span}")
    lines.append("")

    # 3. 用途与强度
    roles: dict[str, int] = {}
    observed = 0
    rejected = 0
    for record in records:
        role = str(record.get("corpus_role") or "").strip()
        label = PLAN_ROLE_LABELS.get(role, "其他")
        roles[label] = roles.get(label, 0) + 1
        level = str(record.get("evidence_level") or "").strip()
        if level in {"E2", "E3", "E4+", "E5"}:
            observed += 1
        if level == "E4-":
            rejected += 1
    lines.extend(["## 3. 语料用途", "", "| 用途 | 条数 | 占比 |", "|---|---|---|"])
    for name, count in sorted(roles.items(), key=lambda item: -item[1]):
        lines.append(f"| {name} | {count} | {count / total:.0%} |")
    lines.append("")
    lines.append(f"- 观察级记录（做过、接受或付费）：{observed} 条；拒绝与反向行为：{rejected} 条。")
    top_families = [name for name, _ in sorted(families.items(), key=lambda item: -item[1])[:3]]
    if top_families:
        lines.extend(["", "### 来源 × 用途", "", "| 用途 | " + " | ".join(PLAN_SOURCE_LABELS.get(name, name) for name in top_families) + " |", "|---|" + "---|" * len(top_families)])
        for role_name, _ in sorted(roles.items(), key=lambda item: -item[1]):
            cells = []
            for family in top_families:
                count = 0
                for record in records:
                    record_role = PLAN_ROLE_LABELS.get(str(record.get("corpus_role") or "").strip(), "其他")
                    record_family = str(record.get("source_family") or "未记录").strip() or "未记录"
                    if record_role == role_name and record_family == family:
                        count += 1
                cells.append(str(count))
            lines.append(f"| {role_name} | " + " | ".join(cells) + " |")
        lines.append("")
    lines.append("")

    # 4. 判断覆盖
    lines.extend(["## 4. 判断覆盖", "", "| 环节 | 引用条数 | 观察条数 | 平台数 | 把握程度 |", "|---|---|---|---|---|"])
    empty_nodes: list[str] = []
    for chain in chains:
        nodes = chain.get("nodes", {}) if isinstance(chain.get("nodes"), dict) else {}
        for node_name in REASONING_NODES:
            node = nodes.get(node_name, {}) if isinstance(nodes.get(node_name), dict) else {}
            node_records = _plan_node_records(node, by_id)
            if not node_records:
                empty_nodes.append(REASONING_NODE_LABELS.get(node_name, node_name))
            marker, strength, _ = _plan_strength(node_records, node_name)
            observed_levels = _plan_observed_levels(node_name)
            observed_count = sum(1 for record in node_records if str(record.get("evidence_level") or "") in observed_levels)
            platforms = {str(record.get("source_family") or "") for record in node_records if record.get("source_family")}
            lines.append(
                f"| {REASONING_NODE_LABELS.get(node_name, node_name)} | {len(node_records)} | {observed_count} | {len(platforms)} | {PLAN_STRENGTH_WORDS.get(marker, marker)} |"
            )
    lines.append("")
    if empty_nodes:
        lines.append("- 还缺依据的环节：" + "、".join(empty_nodes) + "。")
    lines.append("")

    # 5. 集中度与重复
    top_family = max(families.items(), key=lambda item: item[1]) if families else ("", 0)
    top_channel = max(channels.items(), key=lambda item: item[1]) if channels else ("", 0)
    hashes: dict[str, int] = {}
    for record in records:
        value = str(record.get("normalized_text_hash") or "")
        if value:
            hashes[value] = hashes.get(value, 0) + 1
    duplicates = sum(1 for count in hashes.values() if count > 1)
    lines.extend(["## 5. 集中度与重复", ""])
    if top_family[0]:
        lines.append(f"- 最大来源：{PLAN_SOURCE_LABELS.get(top_family[0], top_family[0])}，占 {top_family[1] / total:.0%}。")
    if top_channel[0]:
        lines.append(f"- 最大渠道/子版：{top_channel[0]}，{top_channel[1]} 条。")
    lines.append(f"- 重复文本：{duplicates} 组。")
    if top_family[1] / total > 0.65:
        lines.append("- 提示：单一来源超过三分之二，结论只能算这个平台的观察，不能外推。")
    lines.append("")

    # 6. 反证
    counter_ids: set[str] = set()
    for chain in chains:
        for value in chain.get("counter_evidence_ids") or []:
            counter_ids.add(str(value))
    counter_records = [by_id[value] for value in counter_ids if value in by_id]
    lines.extend(["## 6. 反面信号", ""])
    lines.append(f"- 已登记的反面信号：{len(counter_records)} 条。")
    for record in counter_records[:8]:
        excerpt = str(record.get("text_excerpt") or record.get("evidence_basis") or "").strip()
        lines.append(f"  - {PLAN_SOURCE_LABELS.get(str(record.get('source_family') or ''), str(record.get('source_family') or ''))}：{excerpt[:80]}")
    gaps: list[str] = []
    for chain in chains:
        for item in chain.get("gaps") or []:
            gaps.append(str(item))
    if gaps:
        lines.append("- 已登记的缺口：")
        for item in gaps[:8]:
            lines.append(f"  - {item}")
    lines.append("")

    # 7. 能回答与不能回答
    lines.extend([
        "## 7. 这份数据能回答什么",
        "",
        "- 能回答：谁在什么场景遇到什么问题、他们现在怎么做、哪些做法被反复判无效、这些说法出现在哪个平台。",
        "- 不能回答：这类人占多大比例、市场规模多大、他们愿意为本品付多少钱；最后一条只能靠真实报价与成交来验。",
        "",
    ])
    # 8. 候选主题、机制与重复归并（确定性统计，不改变证据边界）
    stop = set("the and for with that this from are was were you your our not but have has had will can could should about into over under more most some such than then them they their there here what when where which who whom why how all any both each few other own same so too very just also".split())
    topics = _analysis_topics(records, stop)
    if topics:
        lines.extend(["## 8. 候选主题（共现聚合）", ""])
        for index, topic in enumerate(topics, start=1):
            lines.append(
                f"{index}. **{' / '.join(topic['terms'])}**（{topic['record_count']} 条）"
                f" · 例：{', '.join(topic['example_record_ids'])}")
        lines.append("> 共现聚合只是候选主题，不是总体主题比例；需要人工命名与复核。")
        lines.append("")
    mechanisms = _analysis_mechanisms(records)
    if mechanisms:
        lines.extend(["## 9. 机制与转折句（候选）", ""])
        for item in mechanisms[:12]:
            lines.append(
                f"- [{item['kind']}] `{item['record_id']}`（{item['platform']} / {item['evidence_level']}）：{item['text']}")
        lines.append("> 含因果/转折词的句子是候选机制或反证线索，不等于已验证因果。")
        lines.append("")
    duplicates = _analysis_duplicates(records)
    lines.extend([
        "## 10. 重复与独立记录", "",
        f"- 重复组：{len(duplicates['duplicate_groups'])}；重复记录：{duplicates['duplicate_records']}；去重后独立记录：{duplicates['unique_records']}",
        f"> {duplicates['note']}",
        "",
    ])
    lines.extend(_capture_provenance_lines(records, heading="## 11."))
    lines.extend([
        "## 证据边界",
        "",
        "- 本报告只描述采集到什么、覆盖到谁，不推总体比例、市场规模或因果。",
        "- 样本来自公开社区，说话的人不等于目标人群，条数不等于需求强度。",
        "- 判断是否成立仍以研究复核和真实业务行为为准。",
        "",
    ])
    return lines


def _report_risk_lines(reasoning: dict[str, Any] | None, by_id: dict[str, dict[str, Any]]) -> list[str]:
    """One compact risk table; the per-chain detail stays in the method archive."""
    chains = reasoning.get("chains", []) if isinstance(reasoning, dict) else []
    chains = [chain for chain in chains if isinstance(chain, dict)]
    lines = [
        "## 反面信号、缺口与下一步", "",
        "| 链路 | 替代解释与反面信号 | 缺口 | 下一步 / 失败线 |",
        "|---|---|---|---|",
    ]
    if not chains:
        lines.extend(["| — | 尚未建立七节点链 | — | — |", ""])
        return lines
    for chain in chains:
        chain_id = str(chain.get("id") or "PR?")
        alternatives = chain.get("alternative_explanations") or []
        alternative_text = "；".join(str(item) for item in alternatives[:2] if str(item).strip()) if isinstance(alternatives, list) else ""
        counter_ids = chain.get("counter_evidence_ids") or []
        counter_bits = []
        for record_id in counter_ids if isinstance(counter_ids, list) else []:
            record = by_id.get(str(record_id))
            if record is None:
                continue
            counter_bits.append(f"`{record_id}` {_evidence_text(record)[:80]}")
            if len(counter_bits) >= 2:
                break
        signal = "；".join(part for part in (
            alternative_text,
            "反面：" + "；".join(counter_bits) if counter_bits else "",
        ) if part) or "未登记"
        gaps = chain.get("gaps") or []
        gap_text = "；".join(str(item) for item in gaps if str(item).strip()) if isinstance(gaps, list) else ""
        next_test = str(chain.get("next_test") or "").strip()
        failure = str(chain.get("failure_condition") or "").strip()
        action = "；".join(part for part in (
            f"下一步：{next_test}" if next_test else "",
            f"失败线：{failure}" if failure else "",
        ) if part) or "未登记"
        lines.append(
            f"| `{_markdown_cell(chain_id)}` | {_markdown_cell(signal)[:240]} "
            f"| {_markdown_cell(gap_text)[:200]} | {_markdown_cell(action)[:220]} |"
        )
    lines.append("")
    return lines


def _report_decision_lines(reasoning: dict[str, Any] | None, by_id: dict[str, dict[str, Any]]) -> list[str]:
    """Fill the combined report's decision section instead of leaving placeholders."""
    chains = reasoning.get("chains", []) if isinstance(reasoning, dict) else []
    chains = [chain for chain in chains if isinstance(chain, dict)]
    lines = ["## 2. 产品决策", ""]
    decided = [chain for chain in chains if str(chain.get("status") or "") == "decided"]
    if not decided:
        lines.extend([
            "> 没有任何链达到 `decided`。以下是待验证建议与缺口，不是产品/商业决定记录；"
            "“先做哪条”是当前证据下的排序建议，不证明需求、付费或因果。",
            "",
        ])
    else:
        lines.extend([f"> 已记录的 `decided` 链：{', '.join(str(chain.get('id')) for chain in decided)}。"
                      "`decided` 只记录产品/商业选择，不等于发布就绪或商业成功。", ""])
    lines.extend([
        "| 链路 | 当前阶段 | 把握程度 | 建议 | 下一步验证 | 失败线 |",
        "|---|---|---|---|---|---|",
    ])
    for chain in chains:
        chain_records = _plan_chain_records(chain, by_id)
        marker, strength, _ = _plan_strength(chain_records)
        priority = str((chain.get("prioritization") or {}).get("rationale") or "未排序").replace("|", "\\|")
        next_test = str(chain.get("next_test") or "待补").replace("|", "\\|")
        failure = str(chain.get("failure_condition") or "待补").replace("|", "\\|")
        title = str(chain.get("title") or "").replace("|", "\\|")
        lines.append(
            f"| `{chain.get('id', 'PR?')}` {title} | {PLAN_NODE_STATUS_LABELS.get(str(chain.get('status') or ''), '未记录')} "
            f"| {PLAN_STRENGTH_WORDS.get(marker, marker)} | {priority} | {next_test} | {failure} |"
        )
    lines.append("")
    gaps = []
    for chain in chains:
        for gap in chain.get("gaps", []) if isinstance(chain.get("gaps"), list) else []:
            gaps.append(f"- {chain.get('id', 'PR?')}：{gap}")
    if gaps:
        lines.extend(["**待补缺口**", "", *gaps, ""])
    lines.extend([
        "**决定前的最低动作**：先完成上一节各链的下一步验证；任何声称“已验证”的结论都需要方案接受和付费/采购证据，而且证据与判断来自同一项研究。",
        "",
    ])
    return lines
