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

def _action_profile(action: str, gap: Dict[str, Any], *, public_collection: bool) -> tuple[float, float, float, str]:
    """Relative planning heuristics, never empirical effect or value estimates."""
    kind = str(gap.get('kind') or '')
    intent = str(gap.get('intent') or 'problem')
    commercial_public = intent == 'commercial' and public_collection
    if action == 'collect':
        if commercial_public:
            return (0.15, 0.45, 0.2, '继续采集公开评论无法观察真实报价接受、支付或交付，边际决策价值低')
        return (0.85, 0.45, 0.85, '在已授权来源内补齐直接观察；仍须人工定级与语义复核')
    if action == 'analyze':
        if kind in {'unwritten_node', 'claim_needs_decision'}:
            return (0.9, 0.15, 0.85, '先把已有材料整理成可证伪节点/判断与反例，不自动生成 validated 文本')
        return (0.45, 0.15, 0.55, '先分析已有候选、重复、反例与覆盖，避免在未知边际收益时继续加量')
    if action == 'experiment':
        if intent == 'commercial':
            return (0.95, 0.55, 0.95, '用真实报价、可拒绝的付费试点或交付实验观察行为，并登记选择偏差')
        if str(gap.get('node') or '') in {'feature', 'product'}:
            return (0.75, 0.6, 0.8, '用任务/原型实验检验方案接受与关键推理，不把接受当付费或发布就绪')
        return (0.55, 0.65, 0.55, '仅当明确假设、分母与停止线后，实验才可能改变当前决定')
    if action == 'request_external_evidence':
        if intent == 'commercial':
            return (0.75, 0.45, 0.75, '请求授权的一方报价、订单、支付、续费或交付记录，不用公开评论替代')
        return (0.8, 0.35, 0.8, '当前来源不可用或样本形成机制不适配时，请求有权使用的外部材料')
    raise ValueError('stop is selected by StopDecision, not by the positive action heuristic')

