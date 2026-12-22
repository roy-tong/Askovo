#!/usr/bin/env python3
"""宿主提交的方法选择，能不能被接受：结构、理由、输入、主张边界。

为什么要单独一层
----------------
`research_method_selection()` 已经能接受宿主显式指定的方法，并把
`method_choice_basis=explicit` 记下来——但它自己的 docstring 写得很清楚：
这是确定性的方法学指引，不是验收判决。于是「宿主选了一个方法」这件事目前
**没有任何地方被判过**：方法 id 拼错、选的阶段不对、所需输入根本没有、
或者要用访谈去支撑总体发生率，都能一路走到底。

`references/method-selection.md` 第 7 条允许宿主覆盖默认方法，前提是给出
理由并记进 loop log。允许覆盖不等于覆盖都对，所以这里补一个可复核的判层：
宿主提交（方法 + 理由 + 已有输入 + 想要的主张），Askovo 逐项判 PASS /
FAIL / UNCHECKED，并说明缺什么。

边界
----
- 判的是**可执行性与声明边界**：方法在目录里存在吗、阶段/领域对不对、
  理由记了没有、所需输入和清关齐不齐、想要的主张是不是方法明说做不到的。
- **不替宿主判语义**：宿主选择即记为 `HOST_JUDGED`；普通任务可直接执行，
  高影响决定是否另需独立复核由 `independent_review` 单独表达。
- `have` 是调用方的自述，只参与结构判定。执行就绪还需要按方法核验已有材料或
  执行回执；所有核验只读，不重新采集、不提升证据等级，也不写入运行目录。
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import quote

import diary_study
import landing_experiment
import prototype_experiment
import shared_capabilities
import sure_engine
import survey_experiment

SCHEMA = "askovo.method-selection/1"
STATUSES = ("PASS", "FAIL", "UNCHECKED", "INDETERMINATE", "EXPIRED")
SEVERITY = {"FAIL": 0, "INDETERMINATE": 1, "UNCHECKED": 2, "EXPIRED": 3, "PASS": 4}
BOUNDARY = (
    "结构有效性、执行就绪、宿主语义判断与独立复核是四个维度；"
    "高影响决策的独立复核要求不会被结构 PASS 替代。"
    "独立复核收据是具名声明与程序性隔离，不验证真实身份、组织关系或利益冲突"
)
REASON_RULE = (
    "references/method-selection.md 第 7 条：宿主可以覆盖默认方法，但必须给出理由并记录在案"
)

#: 证据形态 -> 该形态要拿到证据，至少要有的东西（用 ``--have`` 声明）。
INPUT_BY_EVIDENCE_FORM: Dict[str, str] = {
    "self_report": "participants_or_responses",
    "observation": "observation_sessions",
    "experiment": "test_population_and_assignment",
    "instrument_log": "event_pipeline",
    "transaction": "transaction_records",
    "product_interaction": "prototype_or_product",
    "support_record": "support_records",
    "lab_report": "lab_report",
}

#: 风险旗 -> 需要单独取得的清关/合规项。旗标来自方法目录自身。
CLEARANCE_BY_RISK_FLAG: Dict[str, str] = {
    "sensitive_data": "data_protection_review",
    "production_logs": "production_access_grant",
    "home_recording": "participant_recording_consent",
    "bystander_recording": "bystander_recording_consent",
    "skin_contact": "skin_contact_safety_review",
    "electrical_thermal": "electrical_thermal_safety_review",
    "food_ingest": "food_ingest_safety_review",
    "moving_parts": "moving_parts_safety_review",
    "road_test": "road_test_permit",
    "simulator_sickness": "simulator_sickness_protocol",
    "destructive_test": "destructive_test_authorization",
    "public_material_licensing": "public_material_licence_review", "minors": "minors_guardian_consent_review",
}


def _check(check_id: str, status: str, detail: str, **extra: Any) -> Dict[str, Any]:
    body = {"check": check_id, "status": status, "detail": detail}
    body.update(extra)
    return body


def _normalise(items: Optional[Iterable[Any]]) -> List[str]:
    out: List[str] = []
    for item in items or []:
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text)
    return out


RUNTIME_METHODS = {
    "survey_run": {"survey-ua", "concept-test", "maxdiff", "conjoint", "kano",
                   "pricing-vw", "pricing-gg"},
    "landing_run": {"ab-test", "concept-test", "price-promo-test", "pricing-gg"},
    "prototype_run": {"prototype-usability", "concept-test"},
    "diary_run": {"diary-study"},
    "collection_manifest": {"desk-secondary-research"},
}


def _reference_rows(items: Optional[Sequence[Any]], size: int, label: str) -> List[Tuple[str, ...]]:
    rows: List[Tuple[str, ...]] = []
    for item in items or []:
        if isinstance(item, dict):
            keys = ("method_id", "study_dir", "record_id")[:size] if size == 3 else ("method_id", "path")
            values = [item.get(key) for key in keys]
        else:
            if isinstance(item, (str, bytes)):
                raise ValueError("%s entries must contain %d fields" % (label, size))
            try:
                values = list(item)
            except TypeError as exc:
                raise ValueError("%s entries must contain %d fields" % (label, size)) from exc
        if len(values) != size or any(not str(value or "").strip() for value in values):
            raise ValueError("%s entries must contain %d non-empty fields" % (label, size))
        rows.append(tuple(str(value).strip() for value in values))
    return rows


def _verification_result(method_id: str, kind: str, status: str, detail: str,
                         *, observed_count: int = 0, **extra: Any) -> Dict[str, Any]:
    result = {
        "method_id": method_id,
        "kind": kind,
        "status": status,
        "detail": detail,
        "observed_count": observed_count,
    }
    result.update(extra)
    return result


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    rows: List[Dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError("invalid JSONL at line %d" % line_number) from exc
            if not isinstance(row, dict):
                raise ValueError("JSONL line %d is not an object" % line_number)
            rows.append(row)
    return rows


def _file_sha256(path: Path) -> str:
    if not path.is_file() or path.stat().st_size <= 0:
        return ""
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _raw_path(value: Any, base: Path) -> Path:
    path = Path(str(value or "")).expanduser()
    return path if path.is_absolute() else base / path


def _read_collection(path: Path) -> Dict[str, Any]:
    resolved = path.resolve()
    if (len(resolved.parents) < 3 or resolved.parent.name != "manifests"
            or resolved.parent.parent.name != "01-sources"):
        raise ValueError("collection manifest must be STUDY/01-sources/manifests/RUN_ID.json")
    document = json.loads(resolved.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("collection manifest must be an object")
    run_id = str(document.get("collection_run_id") or "").strip()
    if not run_id or str(document.get("run_id") or "").strip() != run_id:
        raise ValueError("collection manifest run_id and collection_run_id must match")
    if resolved.name != run_id + ".json":
        raise ValueError("collection manifest filename must match its run identity")
    study_dir = resolved.parents[2]
    raw_path = _raw_path(document.get("raw_file"), study_dir)
    if not raw_path.is_file() or raw_path.stat().st_size <= 0:
        raise ValueError("collection manifest raw bytes are missing or empty")
    raw_rows = _read_jsonl(raw_path)
    qualifying = [row for row in raw_rows
                  if str(row.get("collection_run_id") or "") == run_id
                  and str(row.get("source_record_id") or "").strip()
                  and sure_engine._raw_text(row)]
    return {"document": document, "run_id": run_id, "raw_path": raw_path,
            "raw_rows": raw_rows, "qualifying_rows": qualifying}


def _collection_source_ids(record: Dict[str, Any], document: Dict[str, Any]) -> set:
    platform = str(record.get("source_platform") or record.get("platform")
                   or document.get("platform") or "")
    ids = set()
    for value in (record.get("source_record_id"), record.get("record_id")):
        text = str(value or "").strip()
        if not text:
            continue
        ids.add(text)
        prefix = platform + ":" if platform else ""
        if prefix and text.startswith(prefix):
            ids.add(text[len(prefix):])
    return ids


def _verify_collection(method_id: str, path: Path,
                       selected_record: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    kind = "collection_manifest"
    if method_id not in RUNTIME_METHODS[kind]:
        return _verification_result(
            method_id, kind, "UNCHECKED",
            "collection manifest is not bound to %s; public text collection supports desk-secondary-research" % method_id,
            receipt=str(path))
    try:
        collection = _read_collection(path)
        qualifying = collection["qualifying_rows"]
        if selected_record is not None:
            selected_text = sure_engine._raw_text(selected_record)
            selected_run = str(selected_record.get("collection_run_id")
                               or selected_record.get("run_id") or "")
            if not selected_text or selected_run != collection["run_id"]:
                return _verification_result(
                    method_id, kind, "UNCHECKED",
                    "selected record has empty content or does not match the collection run",
                    receipt=str(path))
            source_ids = _collection_source_ids(selected_record, collection["document"])
            matches = [row for row in qualifying
                       if str(row.get("source_record_id") or "") in source_ids]
            if len(matches) != 1 or sure_engine._raw_text(matches[0]) != selected_text:
                return _verification_result(
                    method_id, kind, "UNCHECKED",
                    "selected record does not join to one identical non-empty raw source record",
                    receipt=str(path))
            qualifying = matches
        if not qualifying:
            return _verification_result(method_id, kind, "UNCHECKED",
                                        "collection has no run-bound raw records with source id and content",
                                        receipt=str(path))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return _verification_result(method_id, kind, "UNCHECKED",
                                    "collection manifest cannot be verified: %s" % str(exc)[:160],
                                    receipt=str(path))
    return _verification_result(
        method_id, kind, "PASS",
        "collection run identity and qualifying raw source content verified",
        observed_count=len(qualifying), receipt=str(path),
        manifest_sha256=_file_sha256(path),
        raw_sha256=_file_sha256(collection["raw_path"]))


def _import_raw_problem(record: Dict[str, Any], raw_path: Path) -> str:
    selected_text = sure_engine._raw_text(record)
    if not selected_text:
        return "imported record text is empty"
    if not raw_path.is_file() or raw_path.stat().st_size <= 0:
        return "imported record raw bytes are missing or empty"
    suffix = raw_path.suffix.lower()
    if suffix == ".jsonl":
        raw_records = _read_jsonl(raw_path)
    elif suffix == ".csv":
        with raw_path.open(encoding="utf-8-sig", newline="") as handle:
            raw_records = list(csv.DictReader(handle))
    else:
        raw_text = raw_path.read_text(encoding="utf-8", errors="ignore").strip()
        if not raw_text:
            return "imported raw source content is empty"
        return "" if raw_text == selected_text else "imported raw source content differs from the selected record"
    record_id = str(record.get("record_id") or "")
    matches = [row for row in raw_records
               if sure_engine._first_nonempty(
                   row, ("record_id", "id", "记录编号", "记录ID", "编号")) == record_id]
    if len(matches) != 1:
        return "imported raw source record is missing or ambiguous"
    if not sure_engine._raw_text(matches[0]):
        return "imported raw source content is empty"
    if sure_engine._raw_text(matches[0]) != selected_text:
        return "imported raw source content differs from the selected record"
    return ""


BINARY_SUFFIXES = (".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx")


def _content_norm(value: Any) -> str:
    return " ".join(str(value or "").split()).lower()


def _binary_import_problem(record: Dict[str, Any], raw_path: Path) -> Tuple[str, Dict[str, Any]]:
    """Verify a binary document by hash, parsed text and an optional locator.

    File existence and non-zero bytes prove nothing about the quoted content.
    Without an installed parser the result stays unverified instead of passing.
    """
    receipt: Dict[str, Any] = {"parser": "", "document_sha256": ""}
    if not raw_path.is_file() or raw_path.stat().st_size <= 0:
        return "imported record raw bytes are missing or empty", receipt
    digest = "sha256:" + hashlib.sha256(raw_path.read_bytes()).hexdigest()
    receipt["document_sha256"] = digest
    recorded = str(record.get("source_sha256") or record.get("raw_sha256")
                   or record.get("document_sha256") or "")
    if recorded and recorded != digest:
        return "imported raw source hash differs from the selected record", receipt
    module = shared_capabilities.content_module("documents")
    if module is None:
        return "binary document parser is unavailable; content stays unverified", receipt
    try:
        document = module.parse(raw_path)
    except Exception as exc:  # noqa: BLE001 - a parser failure is not a pass
        return "binary document cannot be parsed; content stays unverified: %s" % str(exc)[:140], receipt
    text = str(document.get("text") or "")
    if not text.strip():
        return "binary document parser returned no text; content stays unverified", receipt
    receipt["parser"] = str(document.get("backend") or "")
    tables = document.get("tables") or []
    table_text = " ".join(" ".join(str(cell) for cell in row)
                          for table in tables for row in (table or []))
    haystack = _content_norm(text + " " + table_text)
    selected = sure_engine._raw_text(record)
    if not _content_norm(selected):
        return "imported record text is empty", receipt
    if _content_norm(selected) not in haystack:
        return "imported raw source content differs from the parsed document", receipt
    locator = record.get("source_locator") or record.get("locator") or {}
    if not isinstance(locator, dict) or not locator:
        return "", receipt
    quote_text = str(locator.get("quote") or locator.get("text") or "").strip()
    if quote_text and _content_norm(quote_text) not in haystack:
        return "declared locator quote is absent from the parsed document", receipt
    page = locator.get("page")
    if page not in (None, ""):
        pages = document.get("pages") or (document.get("metadata") or {}).get("pages")
        if not isinstance(pages, list) or not pages:
            return "declared page locator cannot be verified: parser does not expose page text", receipt
        try:
            page_text = pages[int(page) - 1]
        except (ValueError, TypeError, IndexError):
            return "declared page is outside the parsed document", receipt
        if quote_text and _content_norm(quote_text) not in _content_norm(page_text):
            return "declared quote is not on the declared page", receipt
        receipt["page_verified"] = True
    paragraph = locator.get("paragraph")
    if paragraph not in (None, ""):
        try:
            index = int(paragraph)
        except (ValueError, TypeError):
            return "declared paragraph locator is not an integer", receipt
        paragraphs = [row for row in re.split(r"\n\s*\n", text) if row.strip()]
        if not 0 < index <= len(paragraphs):
            return "declared paragraph is outside the parsed document", receipt
        if quote_text and _content_norm(quote_text) not in _content_norm(paragraphs[index - 1]):
            return "declared quote is not in the declared paragraph", receipt
        receipt["paragraph_verified"] = True
    return "", receipt


def _verify_material(method_id: str, study_dir: str, record_id: str,
                     method: Dict[str, Any]) -> Dict[str, Any]:
    root = Path(study_dir).expanduser()
    base = {"study_dir": str(root), "record_id": record_id}
    try:
        records = []
        for name in ("evidence.jsonl", "normalized.jsonl"):
            records.extend(_read_jsonl(root / "02-data" / name))
        matches = [row for row in records if str(row.get("record_id") or "") == record_id]
        if len(matches) != 1:
            return _verification_result(method_id, "material", "UNCHECKED",
                                        "material record is missing or ambiguous", **base)
        record = matches[0]
        if record.get("retracted"):
            return _verification_result(method_id, "material", "UNCHECKED",
                                        "material record is retracted", **base)
        evidence_form = str(record.get("evidence_form") or "")
        if evidence_form not in (method.get("evidence_forms") or []):
            return _verification_result(method_id, "material", "UNCHECKED",
                                        "material evidence form is not bound to the method", **base)
        run_id = str(record.get("collection_run_id") or "")
        if run_id:
            manifest = root / "01-sources" / "manifests" / (run_id + ".json")
            collected = _verify_collection(method_id, manifest, selected_record=record)
            return _verification_result(
                method_id, "collected_record", collected["status"], collected["detail"],
                observed_count=1 if collected["status"] == "PASS" else 0, **base)
        if str(record.get("method_id") or "") != method_id:
            return _verification_result(method_id, "imported_record", "UNCHECKED",
                                        "material record method_id does not match %s" % method_id, **base)
        raw_path = _raw_path(record.get("source_ref"), root)
        if raw_path.suffix.lower() in BINARY_SUFFIXES:
            problem, extra = _binary_import_problem(record, raw_path)
            if problem:
                return _verification_result(method_id, "imported_record", "UNCHECKED",
                                            problem, **base, **extra)
            return _verification_result(
                method_id, "imported_record", "PASS",
                "binary document hash and parsed content verified",
                observed_count=1, **base, **extra,
                record_sha256="sha256:" + hashlib.sha256(
                    json.dumps(record, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":")).encode("utf-8")).hexdigest())
        raw_problem = _import_raw_problem(record, raw_path)
        if raw_problem:
            return _verification_result(method_id, "imported_record", "UNCHECKED",
                                        raw_problem, **base)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return _verification_result(method_id, "material", "UNCHECKED",
                                    "material cannot be verified: %s" % str(exc)[:160], **base)
    return _verification_result(
        method_id, "imported_record", "PASS",
        "method-bound imported record and raw bytes verified",
        observed_count=1, **base,
        record_sha256="sha256:" + hashlib.sha256(
            json.dumps(record, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":")).encode("utf-8")).hexdigest(),
        raw_sha256=_file_sha256(raw_path))


def _read_only_connection(path: Path) -> sqlite3.Connection:
    uri = "file:%s?mode=ro" % quote(str(path.resolve()), safe="/")
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    return connection


def _verify_runtime(method_id: str, path: Path) -> Dict[str, Any]:
    runtimes = (
        (survey_experiment, "survey_run", "responses", ""),
        (landing_experiment, "landing_run", "events", "event_type='exposure'"),
        (prototype_experiment, "prototype_run", "observations", ""),
        (diary_study, "diary_run", "entries", "consent_state='accepted'"),
    )
    root = path.parent if path.is_file() and path.name in {
        runtime.SPEC_NAME for runtime, _, _, _ in runtimes
    } else path
    present = [item for item in runtimes if (root / item[0].SPEC_NAME).is_file()]
    if len(present) != 1:
        return _verification_result(method_id, "execution", "UNCHECKED",
                                    "execution receipt is not a recognized run directory",
                                    receipt=str(path))
    runtime, kind, table, condition = present[0]
    if method_id not in RUNTIME_METHODS[kind]:
        return _verification_result(method_id, kind, "UNCHECKED",
                                    "%s is not bound to %s" % (kind, method_id), receipt=str(path))
    try:
        spec = json.loads((root / runtime.SPEC_NAME).read_text(encoding="utf-8"))
        runtime._validate(spec)
        with closing(_read_only_connection(root / runtime.DB_NAME)) as connection:
            if kind != "survey_run":
                row = connection.execute(
                    "SELECT value FROM registration WHERE key='spec_sha256'").fetchone()
                expected = (runtime._spec_hash(spec) if kind == "landing_run"
                            else runtime._hash(spec))
                if row is None or row["value"] != expected:
                    raise ValueError("registered design fingerprint mismatch")
            where = " WHERE " + condition if condition else ""
            count = connection.execute("SELECT COUNT(*) AS n FROM %s%s" % (table, where)).fetchone()["n"]
        if count <= 0:
            return _verification_result(method_id, kind, "UNCHECKED",
                                        "execution run is empty", receipt=str(path))
    except (OSError, ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as exc:
        return _verification_result(method_id, kind, "UNCHECKED",
                                    "execution run cannot be verified: %s" % str(exc)[:160],
                                    receipt=str(path))
    return _verification_result(
        method_id, kind, "PASS",
        "registered run and non-empty observed execution verified",
        observed_count=count, receipt=str(path),
        spec_sha256=_file_sha256(root / runtime.SPEC_NAME),
        db_sha256=_file_sha256(root / runtime.DB_NAME))


def _verify_execution(method_id: str, receipt: str) -> Dict[str, Any]:
    path = Path(receipt).expanduser()
    if path.is_file() and path.name not in {
            survey_experiment.SPEC_NAME, landing_experiment.SPEC_NAME,
            prototype_experiment.SPEC_NAME, diary_study.SPEC_NAME}:
        return _verify_collection(method_id, path)
    return _verify_runtime(method_id, path)


def required_inputs(method: Dict[str, Any]) -> Dict[str, List[str]]:
    """这个方法的证据形态和风险旗要求哪些输入/清关项。"""
    inputs = _normalise(INPUT_BY_EVIDENCE_FORM.get(str(form or ""), "")
                        for form in method.get("evidence_forms") or [])
    clearances = _normalise(CLEARANCE_BY_RISK_FLAG.get(str(flag or ""), "")
                            for flag in method.get("risk_flags") or [])
    return {"inputs": inputs, "clearances": clearances}


def _aggregate(checks: Sequence[Dict[str, Any]]) -> str:
    worst = "PASS"
    for item in checks:
        if SEVERITY.get(item["status"], 2) < SEVERITY[worst]:
            worst = item["status"]
    return worst


def _judge_method(method_id: str, catalog: Dict[str, Dict[str, Any]], *,
                  have: Sequence[str], claims: Sequence[str],
                  domain: str, stage: str, decision_impact: str = "routine") -> Dict[str, Any]:
    """单个方法的结构判定；未知 id 直接 FAIL，不去猜它想说什么。"""
    method = catalog.get(method_id)
    if method is None:
        return {
            "method_id": method_id,
            "name": "",
            "status": "FAIL",
            "checks": [_check("method_known", "FAIL",
                              "方法目录里没有这个 id；拼错的方法名不能当作方法选择",
                              known_sample=sorted(catalog)[:10])],
            "required": {"inputs": [], "clearances": []},
            "conclusion_boundary": [],
        }
    checks: List[Dict[str, Any]] = [_check("method_known", "PASS", method["name"])]

    if stage:
        fits = stage in (method.get("lifecycle") or [])
        checks.append(_check(
            "stage_fit", "PASS" if fits else "UNCHECKED",
            "阶段 %s 在方法声明的生命周期内" % stage if fits
            else "方法目录声明的生命周期是 %s，不含 %s；跨阶段使用要先说明理由"
                 % ("/".join(method.get("lifecycle") or []) or "-", stage)))
    if domain:
        fits = domain in (method.get("applicable_domains") or [])
        checks.append(_check(
            "domain_fit", "PASS" if fits else "UNCHECKED",
            "领域 %s 在方法声明的适用范围内" % domain if fits
            else "方法目录声明的适用领域是 %s，不含 %s"
                 % ("/".join(method.get("applicable_domains") or []) or "-", domain)))

    required = required_inputs(method)
    missing_inputs = [item for item in required["inputs"] if item not in have]
    missing_clearances = [item for item in required["clearances"] if item not in have]
    checks.append(_check(
        "inputs_present", "PASS" if not missing_inputs else "UNCHECKED",
        "所需证据输入已声明具备" if not missing_inputs
        else "缺证据输入：%s（证据形态 %s）"
             % ("、".join(missing_inputs), "/".join(method.get("evidence_forms") or []) or "-"),
        missing=missing_inputs))
    checks.append(_check(
        "clearances_present", "PASS" if not missing_clearances else "UNCHECKED",
        "风险旗对应的清关项已声明具备" if not missing_clearances
        else "缺清关/合规项：%s（风险旗 %s）"
             % ("、".join(missing_clearances), "/".join(method.get("risk_flags") or []) or "-"),
        missing=missing_clearances))

    if claims:
        unsupported = [claim for claim in claims if claim in (method.get("does_not_support") or [])]
        undeclared = [claim for claim in claims
                      if claim not in (method.get("supports") or [])
                      and claim not in (method.get("does_not_support") or [])]
        if unsupported:
            checks.append(_check(
                "claim_supported", "FAIL",
                "方法目录明说做不到这些主张：%s；要这类结论必须换方法或补一条独立证据链"
                % "、".join(unsupported), unsupported=unsupported))
        elif undeclared:
            checks.append(_check(
                "claim_supported", "UNCHECKED",
                "方法目录没有声明支持也没有声明不支持：%s；不能当作已支持"
                % "、".join(undeclared), undeclared=undeclared))
        else:
            checks.append(_check("claim_supported", "PASS", "想要的主张在方法声明支持范围内"))
    structural_checks = [check for check in checks if check["check"] != "semantic_fit"]
    checks.append(_check("semantic_fit", "HOST_JUDGED",
                         "宿主已对业务问题作出方法语义判断；工具没有替它背书",
                         required_review=("P3 独立复核" if decision_impact == "high"
                                          else "宿主专业判断")))
    return {
        "method_id": method_id,
        "name": method.get("name", ""),
        "status": _aggregate(structural_checks),
        "checks": checks,
        "required": required,
        "missing_inputs": missing_inputs,
        "missing_clearances": missing_clearances,
        "conclusion_boundary": list(method.get("does_not_support") or []),
    }


def _empty_verification(detail: str = "no method-bound non-empty material or execution receipt") -> Dict[str, Any]:
    return {"status": "UNCHECKED", "detail": detail, "material_refs": [], "execution_receipts": []}


def _sufficiency_requirement(method: Dict[str, Any],
                             override: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Only a declared threshold can make evidence sufficient; never infer one."""
    for source, label in ((override, "caller_declared"),
                          (method.get("evidence_sufficiency"), "catalog_declared")):
        if not isinstance(source, dict):
            continue
        value = source.get("min_observed_units")
        if value in (None, ""):
            continue
        try:
            minimum = int(value)
        except (TypeError, ValueError):
            continue
        if minimum <= 0:
            continue
        return {"min_observed_units": minimum,
                "basis": str(source.get("basis") or label)}
    return None


