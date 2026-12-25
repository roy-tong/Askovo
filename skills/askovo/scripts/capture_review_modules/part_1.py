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

def _now() -> str:
    return sure_engine.now()

def _sha_text(text: str) -> str:
    return 'sha256:' + hashlib.sha256(text.encode('utf-8')).hexdigest()

def _bare_sha_text(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()

def _capture_path(study_dir: Path, capture_id: str) -> Path:
    wanted = str(capture_id or '').strip()
    if not wanted or wanted in {'.', '..'} or Path(wanted).name != wanted:
        raise CaptureReviewError('review needs a safe --capture <capture_id>', 'INPUT_REQUIRED', 'run `askovo capture list STUDY` to see candidate ids')
    return study_dir / CAPTURES_RELATIVE / f'{wanted}.json'

def _load_capture(study_dir: Path, capture_id: str) -> Dict[str, Any]:
    path = _capture_path(study_dir, capture_id)
    wanted = path.stem
    if not path.is_file():
        raise CaptureReviewError(f'unknown capture {wanted!r}', 'INPUT_REQUIRED', 'run `askovo capture list STUDY` to see candidate ids')
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise CaptureReviewError(f'cannot parse capture {wanted}: {type(exc).__name__}: {exc}', 'INTERNAL_ERROR', 'repair the capture document; refusing to review an unreadable file') from exc
    if not isinstance(payload, dict):
        raise CaptureReviewError(f'capture {wanted} is not a JSON object', 'INTERNAL_ERROR')
    if str(payload.get('capture_id') or '') != wanted:
        raise CaptureReviewError(f"capture id mismatch: filename is {wanted!r}, payload says {payload.get('capture_id')!r}", 'INTERNAL_ERROR')
    return payload

def _read_evidence(study_dir: Path) -> List[Dict[str, Any]]:
    try:
        return write_integrity.read_jsonl(study_dir / EVIDENCE_RELATIVE, missing_ok=True, label='canonical evidence store')
    except write_integrity.IntegrityError as exc:
        raise CaptureReviewError(str(exc), 'INTERNAL_ERROR', 'repair the evidence store; no review was written') from exc

def _source_plan_payload(study_dir: Path) -> Optional[bytes]:
    """Return a non-destructive source-plan update, or None when already declared."""
    path = study_dir / SOURCE_PLAN_RELATIVE
    rows: List[Dict[str, str]] = []
    fields: List[str] = list(_SOURCE_PLAN_FIELDS)
    if path.is_file():
        try:
            with path.open(encoding='utf-8-sig', newline='') as handle:
                reader = csv.DictReader(handle)
                fields = list(reader.fieldnames or fields)
                for required in _SOURCE_PLAN_FIELDS:
                    if required not in fields:
                        fields.append(required)
                rows = [dict(row) for row in reader if str(row.get('source_family') or '').strip()]
        except (OSError, csv.Error) as exc:
            raise CaptureReviewError(f'cannot read source plan {path}: {type(exc).__name__}: {exc}', 'INTERNAL_ERROR', 'repair source-plan.csv; refusing to overwrite an unreadable plan') from exc
    if any((str(row.get('source_family')) == SOURCE_FAMILY for row in rows)):
        return None
    rows.append({'corpus_role': 'open_scene', 'source_family': SOURCE_FAMILY, 'route_or_query': 'reviewed authorized visible page via local CDP (text/screenshot/OCR)', 'target_records': '1', 'cap_share': '0.50', 'access_status': 'candidate accepted by a named human reviewer', 'known_bias': 'operator-selected visible page; OCR can err; not a population sample'})
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction='ignore')
    writer.writeheader()
    for row in rows:
        writer.writerow({key: row.get(key, '') for key in fields})
    return output.getvalue().encode('utf-8')

def _capture_text(payload: Dict[str, Any], from_text: str) -> str:
    if from_text == 'ocr':
        ocr = payload.get('ocr') if isinstance(payload.get('ocr'), dict) else {}
        text = str(ocr.get('text') or '')
    else:
        text = str(payload.get('text') or '')
    if not text.strip():
        raise CaptureReviewError(f'this capture has no {from_text} text to register', 'INPUT_REQUIRED', 'choose --from with actual text, or reject the candidate; no text may be invented')
    return text

