from __future__ import annotations
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import decision_brief
import issue_structuring
from dataclasses import MISSING as _LAZY_DEFAULT

def sync(study_dir: Path, file_path: Any, *, authorized_by: str='', since: str='', label: str='', question: str='') -> Dict[str, Any]:
    """Compare an authorized export with the latest snapshot; append a version on change.

    A no-op sync (identical export) creates no version. A failed sync records the
    error and leaves the previous snapshot readable and marked stale.
    """
    study_dir = Path(study_dir).resolve()
    study = _study(study_dir)
    operator = str(authorized_by or '').strip()
    if not operator:
        raise DeltaError('syncing an issue export requires a named authorizer (--authorized-by NAME)', 'AUTH_REQUIRED', "a human must confirm the export's access and data rights before it is read")
    source = Path(str(file_path or '')).resolve()
    try:
        if not source.is_file():
            raise DeltaError(f'export file not found: {source}', 'INPUT_REQUIRED', 'check the authorized export path; the previous snapshot is unchanged')
        rows = issue_structuring._parse_export(source)
    except (DeltaError, OSError, ValueError) as exc:
        _record_error(study_dir, str(exc), getattr(exc, 'reason_code', 'INPUT_REQUIRED'))
        raise
    filters = {'since': since or None, 'label': label or None}
    skipped_private = 0
    current: Dict[str, Dict[str, Any]] = {}
    for raw in rows:
        if not issue_structuring._visibility_ok(raw):
            skipped_private += 1
            continue
        created = str(raw.get('created_at') or '')
        if since and created and (created[:10] < str(since)):
            continue
        if label and str(label).lower() not in [name.lower() for name in _labels(raw)]:
            continue
        record = _record(raw, run_id='', version='')
        current[record['source_id']] = record
    records = [current[key] for key in sorted(current)]
    evidence_text = _evidence_text(records)
    evidence_hash = _sha_text(evidence_text)
    run_id = 'delta-' + evidence_hash[7:19]
    previous = _latest_snapshot(study_dir)
    prev_records: Dict[str, Dict[str, Any]] = {}
    if previous is not None:
        prev_records = {str(item.get('source_id')): item for item in previous['records']}
    prev_filters = (previous['snapshot'].get('filters') if previous else None) or {}
    filters_match = previous is not None and prev_filters == filters
    added = [current[key] for key in sorted(set(current) - set(prev_records))]
    deleted_ids = sorted(set(prev_records) - set(current))
    changed: List[Dict[str, Any]] = []
    for source_id in sorted(set(current) & set(prev_records)):
        old = prev_records[source_id]
        new = current[source_id]
        if old.get('content_hash') == new.get('content_hash'):
            continue
        fields = [field for field in CONTENT_FIELDS if old.get(field) != new.get(field)]
        previous_ref = f"{DELTAS_RELATIVE.as_posix()}/{(previous['version'] if previous else 'unknown')}/{EVIDENCE_NAME}#{source_id}"
        changed.append({'source_id': source_id, 'issue_ref': new.get('issue_ref'), 'previous_hash': old.get('content_hash'), 'current_hash': new.get('content_hash'), 'previous_updated_at': old.get('updated_at'), 'current_updated_at': new.get('updated_at'), 'previous_author_ref': old.get('author_ref'), 'current_author_ref': new.get('author_ref'), 'previous_author_id': old.get('author_id'), 'current_author_id': new.get('author_id'), 'fields': fields, 'previous_ref': previous_ref})
    identity_drift = [{'source_id': item['source_id'], 'previous_author_ref': item['previous_author_ref'], 'current_author_ref': item['current_author_ref'], 'basis': 'login_only', 'detail': '登录名变化但无法证明是同一人：保留来源身份，不新增观测用户，需人工复核'} for item in changed if item['previous_author_id'] != item['current_author_id']]
    deletion_basis = 'same_window_export' if filters_match else 'no_previous_snapshot' if previous is None else 'not_asserted'
    deleted: List[Dict[str, Any]] = []
    if filters_match:
        deletions_state = _state(study_dir)
        for source_id in deleted_ids:
            old = prev_records[source_id]
            deleted.append({'source_id': source_id, 'issue_ref': old.get('issue_ref'), 'previous_hash': old.get('content_hash'), 'previous_ref': f"{DELTAS_RELATIVE.as_posix()}/{previous['version']}/{EVIDENCE_NAME}#{source_id}", 'author_ref': old.get('author_ref'), 'acquisition_basis': deletions_state.get('acquisition_basis') or 'human-authorized local export', 'retention_rule': deletions_state.get('retention_rule') or 'keep the snapshot with its hash; never re-read the source'})
    changed_ids = {item['source_id'] for item in added} | {item['source_id'] for item in changed}
    reasoning = _load(study_dir / CANONICAL_REF) or {}
    judgments = _load(study_dir / JUDGMENTS_RELATIVE) or []
    chains = [item for item in reasoning.get('chains') or [] if isinstance(item, dict)] if isinstance(reasoning, dict) else []
    chain = chains[0] if chains else {}
    affected = _affected_nodes(chains, changed_ids)
    registered_counter = set()
    for item in chains:
        registered_counter.update((str(value) for value in item.get('counter_evidence_ids') or []))
    for judgment in judgments if isinstance(judgments, list) else []:
        if isinstance(judgment, dict):
            registered_counter.update((str(value) for value in judgment.get('counter_evidence_ids') or []))
    counter_impact = [{'record_id': record_id, 'chain_id': chain.get('id'), 'issue_ref': (current.get(record_id) or prev_records.get(record_id) or {}).get('issue_ref'), 'why': '该记录被登记为反证，且本次增量新增或修改了它：建议重审当前决定'} for record_id in sorted(changed_ids & registered_counter)]
    signal = decision_brief.review_signal(chain, extra_counter_ids=[item['record_id'] for item in counter_impact])
    needs_re_review = bool(signal['needs_re_review'])
    changed_any = bool(added or changed or deleted)
    version = previous['version'] if previous is not None and (not changed_any) else _next_version(study_dir, evidence_hash)
    for record in records:
        record['snapshot_version'] = version
        record['run_id'] = run_id
    accepted = _accepted_snapshot(study_dir)
    differences = _differences(added, changed, deleted, counter_impact, accepted, evidence_hash)
    recommendation = _current_recommendation(chain, judgments)
    document: Dict[str, Any] = {'schema': SCHEMA, 'schema_version': SCHEMA_VERSION, 'kind': 'askovo.decision-delta', 'study_id': str(study.get('study_id') or ''), 'generated_at': _now(), 'version': version, 'supersedes': previous['version'] if previous else None, 'accepted_version': accepted.get('evidence_snapshot_hash') if accepted else None, 'has_changes': changed_any, 'noop': not changed_any, 'message': '无变化：来源身份与更新时间均与上一版本一致，未生成新版本' if not changed_any else f'新增 {len(added)}、变更 {len(changed)}、删除 {len(deleted)} 条来源记录', 'counts': {'added': len(added), 'changed': len(changed), 'deleted': len(deleted), 'unchanged': len(set(current) & set(prev_records)), 'total': len(records)}, 'deletion_basis': deletion_basis, 'added': added, 'changed': changed, 'deleted': deleted, 'identity': _identity(records, prev_records, identity_drift), 'affected_nodes': affected, 'counter_impact': counter_impact, 'needs_re_review': needs_re_review, 'review_basis': signal['reasons'], 'accepted': accepted, 'current': recommendation, 'differences': differences, 'decision_record_mutated': False, 'source': {'run_id': run_id, 'file': str(source), 'sha256': evidence_hash, 'authorized_by': operator, 'filters': filters, 'skipped_private': skipped_private, 'selection_bias': issue_structuring._selection_bias(since, label, len(records), skipped_private)}, 'boundary': BOUNDARY}
    document['digest'] = _digest({key: value for (key, value) in document.items() if key != 'generated_at'})
    document.update(_freshness(study_dir, extra_reason=''))
    document['next_required_action'] = _next_action(document)
    if changed_any:
        _write_version(study_dir, document, records, evidence_text, evidence_hash, operator=operator, filters=filters, question=question)
    else:
        document.update(_freshness(study_dir, extra_reason=''))
        document['last_checked_at'] = document['generated_at']
        document['next_required_action'] = _next_action(document)
    return document

