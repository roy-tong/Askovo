"""Askovo package module: ``askovo.analysis.corpus``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
from datetime import datetime
import hashlib
import json
import re

from askovo.core.paths import CHINESE_LEXICON_PATH, load_json, now
from askovo.evidence.ingest import corpus_reconciliation
from askovo.evidence.store import _evidence_claim, _evidence_form, _evidence_text


def _analysis_segments(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Descriptive segment counts; small cells stay visible but flagged."""
    dimensions = {
        "platform": lambda record: str(record.get("platform") or record.get("source_family") or "unknown"),
        "claim_type": lambda record: _evidence_claim(record),
        "evidence_form": lambda record: _evidence_form(record),
        "corpus_role": lambda record: str(record.get("corpus_role") or "unknown"),
    }
    total = len(records) or 1
    result: dict[str, Any] = {}
    for name, key in dimensions.items():
        buckets: dict[str, dict[str, Any]] = {}
        for record in records:
            value = key(record)
            bucket = buckets.setdefault(value, {"n": 0, "evidence_levels": {}})
            bucket["n"] += 1
            level = str(record.get("evidence_level") or "unregistered")
            bucket["evidence_levels"][level] = bucket["evidence_levels"].get(level, 0) + 1
        result[name] = [
            {
                "value": value,
                "n": bucket["n"],
                "share": round(bucket["n"] / total, 4),
                "low_n": bucket["n"] < 3,
                "evidence_levels": bucket["evidence_levels"],
            }
            for value, bucket in sorted(buckets.items(), key=lambda item: (-item[1]["n"], item[0]))
        ]
    return result


def _analysis_time_coverage(records: list[dict[str, Any]], study: dict[str, Any]) -> dict[str, Any]:
    months = sorted({
        _record_time(record)[:7]
        for record in records
        if len(_record_time(record)) >= 7
    })
    scope = study.get("scope") if isinstance(study.get("scope"), dict) else {}
    window = scope.get("source_time_window") if isinstance(scope.get("source_time_window"), dict) else {}
    start = str(window.get("start") or "")
    end = str(window.get("end") or "")
    outside = 0
    valid = False
    try:
        start_day = datetime.strptime(start, "%Y-%m-%d").date()
        end_day = datetime.strptime(end, "%Y-%m-%d").date()
        valid = True
    except (TypeError, ValueError):
        start_day = end_day = None
    if valid and start_day and end_day:
        for record in records:
            day = _record_time(record)[:10]
            try:
                parsed = datetime.strptime(day, "%Y-%m-%d").date()
            except (TypeError, ValueError):
                continue
            if parsed < start_day or parsed > end_day:
                outside += 1
    return {
        "months": months,
        "month_count": len(months),
        "window": {"start": start, "end": end} if valid else None,
        "outside_window": outside,
        "boundary": "时间覆盖只说明记录分布；不在窗口内的记录需要单独解释，不能当作总体趋势。",
    }


ANALYSIS_FIELD_CONCEPTS = {
    "record_id": ("record_id", "id"),
    "text": ("text", "body", "normalized_text", "content", "selftext"),
    "source_url": ("source_url", "url", "source_ref"),
    "created_at": ("created_at", "published_at", "source_time", "created", "timestamp", "created_utc", "time", "published_time", "date_text"),
}


ANALYSIS_REQUIRED_FIELDS = ("record_id",)


