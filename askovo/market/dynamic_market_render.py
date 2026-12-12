"""Markdown views and CLI for the dynamic-market artifact."""
from __future__ import annotations

from pathlib import Path
from typing import Any
import json
import sys

from askovo.market.dynamic_market import (
    template,
    validate_dynamic_market,
)
from askovo.market.dynamic_market_derive import derive_dynamic_market, dynamic_market_warnings


def _cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(_cell(cell) for cell in row) + " |")
    return lines


def _names(data: dict[str, Any]) -> dict[str, str]:
    return {
        str(item.get("offer_id")): f"{item.get('company')} {item.get('product')}"
        for item in data.get("offers", [])
        if isinstance(item, dict) and item.get("offer_id")
    }


def _offer_label(names: dict[str, str], offer_id: Any) -> str:
    text = str(offer_id or "")
    return names.get(text, text)


def _number_text(value: Any) -> str:
    return f"{value:g}" if isinstance(value, (int, float)) else "—"


def _price_text(offer: dict[str, Any]) -> str:
    price = offer.get("price") if isinstance(offer.get("price"), dict) else {}
    low, high = price.get("low"), price.get("high")
    if not isinstance(low, (int, float)) or not isinstance(high, (int, float)):
        return "未登记"
    unit = str(price.get("unit") or "")
    amount = f"{low:g}" if float(low) == float(high) else f"{low:g}–{high:g}"
    return f"{amount} {unit}".strip()


def _validity_text(offer: dict[str, Any]) -> str:
    start = str(offer.get("valid_from") or "")
    end = offer.get("valid_to")
    return f"{start} – {end}" if end else f"{start} – 在售"


def _latest_demand(data: dict[str, Any], offer_id: str) -> str:
    series = [
        item
        for item in (data.get("derived") or {}).get("demand_summary", [])
        if isinstance(item, dict) and item.get("offer_id") == offer_id
    ]
    if not series:
        return "未登记"
    item = series[-1]
    value = item.get("latest_value")
    return f"{_number_text(value)}（{item.get('latest_period')}，{item.get('metric_type')}）" if isinstance(value, (int, float)) else "未登记"


def _relation_for(data: dict[str, Any], first: str, second: str) -> str:
    for item in data.get("competitive_relations", []):
        if not isinstance(item, dict):
            continue
        pair = {str(item.get("offer_a")), str(item.get("offer_b"))}
        if pair == {first, second}:
            return str(item.get("relation") or "unknown")
    return "unclassified"


