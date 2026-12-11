"""Askovo package module: ``askovo.planning.status_report``."""
from __future__ import annotations

from typing import Any
from collections import Counter
from pathlib import Path
import argparse
import csv
from datetime import datetime
import json
import sys
from datetime import timezone

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import sure_engine  # noqa: E402

from askovo.audit.models import _load_json
from askovo.audit.reporting import audit_payload
from askovo.audit.study_audit import audit_study
from askovo.planning.signals import _compute_signals


def _aggregate_manifests(manifest_dir: Path) -> dict[str, Any]:
    result: dict[str, Any] = {
        "runs": 0,
        "invalid_manifests": 0,
        "requested_records": 0,
        "reached_records": 0,
        "written_records": 0,
        "connectors": [],
        "platforms": [],
        "stop_reasons": {},
    }
    if not manifest_dir.is_dir():
        return result
    connectors: set[str] = set()
    platforms: set[str] = set()
    stop_reasons: Counter[str] = Counter()
    for path in sorted(manifest_dir.glob("*.json")):
        try:
            manifest = _load_json(path)
        except (OSError, json.JSONDecodeError):
            result["invalid_manifests"] += 1
            continue
        if not isinstance(manifest, dict):
            result["invalid_manifests"] += 1
            continue
        result["runs"] += 1
        for field_name in ("requested_records", "reached_records", "written_records"):
            legacy_name = field_name.removesuffix("_records")
            try:
                result[field_name] += int(manifest.get(field_name, manifest.get(legacy_name, 0)))
            except (TypeError, ValueError):
                continue
        connector_id = str(manifest.get("connector_id", "")).strip()
        platform = str(manifest.get("platform", "")).strip()
        if connector_id and "待填写" not in connector_id:
            connectors.add(connector_id)
        if platform and "待填写" not in platform:
            platforms.add(platform)
        stop_reason = str(manifest.get("stop_reason", "")).strip()
        if stop_reason and "待填写" not in stop_reason:
            stop_reasons[stop_reason] += 1
    result["connectors"] = sorted(connectors)
    result["platforms"] = sorted(platforms)
    result["stop_reasons"] = dict(sorted(stop_reasons.items()))
    return result


def _format_int(value: Any) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return str(value)


def _format_percent(value: Any) -> str:
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return str(value)


