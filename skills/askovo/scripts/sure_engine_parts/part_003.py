# Source fragment 4 of sure_engine.py; executed by the facade.
from __future__ import annotations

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
PSM_COLUMN_ALIASES: dict[str, str] = {
    "too_cheap": "too_cheap", "toocheap": "too_cheap", "太便宜": "too_cheap",
    "cheap": "cheap", "便宜": "cheap",
    "expensive": "expensive", "贵": "expensive",
    "too_expensive": "too_expensive", "tooexpensive": "too_expensive", "太贵": "too_expensive",
}
def _parse_psm_rows(csv_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse a van Westendorp CSV into valid rows and rejected rows."""
    valid: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        raw_fields = [(str(f or "").strip()) for f in (reader.fieldnames or [])]
        mapping = {PSM_COLUMN_ALIASES.get(f.lower(), f.lower()): f for f in raw_fields}
        missing = [key for key in ("too_cheap", "cheap", "expensive", "too_expensive") if key not in mapping]
        if missing:
            raise ValueError(f"PSM CSV 缺少列：{', '.join(missing)}（需要 too_cheap/cheap/expensive/too_expensive）")
        for index, row in enumerate(reader, start=2):
            respondent = str(row.get(mapping.get("respondent_id") or mapping.get("id") or "") or f"row{index}").strip()
            values: dict[str, float] = {}
            broken = False
            for key in ("too_cheap", "cheap", "expensive", "too_expensive"):
                number = _numeric_business_value(row.get(mapping[key]))
                if number is None or number < 0:
                    rejected.append({"respondent": respondent, "reason": f"{key} 非数值"})
                    broken = True
                    break
                values[key] = number
            if broken:
                continue
            if not (values["too_cheap"] <= values["cheap"] <= values["expensive"] <= values["too_expensive"]):
                rejected.append({"respondent": respondent, "reason": "四价排序不满足 太便宜≤便宜≤贵≤太贵"})
                continue
            values["respondent"] = respondent
            valid.append(values)
    return valid, rejected
def _psm_intersections(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute van Westendorp curve intersections on the observed price grid."""
    count = len(rows)
    grid = sorted({row[key] for row in rows for key in ("too_cheap", "cheap", "expensive", "too_expensive")})

    def share_at_or_above(key: str, price: float) -> float:
        return sum(1 for row in rows if row[key] >= price) / count

    def share_at_or_below(key: str, price: float) -> float:
        return sum(1 for row in rows if row[key] <= price) / count

    curves = {
        "too_cheap": lambda p: share_at_or_above("too_cheap", p),
        "cheap": lambda p: share_at_or_above("cheap", p),
        "expensive": lambda p: share_at_or_below("expensive", p),
        "too_expensive": lambda p: share_at_or_below("too_expensive", p),
    }

    def crossing(first: str, second: str) -> float | None:
        """Interpolate across the sign change, spanning any zero plateau in between."""
        last_positive: tuple[float, float] | None = None
        last_negative: tuple[float, float] | None = None
        for price in grid:
            difference = curves[first](price) - curves[second](price)
            if difference > 0:
                if last_negative is not None:
                    base, base_diff = last_negative
                    return base + (price - base) * (base_diff / (base_diff - difference))
                last_positive = (price, difference)
            elif difference < 0:
                if last_positive is not None:
                    base, base_diff = last_positive
                    return base + (price - base) * (base_diff / (base_diff - difference))
                last_negative = (price, difference)
        return None

    return {
        "n": count,
        "pmc": crossing("too_cheap", "expensive"),
        "opp": crossing("too_cheap", "too_expensive"),
        "idp": crossing("cheap", "expensive"),
        "pme": crossing("cheap", "too_expensive"),
    }
def psm_report(csv_path: Path, currency: str, study_ref: str = "") -> tuple[str, dict[str, Any]]:
    """Van Westendorp price-sensitivity projection with explicit intent boundaries."""
    valid, rejected = _parse_psm_rows(csv_path)
    result: dict[str, Any] = {"valid_rows": len(valid), "rejected_rows": len(rejected)}
    lines = [
        "# 价格敏感度（van Westendorp PSM）投影",
        "",
        "> 四问口径：太便宜 / 便宜 / 贵 / 太贵。交点由样本累积分布线性插值得出。",
        "> PSM 是陈述意向，不是付费行为：结果不能直接作为商业节点 validated 证据（E4/E5 需一方付费证据），",
        "> 竞品标价也不是自有定价证据。样本代表性、购买意向偏差与货币口径需人工评审。",
        "> 交点结论如需计入商业节点：回写 business.pricing 并引用一条注册的 E4-（陈述意向）证据，",
        "> 否则 `askovo check` 会提示 pricing-psm.md 是游离报告。",
        "",
        f"- 输入：{csv_path.name}；有效 {len(valid)} 行，剔除 {len(rejected)} 行",
        f"- 币种标注：{currency}",
        f"- 归属 study：{study_ref or '未注明（未在 study 目录内运行，不关联 study 契约）'}",
        "",
    ]
    if rejected:
        lines.append("### 剔除行（最多列 10 条）")
        lines.append("")
        lines.extend(f"- {item['respondent']}：{item['reason']}" for item in rejected[:10])
        lines.append("")
    if valid:
        points = _psm_intersections(valid)
        result["intersections"] = points
        labels = {
            "pmc": "PMC 边际廉价点（too_cheap × expensive）",
            "opp": "OPP 最优价格点（too_cheap × too_expensive）",
            "idp": "IDP 无差异价格点（cheap × expensive）",
            "pme": "PME 边际昂贵点（cheap × too_expensive）",
        }
        lines.append("### 交点")
        lines.append("")
        for key, label in labels.items():
            value = points[key]
            lines.append(f"- {label}：{value:.2f} {currency}" if value is not None else f"- {label}：无交点")
        if points["pmc"] is not None and points["pme"] is not None and points["pmc"] < points["pme"]:
            lines.append(f"- 可接受价格区间（PMC, PME）：{points['pmc']:.2f} – {points['pme']:.2f} {currency}")
        lines.append("")
    else:
        result["intersections"] = None
        lines.append("（没有有效行，无法计算交点。）")
        lines.append("")
    return "\n".join(lines), result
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
_PLAN_STRENGTH_OBSERVED = {"E2", "E3", "E4+", "E5"}  # observed behavior/acceptance/payment; E4- is counter behavior
_PLAN_STRENGTH_WITH_LEADS = _PLAN_STRENGTH_OBSERVED | {"E1"}
def _plan_strength_level(record: dict[str, Any]) -> str:
    return str(record.get("evidence_level") or "").strip().upper()
def _plan_strength_families(records: list[dict[str, Any]]) -> set:
    families: set = set()
    for record in records:
        families.add(str(record.get("source_family") or "").strip() or "未记录")
    return families
def _evidence_text(record: dict[str, Any]) -> str:
    """Canonical evidence stores `text_excerpt`; imported/legacy rows may store text/body/content.

    `title` is deliberately not a fallback here: a title-only issue is not
    reproducible evidence text, even though normalization may preserve the title
    for display.
    """
    return str(
        record.get("text")
        or record.get("text_excerpt")
        or record.get("body")
        or record.get("selftext")
        or record.get("content")
        or record.get("quote")
        or record.get("message")
        or record.get("comment")
        or record.get("evidence_basis")
        or ""
    ).strip()
def _evidence_form(record: dict[str, Any]) -> str:
    """Fall back to corpus_role: canonical records do not carry evidence_form."""
    return str(record.get("evidence_form") or record.get("corpus_role") or "unknown").strip() or "unknown"
_CLAIM_BY_LEVEL = {
    "E0": "context", "E1": "need", "E2": "need", "E3": "acceptance",
    "E4+": "commercial", "E5": "commercial", "E4-": "counter",
}
BUSINESS_CLAIM_WORDS = {
    "need": "需求线索",
    "acceptance": "方案接受",
    "commercial": "付费/使用",
    "counter": "反面信号",
    "context": "背景",
}
BUSINESS_FORM_WORDS = {
    "open_scene": "场景自述",
    "direct_solution": "直接使用",
    "substitute_rejector": "替代或拒绝",
    "post_purchase_support": "已购维护",
    "control": "对照",
    "interview": "访谈",
    "prototype_test": "原型试用",
    "behavior_log": "行为记录",
    "control_survey": "对照问卷",
}
def _business_claim(value: Any) -> str:
    return BUSINESS_CLAIM_WORDS.get(str(value or ""), str(value or "未标注"))
def _business_form(value: Any) -> str:
    return BUSINESS_FORM_WORDS.get(str(value or ""), str(value or "未记录"))
def _evidence_claim(record: dict[str, Any]) -> str:
    """Use an explicit claim_type, else derive a coarse one from the evidence level."""
    explicit = str(record.get("claim_type") or "").strip()
    if explicit:
        return explicit
    level = str(record.get("evidence_level") or "").strip().upper()
    return _CLAIM_BY_LEVEL.get(level, "未标注")
MEASUREMENT_INTEGRITY_VALUES = ("confirmed_source", "self_reported", "unverified", "conflicted")
BEHAVIOR_KIND_VALUES = (
    "statement",
    "problem_behavior",
    "solution_acceptance",
    "commercial_intent",
    "commercial_transaction",
    "attention_metric",
)
CLAIM_ELIGIBILITY_VALUES = ("problem", "solution", "commercial", "descriptive_only", "none")
_COMMERCE_TRANSACTION_CONFIRMING = {"verified_purchase", "transaction_linked"}
_COMMERCE_TRANSACTION_WEAKENING = {"vine_free_product", "incentivized_disclosed", "unknown"}
_KICKSTARTER_TRANSACTION_CONFIRMING = {"charged", "fulfilled", "refunded", "dropped"}
_KICKSTARTER_INTENT_STATUSES = {"pledged", "pledge_adjusted"}
_ATTENTION_CONTENT_TYPES = {"tracker_snapshot", "funding_snapshot", "rating_only"}
def _first_field(record: dict[str, Any], *names: str) -> str:
    """Return the first non-empty normalized value among the given field names."""
    for name in names:
        value = str(record.get(name) or "").strip().lower()
        if value:
            return value
    return ""
def _explicit_measurement_integrity(record: dict[str, Any]) -> str:
    explicit = str(record.get("measurement_integrity") or "").strip().lower()
    return explicit if explicit in MEASUREMENT_INTEGRITY_VALUES else ""
def _derive_measurement_integrity(record: dict[str, Any]) -> str:
    """数值/记录真实性：显式人工标注优先，否则按来源特征确定性派生。"""
    explicit = _explicit_measurement_integrity(record)
    if explicit:
        return explicit
    form = _first_field(record, "evidence_form")
    if "self_report" in form:
        return "self_reported"
    commerce_status = _first_field(record, "commerce_transaction_status")
    if commerce_status:
        if commerce_status in _COMMERCE_TRANSACTION_CONFIRMING:
            return "confirmed_source"
        if commerce_status == "unverified":
            return "unverified"
        if commerce_status in _COMMERCE_TRANSACTION_WEAKENING:
            return "self_reported"
    kickstarter_status = _first_field(record, "commercial_status")
    if kickstarter_status:
        if kickstarter_status in _KICKSTARTER_TRANSACTION_CONFIRMING or kickstarter_status == "public_aggregate":
            return "confirmed_source"
        if kickstarter_status in _KICKSTARTER_INTENT_STATUSES:
            return "self_reported"
    # 采集管线带回可回查定位（来源 URL + 采集运行号）→ 来源可核实
    if str(record.get("source_url") or "").strip() and str(record.get("collection_run_id") or "").strip():
        return "confirmed_source"
    return "unverified"
def _derive_behavior_kind(record: dict[str, Any]) -> str:
    """行为类型：从内容特征派生（显式标注优先），不从 evidence_level 派生。"""
    explicit = str(record.get("behavior_kind") or "").strip().lower()
    if explicit in BEHAVIOR_KIND_VALUES:
        return explicit
    claim_type = _first_field(record, "claim_type")
    form = _first_field(record, "evidence_form")
    if claim_type == "attention_metric" or form == "attention_metric":
        return "attention_metric"
    content_type = _first_field(
        record,
        "content_type",
        "source_content_type",
        "commerce_content_type",
        "kickstarter_content_type",
    )
    if content_type in _ATTENTION_CONTENT_TYPES:
        return "attention_metric"
    if claim_type == "commercial_transaction" or form in {"transaction", "purchase"}:
        return "commercial_transaction"
    if commerce_status := _first_field(record, "commerce_transaction_status"):
        if commerce_status in _COMMERCE_TRANSACTION_CONFIRMING:
            return "commercial_transaction"
    if content_type in {"pledge_record", "refund_record", "fulfillment_record"}:
        return "commercial_transaction"
    if claim_type == "commercial_intent" or form == "commercial_intent":
        return "commercial_intent"
    if _first_field(record, "commercial_status") in _KICKSTARTER_INTENT_STATUSES:
        return "commercial_intent"
    if claim_type in {"acceptance", "solution"} or form in {"acceptance", "solution"}:
        return "solution_acceptance"
    if claim_type in {"problem", "need"} or form in {"problem_behavior", "problem"}:
        return "problem_behavior"
    if str(record.get("corpus_role") or "").strip().lower() in {"substitute_rejector"}:
        return "problem_behavior"
    if str(record.get("corpus_role") or "").strip().lower() in {"direct_solution", "post_purchase_support"}:
        return "solution_acceptance"
    return "statement"
def _derive_claim_eligibility(measurement_integrity: str, behavior_kind: str) -> tuple[str, bool]:
    """结论资格（派生）：返回 (claim_eligibility, review_required)。

    高风险关联（商业交易但来源不可核实）不授予 commercial，必须人工审核。
    """
    if measurement_integrity == "conflicted":
        return "none", True
    if behavior_kind == "attention_metric":
        # 注意力指标只能作描述性观测，任何来源真实都不改变这一点
        return ("descriptive_only" if measurement_integrity == "confirmed_source" else "none"), False
    if behavior_kind == "commercial_transaction":
        if measurement_integrity == "confirmed_source":
            return "commercial", False
        # 「已付款」陈述但来源 unverified/self_reported：不得作为商业证据
        return "none", True
    if behavior_kind == "commercial_intent":
        # 意向/锚点/聚合只支撑描述，不授予商业结论资格
        return ("descriptive_only" if measurement_integrity in {"confirmed_source", "self_reported"} else "none"), False
    if behavior_kind == "problem_behavior":
        return ("problem" if measurement_integrity in {"confirmed_source", "self_reported"} else "none"), False
    if behavior_kind == "solution_acceptance":
        return ("solution" if measurement_integrity in {"confirmed_source", "self_reported"} else "none"), False
    # statement：陈述本身可作描述性事实，但不支撑问题/方案/商业结论
    return ("descriptive_only" if measurement_integrity == "confirmed_source" else "none"), False
