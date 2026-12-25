"""Askovo package module: ``askovo.evidence.ingest``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import csv
from datetime import datetime
import hashlib
import hmac
import json
import os
import shutil
from datetime import timezone

from askovo.core.paths import load_json, now
from askovo.evidence.store import IMPORT_LEVEL_ORDER


def _first_nonempty(raw: dict[str, Any], keys: tuple[str, ...]) -> str:
    """Read the first non-empty scalar field, tolerating author objects."""
    for key in keys:
        value = raw.get(key)
        if isinstance(value, dict):
            value = (value.get("name") or value.get("displayName") or value.get("login")
                     or value.get("handle") or value.get("username") or "")
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _raw_text(raw: dict[str, Any]) -> str:
    """Canonical text extraction for imported material.

    A title alone is not reproducible evidence text. Platform normalization may
    deliberately keep title-only posts, but the generic import path must not.
    """
    return _first_nonempty(raw, (
        "text", "text_excerpt", "body", "selftext", "content", "quote",
        "message", "comment", "内容",
    ))


def _raw_created_at(raw: dict[str, Any]) -> str:
    value = _first_nonempty(raw, (
        "created_at", "published_at", "source_time", "created", "timestamp",
        "created_utc", "datetime", "date", "time", "published_time", "date_text",
    ))
    if not value:
        return ""
    try:
        if value.replace(".", "", 1).isdigit():
            return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        pass
    return value


def _raw_source_url(raw: dict[str, Any]) -> str:
    return _first_nonempty(raw, ("source_url", "url", "html_url", "permalink", "link", "href"))


def _raw_author(raw: dict[str, Any]) -> str:
    return _first_nonempty(raw, ("author", "author_name", "username", "handle", "user"))


NON_DEMAND_OBSERVATION_UNITS = frozenset({
    "lead", "leads", "crm", "sales", "prospect", "prospects",
    "evaluation", "eval", "benchmark", "qa", "test", "tests",
    "telemetry", "ops", "operation", "operations",
})


def _boolish(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "是", "需求", "demand", "demand_facing"}:
        return True
    if text in {"0", "false", "no", "n", "否", "非需求", "not_demand"}:
        return False
    return None


def observation_unit_of(record: dict[str, Any]) -> str:
    unit = str(record.get("observation_unit") or record.get("source_family") or "").strip().lower()
    return unit or "unknown"


def observation_unit_demand_facing(record: dict[str, Any]) -> bool:
    explicit = _boolish(record.get("demand_facing"))
    if explicit is not None:
        return explicit
    return observation_unit_of(record) not in NON_DEMAND_OBSERVATION_UNITS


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
    if accepted:
        with evidence_path.open("a", encoding="utf-8") as handle:
            handle.writelines(json.dumps(record, ensure_ascii=False) + "\n" for record in accepted)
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


def _hash_author(value: str) -> str:
    salt = os.environ.get("ASKOVO_AUTHOR_SALT")
    if not value or not salt:
        return ""
    digest = hmac.new(salt.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
    return "hmac-sha256:" + digest
