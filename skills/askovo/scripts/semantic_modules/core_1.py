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

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

def _sha(text: str) -> str:
    return 'sha256:' + hashlib.sha256(text.encode('utf-8')).hexdigest()

def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))

def record_text(record: Dict[str, Any]) -> str:
    """Same aliases as the deterministic analyzer, including evidence_basis."""
    return str(record.get('text') or record.get('text_excerpt') or record.get('body') or record.get('selftext') or record.get('content') or record.get('quote') or record.get('message') or record.get('comment') or record.get('evidence_basis') or '').strip()

def record_platform(record: Dict[str, Any]) -> str:
    return str(record.get('platform') or record.get('source_family') or 'unknown').strip() or 'unknown'

def record_level(record: Dict[str, Any]) -> str:
    return str(record.get('evidence_level') or 'unclassified').strip() or 'unclassified'

def record_id(record: Dict[str, Any]) -> str:
    return str(record.get('record_id') or '').strip()

def _normalize_key(text: str) -> str:
    normalized = unicodedata.normalize('NFKC', str(text or '')).casefold()
    normalized = re.sub('\\s+', ' ', normalized).strip()
    return normalized.strip('。．.!！?？;；:：,，、 ')

def _collapse(text: str) -> str:
    return re.sub('\\s+', ' ', str(text or '')).strip()

def quote_matches(quote: str, text: str) -> bool:
    """Literal substring, with a whitespace-collapsed fallback for wrapped text."""
    candidate = str(quote or '').strip()
    if not candidate:
        return False
    if candidate in str(text or ''):
        return True
    return _collapse(candidate) in _collapse(text)

def _safe_id(value: Any) -> str:
    text = re.sub('[^A-Za-z0-9._~-]+', '-', str(value or '').strip()).strip('-._~')
    return text[:80]

def _text_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item or '').strip()]

