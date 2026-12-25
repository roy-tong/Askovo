from __future__ import annotations
import csv
import hashlib
import io
import json
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional
import sure_engine
import write_integrity
from dataclasses import MISSING as _LAZY_DEFAULT

def validate_evidence_record(study_dir: Path, record: Dict[str, Any]) -> List[str]:
    """Audit one capture evidence row and its reviewed source join.

    The CLI evidence gate calls this for every ``source_family=capture`` row, so
    manually appending an unreviewed OCR row cannot bypass ``capture accept``.
    """
    study_dir = Path(study_dir).resolve()
    record_id = str(record.get('record_id') or '<unknown>')
    errors: List[str] = []
    capture_id = str(record.get('capture_id') or '')
    if record_id != f'cap-{capture_id}' or not capture_id:
        return [f'{record_id} capture record_id/capture_id join is invalid']
    for field in ('reviewed_by', 'reviewed_at', 'source_url', 'capture_screenshot_ref', 'capture_screenshot_sha256', 'capture_text_sha256', 'capture_ocr_text_sha256'):
        if not str(record.get(field) or '').strip():
            errors.append(f'{record_id} missing reviewed capture provenance: {field}')
    if record.get('human_review_status') != 'reviewed':
        errors.append(f'{record_id} is not marked human_review_status=reviewed')
    if record.get('review_confirmation') != 'named_human_accept':
        errors.append(f'{record_id} has no named-human acceptance confirmation')
    try:
        payload = _load_capture(study_dir, capture_id)
        if payload.get('evidence_status') != 'accepted':
            errors.append(f'{record_id} source capture is not accepted')
        review = payload.get('review') if isinstance(payload.get('review'), dict) else {}
        if str(review.get('evidence_record_id') or '') != record_id:
            errors.append(f"{record_id} is not the capture's accepted evidence record")
        if str(review.get('reviewed_by') or '') != str(record.get('reviewed_by') or ''):
            errors.append(f'{record_id} reviewer differs from the capture review')
        if str(review.get('reviewed_at') or '') != str(record.get('reviewed_at') or ''):
            errors.append(f'{record_id} review timestamp differs from the capture review')
        record_level = str(record.get('evidence_level') or '')
        if record_level not in CAPTURE_EVIDENCE_LEVELS + (CAPTURE_CONCEPT_LEVEL,):
            errors.append(f'{record_id} exceeds the capture E0/E1/E2 level cap')
        if record_level == CAPTURE_CONCEPT_LEVEL:
            concept = review.get('concept_test') if isinstance(review.get('concept_test'), dict) else {}
            missing = [name for name in CONCEPT_TEST_FIELDS if not str(concept.get(name) or '').strip()]
            if missing:
                errors.append(f'{record_id} E3 record lacks a concept-test record: ' + ', '.join(missing))
        for (review_field, record_field) in (('evidence_level', 'evidence_level'), ('corpus_role', 'corpus_role'), ('context_key', 'context_key'), ('from_text', 'capture_text_source'), ('requested_evidence_level', 'requested_evidence_level'), ('level_basis', 'level_basis'), ('level_derivation_version', 'level_derivation_version'), ('level_observation', 'level_observation')):
            if str(review.get(review_field) or '') != str(record.get(record_field) or ''):
                errors.append(f'{record_id} {record_field} differs from the capture review')
        platform = _validate_capture_material(study_dir, payload)
        expected_ref = str(CAPTURES_RELATIVE / f'{capture_id}.json')
        if str(record.get('source_ref') or '') != expected_ref:
            errors.append(f'{record_id} source_ref must be {expected_ref}')
        comparisons = {'source_url': str(payload.get('final_url') or payload.get('url') or ''), 'capture_url': str(payload.get('url') or ''), 'capture_final_url': str(payload.get('final_url') or payload.get('url') or ''), 'captured_at': str(payload.get('captured_at') or ''), 'capture_screenshot_ref': str(CAPTURES_RELATIVE / f'{capture_id}.png'), 'capture_screenshot_sha256': str(payload.get('screenshot_sha256') or ''), 'capture_text_sha256': str(payload.get('text_sha256') or ''), 'capture_ocr_text_sha256': str((payload.get('ocr') or {}).get('text_sha256') or ''), 'capture_ocr_text': str((payload.get('ocr') or {}).get('text') or ''), 'capture_platform': platform}
        for (field, expected) in comparisons.items():
            if str(record.get(field) or '') != expected:
                errors.append(f'{record_id} {field} does not match its reviewed capture')
        selected_text = str((payload.get('ocr') or {}).get('text') or '') if record.get('capture_text_source') == 'ocr' else str(payload.get('text') or '')
        if str(record.get('text') or '') != selected_text:
            errors.append(f'{record_id} text differs from its reviewed page/OCR source')
        if str(record.get('normalized_text_hash') or '') != _sha_text(selected_text):
            errors.append(f'{record_id} normalized_text_hash does not match the reviewed text')
        derivation_version = str(record.get('level_derivation_version') or '')
        if derivation_version:
            if derivation_version != LEVEL_DERIVATION_VERSION:
                errors.append(f'{record_id} level derivation version {derivation_version!r} is unknown')
            concept_for_derive = review.get('concept_test') if isinstance(review.get('concept_test'), dict) else None
            try:
                derived = derive_capture_level(selected_text, str(review.get('from_text') or 'page'), observation=str(review.get('level_observation') or record.get('level_observation') or ''), concept_test=concept_for_derive)
            except CaptureReviewError as exc:
                errors.append(f'{record_id} level derivation failed: {exc}')
            else:
                if record_level != derived['level']:
                    errors.append(f"{record_id} evidence_level {record_level!r} does not match the derived level {derived['level']!r}; a self-declared level is not evidence")
                if not str(record.get('level_basis') or '').strip():
                    errors.append(f'{record_id} missing level_basis')
    except CaptureReviewError as exc:
        errors.append(f'{record_id} reviewed source validation failed: {exc}')
    return errors

