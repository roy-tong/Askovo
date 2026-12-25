from __future__ import annotations
from dataclasses import MISSING as _LAZY_DEFAULT
import argparse
import contextlib
import hashlib
import io
import json
import math
import os
import re
import sys
import unicodedata
import uuid
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
import observation
import study_context
import write_integrity

def selection_summary(selected: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    platforms: Dict[str, int] = {}
    levels: Dict[str, int] = {}
    months: Dict[str, int] = {}
    for record in selected:
        platforms[record_platform(record)] = platforms.get(record_platform(record), 0) + 1
        levels[record_level(record)] = levels.get(record_level(record), 0) + 1
        month = _record_time(record)[:7]
        if month:
            months[month] = months.get(month, 0) + 1
    return {'platforms': dict(sorted(platforms.items())), 'evidence_levels': dict(sorted(levels.items())), 'months': dict(sorted(months.items())), 'note': '分层抽样按主题、平台、证据等级与月份轮转；不能说明总体比例，采样偏差需人工复核。'}

def run_semantic_analysis(study_dir: Path, records: Sequence[Dict[str, Any]], *, question: str='', provider: str='auto', allow_external: bool=False, max_records: int=120, batch_size: int=20, retrieval: str='auto', text_of: Callable[[Dict[str, Any]], str]=_LAZY_DEFAULT) -> Dict[str, Any]:
    if text_of is _LAZY_DEFAULT:
        text_of = record_text
    study_dir = Path(study_dir).resolve()
    if batch_size < 1:
        raise SemanticError('batch_size must be >= 1', 'INPUT_REQUIRED')
    if provider == 'host':
        return host_request(study_dir, records, question=question, max_records=max_records, retrieval=retrieval, text_of=text_of)
    (provider_instance, provider_meta) = provider_from_environment(provider, allow_external=allow_external)
    if provider_instance is None:
        report = {'schema': REPORT_SCHEMA, 'generated_at': _now(), 'status': 'skipped', 'reason': provider_meta.get('reason') or 'no semantic provider configured', 'provider': provider_info(None), 'privacy': {'external': False, 'authorized': False}, 'boundary': BOUNDARY}
        if not (study_dir / REPORT_REL).exists():
            _write_report(study_dir, report)
        return report
    (selected, selection) = select_records(records, question, text_of, max_records=max_records, retrieval=retrieval, study_dir=study_dir, allow_external=allow_external)
    selection.update(selection_summary(selected))
    by_id = records_by_id(selected)
    all_by_id = records_by_id(records)
    accepted_raw: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    renamed: List[Dict[str, Any]] = []
    batches: List[Dict[str, Any]] = []
    failures = 0
    for (batch_index, start) in enumerate(range(0, len(selected), batch_size), start=1):
        batch = selected[start:start + batch_size]
        (messages, prompt_hash) = build_batch_messages(question, batch, text_of)
        input_hash = _sha(_canonical([{'record_id': record_id(record), 'text': text_of(record)} for record in batch]))
        entry = {'index': batch_index, 'records': len(batch), 'input_hash': input_hash, 'prompt_hash': prompt_hash, 'accepted': 0, 'rejected': 0, 'error': '', 'response_hash': ''}
        try:
            raw = provider_instance.complete(messages)
            entry['response_hash'] = _sha(raw)
            payload = _extract_json(raw)
            (accepted, batch_rejected) = parse_candidates(payload, by_id, batch_index=batch_index, renamed=renamed)
            for candidate in accepted:
                candidate['model'] = provider_instance.model
                candidate['prompt_hash'] = prompt_hash
                candidate['input_hash'] = input_hash
            accepted_raw.extend(accepted)
            rejected.extend(({'batch': batch_index, **item} for item in batch_rejected))
            entry['accepted'] = len(accepted)
            entry['rejected'] = len(batch_rejected)
        except (SemanticError, json.JSONDecodeError) as exc:
            failures += 1
            entry['error'] = '%s: %s' % (type(exc).__name__, exc)
        batches.append(entry)
    candidates = merge_candidates(accepted_raw)
    if failures and (not candidates):
        status = 'failed'
    elif failures:
        status = 'partial'
    else:
        status = 'complete'
    if not selected:
        status = 'empty'
    critic_entries: Dict[str, Any] = {}
    critic_errors = 0
    for candidate in candidates:
        try:
            critique = critique_candidate(candidate, selected, all_by_id, text_of, provider_instance)
        except SemanticError as exc:
            critic_errors += 1
            critique = deterministic_critique(candidate, selected, text_of)
            critique['llm_error'] = str(exc)
            critique['status'] = 'deterministic_only'
        critic_entries[candidate['candidate_id']] = critique
    critic_status = 'deterministic_only'
    if any((item.get('status', '').startswith('model') for item in critic_entries.values())):
        critic_status = 'partial' if critic_errors else 'model+deterministic'
    snapshot = corpus_snapshot(records)
    critic = {'schema': CRITIC_SCHEMA, 'generated_at': _now(), 'status': critic_status, 'corpus_sha256': snapshot['records_sha256'], 'candidates': critic_entries, 'boundary': 'Critic 输出同样是候选：反例、覆盖缺口和替代解释都要人工判断；自动扫描不证明主题为假。'}
    document = {'schema': SCHEMA, 'generator': GENERATOR, 'generator_version': GENERATOR_VERSION, 'model': provider_instance.model, 'prompt_hash': _sha('|'.join((entry['prompt_hash'] for entry in batches))), 'input_hash': _sha('|'.join((entry['input_hash'] for entry in batches))), 'created_at': _now(), 'question': question, 'records': len(selected), 'corpus_snapshot': snapshot, 'status': 'unverified', 'candidates': candidates, 'boundary': BOUNDARY}
    errors = validate_candidate_document(document, all_by_id)
    report = {'schema': REPORT_SCHEMA, 'generated_at': _now(), 'status': status, 'provider': provider_info(provider_instance), 'privacy': {'external': not provider_instance.loopback, 'authorized': bool(allow_external) or provider_instance.loopback}, 'question': question, 'records_total': len(records), 'selected': len(selected), 'selection': selection, 'batches': batches, 'candidates': len(candidates), 'rejected': rejected, 'rejected_count': len(rejected), 'renamed_ids': renamed, 'critic': {'status': critic_status, 'errors': critic_errors}, 'operations': {'token_usage': dict(getattr(provider_instance, 'usage', None) or _empty_usage())}, 'validation_errors': errors, 'files': {'candidates': str(study_dir / CANDIDATES_REL), 'critic': str(study_dir / CRITIC_REL), 'markdown': str(study_dir / MARKDOWN_REL)}, 'next': '候选未验证：先读 critic，再运行 `askovo semantic review STUDY --candidate ID --decision accept|reject --reviewer NAME`。', 'boundary': BOUNDARY}
    if errors:
        report['status'] = 'failed'
        _write_report(study_dir, report)
        raise SemanticError('generated candidate document failed its own validation: ' + '; '.join(errors[:5]), 'INTERNAL_ERROR')
    _write_outputs(study_dir, document, critic, report)
    return report
