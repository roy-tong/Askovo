# Source fragment 3 of sure_engine.py; executed by the facade.
from __future__ import annotations

def corpus_reconciliation(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Keep observation units separate instead of summing them into one sample.

    This is a reporting contract, not a demand verdict: even one demand-facing
    unit still does not turn its record count into users, prevalence or demand
    strength. It exists so a mixed corpus cannot silently report a single total.
    """
    units: dict[str, dict[str, Any]] = {}
    for record in records:
        unit = observation_unit_of(record)
        row = units.setdefault(unit, {
            "records": 0,
            "demand_facing": True,
            "evidence_levels": {},
            "source_families": [],
        })
        row["records"] += 1
        row["demand_facing"] = row["demand_facing"] and observation_unit_demand_facing(record)
        level = str(record.get("evidence_level") or "unknown")
        row["evidence_levels"][level] = row["evidence_levels"].get(level, 0) + 1
        family = str(record.get("source_family") or "").strip()
        if family and family not in row["source_families"]:
            row["source_families"].append(family)
    for row in units.values():
        row["evidence_levels"] = dict(sorted(row["evidence_levels"].items()))
        row["source_families"] = sorted(row["source_families"])
    demand_units = sorted(unit for unit, row in units.items() if row["demand_facing"])
    non_demand = sorted(unit for unit, row in units.items() if not row["demand_facing"])
    merge_allowed = len(units) <= 1
    if not units:
        decision, reason = "no_records", "没有可对账的记录"
    elif merge_allowed:
        decision = "single_unit"
        reason = "只有一个观察单元；记录数仍不等于用户数、总体比例或需求强度"
    else:
        decision = "keep_separate"
        reason = "检测到多个观察单元；记录数不能相加成一个样本总数，需求证据按单元分别阅读"
    return {
        "observation_units": dict(sorted(units.items())),
        "unit_count": len(units),
        "merge_allowed": merge_allowed,
        "decision": decision,
        "reason": reason,
        "demand_facing_units": demand_units,
        "non_demand_units": non_demand,
        "demand_evidence_by_unit": {unit: units[unit]["records"] for unit in demand_units},
        "excluded_non_demand_records": sum(units[unit]["records"] for unit in non_demand),
        "rule": "不同观察单元不能合并成一个样本总数；leads、评测会话与用户讨论分别记账，"
                "不互相替代需求证据。",
    }
def _normalize_record(raw: dict[str, Any], index: int, defaults: dict[str, str],
                      level_cap: str | None = None) -> dict[str, Any]:
    text = _raw_text(raw)
    created_at = _raw_created_at(raw)
    record_id = _first_nonempty(raw, ("record_id", "id", "记录编号", "记录ID", "编号")) \
        or f"{defaults['source_family']}-{index:04d}"
    form = _first_nonempty(raw, ("evidence_form", "证据形式")) or defaults["evidence_form"]
    form = str(form).strip() or "self_report"
    cap = level_cap
    if level_cap:
        row_cap = IMPORT_LEVEL_CAPS.get(form, "E2")
        if IMPORT_LEVEL_ORDER[row_cap] < IMPORT_LEVEL_ORDER[level_cap]:
            cap = row_cap
    level_declared = _first_nonempty(raw, ("evidence_level", "证据等级")).strip().upper()
    if level_declared and level_declared not in IMPORT_LEVEL_ORDER:
        raise ImportReviewError(
            f"record {record_id}: unknown evidence_level {level_declared!r}",
            "INVALID_INPUT", "E0, E1, E2, E3, E4-, E4+, E5")
    level = level_declared or defaults.get("evidence_level") or "unclassified"
    requested_level = level
    capped_from = ""
    if cap and level in IMPORT_LEVEL_ORDER and IMPORT_LEVEL_ORDER[level] > IMPORT_LEVEL_ORDER[cap]:
        capped_from = level
        level = cap
    level_basis = f"import derivation: form={form}, cap={cap}"
    if capped_from:
        level_basis += f"; declared {capped_from} capped to {cap}"
    if form in TRANSACTION_FORMS and IMPORT_LEVEL_ORDER.get(level, 0) >= IMPORT_LEVEL_ORDER["E4-"]:
        missing = _missing_transaction_fields(raw)
        if missing:
            level_basis += ("; transaction structure incomplete: missing "
                            f"{', '.join(missing)}; {level} held at E2")
            level = "E2"
    source_family = _first_nonempty(raw, ("source_family", "source", "来源")) or defaults["source_family"]
    unit = (_first_nonempty(raw, ("observation_unit", "观察单元"))
            or str(defaults.get("observation_unit") or source_family)).strip()
    demand = _boolish(raw.get("demand_facing"))
    if demand is None:
        demand = _boolish(defaults.get("demand_facing"))
    if demand is None:
        demand = unit.lower() not in NON_DEMAND_OBSERVATION_UNITS
    record = {
        "record_id": record_id,
        "context_key": str(raw.get("context_key") or defaults.get("context_key") or ""),
        "user_role": str(raw.get("user_role") or raw.get("角色") or "unknown"),
        "scene_trigger": str(raw.get("scene_trigger") or raw.get("scene") or "unknown"),
        "task_outcome": str(raw.get("task_outcome") or raw.get("task") or "unknown"),
        "current_substitute": str(raw.get("current_substitute") or "unknown"),
        "friction_cost": str(raw.get("friction_cost") or raw.get("friction") or "unknown"),
        "consequence": str(raw.get("consequence") or "unknown"),
        "evidence_level": level,
        "level_declared": requested_level,
        "requested_evidence_level": requested_level,
        "level_derivation_version": "askovo-import-derivation/2",
        "level_basis": level_basis,
        "evidence_basis": str(raw.get("evidence_basis") or "imported; grade before use"),
        "corpus_role": str(raw.get("corpus_role") or defaults.get("corpus_role") or "open_scene"),
        "observation_unit": unit,
        "demand_facing": demand,
        "source_family": source_family,
        "source_ref": str(raw.get("source_ref") or defaults["source_ref"]),
        "source_url": _raw_source_url(raw),
        "author_hash": str(raw.get("author_hash") or _hash_author(_raw_author(raw))),
        "created_at": created_at,
        # created_at 只表示内容发生时间；collected_at 单独保留采集时间，不能互相补齐。
        "collected_at": _first_nonempty(raw, ("collected_at", "采集时间", "收集时间")) or created_at,
        "normalized_text_hash": str(raw.get("normalized_text_hash") or ""),
        "text": text,
        "claim_type": str(raw.get("claim_type") or defaults["claim_type"]),
        "evidence_form": str(raw.get("evidence_form") or defaults["evidence_form"]),
        "method_id": str(raw.get("method_id") or defaults["method_id"]),
        "product_domain": str(raw.get("product_domain") or defaults["product_domain"]),
        "validation_context": str(raw.get("validation_context") or "unknown"),
        "artifact_version": str(raw.get("artifact_version") or "unknown"),
        "imported_at": now(),
    }
    if not record["normalized_text_hash"]:
        record["normalized_text_hash"] = _import_text_hash(record)
    return record
def _import_text_hash(record: dict[str, Any]) -> str:
    text = str(record.get("text") or record.get("record_id") or "")
    normalized = " ".join(text.split())
    return "sha256:" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()
class ImportReviewError(ValueError):
    """An import review rule was violated; carries a C-01 reason code."""

    def __init__(self, message: str, reason_code: str = "INPUT_REQUIRED",
                 suggestion: str = "") -> None:
        super().__init__(message)
        self.reason_code = reason_code
        self.suggestion = suggestion
EVIDENCE_ORDER = {"E0": 0, "E1": 1, "E2": 2, "E3": 3, "E4-": 4, "E4+": 5, "E5": 6}
IMPORT_LEVEL_ORDER = EVIDENCE_ORDER
IMPORT_LEVEL_CAPS = {
    "self_report": "E2",
    "behavior_log": "E2",
    "transaction": "E5",
    "purchase": "E5",
}
TRANSACTION_FORMS = ("transaction", "purchase")
TRANSACTION_STRUCTURE_FIELDS = {
    "counterparty": ("counterparty", "vendor", "交易对象", "对方"),
    "occurred_at": ("occurred_at", "event", "date", "交易日期", "事件时间"),
    "amount": ("amount", "total", "金额"),
    "source_ref": ("source_ref", "来源"),
    "evidence_ref": ("evidence_ref", "voucher", "凭证定位"),
}
def _missing_transaction_fields(raw: dict[str, Any]) -> list[str]:
    """Judge structure from the row's own fields; defaults never fill the gap."""
    missing: list[str] = []
    for name, aliases in TRANSACTION_STRUCTURE_FIELDS.items():
        if not any(str(raw.get(alias) if raw.get(alias) is not None else "").strip(" \t")
                   for alias in aliases):
            missing.append(name)
    return missing
def _ensure_imported_source_plan(study_dir: Path, family: str, record_count: int) -> None:
    """Declare an imported source family before its records become evidence.

    The audit refuses evidence from a source family the plan never named; the
    import command is the human act that declares it (idempotent).
    """
    path = study_dir / "01-sources" / "source-plan.csv"
    rows: list[dict[str, str]] = []
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = [dict(row) for row in csv.DictReader(handle)
                    if str(row.get("source_family") or "").strip()]
    if any(str(row.get("source_family")) == family for row in rows):
        return
    fields = ("corpus_role", "source_family", "route_or_query", "target_records",
              "cap_share", "access_status", "known_bias")
    rows.append({
        "corpus_role": "open_scene",
        "source_family": family,
        "route_or_query": "local import reviewed by the operator",
        "target_records": str(record_count),
        "cap_share": "0.50",
        "access_status": "operator-provided local file",
        "known_bias": "operator-selected material; selection bias is explicit, not corrected",
    })
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fields})
def _parse_shared_document(path: Path) -> dict[str, Any]:
    import shared_capabilities
    module = shared_capabilities.content_module("documents")
    if module is None:
        raise ImportReviewError(
            "binary document import requires ovo-lab with MarkItDown or Docling",
            "INPUT_REQUIRED", "install ovo-lab and a document backend, or import text/CSV/JSONL")
    return module.parse(Path(path))
