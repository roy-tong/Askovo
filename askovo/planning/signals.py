"""Askovo package module: ``askovo.planning.signals``."""
from __future__ import annotations

from typing import Any
from collections import Counter
from pathlib import Path
import argparse
import csv
from datetime import datetime
import json
import sys
from datetime import timezone

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import sure_engine  # noqa: E402

from askovo.audit.models import _load_json, _load_jsonl
from askovo.audit.platform_config import _source_day
from askovo.planning.allocation import GROUNDING_PATHS


def _compute_signals(root: Path, study: dict[str, Any] | None) -> dict[str, Any]:
    evidence_path = root / "02-data" / "evidence.jsonl"
    records = _load_jsonl(evidence_path) if evidence_path.is_file() else []
    total = len(records)
    record_ids = [str(record.get("record_id", "")) for record in records]
    level_counts: Counter[str] = Counter()
    role_counts: Counter[str] = Counter()
    role_level: dict[str, Counter[str]] = {}
    family_counts: Counter[str] = Counter()
    source_refs: set[str] = set()
    hash_counts: Counter[str] = Counter()
    dates: list[str] = []
    month_counts: Counter[str] = Counter()
    for record in records:
        level = str(record.get("evidence_level", "unknown"))
        role = str(record.get("corpus_role", "unknown"))
        family = str(record.get("source_family", "unknown")).strip().lower() or "unknown"
        level_counts[level] += 1
        role_counts[role] += 1
        role_level.setdefault(role, Counter())[level] += 1
        family_counts[family] += 1
        source_ref = str(record.get("source_ref", ""))
        if source_ref:
            source_refs.add(source_ref)
        text_hash = str(record.get("normalized_text_hash", ""))
        if text_hash:
            hash_counts[text_hash] += 1
        day = _source_day(record.get("created_at", ""))
        if len(day) == 10 and day[:4].isdigit():
            dates.append(day)
            month_counts[day[:7]] += 1

    duplicate_records = sum(count - 1 for count in hash_counts.values() if count > 1)
    duplicate_rate = (duplicate_records / total) if total else 0.0
    dominant_family, dominant_family_count = (
        (family_counts.most_common(1)[0] if family_counts else ("", 0))
    )
    dominant_family_share = (dominant_family_count / total) if total else 0.0
    top_month, top_month_count = (month_counts.most_common(1)[0] if month_counts else ("", 0))

    problem_records = sum(level_counts[level] for level in ("E1", "E2"))
    solution_records = level_counts.get("E3", 0)
    commercial_records = sum(level_counts[level] for level in ("E4+", "E5"))
    counter_records = level_counts.get("E4-", 0)

    reconciliation = sure_engine.corpus_reconciliation(records)
    demand_by_unit: dict[str, dict[str, int]] = {}
    for record in records:
        if not sure_engine.observation_unit_demand_facing(record):
            continue
        unit = sure_engine.observation_unit_of(record)
        row = demand_by_unit.setdefault(
            unit, {"problem_E1_E2": 0, "solution_E3": 0,
                   "commercial_E4p_E5": 0, "counter_E4m": 0})
        level = str(record.get("evidence_level", "unknown"))
        if level in ("E1", "E2"):
            row["problem_E1_E2"] += 1
        elif level == "E3":
            row["solution_E3"] += 1
        elif level in ("E4+", "E5"):
            row["commercial_E4p_E5"] += 1
        elif level == "E4-":
            row["counter_E4m"] += 1

    gates = (study or {}).get("quality_gates", {})
    gate_report: dict[str, Any] = {}
    try:
        required_min = int(gates.get("min_evidence_records", 0))
    except (TypeError, ValueError):
        required_min = 0
    gate_report["min_evidence_records"] = {
        "required": required_min,
        "observed": total,
        "status": "pass" if total >= required_min else "fail",
    }
    try:
        max_family_share = float(gates.get("max_source_family_share", 1.0))
    except (TypeError, ValueError):
        max_family_share = 1.0
    gate_report["max_source_family_share"] = {
        "limit": max_family_share,
        "observed": round(dominant_family_share, 6),
        "status": "pass" if dominant_family_share <= max_family_share else "fail",
    }
    try:
        max_duplicate_rate = float(gates.get("max_normalized_duplicate_rate", 1.0))
    except (TypeError, ValueError):
        max_duplicate_rate = 1.0
    gate_report["max_normalized_duplicate_rate"] = {
        "limit": max_duplicate_rate,
        "observed": round(duplicate_rate, 6),
        "status": "pass" if duplicate_rate <= max_duplicate_rate else "fail",
    }
    required_roles = [str(role) for role in gates.get("required_corpus_roles", [])]
    gate_report["required_corpus_roles"] = {
        role: {
            "required": True,
            "observed": role_counts.get(role, 0),
            "status": "pass" if role_counts.get(role, 0) > 0 else "fail",
        }
        for role in required_roles
    }

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "record_count": total,
        "unique_record_ids": len(set(record_ids)),
        "normalized_duplicate_records": duplicate_records,
        "normalized_duplicate_rate": round(duplicate_rate, 6),
        "evidence_levels": dict(sorted(level_counts.items())),
        "corpus_roles": dict(sorted(role_counts.items())),
        "role_level_matrix": {
            role: dict(sorted(counter.items())) for role, counter in sorted(role_level.items())
        },
        "source_families": dict(sorted(family_counts.items())),
        "dominant_source_family": dominant_family,
        "dominant_source_family_share": round(dominant_family_share, 6),
        "unique_source_refs": len(source_refs),
        "time_range": {
            "earliest": min(dates) if dates else None,
            "latest": max(dates) if dates else None,
            "span_days": (
                (
                    datetime.fromisoformat(max(dates)) - datetime.fromisoformat(min(dates))
                ).days
                if dates
                else None
            ),
            "top_month": top_month or None,
            "top_month_share": round(top_month_count / len(dates), 6) if dates else None,
        },
        "chain_readiness": {
            "problem_E1_E2": problem_records,
            "problem_E1_E2_scope": "raw_all_observation_units",
            "problem_E1_E2_is_demand_evidence": bool(
                reconciliation["merge_allowed"]
                and reconciliation["excluded_non_demand_records"] == 0),
            "solution_E3": solution_records,
            "commercial_E4p_E5": commercial_records,
            "counter_E4m": counter_records,
            "merge_allowed": reconciliation["merge_allowed"],
            "demand_by_observation_unit": demand_by_unit,
            "demand_note": (
                "需求证据按观察单元分别阅读；只有单一观察单元时才给出 demand 合计。"
                "leads 与评测会话默认不是需求证据。"
            ),
            "demand_problem_E1_E2": (
                sum(row["problem_E1_E2"] for row in demand_by_unit.values())
                if reconciliation["merge_allowed"] else None
            ),
        },
        "corpus_reconciliation": reconciliation,
        "gates": gate_report,
        "meaning": (
            "Deterministic corpus signals only. They do not extract scenes, quantify demand, "
            "or replace evidence coding and demand judgments."
        ),
    }


