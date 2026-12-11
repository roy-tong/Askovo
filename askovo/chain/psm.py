"""Askovo package module: ``askovo.chain.psm``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import csv
import json
import sys

from askovo.chain.economics import _numeric_business_value
from askovo.core.paths import load_json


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


def cli_psm(args: Any) -> int:
    """Van Westendorp PSM projection from a four-question CSV export."""
    csv_path = Path(args.input)
    if not csv_path.is_file():
        print(f"PSM input not found: {csv_path}", file=sys.stderr)
        return 2
    try:
        study_dir = Path(args.study_dir).resolve()
        try:
            study_meta = load_json(study_dir / "study.json")
        except (OSError, json.JSONDecodeError):
            study_meta = None
        study_ref = str(study_meta.get("study_id") or "") if isinstance(study_meta, dict) else ""
        currency = str(getattr(args, "currency", "") or "未注明币种")
        markdown, stats = psm_report(csv_path, currency, study_ref)
        report = study_dir / "06-report" / "pricing-psm.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(markdown, encoding="utf-8")
        result = {
            "status": "rendered",
            "report": str(report),
            "valid_rows": stats["valid_rows"],
            "rejected_rows": stats["rejected_rows"],
            "intersections": stats.get("intersections"),
            "boundary": "陈述意向投影，不是付费行为证据；不能直接 validated 商业节点",
        }
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    points = result.get("intersections") or {}
    computable = [key for key in ("pmc", "opp", "idp", "pme") if points.get(key) is not None]
    if result["valid_rows"] < 2 or not computable:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        print("insufficient valid rows or no computable intersection; check the CSV and sample design", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
