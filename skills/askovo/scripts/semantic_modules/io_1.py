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

def load_records(study_dir: Path) -> List[Dict[str, Any]]:
    """Read normalized + evidence stores with the analyzer's dedup identity."""
    study_dir = Path(study_dir).resolve()
    records: List[Dict[str, Any]] = []
    for name in ('02-data/normalized.jsonl', '02-data/evidence.jsonl'):
        path = study_dir / name
        if not path.is_file():
            continue
        for line in path.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                records.append(item)
    seen_ids: set = set()
    seen_hashes: set = set()
    unique: List[Dict[str, Any]] = []
    for record in records:
        platform = record_platform(record)
        rid = record_id(record)
        text_hash = str(record.get('normalized_text_hash') or record.get('text_hash') or '')
        id_key = f'{platform}:{rid}'
        hash_key = f'{platform}:{text_hash}'
        if rid and id_key in seen_ids or (text_hash and hash_key in seen_hashes):
            continue
        if rid:
            seen_ids.add(id_key)
        if text_hash:
            seen_hashes.add(hash_key)
        unique.append(record)
    return unique

def _load_embedding_cache(study_dir: Path) -> Dict[str, Any]:
    path = study_dir / EMBED_CACHE_REL
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}

def _save_embedding_cache(study_dir: Path, cache: Dict[str, Any]) -> None:
    for (model, entries) in list(cache.items()):
        if isinstance(entries, dict) and len(entries) > 5000:
            kept = list(entries.items())[-5000:]
            cache[model] = dict(kept)
    repository = study_context.StudyRepository(study_dir)
    try:
        repository.atomic_write_text(EMBED_CACHE_REL, json.dumps(cache, ensure_ascii=False, indent=2) + '\n')
    except (write_integrity.IntegrityError, OSError):
        return