def list_candidates(study_dir: Path) -> Dict[str, Any]:
    captures_dir = Path(study_dir).resolve() / CAPTURES_RELATIVE
    captures: List[Dict[str, Any]] = []
    if captures_dir.is_dir():
        for path in sorted(captures_dir.glob('*.json')):
            try:
                payload = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, json.JSONDecodeError):
                captures.append({'capture_id': path.stem, 'evidence_status': 'unreadable'})
                continue
            if not isinstance(payload, dict):
                continue
            captures.append({'capture_id': str(payload.get('capture_id') or path.stem), 'captured_at': payload.get('captured_at'), 'url': payload.get('url'), 'title': payload.get('title'), 'text_length': payload.get('text_length'), 'ocr_error': (payload.get('ocr') or {}).get('error') or '', 'evidence_status': payload.get('evidence_status') or 'candidate', 'record_id': f"cap-{payload.get('capture_id') or path.stem}"})
    return {'status': 'listed', 'captures': captures, 'note': 'candidates only; `capture accept --by NAME [--observation ...]` registers evidence; the evidence level is derived, not self-declared'}

def _load_concept_test(path: Path) -> Dict[str, Any]:
    """Load the reviewer-supplied concept-test record that is the only route to E3."""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except OSError as exc:
        raise CaptureReviewError(f'cannot read --concept-test {path}: {exc}', 'INPUT_REQUIRED', 'write the concept-test record as JSON before accepting E3') from exc
    except json.JSONDecodeError as exc:
        raise CaptureReviewError(f'--concept-test {path} is not valid JSON: {exc}', 'INPUT_REQUIRED') from exc
    if not isinstance(data, dict):
        raise CaptureReviewError('--concept-test must be a JSON object', 'INPUT_REQUIRED')
    missing = [name for name in CONCEPT_TEST_FIELDS if not str(data.get(name) or '').strip()]
    if missing:
        raise CaptureReviewError('concept-test record is missing: ' + ', '.join(missing), 'INPUT_REQUIRED', 'E3 概念测试必须写明 stimulus（给被试看的刺激物）、sample_size（有效样本数）、response_metric（读数指标）、result（读数结果）')
    try:
        sample_size = int(str(data.get('sample_size')).strip())
    except (TypeError, ValueError) as exc:
        raise CaptureReviewError('concept-test sample_size must be a positive integer', 'INPUT_REQUIRED') from exc
    if sample_size <= 0:
        raise CaptureReviewError('concept-test sample_size must be a positive integer', 'INPUT_REQUIRED')
    return {name: data.get(name) for name in CONCEPT_TEST_FIELDS}
