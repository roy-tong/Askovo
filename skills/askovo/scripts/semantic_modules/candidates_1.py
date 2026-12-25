from __future__ import annotations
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

def validate_candidate(candidate: Dict[str, Any], records: Dict[str, Dict[str, Any]], index: int=0) -> List[str]:
    path = 'candidates[%d]' % index
    errors: List[str] = []
    if not isinstance(candidate, dict):
        return ['%s must be an object' % path]
    for forbidden in ('evidence_level', 'demand_claim', 'validated', 'product_reasoning'):
        if forbidden in candidate:
            errors.append('%s.%s is not allowed: the semantic layer never assigns evidence levels or conclusions' % (path, forbidden))
    candidate_id = str(candidate.get('candidate_id') or '')
    if not candidate_id:
        errors.append('%s.candidate_id must be a non-empty string' % path)
    elif not ID_RE.match(candidate_id):
        errors.append('%s.candidate_id must contain only letters, digits, . _ ~ and -' % path)
    kind = candidate.get('kind')
    if kind not in KINDS:
        errors.append('%s.kind must be one of: %s' % (path, ', '.join(KINDS)))
    statement = str(candidate.get('statement') or '').strip()
    if len(statement) < MIN_STATEMENT_CHARS:
        errors.append('%s.statement must be at least %d characters' % (path, MIN_STATEMENT_CHARS))
    if str(candidate.get('status') or '') != STATUS:
        errors.append('%s.status must be %r' % (path, STATUS))
    refs = candidate.get('evidence_refs')
    if not isinstance(refs, list) or not refs:
        errors.append('%s.evidence_refs needs at least one record_id + quote' % path)
    else:
        if len(refs) > MAX_REFS_PER_CANDIDATE:
            errors.append('%s.evidence_refs has more than %d entries' % (path, MAX_REFS_PER_CANDIDATE))
        for (ref_index, ref) in enumerate(refs):
            ref_path = '%s.evidence_refs[%d]' % (path, ref_index)
            if not isinstance(ref, dict):
                errors.append('%s must be an object' % ref_path)
                continue
            rid = str(ref.get('record_id') or '').strip()
            quote = str(ref.get('quote') or '').strip()
            if not rid:
                errors.append('%s.record_id must be non-empty' % ref_path)
            elif rid not in records:
                errors.append('%s.record_id %r does not exist in this study' % (ref_path, rid))
            if len(quote) < MIN_QUOTE_CHARS:
                errors.append('%s.quote must be at least %d characters' % (ref_path, MIN_QUOTE_CHARS))
            elif rid in records and (not quote_matches(quote, record_text(records[rid]))):
                errors.append('%s.quote is not a substring of record %r' % (ref_path, rid))
    unknowns = candidate.get('unknowns')
    if not isinstance(unknowns, list) or not unknowns:
        errors.append('%s.unknowns must list what the records do not establish' % path)
    else:
        for (unknown_index, item) in enumerate(unknowns):
            if not str(item or '').strip():
                errors.append('%s.unknowns[%d] must be non-empty' % (path, unknown_index))
    return errors

def validate_candidate_document(document: Dict[str, Any], records: Dict[str, Dict[str, Any]], *, allow_stale_corpus: bool=False) -> List[str]:
    errors: List[str] = []
    if not isinstance(document, dict):
        return ['candidate document must be a JSON object']
    if document.get('schema') != SCHEMA:
        errors.append('schema must be %r' % SCHEMA)
    stale = _stale_corpus_message(document, records)
    if stale and (not allow_stale_corpus):
        errors.append(stale)
    for field in ('model', 'prompt_hash', 'input_hash', 'created_at'):
        if not str(document.get(field) or '').strip():
            errors.append('%s must be a non-empty string' % field)
    if document.get('generator') != GENERATOR:
        errors.append('generator must be %r' % GENERATOR)
    if str(document.get('status') or '') != STATUS:
        errors.append('status must be %r; candidates are never validated automatically' % STATUS)
    candidates = document.get('candidates')
    if not isinstance(candidates, list):
        return errors + ['candidates must be a list']
    seen_ids: set = set()
    seen_keys: set = set()
    for (index, candidate) in enumerate(candidates):
        errors.extend(validate_candidate(candidate, records, index))
        if not isinstance(candidate, dict):
            continue
        candidate_id = str(candidate.get('candidate_id') or '')
        if candidate_id:
            if candidate_id in seen_ids:
                errors.append('candidate_id %r is duplicated' % candidate_id)
            seen_ids.add(candidate_id)
        key = (str(candidate.get('kind') or ''), _normalize_key(candidate.get('statement')))
        if key in seen_keys:
            errors.append('duplicate candidate statement: %r' % candidate.get('statement'))
        seen_keys.add(key)
    return errors