def derive_capture_level(text: str, from_text: str, observation: str='', concept_test: Optional[Dict[str, Any]]=None) -> Dict[str, Any]:
    """Derive the evidence level from source type, text substance and review mode.

    A self-declared level is never trusted: the reviewer can request a lower cap,
    never a higher level. A visible page is at most one voiced statement (E1) or
    a documented current practice (E2); E3 exists only through a concept-test
    record, and thin or context-only material stays E0.
    """
    normalized = str(observation or '').strip().lower()
    if normalized and normalized not in OBSERVATION_MODES:
        raise CaptureReviewError(f'unknown --observation {observation!r}; choose from: ' + ', '.join(OBSERVATION_MODES), 'INPUT_REQUIRED', 'context = surroundings only; statement = one voiced statement; practice = an observed or documented current workflow/spend')
    visible_chars = len(''.join(str(text or '').split()))
    inputs = {'from_text': from_text, 'observation': normalized or 'statement', 'visible_chars': visible_chars, 'min_substantive_chars': LEVEL_MIN_SUBSTANTIVE_CHARS, 'concept_test': bool(concept_test)}
    if concept_test:
        return {'level': CAPTURE_CONCEPT_LEVEL, 'basis': f"derived E3 from a concept-test record (n={concept_test.get('sample_size')}, metric={concept_test.get('response_metric')}); source={from_text}", 'inputs': inputs}
    if visible_chars < LEVEL_MIN_SUBSTANTIVE_CHARS:
        return {'level': 'E0', 'basis': f'derived E0: reviewed text has {visible_chars} visible characters (minimum {LEVEL_MIN_SUBSTANTIVE_CHARS}); a page fragment is context, not a voiced need or a practice', 'inputs': inputs}
    if normalized == 'context':
        return {'level': 'E0', 'basis': 'derived E0: the reviewer marked this material as surrounding context', 'inputs': inputs}
    if normalized == 'practice':
        if from_text == 'ocr':
            return {'level': 'E1', 'basis': 'derived E1: practice was marked, but OCR transcription cannot evidence a documented workflow/spend; use the human-read page text for E2', 'inputs': inputs}
        return {'level': 'E2', 'basis': 'derived E2: reviewer observed a documented current practice/workflow/spend on the page', 'inputs': inputs}
    return {'level': 'E1', 'basis': 'derived E1: one visible page statement (a voiced need/opinion); E2 requires an explicit --observation practice', 'inputs': inputs}

def _validate_capture_material(study_dir: Path, payload: Dict[str, Any]) -> str:
    """Verify that the reviewed bytes are the governed bytes that were captured."""
    capture_id = str(payload.get('capture_id') or '')
    if payload.get('schema') != CAPTURE_SCHEMA:
        raise CaptureReviewError(f"capture {capture_id} has unsupported schema {payload.get('schema')!r}", 'POLICY_DENIED', 'only governed page-capture candidates can be accepted')
    if payload.get('ack_terms') is not True:
        raise CaptureReviewError('capture has no explicit terms/authorization acknowledgement', 'AUTH_REQUIRED')
    if not str(payload.get('captured_at') or '').strip():
        raise CaptureReviewError('capture has no captured_at timestamp', 'INTERNAL_ERROR')
    original_url = str(payload.get('url') or '')
    source_url = str(payload.get('final_url') or original_url)
    original_platform = sure_engine._platform_for_capture_host(urllib.parse.urlparse(original_url).hostname or '')
    platform = sure_engine._platform_for_capture_host(urllib.parse.urlparse(source_url).hostname or '')
    if platform not in sure_engine.CDP_TARGET_HOSTS or original_platform != platform:
        raise CaptureReviewError('capture source is outside the approved CDP platform set or changed platform', 'POLICY_DENIED', 'Blocked platforms, changed platforms and arbitrary hosts never use the CDP exception')
    try:
        sure_engine._validate_cdp_target(platform, original_url)
        sure_engine._validate_cdp_target(platform, source_url)
    except ValueError as exc:
        raise CaptureReviewError(str(exc), 'POLICY_DENIED') from exc
    if str(payload.get('capture_platform') or '') != platform:
        raise CaptureReviewError('capture platform does not match its final URL', 'INTERNAL_ERROR')
    governance = payload.get('governance') if isinstance(payload.get('governance'), dict) else {}
    required_governance = {'scope': 'allowed_sources_matched', 'adapter': 'enabled', 'registry_review': 'current', 'challenge_check': 'passed', 'cdp_loopback': True}
    for (field, expected) in required_governance.items():
        if governance.get(field) != expected:
            raise CaptureReviewError(f'capture governance check {field!r} is missing or not passed', 'POLICY_DENIED', 're-capture through the governed capture page entry')
    text = str(payload.get('text') or '')
    if str(payload.get('text_sha256') or '') != _bare_sha_text(text):
        raise CaptureReviewError('page text hash mismatch; candidate may have changed', 'INTERNAL_ERROR')
    ocr = payload.get('ocr') if isinstance(payload.get('ocr'), dict) else {}
    ocr_text = str(ocr.get('text') or '')
    if str(ocr.get('text_sha256') or '') != _bare_sha_text(ocr_text):
        raise CaptureReviewError('OCR text hash mismatch; candidate may have changed', 'INTERNAL_ERROR')
    screenshot = study_dir / CAPTURES_RELATIVE / f'{capture_id}.png'
    if not screenshot.is_file():
        raise CaptureReviewError(f'capture screenshot is missing: {screenshot}', 'INTERNAL_ERROR')
    try:
        screenshot_hash = hashlib.sha256(screenshot.read_bytes()).hexdigest()
    except OSError as exc:
        raise CaptureReviewError(f'cannot read capture screenshot: {exc}', 'INTERNAL_ERROR') from exc
    if str(payload.get('screenshot_sha256') or '') != screenshot_hash:
        raise CaptureReviewError('screenshot hash mismatch; candidate may have changed', 'INTERNAL_ERROR')
    return platform