def _write_report(study_dir: Path, report: Dict[str, Any]) -> None:
    repository = study_context.StudyRepository(study_dir)
    try:
        repository.atomic_write_text(REPORT_REL, json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    except (write_integrity.IntegrityError, OSError) as exc:
        raise SemanticError('cannot write the semantic report: %s' % exc, 'INTERNAL_ERROR') from exc

def _write_outputs(study_dir: Path, document: Dict[str, Any], critic: Dict[str, Any], report: Dict[str, Any]) -> None:
    candidates_json = json.dumps(document, ensure_ascii=False, indent=2) + '\n'
    candidates_jsonl = ''.join((json.dumps(candidate, ensure_ascii=False, sort_keys=True) + '\n' for candidate in document['candidates']))
    critic_json = json.dumps(critic, ensure_ascii=False, indent=2) + '\n'
    report_json = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    markdown = render_markdown(document, critic, report)
    repository = study_context.StudyRepository(study_dir)
    try:
        with repository.transaction('semantic candidates') as txn:
            txn.add(CANDIDATES_REL, candidates_json)
            txn.add(CANDIDATES_JSONL_REL, candidates_jsonl)
            txn.add(CRITIC_REL, critic_json)
            txn.add(REPORT_REL, report_json)
            txn.add(MARKDOWN_REL, markdown)
            txn.commit()
    except (write_integrity.IntegrityError, OSError) as exc:
        raise SemanticError('cannot write semantic candidates: %s' % exc, 'INTERNAL_ERROR') from exc

def load_critic(study_dir: Path) -> Dict[str, Any]:
    path = Path(study_dir).resolve() / CRITIC_REL
    if not path.is_file():
        return {'schema': CRITIC_SCHEMA, 'status': 'missing', 'candidates': {}}
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return {'schema': CRITIC_SCHEMA, 'status': 'unreadable', 'candidates': {}}
    if not isinstance(payload, dict):
        return {'schema': CRITIC_SCHEMA, 'status': 'invalid', 'candidates': {}}
    payload.setdefault('candidates', {})
    return payload

def load_support(study_dir: Path) -> Dict[str, Any]:
    path = Path(study_dir).resolve() / SUPPORT_REL
    if not path.is_file():
        return {'schema': SUPPORT_SCHEMA, 'candidates': {}}
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise SemanticError('semantic support file is unreadable: %s' % exc, 'INTERNAL_ERROR') from exc
    if not isinstance(payload, dict):
        raise SemanticError('semantic support file is not an object', 'INTERNAL_ERROR')
    payload.setdefault('candidates', {})
    return payload

def export_observations(study_dir: Path, store_dir: Path, *, by: str, product: str='', region: str='', against_snapshot: str='') -> Dict[str, Any]:
    study_dir = Path(study_dir).resolve()
    store_dir = Path(store_dir)
    by = str(by or '').strip()
    if not by:
        raise SemanticError('a named reviewer is required for export', 'INPUT_REQUIRED')
    document = load_candidates(study_dir)
    records = records_by_id(load_records(study_dir))
    declared = document.get('corpus_snapshot') or {}
    current = corpus_snapshot(list(records.values()))
    historical = False
    if declared and declared.get('records_sha256') != current['records_sha256']:
        if str(against_snapshot or '') != str(declared.get('records_sha256') or ''):
            raise SemanticError('corpus changed since this candidate document was created; rerun analyze --semantic, or export with --against-snapshot %s for a clearly labelled historical export' % (declared.get('records_sha256') or '<missing>'), 'STALE_CORPUS')
        historical = True
    errors = validate_candidate_document(document, records, allow_stale_corpus=historical)
    if errors:
        raise SemanticError('candidate document is stale or invalid: ' + '; '.join(errors[:5]), 'STALE_SOURCE')
    corpus_binding = 'historical' if historical else 'current' if declared else 'legacy_unbound'
    critic = load_critic(study_dir)
    support_doc = load_support(study_dir)
    latest = review_state(load_reviews(study_dir))
    exported: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    blocked: List[Dict[str, Any]] = []

    def _skip(candidate_id: str, reason: str, *, neutral: bool=False) -> None:
        row = {'candidate_id': candidate_id, 'reason': reason}
        skipped.append(row)
        if not neutral:
            blocked.append(row)
    support_counts = {key: 0 for key in ('supported', 'partial', 'unsupported', 'contradicted', 'not_assessed')}
    support_warnings: List[Dict[str, Any]] = []
    product_name = str(product or '').strip() or _study_product(study_dir)
    for candidate in document.get('candidates') or []:
        candidate_id = candidate['candidate_id']
        review = latest.get(candidate_id) or {}
        current_hash = _sha(_canonical(candidate))
        if review.get('decision') != 'accept':
            _skip(candidate_id, 'no accepted named review', neutral=True)
            continue
        if review.get('candidate_hash') and review['candidate_hash'] != current_hash:
            _skip(candidate_id, 'review is stale for this candidate revision; review the current text again')
            continue
        if str(review.get('reviewer') or '') != by:
            _skip(candidate_id, 'accepted by a different reviewer (%s)' % review.get('reviewer'))
            continue
        critique = (critic.get('candidates') or {}).get(candidate_id) or {}
        if not critique:
            _skip(candidate_id, 'critic record missing; rerun analyze --semantic')
            continue
        if str(review.get('critic_hash') or '') != _sha(_canonical(critique)):
            _skip(candidate_id, 'stale critic revision; review the current critic again')
            continue
        support = support_for(document, candidate, critique, support_doc)
        support_status = (support or {}).get('entailment') or 'not_assessed'
        support_counts[support_status] += 1
        if support_status == 'not_assessed':
            _skip(candidate_id, 'support is not assessed; record a named support assessment')
            continue
        if support_status == 'contradicted':
            _skip(candidate_id, 'support is contradicted by the cited records')
            continue
        if support_status == 'unsupported' and (not (support or {}).get('override')):
            _skip(candidate_id, 'support is unsupported; a named override is required')
            continue
        if support_status == 'partial':
            support_warnings.append({'candidate_id': candidate_id, 'reason': 'support is partial', 'note': (support or {}).get('notes') or ''})
        needs = list(candidate.get('unknowns') or [])
        for item in critique.get('needs_more_evidence') or []:
            if item not in needs:
                needs.append(item)
        if not needs:
            _skip(candidate_id, 'no unknowns or missing evidence recorded')
            continue
        refs = candidate.get('evidence_refs') or []
        platforms = [ref.get('platform') or 'unknown' for ref in refs]
        platform = max(sorted(set(platforms)), key=platforms.count) if platforms else 'unknown'
        observation_id = _safe_id('semantic-' + candidate_id)
        if len(observation_id) > 80:
            observation_id = observation_id[:71] + '-' + hashlib.sha256(candidate_id.encode('utf-8')).hexdigest()[:8]
        observed_facts = [{'record_id': ref['record_id'], 'quote': ref['quote'], 'platform': ref.get('platform') or 'unknown', 'evidence_level': ref.get('evidence_level') or 'unclassified'} for ref in refs]
        doc = {'schema': observation.SCHEMA, 'source_kind': observation.COLLECTED_SOURCE_KIND, 'observation_id': observation_id, 'product': product_name, 'product_version': 'collected-corpus', 'account_permission': 'collected_source', 'platform': platform, 'region': str(region or '').strip() or 'unknown', 'tested_at': review.get('reviewed_at') or _now(), 'method': 'manual', 'inputs': [ref['record_id'] for ref in refs], 'observed': [ref['quote'] for ref in refs], 'claims': [{'claim_id': candidate_id, 'statement': candidate['statement'], 'observed_facts': observed_facts, 'inferred_rule': candidate['statement'], 'uncovered_conditions': needs, 'generalization': 'repeated' if len({ref['record_id'] for ref in refs}) >= 2 else 'single_case', 'repeat_count': len({ref['record_id'] for ref in refs}), 'evidence_level': observation.OBSERVATION_LEVEL, 'basis': observation.COLLECTED_BASIS}], 'reviewed_by': by, 'reviewed_at': review.get('reviewed_at') or '', 'semantic_provenance': {'candidate_id': candidate_id, 'model': document.get('model'), 'prompt_hash': candidate.get('prompt_hash') or document.get('prompt_hash'), 'critic_status': critique.get('status') or 'missing', 'review_note': review.get('note') or '', 'corpus_sha256': declared.get('records_sha256') or '', 'corpus_binding': corpus_binding, 'support': support_status, 'support_note': (support or {}).get('notes') or '', 'support_checker': (support or {}).get('checker') or ''}}
        doc_errors = observation.validate_observation(doc)
        if doc_errors:
            _skip(candidate_id, 'observation validation failed: ' + '; '.join(doc_errors[:4]))
            continue
        target = store_dir / ('%s.json' % observation_id)
        payload = json.dumps(doc, ensure_ascii=False, indent=2) + '\n'
        if target.is_file():
            if target.read_text(encoding='utf-8') == payload:
                _skip(candidate_id, 'already exported', neutral=True)
                continue
            _skip(candidate_id, 'observation %s already exists with different content' % observation_id)
            continue
        store_dir.mkdir(parents=True, exist_ok=True)
        try:
            study_context.StudyRepository(store_dir).atomic_write_text(target.name, payload)
        except (write_integrity.IntegrityError, OSError) as exc:
            raise SemanticError('cannot write observation %s: %s' % (observation_id, exc), 'INTERNAL_ERROR') from exc
        exported.append({'candidate_id': candidate_id, 'observation_id': observation_id, 'file': str(target), 'generalization': doc['claims'][0]['generalization']})
    if exported:
        status = 'exported'
    elif blocked:
        status = 'blocked'
    else:
        status = 'nothing_to_export'
    return {'status': status, 'exported': exported, 'exported_count': len(exported), 'blocked': blocked, 'blocked_count': len(blocked), 'skipped': skipped, 'store': str(store_dir), 'corpus_binding': corpus_binding, 'corpus_snapshot': declared, 'historical_corpus': historical, 'support': support_counts, 'support_warnings': support_warnings, 'next': 'askovo observation export --store %s --study %s' % (store_dir, study_dir), 'note': 'E2 上限；一条已审核的语料陈述，仍需人工语义审核后才能进入 evidence.jsonl。' + (' 本次是针对历史语料的导出，不是最新语料结论。' if historical else '')}

def cmd_import(args: argparse.Namespace) -> int:
    try:
        response = json.loads(Path(args.file).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        print('ERROR: %s' % exc, file=sys.stderr)
        return 2
    try:
        payload = import_host_response(Path(args.study_dir), response, by=args.by)
    except SemanticError as exc:
        print('ERROR: %s%s' % (exc, '\n' + exc.suggestion if exc.suggestion else ''), file=sys.stderr)
        return 2
    _print(payload, bool(getattr(args, 'json', False)))
    return 0

def cmd_export(args: argparse.Namespace) -> int:
    import observation as observation_module
    target = Path(args.study_dir) / EXPORT_DIR_REL
    store = Path(args.store) if args.store else target
    try:
        payload = export_observations(Path(args.study_dir), store, by=args.by, product=args.product or '', region=args.region or '', against_snapshot=getattr(args, 'against_snapshot', '') or '')
    except SemanticError as exc:
        print('ERROR: %s' % exc, file=sys.stderr)
        return 2
    if getattr(args, 'export_now', False) and payload['exported']:
        namespace = argparse.Namespace(store=str(store), study=args.study_dir, json=True)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = observation_module.cmd_export(namespace)
        if code:
            print(buffer.getvalue(), end='', file=sys.stderr)
            return code
        try:
            payload['observation_export'] = json.loads(buffer.getvalue())
        except json.JSONDecodeError:
            payload['observation_export'] = buffer.getvalue().strip()
    _print(payload, bool(getattr(args, 'json', False)))
    return 1 if payload.get('status') == 'blocked' else 0