def _normalize_candidate(raw: Dict[str, Any], records: Dict[str, Dict[str, Any]], batch_index: int) -> Dict[str, Any]:
    refs: List[Dict[str, Any]] = []
    seen_refs: set = set()
    for ref in raw.get('evidence_refs') or []:
        if not isinstance(ref, dict):
            continue
        rid = str(ref.get('record_id') or '').strip()
        quote = str(ref.get('quote') or '').strip()
        key = (rid, _collapse(quote))
        if key in seen_refs:
            continue
        seen_refs.add(key)
        record = records.get(rid) or {}
        refs.append({'record_id': rid, 'quote': quote, 'platform': record_platform(record) if record else 'unknown', 'evidence_level': record_level(record) if record else 'unclassified'})
    return {'candidate_id': _safe_id(raw.get('candidate_id')) or 'candidate', 'kind': str(raw.get('kind') or '').strip(), 'statement': str(raw.get('statement') or '').strip(), 'evidence_refs': refs[:MAX_REFS_PER_CANDIDATE], 'unknowns': _text_list(raw.get('unknowns')), 'status': STATUS, 'batches': [batch_index]}

def _merge_candidate(target: Dict[str, Any], incoming: Dict[str, Any]) -> None:
    seen = {(ref['record_id'], _collapse(ref['quote'])) for ref in target['evidence_refs']}
    for ref in incoming['evidence_refs']:
        key = (ref['record_id'], _collapse(ref['quote']))
        if key not in seen and len(target['evidence_refs']) < MAX_REFS_PER_CANDIDATE:
            target['evidence_refs'].append(ref)
            seen.add(key)
    known = {_normalize_key(item) for item in target['unknowns']}
    for item in incoming['unknowns']:
        if _normalize_key(item) not in known:
            target['unknowns'].append(item)
            known.add(_normalize_key(item))
    target.setdefault('batches', []).extend((item for item in incoming.get('batches') or [] if item not in target.get('batches', [])))

