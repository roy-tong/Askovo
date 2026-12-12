"""Markdown views and CLI for the IPD product-portfolio artifact."""
from __future__ import annotations

from pathlib import Path
from typing import Any
import json
import sys

from askovo.portfolio.product_portfolio import (
    template,
    validate_product_portfolio,
    portfolio_warnings,
    derive_product_portfolio,
)


def _cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(_cell(cell) for cell in row) + " |")
    return lines


def _names(data: dict[str, Any], key: str, id_field: str) -> dict[str, str]:
    return {
        str(item.get(id_field)): str(item.get(key) or "")
        for item in data.get("products", [])
        if isinstance(item, dict) and item.get(id_field)
    }


def _full_markdown(data: dict[str, Any]) -> str:
    data = derive_product_portfolio(data)
    scope = data.get("portfolio_scope") if isinstance(data.get("portfolio_scope"), dict) else {}
    derived = data.get("derived") if isinstance(data.get("derived"), dict) else {}
    names = _names(data, "name", "product_id")
    lines = [f"# 产品组合研究：{scope.get('name') or '未命名组合'}", ""]
    lines.extend(
        [
            f"- 组合负责人：{scope.get('owner') or '未登记'}",
            f"- 时间窗：{(scope.get('time_window') or {}).get('start', '')} – {(scope.get('time_window') or {}).get('end', '')}",
            f"- 产品：{'、'.join(names.get(str(item), str(item)) for item in scope.get('products') or []) or '未登记'}",
            f"- 共享资产：{'、'.join(str(item) for item in scope.get('shared_assets') or []) or '未登记'}",
            f"- 决策节奏：{scope.get('decision_cadence') or '未登记'}",
            "",
        ]
    )

    lines.extend(["## 1. 组合地图", ""])
    matrix = derived.get("portfolio_matrix") or []
    if matrix:
        lines.extend(
            _table(
                ["产品", "阶段", "市场", "需求数", "路线图项"],
                [
                    [
                        item.get("product"),
                        item.get("stage"),
                        "、".join(market.get("name") or market.get("market_id") for market in item.get("markets") or []),
                        item.get("requirement_count"),
                        item.get("roadmap_count"),
                    ]
                    for item in matrix
                ],
            )
        )
    else:
        lines.append("（未登记产品。）")
    lines.append("")

    lines.extend(["## 2. 市场机会", ""])
    markets = [item for item in data.get("markets", []) if isinstance(item, dict)]
    if markets:
        lines.extend(
            _table(
                ["市场", "定义", "买方角色", "购买过程", "竞争", "证据状态"],
                [
                    [
                        item.get("name"),
                        item.get("definition"),
                        "、".join(str(value) for value in item.get("buyer_roles") or []),
                        item.get("buying_process"),
                        "、".join(str(value) for value in item.get("competition") or []),
                        item.get("evidence_status"),
                    ]
                    for item in markets
                ],
            )
        )
    else:
        lines.append("（未登记市场。）")
    lines.append("")

    lines.extend(["## 3. 客户需求", ""])
    requirements = [item for item in data.get("requirements", []) if isinstance(item, dict)]
    if requirements:
        lines.extend(
            _table(
                ["产品", "客户分群", "任务", "痛点", "需求", "优先级", "证据状态"],
                [
                    [
                        names.get(str(item.get("product_id")), item.get("product_id")),
                        item.get("segment"),
                        item.get("job"),
                        item.get("pain"),
                        item.get("need"),
                        item.get("priority"),
                        item.get("status"),
                    ]
                    for item in requirements
                ],
            )
        )
    else:
        lines.append("（未登记客户需求。）")
    lines.append("")

    lines.extend(["## 4. 产品 Charter", ""])
    products = [item for item in data.get("products", []) if isinstance(item, dict)]
    if products:
        lines.extend(
            _table(
                ["产品", "阶段", "目标客户", "问题", "价值", "产品边界", "商业模式", "投资假设", "状态"],
                [
                    [
                        item.get("name"),
                        item.get("stage"),
                        item.get("target_segment"),
                        item.get("problem"),
                        item.get("value_proposition"),
                        item.get("product_boundary"),
                        item.get("business_model"),
                        item.get("investment_hypothesis"),
                        item.get("status"),
                    ]
                    for item in products
                ],
            )
        )
    else:
        lines.append("（未登记产品 Charter。）")
    lines.append("")

    lines.extend(["## 5. 能力地图", ""])
    capabilities = [item for item in data.get("capabilities", []) if isinstance(item, dict)]
    if capabilities:
        lines.extend(
            _table(
                ["能力", "产品", "共享", "成熟度", "依赖"],
                [
                    [
                        item.get("name"),
                        "、".join(names.get(str(value), str(value)) for value in item.get("products") or []),
                        "是" if item.get("shared") else "否",
                        item.get("maturity"),
                        item.get("dependency"),
                    ]
                    for item in capabilities
                ],
            )
        )
        shared = derived.get("shared_capabilities") or []
        if shared:
            lines.append("")
            lines.append("共享能力：" + "；".join(str(item.get("name")) for item in shared) + "。")
    else:
        lines.append("（未登记能力。）")
    lines.append("")

    lines.extend(["## 6. 路线图", ""])
    for group in derived.get("roadmap_by_horizon") or []:
        items = group.get("items") or []
        lines.append(f"### {group.get('horizon')}")
        lines.append("")
        if items:
            lines.extend(
                _table(
                    ["产品", "举措", "成功指标", "投入", "状态"],
                    [
                        [
                            item.get("product") or item.get("product_id"),
                            item.get("initiative"),
                            item.get("success_metric"),
                            item.get("investment"),
                            item.get("status"),
                        ]
                        for item in items
                    ],
                )
            )
        else:
            lines.append("（未登记。）")
        lines.append("")

    lines.extend(["## 7. 决策与边界", ""])
    decisions = [item for item in data.get("decisions", []) if isinstance(item, dict)]
    if decisions:
        lines.extend(
            _table(
                ["决策", "选项", "建议", "理由", "负责人", "日期", "状态"],
                [
                    [
                        item.get("decision"),
                        "、".join(str(value) for value in item.get("options") or []),
                        item.get("recommendation"),
                        item.get("rationale"),
                        item.get("owner"),
                        item.get("date"),
                        item.get("status"),
                    ]
                    for item in decisions
                ],
            )
        )
    else:
        lines.append("（未登记组合决策。）")
    lines.append("")
    claims = [item for item in data.get("claims", []) if isinstance(item, dict)]
    if claims:
        lines.extend(
            _table(
                ["判断", "类型", "因果层级", "状态"],
                [
                    [item.get("statement"), item.get("kind"), item.get("causal_level"), item.get("status")]
                    for item in claims
                ],
            )
        )
        lines.append("")
    hypotheses = [item for item in data.get("hypotheses", []) if isinstance(item, dict)]
    if hypotheses:
        lines.extend(
            _table(
                ["假设", "证伪条件", "状态"],
                [[item.get("statement"), item.get("falsified_if"), item.get("status")] for item in hypotheses],
            )
        )
        lines.append("")
    boundaries = data.get("claim_boundaries") or []
    if boundaries:
        lines.append("**证据边界**")
        lines.append("")
        lines.extend(f"- {item}" for item in boundaries)
        lines.append("")

    lines.extend(["## 8. 来源", ""])
    sources = [item for item in data.get("sources", []) if isinstance(item, dict)]
    if sources:
        lines.extend(
            _table(
                ["来源", "类型", "标题", "链接", "访问时间"],
                [
                    [item.get("id"), item.get("kind"), item.get("title"), item.get("url"), item.get("accessed_at")]
                    for item in sources
                ],
            )
        )
    else:
        lines.append("（未登记来源。）")
    lines.append("")
    return "\n".join(lines)


