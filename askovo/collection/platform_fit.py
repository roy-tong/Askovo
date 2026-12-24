"""Askovo package module: ``askovo.collection.platform_fit``."""
from __future__ import annotations

from typing import Any
import json

from askovo.collection.field_notes import field_notes_index
from askovo.collection.policies import collection_policy_catalog, collection_policy_for, collection_policy_section, strategies_for
from askovo.core.catalog import platform_index
from askovo.core.paths import _cdp_strategy


CONSUMER_MAIN_PLATFORMS = frozenset({
    "x", "bluesky", "youtube", "instagram", "tiktok", "reddit", "bilibili",
    "weibo", "discord", "v2ex", "public_web", "stackexchange",
})
FIRST_PARTY_SOURCES = frozenset({
    "interviews", "surveys", "support_tickets", "telemetry", "lab_reports",
})
CONSUMER_HINTS = (
    "toc", "c端", "消费者", "大众", "普通用户", "创作者", "视频", "短剧", "社媒",
    "社交", "博主", "电商", "独立站", "种草", "内容", "consumer", "creator",
    "social", "video", "mainstream", "b2c",
)
TECH_ONLY_PLATFORMS = frozenset({"github", "hackernews", "stackoverflow"})


CLAIM_HINTS = {
    "need": ("需求", "痛点", "问题", "场景", "替代", "workaround", "为什么"),
    "acceptance": ("接受", "喜欢", "偏好", "概念", "方案", "包装", "外观"),
    "usability": ("可用性", "任务", "易用", "学习", "错误", "安装", "操作"),
    "performance": ("性能", "跑分", "续航", "信号", "发热", "耐久", "测试"),
    "commercial": ("购买", "付费", "价格", "定价", "复购", "留存", "退货", "销量"),
    "safety": ("安全", "风险", "误用", "认证", "合规", "事故"),
}


def infer_claim_types(text: str) -> list[str]:
    low = text.casefold()
    found = [claim for claim, keys in CLAIM_HINTS.items() if any(key in low for key in keys)]
    return found or ["need"]


def platform_fit(
    text: str,
    domain: str | None = None,
    claim_types: list[str] | None = None,
    require_bulk: bool = False,
) -> dict[str, Any]:
    claims = claim_types or infer_claim_types(text)
    notes_by_platform = field_notes_index()
    try:
        collection_section = collection_policy_section()
        collection_ids = set(collection_policy_catalog())
    except (OSError, json.JSONDecodeError, ValueError):
        collection_section = {}
        collection_ids = set()
    collection_policies = {
        pid: collection_policy_for(pid, collection_section) for pid in collection_ids
    }
    ranked: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    for platform in platform_index().values():
        domains = platform.get("domains", [])
        if domain and domain not in domains:
            continue
        claim_hits = [claim for claim in claims if claim in platform.get("claim_fit", [])]
        score = 1.0
        why: list[str] = []
        if domain in domains:
            score += 3
            why.append(f"覆盖 {domain}")
        if claim_hits:
            score += 2 * len(claim_hits)
            why.append("可支持 " + "/".join(claim_hits))
        low = text.casefold()
        platform_id = str(platform["id"])
        platform_name = str(platform.get("name", "")).casefold()
        if (len(platform_id) >= 3 and platform_id in low) or (len(platform_name) >= 3 and platform_name in low):
            score += 5
            why.append("需求直接点名")
        if any(hint in low for hint in CONSUMER_HINTS):
            if platform_id in CONSUMER_MAIN_PLATFORMS:
                score += 2.5
                why.append("适配大众/ToC用户讨论")
            elif platform_id in TECH_ONLY_PLATFORMS:
                score -= 1.0
                why.append("偏技术开发者样本（仅作补充）")
        if platform_id in FIRST_PARTY_SOURCES and not any(
            word in low for word in ("访谈", "问卷", "工单", "客服", "日志", "埋点", "遥测", "实验")
        ):
            score -= 1.5
        data_types = {str(item) for item in platform.get("data_types", [])}
        if any(word in low for word in ("评论", "抱怨", "吐槽", "评价")) and data_types.intersection(
            {"posts", "comments", "reviews", "answers", "notes", "stories", "tickets"}
        ):
            score += 2
            why.append("含评论/帖子类数据")
        if any(word in low for word in ("价格", "购买", "付费", "复购", "销量")) and data_types.intersection(
            {"reviews", "ratings", "sales_rank", "creator_insights"}
        ):
            score += 1
            why.append("含价格/交易信号")
        if "访谈" in low and platform["id"] in {"interviews", "support_tickets"}:
            score += 2
            why.append("第一方访谈/工单")
        if "问卷" in low and platform["id"] in {"surveys", "interviews"}:
            score += 2
            why.append("第一方问卷")
        bulk = platform.get("bulk", "no")
        if require_bulk:
            if bulk == "yes":
                score += 3
                why.append("支持批量")
            elif bulk == "limited":
                score += 1
                why.append("批量受限")
            else:
                score -= 2
                why.append("不适合批量")
        elif bulk == "yes":
            score += 1
        decision = platform.get("decision", "limited")
        if decision == "blocked":
            score -= 8
            why.append("无合规批量通道")
        elif decision == "limited":
            score -= 1
            why.append("需授权/受限")
        else:
            score += 1
        entry = {
            "id": platform["id"],
            "name": platform["name"],
            "decision": decision,
            "score": round(score, 1),
            "why": why,
            "access_modes": platform.get("access_modes", []),
            "auth": platform.get("auth", "none"),
            "bulk": bulk,
            "freshness": platform.get("freshness", "medium"),
            "limits": platform.get("limits", []),
            "bias": platform.get("bias", []),
            "adapter": platform.get("adapter", "none"),
            "cdp": bool(platform.get("cdp")),
            "notes": platform.get("notes", ""),
            "field_notes": [
                {
                    "id": note.get("id"),
                    "channel": note.get("channel"),
                    "restriction": note.get("restriction"),
                    "solution": note.get("solution"),
                    "verification": (note.get("verification") or {}).get("status"),
                    "helper": note.get("helper"),
                }
                for note in notes_by_platform.get(platform_id, []) + notes_by_platform.get("*", [])
            ],
        }
        if decision == "blocked":
            blocked.append(entry)
        else:
            if entry["cdp"]:
                # The plan carries the enforced runtime budget, not just prose:
                # one goto per cell, timeout cooldown, session time-box, headroom.
                entry["runtime_policy"] = _cdp_strategy().policy_for(platform_id).to_dict()
            if collection_policies.get(platform_id):
                # What one collection run may spend on this platform: access
                # modes, cadence, session cap, stop signals and dated sources.
                entry["collection_policy"] = collection_policies[platform_id]
            ranked.append(entry)
    ranked.sort(key=lambda item: (-item["score"], item["name"]))
    if not ranked:
        blocked.sort(key=lambda item: item["name"])
    return {
        "query": text,
        "domain": domain,
        "claim_types": claims,
        "require_bulk": require_bulk,
        "recommended": ranked[:12],
        "blocked": blocked,
        "strategies": strategies_for([item["id"] for item in ranked[:12]]),
        "runtime_policies": {
            item["id"]: item["runtime_policy"]
            for item in ranked[:12]
            if item.get("runtime_policy")
        },
        "collection_policies": {
            item["id"]: item["collection_policy"]
            for item in ranked[:12]
            if item.get("collection_policy")
        },
        "access_steps": [
            "优先官方 API / 授权导出 / 合规历史数据集；不做未授权抓取",
            "为每个平台记录访问依据、账号/应用、速率限制、保留与删除规则",
            "先跑小样与 pilot，确认字段、去重、偏差与边际新主题产出后再放量",
        ],
        "boundary": "平台可用不等于样本代表总体；平台选择必须记录选择偏差与覆盖缺口。",
    }


