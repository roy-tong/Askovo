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

def accept(study_dir: Path, capture_id: str, *, by: str='', evidence_level: str='', corpus_role: str='open_scene', context_key: str='', from_text: str='page', concept_test: Optional[Path]=None, observation: str='') -> Dict[str, Any]:
    """Register one explicitly reviewed capture into canonical evidence.

    ``evidence_level`` is a requested cap only: the registered level is derived
    from the source type, the reviewed text and the reviewer's observation, and a
    request above the derivation is downgraded (``level_capped``).
    """
    study_dir = Path(study_dir).resolve()
    operator = str(by or '').strip()
    if not operator:
        raise CaptureReviewError('accepting a capture requires a named human reviewer (--by NAME)', 'AUTH_REQUIRED', 'a capture candidate never promotes itself into the evidence store')
    level = str(evidence_level or '').strip().upper()
    concept: Optional[Dict[str, Any]] = None
    if level == CAPTURE_CONCEPT_LEVEL:
        if concept_test is None:
            raise CaptureReviewError(f"a visible page cannot support evidence_level {level!r}: allowed {'/'.join(CAPTURE_EVIDENCE_LEVELS)} (cap {CAPTURE_LEVEL_CAP}); E3 requires a concept-test record via --concept-test", 'POLICY_DENIED', 'E3 需概念测试记录：--concept-test（写明 stimulus/sample_size/response_metric/result 的 JSON）；E4+/E5 需成交记录')
        concept = _load_concept_test(Path(concept_test))
    elif level and level not in CAPTURE_EVIDENCE_LEVELS:
        raise CaptureReviewError(f"a visible page cannot support evidence_level {level!r}: allowed {'/'.join(CAPTURE_EVIDENCE_LEVELS)} (cap {CAPTURE_LEVEL_CAP})", 'POLICY_DENIED', 'acceptance or payment needs concept tests (E3) or transactions (E4+/E5), not a page capture')
    if concept_test is not None and concept is None:
        concept = _load_concept_test(Path(concept_test))
    if str(observation or '').strip().lower() not in ('',) + OBSERVATION_MODES:
        raise CaptureReviewError(f'unknown --observation {observation!r}; choose from: ' + ', '.join(OBSERVATION_MODES), 'INPUT_REQUIRED', 'context = surroundings only; statement = one voiced statement; practice = an observed or documented current workflow/spend')
    if corpus_role not in CORPUS_ROLES:
        raise CaptureReviewError(f'unknown corpus_role {corpus_role!r}; choose from: ' + ', '.join(CORPUS_ROLES), 'INPUT_REQUIRED')
    if from_text not in ('page', 'ocr'):
        raise CaptureReviewError('--from must be page or ocr', 'INPUT_REQUIRED')
    try:
        with write_integrity.Transaction(study_dir, purpose=f'capture accept {capture_id}', meta={'capture_id': capture_id, 'operator': operator}) as txn:
            payload = _load_capture(study_dir, capture_id)
            capture_id = str(payload['capture_id'])
            status = str(payload.get('evidence_status') or 'candidate')
            if status == 'rejected':
                raise CaptureReviewError(f'capture {capture_id} was rejected on review and stays rejected', 'POLICY_DENIED', 'capture the page again if it must be re-reviewed')
            if status not in ('candidate', 'accepted'):
                raise CaptureReviewError(f'capture {capture_id} has unknown evidence_status {status!r}', 'INTERNAL_ERROR')
            records = _read_evidence(study_dir)
            by_id = {str(item.get('record_id')): item for item in records}
            record_id = f'cap-{capture_id}'
            if status == 'accepted':
                record = by_id.get(record_id)
                if record is None:
                    raise CaptureReviewError(f'capture {capture_id} is marked accepted but evidence record {record_id} is missing', 'INTERNAL_ERROR', 'restore the canonical record; an accepted flag alone is not success')
                join_errors = validate_evidence_record(study_dir, record)
                if join_errors:
                    raise CaptureReviewError('accepted capture/evidence join is invalid: ' + '; '.join(join_errors), 'INTERNAL_ERROR')
                plan_payload = _source_plan_payload(study_dir)
                if plan_payload is not None:
                    txn.add(SOURCE_PLAN_RELATIVE, plan_payload, mode='replace')
                    txn.commit()
                review = payload.get('review') if isinstance(payload.get('review'), dict) else {}
                return {'status': 'accepted', 'already_accepted': True, 'capture_id': capture_id, 'evidence_record_id': record_id, 'evidence_level': review.get('evidence_level') or level, 'requested_evidence_level': review.get('requested_evidence_level', ''), 'level_basis': review.get('level_basis', ''), 'level_derivation_version': review.get('level_derivation_version', LEVEL_DERIVATION_VERSION), 'level_observation': review.get('level_observation', ''), 'next_required_action': 'already accepted; analyze or collect the next gap'}
            if record_id in by_id:
                raise CaptureReviewError(f'evidence record {record_id} already exists while the capture is still a candidate', 'INTERNAL_ERROR', 'do not append OCR rows manually; remove the conflicting row or repair the reviewed join before acceptance')
            text = _capture_text(payload, from_text)
            platform = _validate_capture_material(study_dir, payload)
            derived = derive_capture_level(text, from_text, observation=observation, concept_test=concept)
            derived_level = str(derived['level'])
            effective = derived_level
            level_capped = False
            if level and LEVEL_ORDER[level] > LEVEL_ORDER[derived_level]:
                level_capped = True
            elif level:
                effective = level
            reviewed_at = _now()
            observation_mode = str(observation or '').strip().lower()
            record = _evidence_record(payload, level=effective, corpus_role=corpus_role, context_key=str(context_key or '').strip(), operator=operator, reviewed_at=reviewed_at, text=text, from_text=from_text, platform=platform, concept_test=concept, level_basis=str(derived['basis']), requested_level=level, observation=observation_mode)
            payload['evidence_status'] = 'accepted'
            payload['review'] = {'reviewed_by': operator, 'reviewed_at': reviewed_at, 'action': 'accepted', 'confirmation': 'named_human_accept', 'evidence_level': effective, 'corpus_role': corpus_role, 'context_key': str(context_key or '').strip(), 'from_text': from_text, 'evidence_record_id': record_id, 'requested_evidence_level': level, 'level_basis': str(derived['basis']), 'level_derivation_version': LEVEL_DERIVATION_VERSION, 'level_observation': observation_mode}
            if concept:
                payload['review']['concept_test'] = concept
            txn.add(EVIDENCE_RELATIVE, json.dumps(record, ensure_ascii=False) + '\n', mode='append')
            txn.add(CAPTURES_RELATIVE / f'{capture_id}.json', (json.dumps(payload, ensure_ascii=False, indent=2) + '\n').encode('utf-8'), mode='replace')
            txn.add(TRAIL_RELATIVE, json.dumps({'capture_id': capture_id, 'action': 'accepted', 'reviewed_by': operator, 'reviewed_at': reviewed_at, 'confirmation': 'named_human_accept', 'evidence_record_id': record_id, 'evidence_level': effective, 'corpus_role': corpus_role, 'context_key': str(context_key or '').strip(), 'from_text': from_text, 'requested_evidence_level': level, 'level_basis': str(derived['basis']), 'level_derivation_version': LEVEL_DERIVATION_VERSION, 'level_observation': observation_mode, 'source_url': record['source_url'], 'source_ref': record['source_ref'], 'screenshot_sha256': record['capture_screenshot_sha256'], 'text_sha256': record['capture_text_sha256'], 'ocr_text_sha256': record['capture_ocr_text_sha256'], 'reason': '', **({'concept_test': concept} if concept else {})}, ensure_ascii=False) + '\n', mode='append')
            plan_payload = _source_plan_payload(study_dir)
            if plan_payload is not None:
                txn.add(SOURCE_PLAN_RELATIVE, plan_payload, mode='replace')
            txn.commit()
            return {'status': 'accepted', 'already_accepted': False, 'capture_id': capture_id, 'evidence_record_id': record_id, 'evidence_level': effective, 'reviewed_by': operator, 'reviewed_at': reviewed_at, 'source_url': record['source_url'], 'source_ref': record['source_ref'], 'requested_evidence_level': level, 'level_basis': str(derived['basis']), 'level_derivation_version': LEVEL_DERIVATION_VERSION, 'level_capped': level_capped, 'level_observation': observation_mode, 'evidence_file': str(study_dir / EVIDENCE_RELATIVE), 'next_required_action': 'run `askovo analyze`; human review must still register any judgment/chain links — acceptance authors no business conclusion'}
    except write_integrity.IntegrityError as exc:
        raise CaptureReviewError(f'write integrity failure: {exc}', 'INTERNAL_ERROR', 'inspect the write journal; the review is recoverable') from exc

