# Source fragment 10 of sure_engine.py; executed by the facade.
from __future__ import annotations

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
def cli_answer(args: Any) -> int:
    try:
        result = answer_study(Path(args.study_dir),
                              question=str(getattr(args, "question", "") or "").strip() or None)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": f"{type(exc).__name__}: {exc}"},
                         ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
def cli_platforms(args: Any) -> int:
    domain = args.domain
    inferred = None
    if not domain:
        info = detect_domain(args.need)
        if info.get("domain"):
            domain = info["domain"]
            inferred = {"domain": domain, "label": info.get("label"), "confidence": info.get("confidence")}
    plan = platform_fit(args.need, domain, getattr(args, "claim_type", None), getattr(args, "bulk", False))
    if inferred:
        plan["inferred_domain"] = inferred
    platform_filter = getattr(args, "platform", None)
    if platform_filter:
        plan["recommended"] = [item for item in plan["recommended"] if item["id"] == platform_filter]
        plan["blocked"] = [item for item in plan["blocked"] if item["id"] == platform_filter]
        for section in ("runtime_policies", "collection_policies"):
            if isinstance(plan.get(section), dict):
                plan[section] = {
                    key: value for key, value in plan[section].items() if key == platform_filter
                }
        plan["platform_filter"] = platform_filter
        known = sorted(set(platform_index()) | set(field_notes_index()))
        if platform_filter not in known:
            print(
                f"unknown platform: {platform_filter} (known: {', '.join(known)})",
                file=sys.stderr,
            )
            return 2
        if not plan["recommended"] and not plan["blocked"]:
            # A known source can sit outside the top-ranked set; --field-notes,
            # --policies and --json still have a truthful answer for it.
            plan["platform_filter_note"] = (
                f"{platform_filter} is a known source but is not in the current ranked set; "
                "showing its notes/policies only."
            )
        notes = field_notes_for([platform_filter])
    else:
        notes = field_notes_for([item["id"] for item in plan["recommended"]])
    plan["field_notes"] = notes
    strategy_platforms = [platform_filter] if platform_filter else [item["id"] for item in plan["recommended"]]
    plan["strategies"] = strategies_for(strategy_platforms)
    if getattr(args, "policies", False):
        catalog = platform_index()
        declared = set((field_notes_catalog().get("source_types") or {}).keys())
        plan["runtime_policies"] = {
            platform: _cdp_strategy().policy_for(platform).to_dict()
            for platform in strategy_platforms
            if platform in declared or catalog.get(platform, {}).get("cdp")
        }
    if getattr(args, "collection_policies", False):
        catalog = collection_policy_catalog()
        plan["collection_policies"] = {
            platform: collection_policy_for(platform)
            for platform in strategy_platforms
            if platform in catalog
        }
    if getattr(args, "json", False):
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    elif getattr(args, "field_notes", False):
        print(field_notes_markdown(notes=notes, platform=platform_filter))
    elif getattr(args, "strategies", False):
        print(strategies_markdown(plan["strategies"]))
    elif getattr(args, "policies", False):
        print(runtime_policies_markdown(list(plan["runtime_policies"])))
    elif getattr(args, "collection_policies", False):
        print(collection_policies_markdown(list(plan["collection_policies"])))
    else:
        print(platform_markdown(plan))
    return 0
def cli_collect(args: Any) -> int:
    try:
        result = collect_platform(
            Path(args.study_dir),
            args.platform,
            args.query,
            limit=args.limit,
            dry_run=args.dry_run,
            fixture=Path(args.fixture) if args.fixture else None,
            cdp_url=args.cdp_url,
            url=args.url,
            ack_terms=args.ack_terms,
            attach_existing=bool(getattr(args, "attach_existing", False)),
            account=str(getattr(args, "account", "") or ""),
            account_policy_path=(Path(args.account_policy)
                                 if getattr(args, "account_policy", "") else None),
        )
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError, ConnectionError, urllib.error.URLError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    status = result.get("status")
    if status in {"terms_required", "cdp_not_allowed"}:
        return 4
    if status in {"collected", "planned"}:
        return 0
    return 3