def _evidence_record(payload: Dict[str, Any], *, level: str, corpus_role: str, context_key: str, operator: str, reviewed_at: str, text: str, from_text: str, platform: str, concept_test: Optional[Dict[str, Any]]=None, level_basis: str='', requested_level: str='', observation: str='') -> Dict[str, Any]:
    """Reuse the existing import normalization for the canonical evidence fields."""
    capture_id = str(payload.get('capture_id') or '')
    capture_rel = str(CAPTURES_RELATIVE / f'{capture_id}.json')
    screenshot_rel = str(CAPTURES_RELATIVE / f'{capture_id}.png')
    ocr = payload.get('ocr') if isinstance(payload.get('ocr'), dict) else {}
    source_url = str(payload.get('final_url') or payload.get('url') or '')
    structured_rows = payload.get('structured_rows') if isinstance(payload.get('structured_rows'), list) else []
    structured_row = next((row for row in structured_rows if str(row.get('source_url') or '') == source_url), structured_rows[0] if structured_rows else {})
    created_at = str(structured_row.get('created_at') or payload.get('created_at') or '')
    author = str(structured_row.get('author') or payload.get('author') or '')
    row_url = str(structured_row.get('source_url') or source_url)
    basis = f'capture candidate {capture_id} ({source_url}); human-reviewed text source={from_text}; accepted by {operator}'
    if concept_test:
        basis += f"; E3 concept test: stimulus={concept_test.get('stimulus')}; n={concept_test.get('sample_size')}; metric={concept_test.get('response_metric')}; result={concept_test.get('result')}"
    raw = {'record_id': f'cap-{capture_id}', 'context_key': context_key, 'user_role': 'unknown', 'scene_trigger': 'unknown', 'task_outcome': 'unknown', 'current_substitute': 'unknown', 'friction_cost': 'unknown', 'consequence': 'unknown', 'evidence_level': level, 'evidence_basis': basis, 'corpus_role': corpus_role, 'source_family': SOURCE_FAMILY, 'source_ref': capture_rel, 'source_url': row_url, 'author': author, 'created_at': created_at, 'normalized_text_hash': _sha_text(text), 'text': text, 'claim_type': 'context' if level == 'E0' else 'need', 'evidence_form': 'self_report', 'method_id': 'capture_human_review', 'platform': 'web'}
    defaults = {'source_family': SOURCE_FAMILY, 'source_ref': capture_rel, 'claim_type': raw['claim_type'], 'evidence_form': 'self_report', 'method_id': 'capture_human_review', 'product_domain': 'unknown'}
    record = sure_engine._normalize_record(raw, 1, defaults)
    record['level_derivation_version'] = LEVEL_DERIVATION_VERSION
    record['level_basis'] = level_basis
    record['requested_evidence_level'] = requested_level
    record['level_observation'] = observation
    record['source_content_type'] = str(structured_row.get('source_content_type') or 'unknown')
    provenance = {'platform': 'web', 'capture_id': capture_id, 'capture_url': str(payload.get('url') or ''), 'capture_final_url': source_url, 'capture_platform': platform, 'capture_screenshot': str(payload.get('screenshot') or ''), 'capture_screenshot_ref': screenshot_rel, 'capture_screenshot_sha256': str(payload.get('screenshot_sha256') or ''), 'capture_text_sha256': str(payload.get('text_sha256') or ''), 'capture_ocr_engine': str(ocr.get('engine') or ''), 'capture_ocr_text': str(ocr.get('text') or ''), 'capture_ocr_text_sha256': str(ocr.get('text_sha256') or ''), 'capture_text_source': from_text, 'captured_at': str(payload.get('captured_at') or ''), 'collected_at': str(payload.get('captured_at') or created_at), 'source_url': row_url, 'text_excerpt': text, 'reviewed_by': operator, 'reviewed_at': reviewed_at, 'human_review_status': 'reviewed', 'review_confirmation': 'named_human_accept', 'boundary': 'One authorized visible page; OCR may contain recognition errors. Human acceptance registers this record only: no prevalence, causality, product acceptance, payment, business decision, or decision adoption is inferred.'}
    for key in _PROVENANCE_FIELDS:
        record[key] = provenance[key]
    return record
