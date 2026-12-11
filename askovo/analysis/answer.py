"""Askovo package module: ``askovo.analysis.answer``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import json
import re

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()

from askovo.core.paths import load_json, now
from askovo.evidence.store import _evidence_text, evidence_store_integrity, load_evidence_store


ANSWER_SCHEMA = "askovo.research-answer/1"


ANSWER_MIN_SUPPORT = 3  # n<3 is low_n everywhere else in the engine; go needs it met


ANSWER_STOPWORDS = set(
    "the and for with that this from are was were you your our not but have has had will "
    "can could should about into over under more most some such than then them they their "
    "there here what when where which who whom why how all any both each few other own same "
    "so too very just also a an of to in on at or be is it as by we do does did".split())


_STATUS_QUO_MARKERS = ("不做", "维持现状", "保持现状", "停止", "放弃", "暂缓",
                       "do nothing", "status quo", "stop the", "cancel the", "postpone")


def _answer_terms(text: str) -> list[str]:
    return [token for token in
            re.findall(r"[A-Za-z]{3,}|[\u4e00-\u9fff]{2,4}", str(text or "").lower())
            if token not in ANSWER_STOPWORDS]


def _cjk_bigrams(text: str) -> set[str]:
    chars = re.findall(r"[\u4e00-\u9fff]", str(text or ""))
    return {chars[i] + chars[i + 1] for i in range(len(chars) - 1)}


def _option_match_keys(options: list[str]) -> list[set[str]]:
    """Distinctive match keys per option: CJK bigrams + latin tokens.

    Bigrams shared by two options (e.g. 「摄像头」in every alternative) cannot
    distinguish anything, so they are dropped; an option whose keys are all
    shared falls back to its full key set instead of matching nothing.
    """
    raw = []
    for option in options:
        keys = set(_answer_terms(option))
        keys |= {bigram.lower() for bigram in _cjk_bigrams(option)}
        raw.append(keys)
    distinctive = []
    for index, keys in enumerate(raw):
        shared = set().union(*(raw[other] for other in range(len(raw)) if other != index)) \
            if len(raw) > 1 else set()
        distinctive.append(keys - shared or keys)
    return distinctive


def _is_counter_record(record: dict[str, Any]) -> bool:
    return (str(record.get("claim_type")) == "counter"
            or str(record.get("corpus_role")) in ("control", "substitute_rejector")
            or str(record.get("evidence_level")) == "E4-")


def _answer_ref(record: dict[str, Any]) -> dict[str, Any]:
    ref = {
        "record_id": str(record.get("record_id") or ""),
        "source_family": str(record.get("source_family") or ""),
        "source_ref": str(record.get("source_ref") or ""),
        "evidence_level": str(record.get("evidence_level") or ""),
        "excerpt": _evidence_text(record)[:120],
    }
    if record.get("capture_id"):
        ref["capture_id"] = str(record.get("capture_id"))
    if record.get("capture_url"):
        ref["url"] = str(record.get("capture_url"))
    return ref


def _chain_node_states(study_dir: Path) -> dict[str, Any]:
    path = study_dir / "04-findings" / "product-reasoning.json"
    try:
        reasoning = load_json(path)
    except (OSError, json.JSONDecodeError):
        return {"available": False, "note": "no readable product-reasoning.json"}
    chains = reasoning.get("chains") if isinstance(reasoning, dict) else None
    if not isinstance(chains, list) or not chains:
        return {"available": False, "note": "no chains written yet; nodes stay hypotheses"}
    states: dict[str, Any] = {}
    for chain in chains:
        if not isinstance(chain, dict):
            continue
        chain_id = str(chain.get("id") or "")
        nodes = chain.get("nodes") if isinstance(chain.get("nodes"), dict) else {}
        states[chain_id] = {
            str(node): str((node_data or {}).get("status") or "hypothesis")
            for node, node_data in nodes.items()
        }
    return {"available": True, "chains": states}


def _decision_option_entries(study: dict[str, Any]) -> list[dict[str, str]]:
    """Normalize declared decision options; direction is explicit data only.

    Supported shapes::

        "options": ["Run a pilot", "Stop"]
        "option_directions": {"option-A": "go", "option-B": "no_go"}
        "options": [{"id": "pilot", "label": "Run a pilot", "direction": "go"}]

    A missing direction stays missing. Guessing polarity from words such as
    "stop" inverts statements like "stop delaying and launch the pilot", so the
    formal answer never reads direction out of free text.
    """
    decision = study.get("decision") if isinstance(study.get("decision"), dict) else {}
    raw = decision.get("options") or []
    directions = decision.get("option_directions") \
        if isinstance(decision.get("option_directions"), dict) else {}
    entries: list[dict[str, str]] = []
    for index, item in enumerate(raw):
        fallback_id = "option-%s" % (chr(ord("A") + index) if index < 26 else index + 1)
        if isinstance(item, dict):
            label = str(item.get("label") or item.get("statement") or "").strip()
            option_id = str(item.get("id") or "").strip() or fallback_id
            direction = str(item.get("direction")
                            or directions.get(option_id) or "").strip().lower()
        else:
            label = str(item).strip()
            option_id = fallback_id
            direction = str(directions.get(option_id) or "").strip().lower()
        entries.append({
            "id": option_id,
            "label": label,
            "direction": direction if direction in ("go", "no_go") else "",
        })
    return entries


def _option_direction(entries: list[dict[str, str]],
                      option_id: str | None) -> tuple[str, str | None]:
    if not option_id:
        return "", None
    for entry in entries:
        if entry["id"] == option_id:
            return entry["direction"], entry["label"]
    return "", None


def _select_canonical_chain(chains: list[dict[str, Any]],
                            records: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str]:
    """Pick the chain the current question is decided on; never default to [0].

    One chain is unambiguous. With several, the latest named DecisionRecord
    names the live chain; without a record the answer asks for an explicit
    choice instead of projecting whichever chain happens to be first.
    """
    if len(chains) == 1:
        return chains[0], ""
    if records:
        latest = max(
            records,
            key=lambda item: (_version_int(item.get("version")),
                              str(item.get("recorded_at") or "")))
        chain_id = str(latest.get("chain_id") or "")
        for chain in chains:
            if str(chain.get("id") or "") == chain_id:
                return chain, ""
        return None, "最新 DecisionRecord 指向的链 %r 不在 chains 里" % chain_id
    return None, ("存在 %d 条推理链，且没有 DecisionRecord 指定当前问题对应哪一条"
                  % len(chains))


def _version_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _canonical_business_decision(study_dir: Path, question: str) -> dict[str, Any]:
    """Project a formal business recommendation from the canonical seven-node chain.

    Lexical evidence matches never enter this projection. A formal recommendation
    requires a named DecisionRecord, a decided chain and audited support; the
    existing DecisionBrief builder owns the actual recommendation semantics.
    """
    reasoning_path = study_dir / "04-findings" / "product-reasoning.json"
    try:
        reasoning = load_json(reasoning_path)
    except (OSError, json.JSONDecodeError):
        reasoning = {}
    chains = reasoning.get("chains") if isinstance(reasoning, dict) else []
    records = reasoning.get("decision_records") if isinstance(reasoning, dict) else []
    chains = [item for item in (chains or []) if isinstance(item, dict)]
    records = [item for item in (records or []) if isinstance(item, dict)
               and str(item.get("decision_maker") or "").strip()]
    base = {
        "kind": "not_ready",
        "status": "needs_decision_record",
        "statement": None,
        "recommended_option_id": None,
        "approved": False,
        "canonical_ref": "04-findings/product-reasoning.json",
        "next_action": "人工完成七节点挂接与审计后：askovo decision record STUDY --chain CHAIN --by OWNER",
    }
    if not chains:
        base["status"] = "needs_canonical_chain"
        base["next_action"] = "先挂接 demand judgment 与七节点链，再记录负责人 DecisionRecord"
        return base
    chain, selection_problem = _select_canonical_chain(chains, records)
    if chain is None:
        base.update(status="needs_chain_selection", reason=selection_problem,
                    chain_candidates=[str(item.get("id") or "") for item in chains],
                    next_action=("明确当前问题对应哪条链，再记录负责人 DecisionRecord："
                                 "askovo decision record %s --chain <CHAIN_ID> --by OWNER"
                                 % study_dir))
        return base
    chain_id = str(chain.get("id") or "")
    matching = [item for item in records if str(item.get("chain_id") or "") == chain_id]
    if not matching:
        base["next_action"] = (
            "词汇匹配只作研究辅助；正式业务决定先执行："
            "askovo decision record %s --chain %s --by OWNER" % (study_dir, chain_id))
        return base
    matching.sort(key=lambda item: _version_int(item.get("version")))
    decision_record = matching[-1]
    try:
        import decision_brief
        brief = decision_brief.build(study_dir, question=question, chain_id=chain_id)
    except Exception as exc:  # noqa: BLE001 正式投影失败时不能退回词汇 go
        base.update(status="projection_failed", reason="%s: %s" % (type(exc).__name__, exc))
        return base
    recommendation = brief.get("recommendation") or {}
    return {
        "kind": str(recommendation.get("kind") or "hold"),
        "status": str(brief.get("decision_status") or "hold"),
        "statement": recommendation.get("statement"),
        "recommended_option_id": brief.get("recommended_option_id"),
        "approved": False,
        "not_approved": True,
        "stale": brief.get("artifact_status") == "stale",
        "source_fingerprint": brief.get("source_fingerprint"),
        "canonical_ref": "04-findings/product-reasoning.json",
        "decision_record": {
            "record_id": decision_record.get("record_id"),
            "version": decision_record.get("version"),
            "decision_maker": decision_record.get("decision_maker"),
        },
        "audit": {
            "supported_chain": bool(recommendation.get("kind") == "recommend"),
            "basis": recommendation.get("ranking_basis"),
        },
        "next_action": brief.get("next_required_action"),
    }


def answer_study(study_dir: Path, question: str | None = None) -> dict[str, Any]:
    """Answer the study's decision question from the evidence store, or refuse.

    Two separate projections share one output:
    - lexical support/counter matches are research assistance only and can at
      most recommend ``continue_research``;
    - a formal go/no-go comes only from the canonical seven-node chain,
      audited support and a named DecisionRecord via ``business_decision``.
    normalized.jsonl is deliberately excluded: only the canonical evidence
    store participates in either projection.
    """
    study_dir = Path(study_dir).resolve()
    study = load_json(study_dir / "study.json")
    if not isinstance(study, dict):
        study = {}
    decision = study.get("decision") if isinstance(study.get("decision"), dict) else {}
    question = str(question or decision.get("question") or "").strip()
    option_entries = _decision_option_entries(study)
    options = [entry["label"] for entry in option_entries if entry["label"]]
    # One evidence authority: the same qualified store that audit/deliver use.
    # Reading evidence.jsonl directly let unqualified rows join the lexical
    # counts and let a corrupt file pass as a smaller corpus (A-09).
    integrity = evidence_store_integrity(study_dir)
    store = load_evidence_store(study_dir)
    unique: list[dict[str, Any]] = list(store["records"])

    match_keys = _option_match_keys(options)
    support = [{
        "option": option,
        "match_keys": sorted(keys)[:12],
        "supporting_refs": [],
        "counter_refs": [],
    } for option, keys in zip(options, match_keys)]
    for record in unique:
        text = _evidence_text(record).lower()
        counter = _is_counter_record(record)
        for entry in support:
            if any(key in text for key in entry["match_keys"]):
                (entry["counter_refs"] if counter else entry["supporting_refs"]).append(
                    _answer_ref(record))

    level_counts: dict[str, int] = {}
    family_counts: dict[str, int] = {}
    for record in unique:
        level = str(record.get("evidence_level") or "unregistered")
        level_counts[level] = level_counts.get(level, 0) + 1
        family = str(record.get("source_family") or "unknown")
        family_counts[family] = family_counts.get(family, 0) + 1

    minimum_evidence = [str(item) for item in (decision.get("minimum_evidence") or [])]
    answer_status = "unanswerable"
    decision_value = "unanswerable"
    lexical_decision = "unanswerable"
    leading_option: str | None = None
    gaps: list[dict[str, Any]] = []

    if not integrity["valid"]:
        # A corrupt store can hide the record a conclusion depends on. Refuse a
        # trusted answer instead of quietly answering from fewer rows.
        answer_status = "invalid_evidence_store"
        decision_value = lexical_decision = "unanswerable"
        gaps.append({
            "gap": ("02-data/evidence.jsonl 有 %d 行无法解析，拒绝给出可信结论；"
                    "不能把损坏当成语料变少" % len(integrity["problems"])),
            "next_actions": [
                "修复或重导证据行（备份原文件后逐行检查 line 字段）",
                "确认修复后重跑 askovo audit 与 askovo answer",
            ],
            "problems": integrity["problems"][:10],
        })
    elif not unique:
        gaps.append({"gap": "证据库为空：还没有任何经审核登记的证据",
                     "next_actions": [
                         "粘贴文本：askovo import <study> <file> --source-family paste --evidence-level E1",
                         "可见页面：askovo capture page <study> --url … --ack-terms，再 capture accept --by NAME",
                         "截图 OCR：capture page --ocr 后用 capture accept --from ocr"]})
        for item in minimum_evidence:
            gaps.append({"gap": f"决策最低证据要求未满足：{item}", "next_actions": []})
        gates = study.get("quality_gates") if isinstance(study.get("quality_gates"), dict) else {}
        if gates.get("required_corpus_roles"):
            gaps.append({"gap": "必需语料角色尚无记录："
                         + ", ".join(map(str, gates["required_corpus_roles"])),
                         "next_actions": []})
    elif not options:
        gaps.append({"gap": "study.decision.options 为空：没有可比较的选项",
                     "next_actions": ["在 study.json 的 decision.options 里写出至少两个选项"]})
    elif not any(entry["supporting_refs"] or entry["counter_refs"] for entry in support):
        answer_status = "unanswerable"
        gaps.append({"gap": f"证据库有 {len(unique)} 条记录，但没有一条提到任何选项的内容",
                     "next_actions": ["检查选项措辞是否与语料同词，或补充针对性语料"]})
        for item in minimum_evidence:
            gaps.append({"gap": f"决策最低证据要求未满足：{item}", "next_actions": []})
    else:
        ranked = sorted(support, key=lambda entry: (-len(entry["supporting_refs"]),
                                                    entry["option"]))
        top = ranked[0]
        tied = [entry["option"] for entry in ranked
                if len(entry["supporting_refs"]) == len(top["supporting_refs"])]
        leading_option = top["option"]
        if len(tied) > 1:
            answer_status = "inconclusive"
            decision_value = lexical_decision = "continue_research"
            gaps.append({"gap": f"选项并列领先（各 {len(top['supporting_refs'])} 条支持）："
                         + "、".join(tied),
                         "next_actions": ["补充能区分并列选项的证据"]})
        elif top["counter_refs"]:
            answer_status = "contested"
            decision_value = lexical_decision = "continue_research"
            gaps.append({
                "gap": f"领先选项「{leading_option}」存在 {len(top['counter_refs'])} 条反证；"
                       "支持数不能淹没反证，需人工裁决",
                "next_actions": ["人工审核反证记录，或收集能回应反证的新证据"]})
        elif len(top["supporting_refs"]) < ANSWER_MIN_SUPPORT:
            answer_status = "supported_low_n"
            decision_value = lexical_decision = "continue_research"
            gaps.append({
                "gap": f"领先选项「{leading_option}」仅 {len(top['supporting_refs'])} 条支持"
                       f"（低于 {ANSWER_MIN_SUPPORT}）",
                "next_actions": ["继续采集，或接受低样本并人工签注"]})
        else:
            answer_status = "supported"
            lowered = leading_option.lower()
            status_quo = any(marker in lowered or marker in leading_option
                             for marker in _STATUS_QUO_MARKERS)
            decision_value = lexical_decision = "no_go" if status_quo else "go"

    business_decision = _canonical_business_decision(study_dir, question)
    if lexical_decision in ("go", "no_go"):
        # Lexical matches can guide the next research step, never authorize a
        # business go. Without a canonical recommendation the terminal advice
        # is deliberately continue_research, even with 3+ same-source E1 hits.
        decision_value = "continue_research"
        if business_decision.get("kind") != "recommend":
            gaps.append({
                "gap": "词汇命中只是研究辅助，不能直接形成做/不做的业务决定",
                "next_actions": [business_decision.get("next_action")
                                 or "完成七节点、审计与负责人 DecisionRecord"],
            })
    if integrity["valid"] \
            and business_decision.get("kind") == "recommend" \
            and business_decision.get("status") == "ready" \
            and not business_decision.get("stale"):
        # Direction comes from the structured option identity, not from words in
        # the recommendation text ("停止拖延，立即上线试点" must not read as no_go).
        direction, direction_label = _option_direction(
            option_entries, business_decision.get("recommended_option_id"))
        if direction:
            decision_value = direction
        else:
            decision_value = "continue_research"
            gaps.append({
                "gap": ("正式建议指向的选项没有结构化方向：recommended_option_id=%r，"
                        "option=%r；不做文字关键词推断"
                        % (business_decision.get("recommended_option_id"),
                           direction_label)),
                "next_actions": [
                    "在 study.json 的 decision.option_directions 为每个选项写 go / no_go，"
                    "或把 options 改成带 id/label/direction 的对象后重跑 answer",
                ],
            })

    supporting_levels = sorted({
        ref["evidence_level"]
        for entry in support for ref in entry["supporting_refs"]})
    result = {
        "schema": ANSWER_SCHEMA,
        "generated_at": now(),
        "question": question,
        "options": options,
        "answer_status": answer_status,
        "decision": decision_value,
        "leading_option": leading_option,
        "lexical_projection": {
            "answer_status": answer_status,
            "candidate_decision": lexical_decision,
            "leading_option": leading_option,
            "business_decision_allowed": False,
            "note": "选项词命中只用于研究辅助；同源E1、关键词数量或normalized-only记录均不能产生正式go",
        },
        "business_decision": business_decision,
        "support": support,
        "option_directions": {
            entry["id"]: entry["direction"]
            for entry in option_entries if entry["direction"]},
        "evidence_store": {
            "valid": integrity["valid"],
            "qualified_records": len(unique),
            "problems": integrity["problems"][:10],
            "note": "答案与 audit/deliver 共用同一合格证据集；损坏行不静默跳过",
        },
        "evidence_summary": {
            "records": len(unique),
            "by_evidence_level": dict(sorted(level_counts.items())),
            "by_source_family": dict(sorted(family_counts.items())),
            "min_support_for_go": ANSWER_MIN_SUPPORT,
        },
        "supporting_evidence_levels": supporting_levels,
        "gaps": gaps,
        "chain_context": _chain_node_states(study_dir),
        "boundary": (
            "词汇计数只作研究辅助，最多建议继续研究；不证明总体比例、因果或付费意愿。"
            "正式go/no-go只来自七节点+审计支持+负责人DecisionRecord；"
            "反证不被支持数淹没；引用只回链02-data/evidence.jsonl，normalized-only不参与。"
            if unique else
            "无证据时本答案只声明不可回答与缺口，不产生任何结论。"),
        "evidence_file": str(study_dir / "02-data/evidence.jsonl"),
    }
    out_dir = study_dir / "04-findings"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "research-answer.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [f"# 研究答案：{question or '（未设置决策问题）'}", ""]
    lines.append(
        f"> 正式业务决策：`{business_decision.get('kind')}` / `{business_decision.get('status')}`；"
        f"当前建议：`{decision_value}`；批准：**否**。"
        f"依据：{business_decision.get('canonical_ref')}。")
    if answer_status in ("unanswerable", "invalid_evidence_store"):
        lines.append("> 词汇辅助：**拒绝给出结论**——"
                     + ("证据文件有无法解析的行，先修复再回答。"
                        if answer_status == "invalid_evidence_store"
                        else "证据库没有可用匹配，缺口如下；不会编造结论。"))
    else:
        label = {"supported": "证据支持", "supported_low_n": "低样本支持",
                 "contested": "存在反证", "inconclusive": "并列未决"}[answer_status]
        lines.append(f"> 词汇辅助：**{label}**；候选：`{lexical_decision}`；"
                     f"领先选项：{leading_option or '—'}（不直接构成业务决定）。")
    lines += ["", "## 各选项证据（回链采集来源）", ""]
    for entry in support:
        lines.append(f"### {entry['option']}")
        lines.append(f"- 支持 {len(entry['supporting_refs'])} 条 / 反证 {len(entry['counter_refs'])} 条")
        for ref in entry["supporting_refs"]:
            back = f"（回链 {ref['record_id']} · {ref['source_family']}"
            back += f" · {ref.get('capture_id')})" if ref.get("capture_id") else "）"
            lines.append(f"- 支持{back}：{ref['excerpt']}")
        for ref in entry["counter_refs"]:
            lines.append(f"- 反证（回链 {ref['record_id']}）：{ref['excerpt']}")
        lines.append("")
    if gaps:
        lines += ["## 缺口与下一步", ""]
        for item in gaps:
            lines.append(f"- {item['gap']}")
            for action in item.get("next_actions") or []:
                lines.append(f"  - {action}")
        lines.append("")
    lines += ["## 边界", "", result["boundary"], "",
              f"- 证据等级分布：{json.dumps(result['evidence_summary']['by_evidence_level'], ensure_ascii=False)}",
              f"- 机器真值：`02-data/evidence.jsonl` 与 `04-findings/product-reasoning.json`；本文件是投影。"]
    (out_dir / "research-answer.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result
