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

def host_request(study_dir: Path, records: Sequence[Dict[str, Any]], *, question: str='', max_records: int=120, retrieval: str='auto', text_of: Callable[[Dict[str, Any]], str]=_LAZY_DEFAULT) -> Dict[str, Any]:
    """Write a host-agent task instead of calling a model endpoint."""
    if text_of is _LAZY_DEFAULT:
        text_of = record_text
    study_dir = Path(study_dir).resolve()
    (selected, selection) = select_records(records, question, text_of, max_records=max_records, retrieval=retrieval, study_dir=study_dir, allow_external=False)
    selection.update(selection_summary(selected))
    snapshot = corpus_snapshot(records)
    record_ids = [record_id(record) for record in selected]
    request = {'schema': HOST_REQUEST_SCHEMA, 'created_at': _now(), 'nonce': uuid.uuid4().hex, 'study_id': study_dir.name, 'question': question, 'producer_id': 'host-agent', 'corpus_snapshot': snapshot, 'input_hash': _sha(_canonical({'question': question, 'record_ids': record_ids})), 'prompt_hash': _sha('askovo.host-semantic/1'), 'selection': selection, 'records': [{'record_id': record_id(record), 'platform': record_platform(record), 'evidence_level': record_level(record), 'text': text_of(record)} for record in selected], 'limits': {'max_candidates': 40, 'max_refs_per_candidate': MAX_REFS_PER_CANDIDATE, 'min_statement_chars': MIN_STATEMENT_CHARS}, 'response_schema': {'schema': HOST_RESPONSE_SCHEMA, 'nonce': '<copy from request>', 'producer_id': '<host name>', 'single_agent': False, 'candidates': [{'kind': 'theme|mechanism|counterexample', 'statement': '...', 'evidence_refs': [{'record_id': 'R01', 'quote': 'exact substring'}], 'unknowns': ['...']}]}, 'boundary': BOUNDARY}
    repository = study_context.StudyRepository(study_dir)
    try:
        repository.atomic_write_text(HOST_REQUEST_REL, json.dumps(request, ensure_ascii=False, indent=2) + '\n')
    except (write_integrity.IntegrityError, OSError) as exc:
        raise SemanticError('cannot write host semantic request: %s' % exc, 'INTERNAL_ERROR') from exc
    report = {'schema': REPORT_SCHEMA, 'generated_at': _now(), 'status': 'host_requested', 'provider': {'kind': 'host', 'model': 'host-agent', 'external': False}, 'privacy': {'external': False, 'authorized': True}, 'question': question, 'records_total': len(records), 'selected': len(selected), 'selection': selection, 'request_path': str(study_dir / HOST_REQUEST_REL), 'nonce': request['nonce'], 'next': '让宿主 Agent 读取 %s，写回一个 %s 文件，然后运行 `askovo semantic import STUDY --file RESPONSE --by NAME`.' % (HOST_REQUEST_REL, HOST_RESPONSE_SCHEMA), 'boundary': BOUNDARY}
    _write_report(study_dir, report)
    return report

