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

def run(study_dir: Path) -> Dict[str, Any]:
    """Execute rounds inside the authorized envelope until exhausted or covered."""
    with _lock(study_dir):
        return _run(study_dir)

def _run(study_dir: Path) -> Dict[str, Any]:
    study_dir = Path(study_dir).resolve()
    state = load_state(study_dir)
    _check_authorization(state)
    if state.get('status') == 'running':
        state['status'] = 'needs_review'
        state['stop_reason'] = 'interrupted_run'
        _save(state_path(study_dir), state)
        raise InterruptedRunError('a previous round was interrupted while an action was running; inspect the collected files and the journal before planning a new loop')
    if state.get('status') == 'needs_review':
        raise InterruptedRunError('the loop stopped mid-action and still needs review; inspect 04-findings/research-loop.json and the collected files, then run `askovo loop plan --reset`')
    selected = None
    strategy_id = None
    (path, scope) = _strategy_store(study_dir, state)
    if adaptive_strategy.registered(path, scope):
        (facts, catalog, actions) = _strategy_snapshot(study_dir, state)
        decision = adaptive_strategy.decide(path, scope, lambda : (facts, catalog))
        selected = next((actions[k] for k in decision['current_choices'] if k in actions), None)
        if selected is None:
            return dict(status(study_dir), strategy_status=decision['status'], strategy_choices=decision['current_choices'])
        strategy_id = decision['plan']['decision_id']
    state['status'] = 'running'
    state['updated_at'] = _now()
    _save(state_path(study_dir), state)
    try:
        return _execute_rounds(study_dir, state, selected, strategy_id)
    finally:
        if state.get('status') == 'running':
            state['status'] = 'blocked'
            state['stop_reason'] = state.get('stop_reason') or 'aborted'
            state['updated_at'] = _now()
            _save(state_path(study_dir), state)

