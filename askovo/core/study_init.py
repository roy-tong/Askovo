"""Askovo package module: ``askovo.core.study_init``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import csv
from datetime import datetime
import json
import re
import shlex

from askovo.chain.schema import fill_checklist_markdown, scaffold_product_reasoning
from askovo.collection.platform_fit import platform_fit
from askovo.core.catalog import load_pack
from askovo.core.constants import CLAIM_TYPES, DELIVERY_AUDIENCES
from askovo.core.instruments import generate_instruments
from askovo.core.modes import opportunity_map_contract, opportunity_map_markdown
from askovo.core.paths import VERSION, _write_if_missing
from askovo.core.routing import _risk_markdown, product_reasoning_contract, route_markdown


def _slug(text: str) -> str:
    ascii_part = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if ascii_part:
        return ascii_part[:40]
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    return f"study-{stamp}"


def _write_route(study_dir: Path, route: dict[str, Any]) -> None:
    study_dir.mkdir(parents=True, exist_ok=True)
    (study_dir / "route.json").write_text(
        json.dumps(route, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (study_dir / "route.md").write_text(route_markdown(route), encoding="utf-8")


def create_study(
    study_dir: Path,
    route: dict[str, Any],
    force: bool = False,
    acknowledge: bool = False,
) -> dict[str, Any]:
    if study_dir.exists() and not force:
        blocking = [
            item for item in study_dir.iterdir()
            if item.name not in {"route.json", "route.md"}
        ]
        if blocking:
            raise ValueError(f"refusing to overwrite non-empty directory: {study_dir}")
    study_dir.mkdir(parents=True, exist_ok=True)
    pack = load_pack(route["domain"])
    selected = route["recommended_methods"]
    study_id = _slug(route["query"])
    method_ids = [item["id"] for item in selected]
    study = {
        "study_id": study_id,
        "title": route["query"][:120],
        "method_version": VERSION,
        "product_domain": route["domain"],
        "industry_context": route.get("industry_context", {}).get("id"),
        "lifecycle_stage": route["stage"],
        "research_mode": route.get("research_mode", {}),
        "recommended_roles": [item["id"] for item in route.get("role_recommendation", {}).get("assignments", [])],
        "product_reasoning_version": "2.0",
        "product_reasoning": product_reasoning_contract(route["stage"]),
        "delivery": {"audiences": list(DELIVERY_AUDIENCES)},
        "decision": {
            "question": route["query"],
            "owner": "待确认",
            "deadline": "待确认",
            "options": [],
            "minimum_evidence": [],
        },
        "scope": {
            "target_users": [],
            "markets": [],
            "languages": [],
            "source_time_window": {"start": "待确认", "end": "待确认"},
            "unit_of_observation": "feedback_record",
            "allowed_sources": [],
            "prohibited_inferences": [
                "Do not infer population prevalence from convenience samples",
                "Do not treat records as unique people without lawful identity resolution",
                "Do not substitute usability, performance, or safety evidence for demand evidence",
            ],
        },
        "hypotheses": [{"id": "H1", "statement": "待确认", "falsified_if": "待确认"}],
        "quality_gates": {
            "min_evidence_records": 8,
            "required_corpus_roles": [
                "direct_solution",
                "open_scene",
                "substitute_rejector",
                "post_purchase_support",
                "control",
            ],
            "max_source_family_share": 0.65,
            "max_normalized_duplicate_rate": 0.02,
            "require_counter_evidence_for_validated": True,
        },
        "stopping_rules": [],
        "restart_rules": [],
        "route": route,
        "selected_methods": method_ids,
        "risk_flags": route.get("risk_flags", []),
        "safety_acknowledged": bool(acknowledge),
        "claim_types": list(CLAIM_TYPES),
    }
    (study_dir / "study.json").write_text(
        json.dumps(study, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _write_route(study_dir, route)
    for sub in ("01-sources/instruments", "01-sources/manifests", "02-data/raw", "03-codebook", "04-findings", "05-audit", "06-report"):
        (study_dir / sub).mkdir(parents=True, exist_ok=True)
    reasoning_scaffold = scaffold_product_reasoning(study_dir)
    (study_dir / "01-sources" / "fill-checklist.md").write_text(
        fill_checklist_markdown(study), encoding="utf-8")
    if (study.get("research_mode") or {}).get("mode") == "discover":
        opportunity = opportunity_map_contract(study)
        (study_dir / "04-findings" / "opportunity-map.json").write_text(
            json.dumps(opportunity, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (study_dir / "04-findings" / "opportunity-map.md").write_text(
            opportunity_map_markdown(opportunity), encoding="utf-8")
    _write_if_missing(study_dir / "04-findings" / "demand-judgments.json", "[]\n")

    rows = [
        ["direct_solution", "prototype_test", "待设计：验证特性/产品节点及方案接受", 2, 0.40, "planned", "自选择/活跃用户偏差", "feature;product"],
        ["open_scene", "field_observation", "待设计：验证场景/用户/痛点/需求节点", 2, 0.40, "planned", "场景覆盖偏差", "scene;user;pain;need"],
        ["substitute_rejector", "interview", "待设计：验证替代、反证与需求成立条件", 2, 0.40, "planned", "难触达/回忆偏差", "pain;need;feature"],
        ["post_purchase_support", "support_ticket", "待设计：验证特性组合与真实产品行为", 1, 0.40, "planned", "沉默用户缺失", "feature;product"],
        ["control", "control_survey", "待设计：验证场景边界、非用户与反例", 1, 0.40, "planned", "相关性低", "scene;user;pain"],
    ]
    with (study_dir / "01-sources" / "source-plan.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["corpus_role", "source_family", "route_or_query", "target_records", "cap_share", "access_status", "known_bias", "reasoning_nodes"])
        writer.writerows(rows)

    (study_dir / "01-sources" / "evidence-plan.json").write_text(
        json.dumps(
            {
                "domain": route["domain"],
                "stage": route["stage"],
                "methods": method_ids,
                "evidence_plan": pack.get("evidence_plan", []),
                "claim_boundaries": pack.get("claim_boundaries", []),
                "risk_flags": route.get("risk_flags", []),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    platform_plan = platform_fit(route["query"], route["domain"])
    (study_dir / "01-sources" / "platform-plan.json").write_text(
        json.dumps(platform_plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (study_dir / "method-choice.json").write_text(
        json.dumps(route, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (study_dir / "01-sources" / "research-plan.md").write_text(
        research_plan_markdown(study, route), encoding="utf-8"
    )
    instruments = generate_instruments(study_dir)
    (study_dir / "README.md").write_text(
        f"""# {study['title']}