def _observed_units(verification: Dict[str, Any]) -> int:
    return sum(int(item.get("observed_count") or 0)
               for item in (verification.get("material_refs") or [])
               + (verification.get("execution_receipts") or [])
               if item.get("status") == "PASS")


def _method_stages(row: Dict[str, Any], method: Dict[str, Any],
                   requirement: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    verification = row.get("verification") or _empty_verification()
    structural = row.get("status") or "UNCHECKED"
    missing_inputs = list(row.get("missing_inputs") or [])
    missing_clearances = list(row.get("missing_clearances") or [])
    if structural == "FAIL":
        ready_status = "FAIL"
        ready_detail = "方法的确定性判定未通过；先修正方法、阶段、领域或主张"
    elif missing_inputs or missing_clearances:
        ready_status = "UNCHECKED"
        ready_detail = "缺证据输入或清关项：%s" % "、".join(missing_inputs + missing_clearances)
    else:
        ready_status = "PASS"
        ready_detail = "结构、输入与清关声明均已具备；这是启动条件，不等于已经执行"
    observed_units = _observed_units(verification)
    observed_status = verification.get("status") or "UNCHECKED"
    if observed_status != "PASS":
        sufficient_status = "UNCHECKED"
        sufficient_detail = "尚未观察到通过核验的材料或执行回执"
    elif not requirement:
        sufficient_status = "UNCHECKED"
        sufficient_detail = "没有声明该研究问题的材料充分性门槛；一条记录只能算已观察，不能算充分"
    elif observed_units < requirement["min_observed_units"]:
        sufficient_status = "UNCHECKED"
        sufficient_detail = ("已观察 %d 个材料单元，低于声明门槛 %d（%s）"
                             % (observed_units, requirement["min_observed_units"],
                                requirement["basis"]))
    else:
        sufficient_status = "PASS"
        sufficient_detail = ("达到声明门槛 %d 个材料单元（%s）；数量门槛不代表代表性或结论正确"
                             % (requirement["min_observed_units"], requirement["basis"]))
    return {
        "method_applicable": {
            "status": structural,
            "detail": "方法目录、阶段、领域、主张与理由的确定性判定；语义是否最合适仍由宿主判断",
        },
        "ready_to_execute": {
            "status": ready_status, "detail": ready_detail,
            "missing_inputs": missing_inputs, "missing_clearances": missing_clearances,
            "declaration_only": True,
        },
        "evidence_observed": {
            "status": observed_status, "observed_units": observed_units,
            "detail": verification.get("detail") or "",
        },
        "evidence_sufficient": {
            "status": sufficient_status, "observed_units": observed_units,
            "requirement": requirement, "detail": sufficient_detail,
        },
        "decision_delivered": {
            "status": "NOT_RUN",
            "detail": "由交付/决定状态记录；方法校验不代替业务判断或用户验收",
        },
    }


def _stage_overall(rows: Sequence[Dict[str, Any]], stage: str) -> str:
    statuses = [((row.get("stages") or {}).get(stage) or {}).get("status") or "UNCHECKED"
                for row in rows]
    if not statuses:
        return "UNCHECKED"
    if "FAIL" in statuses:
        return "FAIL"
    if all(status == "PASS" for status in statuses):
        return "PASS"
    return "UNCHECKED"


def assess(question: str = "", *, methods: Optional[Sequence[str]] = None,
           reason: str = "", have: Optional[Sequence[str]] = None,
           claims: Optional[Sequence[str]] = None, alternates: Optional[Sequence[str]] = None,
           domain: str = "", stage: str = "", decision_impact: str = "routine",
           material_refs: Optional[Sequence[Any]] = None,
           execution_receipts: Optional[Sequence[Any]] = None,
           sufficiency: Optional[Dict[str, Any]] = None,
           independent_receipt: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """对宿主提交的方法选择给出一份可复核的接受/拒绝判定。"""
    catalog = sure_engine.methods()
    if sufficiency is not None and not isinstance(sufficiency, dict):
        raise ValueError("sufficiency must be an object")
    decision_impact = str(decision_impact or "routine").strip().lower()
    if decision_impact not in ("routine", "high"):
        raise ValueError("decision_impact must be routine or high")
    proposed = _normalise(methods)
    have_list = _normalise(have)
    claim_list = _normalise(claims)
    material_list = _reference_rows(material_refs, 3, "material_refs")
    execution_list = _reference_rows(execution_receipts, 2, "execution_receipts")
    shape_id, shape_label, shape_methods = sure_engine.question_shape(question or "")
    reason_text = str(reason or "").strip()
    matches_shape = bool(shape_methods) and proposed == shape_methods

    rows = [_judge_method(item, catalog, have=have_list, claims=claim_list,
                          domain=domain, stage=stage, decision_impact=decision_impact)
            for item in proposed]
    material_owners: Dict[Tuple[str, str], set] = {}
    for method_id, study_dir, record_id in material_list:
        key = (str(Path(study_dir).resolve()), record_id)
        material_owners.setdefault(key, set()).add(method_id)
    execution_owners: Dict[str, set] = {}
    for method_id, receipt in execution_list:
        execution_owners.setdefault(str(Path(receipt).resolve()), set()).add(method_id)

    for row in rows:
        method_id = row["method_id"]
        if method_id not in catalog:
            row["verification"] = _empty_verification("unknown methods cannot have verified execution")
            continue
        verification = _empty_verification()
        for ref_method, study_dir, record_id in material_list:
            if ref_method != method_id:
                continue
            key = (str(Path(study_dir).resolve()), record_id)
            if len(material_owners[key]) > 1:
                result = _verification_result(
                    method_id, "material", "UNCHECKED",
                    "each method requires distinct material; this record is shared across methods",
                    study_dir=study_dir, record_id=record_id)
            else:
                result = _verify_material(method_id, study_dir, record_id, catalog[method_id])
            verification["material_refs"].append(result)
        for ref_method, receipt in execution_list:
            if ref_method != method_id:
                continue
            key = str(Path(receipt).resolve())
            if len(execution_owners[key]) > 1:
                result = _verification_result(
                    method_id, "execution", "UNCHECKED",
                    "each method requires distinct execution evidence; this receipt is shared across methods",
                    receipt=receipt)
            else:
                result = _verify_execution(method_id, receipt)
            verification["execution_receipts"].append(result)
        observed = verification["material_refs"] + verification["execution_receipts"]
        if any(item["status"] == "PASS" for item in observed):
            verification["status"] = "PASS"
            verification["detail"] = "method-bound observed material or execution verified"
        row["verification"] = verification

    for row in rows:
        method = catalog.get(row["method_id"], {})
        row["stages"] = _method_stages(
            row, method, _sufficiency_requirement(method, sufficiency))

    unknown = [row["method_id"] for row in rows
               if any(c["check"] == "method_known" and c["status"] == "FAIL"
                      for c in row["checks"])]
    unknown_alternates = [item for item in _normalise(alternates) if item not in catalog]

    # 选了默认方法、或只从默认里挑一部分，都不算覆盖，不需要理由；
    # 选了默认之外的方法，就是规则 7 说的覆盖，必须给理由（或问题形态认不出来，
    # 这时也没有「默认」可比，同样要求说明为什么是这些方法）。
    is_subset = bool(proposed) and bool(shape_methods) and all(
        item in shape_methods for item in proposed)
    reason_required = bool(proposed) and not is_subset
    if reason_required and not reason_text:
        reason_check = _check("reason_recorded", "UNCHECKED",
                              "提交的方法在问题形态默认之外，必须按规则给出理由；本次没有理由",
                              rule=REASON_RULE)
    elif reason_text:
        reason_check = _check("reason_recorded", "PASS", "宿主理由已记录：%s" % reason_text,
                              basis="matches_question_shape" if matches_shape
                              else "default_subset" if is_subset else "host_override")
    elif matches_shape:
        reason_check = _check("reason_recorded", "PASS",
                              "提交的方法与问题形态的默认方法一致，不需要额外理由",
                              basis="matches_question_shape")
    else:
        reason_check = _check("reason_recorded", "PASS",
                              "提交的方法是问题形态默认方法的子集，不需要额外理由",
                              basis="default_subset", narrowed=True)

    if not proposed:
        reason_check = _check("reason_recorded", "FAIL",
                              "没有提交任何方法；空集合不能当作方法选择")

    checks = [reason_check]
    overall = reason_check["status"]
    for row in rows:
        if SEVERITY[row["status"]] < SEVERITY[overall]:
            overall = row["status"]

    basis = reason_check.get("basis") or ("unexplained_proposal" if proposed else "no_methods")
    verified_methods = [row["method_id"] for row in rows if row["verification"]["status"] == "PASS"]
    unverified_methods = [row["method_id"] for row in rows if row["verification"]["status"] != "PASS"]
    execution_readiness = "READY" if overall == "PASS" and not unverified_methods else (
        "BLOCKED" if overall == "FAIL" else "NOT_READY")
    stages = {
        "method_applicable": _stage_overall(rows, "method_applicable"),
        "ready_to_execute": _stage_overall(rows, "ready_to_execute"),
        "evidence_observed": _stage_overall(rows, "evidence_observed"),
        "evidence_sufficient": _stage_overall(rows, "evidence_sufficient"),
        "decision_delivered": "NOT_RUN",
    }
    payload: Dict[str, Any] = {
        "schema": SCHEMA,
        "research_question": question or "",
        "proposed_methods": proposed,
        "reason": reason_text,
        "reason_required": reason_required,
        "reason_basis": basis,
        "question_shape": shape_id,
        "question_shape_label": shape_label,
        "default_methods": shape_methods,
        "provided": have_list,
        "claims": claim_list,
        "methods": rows,
        "unknown_methods": unknown,
        "unknown_alternates": unknown_alternates,
        "status": overall,
        "structural_validity": overall,
        "execution_readiness": execution_readiness,
        "stages": stages,
        "evidence_sufficiency": {
            "status": stages["evidence_sufficient"],
            "detail": ("；".join((row.get("stages") or {}).get("evidence_sufficient", {}).get("detail", "")
                                 for row in rows) or "没有提交方法"),
        },
        "verification": {
            "status": "PASS" if rows and not unverified_methods else "UNCHECKED",
            "verified_methods": verified_methods,
            "unverified_methods": unverified_methods,
            "read_only": True,
            "evidence_promoted": False,
            "external_collection": False,
        },
        "semantic_fit": "HOST_JUDGED",
        "independent_review": "PENDING" if decision_impact == "high" else "NOT_REQUIRED",
        "decision_impact": decision_impact,
        "checks": checks + [check for row in rows for check in row["checks"]
                            if check["check"] == "method_known"],
        "boundary": BOUNDARY,
        "not_checked": {
            "semantic_fit": "宿主已作专业语义判断；结构校验没有替宿主或独立复核背书",
            "have_claims": "输入与清关是调用方声明；只参与结构判定，不等于观察到材料或执行",
            "execution": "只读核验已有材料/回执；不重新采集、不写源目录，也不升级任何需求判断为 validated",
        },
    }
    bindings = []
    for row in rows:
        verification = row.get("verification") or {}
        for group in ("material_refs", "execution_receipts"):
            for item in verification.get(group) or []:
                hashes = {key: value for key, value in item.items()
                          if key.endswith("_sha256") and value}
                if hashes:
                    bindings.append({
                        "method_id": row.get("method_id"),
                        "kind": item.get("kind"),
                        "study_dir": item.get("study_dir", ""),
                        "record_id": item.get("record_id", ""),
                        "receipt": item.get("receipt", ""),
                        "hashes": hashes,
                    })
    payload["evidence_binding"] = bindings

    if decision_impact == "high":
        basis_bytes = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                 separators=(",", ":")).encode("utf-8")
        payload["independent_review_basis"] = "sha256:" + hashlib.sha256(basis_bytes).hexdigest()
    if independent_receipt is not None:
        if decision_impact != "high" or not isinstance(independent_receipt, dict):
            raise ValueError("independent review receipt requires a high-impact method check")
        if independent_receipt.get("basis") != payload["independent_review_basis"]:
            raise ValueError("independent review receipt refers to a different method check")
        reviewer = independent_receipt.get("reviewer")
        researcher = independent_receipt.get("researcher")
        reviewer_role = independent_receipt.get("reviewer_role")
        researcher_role = independent_receipt.get("researcher_role")
        conflict_statement = independent_receipt.get("conflict_statement")
        access_scope = independent_receipt.get("access_scope")
        reviewed_at = independent_receipt.get("reviewed_at")
        if (not isinstance(reviewer, str) or not reviewer.strip() or
                not isinstance(researcher, str) or not researcher.strip() or
                reviewer.strip().casefold() == researcher.strip().casefold()):
            raise ValueError("independent review requires distinct named researcher and reviewer")
        if not all(isinstance(value, str) and value.strip()
                   for value in (reviewer_role, researcher_role)):
            raise ValueError("independent review requires named reviewer and researcher roles")
        if not isinstance(conflict_statement, str) or not conflict_statement.strip():
            raise ValueError("independent review requires an explicit conflict-of-interest statement")
        if (not isinstance(access_scope, list) or not access_scope
                or not all(isinstance(item, str) and item.strip() for item in access_scope)):
            raise ValueError("independent review requires the materials the reviewer actually accessed")
        try:
            stamp = datetime.fromisoformat(str(reviewed_at).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            raise ValueError("independent review requires a timezone-aware reviewed_at timestamp")
        if stamp.tzinfo is None:
            raise ValueError("independent review requires a timezone-aware reviewed_at timestamp")
        decision = independent_receipt.get("decision")
        note = independent_receipt.get("note")
        if decision not in ("ACCEPTED", "REVISION_REQUIRED") or not isinstance(note, str) or not note.strip():
            raise ValueError("independent review requires a decision and specific review note")
        reviewer_org = independent_receipt.get("reviewer_org")
        researcher_org = independent_receipt.get("researcher_org")
        for value, label in ((reviewer_org, "reviewer_org"), (researcher_org, "researcher_org")):
            if value is not None and not isinstance(value, str):
                raise ValueError("independent review %s must be a string when provided" % label)
        reviewer_org_text = (reviewer_org or "").strip()
        researcher_org_text = (researcher_org or "").strip()
        if not reviewer_org_text or not researcher_org_text:
            org_relation = "UNKNOWN"
        elif reviewer_org_text.casefold() == researcher_org_text.casefold():
            org_relation = "SAME_ORG"
        else:
            org_relation = "DIFFERENT_ORG"
        payload["independent_review"] = decision
        payload["independence"] = {
            "basis": "named_attestation",
            "identity_verified": False,
            "reviewer_role": reviewer_role.strip(),
            "researcher_role": researcher_role.strip(),
            "reviewer_org": reviewer_org_text,
            "researcher_org": researcher_org_text,
            "org_relation": org_relation,
            "conflict_statement": conflict_statement.strip(),
            "access_scope": [item.strip() for item in access_scope],
            "reviewed_at": stamp.isoformat(),
        }
        payload["independent_review_receipt"] = {
            "reviewer": reviewer.strip(), "researcher": researcher.strip(), "note": note.strip(),
            "basis": payload["independent_review_basis"],
        }
    pending_review = (decision_impact == "high"
                      and payload["independent_review"] != "ACCEPTED")
    blockers = []
    if overall == "FAIL":
        blockers.append("structural_failure")
    if execution_readiness != "READY":
        blockers.append("execution_not_ready")
    if pending_review:
        blockers.append("independent_review_" + str(payload["independent_review"]).lower())
    payload["decision_ready"] = not blockers
    payload["decision_blockers"] = blockers
    return payload


def render(payload: Dict[str, Any]) -> str:
    lines = ["方法选择校验：%s" % (payload["research_question"] or "-"),
             "  结构状态：%s" % payload["status"],
             "  执行就绪：%s" % payload["execution_readiness"],
             "  决策就绪：%s｜独立复核：%s" % (
                 "READY" if payload.get("decision_ready") else "NOT_READY",
                 payload.get("independent_review"))]
    if (payload.get("decision_impact") == "high"
            and payload.get("independent_review") != "ACCEPTED"):
        lines.append("  注意：独立复核未完成，执行就绪不等于决策获批")
    independence = payload.get("independence") or {}
    if independence:
        lines.append("  复核角色：%s / %s｜组织关系：%s｜利益声明：%s" % (
            independence.get("reviewer_role"), independence.get("researcher_role"),
            independence.get("org_relation"), independence.get("conflict_statement")))
        lines.append("  复核材料：%s｜身份核验：未执行（具名声明）" % (
            "、".join(independence.get("access_scope") or [])))
    stages = payload.get("stages") or {}
    if stages:
        lines.append("  阶段：适用 %s｜启动条件 %s｜已观察 %s｜材料充分 %s｜决策交付 %s" % (
            stages.get("method_applicable"), stages.get("ready_to_execute"),
            stages.get("evidence_observed"), stages.get("evidence_sufficient"),
            stages.get("decision_delivered")))
    if payload["proposed_methods"]:
        lines.append("  提交方法：%s" % "、".join(payload["proposed_methods"]))
    if payload["default_methods"]:
        lines.append("  问题形态默认：%s（%s）" % ("、".join(payload["default_methods"]),
                                            payload["question_shape_label"]))
    reason_check = next((check for check in payload["checks"]
                         if check["check"] == "reason_recorded"), None)
    if reason_check and (reason_check["status"] != "PASS" or payload["reason"]):
        lines.append("  理由：%s" % (payload["reason"] or reason_check["detail"]))
    for row in payload["methods"]:
        lines.append("\n- %s %s [%s]" % (row["method_id"], row["name"], row["status"]))
        for check in row["checks"]:
            if check["status"] == "PASS" and check["check"] in ("method_known",):
                continue
            lines.append("    %-20s %-10s %s" % (check["check"], check["status"], check["detail"]))
        verification = row.get("verification") or _empty_verification()
        lines.append("    %-20s %-10s %s" % (
            "observed_execution", verification["status"], verification["detail"]))
        for stage_name, stage in (row.get("stages") or {}).items():
            lines.append("    %-20s %-10s %s" % (
                stage_name, stage.get("status"), stage.get("detail")))
        for group in ("material_refs", "execution_receipts"):
            for result in verification[group]:
                lines.append("      %-18s %-10s %s" % (
                    result["kind"], result["status"], result["detail"]))
        if row["conclusion_boundary"]:
            lines.append("    结论边界：不能支撑 %s" % "、".join(row["conclusion_boundary"]))
    if payload["unknown_methods"]:
        lines.append("\n未知方法 id：%s" % "、".join(payload["unknown_methods"]))
    if payload["unknown_alternates"]:
        lines.append("未知备选方法 id：%s" % "、".join(payload["unknown_alternates"]))
    lines.append("\n没判的：")
    for key, text in payload["not_checked"].items():
        lines.append("  %-14s %s" % (key, text))
    lines.append("\n边界：%s" % payload["boundary"])
    return "\n".join(lines)


def cli_method_check(args: Any) -> int:
    try:
        sufficiency = None
        units = getattr(args, "sufficiency_units", None)
        if units not in (None, ""):
            sufficiency = {
                "min_observed_units": int(units),
                "basis": getattr(args, "sufficiency_basis", "") or "caller_declared",
            }
        receipt_file = getattr(args, "independent_review", "")
        receipt = json.loads(Path(receipt_file).expanduser().read_text(encoding="utf-8")) if receipt_file else None
        payload = assess(getattr(args, "question", "") or "",
                         methods=getattr(args, "method", None) or [],
                         reason=getattr(args, "reason", "") or "",
                         have=getattr(args, "have", None) or [],
                         claims=getattr(args, "claim", None) or [],
                         alternates=getattr(args, "alternate", None) or [],
                         domain=getattr(args, "domain", "") or "",
                         stage=getattr(args, "stage", "") or "",
                         decision_impact=getattr(args, "decision_impact", "routine") or "routine",
                         material_refs=getattr(args, "material_ref", None) or [],
                         execution_receipts=getattr(args, "execution_receipt", None) or [],
                         sufficiency=sufficiency, independent_receipt=receipt)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(render(payload))
    # PASS/UNCHECKED 都算正常 exit：没通过不等于调用出错，调用方读 status。
    return 0 if payload["status"] != "FAIL" else 1
