from __future__ import annotations
from dataclasses import MISSING as _LAZY_DEFAULT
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

def detect_gaps(study_dir: Path) -> List[Dict[str, Any]]:
    """Return every open gap, deterministically ordered and explained."""
    study_dir = Path(study_dir).resolve()
    study = _study(study_dir)
    payload = cli_module().audit_payload(study_dir)
    gates = study.get('quality_gates') if isinstance(study.get('quality_gates'), dict) else {}
    require_counter = bool(gates.get('require_counter_evidence_for_validated', True))
    gaps: List[Dict[str, Any]] = []
    gaps.extend(_claim_gaps(payload, require_counter))
    gaps.extend(_node_gaps(study_dir))
    gaps.extend(_coverage_gaps(study, payload))
    for blocker in _source_blockers(study_dir):
        gaps.append({'key': f"source:{blocker['platform']}:blocked", 'kind': 'blocked_source', 'severity': 'low', 'intent': 'problem', 'detail': f"{blocker['platform']} 不可用：{blocker['reason']}", 'query_seed': '', 'actionable': False})
    sources = eligible_sources(study_dir)
    for gap in gaps:
        gap.setdefault('actionable', True)
        if gap['actionable'] and (not sources or not gap.get('query_seed')):
            gap['actionable'] = False
            if not sources:
                gap['blocked_reason'] = 'no eligible source: declare allowed_sources and enable an adapter or fixture'
            else:
                gap['blocked_reason'] = 'no query seed: the claim or node still needs its own wording'
    seen: set[str] = set()
    unique: List[Dict[str, Any]] = []
    for gap in gaps:
        if gap['key'] in seen:
            continue
        seen.add(gap['key'])
        unique.append(gap)
    unique.sort(key=lambda item: (SEVERITY_ORDER.get(str(item.get('severity')), 9), str(item.get('kind')), str(item.get('key'))))
    local_inputs = _local_analysis_inputs(study_dir)
    for (index, gap) in enumerate(unique, start=1):
        gap['id'] = f'G{index:02d}'
        gap['analysis_actionable'] = bool(local_inputs and str(gap.get('kind')) in LOCAL_ANALYSIS_GAP_KINDS)
        gap['analysis_input_refs'] = local_inputs if gap['analysis_actionable'] else []
        candidates = research_action_candidates(gap, study, sources)
        gap['research_action_candidates'] = candidates
        gap['next_best_action'] = candidates[0]
        mode = str((study.get('research_mode') or {}).get('mode') or '')
        best = candidates[0] if candidates else {}
        if mode == 'validate' and best.get('action') in {'experiment', 'request_external_evidence'}:
            gap['validation_handoff'] = {'recommended_action': best.get('action'), 'why': best.get('rationale'), 'requires': '明确授权、真实参与者/实验设计或有权使用的外部记录；loop 不自动执行', 'candidate': best}
    return unique

def _stop_decision(gap: Dict[str, Any], study: Dict[str, Any]) -> StopDecision:
    decision = study.get('decision') if isinstance(study.get('decision'), dict) else {}
    raw: Any = None
    source_ref = 'study.decision.stop_decision'
    if isinstance(decision.get('stop_decision'), dict):
        raw = decision.get('stop_decision')
    if isinstance(study.get('stop_decision'), dict):
        raw = study.get('stop_decision')
        source_ref = 'study.stop_decision'
    if isinstance(gap.get('stop_decision'), dict):
        raw = gap.get('stop_decision')
        source_ref = f"gaps[key={gap.get('key')}].stop_decision"
    raw = raw if isinstance(raw, dict) else {}
    nested = raw.get('criteria') if isinstance(raw.get('criteria'), dict) else {}
    basis_raw = raw.get('basis') if isinstance(raw.get('basis'), dict) else {}

    def declared(name: str) -> Optional[bool]:
        value = nested.get(name, raw.get(name))
        return value if isinstance(value, bool) else None
    evidence = declared('evidence_sufficient_for_decision')
    unknowns = declared('remaining_unknowns_can_change_decision')
    if unknowns is None:
        alias = nested.get('remaining_unknowns_would_not_change_decision', raw.get('remaining_unknowns_would_not_change_decision'))
        if isinstance(alias, bool):
            unknowns = not alias
    marginal = declared('continued_research_marginal_value_not_worth_cost_or_risk')
    if marginal is None:
        alias = nested.get('continued_research_marginal_value', raw.get('continued_research_marginal_value'))
        if isinstance(alias, str) and alias.strip().casefold() in {'below_cost_or_risk', 'below_cost/risk', 'not_worth_cost_or_risk'}:
            marginal = True
    names = ('evidence_sufficient_for_decision', 'remaining_unknowns_can_change_decision', 'continued_research_marginal_value_not_worth_cost_or_risk')
    basis: Dict[str, Dict[str, str]] = {}
    for name in names:
        entry = basis_raw.get(name) if isinstance(basis_raw.get(name), dict) else {}
        rationale = entry.get('rationale') or raw.get(name + '_basis') or 'not_declared'
        restart = entry.get('restart_condition') or raw.get('restart_condition') or ''
        basis[name] = {'rationale': str(rationale), 'basis_ref': str(entry.get('basis_ref') or source_ref), 'restart_condition': str(restart)}
    return StopDecision(evidence, unknowns, marginal, basis, source_ref)