def import_host_response(study_dir: Path, response: Dict[str, Any], *, by: str) -> Dict[str, Any]:
    """Validate a host response; candidate ids and hashes are generated here."""
    study_dir = Path(study_dir).resolve()
    by = str(by or '').strip()
    if not by:
        raise SemanticError('a named reviewer is required to import a host response', 'INPUT_REQUIRED')
    request_path = study_dir / HOST_REQUEST_REL
    if not request_path.is_file():
        raise SemanticError('no host request; run `askovo analyze STUDY --semantic --semantic-provider host` first', 'INPUT_REQUIRED')
    try:
        request = json.loads(request_path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise SemanticError('host request is unreadable: %s' % exc, 'INTERNAL_ERROR') from exc
    if not isinstance(response, dict):
        raise SemanticError('host response must be a JSON object', 'INPUT_REQUIRED')
    if response.get('schema') != HOST_RESPONSE_SCHEMA:
        raise SemanticError('host response schema must be %r' % HOST_RESPONSE_SCHEMA, 'INPUT_REQUIRED')
    if str(response.get('nonce') or '') != str(request.get('nonce') or ''):
        raise SemanticError('host response nonce does not match the request', 'STALE_SOURCE')
    producer = str(response.get('producer_id') or '').strip()
    if not producer:
        raise SemanticError('host response needs producer_id', 'INPUT_REQUIRED')
    records = records_by_id(load_records(study_dir))
    current = corpus_snapshot(list(records.values()))
    declared = request.get('corpus_snapshot') or {}
    if declared.get('records_sha256') != current['records_sha256'] or declared.get('record_count') != current['record_count']:
        raise SemanticError('corpus changed since the host request; rerun analyze --semantic --semantic-provider host', 'STALE_CORPUS')
    raw_candidates = response.get('candidates')
    if not isinstance(raw_candidates, list) or not raw_candidates:
        raise SemanticError('host response needs a non-empty candidates array', 'INPUT_REQUIRED')
    candidates = []
    seen_ids = set()
    for (index, raw) in enumerate(raw_candidates):
        label = 'candidates[%d]' % index
        if not isinstance(raw, dict):
            raise SemanticError(label + ' must be an object', 'INVALID_RESPONSE')
        for forbidden in ('evidence_level', 'demand_claim', 'validated', 'product_reasoning'):
            if forbidden in raw:
                raise SemanticError('%s.%s is not allowed' % (label, forbidden), 'INVALID_RESPONSE')
        kind = raw.get('kind')
        if kind not in KINDS:
            raise SemanticError(label + '.kind must be one of: %s' % ', '.join(KINDS), 'INVALID_RESPONSE')
        statement = str(raw.get('statement') or '').strip()
        if len(statement) < MIN_STATEMENT_CHARS:
            raise SemanticError(label + '.statement is too short', 'INVALID_RESPONSE')
        unknowns = raw.get('unknowns')
        if not isinstance(unknowns, list) or not unknowns or any((not str(item).strip() for item in unknowns)):
            raise SemanticError(label + '.unknowns must be a non-empty string array', 'INVALID_RESPONSE')
        refs = raw.get('evidence_refs')
        if not isinstance(refs, list) or not refs:
            raise SemanticError(label + '.evidence_refs needs at least one quote', 'INVALID_RESPONSE')
        if len(refs) > MAX_REFS_PER_CANDIDATE:
            raise SemanticError(label + '.evidence_refs exceeds the reference cap', 'INVALID_RESPONSE')
        normalized_refs = []
        for (ref_index, ref) in enumerate(refs):
            ref_label = '%s.evidence_refs[%d]' % (label, ref_index)
            if not isinstance(ref, dict):
                raise SemanticError(ref_label + ' must be an object', 'INVALID_RESPONSE')
            rid = str(ref.get('record_id') or '').strip()
            quote = str(ref.get('quote') or '').strip()
            if rid not in records:
                raise SemanticError('%s.record_id %r does not exist' % (ref_label, rid), 'INVALID_RESPONSE')
            if len(quote) < MIN_QUOTE_CHARS or not quote_matches(quote, record_text(records[rid])):
                raise SemanticError('%s.quote is not an exact substring of record %r' % (ref_label, rid), 'INVALID_RESPONSE')
            normalized_refs.append({'record_id': rid, 'quote': quote, 'platform': record_platform(records[rid]), 'evidence_level': record_level(records[rid])})
        candidate_id = _safe_id('host-' + _sha(statement + _canonical(normalized_refs))[:12])
        if candidate_id in seen_ids:
            candidate_id = _safe_id(candidate_id + '-' + str(index + 1))
        seen_ids.add(candidate_id)
        candidates.append({'candidate_id': candidate_id, 'kind': kind, 'statement': statement, 'evidence_refs': normalized_refs, 'unknowns': [str(item).strip() for item in unknowns], 'status': STATUS, 'model': 'host:' + producer, 'prompt_hash': request.get('prompt_hash') or '', 'input_hash': request.get('input_hash') or ''})
    selected_records = [records[rid] for rid in [row.get('record_id') for row in request.get('records') or []] if rid in records]
    critic_entries = {}
    for candidate in candidates:
        critique = deterministic_critique(candidate, selected_records or list(records.values()), record_text)
        critique['status'] = 'deterministic_only'
        critique['producer_id'] = 'askovo.deterministic-critic'
        critic_entries[candidate['candidate_id']] = critique
    critic = {'schema': CRITIC_SCHEMA, 'generated_at': _now(), 'status': 'deterministic_only', 'corpus_sha256': declared.get('records_sha256') or '', 'candidates': critic_entries, 'boundary': '宿主候选仍需对抗复核与具名人工审核；deterministic critic 只列反例与缺口。'}
    document = {'schema': SCHEMA, 'generator': GENERATOR, 'generator_version': GENERATOR_VERSION, 'origin': 'host', 'host_producer': producer, 'model': 'host:' + producer, 'prompt_hash': request.get('prompt_hash') or '', 'input_hash': request.get('input_hash') or '', 'created_at': _now(), 'question': request.get('question') or '', 'records': len(selected_records), 'corpus_snapshot': declared, 'single_agent': bool(response.get('single_agent')), 'status': 'unverified', 'candidates': candidates, 'boundary': BOUNDARY}
    errors = validate_candidate_document(document, records)
    if errors:
        raise SemanticError('imported candidate document failed validation: ' + '; '.join(errors[:5]), 'INVALID_RESPONSE')
    report = {'schema': REPORT_SCHEMA, 'generated_at': _now(), 'status': 'imported', 'provider': {'kind': 'host', 'model': 'host:' + producer, 'external': False}, 'privacy': {'external': False, 'authorized': True}, 'question': document['question'], 'records_total': len(records), 'selected': len(selected_records), 'candidates': len(candidates), 'producer_id': producer, 'single_agent': bool(response.get('single_agent')), 'imported_by': by, 'validation_errors': [], 'files': {'candidates': str(study_dir / CANDIDATES_REL), 'critic': str(study_dir / CRITIC_REL), 'markdown': str(study_dir / MARKDOWN_REL)}, 'next': '候选未验证：先读 critic，再运行 `askovo semantic review STUDY --candidate ID --decision accept|reject --reviewer NAME`。', 'boundary': BOUNDARY}
    _write_outputs(study_dir, document, critic, report)
    return report

def provider_info(provider: Any) -> Dict[str, Any]:
    if provider is None:
        return {'kind': 'none', 'model': '', 'external': False}
    return {'kind': provider.kind, 'model': provider.model, 'external': not provider.loopback}

def _open_model_request(request: urllib.request.Request):
    opener = urllib.request.build_opener(_RejectRedirects())
    return opener.open(request, timeout=_timeout())

def provider_from_environment(provider: str='auto', *, allow_external: bool=False) -> Tuple[Optional[Any], Dict[str, Any]]:
    requested = str(provider or 'auto').strip().lower()
    env_provider = os.environ.get('ASKOVO_SEMANTIC_PROVIDER', '').strip().lower()
    if requested == 'auto' and env_provider:
        requested = env_provider
    if requested == 'offline':
        instance = OfflineProvider()
        return (instance, {'requested': provider, 'reason': 'explicit offline stub'})
    base = os.environ.get('ASKOVO_LLM_BASE', '').strip()
    model = os.environ.get('ASKOVO_LLM_MODEL', '').strip()
    key = os.environ.get('ASKOVO_LLM_KEY', '').strip()
    if requested == 'openai':
        if not base or not model:
            raise SemanticUnavailable('provider=openai requires ASKOVO_LLM_BASE and ASKOVO_LLM_MODEL', 'INPUT_REQUIRED')
    elif not (base and model):
        return (None, {'requested': provider, 'reason': 'no ASKOVO_LLM_BASE / ASKOVO_LLM_MODEL configured'})
    _require_transport_allowed(base, allow_external)
    instance = OpenAICompatibleProvider(base, key, model)
    return (instance, {'requested': provider, 'reason': ''})
