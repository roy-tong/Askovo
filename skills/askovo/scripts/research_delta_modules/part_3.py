from __future__ import annotations
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import decision_brief
import issue_structuring
from dataclasses import MISSING as _LAZY_DEFAULT

def _identity(records: List[Dict[str, Any]], prev_records: Dict[str, Dict[str, Any]], drift: List[Dict[str, Any]]) -> Dict[str, Any]:
    current_ids = {str(record.get('author_id')) for record in records}
    previous_ids = {str(record.get('author_id')) for record in prev_records.values()}
    stable = all((str(record.get('author_id') or '').startswith('github-user:') for record in records)) if records else True
    return {'observed_users': len(current_ids), 'previous_observed_users': len(previous_ids), 'new_users': sorted(current_ids - previous_ids), 'identity_drift': drift, 'identity_basis': 'stable_id' if stable else 'login_only', 'note': '记录数不是用户数：同一来源被编辑不产生新用户；登录名变化若无稳定 user id，只记为 identity_drift 供人工复核'}

def _current_recommendation(chain: Dict[str, Any], judgments: List[Dict[str, Any]]) -> Dict[str, Any]:
    nodes = chain.get('nodes') if isinstance(chain.get('nodes'), dict) else {}
    business = nodes.get('business') if isinstance(nodes.get('business'), dict) else {}
    gate = business.get('gate') if isinstance(business.get('gate'), dict) else {}
    return {'question': chain.get('title'), 'recommendation': gate.get('decision') or business.get('statement') or chain.get('title'), 'decision_status': str(chain.get('status') or 'unknown'), 'confidence': chain.get('confidence'), 'judgments': len([item for item in judgments if isinstance(item, dict)])}

def _accepted_snapshot(study_dir: Path) -> Optional[Dict[str, Any]]:
    directory = _deltas_dir(study_dir) / DECISION_SNAPSHOTS_SUBDIR
    if not directory.is_dir():
        return None
    snapshots: List[Dict[str, Any]] = []
    for path in sorted(directory.glob('*.json')):
        payload = _load(path)
        if isinstance(payload, dict):
            payload['path'] = str(path)
            snapshots.append(payload)
    if not snapshots:
        return None
    snapshots.sort(key=lambda item: str(item.get('approved_at') or ''))
    return snapshots[-1]

def _differences(added: List[Dict[str, Any]], changed: List[Dict[str, Any]], deleted: List[Dict[str, Any]], counter_impact: List[Dict[str, Any]], accepted: Optional[Dict[str, Any]], evidence_hash: str) -> List[Dict[str, Any]]:
    differences: List[Dict[str, Any]] = []
    if counter_impact:
        differences.append({'kind': 'new_counter_evidence', 'record_ids': [item['record_id'] for item in counter_impact], 'detail': '新的反证材料出现：建议重审当前决定'})
    if changed:
        differences.append({'kind': 'changed_sources', 'record_ids': [item['source_id'] for item in changed], 'detail': '来源被编辑；旧版本内容与 hash 保留，不被覆盖'})
    if deleted:
        differences.append({'kind': 'deleted_sources', 'record_ids': [item['source_id'] for item in deleted], 'detail': '来源被删除；快照、hash 与获取权说明保留'})
    if added:
        differences.append({'kind': 'added_sources', 'record_ids': [item['source_id'] for item in added], 'detail': '新增来源记录；是否改变结论由人工判断'})
    if accepted and accepted.get('evidence_snapshot_hash') != evidence_hash:
        differences.append({'kind': 'snapshot_drift', 'record_ids': [], 'detail': '当前证据快照与已批准版本不同；已批准记录保持只读，需人工重审后另行追加版本'})
    return differences