def _cost_level(cost: float) -> str:
    if cost <= 0.15:
        return 'low'
    if cost <= 0.4:
        return 'medium'
    return 'high'

def _envelope(sources: List[Dict[str, Any]], *, max_rounds: int, max_actions_per_round: int, max_records_total: int) -> Dict[str, Any]:
    if not 1 <= max_rounds <= 20:
        raise LoopError('max_rounds must be 1..20')
    if not 1 <= max_actions_per_round <= 20:
        raise LoopError('max_actions_per_round must be 1..20')
    if not 1 <= max_records_total <= 5000:
        raise LoopError('max_records_total must be 1..5000')
    return {'max_rounds': max_rounds, 'max_actions_per_round': max_actions_per_round, 'max_records_total': max_records_total, 'max_records_per_action': ACTION_LIMIT_CAP, 'allowed_platforms': sorted({source['platform'] for source in sources}), 'platform_modes': {source['platform']: source['mode'] for source in sources}, 'scope': 'envelope: gap-derived queries on allowed platforms only'}

def load_state_or_none(study_dir: Path) -> Optional[Dict[str, Any]]:
    path = state_path(study_dir)
    if not path.is_file():
        return None
    data = _load_json(path)
    return data if isinstance(data, dict) else None

def load_state(study_dir: Path) -> Dict[str, Any]:
    state = load_state_or_none(study_dir)
    if state is None:
        raise LoopError('no research loop state; create one with `askovo loop plan`')
    return state

def _check_authorization(state: Dict[str, Any]) -> None:
    auth = state.get('authorization')
    if not isinstance(auth, dict) or not auth.get('by'):
        raise LoopError('research loop is not authorized; run `askovo loop authorize STUDY --by NAME`')
    if auth.get('envelope_sha256') != _sha(state.get('envelope')):
        raise LoopError('authorization is stale: the envelope changed; re-authorize it')

def authorize(study_dir: Path, *, by: str) -> Dict[str, Any]:
    """Record a named operator's authorization of the envelope, not of a query list."""
    if not str(by or '').strip():
        raise LoopError('authorization requires a named operator')
    with _lock(study_dir):
        state = load_state(study_dir)
        if state.get('status') in ('running',):
            raise LoopError('cannot authorize while the loop is running')
        state['authorization'] = {'by': str(by).strip(), 'at': _now(), 'envelope_sha256': _sha(state.get('envelope')), 'scope': 'authorized envelope: allowed platforms, per-action limit and budgets'}
        state['status'] = 'authorized'
        state['updated_at'] = _now()
        _save(state_path(study_dir), state)
        return state

def _record_ids(raw_file: Optional[str], limit: int=_LAZY_DEFAULT) -> List[str]:
    if limit is _LAZY_DEFAULT:
        limit = MAX_RECORD_IDS
    if not raw_file:
        return []
    path = Path(raw_file)
    if not path.is_file():
        return []
    ids: List[str] = []
    try:
        for line in path.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            value = str(item.get('source_record_id') or item.get('record_id') or '')
            if value:
                ids.append(value)
            if len(ids) >= limit:
                break
    except OSError:
        return ids
    return ids