def platform_markdown(plan: dict[str, Any]) -> str:
    lines = [
        "# Askovo 平台雷达",
        "",
        f"- 需求：{plan['query']}",
        f"- 领域：`{plan.get('domain') or '未限定'}`；结论类型：{', '.join(plan['claim_types'])}",
        f"- 批量要求：{'是' if plan['require_bulk'] else '否'}",
        "",
        "## 推荐平台",
        "",
        "| 平台 | 适配分 | 可用性 | 批量 | 适配原因 | 主要限制 |",
        "|---|---|---|---|---|---|",
    ]
    for item in plan["recommended"]:
        lines.append(
            f"| {item['name']} (`{item['id']}`) | {item['score']} | {item['decision']} | "
            f"{item['bulk']} | {'；'.join(item['why'])} | {'；'.join(item['limits'][:2])} |"
        )
    if plan.get("blocked"):
        lines.extend(["", "## 不可直接批量采集", ""])
        for item in plan["blocked"]:
            lines.append(f"- {item['name']}：{item['notes']}")
    field_notes: list[dict[str, Any]] = []
    seen_notes: set[str] = set()
    for item in plan["recommended"]:
        for note in item.get("field_notes", []):
            note_id = str(note.get("id"))
            if note_id in seen_notes:
                continue
            seen_notes.add(note_id)
            field_notes.append(note)
    if field_notes:
        lines.extend(["", "## 已知平台限制与解法（实战）", ""])
        for note in field_notes:
            lines.append(
                f"- `{note.get('id')}`（{note.get('verification') or '未标注'}）："
                f"{note.get('restriction')} → {note.get('solution')}"
            )
        lines.append("")
        lines.append("> 记录的是实战限制与解法，不是访问许可；完整字段见 "
                     "`askovo platforms \"<需求>\" --field-notes`。")
    strategies = plan.get("strategies") or []
    if strategies:
        lines.extend(["", "## 多平台轮转策略（不变量优先）", ""])
        for strategy in strategies[:8]:
            lines.append(
                f"- **{strategy.get('name')}**（`{strategy.get('id')}`）："
                f"{strategy.get('mechanism')} 不变量：{strategy.get('invariant')}"
            )
        lines.append("")
        lines.append("> 完整策略表：`askovo platforms \"<需求>\" --strategies`。")
    lines.extend(["", "## 采集前", ""])
    lines.extend(f"- {item}" for item in plan.get("access_steps", []))
    lines.extend(["", "## 边界", "", plan.get("boundary", "")])
    return "\n".join(lines) + "\n"