def research_action_candidates(gap: Dict[str, Any], study: Dict[str, Any], sources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compare next-action candidates without collapsing stop into their score.

    Non-stop scores are transparent relative planning heuristics, never measured
    uncertainty, money, probability or business value. Collect keeps its existing
    authorization route. Analyze may run only when the gap exposes an existing
    local/candidate input; experiment and external evidence remain authorization
    candidates. Stop is selected by an independent :class:`StopDecision` gate.
    """
    decision = study.get('decision') if isinstance(study.get('decision'), dict) else {}
    decision_question = str(decision.get('question') or study.get('title') or '当前产品/商业决定')
    intent = str(gap.get('intent') or 'problem')
    question = str(gap.get('query_seed') or gap.get('detail') or decision_question)
    public_collection = any((str(item.get('platform') or '') in {'reddit', 'github', 'x', 'youtube', 'amazon'} for item in sources))
    selected: List[Dict[str, Any]] = []
    catalog = sure_engine.methods()
    for method_id in study.get('selected_methods') or []:
        method = catalog.get(str(method_id))
        if method:
            selected.append(sure_engine._method_view(method))
    mode = str((study.get('research_mode') or {}).get('mode') or '')
    mode_weight = MODE_ACTION_WEIGHTS.get(mode, {})
    candidates: List[Dict[str, Any]] = []
    for action in RESEARCH_ACTION_KINDS:
        if action == 'stop':
            continue
        (reduction, cost, decision_change, rationale) = _action_profile(action, gap, public_collection=public_collection)
        if action == 'collect' and (not gap.get('actionable')):
            reduction = min(reduction, 0.1)
            decision_change = min(decision_change, 0.2)
            rationale = '当前缺口没有可自动执行的合规采集路线；保留为候选，不进入既有 loop run'
        weight = float(mode_weight.get(action, 1.0))
        score = round(reduction * decision_change / (cost + 0.1) * weight, 4)
        if mode and weight != 1.0:
            rationale = f'{MODE_RATIONALE.get(mode, mode)}；{rationale}'
        method_selection = sure_engine.research_method_selection(question, selected, action=action, intent=intent, sources=sources if action in {'collect', 'analyze'} else [])
        executable = action == 'collect' and bool(gap.get('actionable') and gap.get('query_seed')) or (action == 'analyze' and bool(gap.get('analysis_actionable')))
        candidates.append({'action': action, 'task': f'{action}：{question}', 'gap_key': str(gap.get('key') or ''), 'expected_uncertainty_reduction': reduction, 'cost': cost, 'cost_level': _cost_level(cost), 'decision_change_potential': decision_change, 'decision_it_can_change': decision_question, 'priority_score': score, 'scoring_rule': '(expected_uncertainty_reduction × decision_change_potential) / (cost + 0.10) × mode_weight; relative heuristic only', 'research_mode': mode or None, 'mode_weight': weight, 'rationale': rationale, 'candidate_only': True, 'executable_by_existing_loop': executable, 'execution_constraints': {'network': 'authorized_collect_only' if action == 'collect' else 'none' if action == 'analyze' else 'requires_separate_authorization', 'automatic_execution': executable, 'candidate_material_remains_unvalidated': True}, 'method_selection': method_selection, 'validated_status_changed': False})
    stop = _stop_decision(gap, study).as_dict()
    candidates.append({'action': 'stop', 'task': f'stop：{decision_question}', 'gap_key': str(gap.get('key') or ''), 'expected_uncertainty_reduction': None, 'cost': None, 'cost_level': 'not_scored', 'decision_change_potential': None, 'decision_it_can_change': decision_question, 'priority_score': None, 'scoring_rule': 'independent StopDecision; no positive utility score', 'rationale': '三项停止条件均有明确声明且同时满足，stop 可优先于其他动作' if stop['should_stop'] else '停止条件未同时满足；不能为了停止而停止，保留其他动作候选', 'candidate_only': True, 'executable_by_existing_loop': False, 'stop_decision': stop, 'method_selection': sure_engine.research_method_selection(question, selected, action='stop', intent=intent, sources=[]), 'validated_status_changed': False})

    def candidate_order(item: Dict[str, Any]) -> tuple:
        if item['action'] == 'stop':
            return (0 if item['stop_decision']['should_stop'] else 2, 0.0, 0.0, _ACTION_ORDER['stop'])
        return (1, -float(item['priority_score']), float(item['cost']), _ACTION_ORDER[item['action']])
    candidates.sort(key=candidate_order)
    return candidates

def next_best_actions(gaps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return the winning candidate per gap without hiding the comparison set."""
    result: List[Dict[str, Any]] = []
    for gap in gaps:
        best = gap.get('next_best_action')
        if not isinstance(best, dict):
            continue
        result.append({'gap_id': gap.get('id'), 'gap_key': gap.get('key'), 'gap_kind': gap.get('kind'), 'node': gap.get('node'), 'actionable_for_collection': bool(gap.get('actionable')), 'actionable_for_local_analysis': bool(gap.get('analysis_actionable')), 'candidate': best, 'compared_actions': [item.get('action') for item in gap.get('research_action_candidates') or []]})
    return result

def build_actions(gaps: List[Dict[str, Any]], sources: List[Dict[str, Any]], *, attempted: Dict[str, Any], limit_actions: int, remaining_records: int, gap_states: Optional[Dict[str, str]]=None) -> List[Dict[str, Any]]:
    """Plan typed actions: offline analysis first, then authorized collection.

    Analysis never consumes the record budget and never closes a gap on its own.
    It describes either existing local study data or ``collected`` loop material
    and records a follow-up human revision/assessment requirement. Collection
    only runs for gaps whose state is still ``open`` inside the same envelope.
    """
    states = gap_states or {}
    actions: List[Dict[str, Any]] = []
    seen_queries: set[str] = set()
    for gap in gaps:
        if len(actions) >= limit_actions:
            break
        if not gap.get('analysis_actionable'):
            continue
        if states.get(str(gap['key']), 'open') != 'open':
            continue
        attempt_key = f"existing-analysis|{gap['key']}"
        if attempt_key in attempted:
            continue
        actions.append({'id': '', 'kind': 'analyze', 'gap_key': gap['key'], 'gap_kind': gap['kind'], 'node': gap.get('node'), 'judgment_id': gap.get('judgment_id'), 'intent': gap.get('intent'), 'question': str(gap.get('query_seed') or gap.get('detail') or ''), 'analysis_input_refs': list(gap.get('analysis_input_refs') or []), 'analysis_mode': 'deterministic', 'analysis_scope': 'existing_study_data', 'attempt_key': attempt_key, 'state': 'planned', 'result': None})
    for gap in gaps:
        if len(actions) >= limit_actions:
            break
        if not gap.get('actionable'):
            continue
        if states.get(str(gap['key']), 'open') != 'collected':
            continue
        attempt_key = f"analysis|{gap['key']}"
        if attempt_key in attempted:
            continue
        actions.append({'id': '', 'kind': 'analyze', 'gap_key': gap['key'], 'gap_kind': gap['kind'], 'node': gap.get('node'), 'judgment_id': gap.get('judgment_id'), 'intent': gap.get('intent'), 'analysis_mode': 'deterministic', 'analysis_scope': 'loop_candidates', 'attempt_key': attempt_key, 'state': 'planned', 'result': None})
    for gap in gaps:
        if len(actions) >= limit_actions or remaining_records <= 0:
            break
        if gap.get('validation_handoff'):
            continue
        if not gap.get('actionable') or not gap.get('query_seed'):
            continue
        if states.get(str(gap['key']), 'open') != 'open':
            continue
        for source in sources:
            if len(actions) >= limit_actions or remaining_records <= 0:
                break
            query = _seed(gap['query_seed'], 120)
            attempt_key = f"{source['platform']}|{gap['key']}|{query.casefold()}"
            query_key = f"{source['platform']}|{query.casefold()}"
            if attempt_key in attempted or query_key in seen_queries:
                continue
            limit = min(50, remaining_records, ACTION_LIMIT_CAP)
            if limit < 1:
                continue
            actions.append({'id': '', 'kind': 'collect', 'gap_key': gap['key'], 'gap_kind': gap['kind'], 'node': gap.get('node'), 'judgment_id': gap.get('judgment_id'), 'intent': gap.get('intent'), 'platform': source['platform'], 'mode': source['mode'], 'fixture': source.get('fixture'), 'query': query, 'limit': limit, 'attempt_key': attempt_key, 'state': 'planned', 'result': None})
            seen_queries.add(query_key)
            remaining_records -= limit
    return actions

def plan(study_dir: Path, *, max_rounds: int=_LAZY_DEFAULT, max_actions_per_round: int=_LAZY_DEFAULT, max_records_total: int=_LAZY_DEFAULT, reset: bool=False) -> Dict[str, Any]:
    """Detect gaps, pick eligible sources and write an unauthorized plan."""
    if max_records_total is _LAZY_DEFAULT:
        max_records_total = DEFAULT_MAX_RECORDS
    if max_actions_per_round is _LAZY_DEFAULT:
        max_actions_per_round = DEFAULT_MAX_ACTIONS_PER_ROUND
    if max_rounds is _LAZY_DEFAULT:
        max_rounds = DEFAULT_MAX_ROUNDS
    with _lock(study_dir):
        study_dir = Path(study_dir).resolve()
        study = _study(study_dir)
        _reasoning(study_dir)
        existing = load_state_or_none(study_dir)
        if existing is not None and (not reset):
            if existing.get('status') in ('authorized', 'running', 'needs_review'):
                raise LoopError('a research loop already exists or needs review; inspect `askovo loop status` or pass --reset to replace it')
            raise LoopError('research loop state already exists; pass --reset to replan')
        sources = eligible_sources(study_dir)
        gaps = detect_gaps(study_dir)
        envelope = _envelope(sources, max_rounds=max_rounds, max_actions_per_round=max_actions_per_round, max_records_total=max_records_total)
        state = {'schema_version': SCHEMA_VERSION, 'kind': KIND, 'study_id': str(study.get('study_id') or ''), 'loop_id': 'loop-' + datetime.now().strftime('%Y%m%dT%H%M%S%f'), 'created_at': _now(), 'updated_at': _now(), 'status': 'planned', 'stop_reason': None, 'authorization': None, 'envelope': envelope, 'sources': sources, 'research_mode': study.get('research_mode') or {}, 'gaps': gaps, 'next_best_actions': next_best_actions(gaps), 'external_validation_tasks': [{'gap_key': gap.get('key'), **gap['validation_handoff']} for gap in gaps if gap.get('validation_handoff')], 'gap_states': {}, 'rounds': [], 'candidates': [], 'execution_records': [], 'evaluations': [], 'mappings': [], 'attempted': {}, 'totals': {'records': 0, 'actions': 0, 'blocked': 0}}
        _save(state_path(study_dir), state)
        _save(candidates_path(study_dir), _candidates_document(state))
        return state

def _validate_action(study_dir: Path, state: Dict[str, Any], action: Dict[str, Any]) -> None:
    envelope = state.get('envelope') if isinstance(state.get('envelope'), dict) else {}
    gap_keys = {str(gap.get('key')) for gap in state.get('gaps') or [] if isinstance(gap, dict)}
    if str(action.get('gap_key')) not in gap_keys:
        raise LoopError('action does not map to a recorded gap')
    kind = str(action.get('kind') or 'collect')
    if kind == 'analyze':
        if action.get('analysis_mode') != 'deterministic':
            raise LoopError('only deterministic analysis is authorized inside the envelope')
        scope = str(action.get('analysis_scope') or 'loop_candidates')
        if scope not in {'existing_study_data', 'loop_candidates'}:
            raise LoopError(f'unknown analysis scope {scope!r}')
        if scope == 'existing_study_data':
            refs = action.get('analysis_input_refs')
            if not isinstance(refs, list) or not refs or any((ref not in {'02-data/normalized.jsonl', '02-data/evidence.jsonl'} for ref in refs)):
                raise LoopError('existing study analysis requires declared local JSONL inputs')
        return
    if kind != 'collect':
        raise LoopError(f'unknown action kind {kind!r}')
    platform = str(action.get('platform') or '')
    if platform not in (envelope.get('allowed_platforms') or []):
        raise LoopError(f'action platform {platform!r} is outside the authorized envelope')
    if envelope.get('platform_modes', {}).get(platform) != action.get('mode'):
        raise LoopError(f'action mode for {platform!r} differs from the authorized envelope')
    limit = action.get('limit')
    if isinstance(limit, bool) or not isinstance(limit, int) or (not 1 <= limit <= ACTION_LIMIT_CAP):
        raise LoopError('action limit is outside the authorized per-action cap')
    if not str(action.get('query') or '').strip():
        raise LoopError('action has no query')
    if action.get('fixture'):
        candidate = Path(str(action['fixture'])).resolve()
        try:
            candidate.relative_to(Path(study_dir).resolve())
        except ValueError:
            raise LoopError('fixture must stay inside the study directory')
        if action.get('mode') != 'fixture' or not candidate.is_file():
            raise LoopError('fixture action is missing its authorized export')