- 产品类型：{route['domain_label']} (`{route['domain']}`)
- 行业上下文：{route.get('industry_context', {}).get('label_zh', '待确认')} (`{route.get('industry_context', {}).get('id', 'unknown')}`)
- 阶段：{route['stage_label']} (`{route['stage']}`)
- 研究模式：{(route.get('research_mode') or {}).get('mode_label', '待确认')}（入口：{(route.get('research_mode') or {}).get('entry_label', '待确认')}）
- 方法：{', '.join(item['name'] for item in selected)}
- 安全门：`{route['safety_gate']}`

## 产品推理主链

场景 → 用户 → 痛点 → 需求 → 特性 → 产品 → 商业

先填写 `04-findings/product-reasoning.json`：每个节点都要有判断、推导理由、状态和假设；再针对最薄弱的节点设计采集与分析。字段顺序与最小可审顺序见 [`01-sources/fill-checklist.md`](01-sources/fill-checklist.md)。

## 岗位执行包

确认主链后运行 `askovo roles scaffold .` 原子生成 `01-sources/role-workbench/`：角色分工、KPI 定义（目标为 null）、SOP 质量门和交付模板；它们只组织工作，不替代主链与专业签收。多链时需加 `--chain PRxx`。

## 下一步

```bash
askovo chain .
askovo roles recommend "{route['query']}" --stage {route['stage']}
# 填写 product-reasoning.json 与 study.json 后检查设计门
askovo check . --stage design
askovo instruments .
askovo import . <材料文件> --source-family interview
askovo deliver . --kind prd
```

