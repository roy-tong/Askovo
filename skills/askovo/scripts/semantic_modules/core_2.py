from __future__ import annotations
import argparse
import contextlib
import hashlib
import io
import json
import math
import os
import re
import sys
import unicodedata
import uuid
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
import observation
import study_context
import write_integrity

def deterministic_critique(candidate: Dict[str, Any], pool: Sequence[Dict[str, Any]], text_of: Callable[[Dict[str, Any]], str]) -> Dict[str, Any]:
    cited = {ref['record_id'] for ref in candidate['evidence_refs']}
    cited_records = [record for record in pool if record_id(record) in cited]
    platforms: Dict[str, int] = {}
    levels: Dict[str, int] = {}
    for record in cited_records:
        platforms[record_platform(record)] = platforms.get(record_platform(record), 0) + 1
        levels[record_level(record)] = levels.get(record_level(record), 0) + 1
    corpus_platforms: Dict[str, int] = {}
    for record in pool:
        corpus_platforms[record_platform(record)] = corpus_platforms.get(record_platform(record), 0) + 1
    gaps: List[str] = []
    missing = [platform for (platform, count) in sorted(corpus_platforms.items()) if platform not in platforms and count >= 2]
    if missing:
        gaps.append('未覆盖平台：' + '、'.join(missing))
    if len(platforms) == 1 and len(corpus_platforms) > 1:
        gaps.append('候选只来自一个平台，跨平台一致性未检验')
    if len(levels) == 1 and len(levels):
        gaps.append('候选只来自 %s 级记录，缺少其他证据等级' % next(iter(levels)))
    gaps.append('引用 %d 条记录，不能说明总体比例、需求强度或市场大小' % len(cited))
    candidate_terms = set(_terms(candidate['statement']))
    for ref in candidate['evidence_refs']:
        candidate_terms.update(_terms(ref['quote']))
    counterexamples: List[Dict[str, Any]] = []
    for record in pool:
        if record_id(record) in cited:
            continue
        if not candidate_terms.intersection(_terms(text_of(record))):
            continue
        for sentence in re.split('[。！？；\\n.!?;]+', text_of(record)):
            excerpt = sentence.strip()
            if len(excerpt) < MIN_QUOTE_CHARS or not _CONTRAST_RE.search(excerpt):
                continue
            counterexamples.append({'record_id': record_id(record), 'quote': excerpt[:300], 'note': '含转折或否定标记，可能削弱该候选；需要人工判断语义', 'source': 'deterministic_scan'})
            break
        if len(counterexamples) >= 5:
            break
    if not counterexamples:
        gaps.append('确定性扫描没有找到同主题反例；这不等于没有反例')
    return {'counterexamples': counterexamples, 'coverage_gaps': gaps, 'alternative_explanations': [], 'needs_more_evidence': list(gaps), 'platforms': dict(sorted(platforms.items())), 'evidence_levels': dict(sorted(levels.items())), 'status': 'deterministic'}

