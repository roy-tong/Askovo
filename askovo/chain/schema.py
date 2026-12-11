"""Askovo package module: ``askovo.chain.schema``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import json

from askovo.core.paths import load_json


LEGACY_REASONING_NODES = ("scene", "user", "pain", "need", "feature", "product")


REASONING_NODES = (*LEGACY_REASONING_NODES, "business")


REASONING_NODE_LABELS = {
    "scene": "场景",
    "user": "用户",
    "pain": "痛点",
    "need": "需求",
    "feature": "特性",
    "product": "产品",
    "business": "商业",
}


CHAIN_NODE_STATUSES = ("hypothesis", "needs-validation", "validated", "rejected", "deprioritized")


def product_reasoning_template(title: str = "") -> dict[str, Any]:
    """Create a hypothesis-first canvas; it never invents semantic product claims."""
    nodes: dict[str, Any] = {}
    previous = ""
    for node in REASONING_NODES:
        rationale = "待填写：这个场景为什么值得进入当前产品决策"
        if previous:
            rationale = f"待填写：为什么由{REASONING_NODE_LABELS[previous]}推出{REASONING_NODE_LABELS[node]}"
        nodes[node] = {
            "statement": "待填写",
            "rationale": rationale,
            "status": "hypothesis",
            "evidence_ids": [],
            "assumptions": [],
        }
        previous = node
    nodes["scene"].update({"trigger": "待填写", "environment": "待填写", "task_context": "待填写"})
    nodes["user"].update({"role": "待填写", "state": "待填写", "decision_role": "待填写"})
    nodes["pain"].update({"current_substitute": "待填写", "friction_cost": "待填写", "consequence": "待填写"})
    nodes["need"].update({"desired_outcome": "待填写", "constraints": [], "measure": "待填写"})
    nodes["feature"].update({"capability": "待填写", "capabilities": [], "acceptance_conditions": [], "alternatives_considered": []})
    nodes["product"].update({"form": "待填写", "scope": "待填写", "non_goals": [], "acceptance_criteria": []})
    nodes["business"].update(
        {
            "market_definition": "待填写",
            "geographies": [],
            "time_window": "待填写",
            "included_markets": [],
            "excluded_markets": [],
            "target_segment": "待填写",
            "segments": [],
            "payer": "待填写",
            "positioning": "待填写",
            "revenue_model": "待填写",
            "pricing_hypothesis": "待填写",
            "pricing": [],
            "channels": [],
            "competitive_alternatives": [],
            "cost_drivers": [],
            "market_estimates": [],
            "unit_economics_inputs": [],
            "success_metrics": [],
            "non_goals": [],
            "gate": {
                "stage": "G0",
                "decision": "hypothesis",
                "owner": "待填写",
                "resource_commitment": "待填写",
                "revisit_trigger": "待填写",
            },
        }
    )
    return {
        "schema_version": "2.0",
        "flow": list(REASONING_NODES),
        "chains": [
            {
                "id": "PR01",
                "title": title or "待填写",
                "context_key": "",
                "demand_judgment_id": "",
                "status": "hypothesis",
                "confidence": "low",
                "supporting_states": {
                    "delivery": {"status": "unplanned", "release_plan_ref": ""},
                    "outcome": {"status": "unmeasured", "metric_refs": []},
                    "causal": {"status": "not-claimed", "experiment_refs": []},
                },
                "nodes": nodes,
                "alternative_explanations": [],
                "counter_evidence_ids": [],
                "human_review": {"status": "pending", "reviewer": "", "notes": "", "risk_acceptance": ""},
                "prioritization": {"method": "", "factors": {}, "owner": "", "decided_at": "", "rationale": ""},
                "change_log": [],
                "gaps": ["待填写：当前最薄弱的推理节点或推导关系"],
                "next_test": "待填写：能最大幅度降低当前推理不确定性的最小验证",
            }
        ],
    }


FILL_CHECKLIST = {
    "scene": ["statement", "rationale", "trigger", "environment", "task_context"],
    "user": ["statement", "rationale", "role", "state", "decision_role"],
    "pain": ["statement", "rationale", "current_substitute", "friction_cost", "consequence"],
    "need": ["statement", "rationale", "desired_outcome", "constraints", "measure"],
    "feature": ["statement", "rationale", "capability", "capabilities",
                "acceptance_conditions", "alternatives_considered"],
    "product": ["statement", "rationale", "form", "scope", "non_goals",
                "acceptance_criteria"],
    "business": ["statement", "rationale", "market_definition", "target_segment",
                 "payer", "positioning", "revenue_model", "pricing_hypothesis",
                 "channels", "cost_drivers", "market_estimates",
                 "unit_economics_inputs", "success_metrics", "gate"],
}


def fill_checklist_markdown(study: dict[str, Any] | None = None) -> str:
    """The first-version fill guide for a new study.

    The scaffold is intentionally hypothesis-only; this checklist turns the
    JSON wall into an ordered task list. It does not invent any content.
    """
    study = study or {}
    title = str(study.get("title") or "当前研究")
    lines = [
        f"# 填写清单：{title}",
        "",
        "目标：先写出第一版可审主链，不追求“填满”。每个节点先写 `statement`（一句话判断）",
        "和 `rationale`（为什么由上一步推出），再补右侧字段；不知道的保留 `hypothesis`。",
        "",
        "## 1. study.json（先过合同门）",
        "",
        "- `decision.question`：这次到底要决定什么（一句话）",
        "- `decision.options`：至少两个选项，其中一个是“不做/维持现状”",
        "- `decision.owner` / `deadline` / `minimum_evidence`：谁拍板、何时、看到什么证据才敢拍",
        "- `scope.target_users` / `markets` / `languages` / `source_time_window`：研究边界",
        "- `scope.allowed_sources`：允许的来源（没有就留空，但设计门会提示）",
        "- `hypotheses[].statement` / `falsified_if`：至少一条可证伪假设",
        "- `stopping_rules` / `restart_rules`：什么时候停、什么条件下重启",
        "",
        "## 2. product-reasoning.json（七节点，按顺序填）",
        "",
        "| 节点 | 必须填的字段 | 一句话写法 |",
        "|---|---|---|",
        "| 场景 | statement / rationale / trigger / environment / task_context | 当 X 触发时，Y 环境里的 Z 角色要完成 T |",
        "| 用户 | statement / rationale / role / state / decision_role | 是这个角色/状态，而不是泛人口画像；谁做决定 |",
        "| 痛点 | statement / rationale / current_substitute / friction_cost / consequence | 现在用 A 替代，卡在 B，导致 C |",
        "| 需求 | statement / rationale / desired_outcome / constraints / measure | 要的是结果 R，受约束 C，用 M 衡量 |",
        "| 特性 | statement / rationale / capability / capabilities / acceptance_conditions / alternatives_considered | 能力 A 通过机制 M 改变结果 R；替代方案是什么 |",
        "| 产品 | statement / rationale / form / scope / non_goals / acceptance_criteria | 这些特性为什么组合成这个形态；不做什么 |",
        "| 商业 | statement / rationale / market_definition / target_segment / payer / positioning / revenue_model / pricing_hypothesis / channels / cost_drivers / market_estimates / unit_economics_inputs / success_metrics / gate | 市场边界、谁付钱、怎么收钱、成本与 Gate |",
        "",
        "## 3. 最小可审顺序",
        "",
        "1. 先填 `scene → user → pain → need` 四段，跑 `askovo check . --stage design`；",
        "2. 再补 `feature → product → business`，每补一段重跑一次；",
        "3. 商业数字没有总体、时间窗、单位、公式和来源时，保持 `hypothesis`，不要编。",
        "",
        "## 4. 命令",
        "",
        "```bash",
        "askovo check . --stage design",
        "askovo chain .",
        "askovo deliver . --kind plan   # 审计通过后再作为正式交付",
        "```",
        "",
        "字段的机器真值仍是 `04-findings/product-reasoning.json`；本清单只做填写顺序，不产生第二套结论。",
        "",
    ]
    return "\n".join(lines)


def scaffold_product_reasoning(study_dir: Path) -> dict[str, Any]:
    study_dir = study_dir.resolve()
    path = study_dir / "04-findings" / "product-reasoning.json"
    if path.exists():
        return {"status": "exists", "path": str(path)}
    title = ""
    study_path = study_dir / "study.json"
    if study_path.is_file():
        study = load_json(study_path)
        if isinstance(study, dict):
            title = str(study.get("title") or "")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(product_reasoning_template(title), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {"status": "created", "path": str(path)}


def load_product_reasoning(study_dir: Path) -> dict[str, Any] | None:
    path = study_dir / "04-findings" / "product-reasoning.json"
    if not path.is_file():
        return None
    value = load_json(path)
    if not isinstance(value, dict):
        raise ValueError("product-reasoning.json must contain an object")
    return value


CONTEXT_CLAIM_STATUSES = ("evidence_supported", "hypothesis", "insufficient_evidence")
