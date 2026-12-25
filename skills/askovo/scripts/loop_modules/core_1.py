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

def bind_cli(module: Any) -> None:
    """Bind the running ``askovo`` module so the loop reuses its audit logic."""
    global _CLI
    _CLI = module

def _load_cli_module() -> Any:
    path = Path(__file__).with_name('askovo.py')
    spec = importlib.util.spec_from_file_location('askovo_cli', path)
    if spec is None or spec.loader is None:
        raise LoopError(f'cannot load {path} beside research_loop.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault('askovo_cli', module)
    spec.loader.exec_module(module)
    return module

def cli_module() -> Any:
    global _CLI
    if _CLI is None:
        running = sys.modules.get('__main__')
        if running is not None and Path(getattr(running, '__file__', '') or '').name == 'askovo.py':
            _CLI = running
        else:
            _CLI = _load_cli_module()
    return _CLI

def _now() -> str:
    return datetime.now().isoformat(timespec='seconds')

def _sha(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()

def _load_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding='utf-8'))

def _placeholder(value: Any) -> bool:
    text = str(value or '').strip().casefold()
    if not text:
        return True
    if text in PLACEHOLDERS:
        return True
    return text.startswith(('tbd', 'todo', '待填写', '待确认', '待补充'))

def _seed(value: Any, limit: int=80) -> str:
    text = ' '.join(str(value or '').split())
    return text[:limit].strip()

def state_path(study_dir: Path) -> Path:
    return Path(study_dir).resolve() / STATE_RELATIVE

def evaluations_path(study_dir: Path) -> Path:
    return Path(study_dir).resolve() / EVALUATIONS_RELATIVE

def mappings_path(study_dir: Path) -> Path:
    return Path(study_dir).resolve() / MAPPINGS_RELATIVE

def executions_path(study_dir: Path) -> Path:
    return Path(study_dir).resolve() / EXECUTIONS_RELATIVE

def gap_state(state: Dict[str, Any], key: str) -> str:
    """Return the lifecycle state of one gap.

    States are ``open → collected → analyzed → resolved / unresolvable``.
    A collected candidate is never treated as a resolved gap: only an explicit
    assessment (or a later rule-based check) may close it. Loop state written
    by older versions has no ``gap_states`` map, so candidates fall back to
    ``collected`` instead of ``resolved``.
    """
    entry = (state.get('gap_states') or {}).get(str(key))
    if isinstance(entry, dict) and entry.get('state') in GAP_STATES:
        return str(entry['state'])
    for candidate in state.get('candidates') or []:
        if isinstance(candidate, dict) and str(candidate.get('gap_key')) == str(key):
            return 'collected'
    return 'open'

def _set_gap_state(state: Dict[str, Any], key: str, new_state: str, **extra: Any) -> None:
    if new_state not in GAP_STATES:
        raise LoopError(f'unknown gap state {new_state!r}')
    states = state.setdefault('gap_states', {})
    entry = states.setdefault(str(key), {})
    entry['state'] = new_state
    entry['updated_at'] = _now()
    for (name, value) in extra.items():
        if value not in (None, '', [], {}):
            entry[name] = value

def _resolved_keys(state: Dict[str, Any]) -> set:
    """Gaps closed by an assessment; candidates alone never close a gap."""
    return {str(key) for key in state.get('gap_states') or {} if isinstance((state.get('gap_states') or {}).get(key), dict) and (state.get('gap_states') or {}).get(key, {}).get('state') == 'resolved'}

def _gap_state_counts(state: Dict[str, Any], gaps: List[Dict[str, Any]]) -> Dict[str, int]:
    counts = {name: 0 for name in GAP_STATES}
    for gap in gaps:
        counts[gap_state(state, str(gap.get('key')))] += 1
    return counts

def _slug(value: str) -> str:
    return re.sub('[^A-Za-z0-9_.-]+', '-', value).strip('-')[:80] or 'gap'

def _study(study_dir: Path) -> Dict[str, Any]:
    path = Path(study_dir).resolve() / 'study.json'
    if not path.is_file():
        raise LoopError(f'missing study.json under {study_dir}; run `askovo do` first')
    data = _load_json(path)
    if not isinstance(data, dict):
        raise LoopError('study.json must be an object')
    return data

def _reasoning(study_dir: Path) -> Dict[str, Any]:
    path = Path(study_dir).resolve() / '04-findings' / 'product-reasoning.json'
    if not path.is_file():
        raise LoopError('missing product-reasoning chain; run `askovo chain` first')
    data = _load_json(path)
    if not isinstance(data, dict):
        raise LoopError('product-reasoning.json must be an object')
    return data