def _execute_rounds(study_dir: Path, state: Dict[str, Any], selected=None, strategy_id=None) -> Dict[str, Any]:
    envelope = state['envelope']
    sources = state.get('sources') or []
    executed = 0
    while True:
        if len(state['rounds']) >= int(envelope['max_rounds']):
            state['status'] = 'completed'
            state['stop_reason'] = 'round_budget'
            break
        gaps = detect_gaps(study_dir)
        state['gaps'] = gaps
        state['next_best_actions'] = next_best_actions(gaps)
        actionable = [gap for gap in gaps if gap.get('actionable')]
        analysis_only = [gap for gap in gaps if gap.get('analysis_actionable') and (not gap.get('actionable'))]
        plannable = actionable + analysis_only
        states = {str(gap['key']): gap_state(state, str(gap['key'])) for gap in plannable}
        pending_collect = [gap for gap in actionable if states[str(gap['key'])] == 'open']
        pending_analyze = [gap for gap in plannable if states[str(gap['key'])] == 'collected' or (gap in analysis_only and states[str(gap['key'])] == 'open' and (f"existing-analysis|{gap['key']}" not in (state.get('attempted') or {})))]
        remaining = int(envelope['max_records_total']) - int(state['totals']['records'])
        if not pending_collect and (not pending_analyze):
            analyzed = [gap for gap in plannable if states[str(gap['key'])] == 'analyzed']
            if analyzed:
                state['status'] = 'completed'
                state['stop_reason'] = 'awaiting_semantic_review'
                decision = 'stop_with_reason'
            elif not actionable:
                if gaps:
                    state['status'] = 'blocked'
                    state['stop_reason'] = 'no_actionable_source'
                    decision = 'request_external_evidence'
                else:
                    state['status'] = 'completed'
                    state['stop_reason'] = 'converged'
                    decision = 'stop_with_reason'
            else:
                state['status'] = 'completed'
                state['stop_reason'] = 'converged'
                decision = 'stop_with_reason'
            state['last_decision'] = decision
            break
        decision = 'analyze_existing' if pending_analyze else 'continue_collecting' if remaining > 0 else 'stop_with_reason'
        state['last_decision'] = decision
        actions = [selected] if selected is not None else build_actions(plannable, sources, attempted=state.get('attempted') or {}, limit_actions=int(envelope['max_actions_per_round']), remaining_records=max(0, remaining), gap_states=states)
        if not actions:
            handoffs = [gap for gap in plannable if gap.get('validation_handoff')]
            if handoffs:
                state['status'] = 'blocked'
                state['stop_reason'] = 'awaiting_external_validation'
                state['last_decision'] = 'request_external_validation'
                break
            if pending_analyze:
                state['status'] = 'completed'
                state['stop_reason'] = 'awaiting_analysis'
            elif remaining <= 0:
                state['status'] = 'completed'
                state['stop_reason'] = 'record_budget'
            elif state.get('candidates'):
                state['status'] = 'completed'
                state['stop_reason'] = 'partial_coverage'
            else:
                state['status'] = 'blocked'
                state['stop_reason'] = 'sources_exhausted'
            state['last_decision'] = 'stop_with_reason'
            break
        if strategy_id:
            (path, scope) = _strategy_store(study_dir, state)
            refreshed = adaptive_strategy.decide(path, scope, lambda : _strategy_snapshot(study_dir, state)[:2])
            if (refreshed['plan'] or {}).get('decision_id') != strategy_id:
                state.update(status='authorized', stop_reason='strategy_changed_before_dispatch')
                break
        round_index = len(state['rounds']) + 1
        for (index, action) in enumerate(actions, start=1):
            if executed >= int(envelope['max_actions_per_round']) * int(envelope['max_rounds']):
                break
            action['id'] = f'L{round_index}-{index}'
            _validate_action(study_dir, state, action)
        record: Dict[str, Any] = {'round': round_index, 'decision': decision, 'started_at': _now(), 'status': 'running', 'before': gap_counts(gaps), 'actions': actions, 'records_added': 0, 'audit': None}
        if strategy_id:
            record['strategy_decision_id'] = strategy_id
        state['rounds'].append(record)
        _save(state_path(study_dir), state)
        fatal = False
        for action in actions:
            action['state'] = 'running'
            state['attempted'][action['attempt_key']] = {'round': round_index, 'state': 'running'}
            _save(state_path(study_dir), state)
            if str(action.get('kind')) == 'analyze':
                result = _analyze_gap(study_dir, state, action)
                action['result'] = result
                action['state'] = 'completed'
                executed += 1
                state['totals']['actions'] += 1
                state['attempted'][action['attempt_key']]['state'] = 'analyzed'
                state['updated_at'] = _now()
                _save(state_path(study_dir), state)
                continue
            gate = cli_module().audit_study(study_dir, 'design')
            if gate.status != 'pass':
                action['state'] = 'blocked'
                action['result'] = {'status': 'design_gate_failed'}
                state['attempted'][action['attempt_key']]['state'] = 'design_gate_failed'
                _save(state_path(study_dir), state)
                raise DesignGateError('Design gate does not pass; fix the study contract before any collection: ' + '; '.join((f'{item.check_id}: {item.detail}' for item in gate.findings if item.status == 'fail'))[:600])
            try:
                kwargs: Dict[str, Any] = {'study_dir': study_dir, 'platform': action['platform'], 'query': action['query'], 'limit': int(action['limit']), 'fixture': Path(action['fixture']) if action.get('fixture') else None, 'run_id': f"{state['loop_id']}-r{round_index}-{action['id']}"}
                result = sure_engine.collect_platform(**kwargs)
            except Exception as exc:
                action['state'] = 'interrupted'
                action['result'] = {'status': 'error', 'reason': f'{type(exc).__name__}: {exc}'}
                state['attempted'][action['attempt_key']]['state'] = 'interrupted'
                state['status'] = 'needs_review'
                state['stop_reason'] = 'interrupted_run'
                record['status'] = 'interrupted'
                state['updated_at'] = _now()
                _save(state_path(study_dir), state)
                raise InterruptedRunError(f"collection action {action['id']} was interrupted; inspect the files before replanning: {exc}")
            action['result'] = result
            status_name = str(result.get('status') or '')
            executed += 1
            state['totals']['actions'] += 1
            if status_name in COLLECTED:
                action['state'] = 'completed'
                added = int(result.get('normalized_added') or 0)
                record['records_added'] += added
                state['totals']['records'] += added
                state['attempted'][action['attempt_key']]['state'] = 'collected'
                if added:
                    state['candidates'].append({'gap_key': action['gap_key'], 'gap_kind': action['gap_kind'], 'intent': action['intent'], 'node': action.get('node'), 'judgment_id': action.get('judgment_id'), 'platform': action['platform'], 'mode': action['mode'], 'query': action['query'], 'run_id': result.get('run_id'), 'records': added, 'record_ids': _record_ids(result.get('raw_file')), 'status': 'proposed', 'proposed_evidence_level': None, 'note': 'Human review assigns the evidence level and links the record to a judgment.'})
                    _set_gap_state(state, str(action['gap_key']), 'collected', candidate_run=result.get('run_id'), records=added)
                    _save(candidates_path(study_dir), _candidates_document(state))
            else:
                action['state'] = 'blocked'
                state['totals']['blocked'] += 1
                state['attempted'][action['attempt_key']]['state'] = status_name or 'blocked'
                if status_name in FATAL_RESULTS:
                    fatal = True
            state['updated_at'] = _now()
            _save(state_path(study_dir), state)
            if fatal:
                break
        try:
            analysis = sure_engine.analyze_study(study_dir, None)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            analysis = {'status': 'error', 'reason': str(exc)}
        payload = cli_module().audit_payload(study_dir)
        after_gaps = detect_gaps(study_dir)
        record['analysis'] = {'records': int(analysis.get('records', 0) or 0) if isinstance(analysis, dict) else 0}
        record['audit'] = {'status': payload.get('status'), 'summary': payload.get('summary')}
        record['after'] = gap_counts(after_gaps)
        record['finished_at'] = _now()
        record['status'] = 'blocked' if fatal else 'completed'
        state['gaps'] = after_gaps
        state['next_best_actions'] = next_best_actions(after_gaps)
        _save(candidates_path(study_dir), _candidates_document(state))
        if fatal:
            state['status'] = 'blocked'
            state['stop_reason'] = 'connector_blocked'
            break
        collected_in_round = any((str(item.get('kind') or 'collect') == 'collect' for item in actions))
        if record['records_added'] == 0 and collected_in_round:
            state['status'] = 'completed' if state.get('candidates') else 'blocked'
            state['stop_reason'] = 'no_new_material'
            break
        if strategy_id:
            state['status'] = 'authorized'
            state['stop_reason'] = 'reassess_after_strategy_action'
            break
    state['updated_at'] = _now()
    _save(state_path(study_dir), state)
    _save(candidates_path(study_dir), _candidates_document(state))
    return status(study_dir)
