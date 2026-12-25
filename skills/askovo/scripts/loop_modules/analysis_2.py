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

def map_candidates(study_dir: Path, *, mappings: Any, by: str) -> Dict[str, Any]:
    """Validate host-supplied evidence mappings against collected candidates.

    The semantic link (which quote supports or contradicts which hypothesis) is
    supplied by a host agent or reviewer. This function only checks that the
    quote exists in a collected record, that the hypothesis is declared in
    ``study.json``, and that the stance is one of the allowed values.
    """
    operator = str(by or '').strip()
    if not operator:
        raise LoopError('evidence mapping requires a named operator')
    if not isinstance(mappings, list) or not mappings:
        raise LoopError('mappings must be a non-empty array')
    with _lock(study_dir):
        study_dir = Path(study_dir).resolve()
        state = load_state(study_dir)
        study = _study(study_dir)
        declared = {str(item.get('id')) for item in study.get('hypotheses') or [] if isinstance(item, dict)}
        record_gap: Dict[str, str] = {}
        for candidate in state.get('candidates') or []:
            if not isinstance(candidate, dict):
                continue
            for record_id in candidate.get('record_ids') or []:
                record_gap[str(record_id)] = str(candidate.get('gap_key'))
        record_bodies: Dict[str, str] = {}
        for candidate in state.get('candidates') or []:
            if not isinstance(candidate, dict):
                continue
            platform = str(candidate.get('platform') or '')
            run_id = str(candidate.get('run_id') or '')
            if not platform or not run_id:
                continue
            raw_path = study_dir / '02-data' / 'raw' / platform / f'{run_id}.jsonl'
            if not raw_path.is_file():
                continue
            for line in raw_path.read_text(encoding='utf-8').splitlines():
                if not line.strip():
                    continue
                try:
                    envelope = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(envelope, dict):
                    continue
                record_id = str(envelope.get('source_record_id') or '')
                if not record_id:
                    continue
                source_fields = envelope.get('source_fields')
                title = str(source_fields.get('title') or '') if isinstance(source_fields, dict) else ''
                body = '\n\n'.join((part for part in (title, str(envelope.get('text') or '')) if part))
                record_bodies.setdefault(record_id, body)
        prepared: List[Dict[str, Any]] = []
        existing = len(state.get('mappings') or [])
        for (index, raw) in enumerate(mappings, start=1):
            if not isinstance(raw, dict):
                raise LoopError(f'mapping {index} must be an object')
            hypothesis_id = str(raw.get('hypothesis_id') or '').strip()
            if hypothesis_id not in declared:
                raise LoopError(f'mapping {index}: unknown hypothesis {hypothesis_id!r}; declare it in study.json')
            record_id = str(raw.get('record_id') or '').strip()
            if record_id not in record_gap:
                raise LoopError(f'mapping {index}: record {record_id!r} is not among collected candidates')
            quote = str(raw.get('quote') or '').strip()
            if len(quote) < 5:
                raise LoopError(f'mapping {index}: quote must be at least 5 characters')
            body = record_bodies.get(record_id)
            if body is None:
                raise LoopError(f'mapping {index}: record {record_id!r} has no collected text to verify the quote against')
            if quote.casefold() not in body.casefold():
                raise LoopError(f'mapping {index}: quote not found in record {record_id!r}; quotes must be verbatim passages of the collected record')
            stance = str(raw.get('stance') or '').strip()
            if stance not in MAPPING_STANCES:
                raise LoopError(f'mapping {index}: stance must be one of: ' + ', '.join(MAPPING_STANCES))
            prepared.append({'id': f'M{existing + index:02d}', 'gap_key': record_gap[record_id], 'record_id': record_id, 'hypothesis_id': hypothesis_id, 'stance': stance, 'quote': quote[:500], 'locator': str(raw.get('locator') or record_id), 'by': operator, 'at': _now(), 'level': 'host_supplied_mapping'})
        state.setdefault('mappings', []).extend(prepared)
        state['updated_at'] = _now()
        _save(state_path(study_dir), state)
        _save(mappings_path(study_dir), _mappings_document(state))
        return {'status': 'mapped', 'added': len(prepared), 'total': len(state.get('mappings') or []), 'path': str(mappings_path(study_dir)), 'by_gap': {gap: sum((1 for item in prepared if item['gap_key'] == gap)) for gap in sorted({item['gap_key'] for item in prepared})}}