def render_markdown(data: dict[str, Any]) -> str:
    """Full portfolio research view."""
    return _full_markdown(data)


def render_status(data: dict[str, Any]) -> dict[str, Any]:
    data = derive_product_portfolio(data)
    derived = data.get("derived") if isinstance(data.get("derived"), dict) else {}
    gaps: list[str] = []
    if not data.get("markets"):
        gaps.append("缺少市场定义：无法判断产品进入什么市场")
    if not data.get("requirements"):
        gaps.append("缺少客户需求：无法判断产品为谁解决什么问题")
    if not data.get("capabilities"):
        gaps.append("缺少能力地图：无法判断共享与重复建设")
    if not data.get("roadmap"):
        gaps.append("缺少路线图：无法判断未来 12 个月做什么")
    if not data.get("decisions"):
        gaps.append("缺少组合决策：只有分析，没有选择")
    if not data.get("claim_boundaries"):
        gaps.append("缺少证据边界：无法判断结论适用范围")
    next_actions: list[str] = []
    if not data.get("markets"):
        next_actions.append("先写市场定义、买方角色、购买过程和竞争边界")
    if not data.get("products"):
        next_actions.append("登记产品、阶段、目标客户、价值、边界和投资假设")
    if not data.get("requirements"):
        next_actions.append("补充客户分群、JTBD、痛点和需求优先级")
    if not data.get("capabilities"):
        next_actions.append("登记能力、共享/独占、成熟度和依赖")
    if not data.get("roadmap"):
        next_actions.append("按 0–3/3–6/6–12 个月写路线图和成功指标")
    if not data.get("decisions"):
        next_actions.append("记录组合决策、选项、理由、负责人和复审日期")
    return {
        "schema": data.get("schema"),
        "study_id": data.get("study_id"),
        "counts": derived.get("counts", {}),
        "gaps": gaps,
        "next_actions": next_actions,
        "warnings": derived.get("warnings") or portfolio_warnings(data),
    }