def _next_version(study_dir: Path, evidence_hash: str) -> str:
    index = _index(study_dir)
    return f'v{len(index) + 1:03d}-{evidence_hash[7:19]}'

def _write_version(study_dir: Path, document: Dict[str, Any], records: List[Dict[str, Any]], evidence_text: str, evidence_hash: str, *, operator: str, filters: Dict[str, Any], question: str) -> None:
    version = str(document['version'])
    directory = _deltas_dir(study_dir) / version
    if directory.exists():
        raise DeltaError(f'snapshot version {version} already exists', 'INTERNAL_ERROR', 'versions are append-only; never overwrite history')
    directory.mkdir(parents=True, exist_ok=False)
    evidence_path = directory / EVIDENCE_NAME
    evidence_path.write_text(evidence_text, encoding='utf-8')
    snapshot = {'schema': SNAPSHOT_SCHEMA, 'schema_version': SCHEMA_VERSION, 'kind': 'askovo.decision-snapshot', 'decision_id': f"DS-{version.split('-')[0]}", 'study_id': document['study_id'], 'question': question or document.get('current', {}).get('question'), 'scope': document.get('source', {}).get('filters') or {}, 'hypothesis_ids': [], 'evidence_snapshot_hash': evidence_hash, 'recommendation_snapshot_hash': _sha_text(json.dumps(document.get('current') or {}, ensure_ascii=False, sort_keys=True)), 'chosen_option': (document.get('accepted') or {}).get('chosen_option'), 'approval_ref': None, 'approved_at': None, 'approved_by': None, 'identity_basis': 'declaration_only', 'next_validation': list(document.get('review_basis') or []), 'validation_receipts': [], 'supersedes': document.get('supersedes'), 'current_review_status': 'needs_re_review' if document['needs_re_review'] else 'proposed', 'generated_at': document['generated_at'], 'filters': filters, 'record_count': len(records), 'authorized_by': operator, 'source': document.get('source'), 'boundary': BOUNDARY}
    (directory / SNAPSHOT_NAME).write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (directory / DELTA_NAME).write_text(json.dumps({key: value for (key, value) in document.items() if key != 'markdown'}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    markdown = render_markdown(document)
    (directory / DELTA_MD_NAME).write_text(markdown, encoding='utf-8')
    report_dir = study_dir / REPORT_RELATIVE
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / DELTA_MD_NAME).write_text(markdown, encoding='utf-8')
    index_path = _deltas_dir(study_dir) / INDEX_NAME
    with index_path.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps({'version': version, 'supersedes': document.get('supersedes'), 'generated_at': document['generated_at'], 'evidence_snapshot_hash': evidence_hash, 'counts': document['counts'], 'needs_re_review': document['needs_re_review'], 'accepted_by': operator}, ensure_ascii=False) + '\n')
    state = _state(study_dir)
    state.update({'schema_version': SCHEMA_VERSION, 'kind': 'askovo.delta-state', 'last_checked_at': document['generated_at'], 'last_success_at': document['generated_at'], 'latest_version': version, 'last_error': None, 'last_error_code': None, 'last_error_at': None, 'acquisition_basis': 'human-authorized local export; no network read, no API call', 'retention_rule': 'keep the snapshot with its hash; the study owns the copy'})
    _save_state(study_dir, state)

def _affected_nodes(chains: List[Dict[str, Any]], changed_ids: set) -> List[Dict[str, Any]]:
    affected: Dict[str, Dict[str, Any]] = {}
    for chain in chains:
        chain_id = str(chain.get('id') or 'chain')
        nodes = chain.get('nodes') if isinstance(chain.get('nodes'), dict) else {}
        for (node_name, node) in nodes.items():
            if not isinstance(node, dict):
                continue
            for record_id in node.get('evidence_ids') or []:
                record_id = str(record_id)
                if record_id not in changed_ids:
                    continue
                entry = affected.setdefault(record_id, {'record_id': record_id, 'chain_id': chain_id, 'nodes': [], 'why': '该记录被 canonical 节点引用，来源变化会影响该节点'})
                if node_name not in entry['nodes']:
                    entry['nodes'].append(node_name)
    return [affected[key] for key in sorted(affected)]
