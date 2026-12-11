"""Askovo package module: ``askovo.chain.economics``."""
from __future__ import annotations

from typing import Any
from decimal import Decimal
from decimal import InvalidOperation
from pathlib import Path
from decimal import ROUND_HALF_UP
import json
import math
import re
import sys

from askovo.chain.schema import load_product_reasoning
from askovo.core.paths import load_json


COST_NAME_PATTERN = re.compile(r"cost|费用|成本", re.IGNORECASE)


TOTAL_COST_PATTERN = re.compile(r"total|合计|总计|sum", re.IGNORECASE)


GROSS_PROFIT_PATTERN = re.compile(r"毛利|gross\s*profit", re.IGNORECASE)


MARGIN_RATE_PATTERN = re.compile(r"毛利\s*率|利润率|margin", re.IGNORECASE)


ROI_PATTERN = re.compile(r"\broi\b|回报率|投资回报", re.IGNORECASE)


PRICE_NAME_PATTERN = re.compile(r"price|pricing|价格|单价|售价|定价|月费|年费|订阅费", re.IGNORECASE)


ECONOMICS_TOLERANCE = Decimal("0.01")


ECONOMICS_RELATIVE_TOLERANCE = Decimal("0.005")


def _decimal_business_value(value: Any) -> Decimal | None:
    """Parse a real number as Decimal; null, text and ranges stay unknown, never zero."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return Decimal(str(value))
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text:
            return None
        try:
            parsed = Decimal(text)
        except InvalidOperation:
            return None
        return parsed if parsed.is_finite() else None
    return None


def _format_decimal(value: Decimal) -> str:
    """Format without binary float residue or scientific notation."""
    if not value.is_finite():
        return str(value)
    if value == value.to_integral_value():
        return format(value.quantize(Decimal("1")), "f")
    return format(value.normalize(), "f")


def _economics_close(expected: Decimal, actual: Decimal) -> bool:
    tolerance = max(ECONOMICS_TOLERANCE, abs(expected) * ECONOMICS_RELATIVE_TOLERANCE)
    return abs(expected - actual) <= tolerance


def _economics_mismatch(metric: str, expected: Decimal, actual: Decimal) -> dict[str, str]:
    return {
        "code": "economics_mismatch",
        "metric": metric,
        "expected": _format_decimal(expected),
        "actual": _format_decimal(actual),
        "delta": _format_decimal(actual - expected),
    }


def _economics_check(
    checks: list[dict[str, Any]],
    mismatches: list[dict[str, Any]],
    kind: str,
    metric: str,
    expected: Decimal,
    actual: Decimal,
) -> None:
    passed = _economics_close(expected, actual)
    checks.append(
        {
            "kind": kind,
            "metric": metric,
            "expected": _format_decimal(expected),
            "actual": _format_decimal(actual),
            "status": "ok" if passed else "mismatch",
        }
    )
    if not passed:
        mismatches.append({**_economics_mismatch(metric, expected, actual), "kind": kind})


def _economics_rate(value: Decimal, metric: str) -> Decimal:
    """Read an explicitly percent-valued rate as a ratio; otherwise keep the declaration as-is."""
    text = metric.casefold()
    percent_hint = "%" in metric or "率" in metric or "percent" in text or "margin" in text
    if percent_hint and value > 1 and value <= 100:
        return value / 100
    return value


def _format_percent(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)}%"


def _format_ratio(value: Decimal) -> str:
    return _format_decimal(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def validate_unit_economics(business: dict[str, Any]) -> dict[str, Any]:
    """Check the business node's declared arithmetic with Decimal.

    Only relationships the node itself declares are checked. Mismatches are
    reported, never rewritten; missing declarations stay unknown, never zero.
    """
    checks: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []
    notes: list[dict[str, str]] = []
    computed: dict[str, dict[str, str]] = {}
    if not isinstance(business, dict):
        business = {}

    prices: list[tuple[str, dict[str, Any], Decimal]] = []
    for index, entry in enumerate(business.get("pricing") or []):
        if not isinstance(entry, dict):
            continue
        amount = _decimal_business_value(entry.get("amount"))
        if amount is None or amount <= 0:
            continue
        prices.append((str(entry.get("model") or f"price-{index + 1}"), entry, amount))

    inputs: list[tuple[dict[str, Any], Decimal, bool]] = []
    for item in business.get("unit_economics_inputs") or []:
        if not isinstance(item, dict):
            continue
        value = _decimal_business_value(item.get("value"))
        if value is None:
            continue
        if not str(item.get("source_ref") or "").strip():
            continue
        name = str(item.get("metric") or "")
        cost_like = bool(
            COST_NAME_PATTERN.search(name) or COST_NAME_PATTERN.search(str(item.get("status") or ""))
        )
        inputs.append((item, value, cost_like))

    for label, entry, amount in prices:
        unit = str(entry.get("unit") or "").strip()
        matched = [
            (item, value, cost_like)
            for item, value, cost_like in inputs
            if str(item.get("unit") or "").strip() == unit
        ]
        computed_entry: dict[str, str] = {}

        volume = None
        for key in ("volume", "units", "quantity"):
            volume = _decimal_business_value(entry.get(key))
            if volume is not None:
                break
        revenue = None
        for key in ("revenue", "total_revenue"):
            revenue = _decimal_business_value(entry.get(key))
            if revenue is not None:
                break

        if volume is not None and revenue is not None:
            _economics_check(checks, mismatches, "revenue", f"{label} · 收入", amount * volume, revenue)
        elif volume is not None:
            computed_entry["revenue"] = _format_decimal(amount * volume)
            notes.append(
                {
                    "code": "revenue_computed",
                    "metric": label,
                    "message": (
                        f"未声明总营收；按 {_format_decimal(amount)} × {_format_decimal(volume)} "
                        f"推得 {computed_entry['revenue']}，仅作计算，不替代声明"
                    ),
                }
            )
        elif revenue is not None:
            computed_entry["volume"] = _format_decimal(revenue / amount)
            notes.append(
                {
                    "code": "volume_implied",
                    "metric": label,
                    "message": (
                        f"未声明数量；按总营收 {_format_decimal(revenue)} ÷ 单价 {_format_decimal(amount)} "
                        f"推得 {computed_entry['volume']}，仅作计算，不替代声明"
                    ),
                }
            )

        costs = [(item, value) for item, value, cost_like in matched if cost_like]
        detail_costs = [
            (item, value)
            for item, value in costs
            if not TOTAL_COST_PATTERN.search(str(item.get("metric") or ""))
        ]
        declared_totals = [
            (item, value)
            for item, value in costs
            if TOTAL_COST_PATTERN.search(str(item.get("metric") or ""))
        ]

        cost_basis: Decimal | None = None
        if detail_costs:
            cost_basis = sum((value for _, value in detail_costs), Decimal("0"))
            for item, declared in declared_totals:
                _economics_check(
                    checks,
                    mismatches,
                    "total_cost",
                    f"{label} · {item.get('metric') or '成本合计'}",
                    cost_basis,
                    declared,
                )
        elif declared_totals:
            cost_basis = sum((value for _, value in declared_totals), Decimal("0"))
            notes.append(
                {
                    "code": "cost_basis_from_declared_total",
                    "metric": label,
                    "message": "只有成本合计、没有分项成本；毛利与毛利率按该合计值计算，成本口径未核验",
                }
            )

        if cost_basis is not None:
            gross_profit = amount - cost_basis
            computed_entry["cost_basis"] = _format_decimal(cost_basis)
            computed_entry["gross_profit"] = _format_decimal(gross_profit)
            computed_entry["margin_rate"] = _format_percent(gross_profit / amount * 100)
            if cost_basis != 0:
                computed_entry["roi"] = _format_ratio(gross_profit / cost_basis)

        for item, value, cost_like in matched:
            name = str(item.get("metric") or "")
            metric_label = f"{label} · {name or '未命名输入'}"
            if cost_like:
                continue
            if MARGIN_RATE_PATTERN.search(name):
                if cost_basis is None:
                    notes.append(
                        {
                            "code": "margin_rate_unchecked",
                            "metric": metric_label,
                            "message": "声明了毛利率，但没有同单位、带来源的成本输入；未做校验",
                        }
                    )
                    continue
                _economics_check(
                    checks,
                    mismatches,
                    "margin_rate",
                    metric_label,
                    (amount - cost_basis) / amount,
                    _economics_rate(value, name),
                )
            elif ROI_PATTERN.search(name):
                if cost_basis is None or cost_basis == 0:
                    notes.append(
                        {
                            "code": "roi_undefined",
                            "metric": metric_label,
                            "message": "成本基础为零或缺失，ROI 无定义；作为缺口保留，不按零计算",
                        }
                    )
                    continue
                _economics_check(
                    checks,
                    mismatches,
                    "roi",
                    metric_label,
                    (amount - cost_basis) / cost_basis,
                    _economics_rate(value, name),
                )
            elif GROSS_PROFIT_PATTERN.search(name):
                if cost_basis is None:
                    notes.append(
                        {
                            "code": "gross_profit_unchecked",
                            "metric": metric_label,
                            "message": "声明了毛利，但没有同单位、带来源的成本输入；未做校验",
                        }
                    )
                    continue
                _economics_check(
                    checks,
                    mismatches,
                    "gross_profit",
                    metric_label,
                    amount - cost_basis,
                    value,
                )
            elif PRICE_NAME_PATTERN.search(name) and value == amount:
                notes.append(
                    {
                        "code": "price_restated_as_input",
                        "metric": metric_label,
                        "message": "金额与定价相同且名称像价格；疑似重复登记，不作为成本参与减法",
                    }
                )
        if computed_entry:
            computed[label] = computed_entry

    if mismatches:
        status = "mismatch"
    elif checks:
        status = "ok"
    else:
        status = "insufficient"
    return {
        "status": status,
        "checks": checks,
        "mismatches": mismatches,
        "notes": notes,
        "computed": computed,
    }


def _numeric_business_value(value: Any) -> float | None:
    """Return a float when the value is a real number; null/text stay unknown, never zero."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip().replace(",", ""))
        except ValueError:
            return None
    return None