def _save(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    (fd, name) = tempfile.mkstemp(prefix='.research-loop-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            out.write(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, str(path))
    finally:
        if os.path.exists(name):
            os.unlink(name)

def _lock(study_dir: Path):
    """POSIX cross-process lock; Windows keeps the state machine without fcntl."""
    try:
        import fcntl
    except ImportError:
        fcntl = None
    if fcntl is None:
        yield
        return
    path = state_path(study_dir).with_suffix('.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LoopError('research loop is already executing')
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)

def _configured_fixtures(study: Dict[str, Any]) -> Dict[str, str]:
    config = study.get('research_loop')
    if not isinstance(config, dict):
        return {}
    fixtures = config.get('fixtures')
    if not isinstance(fixtures, dict):
        return {}
    return {str(name).strip().lower(): str(value) for (name, value) in fixtures.items() if isinstance(value, str) and value.strip()}

def eligible_sources(study_dir: Path) -> List[Dict[str, Any]]:
    """Return platforms the study may collect from right now.

    A platform qualifies only when it is named in ``study.scope.allowed_sources``,
    exists in the platform catalog, is not blocked, and has either an enabled
    bundled adapter or an explicit offline fixture. Free-text allowed sources
    ("Synthetic interviews") are design language, not platforms.
    """
    study = _study(study_dir)
    scope = study.get('scope') if isinstance(study.get('scope'), dict) else {}
    allowed = scope.get('allowed_sources') if isinstance(scope.get('allowed_sources'), list) else []
    index = sure_engine.platform_index()
    fixtures = _configured_fixtures(study)
    adapters = study.get('source_adapters') if isinstance(study.get('source_adapters'), dict) else {}
    sources: List[Dict[str, Any]] = []
    for raw in allowed:
        name = str(raw or '').strip().lower()
        entry = index.get(name)
        if entry is None or entry.get('decision') == 'blocked':
            continue
        fixture_rel = fixtures.get(name)
        if fixture_rel:
            candidate = (Path(study_dir).resolve() / fixture_rel).resolve()
            try:
                candidate.relative_to(Path(study_dir).resolve())
            except ValueError:
                continue
            if candidate.is_file():
                sources.append({'platform': name, 'mode': 'fixture', 'fixture': str(candidate), 'reason': 'offline authorized export'})
            continue
        adapter = adapters.get(name) if isinstance(adapters, dict) else None
        if isinstance(adapter, dict) and adapter.get('enabled') and (entry.get('adapter') in ('github', 'reddit')):
            sources.append({'platform': name, 'mode': 'live', 'fixture': None, 'reason': f"enabled {entry.get('adapter')} adapter"})
    return sources

def _source_blockers(study_dir: Path) -> List[Dict[str, Any]]:
    """Explain why an allowed platform cannot be used, without inventing a route."""
    study = _study(study_dir)
    scope = study.get('scope') if isinstance(study.get('scope'), dict) else {}
    allowed = scope.get('allowed_sources') if isinstance(scope.get('allowed_sources'), list) else []
    index = sure_engine.platform_index()
    fixtures = _configured_fixtures(study)
    adapters = study.get('source_adapters') if isinstance(study.get('source_adapters'), dict) else {}
    blockers: List[Dict[str, Any]] = []
    for raw in allowed:
        name = str(raw or '').strip().lower()
        entry = index.get(name)
        if entry is None:
            continue
        if entry.get('decision') == 'blocked':
            blockers.append({'platform': name, 'reason': 'platform is blocked by the catalog: ' + str(entry.get('notes') or 'policy')})
            continue
        if fixtures.get(name):
            continue
        adapter = adapters.get(name) if isinstance(adapters, dict) else None
        if not isinstance(adapter, dict) or not adapter.get('enabled'):
            blockers.append({'platform': name, 'reason': 'no enabled adapter for live collection; import an authorized export instead'})
        elif entry.get('adapter') not in ('github', 'reddit'):
            blockers.append({'platform': name, 'reason': f"{entry.get('name') or name} has no bundled collector; import an authorized export"})
    return blockers

def _query_for(seed: Any, intent: str) -> str:
    """Compose a deterministic query: the study's own wording plus an intent hint."""
    base = _seed(seed)
    if not base:
        return ''
    hints = {'problem': ('problem', '问题'), 'solution': ('alternative workaround', '替代方案'), 'commercial': ('pricing subscription', '定价 付费'), 'counter': ('complaint refund cancel', '投诉 退款 取消')}
    (english, chinese) = hints.get(intent, ('', ''))
    hint = chinese if re.search('[\\u4e00-\\u9fff]', base) else english
    return _seed(f'{base} {hint}', 120) if hint else base

def _claim_gaps(payload: Dict[str, Any], require_counter: bool) -> List[Dict[str, Any]]:
    gaps: List[Dict[str, Any]] = []
    for claim in payload.get('claims') or []:
        if not isinstance(claim, dict):
            continue
        claim_id = str(claim.get('id') or '')
        verdict = str(claim.get('verdict') or '')
        chains = claim.get('chains') if isinstance(claim.get('chains'), dict) else {}
        missing = [name for name in ('problem', 'solution', 'commercial') if not (chains.get(name) or {}).get('ok')]
        seed_source = _seed(claim.get('title')) or _seed(claim.get('next_test'))
        reasons = '；'.join((str(item) for item in claim.get('reasons') or [])) or '证据链未闭合'
        if verdict in ('open', 'exceeds_evidence'):
            if missing:
                for name in missing:
                    intent = CHAIN_INTENT[name]
                    gaps.append({'key': f'claim:{claim_id}:{intent}', 'kind': 'exceeds_evidence' if verdict == 'exceeds_evidence' else 'open_claim', 'severity': 'high' if verdict == 'exceeds_evidence' else 'medium', 'intent': intent, 'judgment_id': claim_id, 'detail': f"{claim_id} {('声称已验证但超出证据' if verdict == 'exceeds_evidence' else '仍未定')}，缺 {name} 链证据：{reasons}", 'query_seed': _query_for(seed_source, intent)})
            elif require_counter and (not claim.get('counter_evidence')):
                gaps.append({'key': f'claim:{claim_id}:counter', 'kind': 'missing_counter', 'severity': 'high' if verdict == 'exceeds_evidence' else 'medium', 'intent': 'counter', 'judgment_id': claim_id, 'detail': f'{claim_id} 三条链已齐，但无反证', 'query_seed': _query_for(seed_source, 'counter')})
            else:
                gaps.append({'key': f'claim:{claim_id}:decision', 'kind': 'claim_needs_decision', 'severity': 'low', 'intent': 'counter', 'judgment_id': claim_id, 'detail': f'{claim_id} 证据链与反证已齐，缺的是判断写作而不是采集', 'query_seed': '', 'actionable': False})
        elif verdict == 'supported' and require_counter and (not claim.get('counter_evidence')):
            gaps.append({'key': f'claim:{claim_id}:counter', 'kind': 'missing_counter', 'severity': 'high', 'intent': 'counter', 'judgment_id': claim_id, 'detail': f'{claim_id} 已通过审计，但没有反证记录', 'query_seed': _query_for(seed_source, 'counter')})
    return gaps

def _node_gaps(study_dir: Path) -> List[Dict[str, Any]]:
    data = _reasoning(study_dir)
    chains = data.get('chains') if isinstance(data.get('chains'), list) else []
    gaps: List[Dict[str, Any]] = []
    for chain in chains:
        if not isinstance(chain, dict):
            continue
        chain_id = str(chain.get('id') or 'chain')
        nodes = chain.get('nodes') if isinstance(chain.get('nodes'), dict) else {}
        for node_name in sure_engine.REASONING_NODES:
            body = nodes.get(node_name)
            if not isinstance(body, dict):
                continue
            status = str(body.get('status') or '')
            if status in ('validated', 'rejected', 'deprioritized'):
                continue
            evidence_ids = [value for value in body.get('evidence_ids') or [] if str(value)]
            statement = body.get('statement')
            intent = NODE_INTENT.get(node_name, 'problem')
            if _placeholder(statement):
                gaps.append({'key': f'node:{chain_id}.{node_name}:write', 'kind': 'unwritten_node', 'severity': 'medium', 'intent': intent, 'chain_id': chain_id, 'node': node_name, 'detail': f'{chain_id}.{node_label(node_name)} 仍是占位文本，需要先写出判断', 'query_seed': '', 'actionable': False})
                continue
            if evidence_ids:
                continue
            gaps.append({'key': f'node:{chain_id}.{node_name}:{intent}', 'kind': 'node_without_evidence', 'severity': 'medium' if node_name in ('pain', 'need', 'business') else 'low', 'intent': intent, 'chain_id': chain_id, 'node': node_name, 'detail': f"{chain_id}.{node_label(node_name)} 是 {status or '未知'}，没有任何证据", 'query_seed': _query_for(statement, intent)})
    return gaps

def node_label(node: str) -> str:
    return str(sure_engine.REASONING_NODE_LABELS.get(node, node))

def _coverage_gaps(study: Dict[str, Any], payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    gaps: List[Dict[str, Any]] = []
    gates = study.get('quality_gates') if isinstance(study.get('quality_gates'), dict) else {}
    signals = payload.get('signals') if isinstance(payload.get('signals'), dict) else {}
    gate_report = signals.get('gate_report') if isinstance(signals.get('gate_report'), dict) else {}
    family = gate_report.get('max_source_family_share')
    if isinstance(family, dict) and family.get('status') == 'fail':
        share = float(family.get('observed') or 0.0)
        gaps.append({'key': 'coverage:source_family_share', 'kind': 'source_concentration', 'severity': 'medium', 'intent': 'problem', 'detail': f"单一来源占比 {share:.0%} 超过上限 {float(family.get('limit') or 0):.0%}；再多同源材料不解决抽样偏差", 'query_seed': _seed((study.get('decision') or {}).get('question') if isinstance(study.get('decision'), dict) else '')})
    roles = gate_report.get('required_corpus_roles')
    if isinstance(roles, dict):
        missing = sorted((name for (name, item) in roles.items() if isinstance(item, dict) and item.get('status') == 'fail'))
        if missing:
            gaps.append({'key': 'coverage:corpus_roles', 'kind': 'missing_corpus_role', 'severity': 'low', 'intent': 'problem', 'detail': '缺语料角色：' + ', '.join(missing) + '；角色缺口需要新设计材料，不是重复采集', 'query_seed': '', 'actionable': False})
    return gaps
