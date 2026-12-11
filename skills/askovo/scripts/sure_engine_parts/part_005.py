# Source fragment 6 of sure_engine.py; executed by the facade.
from __future__ import annotations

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
FORMAL_DELIVERY_KINDS = frozenset({
    "memo", "report", "mrd", "prd", "brd", "ops", "decision", "signoff",
    "plan", "needs", "analysis", "web", "role",
})
EVIDENCE_GATE_VERSION = "askovo-evidence-gate/1"
_EVIDENCE_SOURCE_PREFIXES = (
    "01-sources/", "02-data/", "03-analysis/", "04-findings/", "05-audit/", "06-report/",
)
def _study_source_problem(study_dir: Path, source_ref: str) -> str:
    """Return why a study-relative source reference is unreadable, else ''.

    URLs, platform ids and free-text references are not files; only a
    study-relative path can be re-opened and compared with the reviewed record.
    """
    if not source_ref or "://" in source_ref or not source_ref.startswith(_EVIDENCE_SOURCE_PREFIXES):
        return ""
    path = study_dir / source_ref
    try:
        if not path.is_file():
            return "missing"
        with path.open("rb") as handle:
            handle.read(1)
    except OSError as exc:
        return str(exc)[:160]
    return ""
def evidence_delivery_gate(study_dir: Path, evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    """Decide whether a formal deliverable may be rendered from this evidence store.

    Delivery is the moment a report can look authoritative. Zero registered
    evidence, a registered record whose reviewed source file can no longer be
    read, or a store with no decision-grade record (E1+) must stop formal
    deliverables: the honest output is an evidence-gap note, never a
    conclusion-shaped report (review 2026-11-20, P0-A).
    """
    study_dir = Path(study_dir).resolve()
    evidence = evidence if evidence is not None else _evidence_summary(study_dir)
    records = [record for record in evidence.get("records", []) if isinstance(record, dict)]
    level_counts: dict[str, int] = {}
    unreadable: list[dict[str, str]] = []
    for record in records:
        level = str(record.get("evidence_level") or "unknown")
        level_counts[level] = level_counts.get(level, 0) + 1
        source_ref = str(record.get("source_ref") or "").strip()
        problem = _study_source_problem(study_dir, source_ref)
        if problem:
            unreadable.append({
                "record_id": str(record.get("record_id") or "<unknown>"),
                "source_ref": source_ref,
                "problem": problem,
            })
    decision_grade = sum(count for level, count in level_counts.items() if level != "E0")
    gate: dict[str, Any] = {
        "gate_version": EVIDENCE_GATE_VERSION,
        "checked_at": now(),
        "evidence_count": len(records),
        "collected_count": int(evidence.get("collected_count") or 0),
        "level_counts": dict(sorted(level_counts.items())),
        "decision_grade_count": decision_grade,
        "unreadable_sources": unreadable,
        "gaps": [],
        "reason_code": "",
        "reason": "",
        "next_required_action": "",
    }
    if not records:
        gate["reason_code"] = "EVIDENCE_EMPTY"
        gate["reason"] = (
            "02-data/evidence.jsonl 中没有已登记证据；采集库存"
            f"（{gate['collected_count']} 条）不计入依据。"
        )
        gate["gaps"].append("没有任何已登记（人工审核）证据记录")
        gate["next_required_action"] = (
            "先采集并人工核级证据（`askovo capture` / `askovo import`），"
            "再运行 `askovo check --stage full`。"
        )
    elif unreadable:
        gate["reason_code"] = "EVIDENCE_SOURCE_UNREADABLE"
        gate["reason"] = (
            f"{len(unreadable)} 条已登记证据的原始来源文件缺失或不可读，"
            "无法证明交付依据仍是人工审核过的那一份。"
        )
        gate["gaps"].extend(
            f"`{item['record_id']}` 的来源 `{item['source_ref']}` 不可读（{item['problem']}）"
            for item in unreadable
        )
        gate["next_required_action"] = (
            "恢复或重新采集这些来源，重新执行人工审核（`askovo capture accept`），"
            "再运行 `askovo check --stage full`。"
        )
    elif decision_grade == 0:
        gate["reason_code"] = "EVIDENCE_UNQUALIFIED"
        gate["reason"] = (
            f"{len(records)} 条已登记证据全部为 E0（背景/陈述），没有任何 E1+ 可决策证据。"
        )
        gate["gaps"].append("全部证据为 E0；缺少至少一条 E1+（自述/行为/接受/付费/留存）证据")
        gate["next_required_action"] = (
            "补充或升级到至少 E1+ 证据（`askovo capture accept --observation ...`、"
            "`askovo import`），再运行 `askovo check --stage full`。"
        )
    gate["ok"] = not gate["reason_code"]
    return gate
def _write_evidence_gap(study_dir: Path, kind: str, gate: dict[str, Any]) -> Path:
    """Write the only honest artifact when the evidence gate blocks delivery."""
    out_dir = Path(study_dir) / "06-report"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "evidence-gap.md"
    levels = "、".join(f"{level}×{count}" for level, count in gate["level_counts"].items()) or "无"
    lines = [
        "# 证据缺口说明（不是结论）",
        "",
        f"> 交付请求：`{kind}`。状态：**blocked** — 未生成正式交付物。",
        f"> 证据门：`{gate['gate_version']}`；检查时间：{gate['checked_at']}；原因码：`{gate['reason_code']}`。",
        "",
        "## 为什么没有生成交付物",
        "",
        gate["reason"],
        "",
        "## 证据概况",
        "",
        f"- 已登记证据：{gate['evidence_count']} 条（等级分布：{levels}）",
        f"- 可决策证据（E1+）：{gate['decision_grade_count']} 条",
        f"- 仅采集未评级：{gate['collected_count']} 条（采集 ≠ 证据，不计入依据）",
        "",
        "## 缺口",
        "",
        *[f"- {item}" for item in gate["gaps"]],
        "",
        "## 合法下一动作",
        "",
        gate["next_required_action"],
        "",
        "## 边界",
        "",
        "本文件只说明证据缺口，不构成市场、需求、产品、商业、发布或合规结论；"
        "补齐证据并重新运行 `askovo check --stage full` 与 `askovo deliver` 后，才会生成正式交付物。",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
def _language_review(text: str, kind: str) -> dict[str, Any] | None:
    """Optional shared-language review; absence is reported as None, not a pass."""
    try:
        import shared_capabilities
    except ImportError:
        return None
    module = shared_capabilities.content_module("language")
    if module is None:
        return None
    profile = "technical" if kind in {"analysis", "lifecycle", "role", "tracker"} else "business"
    try:
        result = module.audit_text(text, profile=profile)
    except Exception:
        return None
    return result if isinstance(result, dict) else None
def _apply_language_gate(result: dict[str, Any], language_review: dict[str, Any] | None,
                         kind: str) -> dict[str, Any]:
    """Attach the review; block business narratives that still speak in engine terms."""
    if language_review is None:
        return result
    result["language_review"] = language_review
    result["language_ok"] = bool(language_review.get("ok"))
    if not result["language_ok"] and kind in {"plan", "needs", "memo", "report"}:
        result["status"] = "blocked"
        result["reason_code"] = "BUSINESS_LANGUAGE_BLOCKED"
        result["reason"] = "正文含内部术语或技术表达；先把它们移到附录或改成业务语言。"
    return result
def _deliver_artifact(
    study_dir: Path,
    kind: str = "memo",
    audit: Any | None = None,
    role_id: str | None = None,
    industry: str | None = None,
    deliverable_id: str | None = None,
    chain_id: str | None = None,
    evidence: dict[str, Any] | None = None,
    baseline: str | Path | None = None,
) -> dict[str, Any]:
    study_dir = study_dir.resolve()
    study = load_json(study_dir / "study.json")
    route = study.get("route") or {}
    evidence = evidence if evidence is not None else _evidence_summary(study_dir)
    by_id = {str(record.get("record_id")): record for record in evidence.get("records", [])}
    reasoning = load_product_reasoning(study_dir)
    if audit is not None and hasattr(audit, "as_dict"):
        audit_info = audit.as_dict()
    elif isinstance(audit, dict):
        audit_info = audit
    else:
        # Direct library callers do not get a fresh pass silently: absence of an
        # audit is reported as not_run, not as a successful audit.
        audit_info = {"status": "not_run", "generated_at": "", "checks": []}
    audit_status = str(audit_info.get("status") or "not_run")
    audit_failed = audit_status != "pass"
    out_dir = study_dir / "06-report"
    out_dir.mkdir(parents=True, exist_ok=True)
    if kind in FORMAL_DELIVERY_KINDS:
        gate = evidence_delivery_gate(study_dir, evidence=evidence)
        if not gate["ok"]:
            gap_path = _write_evidence_gap(study_dir, kind, gate)
            return {
                "status": "blocked",
                "kind": kind,
                "audit_status": audit_status,
                "reason_code": gate["reason_code"],
                "reason": gate["reason"],
                "evidence_count": gate["evidence_count"],
                "level_counts": gate["level_counts"],
                "gap_path": str(gap_path),
                "next_required_action": gate["next_required_action"],
                "boundary": "证据门只阻断正式交付物，不评价已有证据质量，也不构成任何结论。",
                "gate": gate,
            }
    if kind == "lifecycle":
        workplan_path = study_dir / "01-sources" / "role-workbench" / "workplan.json"
        workplan = load_json(workplan_path) if workplan_path.is_file() else None
        projection = role_catalog.project_lifecycle(study, reasoning, workplan, audit_status)
        path = out_dir / "lifecycle-board.md"
        path.write_text(projection["markdown"], encoding="utf-8")
        return {
            "status": "written", "path": str(path), "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "workplan_bound": projection["workplan_bound"],
            "catalog_sha256": projection["catalog_sha256"],
            "assignment_count": projection["assignment_count"],
            "handoff_edge_count": projection["handoff_edge_count"],
            "work_status_counts": projection["work_status_counts"],
            "canonical_projection": True,
        }
    if kind == "role":
        if not role_id:
            return {"status": "blocked", "kind": kind, "audit_status": audit_status, "reason": "--role is required for a role projection"}
        if reasoning is None:
            return {"status": "blocked", "kind": kind, "audit_status": audit_status, "reason": "no canonical product-reasoning chain exists; role delivery cannot author one"}
        workplan_path = study_dir / "01-sources" / "role-workbench" / "workplan.json"
        workplan = load_json(workplan_path) if workplan_path.is_file() else None
        projection = role_catalog.project_role_deliverable(
            study, reasoning, evidence, role_id, industry, deliverable_id, audit_status,
            workplan=workplan, chain_id=chain_id,
        )
        path = out_dir / f"role-{projection['deliverable_id']}.md"
        path.write_text(projection["markdown"], encoding="utf-8")
        return {
            "status": "written",
            "path": str(path),
            "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "evidence_count": evidence["count"],
            "role_id": projection["role_id"],
            "deliverable_id": projection["deliverable_id"],
            "industry_id": projection["industry_id"],
            "projected_chain_ids": projection["projected_chain_ids"],
            "chain_id": chain_id or (projection["projected_chain_ids"][0] if len(projection["projected_chain_ids"]) == 1 else None),
            "catalog_sha256": projection["catalog_sha256"],
            "workplan_bound": projection["workplan_bound"],
            "workplan": str(workplan_path) if workplan is not None else None,
            "canonical_projection": True,
            "work_notes_separate": True,
        }
    if kind == "tracker":
        path = out_dir / "postlaunch-tracker.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["version", "metric", "numerator", "denominator", "window", "guardrail", "owner", "status", "note", "chain_id", "node_id", "intervention_id", "learning", "next_action", "delivery_status", "outcome_status", "causal_status"])
            owner = str((study.get("decision") or {}).get("owner") or "待确认")
            chains = reasoning.get("chains", []) if isinstance(reasoning, dict) else []
            for chain in chains if isinstance(chains, list) else []:
                if not isinstance(chain, dict):
                    continue
                states = chain.get("supporting_states", {})
                delivery_status = str(states.get("delivery", {}).get("status", "unplanned")) if isinstance(states, dict) else "unplanned"
                outcome_status = str(states.get("outcome", {}).get("status", "unmeasured")) if isinstance(states, dict) else "unmeasured"
                causal_status = str(states.get("causal", {}).get("status", "not-claimed")) if isinstance(states, dict) else "not-claimed"
                nodes = chain.get("nodes", {})
                if not isinstance(nodes, dict):
                    continue
                for node_name, field_name in (("feature", "acceptance_conditions"), ("product", "acceptance_criteria"), ("business", "success_metrics")):
                    node = nodes.get(node_name, {})
                    if not isinstance(node, dict):
                        continue
                    for criterion in node.get(field_name, []):
                        numerator = ""
                        denominator = ""
                        window = ""
                        guardrail = "反证：" + ",".join(str(item) for item in chain.get("counter_evidence_ids", []))
                        note = node.get("statement", "")
                        if node_name == "business" and isinstance(criterion, dict):
                            numerator = str(criterion.get("numerator") or "")
                            denominator = str(criterion.get("denominator") or "")
                            window = str(criterion.get("window") or "")
                            guardrail = str(criterion.get("guardrail") or guardrail)
                            note = f"{criterion.get('definition', note)}；目标：{criterion.get('target', '待确认')}"
                            criterion = str(criterion.get("metric_id") or criterion.get("definition") or "business_metric")
                        writer.writerow([
                            "planned", criterion, numerator, denominator, window,
                            guardrail, owner, chain.get("status", "planned"), note,
                            chain.get("id", ""), node_name, "", "", chain.get("next_test", ""),
                            delivery_status, outcome_status, causal_status,
                        ])
        return {"status": "written", "path": str(path), "kind": kind}

    if kind == "web":
        delta_status: dict[str, Any] | None = None
        try:
            import research_delta
            delta_status = research_delta.status(study_dir)
        except (OSError, ValueError, ImportError):
            delta_status = None
        rendered = web_surface.render(
            study_dir,
            study=study,
            reasoning=reasoning,
            evidence=evidence,
            audit_info=audit_info,
            delta_status=delta_status,
            funnel=_collection_summary(study_dir),
            helpers={
                "strength": _plan_strength,
                "basis": _plan_basis,
                "source_label": _plan_source_label,
                "time_span": _plan_time_span,
            },
        )
        return {
            "status": "written",
            "path": rendered["path"],
            "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "evidence_count": evidence["count"],
            "product_reasoning": product_reasoning_summary(reasoning),
            "assets_copied": len(rendered["assets"]),
            "warnings": rendered["warnings"],
            "number_stale": rendered["layers"]["number_stale"],
        }
    titles = {"memo": "决策备忘", "report": "产品推理报告", "mrd": "MRD 市场需求文档", "prd": "PRD 产品需求文档", "brd": "BRD 商业需求文档", "ops": "用户运营交付", "decision": "决策包 Decision Package", "signoff": "干系人签收页", "plan": "业务方案 Business Plan", "analysis": "语料分析 Corpus Analysis"}
    title = titles.get(kind, "交付物")
    if kind == "needs":
        baseline_reasoning = None
        baseline_ref = ""
        if baseline:
            baseline_reasoning, baseline_ref = needs_delivery.load_baseline(baseline)
        comparison = (
            needs_delivery.compare(reasoning, baseline_reasoning)
            if baseline_reasoning is not None else None
        )
        path = out_dir / "needs.md"
        text = needs_delivery.render(
            study, reasoning, evidence, audit_status,
            baseline=baseline_reasoning, baseline_ref=baseline_ref,
        )
        language_review = _language_review(text, kind)
        path.write_text(text, encoding="utf-8")
        result = {
            "status": "written",
            "path": str(path),
            "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "evidence_count": evidence["count"],
            "product_reasoning": product_reasoning_summary(reasoning),
            "baseline": baseline_ref or None,
            "comparison": comparison,
        }
        return _apply_language_gate(result, language_review, kind)
    if kind == "plan":
        path = out_dir / "plan.md"
        text = "\n".join(_plan_lines(study, reasoning, evidence, audit_status)) + "\n"
        language_review = _language_review(text, kind)
        path.write_text(text, encoding="utf-8")
        result = {
            "status": "written",
            "path": str(path),
            "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "evidence_count": evidence["count"],
            "product_reasoning": product_reasoning_summary(reasoning),
        }
        return _apply_language_gate(result, language_review, kind)
    if kind == "analysis":
        path = out_dir / "analysis.md"
        text = "\n".join(_analysis_lines(study, reasoning, evidence, study_dir)) + "\n"
        language_review = _language_review(text, kind)
        path.write_text(text, encoding="utf-8")
        result = {
            "status": "written",
            "path": str(path),
            "kind": kind,
            "audit_status": audit_status,
            "evidence_count": evidence["count"],
        }
        return _apply_language_gate(result, language_review, kind)
    if kind == "decision":
        path = out_dir / "decision-package.md"
        text = "\n".join(_decision_package_lines(study, reasoning, evidence, audit_status)) + "\n"
        language_review = _language_review(text, kind)
        path.write_text(text, encoding="utf-8")
        result = {
            "status": "written",
            "path": str(path),
            "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "evidence_count": evidence["count"],
            "product_reasoning": product_reasoning_summary(reasoning),
        }
        return _apply_language_gate(result, language_review, kind)
    if kind == "signoff":
        if reasoning is not None and audit_failed:
            return {
                "status": "blocked",
                "kind": kind,
                "audit_status": audit_status,
                "reason": "full audit failed or was not run; a sign-off page cannot be issued",
                "checks": [c for c in audit_info.get("checks", []) if c.get("status") == "fail"],
            }
        if reasoning is None:
            return {
                "status": "blocked",
                "kind": kind,
                "audit_status": audit_status,
                "reason": "no product-reasoning chain exists; run askovo chain before sign-off",
            }
        path = out_dir / "signoff.md"
        text = _signoff_page(study, reasoning, study_dir, audit_status=audit_status)
        language_review = _language_review(text, kind)
        path.write_text(text, encoding="utf-8")
        result = {
            "status": "written",
            "path": str(path),
            "kind": kind,
            "audit_status": audit_status,
            "audit_generated_at": audit_info.get("generated_at", ""),
            "evidence_count": evidence["count"],
            "product_reasoning": product_reasoning_summary(reasoning),
        }
        return _apply_language_gate(result, language_review, kind)
    lines = [
        f"# {title}：{study.get('title', '')}",
        "",
        f"> 状态：草稿（未签收）。产品类型：{route.get('domain_label') or _study_labels(study)[0]}；"
        f"阶段：{route.get('stage_label') or _study_labels(study)[1]}。",
        f"> 复核状态：{PLAN_AUDIT_STATUS_LABELS.get(audit_status, audit_status)}（生成时间：{audit_info.get('generated_at') or '未运行'}）。",
        "",
    ]
    if kind == "report":
        funnel = _collection_summary(study_dir)
        methods = ", ".join(study.get("selected_methods", [])) or "未登记"
        sample_bits = []
        if funnel.get("raw_records"):
            sample_bits.append(f"原始 {funnel.get('raw_records')} 条")
        if funnel.get("screened_records"):
            sample_bits.append(f"筛选 {funnel.get('screened_records')} 条")
        sample_bits.append(f"编码 {evidence.get('count', 0)} 条")
        lines.extend(
            [
                "## 研究方法与样本（支撑层）",
                "",
                f"- 方法：{methods}",
                f"- 样本与流失：{' → '.join(sample_bits)}（漏斗与偏差见语料分析报告）",
                "",
            ]
        )
    lines.extend(["## 1. 产品与商业判断", ""])
    if reasoning is not None:
        lines.extend(_product_chain_lines(reasoning, include_gaps=kind not in {"memo", "report"}, business_view=True))
    else:
        lines.extend(
            [
                "尚未建立 `04-findings/product-reasoning.json`。先补齐“场景 → 用户 → 痛点 → 需求 → 特性 → 产品 → 商业”，再交付产品与商业结论。",
                "",
            ]
        )
    if kind == "brd" and reasoning is not None:
        lines.extend(_brd_decision_lines(reasoning))
    elif kind == "mrd" and reasoning is not None:
        lines.extend(_mrd_lines(reasoning))
    elif kind == "prd" and reasoning is not None:
        lines.extend(_prd_lines(reasoning))
    elif kind == "ops" and reasoning is not None:
        lines.extend(_user_ops_lines(reasoning))
    elif kind == "report" and reasoning is not None:
        lines.extend(_report_decision_lines(reasoning, by_id))
    else:
        if reasoning is not None:
            chains = reasoning.get("chains", [])
            first = next((item for item in chains if isinstance(item, dict)), {}) if isinstance(chains, list) else {}
            nodes = first.get("nodes", {}) if isinstance(first.get("nodes"), dict) else {}
            product = nodes.get("product", {}) if isinstance(nodes.get("product"), dict) else {}
            business = nodes.get("business", {}) if isinstance(nodes.get("business"), dict) else {}
            lines.extend(
                [
                    "## 2. 产品决策",
                    "",
                    f"- 产品判断：{_gap_or_value(product.get('statement'), '无法判断这次交付什么', '补写产品节点的一句话结论', compact=True)}",
                    f"- 商业判断：{_gap_or_value(business.get('statement'), '无法判断是否值得投入', '补写商业节点的一句话结论', compact=True)}",
                    "- 取舍与代价：以第 1 节推理链与文末的替代解释、缺口为准，本节不另拟结论。",
                    "",
                ]
            )
        else:
            lines.extend(
                [
                    "## 2. 产品决策",
                    "",
                    "本次交付没有可投影的七节点推理链，因此本节不生成建议。"
                    "先建立 `04-findings/product-reasoning.json` 的场景 → 用户 → 痛点 → 需求 → 特性 → 产品 → 商业，再交付决策建议。",
                    "",
                ]
            )
    lines.extend(
        [
            "## 依据清单",
            "",
            "| 依据 | 类型 | 记录形式 | 说明 |",
            "|---|---|---|---|",
        ]
    )
    for record in _delivery_records(reasoning, evidence):
        basis = str(
            record.get("evidence_basis")
            or record.get("title")
            or _evidence_text(record)
            or ""
        )[:120].replace("|", "\\|")
        lines.append(
            f"| `{record.get('record_id')}` | {_business_claim(_evidence_claim(record))} | "
            f"{_business_form(_evidence_form(record))} | {basis} |"
        )
    if not evidence["records"]:
        lines.append("| — | — | — | 尚无导入证据 |")
    unresolved = _unresolved_chain_references(reasoning, evidence)
    if unresolved:
        lines.append("")
        lines.append(
            "链条引用了未评级/未登记的记录（仅存在于采集库或不存在），不得计入依据："
            + ", ".join(f"`{value}`" for value in unresolved)
        )
    if reasoning is not None:
        lines.extend(_report_risk_lines(reasoning, by_id))
    else:
        lines.extend(
            [
                "",
                "## 反面信号、缺口与下一步",
                "",
                "尚未建立推理主链，暂无已登记的反证、缺口与下一验证；先补齐七环节，再回到本节。",
                "",
            ]
        )
    lines.extend(
        [
            "",
            "## 附录：依据概况",
            "",
            f"- 记录数：{evidence['count']}",
            f"- 已采集但未复核的记录：{evidence.get('collected_count', 0)}（采集不等于依据）",
            f"- 按记录形式：{json.dumps(evidence['by_form'], ensure_ascii=False)}",
            f"- 按判断类型：{json.dumps(evidence['by_claim'], ensure_ascii=False)}",
            f"- 复核：{'已运行' if audit else '未运行'}",
            "",
            "## 证据边界",
            "",
            "- 本交付物不证明总体比例、市场规模或因果；证据强度不替代需求到特性、特性到产品的推导理由。",
            "- 可用性、工程性能、商业与安全结论分别有各自证据要求。",
            f"- 完整检查：{PLAN_AUDIT_STATUS_LABELS.get(audit_status, audit_status)}；未通过时本文件不能作为已审核结论或签收依据。",
        ]
    )
    filename = "user-ops" if kind == "ops" else kind
    path = out_dir / f"{filename}.md"
    text = "\n".join(lines) + "\n"
    language_review = _language_review(text, kind)
    path.write_text(text, encoding="utf-8")
    result = {
        "status": "written",
        "path": str(path),
        "kind": kind,
        "evidence_count": evidence["count"],
        "product_reasoning": product_reasoning_summary(reasoning),
    }
    return _apply_language_gate(result, language_review, kind)
def _delivery_audit_info(audit: Any | None) -> dict[str, Any]:
    if audit is not None and hasattr(audit, "as_dict"):
        return audit.as_dict()
    if isinstance(audit, dict):
        return audit
    return {"status": "not_run", "generated_at": "", "checks": []}
def _with_chat_summary(
    study_dir: Path,
    kind: str,
    result: dict[str, Any],
    audit: Any | None,
    evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Attach one canonical, structured and readable projection to every result."""
    study_dir = Path(study_dir).resolve()
    try:
        study = load_json(study_dir / "study.json")
        if not isinstance(study, dict):
            study = {}
    except (OSError, json.JSONDecodeError, ValueError):
        study = {}
    try:
        reasoning = load_product_reasoning(study_dir)
    except (OSError, json.JSONDecodeError, ValueError):
        reasoning = None
    if evidence is None:
        try:
            evidence = _evidence_summary(study_dir)
        except (OSError, ValueError):
            evidence = {"count": 0, "records": [], "collected_count": 0, "collected_records": [], "by_form": {}, "by_claim": {}}
    result["chat_summary"] = delivery_projection.build_chat_summary(
        study_dir,
        kind,
        result,
        study=study,
        reasoning=reasoning,
        evidence=evidence,
        audit_info=_delivery_audit_info(audit),
    )
    return result
def deliver(
    study_dir: Path,
    kind: str = "memo",
    audit: Any | None = None,
    role_id: str | None = None,
    industry: str | None = None,
    deliverable_id: str | None = None,
    chain_id: str | None = None,
    baseline: str | Path | None = None,
) -> dict[str, Any]:
    # One delivery run, one evidence-store read: the artifact and its chat
    # summary must see the same snapshot even if files change mid-run.
    evidence = _evidence_summary(Path(study_dir).resolve())
    result = _deliver_artifact(
        study_dir, kind, audit=audit, role_id=role_id, industry=industry, deliverable_id=deliverable_id, chain_id=chain_id,
        evidence=evidence, baseline=baseline,
    )
    return _with_chat_summary(study_dir, kind, result, audit, evidence=evidence)
def delivery_error(study_dir: Path, kind: str, error: Exception) -> dict[str, Any]:
    """Return an honest no-artifact projection for CLI/MCP execution failures."""
    result = {
        "status": "error",
        "kind": kind,
        "reason": f"{type(error).__name__}: {error}",
    }
    return _with_chat_summary(
        Path(study_dir), kind, result,
        {"status": "error", "generated_at": "", "checks": [
            {"id": "delivery", "status": "fail", "detail": result["reason"]},
        ]},
    )
def doctor() -> int:
    checks: list[tuple[str, bool, str]] = []
    try:
        catalog = method_catalog()
        checks.append(("method-catalog", True, f"{len(catalog['methods'])} methods"))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        checks.append(("method-catalog", False, str(exc)))
        catalog = {"methods": []}
    try:
        packs = domain_packs()
        checks.append(("domain-packs", len(packs) == 5, f"{len(packs)} domains"))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        checks.append(("domain-packs", False, str(exc)))
        packs = {}
    role_errors = role_catalog.validate_catalog()
    checks.append((
        "role-catalog",
        not role_errors,
        "80 roles; 10 lifecycles; 11 industries" if not role_errors else "; ".join(role_errors[:5]),
    ))
    try:
        platform_data = platform_catalog()
        platform_ids = {str(item.get("id")) for item in platform_data.get("platforms", [])}
        required = {"github", "reddit", "instagram", "amazon"}
        checks.append(
            (
                "platform-catalog",
                required.issubset(platform_ids),
                f"{len(platform_ids)} sources; missing {sorted(required - platform_ids) or 'none'}",
            )
        )
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        checks.append(("platform-catalog", False, str(exc)))
    try:
        notes = field_notes_catalog()["notes"]
        problems = field_note_problems()
        checks.append((
            "platform-field-notes",
            not problems,
            f"{len(notes)} notes" if not problems else "; ".join(problems[:3]),
        ))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        checks.append(("platform-field-notes", False, str(exc)))
    try:
        strategies = strategy_catalog()
        strategy_issues = strategy_problems()
        checks.append((
            "collection-strategies",
            not strategy_issues,
            f"{len(strategies)} strategies" if not strategy_issues else "; ".join(strategy_issues[:3]),
        ))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        checks.append(("collection-strategies", False, str(exc)))
    try:
        policy_issues = runtime_policy_problems()
        cdp_count = sum(1 for item in platform_index().values() if item.get("cdp"))
        checks.append((
            "cdp-runtime-policies",
            not policy_issues,
            f"{cdp_count} CDP platforms" if not policy_issues else "; ".join(policy_issues[:3]),
        ))
    except (OSError, json.JSONDecodeError, ValueError, RuntimeError) as exc:
        checks.append(("cdp-runtime-policies", False, str(exc)))
    try:
        collection_issues = collection_policy_problems()
        collection_count = len(collection_policy_catalog())
        checks.append((
            "collection-policies",
            not collection_issues,
            f"{collection_count} platforms" if not collection_issues
            else "; ".join(collection_issues[:3]),
        ))
    except (OSError, json.JSONDecodeError, ValueError, RuntimeError) as exc:
        checks.append(("collection-policies", False, str(exc)))
    ids = {str(item.get("id")) for item in catalog.get("methods", []) if isinstance(item, dict)}
    missing: list[str] = []
    for name, pack in packs.items():
        for stage_name, stage in (pack.get("stages") or {}).items():
            for method_id in stage.get("methods", []):
                if method_id not in ids:
                    missing.append(f"{name}.{stage_name}:{method_id}")
    checks.append(("pack-method-refs", not missing, "; ".join(missing[:5]) or "all resolve"))
    try:
        registry = load_json(ASSETS / "open-source-connectors.json")
        expired = [
            str(item.get("id")) for item in registry.get("connectors", [])
            if isinstance(item, dict) and connector_review_expired(item)
        ]
        checks.append(("connector-policy-review", not expired, ", ".join(expired) or "all current"))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        checks.append(("connector-policy-review", False, str(exc)))
    checks.append(("version", bool(VERSION and VERSION != "dev"), VERSION))
    for name, ok, detail in checks:
        print(f"[{'ok' if ok else 'FAIL'}] {name} {detail}".rstrip())
    return 0 if all(ok for _, ok, _ in checks) else 1
def platform_catalog() -> dict[str, Any]:
    path = ASSETS / "platform-catalog.json"
    data = load_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("platforms"), list):
        raise ValueError(f"invalid platform catalog: {path}")
    return data
def platform_index() -> dict[str, dict[str, Any]]:
    return {str(item["id"]): item for item in platform_catalog()["platforms"] if isinstance(item, dict) and item.get("id")}
FIELD_NOTES_PATH = ASSETS / "platform-field-notes.json"
FIELD_NOTE_REQUIRED = (
    "id", "platform", "channel", "restriction", "symptom", "solution",
    "artifact", "verification", "cdp",
)
def _registry_artifact_path(artifact: Any) -> Path:
    """Resolve a registry artifact path in both checkout and installed runtime.

    Registry entries use repo-relative paths (`skills/askovo/...`) because the
    skill folder is what ships. A wheel installs that folder as
    `askovo/runtime/`, so `REPO_ROOT / artifact` does not exist there; the
    prefix maps onto ``SKILL_ROOT`` instead of failing the doctor.
    """
    raw = Path(str(artifact))
    if raw.is_absolute():
        return raw
    candidate = REPO_ROOT / raw
    if candidate.exists():
        return candidate
    parts = raw.parts
    if len(parts) >= 3 and parts[0] == "skills" and parts[1] == "askovo":
        mapped = SKILL_ROOT.joinpath(*parts[2:])
        if mapped.exists():
            return mapped
    return candidate
def field_notes_catalog() -> dict[str, Any]:
    data = load_json(FIELD_NOTES_PATH)
    if not isinstance(data, dict) or not isinstance(data.get("notes"), list):
        raise ValueError(f"invalid platform field notes: {FIELD_NOTES_PATH}")
    return data