def import_material(
    study_dir: Path,
    file_path: Path,
    source_family: str = "imported",
    evidence_form: str = "self_report",
    claim_type: str = "need",
    method_id: str = "imported",
    evidence_level: str = "E1",
    corpus_role: str = "open_scene",
    context_key: str = "",
    observation_unit: str = "",
    demand_facing: bool | None = None,
) -> dict[str, Any]:
    study_dir = study_dir.resolve()
    study = load_json(study_dir / "study.json")
    # A page-capture/OCR candidate has exactly one admission route. Generic
    # import must not relabel it as paste or bypass the named-review join.
    candidate_path = file_path.resolve()
    capture_root = (study_dir / "01-sources" / "captures").resolve()
    is_capture_file = False
    try:
        candidate_path.relative_to(capture_root)
        is_capture_file = True
    except ValueError:
        pass
    if not is_capture_file and file_path.suffix.lower() == ".json":
        try:
            candidate_document = json.loads(file_path.read_text(encoding="utf-8"))
            is_capture_file = isinstance(candidate_document, dict) and (
                candidate_document.get("schema") == "askovo.page-capture/1")
        except (OSError, json.JSONDecodeError):
            is_capture_file = False
    if str(source_family).strip() == "capture" or is_capture_file:
        raise ImportReviewError(
            "page-capture/OCR candidates require `askovo capture accept --by NAME "
            "--evidence-level ...`; generic import cannot admit them",
            "POLICY_DENIED")
    level = str(evidence_level or "E1").strip().upper()
    if level not in IMPORT_LEVEL_ORDER:
        raise ImportReviewError(
            f"unknown evidence_level {level!r}", "INPUT_REQUIRED",
            "E0, E1, E2, E3, E4-, E4+, E5")
    cap = IMPORT_LEVEL_CAPS.get(str(evidence_form or "self_report"), "E2")
    if IMPORT_LEVEL_ORDER[level] > IMPORT_LEVEL_ORDER[cap]:
        raise ImportReviewError(
            f"an imported {evidence_form} cannot support evidence_level {level} "
            f"(cap {cap})", "POLICY_DENIED",
            "acceptance (E3) needs concept tests; payment (E4+/E5) needs transaction "
            "records, not a pasted self-report")
    raw_dir = study_dir / "02-data" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    raw_copy = raw_dir / f"{stamp}-{file_path.name}"
    shutil.copy2(file_path, raw_copy)
    unit = str(observation_unit or source_family or "imported").strip()
    resolved_demand = demand_facing
    if resolved_demand is None:
        resolved_demand = unit.lower() not in NON_DEMAND_OBSERVATION_UNITS
    defaults = {
        "source_family": source_family,
        "source_ref": str(raw_copy),
        "claim_type": claim_type,
        "evidence_form": evidence_form,
        "method_id": method_id,
        "product_domain": str(study.get("product_domain") or "unknown"),
        "evidence_level": level,
        "corpus_role": corpus_role,
        "context_key": context_key,
        "observation_unit": unit,
        "demand_facing": resolved_demand,
    }
    records: list[dict[str, Any]] = []
    suffix = file_path.suffix.lower()
    if suffix == ".jsonl":
        for index, line in enumerate(file_path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            raw = json.loads(line)
            if not isinstance(raw, dict):
                raise ValueError(f"JSONL line {index} is not an object")
            records.append(_normalize_record(raw, index, defaults, level_cap=cap))
    elif suffix == ".csv":
        with file_path.open(encoding="utf-8-sig", newline="") as handle:
            for index, row in enumerate(csv.DictReader(handle), start=1):
                records.append(_normalize_record(dict(row), index, defaults, level_cap=cap))
    elif suffix in (".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx"):
        document = _parse_shared_document(file_path)
        text = str(document.get("text") or "")
        if not text.strip():
            raise ImportReviewError("document parser returned no text", "INPUT_REQUIRED")
        records.append(_normalize_record({"text": text, "record_id": file_path.stem}, 1,
                                            defaults, level_cap=cap))
    else:
        text = file_path.read_text(encoding="utf-8", errors="ignore")
        records.append(_normalize_record({"text": text, "record_id": file_path.stem}, 1,
                                            defaults, level_cap=cap))

    evidence_path = study_dir / "02-data" / "evidence.jsonl"
    existing_by_id: dict[str, dict[str, Any]] = {}
    existing_by_text: dict[str, dict[str, Any]] = {}
    if evidence_path.is_file():
        for line in evidence_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError:
                continue
            record_id = str(existing.get("record_id") or "")
            if record_id:
                existing_by_id[record_id] = existing
                existing_by_text.setdefault(_import_text_hash(existing), existing)
    accepted: list[dict[str, Any]] = []
    duplicates: list[dict[str, str]] = []
    for record in records:
        record_id = str(record["record_id"])
        text_hash = _import_text_hash(record)
        previous_id = existing_by_id.get(record_id)
        if previous_id is not None and _import_text_hash(previous_id) != text_hash:
            raise ImportReviewError(
                f"证据编号 {record_id} 已存在，但正文不同；拒绝整批导入，未新增或覆盖证据",
                "CONFLICT", "核对原始记录后使用新编号，或先撤销错误记录")
        previous_text = existing_by_text.get(text_hash)
        if previous_text is not None and str(previous_text.get("record_id")) != record_id:
            duplicates.append({"record_id": record_id,
                               "duplicate_of": str(previous_text.get("record_id") or ""),
                               "reason": "same_text"})
            continue
        if previous_id is not None:
            duplicates.append({"record_id": record_id, "duplicate_of": record_id,
                               "reason": "same_record_id"})
            continue
        accepted.append(record)
        existing_by_id[record_id] = record
        existing_by_text[text_hash] = record
    with evidence_path.open("a", encoding="utf-8") as handle:
        for record in accepted:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    added = len(accepted)
    for family in {str(record.get("source_family") or source_family) for record in records}:
        _ensure_imported_source_plan(study_dir, family, added or len(records))
    row_levels = [str(record.get("evidence_level") or "") for record in records]
    row_level_max = max(row_levels, key=lambda value: IMPORT_LEVEL_ORDER.get(value, -1),
                        default="unclassified")
    row_level_set = sorted({value for value in row_levels if value},
                           key=lambda value: IMPORT_LEVEL_ORDER.get(value, -1))
    structure_downgrades = sum(
        1 for record in records
        if "transaction structure incomplete" in str(record.get("level_basis") or ""))
    return {
        "status": "imported",
        "file": str(file_path),
        "raw_copy": str(raw_copy),
        "parsed": len(records),
        "added": added,
        "skipped_duplicates": len(records) - added,
        "duplicates": duplicates,
        "evidence_file": str(evidence_path),
        "review": {
            "evidence_level": row_level_max,
            "levels_present": row_level_set,
            "includes_counterevidence": "E4-" in row_level_set,
            "includes_commercial": bool({"E4+", "E5"} & set(row_level_set)),
            "requested_level": level,
            "evidence_form": evidence_form,
            "corpus_role": corpus_role,
            "observation_unit": unit,
            "demand_facing": resolved_demand,
            "observation_unit_rule": "观察单元默认取 --source-family；leads/评测会话等"
                                     "默认不是需求证据，可用 --demand-facing 显式覆盖",
            "level_cap": cap,
            "row_level_rule": "a row's evidence_level is capped by its evidence form and "
                              "the command's form; an unknown level rejects the file",
            "structure_rule": "transaction/purchase rows reach E4-/E4+/E5 only when the row "
                              "itself carries counterparty, date/event, amount, source and "
                              "voucher location; otherwise the row is held at E2",
            "structure_downgrades": structure_downgrades,
            "note": "operator-reviewed import; the level is capped by the evidence form "
                    "and by the row's own transaction structure",
        },
        "source_plan": str(study_dir / "01-sources" / "source-plan.csv"),
    }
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
EVIDENCE_LEVELS = frozenset(EVIDENCE_ORDER)
COMMERCIAL_EVIDENCE_LEVELS = frozenset({"E4+", "E5"})
def is_qualified_evidence(record: dict[str, Any]) -> bool:
    """The single evidence-validity rule shared by audit (`check`) and delivery.

    A record counts as decision evidence only when it is registered in
    02-data/evidence.jsonl with a valid evidence_level. Collection rows that
    live only in normalized.jsonl are inventory, not basis: collecting is not
    having evidence (review 2026-11-04, A-1).
    """
    record_id = str(record.get("record_id") or "")
    return bool(record_id) and str(record.get("evidence_level") or "") in EVIDENCE_LEVELS
def _read_jsonl_rows(path: Path) -> list[dict[str, Any]]:
    context = study_context.current_study_context()
    if context is not None and context.owns(path):
        if not path.is_file():
            return []
        return context.read_jsonl(path)
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            rows.append(record)
    return rows
def evidence_store_integrity(study_dir: Path) -> dict[str, Any]:
    """Check that evidence.jsonl can be read without losing records.

    A malformed line is not "one bad row": it means the store may be missing a
    record the conclusion depends on. The answer path must refuse a trusted
    conclusion instead of silently skipping it (review 2026-11-18, A-09).
    """
    path = Path(study_dir) / "02-data" / "evidence.jsonl"
    problems: list[dict[str, Any]] = []
    if not path.is_file():
        return {"valid": True, "problems": problems, "path": str(path)}
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            problems.append({"line": lineno, "code": "invalid_json",
                             "detail": str(exc)[:200]})
            continue
        if not isinstance(item, dict):
            problems.append({"line": lineno, "code": "not_an_object",
                             "detail": type(item).__name__})
    return {"valid": not problems, "problems": problems, "path": str(path)}
def load_evidence_store(study_dir: Path) -> dict[str, Any]:
    """One evidence-store definition for audit and delivery (A-1 convergence).

    qualified records come from evidence.jsonl and must pass
    is_qualified_evidence; collected records come from normalized.jsonl and
    are everything not already qualified. Delivery may draw decision basis
    from qualified records only; collected rows must never be rendered as
    basis, so the two commands can no longer disagree on validity.
    """
    study_dir = Path(study_dir)
    qualified: list[dict[str, Any]] = []
    qualified_ids: set[str] = set()
    for record in _read_jsonl_rows(study_dir / "02-data" / "evidence.jsonl"):
        if record.get("retracted"):
            continue
        record_id = str(record.get("record_id") or "")
        if is_qualified_evidence(record) and record_id not in qualified_ids:
            qualified_ids.add(record_id)
            qualified.append(record)
    collected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record in _read_jsonl_rows(study_dir / "02-data" / "normalized.jsonl"):
        key = str(record.get("record_id") or record.get("normalized_text_hash") or "")
        if not key or key in seen or str(record.get("record_id") or "") in qualified_ids:
            continue
        seen.add(key)
        collected.append(record)
    return {
        "count": len(qualified),
        "records": qualified,
        "collected_count": len(collected),
        "collected_records": collected,
    }
def _evidence_summary(study_dir: Path) -> dict[str, Any]:
    # A-1: audit 与 deliver 共用 load_evidence_store 这一条读取路径（唯一有效性规则）
    store = load_evidence_store(study_dir)
    records = store["records"]
    by_form: dict[str, int] = {}
    by_claim: dict[str, int] = {}
    for record in records:
        form = _evidence_form(record)
        claim = _evidence_claim(record)
        by_form[form] = by_form.get(form, 0) + 1
        by_claim[claim] = by_claim.get(claim, 0) + 1
    return {
        "count": len(records),
        "by_form": by_form,
        "by_claim": by_claim,
        "records": records,
        # A-1: 采集库存单独披露（采集 ≠ 证据，不计入依据）
        "collected_count": store.get("collected_count", 0),
        "collected_records": store.get("collected_records", []),
        # A-01 正交资格投影：三属性 + needs_requalification 标记（不改写原值）
        "qualification": evidence_qualification(records),
    }
def _delivery_records(reasoning: dict[str, Any] | None, evidence: dict[str, Any]) -> list[dict[str, Any]]:
    """Keep all chain-cited positive/negative records, then add context up to 20."""
    records = evidence.get("records", [])
    by_id = {str(record.get("record_id")): record for record in records}
    ordered_ids: list[str] = []
    chains = reasoning.get("chains", []) if isinstance(reasoning, dict) else []
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        nodes = chain.get("nodes", {})
        for node_name in REASONING_NODES:
            node = nodes.get(node_name, {}) if isinstance(nodes, dict) else {}
            if isinstance(node, dict):
                ordered_ids.extend(str(value) for value in node.get("evidence_ids", []))
        ordered_ids.extend(str(value) for value in chain.get("counter_evidence_ids", []))
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record_id in ordered_ids:
        if record_id in by_id and record_id not in seen:
            selected.append(by_id[record_id])
            seen.add(record_id)
    for record in records:
        record_id = str(record.get("record_id"))
        if len(selected) >= 20:
            break
        if record_id not in seen:
            selected.append(record)
            seen.add(record_id)
    return selected
def chain_cited_evidence_ids(reasoning: dict[str, Any] | None) -> list[str]:
    """Every evidence id the chains cite, in citation order (nodes + counter)."""
    ordered_ids: list[str] = []
    chains = reasoning.get("chains", []) if isinstance(reasoning, dict) else []
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        nodes = chain.get("nodes", {})
        for node_name in REASONING_NODES:
            node = nodes.get(node_name, {}) if isinstance(nodes, dict) else {}
            if isinstance(node, dict):
                ordered_ids.extend(str(value) for value in node.get("evidence_ids", []) if str(value))
        ordered_ids.extend(
            str(value) for value in chain.get("counter_evidence_ids", []) if str(value)
        )
    return ordered_ids
def _unresolved_chain_references(
    reasoning: dict[str, Any] | None, evidence: dict[str, Any]
) -> list[str]:
    """Chain-cited ids that resolve to no qualified evidence record.

    The audit reports exactly these as `references unknown evidence`; the
    delivery must surface the same set instead of rendering those records as
    basis, so the two commands cannot disagree on evidence validity (A-1).
    """
    qualified_ids = {str(record.get("record_id")) for record in evidence.get("records", [])}
    return [value for value in dict.fromkeys(chain_cited_evidence_ids(reasoning)) if value not in qualified_ids]
DELIVERY_PLACEHOLDERS = frozenset(
    {"待填写", "待确认", "未记录", "未关联", "未设置", "tbd", "todo", "none", "null", "n/a"}
)
def _delivery_missing(value: Any) -> bool:
    """True when a delivery value gives the reader nothing to work with."""
    if value is None:
        return True
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return True
        if text.lower() in DELIVERY_PLACEHOLDERS:
            return True
        return text.startswith(("待填写", "待确认"))
    if isinstance(value, dict):
        return not value or all(_delivery_missing(item) for item in value.values())
    if isinstance(value, (list, tuple, set)):
        return not value or all(_delivery_missing(item) for item in value)
    return False
def _delivery_value(value: Any) -> str:
    """Render a value as business text; `[]`, `{}` and `None` never reach the page."""
    if isinstance(value, dict):
        parts = [
            f"{key}：{_delivery_value(item)}" for key, item in value.items() if not _delivery_missing(item)
        ]
        return "；".join(part for part in parts if part)
    if isinstance(value, (list, tuple, set)):
        parts = [_delivery_value(item) for item in value if not _delivery_missing(item)]
        return "；".join(part for part in parts if part)
    if isinstance(value, str):
        return value.strip()
    return str(value)
def _gap_note(impact: str, action: str, compact: bool = False) -> str:
    """State what is missing, why it matters, and how to add it."""
    if compact:
        return f"未提供｜补充方式：{action}"
    return f"未提供｜影响：{impact}｜补充方式：{action}"
def _gap_or_value(value: Any, impact: str, action: str, compact: bool = False) -> str:
    if _delivery_missing(value):
        return _gap_note(impact, action, compact=compact)
    return _delivery_value(value)
def _missing_fields(rows: list[tuple[str, Any]]) -> list[str]:
    return [label for label, value in rows if _delivery_missing(value)]
def _delivery_gap_block(
    chain_id: Any, labels: list[str], guide: dict[str, tuple[str, str]]
) -> list[str]:
    """Per-chain list of what this document could not fill in."""
    if not labels:
        return []
    lines = ["**材料缺口（本篇未提供的内容）**", ""]
    for label in labels:
        impact, action = guide[label]
        lines.append(f"- {chain_id} · {label}：{_gap_note(impact, action)}")
    lines.extend(["", "> 缺口不是结论：补齐前，相应判断保持待验证。", ""])
    return lines
BRD_FIELD_GUIDE: dict[str, tuple[str, str]] = {
    "产品→商业结论": ("无法判断这条链是否值得投入", "在商业环节补一句话结论"),
    "产品→商业的推导": ("无法复核这条结论为什么成立", "补写从产品到商业的推导理由"),
    "决策人": ("无法确定谁对投入负责", "补写对这次投入负责的人"),
    "资源承诺": ("无法核对投入的人力和预算", "补写已承诺的人力和预算"),
    "复审触发": ("无法知道什么条件下需要重新评审", "补写触发重新评审的条件"),
    "商业证据": (
        "商业判断没有可核对的成交或付费依据",
        "用 askovo chain-node <study> bind-evidence --node business 绑定证据",
    ),
    "需求判断": ("商业结论无法回溯到需求依据", "关联支撑这条商业判断的需求判断"),
    "下一项商业/产品验证": ("无法安排下一轮降低不确定性的验证", "补写下一项要做的商业或产品验证"),
}
MRD_FIELD_GUIDE: dict[str, tuple[str, str]] = {
    "市场定义": ("无法判断这里说的市场指哪一群人、哪笔支出", "用一句话界定市场边界"),
    "地理范围": ("无法判断结论适用于哪些地区", "列出覆盖的国家或地区"),
    "时间窗": ("无法判断数据对应哪段时间", "写明数据覆盖的起止时间"),
    "纳入市场": ("无法知道这次分析包含哪些市场", "列出纳入分析的市场"),
    "排除市场": ("无法知道这次分析有意排除了什么", "列出排除的市场及原因"),
    "目标细分": ("无法判断先服务哪一群人", "写清最先切入的细分人群"),
    "细分定义": ("无法核对细分人群的边界和规模口径", "给出每个细分的定义与划分依据"),
    "付费者": ("无法判断谁掏钱、谁使用", "写清付费方与使用方是否同一人"),
    "竞争定位": ("无法判断客户为什么选你而不是替代方案", "写清相对替代方案的定位"),
    "竞争与替代": ("无法核对客户现在用什么解决问题", "列出客户当前的替代做法"),
    "渠道": ("无法判断客户从哪里触达和购买", "列出计划使用的触达与成交渠道"),
    "价格假设": ("无法判断这一定价的依据", "写清价格假设及其依据"),
    "价格口径": ("无法复核对账用的价格记录", "按币种、单位、周期列出价格"),
    "市场估计口径": ("无法复核任何市场规模数字", "补总体、时间窗、单位、公式、来源与推断范围"),
}
PRD_FIELD_GUIDE: dict[str, tuple[str, str]] = {
    "特性主张": ("无法判断这次到底要做什么", "补写一句话特性主张"),
    "能力承诺": ("无法判断这项特性承诺到什么程度", "补写能力承诺的边界"),
    "逐条能力说明": ("无法判断每条能力解决哪个需求", "补写每条能力做什么、对应哪个需求"),
    "产品形态": ("无法判断交付物长什么样", "写清产品以什么形态交付"),
    "范围": ("无法判断这次做到哪里为止", "写清本次交付范围"),
    "非目标": ("无法判断明确不做什么", "列出本次明确不做的内容"),
}
def _brd_decision_lines(data: dict[str, Any]) -> list[str]:
    lines = ["## 2. BRD 商业决策", ""]
    chains = data.get("chains", [])
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        nodes = chain.get("nodes", {})
        business = nodes.get("business", {}) if isinstance(nodes, dict) else {}
        if not isinstance(business, dict) or not business:
            lines.append("商业节点尚未建立；先完成市场研究、需求分析和商业验证。")
            continue
        chain_id = chain.get("id", "PR?")
        gate = business.get("gate", {}) if isinstance(business.get("gate"), dict) else {}
        evidence_ids = [f"`{item}`" for item in business.get("evidence_ids", []) if str(item).strip()]
        demand_id = chain.get("demand_judgment_id")
        field_rows = [
            ("产品→商业结论", business.get("statement")),
            ("产品→商业的推导", business.get("rationale")),
            ("决策人", gate.get("owner")),
            ("资源承诺", gate.get("resource_commitment")),
            ("复审触发", gate.get("revisit_trigger")),
            ("商业证据", evidence_ids),
            ("需求判断", f"`{demand_id}`" if not _delivery_missing(demand_id) else demand_id),
            ("下一项商业/产品验证", chain.get("next_test")),
        ]
        statement_impact, statement_action = BRD_FIELD_GUIDE["产品→商业结论"]
        statement = _gap_or_value(
            business.get("statement"), statement_impact, statement_action, compact=True
        )
        lines.extend([f"### {chain_id} · {statement}", ""])
        lines.extend(_delivery_gap_block(chain_id, _missing_fields(field_rows), BRD_FIELD_GUIDE))
        lines.append(f"- 商业门：`{gate.get('stage', 'G0')}` / `{gate.get('decision', 'hypothesis')}`")
        for label, value in field_rows[1:]:
            impact, action = BRD_FIELD_GUIDE[label]
            lines.append(f"- {label}：{_gap_or_value(value, impact, action)}")
        records = [item for item in data.get("decision_records") or []
                   if isinstance(item, dict) and item.get("chain_id") == chain_id]
        if records:
            record = max(records, key=lambda item: int(item.get("version") or 0))
            lines.extend([
                "- 已登记决策（不代表执行或结果已验收）：",
                f"  - 记录：`{record.get('record_id') or '未登记'}`；决策人：{record.get('decision_maker') or '未登记'}",
                f"  - 决定：{record.get('decision') or '未登记'}",
                f"  - 下一动作：{record.get('next_action') or '未登记'}",
            ])
        lines.append("")
    lines.extend(
        [
            "BRD 的 Go/Kill/Hold/Recycle 或试点选择必须同时考虑用户价值、交付约束、市场证据、成本、资源和反证。",
            "市场规模必须有独立抽样框与估计方法；竞品报价、讨论热度、付费意愿和合成样例都不能单独证明商业成立。",
            "",
        ]
    )
    return lines
def _mrd_lines(data: dict[str, Any]) -> list[str]:
    lines = ["## 2. MRD 市场研究与分析", ""]
    chains = data.get("chains", [])
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        nodes = chain.get("nodes", {})
        business = nodes.get("business", {}) if isinstance(nodes, dict) else {}
        if not isinstance(business, dict) or not business:
            lines.append("商业节点尚未建立；先完成市场研究、市场分析和 MRD 候选基线。")
            continue
        chain_id = chain.get("id", "PR?")
        field_rows = [
            ("市场定义", business.get("market_definition")),
            ("地理范围", business.get("geographies", [])),
            ("时间窗", business.get("time_window")),
            ("纳入市场", business.get("included_markets", [])),
            ("排除市场", business.get("excluded_markets", [])),
            ("目标细分", business.get("target_segment")),
            ("细分定义", business.get("segments", [])),
            ("付费者", business.get("payer")),
            ("竞争定位", business.get("positioning")),
            ("竞争与替代", business.get("competitive_alternatives", [])),
            ("渠道", business.get("channels", [])),
            ("价格假设", business.get("pricing_hypothesis")),
            ("价格口径", business.get("pricing", [])),
            ("市场估计口径", business.get("market_estimates", [])),
        ]
        lines.extend([f"### {chain_id} 的市场边界与选择", ""])
        lines.extend(_delivery_gap_block(chain_id, _missing_fields(field_rows), MRD_FIELD_GUIDE))
        for label, value in field_rows:
            impact, action = MRD_FIELD_GUIDE[label]
            lines.append(f"- {label}：{_gap_or_value(value, impact, action)}")
        lines.append("")
    lines.extend(
        [
            "MRD 是商业节点中市场部分的候选基线与选择视图；它不证明用户需求、产品成功或精确市场规模。",
            "所有数字必须带总体、抽样框、时间窗、单位、公式、来源和推断范围；未知保留为未知，不用 0 或假精确值补齐。",
            "",
        ]
    )
    return lines
def _prd_lines(data: dict[str, Any]) -> list[str]:
    """Project need→feature→product nodes as a requirements view with a
    copy-paste acceptance checklist; a read-only projection of the chain,
    never test-case or release authorship."""
    lines = ["## 2. PRD 需求与验收（开发视图）", ""]
    chains = data.get("chains", [])
    rendered = False
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        nodes = chain.get("nodes", {})
        nodes = nodes if isinstance(nodes, dict) else {}
        feature = nodes.get("feature") if isinstance(nodes.get("feature"), dict) else {}
        product = nodes.get("product") if isinstance(nodes.get("product"), dict) else {}
        if not feature and not product:
            continue
        rendered = True
        chain_id = chain.get("id", "PR?")
        lines.extend([f"### {chain_id} 需求基线", ""])
        field_rows: list[tuple[str, Any]] = []
        capability_lines: list[str] = []
        capability_gaps = False
        capabilities = feature.get("capabilities") if feature else None
        for cap in capabilities if isinstance(capabilities, list) else []:
            if not isinstance(cap, dict):
                continue
            what = cap.get("what")
            if _delivery_missing(what):
                capability_gaps = True
            cap_impact, cap_action = PRD_FIELD_GUIDE["逐条能力说明"]
            entry = f"- 逐条能力 {cap.get('name') or '未命名'}：{_gap_or_value(what, cap_impact, cap_action, compact=True)}"
            if cap.get("solves"):
                entry += f"（对应：{cap.get('solves')}）"
            capability_lines.append(entry)
        if feature:
            field_rows.extend(
                [("特性主张", feature.get("statement")), ("能力承诺", feature.get("capability"))]
            )
        if product:
            field_rows.extend(
                [
                    ("产品形态", product.get("form")),
                    ("范围", product.get("scope")),
                    ("非目标", product.get("non_goals", [])),
                ]
            )
        gap_labels = _missing_fields(field_rows)
        if capability_gaps:
            gap_labels.insert(2 if feature else 0, "逐条能力说明")
        lines.extend(_delivery_gap_block(chain_id, gap_labels, PRD_FIELD_GUIDE))
        values = dict(field_rows)

        def _prd_field(label: str) -> str:
            impact, action = PRD_FIELD_GUIDE[label]
            shown = "非目标（不做什么）" if label == "非目标" else label
            return f"- {shown}：{_gap_or_value(values[label], impact, action)}"

        if feature:
            lines.extend([_prd_field("特性主张"), _prd_field("能力承诺")])
            lines.append(f"- 当前阶段：{PLAN_NODE_STATUS_LABELS.get(str(feature.get('status') or ''), '未记录')}")
            lines.extend(capability_lines)
            lines.append("")
        if product:
            lines.extend([_prd_field(label) for label in ("产品形态", "范围", "非目标")])
            lines.append(f"- 当前阶段：{PLAN_NODE_STATUS_LABELS.get(str(product.get('status') or ''), '未记录')}")
            lines.append("")
        lines.extend(
            [
                f"**{chain_id} 验收清单（可直接粘贴到 issue / 任务列表）**",
                "",
                "来源：产品判断链（只读视图；改验收先改主判断）",
                "",
            ]
        )
        items: list[tuple[str, str]] = []
        feature_conditions = feature.get("acceptance_conditions")
        if isinstance(feature_conditions, list):
            items.extend((str(item), "特性接受条件") for item in feature_conditions)
        product_criteria = product.get("acceptance_criteria")
        if isinstance(product_criteria, list):
            items.extend((str(item), "产品验收标准") for item in product_criteria)
        if items:
            for item, source in items:
                lines.append(f"- [ ] {item}（{source}）")
        else:
            lines.append(
                "- 验收清单为空：主链尚未写 acceptance_conditions / acceptance_criteria；"
                "这是尚未定义，不是没有验收。"
            )
        lines.append("")
    if not rendered:
        lines.append("特性/产品节点尚未建立；先完成需求到特性、特性到产品的推导，再生成 PRD。")
    lines.extend(
        [
            "验收清单只是把研究里的验收条件列出来；勾选完成不等于需求已验证、工程放行或发布就绪。",
            "工程实现标准、测试用例与放行决定由研发与负责人另行制定；每条特性的证据强度与推导理由以主链为准。",
            "",
        ]
    )
    return lines
def _user_ops_lines(data: dict[str, Any]) -> list[str]:
    """Project the same chain for lifecycle operations; never infer audience size."""
    lines = [
        "## 2. 用户运营投影",
        "",
        "| 推理链 | 场景/触发 | 用户与状态 | 痛点/替代语言 | 特性与产品 | 商业接口 |",
        "|---|---|---|---|---|---|",
    ]
    chains = data.get("chains", [])
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        nodes = chain.get("nodes", {})
        if not isinstance(nodes, dict):
            continue
        scene = nodes.get("scene", {})
        user = nodes.get("user", {})
        pain = nodes.get("pain", {})
        feature = nodes.get("feature", {})
        product = nodes.get("product", {})
        business = nodes.get("business", {})
        business_bits = []
        if isinstance(business, dict):
            if business.get("payer"):
                business_bits.append(f"付费者：{business['payer']}")
            if business.get("pricing_hypothesis"):
                business_bits.append(f"价格：{business['pricing_hypothesis']}")
            if business.get("channels"):
                business_bits.append(f"渠道：{json.dumps(business['channels'], ensure_ascii=False)}")
        lines.append(
            f"| {chain.get('id', '')} | {_markdown_cell(scene.get('trigger') or scene.get('statement'))} | "
            f"{_markdown_cell(str(user.get('role') or user.get('statement') or '') + ' / ' + str(user.get('state') or ''))} | "
            f"{_markdown_cell(str(pain.get('statement') or '') + '；替代：' + str(pain.get('current_substitute') or ''))} | "
            f"{_markdown_cell(str(feature.get('statement') or '') + ' / ' + str(product.get('statement') or ''))} | "
            f"{_markdown_cell('；'.join(business_bits))} |"
        )
    lines.extend(
        [
            "",
            "## 3. 生命周期干预与回流",
            "",
            "| 环节 | 行为分群/分母 | 干预假设 | 成功与护栏 | 回流节点 |",
            "|---|---|---|---|---|",
            "| 激活/采用/留存/流失/召回（按项目选择） | 待填：真实行为队列，不能用评论记录数代替 | 待填：改变哪个场景或痛点 | 待填：成功指标、分母、投诉/退订/隐私护栏 | 待填：scene/user/pain/need/feature/product/business |",
            "",
            "- 反馈进入同一 `product-reasoning.json` 的节点、假设或反证；不另建运营结论真值。",
            "- 卖点是主链的下游表达，不能反向替代用户需求和特性推导。",
            "- 分群规模、转化和留存必须来自有分母的一方行为数据；公开反馈只提供语言和假设。",
            "",
        ]
    )
    return lines
COST_NAME_PATTERN = re.compile(r"cost|费用|成本", re.IGNORECASE)
TOTAL_COST_PATTERN = re.compile(r"total|合计|总计|sum", re.IGNORECASE)
GROSS_PROFIT_PATTERN = re.compile(r"毛利|gross\s*profit", re.IGNORECASE)
MARGIN_RATE_PATTERN = re.compile(r"毛利\s*率|利润率|margin", re.IGNORECASE)
ROI_PATTERN = re.compile(r"\broi\b|回报率|投资回报", re.IGNORECASE)
PRICE_NAME_PATTERN = re.compile(r"price|pricing|价格|单价|售价|定价|月费|年费|订阅费", re.IGNORECASE)
ECONOMICS_TOLERANCE = Decimal("0.01")
ECONOMICS_RELATIVE_TOLERANCE = Decimal("0.005")
def _decimal_business_value(value: Any) -> Decimal | None:
    """Parse a real number as Decimal; null, text and ranges stay unknown, never zero."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return Decimal(str(value))
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text:
            return None
        try:
            parsed = Decimal(text)
        except InvalidOperation:
            return None
        return parsed if parsed.is_finite() else None
    return None
def _format_decimal(value: Decimal) -> str:
    """Format without binary float residue or scientific notation."""
    if not value.is_finite():
        return str(value)
    if value == value.to_integral_value():
        return format(value.quantize(Decimal("1")), "f")
    return format(value.normalize(), "f")
def _economics_close(expected: Decimal, actual: Decimal) -> bool:
    tolerance = max(ECONOMICS_TOLERANCE, abs(expected) * ECONOMICS_RELATIVE_TOLERANCE)
    return abs(expected - actual) <= tolerance
def _economics_mismatch(metric: str, expected: Decimal, actual: Decimal) -> dict[str, str]:
    return {
        "code": "economics_mismatch",
        "metric": metric,
        "expected": _format_decimal(expected),
        "actual": _format_decimal(actual),
        "delta": _format_decimal(actual - expected),
    }
def _economics_check(
    checks: list[dict[str, Any]],
    mismatches: list[dict[str, Any]],
    kind: str,
    metric: str,
    expected: Decimal,
    actual: Decimal,
) -> None:
    passed = _economics_close(expected, actual)
    checks.append(
        {
            "kind": kind,
            "metric": metric,
            "expected": _format_decimal(expected),
            "actual": _format_decimal(actual),
            "status": "ok" if passed else "mismatch",
        }
    )
    if not passed:
        mismatches.append({**_economics_mismatch(metric, expected, actual), "kind": kind})
def _economics_rate(value: Decimal, metric: str) -> Decimal:
    """Read an explicitly percent-valued rate as a ratio; otherwise keep the declaration as-is."""
    text = metric.casefold()
    percent_hint = "%" in metric or "率" in metric or "percent" in text or "margin" in text
    if percent_hint and value > 1 and value <= 100:
        return value / 100
    return value
def _format_percent(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)}%"
def _format_ratio(value: Decimal) -> str:
    return _format_decimal(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