def _load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("product-portfolio.json must contain an object")
    return value


def cli_portfolio(args: Any) -> int:
    """CLI for init/validate/derive/render/status on a product-portfolio artifact."""
    action = str(getattr(args, "portfolio_action", "") or "")
    study_dir = Path(args.study_dir).resolve()
    study_path = study_dir / "study.json"
    if not study_path.is_file():
        print(f"找不到 study.json: {study_path}", file=sys.stderr)
        return 2
    path = study_dir / "04-findings" / "product-portfolio.json"
    if action == "init":
        if path.exists() and not getattr(args, "force", False):
            print(f"产品组合文件已存在：{path}；如需覆盖请加 --force", file=sys.stderr)
            return 2
        try:
            study = _load(study_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(template(study), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps({"status": "created", "path": str(path)}, ensure_ascii=False, indent=2))
        return 0
    if not path.is_file():
        print(f"找不到产品组合文件：{path}；先运行 askovo portfolio init", file=sys.stderr)
        return 2
    try:
        data = _load(path)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    errors = validate_product_portfolio(data)
    warnings = portfolio_warnings(data)
    if action == "validate":
        print(json.dumps({"status": "error" if errors else "ok", "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=2))
        return 0 if not errors else 1
    if errors:
        print(json.dumps({"status": "error", "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=2))
        return 1
    derived = derive_product_portfolio(data)
    if action == "derive":
        path.write_text(json.dumps(derived, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": "derived", "path": str(path), "warnings": derived["derived"]["warnings"]}, ensure_ascii=False, indent=2))
        return 0
    if action == "render":
        path.write_text(json.dumps(derived, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report = study_dir / "06-report" / "product-portfolio.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(render_markdown(derived), encoding="utf-8")
        print(json.dumps({"status": "rendered", "path": str(report), "warnings": derived["derived"]["warnings"]}, ensure_ascii=False, indent=2))
        return 0
    if action == "status":
        print(json.dumps(render_status(derived), ensure_ascii=False, indent=2))
        return 0
    print(f"未知 portfolio 动作：{action}", file=sys.stderr)
    return 2
