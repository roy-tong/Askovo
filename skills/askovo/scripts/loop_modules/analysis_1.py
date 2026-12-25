from __future__ import annotations
import hashlib
import importlib.util
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
import adaptive_strategy
import sure_engine

def candidates_path(study_dir: Path) -> Path:
    return Path(study_dir).resolve() / CANDIDATES_RELATIVE

def _candidate_entries(state: Dict[str, Any], key: str) -> List[Dict[str, Any]]:
    return [item for item in state.get('candidates') or [] if isinstance(item, dict) and str(item.get('gap_key')) == str(key)]

def _local_analysis_inputs(study_dir: Path) -> List[str]:
    """Existing local inputs for the established descriptive analysis function.

    No network or collector is consulted. A file qualifies only when it contains
    at least one JSON object; invalid rows remain visible to ``analyze_study``.
    """
    root = Path(study_dir).resolve()
    refs: List[str] = []
    for relative in ('02-data/normalized.jsonl', '02-data/evidence.jsonl'):
        path = root / relative
        if not path.is_file():
            continue
        try:
            for line in path.read_text(encoding='utf-8').splitlines():
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    refs.append(relative)
                    break
        except OSError:
            continue
    return refs

def _candidates_document(state: Dict[str, Any]) -> Dict[str, Any]:
    return {'schema_version': SCHEMA_VERSION, 'kind': 'askovo.research-loop-candidates', 'study_id': state.get('study_id'), 'loop_id': state.get('loop_id'), 'generated_at': _now(), 'boundary': 'Candidate material only. The loop never assigns an evidence level and never links a record to a judgment; a human reviews and registers the evidence.', 'candidates': list(state.get('candidates') or [])}

