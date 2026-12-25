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

def assess_support(study_dir: Path, candidate_id: str, *, entailment: str, context_intact: bool, generalization_risk: str, reviewer: str, checker: str='human', note: str='', override: bool=False) -> Dict[str, Any]:
    """Record whether the cited quotes actually support the candidate claim.

    This is a human/host judgement sidecar.  It never assigns E0-E5 levels and
    never rewrites the candidate; it binds to the current candidate + critic
    hashes so a changed revision cannot inherit an old support verdict.
    """
    study_dir = Path(study_dir).resolve()
    entailment = str(entailment or '').strip()
    generalization_risk = str(generalization_risk or '').strip()
    checker = str(checker or '').strip()
    reviewer = str(reviewer or '').strip()
    if entailment not in ENTAILMENTS:
        raise SemanticError('entailment must be one of: %s' % ', '.join(ENTAILMENTS), 'INPUT_REQUIRED')
    if generalization_risk not in GENERALIZATION_RISKS:
        raise SemanticError('generalization_risk must be one of: %s' % ', '.join(GENERALIZATION_RISKS), 'INPUT_REQUIRED')
    if checker not in SUPPORT_CHECKERS:
        raise SemanticError('checker must be one of: %s' % ', '.join(SUPPORT_CHECKERS), 'INPUT_REQUIRED')
    if not reviewer:
        raise SemanticError('a named reviewer is required for a support assessment', 'INPUT_REQUIRED')
    if entailment == 'contradicted' and override:
        raise SemanticError('contradicted support cannot be overridden; fix the claim or reject it', 'INPUT_REQUIRED')
    if entailment == 'unsupported' and (not override):
        raise SemanticError('unsupported support needs --override and a note from a named reviewer', 'INPUT_REQUIRED')
    document = load_candidates(study_dir)
    candidate = next((item for item in document.get('candidates') or [] if item.get('candidate_id') == candidate_id), None)
    if candidate is None:
        raise SemanticError('unknown candidate %r' % candidate_id, 'INPUT_REQUIRED', 'run `askovo semantic list STUDY`')
    critic = load_critic(study_dir)
    critique = (critic.get('candidates') or {}).get(candidate_id)
    if not critique:
        raise SemanticError('candidate has no critic pass; run analyze --semantic first', 'REVIEW_REQUIRED')
    refs = candidate.get('evidence_refs') or []
    support = {'entailment': entailment, 'context_intact': bool(context_intact), 'generalization_risk': generalization_risk, 'independent_sources': len({ref.get('record_id') for ref in refs if ref.get('record_id')}), 'independent_platforms': len({ref.get('platform') or 'unknown' for ref in refs}), 'checker': checker, 'checked_at': _now(), 'notes': str(note or '').strip(), 'override': bool(override), 'reviewer': reviewer, 'evidence_refs': [{'record_id': ref.get('record_id'), 'quote': ref.get('quote')} for ref in refs]}
    payload = load_support(study_dir)
    payload['candidates'][candidate_id] = {'candidate_hash': _sha(_canonical(candidate)), 'critic_hash': _sha(_canonical(critique)), 'support': support}
    repository = study_context.StudyRepository(study_dir)
    try:
        repository.atomic_write_text(SUPPORT_REL, json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    except (write_integrity.IntegrityError, OSError) as exc:
        raise SemanticError('cannot write semantic support: %s' % exc, 'INTERNAL_ERROR') from exc
    return {'candidate_id': candidate_id, 'status': 'recorded', 'support': support}

def review_candidate(study_dir: Path, candidate_id: str, decision: str, *, reviewer: str, note: str='') -> Dict[str, Any]:
    study_dir = Path(study_dir).resolve()
    decision = str(decision or '').strip().lower()
    reviewer = str(reviewer or '').strip()
    note = str(note or '').strip()
    if decision not in ('accept', 'reject'):
        raise SemanticError('decision must be accept or reject', 'INPUT_REQUIRED')
    if not reviewer:
        raise SemanticError('a named reviewer is required', 'INPUT_REQUIRED')
    if decision == 'reject' and (not note):
        raise SemanticError('a reject decision needs a reason in --note', 'INPUT_REQUIRED')
    document = load_candidates(study_dir)
    records = records_by_id(load_records(study_dir))
    errors = validate_candidate_document(document, records)
    if errors:
        raise SemanticError('candidate document is stale or invalid; rerun `askovo analyze --semantic`: ' + '; '.join(errors[:5]), 'STALE_SOURCE')
    candidate = next((item for item in document.get('candidates') or [] if item.get('candidate_id') == candidate_id), None)
    if candidate is None:
        raise SemanticError('unknown candidate %r' % candidate_id, 'INPUT_REQUIRED', 'run `askovo semantic list STUDY`')
    critic = load_critic(study_dir)
    critique = (critic.get('candidates') or {}).get(candidate_id)
    if not critique:
        raise SemanticError('candidate has no critic pass; refusing review before adversarial review', 'REVIEW_REQUIRED', 'rerun `askovo analyze STUDY --semantic`')
    reviews = load_reviews(study_dir)
    latest = review_state(reviews).get(candidate_id) or {}
    current_hash = _sha(_canonical(candidate))
    current_critic_hash = _sha(_canonical(critique))
    if latest.get('decision') == decision and latest.get('reviewer') == reviewer and (str(latest.get('note') or '') == note) and (str(latest.get('candidate_hash') or '') == current_hash) and (str(latest.get('critic_hash') or '') == current_critic_hash):
        return {'status': 'unchanged', 'candidate_id': candidate_id, 'decision': decision, 'reviewer': reviewer}
    entry = {'candidate_id': candidate_id, 'candidate_hash': current_hash, 'critic_hash': current_critic_hash, 'decision': decision, 'reviewer': reviewer, 'reviewed_at': _now(), 'note': note, 'model': document.get('model'), 'prompt_hash': candidate.get('prompt_hash') or document.get('prompt_hash'), 'status_before': STATUS, 'status_after': 'accepted_for_export' if decision == 'accept' else 'rejected'}
    repository = study_context.StudyRepository(study_dir)
    try:
        with repository.transaction('semantic review') as txn:
            txn.add(REVIEWS_REL, json.dumps(entry, ensure_ascii=False, sort_keys=True) + '\n', mode='append')
            txn.commit()
    except (write_integrity.IntegrityError, OSError) as exc:
        raise SemanticError('cannot append the semantic review: %s' % exc, 'INTERNAL_ERROR') from exc
    return {'status': 'reviewed', 'file': str(study_dir / REVIEWS_REL), **entry}

def cmd_review(args: argparse.Namespace) -> int:
    try:
        payload = review_candidate(Path(args.study_dir), args.candidate, args.decision, reviewer=args.reviewer, note=args.note or '')
    except SemanticError as exc:
        print('ERROR: %s%s' % (exc, '\n' + exc.suggestion if exc.suggestion else ''), file=sys.stderr)
        return 2
    _print(payload, bool(getattr(args, 'json', False)))
    return 0