def _freshness(study_dir: Path, *, extra_reason: str) -> Dict[str, Any]:
    """Staleness has two sources: a failed sync, or a broken canonical reference.

    The second is shared with :func:`decision_brief.stale_inputs`: the brief and
    the delta must never disagree about whether the decision is still current.
    """
    state = _state(study_dir)
    last_error_at = str(state.get('last_error_at') or '')
    last_success_at = str(state.get('last_success_at') or '')
    sync_failed = bool(last_error_at) and (not last_success_at or last_error_at > last_success_at)
    broken = decision_brief.stale_inputs(study_dir)
    stale = bool(sync_failed or broken)
    reason = str(state.get('last_error') or '') or extra_reason
    if broken and (not sync_failed):
        reason = '；'.join((str(item.get('detail')) for item in broken))
    return {'stale': stale, 'reason_code': 'STALE_SOURCE' if stale else None, 'last_success_at': last_success_at or None, 'stale_reasons': broken, 'freshness': {'status': 'stale' if stale else 'fresh', 'reason': reason, 'last_error_at': last_error_at or None, 'last_success_at': last_success_at or None}}

def _next_action(document: Dict[str, Any]) -> str:
    if document.get('stale'):
        return '来源不可达：先恢复授权导出并重跑 `askovo delta sync`；当前只能浏览上次可用结果，不能当作最新'
    if document.get('noop'):
        return '无变化：不需要重审；如需推进，补充新的授权来源或等待新素材'
    if document.get('needs_re_review'):
        return '新反证挑战当前决定：人工重审并在 `askovo delta approve` 中记录新决定；已批准记录保持只读，不会被自动推翻'
    if not document.get('accepted'):
        return '尚未有已批准决定：确认建议后运行 `askovo delta approve --by NAME`'
    return '增量已记录：按 review_basis 逐条核对受影响节点与反证'

def show(study_dir: Path, *, version: str='') -> Dict[str, Any]:
    """Return one delta version (default: latest), marked stale when the source failed."""
    study_dir = Path(study_dir).resolve()
    _study(study_dir)
    index = _index(study_dir)
    if not index:
        raise DeltaError('no delta snapshot yet; a delta needs at least one authorized export sync', 'INPUT_REQUIRED', 'run `askovo delta sync STUDY --file EXPORT.jsonl --authorized-by NAME`')
    wanted = str(version or '').strip()
    if wanted:
        matches = [item for item in index if item.get('version') == wanted]
        if not matches:
            raise DeltaError(f'unknown delta version {wanted!r}', 'INPUT_REQUIRED', 'run `askovo delta status STUDY` to list versions')
        entry = matches[0]
    else:
        entry = index[-1]
    directory = _deltas_dir(study_dir) / str(entry['version'])
    document = _load(directory / DELTA_NAME)
    if not isinstance(document, dict):
        raise DeltaError(f"delta artifact for {entry['version']} is unreadable", 'INTERNAL_ERROR', 're-run `askovo delta sync`')
    document = dict(document)
    document.update(_freshness(study_dir, extra_reason=''))
    document['next_required_action'] = _next_action(document)
    document['artifact_refs'] = [str(directory / name) for name in (EVIDENCE_NAME, SNAPSHOT_NAME, DELTA_NAME, DELTA_MD_NAME) if (directory / name).is_file()]
    document['markdown'] = render_markdown(document)
    return document

def status(study_dir: Path) -> Dict[str, Any]:
    """Version list plus freshness; a status always names a concrete next step."""
    study_dir = Path(study_dir).resolve()
    _study(study_dir)
    index = _index(study_dir)
    freshness = _freshness(study_dir, extra_reason='')
    state = _state(study_dir)
    if not index:
        return {'schema_version': SCHEMA_VERSION, 'study_id': str(_study(study_dir).get('study_id') or ''), 'state': 'no_data', 'versions': 0, 'latest_version': None, 'latest_at': None, 'last_success_at': freshness['last_success_at'], 'stale': freshness['stale'], 'reason_code': freshness['reason_code'], 'freshness': freshness['freshness'], 'next_required_action': 'askovo delta sync STUDY --file EXPORT.jsonl --authorized-by NAME', 'boundary': BOUNDARY}
    latest = index[-1]
    return {'schema_version': SCHEMA_VERSION, 'study_id': str(state.get('study_id') or ''), 'state': 'needs_re_review' if latest.get('needs_re_review') else 'ready', 'versions': len(index), 'latest_version': latest.get('version'), 'latest_at': latest.get('generated_at'), 'last_success_at': freshness['last_success_at'], 'stale': freshness['stale'], 'reason_code': freshness['reason_code'], 'freshness': freshness['freshness'], 'counts': latest.get('counts') or {}, 'needs_re_review': bool(latest.get('needs_re_review')), 'versions_detail': index, 'next_required_action': '先修复来源并重跑 `askovo delta sync`' if freshness['stale'] else '人工重审新反证，然后 `askovo delta approve --by NAME`' if latest.get('needs_re_review') else '增量已就绪；按需 `askovo delta show` 查看差异', 'boundary': BOUNDARY}