def _analysis_input_fingerprint(study_dir: Path, refs: List[str], question: str) -> str:
    files: Dict[str, str] = {}
    root = Path(study_dir).resolve()
    for relative in refs:
        path = root / relative
        files[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return _sha({'files': files, 'question': question, 'analysis_version': ANALYSIS_VERSION})

def _analyze_existing_study_data(study_dir: Path, state: Dict[str, Any], action: Dict[str, Any]) -> Dict[str, Any]:
    """Execute the established local analysis and journal a human follow-up revision."""
    key = str(action['gap_key'])
    refs = [str(item) for item in action.get('analysis_input_refs') or []]
    question = str(action.get('question') or '')
    fingerprint = _analysis_input_fingerprint(study_dir, refs, question)
    target = Path(study_dir).resolve() / ANALYSIS_RELATIVE / (_slug(key) + '.json')
    relative = str(target.relative_to(Path(study_dir).resolve()))
    if target.is_file():
        try:
            previous = _load_json(target)
        except (OSError, json.JSONDecodeError):
            previous = None
        if isinstance(previous, dict) and previous.get('input_fingerprint') == fingerprint:
            _set_gap_state(state, key, 'analyzed', analysis_ref=relative, records=int(previous.get('records') or 0), analysis_scope='existing_study_data')
            return {'status': 'analyzed', 'reused': True, 'records': int(previous.get('records') or 0), 'verdict': previous.get('verdict'), 'path': str(target), 'analysis_path': (previous.get('result') or {}).get('analysis_ref'), 'execution_id': (previous.get('execution_record') or {}).get('execution_id'), 'follow_up_revision': previous.get('follow_up_revision'), 'network_access': 'none'}
    analysis_result = sure_engine.analyze_study(Path(study_dir).resolve(), question or None)
    analysis_document = _load_json(Path(analysis_result['analysis']))
    root = Path(study_dir).resolve()
    analysis_ref = str(Path(analysis_result['analysis']).resolve().relative_to(root))
    markdown_ref = str(Path(analysis_result['markdown']).resolve().relative_to(root))
    records = int(analysis_result.get('records') or 0)
    execution_id = f"EX{len(state.get('execution_records') or []) + 1:04d}"
    follow_up = {'revision_type': 'loop_gap_state', 'before': 'open', 'after': 'analyzed', 'next': 'human_semantic_revision_and_assessment_required', 'canonical_product_reasoning_changed': False, 'demand_judgment_changed': False, 'candidate_validated': False, 'gap_resolved': False}
    result_summary = {'status': 'analyzed', 'records': records, 'analysis_ref': analysis_ref, 'markdown_ref': markdown_ref, 'by_platform': analysis_document.get('by_platform') or {}, 'by_evidence_level': analysis_document.get('by_evidence_level') or {}, 'question_matches': len(analysis_document.get('question_matches') or [])}
    execution = {'execution_id': execution_id, 'action_id': action.get('id'), 'kind': 'analyze', 'analysis_scope': 'existing_study_data', 'gap_key': key, 'recorded_at': _now(), 'input': {'local_refs': refs, 'fingerprint': fingerprint, 'question': question or None}, 'network_access': 'none', 'result': result_summary, 'follow_up_revision': follow_up, 'validated_status_changed': False}
    analysis = {'analysis_version': ANALYSIS_VERSION, 'kind': 'askovo.research-loop-analysis-execution', 'gap_key': key, 'gap_kind': action.get('gap_kind'), 'intent': action.get('intent'), 'node': action.get('node'), 'judgment_id': action.get('judgment_id'), 'analysis_scope': 'existing_study_data', 'candidate_groups': 0, 'records': records, 'record_ids': [], 'platforms': sorted((analysis_document.get('by_platform') or {}).keys()), 'duplicate_record_ids': None, 'input_fingerprint': fingerprint, 'verdict': 'review_ready' if records else 'insufficient_material', 'execution_record': execution, 'result': result_summary, 'follow_up_revision': follow_up, 'boundary': 'Existing local data described by askovo analyze. No network access, evidence-level assignment, candidate promotion, canonical chain edit, gap closure or causal claim.'}
    target.parent.mkdir(parents=True, exist_ok=True)
    _save(target, analysis)
    _set_gap_state(state, key, 'analyzed', analysis_ref=relative, records=records, analysis_scope='existing_study_data')
    state.setdefault('totals', {})
    state['totals']['analyses'] = int(state['totals'].get('analyses') or 0) + 1
    state.setdefault('execution_records', []).append(execution)
    _save(executions_path(study_dir), _executions_document(state))
    return {'status': 'analyzed', 'reused': False, 'records': records, 'verdict': analysis['verdict'], 'path': str(target), 'analysis_path': analysis_ref, 'execution_id': execution_id, 'follow_up_revision': follow_up, 'network_access': 'none'}

def _analyze_gap(study_dir: Path, state: Dict[str, Any], action: Dict[str, Any]) -> Dict[str, Any]:
    """Describe existing local data or collected candidates; never grade or close."""
    if str(action.get('analysis_scope') or 'loop_candidates') == 'existing_study_data':
        return _analyze_existing_study_data(study_dir, state, action)
    key = str(action['gap_key'])
    entries = _candidate_entries(state, key)
    record_ids: List[str] = []
    platforms: set[str] = set()
    for item in entries:
        record_ids.extend((str(value) for value in item.get('record_ids') or []))
        platforms.add(str(item.get('platform') or ''))
    unique = list(dict.fromkeys(record_ids))
    fingerprint = _sha({'gap_key': key, 'records': sum((int(item.get('records') or 0) for item in entries)), 'record_ids': unique, 'platforms': sorted((item for item in platforms if item))})
    target = Path(study_dir).resolve() / ANALYSIS_RELATIVE / (_slug(key) + '.json')
    relative = str(target.relative_to(Path(study_dir).resolve()))
    if target.is_file():
        try:
            previous = _load_json(target)
        except (OSError, json.JSONDecodeError):
            previous = None
        if isinstance(previous, dict) and previous.get('input_fingerprint') == fingerprint:
            _set_gap_state(state, key, 'analyzed', analysis_ref=relative, records=int(previous.get('records') or 0))
            return {'status': 'analyzed', 'reused': True, 'records': int(previous.get('records') or 0), 'verdict': previous.get('verdict'), 'path': str(target)}
    analysis: Dict[str, Any] = {'analysis_version': ANALYSIS_VERSION, 'gap_key': key, 'gap_kind': action.get('gap_kind'), 'intent': action.get('intent'), 'node': action.get('node'), 'judgment_id': action.get('judgment_id'), 'candidate_groups': len(entries), 'records': sum((int(item.get('records') or 0) for item in entries)), 'record_ids': unique[:MAX_RECORD_IDS], 'platforms': sorted((item for item in platforms if item)), 'duplicate_record_ids': len(record_ids) - len(unique), 'input_fingerprint': fingerprint, 'verdict': 'review_ready' if entries else 'insufficient_material', 'boundary': 'Deterministic description only: it does not assign an evidence level, judge support or counter-evidence, or close the gap.'}
    target.parent.mkdir(parents=True, exist_ok=True)
    _save(target, analysis)
    _set_gap_state(state, key, 'analyzed', analysis_ref=relative, records=analysis['records'])
    state.setdefault('totals', {})
    state['totals']['analyses'] = int(state['totals'].get('analyses') or 0) + 1
    return {'status': 'analyzed', 'reused': False, 'records': analysis['records'], 'verdict': analysis['verdict'], 'path': str(target)}

def assess(study_dir: Path, *, gap_key: str, verdict: str, by: str, reason: str='', evidence_ids: Any=(), hypothesis_id: str='') -> Dict[str, Any]:
    """Record a named operator's judgment that a gap is closed or unverifiable.

    This is the only path from ``analyzed`` to ``resolved``. The CLI can check
    that evidence references exist, but the semantic judgment stays human: it is
    recorded, not inferred.
    """
    verdict = str(verdict or '').strip()
    if verdict not in ASSESS_VERDICTS:
        raise LoopError('verdict must be one of: ' + ', '.join(ASSESS_VERDICTS))
    operator = str(by or '').strip()
    if not operator:
        raise LoopError('an assessment requires a named operator')
    refs = [str(item).strip() for item in evidence_ids or [] if str(item).strip()]
    if verdict == 'resolved' and (not refs):
        raise LoopError('a resolved gap requires at least one evidence reference')
    if verdict == 'unresolvable' and (not str(reason or '').strip()):
        raise LoopError('an unresolvable gap requires a recorded reason')
    with _lock(study_dir):
        study_dir = Path(study_dir).resolve()
        state = load_state(study_dir)
        study = _study(study_dir)
        if verdict == 'resolved':
            evidence_file = study_dir / '02-data' / 'evidence.jsonl'
            known: set[str] = set()
            if evidence_file.is_file():
                for line in evidence_file.read_text(encoding='utf-8').splitlines():
                    if not line.strip():
                        continue
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(record, dict) and record.get('record_id'):
                        known.add(str(record['record_id']))
                unknown = [ref for ref in refs if ref not in known]
                if unknown:
                    raise LoopError('resolved evidence is not registered in 02-data/evidence.jsonl: ' + ', '.join(unknown))
        if str(hypothesis_id or '').strip():
            declared = {str(item.get('id')) for item in study.get('hypotheses') or [] if isinstance(item, dict)}
            if str(hypothesis_id) not in declared:
                raise LoopError(f'unknown hypothesis {hypothesis_id!r}; study.json declares: ' + (', '.join(sorted(declared)) or 'none'))
        gaps = detect_gaps(study_dir)
        state['gaps'] = gaps
        keys = {str(gap.get('key')) for gap in gaps}
        if gap_key not in keys:
            raise LoopError(f'unknown gap {gap_key!r}; run `askovo loop status` for current gaps')
        current = gap_state(state, gap_key)
        if current in ('resolved', 'unresolvable'):
            raise LoopError(f'gap {gap_key} is already {current}')
        _set_gap_state(state, gap_key, verdict, by=operator, at=_now(), reason=str(reason or ''), evidence_ids=refs, hypothesis_id=str(hypothesis_id or ''))
        evaluations = state.setdefault('evaluations', [])
        evaluation = {'id': f'EV{len(evaluations) + 1:02d}', 'gap_key': gap_key, 'verdict': verdict, 'level': 'human_assessment', 'hypothesis_id': str(hypothesis_id or ''), 'evidence_ids': refs, 'reason': str(reason or ''), 'by': operator, 'at': _now(), 'previous_state': current}
        evaluations.append(evaluation)
        state['updated_at'] = _now()
        _save(state_path(study_dir), state)
        _save(evaluations_path(study_dir), _evaluations_document(state))
        result = status(study_dir)
        result['evaluation'] = evaluation
        return result