def reject(study_dir: Path, capture_id: str, *, by: str='', reason: str='') -> Dict[str, Any]:
    """Mark a candidate rejected; the evidence store is never touched."""
    study_dir = Path(study_dir).resolve()
    operator = str(by or '').strip()
    if not operator:
        raise CaptureReviewError('rejecting a capture requires a named human reviewer (--by NAME)', 'AUTH_REQUIRED')
    rationale = str(reason or '').strip()
    if not rationale:
        raise CaptureReviewError('reject needs --reason (why this page is not evidence)', 'INPUT_REQUIRED')
    try:
        with write_integrity.Transaction(study_dir, purpose=f'capture reject {capture_id}', meta={'capture_id': capture_id, 'operator': operator}) as txn:
            payload = _load_capture(study_dir, capture_id)
            capture_id = str(payload['capture_id'])
            status = str(payload.get('evidence_status') or 'candidate')
            if status == 'accepted':
                raise CaptureReviewError('an accepted capture cannot be rejected while its evidence remains', 'POLICY_DENIED', 'use the canonical correction/review flow; do not orphan evidence')
            if status == 'rejected':
                return {'status': 'rejected', 'already_rejected': True, 'capture_id': capture_id, 'evidence_written': False}
            reviewed_at = _now()
            payload['evidence_status'] = 'rejected'
            payload['review'] = {'reviewed_by': operator, 'reviewed_at': reviewed_at, 'action': 'rejected', 'confirmation': 'named_human_reject', 'reason': rationale}
            txn.add(CAPTURES_RELATIVE / f'{capture_id}.json', (json.dumps(payload, ensure_ascii=False, indent=2) + '\n').encode('utf-8'), mode='replace')
            txn.add(TRAIL_RELATIVE, json.dumps({'capture_id': capture_id, 'action': 'rejected', 'reviewed_by': operator, 'reviewed_at': reviewed_at, 'confirmation': 'named_human_reject', 'evidence_record_id': None, 'reason': rationale}, ensure_ascii=False) + '\n', mode='append')
            txn.commit()
            return {'status': 'rejected', 'capture_id': capture_id, 'evidence_written': False, 'next_required_action': 'candidate stays out of the evidence store'}
    except write_integrity.IntegrityError as exc:
        raise CaptureReviewError(f'write integrity failure: {exc}', 'INTERNAL_ERROR') from exc