def command_signals(args: argparse.Namespace) -> int:
    root = Path(args.study_dir).resolve()
    study_path = root / "study.json"
    study = None
    if study_path.is_file():
        try:
            study = _load_json(study_path)
        except (OSError, json.JSONDecodeError):
            study = None
    try:
        signals = _compute_signals(root, study if isinstance(study, dict) else None)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"cannot compute signals: {exc}", file=sys.stderr)
        return 2
    output = root / "04-findings" / "signals.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(signals, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    payload = dict(signals)
    payload["signals_file"] = str(output)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def command_lexicon(args: argparse.Namespace) -> int:
    root = Path(args.study_dir).resolve()
    lexicon_path = root / "01-sources" / "lexicon.csv"
    if not lexicon_path.is_file():
        print(
            f"missing {lexicon_path}; run plan --mode unnamed-experience and ground the lexicon first",
            file=sys.stderr,
        )
        return 2
    with lexicon_path.open(encoding="utf-8-sig", newline="") as handle:
        lexicon_rows = list(csv.DictReader(handle))
    valid_rows = [
        row
        for row in lexicon_rows
        if str(row.get("term", "")).strip() and str(row.get("grounding_path", "")).strip()
    ]

    evidence_path = root / "02-data" / "evidence.jsonl"
    records: list[dict[str, Any]] = []
    if evidence_path.is_file():
        try:
            records = _load_jsonl(evidence_path)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            print(f"cannot read evidence corpus: {exc}", file=sys.stderr)
            return 2

    term_stats: dict[str, dict[str, Any]] = {}
    path_counts: Counter[str] = Counter()
    path_level_counts: dict[str, Counter[str]] = {}
    for row in valid_rows:
        term = str(row["term"]).strip()
        path = str(row["grounding_path"]).strip()
        term_stats[term] = {
            "grounding_path": path,
            "term_type": str(row.get("term_type", "")).strip(),
            "status": str(row.get("status", "candidate")).strip() or "candidate",
            "records": 0,
            "levels": {},
            "corpus_roles": {},
            "acceptance_share": None,
        }
    for record in records:
        record_path = str(record.get("grounding_path", "")).strip()
        if record_path:
            path_counts[record_path] += 1
            path_level_counts.setdefault(record_path, Counter())[
                str(record.get("evidence_level", "unknown"))
            ] += 1
        terms = record.get("lexicon_terms", [])
        if not isinstance(terms, list):
            continue
        level = str(record.get("evidence_level", "unknown"))
        role = str(record.get("corpus_role", "unknown"))
        for raw_term in terms:
            term = str(raw_term).strip()
            if term not in term_stats:
                continue
            stats = term_stats[term]
            stats["records"] += 1
            levels = stats["levels"]
            levels[level] = str(int(levels.get(level, 0)) + 1)
            roles = stats["corpus_roles"]
            roles[role] = str(int(roles.get(role, 0)) + 1)
    for term, stats in term_stats.items():
        if stats["records"]:
            positive = sum(
                int(count) for level, count in stats["levels"].items() if level in {"E3", "E4+", "E5"}
            )
            stats["acceptance_share"] = round(positive / stats["records"], 6)
        stats["levels"] = dict(sorted(stats["levels"].items()))
        stats["corpus_roles"] = dict(sorted(stats["corpus_roles"].items()))

    zero_yield = sorted(
        term for term, stats in term_stats.items() if stats["records"] == 0
    )
    insufficient_terms: list[str] = []
    if args.min_per_term is not None:
        insufficient_terms = sorted(
            term
            for term, stats in term_stats.items()
            if stats["records"] < args.min_per_term
        )
    sufficiency = {
        "min_per_term": args.min_per_term,
        "status": (
            "not_evaluated"
            if args.min_per_term is None
            else ("sufficient" if not insufficient_terms else "insufficient")
        ),
        "insufficient_terms": insufficient_terms,
        "meaning": (
            "Sufficiency compares graded corpus yield per lexicon term against the "
            "configured minimum. Insufficiency means collect through the planned "
            "routes; it never means loosen the gate or substitute a blocked connector."
        ),
    }
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "lexicon_terms": len(valid_rows),
        "evidence_records": len(records),
        "terms": term_stats,
        "grounding_path_yield": {
            path: {
                "lexicon_terms": sum(
                    1 for row in valid_rows if str(row["grounding_path"]).strip() == path
                ),
                "evidence_records": path_counts.get(path, 0),
                "levels": dict(sorted(path_level_counts.get(path, Counter()).items())),
            }
            for path in sorted(GROUNDING_PATHS)
        },
        "demand_fossil_records": path_counts.get("substitute_behavior", 0),
        "zero_yield_terms": zero_yield,
        "sufficiency": sufficiency,
        "claim_boundary": (
            "Proto-word clusters are E1 discovery signals; substitute behaviors are E2 "
            "demand fossils; dimension white space and literature anchors are E0 context. "
            "None of them alone proves acceptance of a specific solution."
        ),
    }
    output = root / "04-findings" / "lexicon-yield.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    result = dict(payload)
    result["lexicon_yield_file"] = str(output)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if sufficiency["status"] == "insufficient":
        return 1
    return 0