def _render_report(
    root: Path,
    study: dict[str, Any],
    signals: dict[str, Any],
    manifests: dict[str, Any],
    audit_payload: dict[str, Any] | None,
    judgments: list[Any],
    feasibility: dict[str, Any] | None,
) -> str:
    plan = study.get("plan", {}) if isinstance(study.get("plan"), dict) else {}
    decision = study.get("decision", {})
    scope = study.get("scope", {})
    gates = study.get("quality_gates", {})
    audit_status = (audit_payload or {}).get("status", "missing")
    failed_checks = [
        f"{check.get('id', '?')}: {check.get('detail', '')}"
        for check in (audit_payload or {}).get("checks", [])
        if isinstance(check, dict) and check.get("status") == "fail"
    ]
    lines: list[str] = []
    lines.append(f"# {study.get('title', '用户需求研究')} — 调研报告")
    lines.append("")
    lines.append(
        f"- 研究编号：`{study.get('study_id', '')}`　方法版本：`{study.get('method_version', '')}`"
    )
    lines.append(f"- 生成时间：{datetime.now(timezone.utc).isoformat(timespec='seconds')}")
    if audit_status == "pass":
        lines.append("- 阶段检查：**通过**（结构与证据链门槛通过，不证明总体比例）")
    else:
        lines.append(f"- 阶段检查：**未通过（{audit_status}）**。未通过项：")
        for check in failed_checks[:10]:
            lines.append(f"  - {check}")
        lines.append("  在通过 `check --stage full` 之前，本报告的结论只能停留在研究状态输出。")
    lines.append("")

    lines.append("## 1. 研究定位")
    lines.append("")
    if plan:
        lines.append(f"- 研究目标：{plan.get('goal', '')}")
        region = plan.get("region", "")
        market = plan.get("market", "")
        lines.append(f"- 研究范围：`{region}`" + (f"（标注市场：`{market}`，作为采样语境而非常住地）" if market else "（作为采样语境而非常住地）"))
        lines.append(f"- 样本容量目标：{_format_int(plan.get('sample_target', 0))}（采集上限，不是独立用户数）")
        quotas = plan.get("platform_quotas", {})
        if isinstance(quotas, dict) and quotas:
            quota_text = "、".join(
                f"{platform} {_format_int(value)}" for platform, value in sorted(quotas.items())
            )
            lines.append(f"- 平台配额：{quota_text}")
    lines.append(f"- 决策问题：{decision.get('question', '')}")
    options = decision.get("options", [])
    if options:
        lines.append(f"- 决策选项：{'；'.join(str(option) for option in options)}")
    deadline = decision.get("deadline", "")
    if deadline:
        lines.append(f"- 决策期限：{deadline}")
    window = scope.get("source_time_window", {})
    if isinstance(window, dict) and window.get("start"):
        lines.append(f"- 来源时间窗：{window.get('start', '')} 至 {window.get('end', '')}")
    hypotheses = study.get("hypotheses", [])
    if hypotheses:
        lines.append("")
        lines.append("研究假设：")
        for hypothesis in hypotheses:
            if isinstance(hypothesis, dict):
                lines.append(
                    f"- **{hypothesis.get('id', '')}** {hypothesis.get('statement', '')}"
                    f"（证伪条件：{hypothesis.get('falsified_if', '')}）"
                )
    lines.append("")

    lines.append("## 2. 产品与商业判断")
    lines.append("")
    reasoning_path = root / "04-findings" / "product-reasoning.json"
    reasoning = None
    if reasoning_path.is_file():
        try:
            loaded_reasoning = _load_json(reasoning_path)
            if isinstance(loaded_reasoning, dict):
                reasoning = loaded_reasoning
        except (OSError, json.JSONDecodeError):
            reasoning = None
    if reasoning is not None:
        lines.extend(sure_engine._product_chain_lines(reasoning))
    else:
        lines.append("尚未建立产品推理链；运行 `askovo chain STUDY`，不要用数据量替代产品推导。")
        lines.append("")

    lines.append("## 3. 数据来源与采集（服务推理缺口）")
    lines.append("")
    lines.append("| 证据角色 | 来源平台 | 路线 | 目标量 | 访问状态 | 已知偏差 | 服务节点 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    source_plan_path = root / "01-sources" / "source-plan.csv"
    if source_plan_path.is_file():
        with source_plan_path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                lines.append(
                    f"| {row.get('corpus_role', '')} | {row.get('source_family', '')} | "
                    f"{row.get('route_or_query', '')} | {row.get('target_records', '')} | "
                    f"{row.get('access_status', '')} | {row.get('known_bias', '')} | {row.get('reasoning_nodes', '')} |"
                )
    if manifests.get("runs"):
        lines.append("")
        lines.append(
            f"采集执行：{manifests['runs']} 次运行，请求 {_format_int(manifests['requested_records'])} 条、"
            f"触达 {_format_int(manifests['reached_records'])} 条、写入 {_format_int(manifests['written_records'])} 条。"
        )
        if manifests.get("connectors"):
            lines.append(f"使用连接器：{', '.join(f'`{c}`' for c in manifests['connectors'])}。")
        if manifests.get("stop_reasons"):
            stop_text = "；".join(
                f"{reason} ×{count}" for reason, count in manifests["stop_reasons"].items()
            )
            lines.append(f"停止原因：{stop_text}。")
    else:
        lines.append("")
        lines.append("尚未记录任何采集 manifest；采集量数据缺失。")
    lines.append("")

    lines.append("## 4. 数据质量与关键信号")
    lines.append("")
    total = signals.get("record_count", 0)
    lines.append(
        f"证据库共 {_format_int(total)} 条记录（唯一 ID {_format_int(signals.get('unique_record_ids', 0))} 个，"
        f"唯一来源引用 {_format_int(signals.get('unique_source_refs', 0))} 个）。"
    )
    time_range = signals.get("time_range", {})
    if time_range.get("earliest"):
        lines.append(
            f"来源时间跨度：{time_range.get('earliest')} 至 {time_range.get('latest')}"
            f"（{time_range.get('span_days')} 天）；最大单月占比 {_format_percent(time_range.get('top_month_share'))}"
            f"（{time_range.get('top_month')}）。"
        )
    lines.append("")
    lines.append("证据等级分布：")
    lines.append("")
    lines.append("| 证据等级 | 记录数 | 占比 |")
    lines.append("| --- | --- | --- |")
    for level, count in signals.get("evidence_levels", {}).items():
        share = (count / total) if total else 0
        lines.append(f"| {level} | {_format_int(count)} | {_format_percent(share)} |")
    lines.append("")
    lines.append("证据角色覆盖：")
    lines.append("")
    lines.append("| 证据角色 | 记录数 | 占比 |")
    lines.append("| --- | --- | --- |")
    for role, count in signals.get("corpus_roles", {}).items():
        share = (count / total) if total else 0
        lines.append(f"| {role} | {_format_int(count)} | {_format_percent(share)} |")
    chain = signals.get("chain_readiness", {})
    lines.append("")
    lines.append(
        f"链条就绪度：问题链（E1/E2）{chain.get('problem_E1_E2', 0)} 条；方案链（E3）"
        f"{chain.get('solution_E3', 0)} 条；商业/行为链（E4+/E5）{chain.get('commercial_E4p_E5', 0)} 条；"
        f"反证（E4−）{chain.get('counter_E4m', 0)} 条。"
    )
    gate_report = signals.get("gates", {})
    if gate_report:
        lines.append("")
        lines.append("质量门槛：")
        lines.append("")
        lines.append("| 门槛 | 要求 | 观察 | 状态 |")
        lines.append("| --- | --- | --- | --- |")
        min_gate = gate_report.get("min_evidence_records", {})
        if min_gate:
            lines.append(
                f"| 最小证据量 | {_format_int(min_gate.get('required', 0))} | "
                f"{_format_int(min_gate.get('observed', 0))} | {min_gate.get('status', '')} |"
            )
        family_gate = gate_report.get("max_source_family_share", {})
        if family_gate:
            lines.append(
                f"| 单一来源家族占比上限 | {_format_percent(family_gate.get('limit', 0))} | "
                f"{_format_percent(family_gate.get('observed', 0))} | {family_gate.get('status', '')} |"
            )
        duplicate_gate = gate_report.get("max_normalized_duplicate_rate", {})
        if duplicate_gate:
            lines.append(
                f"| 重复率上限 | {_format_percent(duplicate_gate.get('limit', 0))} | "
                f"{_format_percent(duplicate_gate.get('observed', 0))} | {duplicate_gate.get('status', '')} |"
            )
        for role, item in gate_report.get("required_corpus_roles", {}).items():
            lines.append(
                f"| 角色覆盖：{role} | 需要 ≥1 | {_format_int(item.get('observed', 0))} | {item.get('status', '')} |"
            )
    lexicon_yield_path = root / "04-findings" / "lexicon-yield.json"
    if lexicon_yield_path.is_file():
        try:
            lexicon_yield = _load_json(lexicon_yield_path)
        except (OSError, json.JSONDecodeError):
            lexicon_yield = None
        if isinstance(lexicon_yield, dict):
            lines.append("")
            lines.append("### 命名前研究信号（词表产出）")
            lines.append("")
            path_yield = lexicon_yield.get("grounding_path_yield", {})
            path_bits = []
            for path, item in path_yield.items():
                if isinstance(item, dict) and (
                    item.get("lexicon_terms") or item.get("evidence_records")
                ):
                    path_bits.append(
                        f"{path}（词 {item.get('lexicon_terms', 0)} 个 / 证据 "
                        f"{_format_int(item.get('evidence_records', 0))} 条）"
                    )
            if path_bits:
                lines.append("词表按路径产出：" + "；".join(path_bits) + "。")
            fossils = lexicon_yield.get("demand_fossil_records", 0)
            lines.append(f"需求化石（替代行为 E2 证据）：{_format_int(fossils)} 条。")
            zero_terms = lexicon_yield.get("zero_yield_terms", [])
            if zero_terms:
                lines.append(f"零产出词（需要重设路线或降级状态）：{', '.join(zero_terms)}。")
            sufficiency = lexicon_yield.get("sufficiency", {})
            if isinstance(sufficiency, dict) and sufficiency.get("status") != "not_evaluated":
                insufficient = sufficiency.get("insufficient_terms", [])
                if insufficient:
                    lines.append(
                        f"存量数据充分性：**不足**（低于每词最低 {sufficiency.get('min_per_term')} 条）："
                        + ", ".join(insufficient)
                        + "。需要按计划路线补采。"
                    )
                else:
                    lines.append(
                        f"存量数据充分性：通过（每词 ≥ {sufficiency.get('min_per_term')} 条）。"
                    )
            lines.append(
                "边界：proto-词簇是 E1 发现信号；替代行为是 E2 需求化石；维度白区与文献锚点是 E0 语境，"
                "单独任何一项都不构成对特定方案的接受证据。"
            )
    lines.append("")

    lines.append("## 5. 需求判断")
    lines.append("")
    if judgments:
        lines.append("| 编号 | 判断 | 状态 | 置信 | 问题/方案/商业/反证链 | 缺口 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for judgment in judgments:
            if not isinstance(judgment, dict):
                continue
            chains = (
                f"{len(judgment.get('problem_evidence_ids', []))}/"
                f"{len(judgment.get('solution_evidence_ids', []))}/"
                f"{len(judgment.get('commercial_evidence_ids', []))}/"
                f"{len(judgment.get('counter_evidence_ids', []))}"
            )
            gaps = len(judgment.get("gaps", []))
            lines.append(
                f"| {judgment.get('id', '')} | {judgment.get('title', '')} | "
                f"{judgment.get('status', '')} | {judgment.get('confidence', '')} | {chains} | {gaps} |"
            )
        next_tests = [
            f"- **{judgment.get('id', '')}**：{judgment.get('next_test', '')}"
            for judgment in judgments
            if isinstance(judgment, dict) and judgment.get("next_test")
        ]
        if next_tests:
            lines.append("")
            lines.append("下一步验证：")
            lines.extend(next_tests)
    else:
        lines.append("尚无需求判断；研究还未进入决策阶段。")
    lines.append("")

    lines.append("## 6. 反证与缺口")
    lines.append("")
    blocked = []
    if feasibility and isinstance(feasibility.get("platforms"), list):
        blocked = [
            item
            for item in feasibility["platforms"]
            if isinstance(item, dict) and item.get("status") not in {"enabled"}
        ]
    if blocked:
        lines.append("不可用路线（已审查、保持禁用）：")
        for item in blocked:
            lines.append(
                f"- {item.get('platform', '')}（{item.get('status', '')}）：{item.get('reason', '')}"
            )
        lines.append("")
    missing_roles = [
        role
        for role, item in gate_report.get("required_corpus_roles", {}).items()
        if item.get("status") != "pass"
    ]
    if missing_roles:
        lines.append(f"证据角色缺口：{', '.join(missing_roles)}。")
    if chain.get("counter_E4m", 0) == 0 and total:
        lines.append("证据库中没有 E4− 反证记录；`validated` 判断目前无法通过反证要求。")
    prohibited = scope.get("prohibited_inferences", [])
    if prohibited:
        lines.append("")
        lines.append("禁止推断：")
        for item in prohibited:
            lines.append(f"- {item}")
    lines.append("")

    lines.append("## 7. 结论边界")
    lines.append("")
    insights_path = root / "04-findings" / "insights.md"
    if insights_path.is_file():
        lines.append("### 关键发现（Agent 洞察）")
        lines.append("")
        lines.append(insights_path.read_text(encoding="utf-8").strip())
        lines.append("")
    else:
        lines.append(
            "尚未生成 `04-findings/insights.md`；本报告只包含确定性信号，"
            "场景与语义层发现由 Agent 按 runbook 补充。"
        )
    lines.append("")
    lines.append(
        "本报告基于便利样本与配置门槛。记录数不是用户数，检索地区不是常住地，"
        "任何比例都不能外推为总体市场规模。CLI 通过只说明结构与证据链检查通过，"
        "不证明需求真实性、代表性或因果。"
    )
    return "\n".join(lines) + "\n"


def command_report(args: argparse.Namespace) -> int:
    root = Path(args.study_dir).resolve()
    study_path = root / "study.json"
    if not study_path.is_file():
        print(f"missing study.json under {root}", file=sys.stderr)
        return 2
    try:
        study = _load_json(study_path)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"cannot parse study.json: {exc}", file=sys.stderr)
        return 2
    if not isinstance(study, dict):
        print("study.json must contain an object", file=sys.stderr)
        return 2

    try:
        # Reports must reflect current artifacts, not stale latest.json/signals.json files.
        signals = _compute_signals(root, study)
        audit_payload: dict[str, Any] | None = audit_study(root, "full").as_dict()
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"cannot audit current study artifacts: {exc}", file=sys.stderr)
        return 2

    judgments: list[Any] = []
    judgments_path = root / "04-findings" / "demand-judgments.json"
    if judgments_path.is_file():
        try:
            loaded = _load_json(judgments_path)
            if isinstance(loaded, list):
                judgments = loaded
        except (OSError, json.JSONDecodeError):
            judgments = []

    feasibility = None
    feasibility_path = root / "01-sources" / "feasibility.json"
    if feasibility_path.is_file():
        try:
            loaded_feasibility = _load_json(feasibility_path)
            if isinstance(loaded_feasibility, dict):
                feasibility = loaded_feasibility
        except (OSError, json.JSONDecodeError):
            feasibility = None

    manifests = _aggregate_manifests(root / "01-sources" / "manifests")
    report_text = _render_report(
        root, study, signals, manifests, audit_payload, judgments, feasibility
    )
    output = Path(args.output) if args.output else root / "06-report" / "research-status.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report_text, encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "written",
                "report": str(output),
                "audit_status": audit_payload.get("status"),
                "judgments": len(judgments),
                "manifest_runs": manifests.get("runs", 0),
                "meaning": (
                    "The report assembles configured artifacts. It does not certify truth, "
                    "representativeness, market size, or causality."
                ),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0
