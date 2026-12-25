from __future__ import annotations
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import decision_brief
import issue_structuring
from dataclasses import MISSING as _LAZY_DEFAULT

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

def _sha_text(value: str) -> str:
    return 'sha256:' + hashlib.sha256(value.encode('utf-8')).hexdigest()

def _digest(payload: Any) -> str:
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(blob.encode('utf-8')).hexdigest()

def _study(study_dir: Path) -> Dict[str, Any]:
    path = Path(study_dir).resolve() / 'study.json'
    if not path.is_file():
        raise DeltaError(f'study.json not found under {Path(study_dir).resolve()}', 'INPUT_REQUIRED', 'run `askovo do` first')
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise DeltaError(f'cannot read study.json: {exc}', 'INTERNAL_ERROR')
    if not isinstance(payload, dict):
        raise DeltaError('study.json must be an object', 'INTERNAL_ERROR')
    return payload

def _load(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return None

def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    items: List[Dict[str, Any]] = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            items.append(item)
    return items

def _issue_ref(raw: Dict[str, Any]) -> str:
    url = str(raw.get('html_url') or raw.get('url') or '')
    import re
    match = re.search('github\\.com/([^/]+)/([^/]+)/issues/(\\d+)', url)
    if match:
        return f'github:{match.group(1)}/{match.group(2)}#{match.group(3)}'
    return f"github:{raw.get('id') or raw.get('number') or ''}"

def _labels(raw: Dict[str, Any]) -> List[str]:
    names: List[str] = []
    for item in raw.get('labels') or []:
        if isinstance(item, dict) and item.get('name'):
            names.append(str(item['name']))
        elif isinstance(item, str) and item.strip():
            names.append(item.strip())
    return names

def _comments(raw: Dict[str, Any]) -> List[Dict[str, str]]:
    comments: List[Dict[str, str]] = []
    for comment in raw.get('comments') or []:
        if not isinstance(comment, dict):
            continue
        user = comment.get('user') if isinstance(comment.get('user'), dict) else {}
        comments.append({'author_ref': f"github:{user.get('login') or comment.get('author') or ''}", 'created_at': str(comment.get('created_at') or ''), 'body': str(comment.get('body') or '')})
    return comments

def _record(raw: Dict[str, Any], *, run_id: str, version: str) -> Dict[str, Any]:
    """One source record: identity is the source id, content is hashed separately."""
    user = raw.get('user') if isinstance(raw.get('user'), dict) else {}
    login = str(user.get('login') or raw.get('author') or '').strip().casefold()
    user_id = user.get('id')
    author_id = f'github-user:{user_id}' if user_id is not None and str(user_id).strip() != '' else f'login:{login}'
    record = {'source_id': f"github:{raw.get('id') or raw.get('number') or ''}", 'issue_ref': _issue_ref(raw), 'author_ref': f'github:{login}', 'author_login': login, 'author_id': author_id, 'author_association': str(raw.get('author_association') or ''), 'created_at': str(raw.get('created_at') or ''), 'updated_at': str(raw.get('updated_at') or ''), 'state': str(raw.get('state') or ''), 'title': str(raw.get('title') or ''), 'body': str(raw.get('body') or ''), 'labels': _labels(raw), 'comments': _comments(raw), 'visibility': str(raw.get('visibility') or 'public'), 'snapshot_version': version, 'run_id': run_id}
    record['content_hash'] = _sha_text(json.dumps({field: record[field] for field in CONTENT_FIELDS}, ensure_ascii=False, sort_keys=True, separators=(',', ':')))
    return record

def _evidence_text(records: List[Dict[str, Any]]) -> str:
    return ''.join((json.dumps(record, ensure_ascii=False, sort_keys=True) + '\n' for record in records))

def _deltas_dir(study_dir: Path) -> Path:
    return Path(study_dir).resolve() / DELTAS_RELATIVE

def _index(study_dir: Path) -> List[Dict[str, Any]]:
    return _read_jsonl(_deltas_dir(study_dir) / INDEX_NAME)

def _state(study_dir: Path) -> Dict[str, Any]:
    payload = _load(_deltas_dir(study_dir) / STATE_NAME)
    return payload if isinstance(payload, dict) else {}

def _save_state(study_dir: Path, state: Dict[str, Any]) -> None:
    path = _deltas_dir(study_dir) / STATE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

def _record_error(study_dir: Path, reason: str, reason_code: str) -> None:
    state = _state(study_dir)
    state.update({'schema_version': SCHEMA_VERSION, 'kind': 'askovo.delta-state', 'last_error_at': _now(), 'last_error': reason, 'last_error_code': reason_code})
    state.setdefault('last_success_at', None)
    state.setdefault('latest_version', None)
    _save_state(study_dir, state)

def _latest_snapshot(study_dir: Path) -> Optional[Dict[str, Any]]:
    index = _index(study_dir)
    if not index:
        return None
    entry = index[-1]
    version = str(entry.get('version') or '')
    if not version:
        return None
    directory = _deltas_dir(study_dir) / version
    snapshot = _load(directory / SNAPSHOT_NAME)
    if not isinstance(snapshot, dict):
        return None
    return {'version': version, 'dir': directory, 'snapshot': snapshot, 'records': _read_jsonl(directory / EVIDENCE_NAME), 'delta': _load(directory / DELTA_NAME) or {}}
