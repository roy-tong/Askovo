"""Askovo package module: ``askovo.core.catalog``."""
from __future__ import annotations

from typing import Any
from typing import Iterable

from askovo.core.constants import INTENTS, RISK_RULES, STAGES, STAGE_HINTS
from askovo.core.paths import ASSETS, CATALOG_PATH, PACKS_DIR, load_json


def method_catalog() -> dict[str, Any]:
    catalog = load_json(CATALOG_PATH)
    if not isinstance(catalog, dict) or not isinstance(catalog.get("methods"), list):
        raise ValueError(f"invalid method catalog: {CATALOG_PATH}")
    return catalog


def methods() -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for item in method_catalog()["methods"]:
        if not isinstance(item, dict) or not item.get("id"):
            raise ValueError(f"invalid method entry in {CATALOG_PATH}")
        result[str(item["id"])] = item
    return result


def domain_packs() -> dict[str, dict[str, Any]]:
    packs: dict[str, dict[str, Any]] = {}
    for path in sorted(PACKS_DIR.glob("*.json")):
        pack = load_json(path)
        if not isinstance(pack, dict) or not pack.get("domain"):
            raise ValueError(f"invalid domain pack: {path}")
        packs[str(pack["domain"])] = pack
    return packs


def load_pack(domain: str) -> dict[str, Any]:
    packs = domain_packs()
    if domain not in packs:
        raise ValueError(f"unknown domain {domain!r}; choose from: {', '.join(sorted(packs))}")
    return packs[domain]


def _keyword_score(text: str, keywords: Iterable[str]) -> int:
    low = text.casefold()
    score = 0
    for keyword in keywords:
        key = str(keyword).casefold()
        if key and key in low:
            score += 2 if len(key) >= 4 else 1
    return score


def detect_domain(text: str, explicit: str | None = None) -> dict[str, Any]:
    packs = domain_packs()
    if explicit:
        if explicit not in packs:
            raise ValueError(f"unknown domain {explicit!r}")
        return {
            "domain": explicit,
            "label": packs[explicit]["label"],
            "confidence": 1.0,
            "scores": {explicit: 1.0},
            "needs_domain": False,
        }
    scores = {name: _keyword_score(text, pack.get("keywords", [])) for name, pack in packs.items()}
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    best, best_score = ranked[0]
    total = sum(scores.values())
    if best_score == 0:
        return {
            "domain": None,
            "label": None,
            "confidence": 0.0,
            "scores": scores,
            "needs_domain": True,
            "options": [{"domain": name, "label": packs[name]["label"]} for name in sorted(packs)],
        }
    confidence = round(min(0.98, 0.45 + best_score / max(total, 1) * 0.5), 2)
    alternatives = [
        {"domain": name, "label": packs[name]["label"], "score": score}
        for name, score in ranked[1:]
        if score > 0
    ]
    return {
        "domain": best,
        "label": packs[best]["label"],
        "confidence": confidence,
        "scores": scores,
        "alternatives": alternatives,
        "needs_domain": False,
    }


def detect_stage(text: str, explicit: str | None = None) -> dict[str, Any]:
    if explicit:
        if explicit not in STAGES:
            raise ValueError(f"unknown stage {explicit!r}; choose from: {', '.join(STAGES)}")
        return {"stage": explicit, "confidence": 1.0, "source": "explicit"}
    low = text.casefold()
    for stage, keywords in STAGE_HINTS:
        hits = [keyword for keyword in keywords if keyword in low]
        if hits:
            return {"stage": stage, "confidence": min(0.95, 0.55 + 0.1 * len(hits)), "source": "keywords", "hits": hits}
    return {"stage": "discovery", "confidence": 0.3, "source": "default"}


def detect_intent(text: str, explicit: str | None = None) -> dict[str, Any]:
    if explicit:
        if explicit not in INTENTS:
            raise ValueError(f"unknown intent {explicit!r}; choose from: {', '.join(INTENTS)}")
        return {"intent": explicit, "source": "explicit"}
    low = text.casefold()
    if any(keyword in low for keyword in ("导入", "已有数据", "现有访谈", "历史数据", "import", "ingest")):
        return {"intent": "import", "source": "keywords"}
    if any(keyword in low for keyword in ("提纲", "问卷", "协议", "招募", "脚本", "consent")):
        return {"intent": "instruments", "source": "keywords"}
    rules = (
        ("audit", ("审计", "评估", "能不能支持", "证据够不够", "复核", "review")),
        ("deliver", ("memo", "报告", "prd", "交付物", "决策纪要", "写一份", "业务方案")),
        ("instruments", ("提纲", "问卷", "协议", "招募", "脚本", "consent")),
        ("import", ("导入", "外部数据", "已有数据", "现有访谈", "历史数据", "import", "ingest")),
        ("sources", ("哪些平台", "在哪里找", "哪里有数据", "数据源", "平台有数据", "在哪找数据")),
        ("collect", ("爬取", "抓取", "采集", "批量获取", "大量数据", "collect", "scrape")),
        ("analyze", ("分析", "归纳", "聚类", "主题", "洞察", "整合", "analyze")),
        ("plan", ("计划", "怎么研究", "研究设计", "方案", "路线", "怎么验证")),
    )
    for intent, keywords in rules:
        if any(keyword in low for keyword in keywords):
            return {"intent": intent, "source": "keywords"}
    return {"intent": "route", "source": "default"}


def detect_risks(text: str) -> list[dict[str, str]]:
    low = text.casefold()
    found: list[dict[str, str]] = []
    for flag, keywords in RISK_RULES:
        hits = [keyword for keyword in keywords if keyword in low]
        if hits:
            found.append({"flag": flag, "hits": hits})
    return found


def _method_view(method: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": method["id"],
        "name": method["name"],
        "answers": method["answers"],
        "evidence_forms": method["evidence_forms"],
        "supports": method["supports"],
        "does_not_support": method["does_not_support"],
        "misreads": method["common_misreads"],
        "risk_flags": method.get("risk_flags", []),
        "source": method.get("source", ""),
    }


def platform_catalog() -> dict[str, Any]:
    path = ASSETS / "platform-catalog.json"
    data = load_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("platforms"), list):
        raise ValueError(f"invalid platform catalog: {path}")
    return data


def platform_index() -> dict[str, dict[str, Any]]:
    return {str(item["id"]): item for item in platform_catalog()["platforms"] if isinstance(item, dict) and item.get("id")}