def _full_markdown(data: dict[str, Any]) -> str:
    data = derive_dynamic_market(data)
    scope = data.get("market_scope") if isinstance(data.get("market_scope"), dict) else {}
    derived = data.get("derived") if isinstance(data.get("derived"), dict) else {}
    names = _names(data)
    lines = [f"# 动态市场结构研究：{scope.get('category') or '未命名市场'}", ""]
    lines.extend(
        [
            f"- 市场边界：{scope.get('definition') or scope.get('category') or '未登记'}",
            f"- 地理范围：{'、'.join(scope.get('geography') or []) or '未登记'}",
            f"- 时间窗：{(scope.get('time_window') or {}).get('start', '')} – {(scope.get('time_window') or {}).get('end', '')}",
            f"- 比较单位：{scope.get('comparison_unit') or '未登记'}",
            f"- 价格口径：{scope.get('price_basis') or '未登记'}；需求口径：{scope.get('demand_metric') or '未登记'}",
            f"- 竞争集合：{'、'.join(str(item) for item in scope.get('included_offers') or []) or '未登记'}",
            f"- 焦点产品：{_offer_label(names, scope.get('focal_product')) if scope.get('focal_product') else '未指定'}",
            "",
        ]
    )

    lines.extend(["## 1. 市场演化地图", ""])
    lines.extend(
        _table(
            ["品牌", "产品", "价格带", "在售期", "状态", "最新需求"],
            [
                [
                    item.get("company"),
                    item.get("product"),
                    _price_text(item),
                    _validity_text(item),
                    item.get("status"),
                    _latest_demand(data, str(item.get("offer_id"))),
                ]
                for item in data.get("offers", [])
                if isinstance(item, dict)
            ],
        )
    )
    lines.append("")
    timeline = derived.get("timeline") or []
    if timeline:
        lines.extend(
            _table(
                ["时间", "类型", "对象", "事件"],
                [
                    [item.get("period"), item.get("type"), _offer_label(names, item.get("offer_id")), item.get("summary")]
                    for item in timeline
                    if isinstance(item, dict)
                ],
            )
        )
    else:
        lines.append("（未登记事件。）")
    lines.append("")

    lines.extend(["## 2. 竞争定位地图", ""])
    overlaps = derived.get("price_overlaps") or []
    if overlaps:
        lines.extend(
            _table(
                ["产品 A", "产品 B", "重叠区间", "占 A", "占 B", "同子类", "关系"],
                [
                    [
                        _offer_label(names, item.get("offer_a")),
                        _offer_label(names, item.get("offer_b")),
                        f"{item.get('overlap_low')}–{item.get('overlap_high')}" if item.get("overlap_width") is not None else "口径不可比",
                        f"{item.get('share_of_a'):.1%}" if isinstance(item.get("share_of_a"), (int, float)) else "—",
                        f"{item.get('share_of_b'):.1%}" if isinstance(item.get("share_of_b"), (int, float)) else "—",
                        "是" if item.get("same_subsegment") else "否",
                        _relation_for(data, str(item.get("offer_a")), str(item.get("offer_b"))),
                    ]
                    for item in overlaps
                ],
            )
        )
    else:
        lines.append("（没有可计算的价格重叠。）")
    lines.append("")
    ladder = derived.get("own_ladder") or []
    if ladder:
        lines.append("自有产品阶梯：")
        lines.append("")
        lines.extend(
            _table(
                ["从", "到", "差额", "类型"],
                [
                    [
                        _offer_label(names, item.get("from")),
                        _offer_label(names, item.get("to")),
                        item.get("gap"),
                        "相对空档" if item.get("kind") == "relative_white_space" else "重叠",
                    ]
                    for item in ladder
                ],
            )
        )
        lines.append("")
    gaps = derived.get("relative_gaps") or []
    if gaps:
        lines.append(
            "相对空档："
            + "；".join(
                f"{_offer_label(names, item.get('from'))} → {_offer_label(names, item.get('to'))} 差 {item.get('gap')}"
                for item in gaps
            )
            + "。只代表当前竞争集合内没有产品，不代表市场空白。"
        )
        lines.append("")

    lines.extend(["## 3. 消费者价值地图", ""])
    value_map = derived.get("value_map") if isinstance(derived.get("value_map"), dict) else {}
    factors = value_map.get("factors") or []
    if factors:
        lines.extend(
            _table(
                ["决策因素", "提及次数", "重要性分布", "数值重要性均值"],
                [
                    [
                        item.get("factor"),
                        item.get("mentions"),
                        "、".join(f"{key}:{value}" for key, value in (item.get("importance_counts") or {}).items()) or "—",
                        item.get("numeric_importance_mean"),
                    ]
                    for item in factors
                ],
            )
        )
    else:
        lines.append("UNCHECKED：没有登记消费者选择证据，不能判断哪些属性真正影响购买。")
    lines.append("")
    choices = [item for item in data.get("customer_choice_evidence", []) if isinstance(item, dict)]
    if choices:
        lines.extend(
            _table(
                ["方法", "样本", "考虑过", "最终选择", "放弃", "转换来源"],
                [
                    [
                        item.get("method"),
                        (item.get("sample") or {}).get("size"),
                        "、".join(_offer_label(names, value) for value in item.get("considered_offers") or []),
                        _offer_label(names, item.get("chosen_offer")) if item.get("chosen_offer") else "—",
                        "、".join(_offer_label(names, value) for value in item.get("rejected_offers") or []),
                        _offer_label(names, item.get("switching_from")) if item.get("switching_from") else "—",
                    ]
                    for item in choices
                ],
            )
        )
        lines.append("")

    lines.extend(["## 4. 竞争响应地图", ""])
    responses = derived.get("response_map") or []
    if responses:
        lines.extend(
            _table(
                ["时间", "产品", "事件", "响应对象", "间隔期数", "说明"],
                [
                    [
                        item.get("event_time"),
                        _offer_label(names, item.get("offer_id")),
                        item.get("event_type"),
                        item.get("response_to") or "—",
                        item.get("lag_periods") if item.get("lag_periods") is not None else "—",
                        item.get("summary"),
                    ]
                    for item in responses
                ],
            )
        )
    else:
        lines.append("（未登记竞争事件。）")
    lines.append("")

    lines.extend(["## 5. 市场表现地图", ""])
    summary = derived.get("demand_summary") or []
    if summary:
        lines.extend(
            _table(
                ["产品", "指标", "点数", "最新", "峰值", "趋势"],
                [
                    [
                        _offer_label(names, item.get("offer_id")),
                        f"{item.get('metric_type')}（{item.get('metric_definition')}）",
                        item.get("count"),
                        f"{_number_text(item.get('latest_value'))}（{item.get('latest_period')}）",
                        f"{_number_text(item.get('peak_value'))}（{item.get('peak_period')}）",
                        item.get("trend"),
                    ]
                    for item in summary
                ],
            )
        )
    else:
        lines.append("（未登记需求观测。）")
    lines.append("")
    performance = derived.get("market_performance") or []
    if performance:
        lines.extend(
            _table(
                ["产品", "期间", "指标", "观察值", "市场总量", "份额"],
                [
                    [
                        _offer_label(names, item.get("offer_id")),
                        item.get("period"),
                        item.get("metric_type"),
                        item.get("observed_value"),
                        item.get("market_total") if item.get("market_total") is not None else "未登记",
                        f"{item.get('share'):.1%}" if isinstance(item.get("share"), (int, float)) else "不可计算",
                    ]
                    for item in performance
                ],
            )
        )
        lines.append("")

    lines.extend(["## 6. 判断与证据边界", ""])
    claims = [item for item in data.get("claims", []) if isinstance(item, dict)]
    if claims:
        lines.extend(
            _table(
                ["判断", "类型", "因果层级", "状态", "依据"],
                [
                    [
                        item.get("statement"),
                        item.get("kind"),
                        item.get("causal_level"),
                        item.get("status"),
                        "、".join(str(value) for value in item.get("basis") or []),
                    ]
                    for item in claims
                ],
            )
        )
    else:
        lines.append("（没有登记判断。）")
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

    lines.extend(["## 7. 来源", ""])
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
    """Full research view; internal IDs are allowed here."""
    return _full_markdown(data)