def parse_candidates(payload: Any, records: Dict[str, Dict[str, Any]], *, batch_index: int, renamed: Optional[List[Dict[str, Any]]]=None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Validate one model response; nothing invalid reaches the candidate store."""
    if not isinstance(payload, dict):
        raise SemanticError('model response must be a JSON object', 'INVALID_RESPONSE')
    if payload.get('schema') not in (None, SCHEMA):
        raise SemanticError('model response schema must be %r' % SCHEMA, 'INVALID_RESPONSE')
    raw_candidates = payload.get('candidates')
    if not isinstance(raw_candidates, list):
        raise SemanticError('model response must contain a candidates list', 'INVALID_RESPONSE')
    accepted: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    by_id: Dict[str, Dict[str, Any]] = {}
    for (index, raw) in enumerate(raw_candidates):
        if not isinstance(raw, dict):
            rejected.append({'index': index, 'reason': 'candidate must be an object'})
            continue
        forbidden = [key for key in ('evidence_level', 'demand_claim', 'validated', 'product_reasoning') if key in raw]
        if forbidden:
            rejected.append({'index': index, 'candidate_id': raw.get('candidate_id'), 'reason': 'model attempted to assign %s; the semantic layer never sets evidence levels or conclusions' % ', '.join(forbidden)})
            continue
        declared_status = str(raw.get('status') or '').strip()
        if declared_status != STATUS:
            rejected.append({'index': index, 'candidate_id': raw.get('candidate_id'), 'reason': 'candidate status must be declared as %r; got %r' % (STATUS, declared_status or 'missing')})
            continue
        candidate = _normalize_candidate(raw, records, batch_index)
        errors = validate_candidate(candidate, records, index)
        if errors:
            rejected.append({'index': index, 'candidate_id': candidate.get('candidate_id'), 'statement': candidate.get('statement'), 'reason': '; '.join(errors)})
            continue
        key = (candidate['kind'], _normalize_key(candidate['statement']))
        if key in by_key:
            _merge_candidate(by_key[key], candidate)
            continue
        existing = by_id.get(candidate['candidate_id'])
        if existing is not None and _normalize_key(existing['statement']) != _normalize_key(candidate['statement']):
            renamed_id = '%s~%s' % (candidate['candidate_id'][:68], hashlib.sha256(_canonical(candidate).encode('utf-8')).hexdigest()[:8])
            if renamed is not None:
                renamed.append({'from': candidate['candidate_id'], 'to': renamed_id})
            candidate['candidate_id'] = renamed_id
        by_key[key] = candidate
        by_id[candidate['candidate_id']] = candidate
        accepted.append(candidate)
    return (accepted, rejected)

def merge_candidates(candidates: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    merged: Dict[Tuple[str, str], Dict[str, Any]] = {}
    by_id: Dict[str, Dict[str, Any]] = {}
    for candidate in candidates:
        key = (candidate['kind'], _normalize_key(candidate['statement']))
        if key in merged:
            _merge_candidate(merged[key], candidate)
            continue
        candidate_id = candidate['candidate_id']
        if candidate_id in by_id:
            candidate['candidate_id'] = '%s~%s' % (candidate_id[:68], hashlib.sha256(_canonical(candidate).encode('utf-8')).hexdigest()[:8])
        by_id[candidate['candidate_id']] = candidate
        merged[key] = candidate
    return sorted(merged.values(), key=lambda item: (item['kind'], item['candidate_id']))

def keyword_scores(records: Sequence[Dict[str, Any]], question: str, text_of: Callable[[Dict[str, Any]], str]) -> Dict[str, int]:
    terms = _question_terms(question)
    scores: Dict[str, int] = {}
    for record in records:
        text = text_of(record).casefold()
        scores[record_id(record)] = sum((1 for term in terms if term in text))
    return scores

def embedding_scores(records: Sequence[Dict[str, Any]], question: str, text_of: Callable[[Dict[str, Any]], str], *, study_dir: Path, allow_external: bool) -> Dict[str, float]:
    config = _embedding_config()
    if config is None:
        raise SemanticUnavailable('no ASKOVO_EMBED_BASE / ASKOVO_EMBED_MODEL configured', 'INPUT_REQUIRED')
    _require_transport_allowed(config['base'], allow_external)
    cache = _load_embedding_cache(study_dir)
    model = config['model']
    model_cache = cache.get(model) if isinstance(cache.get(model), dict) else {}
    texts = [text_of(record)[:2000] for record in records]
    keys = [_sha(text) for text in texts]
    missing = [(key, text) for (key, text) in zip(keys, texts) if key not in model_cache]
    if missing or 'query:' + _sha(question) not in model_cache:
        inputs = [text for (_, text) in missing] + ['query:' + question]
        vectors = _embed(inputs, config)
        if len(vectors) != len(inputs):
            raise SemanticUnavailable('embedding response length mismatch', 'INVALID_RESPONSE')
        for ((key, _), vector) in zip(missing, vectors):
            model_cache[key] = vector
        model_cache['query:' + _sha(question)] = vectors[-1]
        cache[model] = model_cache
        _save_embedding_cache(study_dir, cache)
    query = model_cache['query:' + _sha(question)]
    scores: Dict[str, float] = {}
    for (record, key) in zip(records, keys):
        vector = model_cache.get(key)
        if isinstance(vector, list):
            scores[record_id(record)] = _cosine(query, vector)
    return scores

def offline_candidates(records: Sequence[Dict[str, Any]], question: str) -> Dict[str, Any]:
    """Deterministic stand-in for a model: co-occurrence themes + marker sentences."""
    usable = [record for record in records if len(record_text(record)) >= MIN_QUOTE_CHARS]
    term_sets: Dict[str, set] = {}
    for record in usable:
        term_sets[record_id(record)] = {term for term in set(_terms(record_text(record))) if len(term) >= 2}
    document_frequency: Dict[str, int] = {}
    for terms in term_sets.values():
        for term in terms:
            document_frequency[term] = document_frequency.get(term, 0) + 1
    total = len(usable)
    candidates: List[Dict[str, Any]] = []
    counter = 0
    if total >= 2:
        frequent = [term for (term, count) in document_frequency.items() if 2 <= count <= max(2, int(total * 0.8))]
        frequent.sort(key=lambda term: (-document_frequency[term], term))
        frequent = frequent[:24]
        adjacency: Dict[str, set] = {term: set() for term in frequent}
        for terms in term_sets.values():
            common = sorted(terms.intersection(frequent))
            for (index, left) in enumerate(common):
                for right in common[index + 1:]:
                    adjacency[left].add(right)
                    adjacency[right].add(left)
        visited: set = set()
        for term in frequent:
            if term in visited:
                continue
            stack = [term]
            component: set = set()
            while stack:
                current = stack.pop()
                if current in visited:
                    continue
                visited.add(current)
                component.add(current)
                stack.extend(sorted(adjacency[current] - visited))
            members = [record for record in usable if term_sets[record_id(record)].intersection(component)]
            if len(members) < 2:
                continue
            counter += 1
            topics = sorted(component, key=lambda item: (-document_frequency[item], item))[:4]
            refs = []
            for record in members[:3]:
                text = record_text(record)
                refs.append({'record_id': record_id(record), 'quote': text[:160]})
            candidates.append({'candidate_id': 'offline-theme-%d' % counter, 'kind': 'theme', 'statement': '候选主题：%s（共现聚合，需人工命名与复核）' % ' / '.join(topics), 'evidence_refs': refs, 'unknowns': ['共现只说明词一起出现，不说明因果或总体比例', '缺少未发言人群和反例语料'], 'status': STATUS})
            if counter >= 6:
                break
    mechanism_count = 0
    contrast_count = 0
    for record in usable:
        text = record_text(record)
        for sentence in re.split('[。！？；\\n.!?;]+', text):
            excerpt = sentence.strip()
            if len(excerpt) < MIN_STATEMENT_CHARS:
                continue
            if _MECHANISM_RE.search(excerpt) and mechanism_count < 6:
                mechanism_count += 1
                candidates.append({'candidate_id': 'offline-mechanism-%d' % mechanism_count, 'kind': 'mechanism', 'statement': '候选机制：' + excerpt[:120], 'evidence_refs': [{'record_id': record_id(record), 'quote': excerpt}], 'unknowns': ['因果词只说明叙述顺序，不等于验证过的因果关系', '需要对照、时间序列或干预证据'], 'status': STATUS})
            elif _CONTRAST_RE.search(excerpt) and contrast_count < 6:
                contrast_count += 1
                candidates.append({'candidate_id': 'offline-counterexample-%d' % contrast_count, 'kind': 'counterexample', 'statement': '候选反例：' + excerpt[:120], 'evidence_refs': [{'record_id': record_id(record), 'quote': excerpt}], 'unknowns': ['单条反例不能否定主题，需要确认场景与人群', '需要确认是否与主题共享同一 context_key'], 'status': STATUS})
    return {'schema': SCHEMA, 'candidates': candidates}

def critique_candidate(candidate: Dict[str, Any], pool: Sequence[Dict[str, Any]], records: Dict[str, Dict[str, Any]], text_of: Callable[[Dict[str, Any]], str], provider: Optional[Any]) -> Dict[str, Any]:
    result = deterministic_critique(candidate, pool, text_of)
    result['llm_error'] = ''
    if provider is None or getattr(provider, 'kind', '') == 'offline':
        return result
    messages = build_critic_messages(candidate, records, pool, text_of)
    try:
        payload = _extract_json(provider.complete(messages))
    except (SemanticError, json.JSONDecodeError) as exc:
        result['llm_error'] = str(exc)
        result['status'] = 'deterministic_only'
        return result
    if not isinstance(payload, dict):
        result['llm_error'] = 'critic response is not an object'
        result['status'] = 'deterministic_only'
        return result
    invalid: List[Dict[str, Any]] = []
    counterexamples = _validate_counterexamples(payload.get('counterexamples'), records, invalid)
    seen = {(item['record_id'], _collapse(item['quote'])) for item in result['counterexamples']}
    for item in counterexamples:
        key = (item['record_id'], _collapse(item['quote']))
        if key not in seen and len(result['counterexamples']) < 8:
            result['counterexamples'].append(item)
            seen.add(key)
    for field in ('coverage_gaps', 'alternative_explanations', 'needs_more_evidence'):
        additions = _text_list(payload.get(field))
        known = {_normalize_key(item) for item in result[field]}
        for item in additions:
            if _normalize_key(item) not in known:
                result[field].append(item)
                known.add(_normalize_key(item))
    result['invalid_refs'] = invalid
    result['status'] = 'model+deterministic' if not invalid else 'model+deterministic+rejected_refs'
    return result

def load_candidates(study_dir: Path) -> Dict[str, Any]:
    path = Path(study_dir).resolve() / CANDIDATES_REL
    if not path.is_file():
        raise SemanticError('no semantic candidates: run `askovo analyze STUDY --semantic` first', 'INPUT_REQUIRED')
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise SemanticError('cannot read semantic candidates: %s' % exc, 'INTERNAL_ERROR') from exc
    if not isinstance(document, dict):
        raise SemanticError('semantic candidate file is not an object', 'INTERNAL_ERROR')
    return document

def load_reviews(study_dir: Path) -> List[Dict[str, Any]]:
    try:
        return write_integrity.read_jsonl(Path(study_dir).resolve() / REVIEWS_REL, missing_ok=True, label='semantic review log')
    except (write_integrity.IntegrityError, OSError) as exc:
        raise SemanticError('semantic review log is unreadable: %s' % exc, 'INTERNAL_ERROR') from exc

def review_state(reviews: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    latest: Dict[str, Dict[str, Any]] = {}
    for review in reviews:
        candidate_id = str(review.get('candidate_id') or '')
        if candidate_id:
            latest[candidate_id] = review
    return latest