def gap_counts(gaps: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_kind: Dict[str, int] = {}
    by_severity: Dict[str, int] = {}
    for gap in gaps:
        by_kind[str(gap.get('kind'))] = by_kind.get(str(gap.get('kind')), 0) + 1
        by_severity[str(gap.get('severity'))] = by_severity.get(str(gap.get('severity')), 0) + 1
    return {'total': len(gaps), 'actionable': sum((1 for gap in gaps if gap.get('actionable'))), 'by_kind': by_kind, 'by_severity': by_severity}

def _covered_keys(state: Dict[str, Any]) -> set:
    """Backward-compatible name for the set of *resolved* gaps.

    Older callers used this to mean "a candidate was collected"; that is exactly
    the conflation this module now refuses. Only an assessment closes a gap.
    """
    return _resolved_keys(state)

def _strategy_store(study_dir, state):
    return (state_path(study_dir).with_name('strategy.sqlite3'), state['loop_id'])

def _strategy_snapshot(study_dir, state):
    gaps = detect_gaps(study_dir)
    sources = [s for s in eligible_sources(study_dir) if s in state['sources']]
    remaining = state['envelope']['max_records_total'] - state['totals']['records']
    within_budget = len(state['rounds']) < state['envelope']['max_rounds']
    catalog = {}
    executable = {}
    for gap in gaps:
        key = gap['key']
        phase = gap_state(state, key)
        if gap.get('actionable') and phase == 'open':
            catalog['analysis|' + key] = dict(kind='analyze', scope=key, eligible=False, goal='Analyze the collected candidates once this gap has observations', requires='local collection receipt for this gap')
        for candidate in gap.get('research_action_candidates', []):
            kind = candidate['action']
            if kind in ('collect', 'analyze', 'stop'):
                continue
            catalog[kind + ':' + key] = dict(kind='human_handoff', goal=candidate['task'], eligible=phase == 'open' and within_budget, scope=key, rationale=candidate['rationale'])
        for source in sources or [None]:
            actions = build_actions([gap], [source] if source else [], attempted=state.get('attempted') or {}, limit_actions=2, remaining_records=remaining, gap_states={key: phase})
            for action in actions:
                choice = action['attempt_key']
                catalog[choice] = dict(kind=action['kind'], scope=key, goal=gap.get('detail'), platform=action.get('platform'), eligible=within_budget)
                executable[choice] = action
    study = _study(study_dir)
    selected_methods = set(study.get('selected_methods') or [])
    for (method_id, method) in sure_engine.methods().items():
        catalog['method:' + method_id] = dict(kind='method_review', goal=method['answers'], eligible=bool(gaps) and within_budget and (not selected_methods or method_id in selected_methods), scope='research design', supports=method['supports'], limits=method['does_not_support'])
    fixtures = {s['platform']: hashlib.sha256(Path(s['fixture']).read_bytes()).hexdigest() for s in sources if s.get('fixture')}
    facts = dict(fixtures=fixtures, goal=study.get('decision') or study.get('title'), envelope=state['envelope'], totals=state['totals'], gaps=[(g['key'], gap_state(state, g['key'])) for g in gaps], evidence=_sha([_reasoning(study_dir), state.get('evaluations', []), state.get('mappings', []), state.get('attempted', {}), cli_module().audit_payload(study_dir).get('summary')]))
    return (facts, catalog, executable)

def strategy(study_dir, planning=None):
    with _lock(study_dir):
        state = load_state(study_dir)
        (path, scope) = _strategy_store(study_dir, state)
        return adaptive_strategy.decide(path, scope, lambda : _strategy_snapshot(study_dir, state)[:2], planning)

def _executions_document(state: Dict[str, Any]) -> Dict[str, Any]:
    return {'schema_version': SCHEMA_VERSION, 'kind': KIND + '.executions', 'study_id': state.get('study_id'), 'loop_id': state.get('loop_id'), 'boundary': 'Deterministic execution journal only. Analyze uses existing local data, performs no network access, and never promotes a candidate, edits a judgment or proves causality.', 'executions': state.get('execution_records') or []}

def _evaluations_document(state: Dict[str, Any]) -> Dict[str, Any]:
    return {'schema_version': SCHEMA_VERSION, 'kind': KIND + '.evaluations', 'study_id': state.get('study_id'), 'boundary': 'Named human assessments only. The loop never assigns an evidence level, never edits a judgment and never marks a claim validated.', 'evaluations': state.get('evaluations') or []}

def _mappings_document(state: Dict[str, Any]) -> Dict[str, Any]:
    return {'schema_version': SCHEMA_VERSION, 'kind': KIND + '.mappings', 'study_id': state.get('study_id'), 'boundary': 'Mappings are supplied by a host agent or a reviewer and only carry provenance: record id, hypothesis id, verbatim quote and stance. They are not an evidence level, a judgment status or a validated claim.', 'mappings': state.get('mappings') or []}

def advise(study_dir: Path) -> Dict[str, Any]:
    """Suggest, never decide: a deterministic reading of recorded mappings.

    The advice only reflects what a reviewer already mapped. It cannot close a
    gap, cannot promote a candidate to evidence and cannot mark a claim
    validated; ``loop assess`` remains the only path.
    """
    state = load_state(study_dir)
    gaps = state.get('gaps') or []
    mappings = [item for item in state.get('mappings') or [] if isinstance(item, dict)]
    items: List[Dict[str, Any]] = []
    for gap in gaps:
        key = str(gap.get('key'))
        if not gap.get('actionable'):
            continue
        current = gap_state(state, key)
        if current != 'analyzed':
            continue
        related = [item for item in mappings if str(item.get('gap_key')) == key]
        supports = [item for item in related if item.get('stance') == 'supports']
        contradicts = [item for item in related if item.get('stance') == 'contradicts']
        contextual = [item for item in related if item.get('stance') == 'contextual']
        if not related:
            recommendation = 'insufficient'
            reason = 'no evidence mapping recorded for this gap'
        elif supports and (not contradicts):
            recommendation = 'resolved_candidate'
            reason = 'mapped passages support the hypothesis and none contradict it'
        elif contradicts and (not supports):
            recommendation = 'unresolvable_candidate'
            reason = 'mapped passages contradict the hypothesis and none support it'
        else:
            recommendation = 'conflicted'
            reason = 'mapped passages disagree; a reviewer must weigh them'
        items.append({'gap_key': key, 'gap_kind': gap.get('kind'), 'state': current, 'recommendation': recommendation, 'reason': reason, 'supports': len(supports), 'contradicts': len(contradicts), 'contextual': len(contextual), 'hypothesis_ids': sorted({str(item.get('hypothesis_id')) for item in related if item.get('hypothesis_id')}), 'record_ids': sorted({str(item.get('record_id')) for item in related if item.get('record_id')})[:20]})
    return {'loop_id': state.get('loop_id'), 'advice': items, 'boundary': 'Advice is a deterministic summary of reviewer-supplied mappings. It is not an evidence level, not a judgment and not an assessment; only `loop assess` closes a gap.'}

def status(study_dir: Path) -> Dict[str, Any]:
    state = load_state(study_dir)
    gaps = state.get('gaps') or []
    resolved = _resolved_keys(state)
    actionable = [gap for gap in gaps if gap.get('actionable')]
    analysis_only = [gap for gap in gaps if gap.get('analysis_actionable') and (not gap.get('actionable'))]
    states = _gap_state_counts(state, actionable + analysis_only)
    return {'loop_id': state.get('loop_id'), 'study_id': state.get('study_id'), 'strategy_entry': 'loop strategy', 'status': state.get('status'), 'stop_reason': state.get('stop_reason'), 'last_decision': state.get('last_decision'), 'authorized': bool(state.get('authorization')), 'authorization': state.get('authorization'), 'envelope': state.get('envelope'), 'next_best_actions': next_best_actions(gaps), 'gaps': {'total': len(gaps), 'actionable': len(actionable), 'analysis_only': len(analysis_only), 'resolved': len(resolved), 'covered': len(resolved), 'open': states['open'], 'collected': states['collected'], 'analyzed': states['analyzed'], 'unresolvable': states['unresolvable'], 'by_kind': gap_counts(gaps)['by_kind']}, 'rounds': [{'round': item.get('round'), 'status': item.get('status'), 'actions': len(item.get('actions') or []), 'records_added': item.get('records_added'), 'audit': (item.get('audit') or {}).get('status'), 'after': item.get('after')} for item in state.get('rounds') or []], 'totals': state.get('totals'), 'candidates': len(state.get('candidates') or []), 'executions': len(state.get('execution_records') or []), 'evaluations': len(state.get('evaluations') or []), 'mappings': len(state.get('mappings') or []), 'state_path': str(state_path(study_dir)), 'candidates_path': str(candidates_path(study_dir)), 'executions_path': str(executions_path(study_dir)), 'evaluations_path': str(evaluations_path(study_dir)), 'mappings_path': str(mappings_path(study_dir)), 'summary_path': str(summary_path(study_dir)) if summary_path(study_dir).is_file() else None}

def summary_path(study_dir: Path) -> Path:
    return Path(study_dir).resolve() / SUMMARY_RELATIVE