先补全 `study.json` 的决策、假设、证伪条件、样本理由与停止规则。没有通过设计门前，不启动真实采集。
""",
        encoding="utf-8",
    )
    role_workbench_command = shlex.join(["askovo", "roles", "scaffold", str(study_dir)])
    return {
        "status": "created",
        "study_dir": str(study_dir),
        "study_id": study_id,
        "domain": route["domain"],
        "industry_context": study.get("industry_context"),
        "role_workbench_command": role_workbench_command,
        "stage": route["stage"],
        "risk_flags": route.get("risk_flags", []),
        "safety_gate": route["safety_gate"],
        "methods": method_ids,
        "product_reasoning": reasoning_scaffold["path"],
        "instruments": instruments,
    }


def research_plan_markdown(study: dict[str, Any], route: dict[str, Any]) -> str:
    lines = [
        f"# 研究计划：{study['title']}",
        "",
        "## 1. 决策",
        "",
        f"- 决策问题：{study['decision']['question']}",
        "- 选项：待确认（至少两个，含“不做”）",
        "- 负责人 / 截止日：待确认",
        "- 最低证据：待确认（什么情况下敢拍板）",
        "",
        "## 2. 产品推理主链",
        "",
        "场景 → 用户 → 痛点 → 需求 → 特性 → 产品",
        "",
        "在 `04-findings/product-reasoning.json` 中逐节点填写：判断、为什么由上一步推出、状态、证据、假设。",
        "产品推理是主干；下面的方法、来源和采集只负责修补最薄弱的节点或推导关系。",
        "",
        "| 节点 | 必须回答的推理问题 |",
        "|---|---|",
        "| 场景 | 什么触发、环境和任务边界构成了这个决策场景？ |",
        "| 用户 | 为什么是这个角色/用户状态，而不是泛泛的人口画像？ |",
        "| 痛点 | 当前替代方案在哪里失效，造成什么可观察后果？ |",
        "| 需求 | 为什么这些痛点构成值得满足的任务/结果，而非功能愿望？ |",
        "| 特性 | 为什么这个特性能满足需求？与替代特性相比，关键假设是什么？ |",
        "| 产品 | 为什么这些特性应组合成这个产品/MVP？边界、非目标和验收是什么？ |",
        "",
        "## 3. 产品与研究阶段",
        "",
        f"- 产品类型：{route['domain_label']} (`{route['domain']}`)",
        f"- 阶段：{route['stage_label']} (`{route['stage']}`)",
        f"- 研究模式：{(route.get('research_mode') or {}).get('mode_label', '待确认')}（入口：{(route.get('research_mode') or {}).get('entry_label', '待确认')}）",
        f"- 支撑方法：{', '.join(item['name'] for item in route['recommended_methods'])}",
        "",
        "## 4. 推理假设与证伪",
        "",
        "- H1：待确认（必须落到具体节点或推导关系）",
        "- 证伪条件：待确认",
        "",
        "## 5. 证据计划（服务主链）",
        "",
    ]
    for item in route["recommended_methods"]:
        lines.append(
            f"- **{item['name']}**：{ '；'.join(item['answers']) }；"
            f"证据形式 `{', '.join(item['evidence_forms'])}`；"
            f"不能证明 `{', '.join(item['does_not_support'])}`"
        )
    method_choice = route.get("method_selection") if isinstance(route.get("method_selection"), dict) else {}
    if method_choice:
        lines.extend(["", "## 5A. 研究问题 → 样本形成 → 方法 → 结论边界", ""])
        for profile in method_choice.get("sample_formation_mechanisms") or []:
            lines.append(f"- 样本形成 `{profile.get('id')}`：{profile.get('description')}")
            lines.append("  - 选择偏差：" + "；".join(str(item) for item in profile.get("selection_bias") or []))
        for method in method_choice.get("applicable_methods") or []:
            lines.append(f"- 适用方法 **{method.get('name') or method.get('id')}**：{method.get('research_question')}")
            for boundary in method.get("conclusion_boundary") or []:
                lines.append(f"  - 结论边界：{boundary}")
        for boundary in method_choice.get("conclusion_boundaries") or []:
            lines.append(f"- 总结边界：{boundary}")
        lines.append("- 报价/交付实验的选择偏差登记字段：" + ", ".join(method_choice.get("selection_bias_fields") or []))
    lines.extend(["", "## 6. 本阶段要回答", ""])
    lines.extend(f"- {item}" for item in route.get("decisions", []))
    lines.extend(["", "## 7. 风险与停止规则", "", _risk_markdown(route.get("risk_flags", []))])
    lines.extend(
        [
            "- 采集前检查授权、隐私与参与者保护；高风险研究必须完成 S0。",
            "- 证据不足时输出研究状态与补证计划，不下结论。",
            "",
            "## 8. 交付物",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in route.get("deliverables", []))
    preview = route.get("platform_preview") or []
    if preview:
        lines.extend(["", "## 9. 数据来源预判", "", "| 平台 | 适配分 | 可用性 | 批量 |", "|---|---|---|---|"])
        for item in preview:
            lines.append(f"| {item['name']} | {item['score']} | {item['decision']} | {item['bulk']} |")
        lines.append("")
        lines.append("采集前先跑 `askovo platforms` 并记录访问依据、样本偏差与保留规则。")
    return "\n".join(lines) + "\n"


CODEBOOK_ROWS = (
    ("N1", "need", "用户任务、场景、替代与摩擦", "有真实事件与后果", "只有功能请求/偏好", "现有做法是 Excel + 微信群，因来回确认延误"),
    ("A1", "acceptance", "概念/方案的接受与拒绝", "理解后选择/拒绝并说明条件", "只表达喜欢", "愿意在试点中使用，但要求数据不出内网"),
    ("U1", "usability", "任务完成、错误、学习与恢复", "任务观察+成功率/错误/耗时", "满意度或主观偏好", "首次任务 5/8 成功，主要卡在权限设置"),
    ("P1", "performance", "明确协议下的工程性能", "校准仪器/协议/版本/报告", "跑分或均值", "同版本 200 次循环后延迟仍 <100ms"),
    ("C1", "commercial", "购买、付费、留存、复购、退换", "交易/续费/复购/RMA 分母", "口头意愿/点击", "30 个首购用户 60 天内 9 人再次付费"),
    ("S1", "safety", "使用风险、误用与合规缺口", "风险分析/专业试验/认证流程", "用户评分/无投诉", "高风险操作缺防护，需工程 V&V，不由用户研究认证"),
)


def scaffold_codebook(study_dir: Path) -> dict[str, Any]:
    study_dir = study_dir.resolve()
    path = study_dir / "03-codebook" / "codebook.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return {"status": "exists", "path": str(path)}
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["code", "claim_type", "definition", "positive_criteria", "negative_criteria", "example", "version"])
        for row in CODEBOOK_ROWS:
            writer.writerow([*row, VERSION])
    return {"status": "created", "path": str(path), "rows": len(CODEBOOK_ROWS)}