def records_by_id(records: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    indexed: Dict[str, Dict[str, Any]] = {}
    for record in records:
        rid = record_id(record)
        if not rid:
            continue
        if rid in indexed and indexed[rid] != record:
            raise SemanticError('record_id %r is ambiguous across platform/source records; the semantic layer requires globally unique record ids' % rid, 'INPUT_REQUIRED')
        indexed[rid] = record
    return indexed

def corpus_snapshot(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Bind the snapshot to text and metadata that changes its research meaning."""
    metadata_fields = ('source_url', 'source_ref', 'method', 'participant_id', 'participant_ref', 'user_id', 'subject_id', 'sample_frame', 'eligibility', 'eligible', 'research_ready', 'consent_state', 'context_key')
    items = []
    for record in records:
        rid = record_id(record)
        if not rid:
            continue
        metadata = {key: record.get(key) for key in metadata_fields if key in record}
        metadata.update({'platform': record_platform(record), 'evidence_level': record_level(record)})
        items.append({'record_id': rid, 'text_sha256': _sha(record_text(record)), 'research_metadata_sha256': _sha(_canonical(metadata))})
    items.sort(key=lambda row: row['record_id'])
    times = sorted((value for value in (_record_time(record) for record in records) if value))
    platforms = sorted({record_platform(record) for record in records if record_platform(record) not in ('', 'unknown')})
    return {'records_sha256': _sha(_canonical(items)), 'record_count': len(items), 'collected_from': times[0] if times else '', 'collected_to': times[-1] if times else '', 'collector_version': GENERATOR_VERSION, 'source_platforms': platforms, 'computed_at': _now()}

def _record_values(records) -> List[Dict[str, Any]]:
    if isinstance(records, dict):
        return list(records.values())
    return list(records)

def _stale_corpus_message(document: Dict[str, Any], records) -> str:
    declared = document.get('corpus_snapshot')
    if not isinstance(declared, dict):
        return ''
    current = corpus_snapshot(_record_values(records))
    if declared.get('records_sha256') != current['records_sha256'] or declared.get('record_count') != current['record_count']:
        return 'corpus changed since this candidate document was created: declared %s records, current %s records; rerun analyze --semantic or export with --against-snapshot <declared hash> for a historical export' % (declared.get('record_count'), current['record_count'])
    return ''

def _terms(text: str) -> List[str]:
    terms: List[str] = []
    for token in re.findall('[A-Za-z]{3,}|[\\u4e00-\\u9fff]+', str(text or '').casefold()):
        if token[0].isascii():
            if token not in STOPWORDS:
                terms.append(token)
        elif len(token) >= 2:
            terms.extend((token[i:i + 2] for i in range(len(token) - 1)))
    return terms

def _question_terms(question: str) -> List[str]:
    terms = _terms(question)
    return list(dict.fromkeys(terms))

def _embedding_config() -> Optional[Dict[str, str]]:
    base = os.environ.get('ASKOVO_EMBED_BASE', '').strip()
    model = os.environ.get('ASKOVO_EMBED_MODEL', '').strip()
    if not base or not model:
        return None
    return {'base': base, 'key': os.environ.get('ASKOVO_EMBED_KEY', '').strip(), 'model': model}

def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if not left or len(left) != len(right):
        return 0.0
    dot = sum((a * b for (a, b) in zip(left, right)))
    left_norm = math.sqrt(sum((a * a for a in left)))
    right_norm = math.sqrt(sum((b * b for b in right)))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)

def _embed(inputs: Sequence[str], config: Dict[str, str]) -> List[List[float]]:
    url = _endpoint_url(config['base'], 'embeddings')
    body = json.dumps({'model': config['model'], 'input': list(inputs)}).encode('utf-8')
    headers = {'Content-Type': 'application/json'}
    if config.get('key'):
        headers['Authorization'] = 'Bearer ' + config['key']
    request = urllib.request.Request(url, data=body, headers=headers, method='POST')
    try:
        with _open_model_request(request) as response:
            payload = json.loads(response.read().decode('utf-8'))
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        raise SemanticUnavailable('embedding request failed: %s' % exc, 'PROVIDER_ERROR') from exc
    data = payload.get('data') if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise SemanticUnavailable('embedding response has no data list', 'INVALID_RESPONSE')
    ordered = sorted(data, key=lambda item: int(item.get('index', 0)) if isinstance(item, dict) else 0)
    vectors: List[List[float]] = []
    for item in ordered:
        vector = item.get('embedding') if isinstance(item, dict) else None
        if not isinstance(vector, list) or not all((isinstance(value, (int, float)) for value in vector)):
            raise SemanticUnavailable('embedding response contains an invalid vector', 'INVALID_RESPONSE')
        vectors.append([float(value) for value in vector])
    return vectors

def select_records(records: Sequence[Dict[str, Any]], question: str, text_of: Callable[[Dict[str, Any]], str], *, max_records: int, retrieval: str, study_dir: Path, allow_external: bool) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    usable = [record for record in records if len(text_of(record).strip()) >= MIN_RECORD_CHARS]
    filtered_short = len(records) - len(usable)
    limit = max(1, int(max_records))
    if not question:
        selected = _stratified(usable, limit, text_of)
        return (selected, {'strategy': 'stratified', 'relevance_used': 0, 'requested': retrieval, 'available': len(usable), 'filtered_short': filtered_short, 'selected': len(selected)})
    scores: Dict[str, float] = {}
    used = 'keyword'
    error = ''
    if retrieval in ('auto', 'embedding'):
        try:
            scores = embedding_scores(usable, question, text_of, study_dir=study_dir, allow_external=allow_external)
            used = 'embedding'
        except SemanticUnavailable as exc:
            error = str(exc)
            if retrieval == 'embedding':
                raise
    if not scores:
        scores = {rid: float(score) for (rid, score) in keyword_scores(usable, question, text_of).items()}
        used = 'keyword'
    ranked = sorted(usable, key=lambda record: (-scores.get(record_id(record), 0.0), record_id(record)))
    relevant = [record for record in ranked if scores.get(record_id(record), 0.0) > 0]
    budget = max(1, int(limit * 0.6)) if relevant else 0
    selected = relevant[:budget]
    selected_ids = {record_id(record) for record in selected}
    remaining = [record for record in _stratified(usable, limit, text_of) if record_id(record) not in selected_ids]
    selected.extend(remaining[:max(0, limit - len(selected))])
    selected_ids = {record_id(record) for record in selected}
    fill = [record for record in ranked if record_id(record) not in selected_ids]
    selected.extend(fill[:max(0, limit - len(selected))])
    return (selected, {'strategy': 'relevance+stratified', 'relevance_used': len([record for record in selected if scores.get(record_id(record), 0.0) > 0]), 'requested': retrieval, 'used': used, 'error': error, 'available': len(usable), 'filtered_short': filtered_short, 'selected': len(selected)})

def _record_time(record: Dict[str, Any]) -> str:
    return str(record.get('created_at') or record.get('published_at') or record.get('source_time') or record.get('created') or record.get('timestamp') or record.get('created_utc') or record.get('time') or record.get('published_time') or record.get('date_text') or record.get('collected_at') or '')

def _stratified(records: Sequence[Dict[str, Any]], limit: int, text_of: Callable[[Dict[str, Any]], str]) -> List[Dict[str, Any]]:
    document_frequency: Dict[str, int] = {}
    record_terms: Dict[str, set] = {}
    for record in records:
        terms = {term for term in _terms(text_of(record)) if len(term) >= 2}
        record_terms[record_id(record)] = terms
        for term in terms:
            document_frequency[term] = document_frequency.get(term, 0) + 1
    top_topics = [term for (term, _) in sorted(document_frequency.items(), key=lambda item: (-item[1], item[0]))[:8]]
    groups: Dict[Tuple[str, str, str, str], List[Dict[str, Any]]] = {}
    for record in records:
        terms = record_terms.get(record_id(record)) or set()
        topic = next((term for term in top_topics if term in terms), '')
        month = _record_time(record)[:7]
        key = (record_platform(record), record_level(record), month, topic)
        groups.setdefault(key, []).append(record)
    ordered = sorted(groups.values(), key=lambda items: (-len(items), record_platform(items[0]), record_level(items[0]), _record_time(items[0])[:7], record_id(items[0])))
    for items in ordered:
        items.sort(key=record_id)
    selected: List[Dict[str, Any]] = []
    index = 0
    while len(selected) < limit and any((index < len(items) for items in ordered)):
        for items in ordered:
            if index < len(items) and len(selected) < limit:
                selected.append(items[index])
        index += 1
    return selected

def _timeout() -> float:
    raw = os.environ.get('ASKOVO_LLM_TIMEOUT', '').strip()
    try:
        value = float(raw)
    except ValueError:
        return 60.0
    return max(1.0, min(600.0, value))

def _endpoint_url(base: str, suffix: str) -> str:
    trimmed = base.rstrip('/')
    if suffix == 'chat/completions' and trimmed.endswith('/chat/completions'):
        return trimmed
    return trimmed + '/' + suffix

def _is_loopback(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or '').strip().lower()
    return host in {'localhost', '127.0.0.1', '::1'} or host.startswith('127.')

def _require_transport_allowed(url: str, allow_external: bool) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ('http', 'https'):
        raise SemanticUnavailable('endpoint must use http or https', 'INPUT_REQUIRED')
    if not _is_loopback(url):
        if parsed.scheme != 'https':
            raise SemanticUnavailable('a remote endpoint must use https', 'EXTERNAL_NOT_AUTHORIZED')
        if not allow_external:
            raise SemanticUnavailable('remote endpoint requires explicit --allow-external: source text would leave this machine', 'EXTERNAL_NOT_AUTHORIZED', 'use a loopback model, or rerun with --allow-external after confirming the corpus may be sent')

def _empty_usage():
    return {'status': 'not_measured', 'prompt_tokens': None, 'completion_tokens': None, 'total_tokens': None}

def _record_usage(provider, payload):
    observed = payload.get('usage') if isinstance(payload, dict) else None
    if not isinstance(observed, dict):
        return
    for field in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
        value = observed.get(field)
        if type(value) is not int or value < 0:
            continue
        if provider.usage[field] is None:
            provider.usage[field] = 0
        provider.usage[field] += value
        provider.usage['status'] = 'observed'

def build_batch_messages(question: str, batch: Sequence[Dict[str, Any]], text_of: Callable[[Dict[str, Any]], str]) -> Tuple[List[Dict[str, str]], str]:
    payload = {'question': question or '', 'records': [{'record_id': record_id(record), 'platform': record_platform(record), 'evidence_level': record_level(record), 'text': text_of(record)[:1200]} for record in batch]}
    user = 'Extract candidate themes, mechanisms and counterexamples from these records.\nRECORDS_JSON: ' + json.dumps(payload, ensure_ascii=False, sort_keys=True)
    messages = [{'role': 'system', 'content': SYSTEM_PROMPT}, {'role': 'user', 'content': user}]
    return (messages, _sha(SYSTEM_PROMPT + '\n' + user))

def build_critic_messages(candidate: Dict[str, Any], records: Dict[str, Dict[str, Any]], pool: Sequence[Dict[str, Any]], text_of: Callable[[Dict[str, Any]], str]) -> List[Dict[str, str]]:
    cited = {ref['record_id'] for ref in candidate['evidence_refs']}
    uncited = [record for record in pool if record_id(record) not in cited][:24]
    payload = {'candidate': {'candidate_id': candidate['candidate_id'], 'kind': candidate['kind'], 'statement': candidate['statement'], 'evidence_refs': candidate['evidence_refs'], 'unknowns': candidate['unknowns']}, 'records': [{'record_id': record_id(record), 'platform': record_platform(record), 'evidence_level': record_level(record), 'text': text_of(record)[:1000]} for record in uncited]}
    user = 'Critique this candidate. Look for disconfirming records, coverage gaps, alternative explanations and missing evidence.\nRECORDS_JSON: ' + json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return [{'role': 'system', 'content': CRITIC_SYSTEM_PROMPT}, {'role': 'user', 'content': user}]

def _extract_json(text: str) -> Any:
    raw = str(text or '').strip()
    if raw.startswith('```'):
        raw = re.sub('^```[A-Za-z0-9_-]*\\s*', '', raw)
        raw = re.sub('\\s*```$', '', raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find('{')
        end = raw.rfind('}')
        if start >= 0 and end > start:
            return json.loads(raw[start:end + 1])
        raise