def _analysis_field_completeness(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Non-empty rates for the fields a downstream join depends on.

    A 0% rate on record_id is a normalization bug. text/source_url/created_at
    can legitimately be absent for first-party or structured material, so they
    are reported but only flagged for review, not declared a bug.
    """
    total = len(records)
    fields: dict[str, dict[str, Any]] = {}
    for concept, keys in ANALYSIS_FIELD_CONCEPTS.items():
        if concept == "text":
            non_empty = sum(1 for record in records if str(_evidence_text(record) or "").strip())
        else:
            non_empty = sum(
                1 for record in records
                if any(str(record.get(key) or "").strip() for key in keys)
            )
        fields[concept] = {
            "non_empty": non_empty,
            "ratio": round(non_empty / total, 3) if total else 0.0,
        }
    zero = [concept for concept, item in fields.items() if total and item["non_empty"] == 0]
    return {
        "fields": fields,
        "zero_rate_fields": zero,
        "required_zero_rate": [concept for concept in zero if concept in ANALYSIS_REQUIRED_FIELDS],
        "note": (
            "0% 的 record_id 是清洗/转换 bug；正文、source_url、created_at 对第一方或结构化材料"
            "可能本来为空，按来源复核后再判断。先修管线，不要改派生结论。"
        ),
    }


def _record_time(record: dict[str, Any]) -> str:
    """First known timestamp on a record; imports and captures use different aliases."""
    return str(
        record.get("created_at") or record.get("published_at") or record.get("source_time")
        or record.get("created") or record.get("timestamp") or record.get("created_utc")
        or record.get("time") or record.get("published_time") or record.get("date_text")
        or record.get("collected_at") or ""
    )


_CHINESE_LEXICON: tuple[set[str], int] | None = None


def _chinese_lexicon() -> tuple[set[str], int]:
    """Load the bundled Chinese lexicon once: (terms, max term length)."""
    global _CHINESE_LEXICON
    if _CHINESE_LEXICON is None:
        terms: set[str] = set()
        try:
            for line in CHINESE_LEXICON_PATH.read_text(encoding="utf-8").splitlines():
                word = line.strip()
                if word and not word.startswith("#"):
                    terms.add(word)
        except OSError:
            terms = set()
        longest = max((len(term) for term in terms), default=0)
        _CHINESE_LEXICON = (terms, longest)
    return _CHINESE_LEXICON


def _cjk_lexicon_terms(run: str) -> list[str]:
    """Greedy longest-match segmentation of one CJK run against the lexicon.

    Unmatched characters are skipped, so the caller never receives character
    fragments: a term appears only when the lexicon knows the word.
    """
    terms, longest = _chinese_lexicon()
    if not terms:
        return []
    found: list[str] = []
    index = 0
    while index < len(run):
        matched = ""
        for size in range(min(longest, len(run) - index), 1, -1):
            candidate = run[index:index + size]
            if candidate in terms:
                matched = candidate
                break
        if matched:
            found.append(matched)
            index += len(matched)
        else:
            index += 1
    return found


def _analysis_terms(text: str, stop: set[str]) -> list[str]:
    """Descriptive terms: Latin words (3+) plus lexicon-matched Chinese words."""
    terms: list[str] = []
    for token in re.findall(r"[A-Za-z]{3,}|[\u4e00-\u9fff]+", text.casefold()):
        if token[0].isascii():
            if token not in stop:
                terms.append(token)
        else:
            terms.extend(_cjk_lexicon_terms(token))
    return terms


def _query_terms(question: str, stop: set[str]) -> list[str]:
    """Match terms for a question; CJK runs with no lexicon hit fall back to
    2-char bigrams so an unseen word still matches records instead of
    silently returning zero hits."""
    terms: list[str] = []
    for token in re.findall(r"[A-Za-z]{3,}|[\u4e00-\u9fff]+", question.casefold()):
        if token[0].isascii():
            if token not in stop:
                terms.append(token)
            continue
        run_terms = _cjk_lexicon_terms(token)
        if run_terms:
            terms.extend(run_terms)
        elif len(token) >= 2:
            terms.extend(token[i:i + 2] for i in range(len(token) - 1))
    return terms


def _topic_counts(records: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        if key == "platform":
            value = str(record.get("platform") or record.get("source_family") or "unknown")
        else:
            value = str(record.get(key) or "unknown").strip() or "unknown"
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def _analysis_topics(records: list[dict[str, Any]], stop: set[str], *, max_topics: int = 8) -> list[dict[str, Any]]:
    """Deterministic co-occurrence topics; descriptive candidates, not prevalence claims."""
    doc_terms: list[tuple[dict[str, Any], set[str]]] = []
    df: dict[str, int] = {}
    for record in records:
        terms = {term for term in _analysis_terms(_evidence_text(record), stop) if len(term) >= 2}
        doc_terms.append((record, terms))
        for term in terms:
            df[term] = df.get(term, 0) + 1
    total = len(records)
    if total < 3:
        return []
    candidates = [
        term for term, count in df.items()
        if count >= 2 and count <= max(2, int(total * 0.65))
    ]
    candidates.sort(key=lambda term: (-df[term], term))
    candidates = candidates[:40]
    adjacency: dict[str, set[str]] = {term: set() for term in candidates}
    for _, terms in doc_terms:
        common = sorted(terms.intersection(candidates))
        for index, left in enumerate(common):
            for right in common[index + 1:]:
                adjacency[left].add(right)
                adjacency[right].add(left)
    visited: set[str] = set()
    clusters: list[set[str]] = []
    for term in candidates:
        if term in visited:
            continue
        stack = [term]
        component: set[str] = set()
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            component.add(current)
            for neighbor in adjacency[current]:
                if neighbor not in visited:
                    stack.append(neighbor)
        if len(component) >= 2 or df[term] >= 3:
            clusters.append(component)
    topics: list[dict[str, Any]] = []
    for component in clusters:
        members = [record for record, terms in doc_terms if terms.intersection(component)]
        if not members:
            continue
        terms_sorted = sorted(component, key=lambda term: (-df[term], term))
        topics.append({
            "terms": terms_sorted[:6],
            "record_count": len(members),
            "example_record_ids": [str(record.get("record_id") or "") for record in members[:3]],
            "platforms": _topic_counts(members, "platform"),
            "evidence_levels": _topic_counts(members, "evidence_level"),
            "note": "共现聚合的候选主题，不是总体主题比例；需要人工命名与复核",
        })
    topics.sort(key=lambda item: -item["record_count"])
    return topics[:max_topics]


_MECHANISM_RE = re.compile(
    r"因为|由于|所以|因此|导致|于是|才会|就会|because|so that|therefore|due to|as a result",
    re.IGNORECASE,
)


_CONTRAST_RE = re.compile(
    r"但|但是|然而|不过|却|而是|并非|不是|没有|but|however|although|though|instead|rather than",
    re.IGNORECASE,
)


def _analysis_mechanisms(records: list[dict[str, Any]], *, limit: int = 30) -> list[dict[str, Any]]:
    """Candidate mechanism/contrast sentences; markers are not proof of causality."""
    found: list[dict[str, Any]] = []
    for record in records:
        text = _evidence_text(record)
        for sentence in re.split(r"[。！？；\n.!?;]+", text):
            excerpt = sentence.strip()
            if len(excerpt) < 8:
                continue
            if _MECHANISM_RE.search(excerpt):
                kind = "mechanism_candidate"
            elif _CONTRAST_RE.search(excerpt):
                kind = "contrast_candidate"
            else:
                continue
            found.append({
                "kind": kind,
                "record_id": str(record.get("record_id") or ""),
                "platform": str(record.get("platform") or record.get("source_family") or "unknown"),
                "evidence_level": str(record.get("evidence_level") or "unclassified"),
                "text": excerpt[:300],
            })
            if len(found) >= limit:
                return found
    return found


def _analysis_duplicates(records: list[dict[str, Any]]) -> dict[str, Any]:
    groups: dict[str, list[str]] = {}
    for record in records:
        text = _evidence_text(record)
        digest = str(record.get("normalized_text_hash") or "")
        if not digest:
            digest = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
        groups.setdefault(digest, []).append(str(record.get("record_id") or ""))
    duplicates = [ids for ids in groups.values() if len(ids) > 1]
    return {
        "duplicate_groups": duplicates[:20],
        "duplicate_records": sum(len(group) for group in duplicates),
        "unique_records": len(groups),
        "note": "按正文哈希归并；近重复改写不会被误判为独立主题",
    }


def analyze_study(study_dir: Path, question: str | None = None) -> dict[str, Any]:
    study_dir = study_dir.resolve()
    records: list[dict[str, Any]] = []
    invalid_records = 0
    for name in ("02-data/normalized.jsonl", "02-data/evidence.jsonl"):
        path = study_dir / name
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                invalid_records += 1
                continue
            if isinstance(item, dict):
                records.append(item)
            else:
                invalid_records += 1
    seen_ids: set[str] = set()
    seen_hashes: set[str] = set()
    unique: list[dict[str, Any]] = []
    for record in records:
        platform = str(record.get("platform") or record.get("source_family") or "unknown")
        record_id = str(record.get("record_id") or "")
        text_hash = str(record.get("normalized_text_hash") or record.get("text_hash") or "")
        id_key = f"{platform}:{record_id}"
        hash_key = f"{platform}:{text_hash}"
        if (record_id and id_key in seen_ids) or (text_hash and hash_key in seen_hashes):
            continue
        if record_id:
            seen_ids.add(id_key)
        if text_hash:
            seen_hashes.add(hash_key)
        unique.append(record)
    by_platform: dict[str, int] = {}
    by_claim: dict[str, int] = {}
    by_month: dict[str, int] = {}
    by_form: dict[str, int] = {}
    lengths: list[int] = []
    text_blob: list[str] = []
    for record in unique:
        platform = str(record.get("platform") or record.get("source_family") or "unknown")
        claim = _evidence_claim(record)
        form = _evidence_form(record)
        by_platform[platform] = by_platform.get(platform, 0) + 1
        by_claim[claim] = by_claim.get(claim, 0) + 1
        by_form[form] = by_form.get(form, 0) + 1
        created = _record_time(record)
        if len(created) >= 7:
            month = created[:7]
            by_month[month] = by_month.get(month, 0) + 1
        text = _evidence_text(record)
        lengths.append(len(text))
        text_blob.append(text)
    stop = set("the and for with that this from are was were you your our not but have has had will can could should about into over under more most some such than then them they their there here what when where which who whom why how all any both each few other own same so too very just also".split())
    tokens: dict[str, int] = {}
    for text in text_blob:
        for token in _analysis_terms(text, stop):
            tokens[token] = tokens.get(token, 0) + 1
    top_terms = sorted(tokens.items(), key=lambda item: (-item[1], item[0]))[:30]
    matches = []
    if question:
        q_terms = _query_terms(question, stop)
        for record in unique:
            text = _evidence_text(record).lower()
            hit = [term for term in q_terms if term in text]
            if hit:
                matches.append({"record_id": record.get("record_id"), "platform": record.get("platform"), "hits": hit, "excerpt": _evidence_text(record)[:300]})
        matches.sort(key=lambda item: (-len(item["hits"]), str(item["record_id"])))
    try:
        study = load_json(study_dir / "study.json")
        if not isinstance(study, dict):
            study = {}
    except (OSError, json.JSONDecodeError):
        study = {}
    level_counts: dict[str, int] = {}
    for record in unique:
        level = str(record.get("evidence_level") or "unregistered")
        level_counts[level] = level_counts.get(level, 0) + 1
    field_completeness = _analysis_field_completeness(unique)
    analysis = {
        "generated_at": now(),
        "question": question,
        "records": len(unique),
        "invalid_records": invalid_records,
        "by_platform": by_platform,
        "by_claim_type": by_claim,
        "by_evidence_level": dict(sorted(level_counts.items())),
        "segments": _analysis_segments(unique),
        "segments_note": "描述性计数，n<3 的分段标记 low_n；不做显著性、因果或总体推断。",
        "time_coverage": _analysis_time_coverage(unique, study),
        "field_completeness": field_completeness,
        "topics": _analysis_topics(unique, stop),
        "mechanisms": _analysis_mechanisms(unique),
        "duplicates": _analysis_duplicates(unique),
        "corpus_reconciliation": corpus_reconciliation(unique),
        "by_evidence_form": by_form,
        "by_month": dict(sorted(by_month.items())),
        "avg_text_length": round(sum(lengths) / len(lengths), 1) if lengths else 0,
        "top_terms": [{"term": term, "count": count} for term, count in top_terms],
        "question_matches": matches[:50],
        "boundary": "描述性统计，不证明总体比例、因果或需求强度；跨平台去重与抽样偏差需人工复核。",
    }
    out_dir = study_dir / "04-findings"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "analysis.json").write_text(json.dumps(analysis, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# 跨平台分析",
        "",
        f"- 记录数：{analysis['records']}",
        f"- 平台分布：{json.dumps(by_platform, ensure_ascii=False)}",
        f"- 结论类型：{json.dumps(by_claim, ensure_ascii=False)}",
        f"- 证据形式：{json.dumps(by_form, ensure_ascii=False)}",
        f"- 平均文本长度：{analysis['avg_text_length']}",
        "",
        "## 字段完整性（管线体检）",
        "",
    ]
    field_labels = {
        "record_id": "记录 id",
        "text": "正文",
        "source_url": "来源 URL",
        "created_at": "发生时间",
    }
    for concept, item in field_completeness["fields"].items():
        lines.append(
            f"- {field_labels.get(concept, concept)}：{item['non_empty']}/{analysis['records']}"
            f"（{item['ratio']:.0%}）"
        )
    if field_completeness["required_zero_rate"]:
        lines.append(
            "- **0% 必填字段：" + "、".join(
                field_labels.get(item, item) for item in field_completeness["required_zero_rate"])
            + "**——先查清洗/转换是否丢字段，不要把 0% 当来源缺口。"
        )
    elif field_completeness["zero_rate_fields"]:
        lines.append(
            "- 0% 字段：" + "、".join(
                field_labels.get(item, item) for item in field_completeness["zero_rate_fields"])
            + "（第一方或结构化材料可能本来为空，按来源复核）。"
        )
    lines.extend([
        "",
        "> " + field_completeness["note"],
        "",
    ])
    stop = set("the and for with that this from are was were you your our not but have has had will can could should about into over under more most some such than then them they their there here what when where which who whom why how all any both each few other own same so too very just also".split())
    topics = _analysis_topics(records, stop)
    if topics:
        lines.extend(["## 候选主题（共现聚合）", ""])
        for index, topic in enumerate(topics, start=1):
            lines.append(
                f"{index}. **{' / '.join(topic['terms'])}**（{topic['record_count']} 条）"
                f" · 例：{', '.join(topic['example_record_ids'])}")
        lines.append("> 共现聚合只是候选主题，不是总体主题比例；需要人工命名与复核。")
        lines.append("")
    mechanisms = _analysis_mechanisms(records)
    if mechanisms:
        lines.extend(["## 机制与转折句（候选）", ""])
        for item in mechanisms[:12]:
            lines.append(
                f"- [{item['kind']}] `{item['record_id']}`（{item['platform']} / {item['evidence_level']}）：{item['text']}")
        lines.append("> 含因果/转折词的句子是候选机制或反证线索，不等于已验证因果。")
        lines.append("")
    duplicates = _analysis_duplicates(records)
    lines.extend([
        "## 重复与独立记录", "",
        f"- 重复组：{len(duplicates['duplicate_groups'])}；重复记录：{duplicates['duplicate_records']}；去重后独立记录：{duplicates['unique_records']}",
        f"> {duplicates['note']}",
        "",
        "## 高频词（候选主题，不是结论）",
        "",
    ])
    lines.extend(f"- {item['term']}：{item['count']}" for item in analysis["top_terms"][:20])
    if question:
        lines.extend(["", "## 与问题的匹配片段", ""])
        for item in matches[:10]:
            lines.append(f"- `{item['record_id']}`（{item['platform']}）：{item['excerpt']}")
    reconciliation = analysis["corpus_reconciliation"]
    lines.extend(["", "## 观察单元对账", ""])
    for unit, row in reconciliation["observation_units"].items():
        lines.append(
            "- %s：%d 条（%s）" % (
                unit, row["records"],
                "需求证据单元" if row["demand_facing"] else "非需求单元，不计入需求证据"))
    if reconciliation["merge_allowed"]:
        lines.append("- 合并判定：single_unit；只有一个观察单元，但记录数仍不等于用户数或需求强度。")
    else:
        lines.append(
            "- 合并判定：keep_separate；不同观察单元不能相加成一个样本总数，"
            "需求证据按单元分别阅读。")
        lines.append(
            "- 非需求记录：%d 条；需求证据单元：%s。" % (
                reconciliation["excluded_non_demand_records"],
                "、".join(reconciliation["demand_facing_units"]) or "无"))
    lines.append("> " + reconciliation["rule"])
    lines.extend(["", "## 分段（描述性）", ""])
    for dimension in ("platform", "claim_type", "corpus_role"):
        values = analysis["segments"].get(dimension) or []
        rendered = "；".join(
            f"{item['value']} {item['n']} 条" + ("（low_n）" if item["low_n"] else "")
            for item in values[:8]
        )
        lines.append(f"- {dimension}：{rendered or '无'}")
    coverage = analysis["time_coverage"]
    lines.extend([
        "",
        "## 时间覆盖",
        "",
        f"- 覆盖月份：{'、'.join(coverage['months']) or '无'}（{coverage['month_count']} 个月）",
        f"- 声明窗口：{json.dumps(coverage['window'], ensure_ascii=False) if coverage['window'] else '未配置'}",
        f"- 窗口外记录：{coverage['outside_window']} 条；窗口外记录需要单独解释。",
    ])
    lines.extend(["", "## 边界", "", analysis["boundary"]])
    (out_dir / "analysis.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"status": "analyzed", "analysis": str(out_dir / "analysis.json"), "markdown": str(out_dir / "analysis.md"), "records": len(unique)}