def render_mrd_section(data: dict[str, Any]) -> list[str]:
    """Concise business-facing section for MRD; no engine vocabulary in the body."""
    data = derive_dynamic_market(data)
    scope = data.get("market_scope") if isinstance(data.get("market_scope"), dict) else {}
    derived = data.get("derived") if isinstance(data.get("derived"), dict) else {}
    names = _names(data)
    lines = ["### 动态市场结构", ""]
    lines.append(f"- 市场边界：{scope.get('definition') or scope.get('category') or '未登记'}")
    lines.append(f"- 竞争集合：{'、'.join(str(item) for item in scope.get('included_offers') or []) or '未登记'}")
    lines.append(
        f"- 价格口径：{scope.get('price_basis') or '未登记'}；需求口径：{scope.get('demand_metric') or '未登记'}"
    )
    lines.append("")
    offers = [item for item in data.get("offers", []) if isinstance(item, dict)]
    if offers:
        lines.extend(
            _table(
                ["品牌", "产品", "价格带", "在售期", "最新需求"],
                [
                    [
                        item.get("company"),
                        item.get("product"),
                        _price_text(item),
                        _validity_text(item),
                        _latest_demand(data, str(item.get("offer_id"))),
                    ]
                    for item in offers
                ],
            )
        )
        lines.append("")
    overlaps = derived.get("price_overlaps") or []
    if overlaps:
        top = overlaps[0]
        lines.append(
            f"- 最大价格重叠：{_offer_label(names, top.get('offer_a'))} 与 {_offer_label(names, top.get('offer_b'))}，"
            f"区间 {top.get('overlap_low')}–{top.get('overlap_high')}。"
        )
    gaps = derived.get("relative_gaps") or []
    if gaps:
        lines.append(
            "- 自有产品相对空档："
            + "；".join(
                f"{_offer_label(names, item.get('from'))} → {_offer_label(names, item.get('to'))} 差 {item.get('gap')}"
                for item in gaps
            )
            + "。"
        )
    performance = [
        item
        for item in derived.get("market_performance", [])
        if isinstance(item, dict) and item.get("share") is not None
    ]
    focal = str(scope.get("focal_product") or "")
    focal_performance = [item for item in performance if str(item.get("offer_id")) == focal]
    if focal_performance:
        latest = focal_performance[-1]
        lines.append(
            f"- 最新份额：{_offer_label(names, latest.get('offer_id'))} 在 {latest.get('period')} "
            f"{latest.get('metric_type')} 观察值 {latest.get('observed_value')}，"
            f"市场总量 {latest.get('market_total')}，份额 {latest.get('share'):.1%}。"
        )
    elif performance:
        latest = performance[-1]
        lines.append(
            f"- 最新份额：{_offer_label(names, latest.get('offer_id'))} 在 {latest.get('period')} "
            f"{latest.get('metric_type')} 观察值 {latest.get('observed_value')}，"
            f"市场总量 {latest.get('market_total')}，份额 {latest.get('share'):.1%}。"
        )
    boundaries = data.get("claim_boundaries") or []
    if boundaries:
        lines.append("")
        lines.append("> 证据边界：" + "；".join(str(item) for item in boundaries[:3]) + "。")
    lines.append("")
    return lines