def _chain_economics_section(chain: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """Deterministic arithmetic projection of one chain's business node.

    Aggregation rules stay explicit: computation happens only for numeric
    pricing amounts and unit-matched numeric inputs with a source reference;
    "cost-like" grouping is name-based and labeled as indicative. null means
    unknown, never zero; mismatches with declared values are reported, not
    rewritten, and no causal or commercial proof is claimed.
    """
    business = (chain.get("nodes") or {}).get("business") or {}
    lines: list[str] = []
    stats = {
        "id": str(chain.get("id") or "chain"),
        "title": str(chain.get("title") or ""),
        "prices": 0,
        "unit_matched_inputs": 0,
        "unknown_inputs": 0,
        "provenance_warnings": 0,
        "computed": False,
        "validation_status": "insufficient",
        "mismatch_count": 0,
        "mismatches": [],
        "notes": [],
    }
    lines.append(f"## {stats['id']} — {stats['title'] or '（未命名）'}")
    lines.append("")
    lines.append(f"- 收入模型：{business.get('revenue_model') or '未填写'}")
    lines.append(f"- 定价假设：{business.get('pricing_hypothesis') or '未填写'}")
    lines.append("")

    prices: list[tuple[dict[str, Any], Decimal]] = []
    for entry in business.get("pricing") or []:
        if not isinstance(entry, dict):
            continue
        amount = _decimal_business_value(entry.get("amount"))
        ev = ", ".join(str(x) for x in entry.get("evidence_ids") or [])
        shown = _format_decimal(amount) if amount is not None else "未知"
        lines.append(
            f"- 定价：{entry.get('model') or '未命名'} = "
            f"{shown} "
            f"{entry.get('currency') or ''}/{entry.get('unit') or '单位未注明'}"
            f"（{entry.get('term') or '期限未注明'}；证据：{ev or '无'}）"
        )
        if amount is not None and amount > 0:
            prices.append((entry, amount))
    stats["prices"] = len(prices)
    lines.append("")

    inputs = [item for item in business.get("unit_economics_inputs") or [] if isinstance(item, dict)]
    known: list[tuple[dict[str, Any], Decimal, bool]] = []
    unknown: list[dict[str, Any]] = []
    warnings: list[str] = []
    for item in inputs:
        value = _decimal_business_value(item.get("value"))
        has_source = bool(str(item.get("source_ref") or "").strip())
        if value is None:
            unknown.append(item)
            continue
        if not has_source:
            warnings.append(
                f"{item.get('metric') or '未命名'}：数值 {_format_decimal(value)} 缺少 source_ref，不进入计算"
            )
            unknown.append(item)
            continue
        name = str(item.get("metric") or "")
        cost_like = bool(
            COST_NAME_PATTERN.search(name) or COST_NAME_PATTERN.search(str(item.get("status") or ""))
        )
        known.append((item, value, cost_like))
    stats["unknown_inputs"] = len(unknown)
    stats["provenance_warnings"] = len(warnings)

    lines.append("### 单位经济输入（带来源的数值才可计算）")
    lines.append("")
    lines.append("| 输入 | 数值 | 单位 | 来源 |")
    lines.append("|---|---|---|---|")
    for item, value, _cost_like in known:
        lines.append(
            f"| {item.get('metric') or '未命名'} | {_format_decimal(value)} | {item.get('unit') or '未注明'} | "
            f"{item.get('source_ref') or ''} |"
        )
    for item in unknown:
        shown = item.get("value") if item.get("value") is not None else "未知（null 不是 0）"
        lines.append(f"| {item.get('metric') or '未命名'} | {shown} | {item.get('unit') or '未注明'} | 未知/缺来源 |")
    lines.append("")

    for entry, amount in prices:
        unit = str(entry.get("unit") or "").strip()
        matched = [
            (item, value, cost_like)
            for item, value, cost_like in known
            if str(item.get("unit") or "").strip() == unit
        ]
        stats["unit_matched_inputs"] += len(matched)
        model = entry.get("model") or "定价"
        lines.append(f"### 计算：{model}（{_format_decimal(amount)} / {unit or '单位未注明'}）")
        lines.append("")
        if not matched:
            lines.append(f"- 没有单位匹配（unit = “{unit or '未注明'}”）且带来源的数值输入；无法进行任何算术。")
            lines.append("")
            continue
        cost_like = [(item, value) for item, value, is_cost in matched if is_cost]
        for item, value, is_cost in matched:
            name = item.get("metric") or "未命名"
            if is_cost:
                delta = amount - value
                multiple = amount / value if value else None
                multiple_text = f"；{_format_ratio(multiple)}×" if multiple is not None else ""
                lines.append(
                    f"- {name}：{_format_decimal(amount)} − {_format_decimal(value)} = "
                    f"{_format_decimal(delta)}（单位 {unit or '未注明'}）{multiple_text}"
                )
            else:
                text = (
                    f"- {name}：同单位但不是成本项，不参与价格减法"
                    f"（单位 {unit or '未注明'}；数值 {_format_decimal(value)}）"
                )
                if PRICE_NAME_PATTERN.search(str(item.get("metric") or "")) and value == amount:
                    text += "；与定价金额相同，疑似重复登记"
                lines.append(text)
        detail_costs = [
            (item, value)
            for item, value in cost_like
            if not TOTAL_COST_PATTERN.search(str(item.get("metric") or ""))
        ]
        declared_totals = [
            (item, value)
            for item, value in cost_like
            if TOTAL_COST_PATTERN.search(str(item.get("metric") or ""))
        ]
        if detail_costs:
            cost_sum = sum((value for _, value in detail_costs), Decimal("0"))
            margin = (amount - cost_sum) / amount * 100 if amount else None
            names = "、".join(str(item.get("metric")) for item, _ in detail_costs)
            lines.append("")
            lines.append(f"- 指示性成本类合计（仅按名称匹配“cost/成本/费用”：{names}）：{_format_decimal(cost_sum)}")
            if margin is not None:
                lines.append(
                    f"- 指示性毛利：{_format_decimal(amount)} − {_format_decimal(cost_sum)} = "
                    f"{_format_decimal(amount - cost_sum)}（{_format_percent(margin)}）"
                )
        elif declared_totals:
            cost_sum = sum((value for _, value in declared_totals), Decimal("0"))
            names = "、".join(str(item.get("metric")) for item, _ in declared_totals)
            lines.append("")
            lines.append(f"- 声明成本合计（{names}）：{_format_decimal(cost_sum)}（无分项成本可核对）")
        if cost_like:
            lines.append("- 上述合计依赖输入命名与单位一致，不构成成本口径核验；财务评审独立进行。")
            stats["computed"] = True
        lines.append("")

    if warnings:
        lines.append("### 来源缺口")
        lines.append("")
        lines.extend(f"- {text}" for text in warnings)
        lines.append("")

    validation = validate_unit_economics(business)
    stats["validation_status"] = validation["status"]
    stats["mismatch_count"] = len(validation["mismatches"])
    stats["mismatches"] = validation["mismatches"]
    stats["notes"] = validation["notes"]
    lines.append("### 测算校验（声明值与确定性计算）")
    lines.append("")
    if validation["status"] == "mismatch":
        lines.append(
            f"- 状态：发现 {len(validation['mismatches'])} 处声明值与确定性计算不一致"
            "（只报告，不替用户改数；容差 0.01 或 0.5%）。"
        )
        for mismatch in validation["mismatches"]:
            lines.append(
                f"- {mismatch['metric']}：应为 {mismatch['expected']}，"
                f"声明 {mismatch['actual']}，差 {mismatch['delta']}"
            )
    elif validation["status"] == "ok":
        lines.append(f"- 状态：一致（{len(validation['checks'])} 项声明通过容差校验；容差 0.01 或 0.5%）。")
    else:
        lines.append("- 状态：没有可校验的数量声明；只列出确定性计算，未补默认值。")
    for note in validation["notes"]:
        lines.append(f"- 备注：{note['message']}")
    lines.append("")
    lines.append("---")
    lines.append("")
    return lines, stats


def unit_economics_report(reasoning: dict[str, Any], title: str) -> tuple[str, dict[str, Any]]:
    """Render the unit-economics projection for every chain with a business node."""
    chains = [c for c in reasoning.get("chains", []) if isinstance(c, dict)]
    sections: list[str] = []
    stats: list[dict[str, Any]] = []
    for chain in chains:
        if not isinstance(chain.get("nodes") or {}, dict):
            continue
        if "business" not in (chain.get("nodes") or {}):
            continue
        section, chain_stats = _chain_economics_section(chain)
        sections.extend(section)
        stats.append(chain_stats)
    lines = [
        "# 单位经济投影（Unit Economics Projection）",
        "",
        f"> 来自产品与商业判断「{title}」的确定性算术投影。",
        "> 只对 business 节点中带来源引用、单位匹配的数值输入做计算；null 表示未知，不是零。",
        "> 声明值与计算值不一致时只报告，不替用户改数；缺失声明保持未知，不补默认值。",
        "> 本投影不构成商业证明、发布就绪或因果结论；E4/E5 商业证据、财务评审与人工决策保持独立。",
        "",
    ]
    if not sections:
        lines.append("（当前没有包含商业节点的 chain；`askovo chain` 脚手架后填写 business 节点。）")
        lines.append("")
    lines.extend(sections)
    lines.extend([
        "## 边界",
        "",
        "本文件是 business 节点数值输入的算术投影：null 表示未知，不是零；计算成立不等于商业成立。"
        "它不证明需求、付费意愿、市场规模、单位经济可持续、发布就绪或因果；"
        "E4+/E5 商业证据、财务评审与人工决策保持独立。",
        "",
    ])
    return "\n".join(lines), {"chains": stats}


def cli_economics(args: Any) -> int:
    """Project the business node's unit economics; arithmetic only, never proof."""
    try:
        study_dir = Path(args.study_dir).resolve()
        reasoning = load_product_reasoning(study_dir)
        if reasoning is None:
            raise ValueError(
                f"missing {study_dir / '04-findings/product-reasoning.json'}; run askovo chain first"
            )
        study = load_json(study_dir / "study.json") if (study_dir / "study.json").is_file() else {}
        title = str(study.get("title") or "产品推理链") if isinstance(study, dict) else "产品推理链"
        markdown, stats = unit_economics_report(reasoning, title)
        report = study_dir / "06-report" / "unit-economics.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(markdown, encoding="utf-8")
        result = {
            "status": "rendered",
            "chain_file": str(study_dir / "04-findings/product-reasoning.json"),
            "report": str(report),
            "chains": stats["chains"],
            "validation": {
                "status": "insufficient",
                "mismatch_count": 0,
                "mismatches": [],
            },
            "boundary": (
                "算术投影，不构成商业证明；null 表示未知；来源缺口需补证后重算；"
                "声明值与计算值不一致只报告，不替用户改数"
            ),
        }
        statuses = [str(chain.get("validation_status") or "insufficient") for chain in stats["chains"]]
        mismatches: list[dict[str, Any]] = []
        for chain in stats["chains"]:
            for mismatch in chain.get("mismatches") or []:
                mismatches.append({"chain": chain.get("id"), **mismatch})
        if any(status == "mismatch" for status in statuses):
            result["validation"]["status"] = "mismatch"
        elif any(status == "ok" for status in statuses):
            result["validation"]["status"] = "ok"
        result["validation"]["mismatches"] = mismatches
        result["validation"]["mismatch_count"] = len(mismatches)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