def cli_analyze(args: Any) -> int:
    try:
        result = analyze_study(Path(args.study_dir), args.question)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if getattr(args, "semantic", False):
        import semantic_candidates
        study_dir = Path(args.study_dir).resolve()
        try:
            records = semantic_candidates.load_records(study_dir)
            summary = semantic_candidates.run_semantic_analysis(
                study_dir, records,
                question=args.question or "",
                provider=getattr(args, "semantic_provider", "auto"),
                allow_external=bool(getattr(args, "allow_external", False)),
                max_records=int(getattr(args, "semantic_max_records", 120)),
                batch_size=int(getattr(args, "semantic_batch_size", 20)),
                retrieval=getattr(args, "retrieval", "auto"),
            )
        except semantic_candidates.SemanticUnavailable as exc:
            print("%s%s" % (exc, ("\n" + exc.suggestion) if exc.suggestion else ""),
                  file=sys.stderr)
            return 2 if exc.reason_code == "EXTERNAL_NOT_AUTHORIZED" else 1
        except (semantic_candidates.SemanticError, OSError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        result["semantic"] = summary
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if summary.get("status") in ("failed", "partial") else 0
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
QUEUE_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    platform TEXT NOT NULL,
    query TEXT NOT NULL,
    limit_n INTEGER NOT NULL DEFAULT 100,
    fixture TEXT,
    cdp_url TEXT,
    url TEXT,
    ack_terms INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    next_at REAL NOT NULL DEFAULT 0,
    lease_until REAL NOT NULL DEFAULT 0,
    worker_id TEXT,
    last_error TEXT,
    record_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_status_next ON jobs(status, next_at);
CREATE TABLE IF NOT EXISTS rate_state (
    platform TEXT PRIMARY KEY,
    next_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS account_quota_state (
    platform TEXT NOT NULL,
    account TEXT NOT NULL,
    day TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(platform, account)
);
"""
class QueueStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def init(self) -> None:
        with self._connect() as conn:
            conn.executescript(QUEUE_SCHEMA)

    def add(
        self,
        platform: str,
        query: str,
        limit: int = 100,
        fixture: Path | None = None,
        cdp_url: str | None = None,
        url: str | None = None,
        ack_terms: bool = False,
        max_attempts: int = 3,
    ) -> str:
        job_id = uuid.uuid4().hex[:12]
        stamp = now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO jobs (id, platform, query, limit_n, fixture, cdp_url, url, ack_terms, max_attempts, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    job_id, platform, query, limit,
                    str(fixture) if fixture else None,
                    cdp_url, url, 1 if ack_terms else 0, max_attempts, stamp, stamp,
                ),
            )
        return job_id

    def lease(self, worker_id: str, lease_seconds: float = 300) -> dict[str, Any] | None:
        now_ts = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT * FROM jobs WHERE "
                    "(status IN ('pending','retry') AND next_at <= ?) "
                    "OR (status = 'running' AND lease_until < ?) "
                    "ORDER BY created_at LIMIT 1",
                    (now_ts, now_ts),
                ).fetchone()
                if row is None:
                    conn.execute("COMMIT")
                    return None
                conn.execute(
                    "UPDATE jobs SET status='running', worker_id=?, lease_until=?, attempts=attempts+1, updated_at=? WHERE id=?",
                    (worker_id, now_ts + lease_seconds, now(), row["id"]),
                )
                conn.execute("COMMIT")
                result = dict(row)
                result["attempts"] = int(result["attempts"]) + 1
                return result
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def renew(self, job_id: str, worker_id: str, lease_seconds: float) -> bool:
        now_ts = time.time()
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE jobs SET lease_until=?, updated_at=? "
                "WHERE id=? AND status='running' AND worker_id=? AND lease_until>?",
                (now_ts + lease_seconds, now(), job_id, worker_id, now_ts),
            )
            return cursor.rowcount == 1

    def complete(self, job_id: str, records: int, worker_id: str) -> bool:
        now_ts = time.time()
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE jobs SET status='done', record_count=?, lease_until=0, worker_id=NULL, updated_at=? "
                "WHERE id=? AND status='running' AND worker_id=? AND lease_until>?",
                (records, now(), job_id, worker_id, now_ts),
            )
            return cursor.rowcount == 1

    def fail(self, job_id: str, error: str, attempts: int, worker_id: str, max_attempts: int = 3) -> bool:
        stamp = now()
        now_ts = time.time()
        with self._connect() as conn:
            if attempts >= max_attempts:
                cursor = conn.execute(
                    "UPDATE jobs SET status='failed', last_error=?, lease_until=0, worker_id=NULL, updated_at=? "
                    "WHERE id=? AND status='running' AND worker_id=? AND lease_until>?",
                    (error[:2000], stamp, job_id, worker_id, now_ts),
                )
            else:
                delay = min(300, 5 * (2 ** max(0, attempts - 1)))
                cursor = conn.execute(
                    "UPDATE jobs SET status='retry', last_error=?, next_at=?, lease_until=0, worker_id=NULL, updated_at=? "
                    "WHERE id=? AND status='running' AND worker_id=? AND lease_until>?",
                    (error[:2000], now_ts + delay, stamp, job_id, worker_id, now_ts),
                )
            return cursor.rowcount == 1

    def retry_failed(self) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE jobs SET status='pending', attempts=0, next_at=0, last_error=NULL, updated_at=? WHERE status='failed'",
                (now(),),
            )
            return int(cursor.rowcount or 0)

    def acquire_rate(self, platform: str, min_interval: float) -> float:
        if min_interval <= 0:
            return 0.0
        now_ts = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT next_at FROM rate_state WHERE platform=?", (platform,)).fetchone()
                slot = now_ts if row is None else max(now_ts, float(row["next_at"]))
                wait = slot - now_ts
                if row is None:
                    conn.execute(
                        "INSERT INTO rate_state (platform, next_at) VALUES (?, ?)",
                        (platform, slot + min_interval),
                    )
                else:
                    conn.execute(
                        "UPDATE rate_state SET next_at=? WHERE platform=?",
                        (slot + min_interval, platform),
                    )
                conn.execute("COMMIT")
                return wait
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def acquire_daily(self, platform: str, account: str, daily_cap: int | None) -> float:
        """Atomically reserve one collection request in this account's UTC day."""
        if daily_cap is None:
            return 0.0
        if type(daily_cap) is not int or daily_cap < 0:
            raise ValueError("daily_cap must be a non-negative integer")
        now_ts = time.time()
        day = datetime.fromtimestamp(now_ts, tz=timezone.utc).date().isoformat()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT day, count FROM account_quota_state WHERE platform=? AND account=?",
                    (platform, account),
                ).fetchone()
                count = int(row["count"]) if row is not None and row["day"] == day else 0
                if count >= daily_cap:
                    moment = datetime.fromtimestamp(now_ts, tz=timezone.utc)
                    tomorrow = datetime.fromtimestamp(now_ts + 86400, tz=timezone.utc).date()
                    reset = datetime.combine(
                        tomorrow, datetime.min.time(), tzinfo=timezone.utc,
                    )
                    conn.execute("COMMIT")
                    return max(0.0, reset.timestamp() - moment.timestamp())
                if row is None:
                    conn.execute(
                        "INSERT INTO account_quota_state(platform, account, day, count) "
                        "VALUES (?, ?, ?, 1)", (platform, account, day),
                    )
                else:
                    conn.execute(
                        "UPDATE account_quota_state SET day=?, count=? "
                        "WHERE platform=? AND account=?",
                        (day, count + 1, platform, account),
                    )
                conn.execute("COMMIT")
                return 0.0
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def has_work(self) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM jobs WHERE status IN ('pending','retry','running')"
            ).fetchone()
            return bool(row and row["n"])

    def status(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, platform, COUNT(*) AS n, SUM(record_count) AS records FROM jobs GROUP BY status, platform ORDER BY status, platform"
            ).fetchall()
            recent = conn.execute(
                "SELECT id, platform, status, attempts, last_error, updated_at FROM jobs WHERE last_error IS NOT NULL ORDER BY updated_at DESC LIMIT 5"
            ).fetchall()
        return {
            "db": str(self.db_path),
            "counts": [dict(row) for row in rows],
            "recent_errors": [dict(row) for row in recent],
            "has_work": self.has_work(),
        }