def render_status(data: dict[str, Any]) -> dict[str, Any]:
    data = derive_dynamic_market(data)
    derived = data.get("derived") if isinstance(data.get("derived"), dict) else {}
    gaps: list[str] = []
    if not data.get("demand_observations"):
        gaps.append("缺少需求观测：无法验证竞争变化是否产生结果")
    if not data.get("customer_choice_evidence"):
        gaps.append("缺少消费者选择证据：无法验证真实替代关系")
    if not data.get("market_totals"):
        gaps.append("缺少市场总量：只能看绝对量，不能算份额")
    price_basis = str((data.get("market_scope") or {}).get("price_basis") or "")
    if price_basis in {"msrp_guide_price", "post_subsidy_price"} and not any(
        isinstance(item, dict) and item.get("price_type") == "transaction_price"
        for item in data.get("price_observations", [])
    ):
        gaps.append("缺少成交价：指导价不能代替真实成交")
    if not (data.get("links") or {}).get("chain_ids"):
        gaps.append("未挂链：分析没有进入决策链")
    if not data.get("claims"):
        gaps.append("没有判断：只有数据，没有结论")
    if not data.get("hypotheses"):
        gaps.append("没有假设：无法记录证伪条件")
    next_actions: list[str] = []
    if not data.get("offers"):
        next_actions.append("登记至少两个产品/套餐，写清 valid_from/valid_to 与价格带")
    if not data.get("offer_events"):
        next_actions.append("记录发布、降价、功能、渠道或竞争响应事件")
    if not data.get("price_observations"):
        next_actions.append("补充价格观测，声明价格类型、单位、条件和来源")
    if not data.get("demand_observations"):
        next_actions.append("补充需求观测，写清指标定义、分母、期间和渠道")
    if not data.get("customer_choice_evidence"):
        next_actions.append("补充消费者选择证据，或把直接竞争关系标为未验证")
    if not data.get("market_totals"):
        next_actions.append("补充同期市场总量，才能计算份额")
    if not data.get("claims"):
        next_actions.append("把观察、计算和推断写成带依据的判断")
    if not data.get("hypotheses"):
        next_actions.append("写下可证伪假设与证伪条件")
    if not (data.get("links") or {}).get("chain_ids"):
        next_actions.append("把工件挂到 decision chain 的 business 节点")
    return {
        "schema": data.get("schema"),
        "study_id": data.get("study_id"),
        "counts": {
            "offers": derived.get("offer_count", 0),
            "own_offers": derived.get("own_offer_count", 0),
            "events": derived.get("event_count", 0),
            "price_observations": derived.get("price_observation_count", 0),
            "demand_observations": derived.get("demand_observation_count", 0),
            "customer_choice": derived.get("customer_choice_count", 0),
            "claims": len(data.get("claims") or []),
            "hypotheses": len(data.get("hypotheses") or []),
        },
        "gaps": gaps,
        "next_actions": next_actions,
        "warnings": derived.get("warnings") or dynamic_market_warnings(data),
    }


def _load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("dynamic-market.json must contain an object")
    return value


def cli_market(args: Any) -> int:
    """CLI for init/validate/derive/render/status on a study's dynamic-market artifact."""
    action = str(getattr(args, "market_action", "") or "")
    study_dir = Path(args.study_dir).resolve()
    study_path = study_dir / "study.json"
    if not study_path.is_file():
        print(f"找不到 study.json: {study_path}", file=sys.stderr)
        return 2
    path = study_dir / "04-findings" / "dynamic-market.json"
    if action == "init":
        if path.exists() and not getattr(args, "force", False):
            print(f"动态市场文件已存在：{path}；如需覆盖请加 --force", file=sys.stderr)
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
        print(f"找不到动态市场文件：{path}；先运行 askovo market init", file=sys.stderr)
        return 2
    try:
        data = _load(path)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    errors = validate_dynamic_market(data)
    warnings = dynamic_market_warnings(data)
    if action == "validate":
        print(json.dumps({"status": "error" if errors else "ok", "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=2))
        return 0 if not errors else 1
    if errors:
        print(json.dumps({"status": "error", "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=2))
        return 1
    derived = derive_dynamic_market(data)
    if action == "derive":
        path.write_text(json.dumps(derived, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": "derived", "path": str(path), "warnings": derived["derived"]["warnings"]}, ensure_ascii=False, indent=2))
        return 0
    if action == "render":
        path.write_text(json.dumps(derived, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report = study_dir / "06-report" / "dynamic-market.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(render_markdown(derived), encoding="utf-8")
        print(json.dumps({"status": "rendered", "path": str(report), "warnings": derived["derived"]["warnings"]}, ensure_ascii=False, indent=2))
        return 0
    if action == "status":
        print(json.dumps(render_status(derived), ensure_ascii=False, indent=2))
        return 0
    print(f"未知 market 动作：{action}", file=sys.stderr)
    return 2