def approve(study_dir: Path, *, by: str='', approval_ref: str='', option: str='', decision_id: str='') -> Dict[str, Any]:
    """Record a human approval as a DecisionSnapshot (a declaration, not a proof)."""
    study_dir = Path(study_dir).resolve()
    study = _study(study_dir)
    operator = str(by or '').strip()
    if not operator:
        raise DeltaError('approving a decision requires a named human (--by NAME)', 'AUTH_REQUIRED', 'the CLI records a declaration; a model must never sign a decision')
    snapshot = _latest_snapshot(study_dir)
    if snapshot is None:
        raise DeltaError('no delta snapshot to approve', 'INPUT_REQUIRED', 'run `askovo delta sync` first')
    document = _load(snapshot['dir'] / DELTA_NAME) or {}
    directory = _deltas_dir(study_dir) / DECISION_SNAPSHOTS_SUBDIR
    directory.mkdir(parents=True, exist_ok=True)
    existing = sorted(directory.glob('*.json'))
    wanted = str(decision_id or '').strip() or f'DS-{len(existing) + 1:03d}'
    path = directory / f'{wanted}.json'
    if path.exists():
        raise DeltaError(f'decision snapshot {wanted} already exists', 'POLICY_DENIED', 'approved decisions are append-only; record a new version instead')
    current = document.get('current') or {}
    payload = {'schema': SNAPSHOT_SCHEMA, 'schema_version': SCHEMA_VERSION, 'kind': 'askovo.decision-snapshot', 'decision_id': wanted, 'study_id': str(study.get('study_id') or ''), 'question': current.get('question'), 'scope': (document.get('source') or {}).get('filters') or {}, 'hypothesis_ids': [], 'evidence_snapshot_hash': snapshot['snapshot'].get('evidence_snapshot_hash'), 'recommendation_snapshot_hash': snapshot['snapshot'].get('recommendation_snapshot_hash'), 'chosen_option': str(option or '').strip() or None, 'approval_ref': str(approval_ref or '').strip() or None, 'approved_at': _now(), 'approved_by': operator, 'identity_basis': 'declaration_only', 'next_validation': list(document.get('review_basis') or []), 'validation_receipts': [], 'supersedes': _previous_decision_id(existing), 'current_review_status': 'approved', 'version': snapshot['version'], 'needs_re_review_at_approval': bool(document.get('needs_re_review')), 'note': 'approval_ref 的身份真实性依赖实际签核机制；CLI 自填人名只算声明，不构成业务批准证明', 'boundary': BOUNDARY}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {'status': 'approved', 'decision_id': wanted, 'path': str(path), 'approval_ref': payload['approval_ref'], 'approved_by': operator, 'approved_at': payload['approved_at'], 'chosen_option': payload['chosen_option'], 'evidence_snapshot_hash': payload['evidence_snapshot_hash'], 'identity_basis': payload['identity_basis'], 'next_required_action': '已记录声明式批准；后续增量只会提示 needs_re_review，不会自动推翻该记录'}

def _previous_decision_id(existing: List[Path]) -> Optional[str]:
    if not existing:
        return None
    return existing[-1].stem