DEFAULT_RATE_SECONDS = {"github": 6.0, "reddit": 2.0}
def _rate_for(platform: str, override: float | None) -> float:
    if override is not None:
        return override
    return DEFAULT_RATE_SECONDS.get(platform, 5.0)
def _account_view(
    platform: str,
    account: str = "",
    policy_path: Path | None = None,
) -> dict[str, Any]:
    from connectors import account_policy
    return account_policy.view_for(
        platform, "collect", account, path=policy_path,
    )
def _account_quota_store(policy_path: Path | None = None) -> QueueStore:
    from connectors import account_policy
    store = QueueStore(account_policy.quota_db_path(policy_path))
    store.init()
    return store
def run_queue(
    study_dir: Path,
    workers: int = 2,
    min_interval: float | None = None,
    lease_seconds: float = 300,
    account: str = "",
    account_policy_path: Path | None = None,
) -> dict[str, Any]:
    if workers < 1:
        raise ValueError("workers must be at least 1")
    if not math.isfinite(lease_seconds) or lease_seconds <= 0:
        raise ValueError("lease_seconds must be a positive finite number")
    if min_interval is not None and (not math.isfinite(min_interval) or min_interval < 0):
        raise ValueError("min_interval must be a non-negative finite number")
    study_dir = study_dir.resolve()
    store = QueueStore(study_dir / "01-sources" / "queue.db")
    store.init()
    summary = {"workers": workers, "leased": 0, "done": 0, "failed": 0, "records": 0}
    lock = threading.Lock()

    def worker(worker_id: str) -> None:
        while True:
            job = store.lease(worker_id, lease_seconds)
            if job is None:
                if not store.has_work():
                    return
                time.sleep(0.5)
                continue
            with lock:
                summary["leased"] += 1
            stop_heartbeat = threading.Event()
            lease_lost = threading.Event()

            def heartbeat() -> None:
                while not stop_heartbeat.wait(max(0.1, lease_seconds / 3)):
                    try:
                        if not store.renew(job["id"], worker_id, lease_seconds):
                            lease_lost.set()
                            return
                    except sqlite3.Error:
                        lease_lost.set()
                        return

            heartbeat_thread = threading.Thread(target=heartbeat, daemon=True)
            heartbeat_thread.start()
            try:
                account_view = _account_view(
                    job["platform"], account, account_policy_path,
                )
                daily_wait = (_account_quota_store(account_policy_path).acquire_daily(
                    job["platform"], account_view["account_id"] or account,
                    account_view["daily_cap"],
                ) if account_view["daily_cap"] is not None else 0.0)
                if daily_wait > 0:
                    time.sleep(daily_wait)
                if lease_lost.is_set():
                    return
                wait = store.acquire_rate(job["platform"], _rate_for(job["platform"], min_interval))
                if wait > 0:
                    time.sleep(wait)
                if lease_lost.is_set():
                    return
                result = collect_platform(
                    study_dir,
                    job["platform"],
                    job["query"],
                    limit=int(job["limit_n"]),
                    fixture=Path(job["fixture"]) if job["fixture"] else None,
                    run_id=f"job-{job['id']}-attempt-{job['attempts']}",
                    cdp_url=job["cdp_url"],
                    url=job["url"],
                    ack_terms=bool(job["ack_terms"]),
                    lease_valid=lambda: not lease_lost.is_set(),
                    account=account,
                    account_policy_path=account_policy_path,
                    quota_reserved=True,
                )
                status = result.get("status")
                if status == "lease_lost":
                    return
                if status == "collected":
                    records = int(result.get("records", 0))
                    if store.complete(job["id"], records, worker_id):
                        with lock:
                            summary["done"] += 1
                            summary["records"] += records
                else:
                    recorded = store.fail(
                        job["id"], json.dumps(result, ensure_ascii=False), int(job["attempts"]),
                        worker_id, int(job["max_attempts"]),
                    )
                    if recorded:
                        with lock:
                            summary["failed"] += 1
            except Exception as exc:  # keep the queue alive; record the failure
                recorded = store.fail(
                    job["id"], f"{type(exc).__name__}: {exc}", int(job["attempts"]),
                    worker_id, int(job["max_attempts"]),
                )
                if recorded:
                    with lock:
                        summary["failed"] += 1
            finally:
                stop_heartbeat.set()
                heartbeat_thread.join(timeout=1)

    run_id = uuid.uuid4().hex[:12]
    threads = [
        threading.Thread(target=worker, args=(f"{run_id}-worker-{index+1}",), daemon=False)
        for index in range(max(1, workers))
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    summary["status"] = store.status()
    return summary
def queue_add(
    study_dir: Path,
    platform: str,
    query: str,
    limit: int = 100,
    fixture: Path | None = None,
    cdp_url: str | None = None,
    url: str | None = None,
    ack_terms: bool = False,
    max_attempts: int = 3,
) -> dict[str, Any]:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive integer")
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
        raise ValueError("max_attempts must be a positive integer")
    store = QueueStore(study_dir.resolve() / "01-sources" / "queue.db")
    store.init()
    job_id = store.add(platform, query, limit, fixture, cdp_url, url, ack_terms, max_attempts)
    return {"status": "queued", "job_id": job_id, "db": str(store.db_path)}
def cli_queue_init(args: Any) -> int:
    store = QueueStore(Path(args.study_dir).resolve() / "01-sources" / "queue.db")
    store.init()
    print(json.dumps({"status": "initialized", "db": str(store.db_path)}, ensure_ascii=False, indent=2))
    return 0
def cli_queue_add(args: Any) -> int:
    try:
        result = queue_add(
            Path(args.study_dir),
            args.platform,
            args.query,
            limit=args.limit,
            fixture=Path(args.fixture) if args.fixture else None,
            cdp_url=args.cdp_url,
            url=args.url,
            ack_terms=args.ack_terms,
            max_attempts=args.max_attempts,
        )
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
def cli_queue_run(args: Any) -> int:
    try:
        summary = run_queue(
            Path(args.study_dir),
            workers=args.workers,
            min_interval=args.min_interval,
            lease_seconds=args.lease_seconds,
            account=str(getattr(args, "account", "") or ""),
            account_policy_path=(Path(args.account_policy)
                                 if getattr(args, "account_policy", "") else None),
        )
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["failed"] == 0 else 1
def cli_queue_status(args: Any) -> int:
    store = QueueStore(Path(args.study_dir).resolve() / "01-sources" / "queue.db")
    if not store.db_path.is_file():
        print(f"queue not found: {store.db_path}; run `askovo queue init` first", file=sys.stderr)
        return 2
    store.init()
    print(json.dumps(store.status(), ensure_ascii=False, indent=2))
    return 0
def cli_queue_retry(args: Any) -> int:
    store = QueueStore(Path(args.study_dir).resolve() / "01-sources" / "queue.db")
    if not store.db_path.is_file():
        print(f"queue not found: {store.db_path}", file=sys.stderr)
        return 2
    store.init()
    count = store.retry_failed()
    print(json.dumps({"status": "retried", "count": count}, ensure_ascii=False, indent=2))
    return 0
def cli_route(args: Any) -> int:
    try:
        route = route_request(args.need, args.domain, args.stage, args.intent)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        print(json.dumps(route, ensure_ascii=False, indent=2))
    else:
        print(route_markdown(route))
    return 2 if route.get("status") == "needs_domain" else 0
def cli_mode(args: Any) -> int:
    try:
        contract = research_entry_contract(
            args.need,
            mode=args.mode,
            stage=args.stage,
            stage_source="explicit" if args.stage else None,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        print(json.dumps(contract, ensure_ascii=False, indent=2))
    else:
        print(research_mode_markdown(contract))
    return 0
def cli_do(args: Any) -> int:
    try:
        route = route_request(args.need, args.domain, args.stage, args.intent)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if route.get("status") == "needs_domain":
        if getattr(args, "json", False):
            print(json.dumps(route, ensure_ascii=False, indent=2))
        else:
            print(route_markdown(route))
        return 2
    if getattr(args, "dry_run", False):
        if getattr(args, "json", False):
            print(json.dumps(route, ensure_ascii=False, indent=2))
        else:
            print(route_markdown(route))
        return 0
    study_dir = Path(args.study or f"./askovo-{route['domain']}-{route['stage']}").resolve()
    if route.get("safety_gate") == "review" and not getattr(args, "ack_risk", False):
        if study_dir.exists() and any(
            item.name not in {"route.json", "route.md"} for item in study_dir.iterdir()
        ):
            print(f"refusing to write safety route into non-empty directory: {study_dir}", file=sys.stderr)
            return 2
        _write_route(study_dir, route)
        print(
            f"安全/伦理门未通过：检测到 {', '.join(item['flag'] for item in route['risk_flags'])}\n"
            f"已写出路由到 {study_dir / 'route.md'}；完成审查后再加 --ack-risk 生成研究计划。",
            file=sys.stderr,
        )
        return 4
    try:
        result = create_study(
            study_dir,
            route,
            force=getattr(args, "force", False),
            acknowledge=getattr(args, "ack_risk", False),
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"已创建研究：{result['study_dir']}")
        print(f"- 产品：{route['domain_label']} / {route['stage_label']}")
        mode = route.get("research_mode") or {}
        if mode:
            print(f"- 研究模式：{mode.get('mode_label', '')}（从{mode.get('entry_label', '')}进入）")
        print(f"- 方法：{', '.join(item['name'] for item in route['recommended_methods'])}")
        if result["instruments"]:
            print(f"- 工具包：{', '.join(result['instruments'])}")
        print(f"- 产品推理链：{result['product_reasoning']}")
        print(f"- 下一步：先补全产品推理链与 study.json，再运行 askovo check {result['study_dir']} --stage design")
    return 0
def cli_methods(args: Any) -> int:
    try:
        pack = load_pack(args.domain)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    stage = args.stage or pack.get("default_stage", "discovery")
    if stage not in pack["stages"]:
        print(f"unknown stage {stage!r}", file=sys.stderr)
        return 2
    catalog = methods()
    rows = []
    for method_id in pack["stages"][stage].get("methods", []):
        method = catalog.get(method_id)
        if method:
            rows.append(_method_view(method))
    if getattr(args, "json", False):
        print(json.dumps({"domain": args.domain, "stage": stage, "methods": rows}, ensure_ascii=False, indent=2))
    else:
        print(f"{pack['label']} / {pack['stages'][stage]['label']}")
        for item in rows:
            print(f"- {item['name']}（{item['id']}）：{'；'.join(item['answers'])}")
    return 0
def cli_catalog(args: Any) -> int:
    catalog = method_catalog()
    rows = catalog["methods"]
    if getattr(args, "domain", None):
        rows = [item for item in rows if args.domain in item.get("applicable_domains", [])]
    if getattr(args, "stage", None):
        rows = [item for item in rows if args.stage in item.get("lifecycle", [])]
    if getattr(args, "json", False):
        print(json.dumps({"schema_version": catalog.get("schema_version"), "methods": rows}, ensure_ascii=False, indent=2))
    else:
        for item in rows:
            print(f"- {item['id']}: {item['name']}")
    return 0
def cli_explore(args: Any) -> int:
    study_dir = Path(args.study_dir).resolve()
    study_file = study_dir / "study.json"
    if not study_file.is_file():
        print(f"找不到 study.json: {study_file}", file=sys.stderr)
        return 2
    study = load_json(study_file)
    contract = opportunity_map_contract(study)
    target = study_dir / "04-findings" / "opportunity-map.json"
    markdown = study_dir / "04-findings" / "opportunity-map.md"
    if target.exists() and not getattr(args, "force", False):
        print(f"机会空间地图已存在：{target}；如需覆盖请加 --force", file=sys.stderr)
        return 2
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(contract, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    markdown.write_text(opportunity_map_markdown(contract), encoding="utf-8")
    if getattr(args, "json", False):
        print(json.dumps(contract, ensure_ascii=False, indent=2))
    else:
        print(f"已生成机会空间地图：{target}")
        print(f"- 模式：{contract['mode']}；入口：{contract['entry_node']}")
        print(f"- 五层：{', '.join(layer['label'] for layer in contract['layers'].values())}")
        print(f"- 阅读版：{markdown}")
    return 0
def cli_external_research(args: Any) -> int:
    """Run an authorized host adapter and store its output as unverified candidates.

    A-06: the subprocess boundary (env allowlist, signed command registry, bounded
    streams, per-run id, no path escape) lives in :mod:`external_bridge`. Askovo
    never fetches the returned URLs; they stay candidates with no evidence level.
    """
    try:
        record = external_bridge.run(
            Path(str(args.study_dir)),
            str(args.command or ""),
            authorize=bool(getattr(args, "authorize", False)),
            trusted_local=bool(getattr(args, "trusted_local", False)),
            question=str(getattr(args, "question", "") or ""),
            output=str(getattr(args, "output", "") or ""),
            timeout=getattr(args, "timeout", None),
            max_stdout_bytes=getattr(args, "max_stdout_bytes", None),
            max_stderr_bytes=getattr(args, "max_stderr_bytes", None),
        )
    except external_bridge.BridgeError as exc:
        print(json.dumps({
            "status": "refused",
            "reason_code": exc.reason_code,
            "reason": str(exc),
            "suggestion": exc.suggestion or None,
        }, ensure_ascii=False, indent=2))
        return 2
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    if getattr(args, "json", False):
        print(json.dumps(record, ensure_ascii=False, indent=2))
    else:
        for line in external_bridge.summary_lines(record):
            print(line)
    return 0
def cli_domains(args: Any) -> int:
    packs = domain_packs()
    rows = [
        {"domain": name, "label": pack["label"], "stages": list(pack.get("stages", {}))}
        for name, pack in packs.items()
    ]
    if getattr(args, "json", False):
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print(f"- {row['domain']}: {row['label']}（{len(row['stages'])} 个阶段）")
    return 0
def cli_instruments(args: Any) -> int:
    try:
        written = generate_instruments(Path(args.study_dir))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps({"status": "ok", "written": written}, ensure_ascii=False, indent=2))
    return 0
def cli_import(args: Any) -> int:
    path = Path(args.file)
    if not path.is_file():
        print(f"file not found: {path}", file=sys.stderr)
        return 2
    try:
        result = import_material(
            Path(args.study_dir),
            path,
            source_family=args.source_family,
            evidence_form=args.evidence_form,
            claim_type=args.claim_type,
            method_id=args.method_id,
            evidence_level=getattr(args, "evidence_level", "E1"),
            corpus_role=getattr(args, "corpus_role", "open_scene"),
            context_key=getattr(args, "context_key", ""),
            observation_unit=getattr(args, "observation_unit", ""),
            demand_facing=getattr(args, "demand_facing", None),
        )
    except ImportReviewError as exc:
        print(json.dumps({"status": "error", "reason": str(exc),
                          "reason_code": exc.reason_code,
                          "suggestion": exc.suggestion}, ensure_ascii=False, indent=2))
        return 1
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
def cli_codebook(args: Any) -> int:
    try:
        result = scaffold_codebook(Path(args.study_dir))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