def _validate_counterexamples(items: Any, records: Dict[str, Dict[str, Any]], invalid: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not isinstance(items, list):
        return []
    valid: List[Dict[str, Any]] = []
    for (index, item) in enumerate(items):
        if not isinstance(item, dict):
            invalid.append({'index': index, 'reason': 'counterexample must be an object'})
            continue
        rid = str(item.get('record_id') or '').strip()
        quote = str(item.get('quote') or '').strip()
        if rid not in records:
            invalid.append({'index': index, 'reason': 'unknown record_id %r' % rid})
            continue
        if len(quote) < MIN_QUOTE_CHARS or not quote_matches(quote, record_text(records[rid])):
            invalid.append({'index': index, 'reason': 'quote is not a substring of %r' % rid})
            continue
        valid.append({'record_id': rid, 'quote': quote, 'note': str(item.get('note') or '').strip(), 'source': 'model'})
    return valid

def render_markdown(document: Dict[str, Any], critic: Dict[str, Any], report: Dict[str, Any]) -> str:
    lines = ['# 语义候选（未验证）', '', '- 状态：全部 `unverified`；模型只扩大召回，不写证据等级、不作需求判断。', '- 模型：`%s`；记录：%d；批次：%d' % (document.get('model'), document.get('records', 0), len(report.get('batches') or [])), '- 选择：%s' % json.dumps(report.get('selection') or {}, ensure_ascii=False), '']
    entries = critic.get('candidates') or {}
    for candidate in document.get('candidates') or []:
        critique = entries.get(candidate['candidate_id']) or {}
        lines.extend(['## [%s] %s' % (candidate['kind'], candidate['candidate_id']), '', candidate['statement'], '', '引用：'])
        for ref in candidate.get('evidence_refs') or []:
            lines.append('- `%s`（%s / %s）：%s' % (ref['record_id'], ref.get('platform'), ref.get('evidence_level'), ref['quote']))
        lines.extend(['', '未知：'])
        lines.extend(('- ' + item for item in candidate.get('unknowns') or []))
        if critique.get('counterexamples'):
            lines.extend(['', '可能反例：'])
            for item in critique['counterexamples']:
                lines.append('- `%s`：%s（%s）' % (item['record_id'], item['quote'], item.get('note') or '需要人工判断'))
        if critique.get('coverage_gaps'):
            lines.extend(['', '覆盖缺口：'])
            lines.extend(('- ' + item for item in critique['coverage_gaps']))
        if critique.get('alternative_explanations'):
            lines.extend(['', '替代解释：'])
            lines.extend(('- ' + item for item in critique['alternative_explanations']))
        if critique.get('needs_more_evidence'):
            lines.extend(['', '还需要：'])
            lines.extend(('- ' + item for item in critique['needs_more_evidence']))
        lines.append('')
    lines.extend(['## 边界', '', document.get('boundary') or BOUNDARY, '', '要进入证据路径：先 `askovo semantic review` 具名 accept，再 `askovo semantic export` 生成 E2 观察，最后由 `askovo observation export` 写入观察导出；任何一步都不自动进 `evidence.jsonl`。', ''])
    return '\n'.join(lines)

def support_for(document: Dict[str, Any], candidate: Dict[str, Any], critique: Dict[str, Any], support_doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    candidate_id = str(candidate.get('candidate_id') or '')
    entry = (support_doc.get('candidates') or {}).get(candidate_id)
    if not isinstance(entry, dict):
        return None
    if str(entry.get('candidate_hash') or '') != _sha(_canonical(candidate)):
        return None
    if str(entry.get('critic_hash') or '') != _sha(_canonical(critique)):
        return None
    return entry.get('support') if isinstance(entry.get('support'), dict) else None

def list_semantics(study_dir: Path) -> Dict[str, Any]:
    document = load_candidates(study_dir)
    critic = load_critic(study_dir)
    latest = review_state(load_reviews(study_dir))
    rows = []
    for candidate in document.get('candidates') or []:
        candidate_id = candidate['candidate_id']
        critique = (critic.get('candidates') or {}).get(candidate_id) or {}
        review = latest.get(candidate_id) or {}
        review['stale'] = bool(review.get('candidate_hash') and review['candidate_hash'] != _sha(_canonical(candidate)))
        rows.append({'candidate_id': candidate_id, 'kind': candidate['kind'], 'statement': candidate['statement'], 'refs': len(candidate.get('evidence_refs') or []), 'platforms': sorted({ref.get('platform') or 'unknown' for ref in candidate.get('evidence_refs') or []}), 'unknowns': candidate.get('unknowns') or [], 'critic': {'status': critique.get('status') or 'missing', 'counterexamples': len(critique.get('counterexamples') or []), 'coverage_gaps': critique.get('coverage_gaps') or [], 'alternative_explanations': critique.get('alternative_explanations') or [], 'needs_more_evidence': critique.get('needs_more_evidence') or []}, 'review': {'decision': review.get('decision') or 'unreviewed', 'reviewer': review.get('reviewer') or '', 'reviewed_at': review.get('reviewed_at') or '', 'note': review.get('note') or '', 'stale': review.get('stale', False)}})
    return {'status': 'listed', 'model': document.get('model'), 'records': document.get('records'), 'candidates': rows, 'critic_status': critic.get('status'), 'reviewed': sum((1 for row in rows if row['review']['decision'] != 'unreviewed')), 'boundary': document.get('boundary') or BOUNDARY}

def _study_product(study_dir: Path) -> str:
    path = Path(study_dir) / 'study.json'
    try:
        study = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return 'unspecified_corpus_product'
    if isinstance(study.get('product'), str) and study['product'].strip():
        return study['product'].strip()
    if isinstance(study.get('product'), dict):
        name = str(study['product'].get('name') or '').strip()
        if name:
            return name
    title = str(study.get('title') or '').strip()
    return title or 'unspecified_corpus_product'

def _print(payload: Dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if 'candidates' in payload and isinstance(payload['candidates'], list):
        print('候选：%d（模型 %s，记录 %s）' % (len(payload['candidates']), payload.get('model'), payload.get('records')))
        for row in payload['candidates']:
            print('- [%s] %s  %s' % (row['kind'], row['candidate_id'], row['statement']))
            print('  引用 %d 条；critic %s；review %s%s' % (row['refs'], row['critic']['status'], row['review']['decision'], ' by ' + row['review']['reviewer'] if row['review']['reviewer'] else ''))
            if row['critic']['coverage_gaps']:
                print('  覆盖缺口：' + '；'.join(row['critic']['coverage_gaps'][:2]))
        return
    print(json.dumps(payload, ensure_ascii=False, indent=2))

def cmd_list(args: argparse.Namespace) -> int:
    try:
        payload = list_semantics(Path(args.study_dir))
    except SemanticError as exc:
        print('ERROR: %s' % exc, file=sys.stderr)
        return 2
    _print(payload, bool(getattr(args, 'json', False)))
    return 0

def cmd_support(args: argparse.Namespace) -> int:
    try:
        payload = assess_support(Path(args.study_dir), args.candidate, entailment=args.entailment, context_intact=args.context == 'intact', generalization_risk=args.generalization_risk, reviewer=args.reviewer, checker=args.checker, note=args.note or '', override=bool(args.override))
    except SemanticError as exc:
        print('ERROR: %s%s' % (exc, '\n' + exc.suggestion if exc.suggestion else ''), file=sys.stderr)
        return 2
    _print(payload, bool(getattr(args, 'json', False)))
    return 0

def cmd_validate(args: argparse.Namespace) -> int:
    try:
        document = json.loads(Path(args.file).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        print('ERROR: %s' % exc, file=sys.stderr)
        return 2
    records = records_by_id(load_records(Path(args.study_dir)))
    errors = validate_candidate_document(document, records)
    payload = {'file': str(args.file), 'ok': not errors, 'errors': errors}
    if getattr(args, 'json', False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif errors:
        print('校验失败：%s' % args.file)
        for item in errors:
            print('  - %s' % item)
    else:
        print('校验通过：%s（%d 条候选）' % (args.file, len(document.get('candidates') or [])))
    return 0 if not errors else 1
