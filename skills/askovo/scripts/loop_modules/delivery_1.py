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

def report(study_dir: Path) -> Dict[str, Any]:
    """Write the review-ready loop summary and return it with its path."""
    study_dir = Path(study_dir).resolve()
    state = load_state(study_dir)
    payload = cli_module().audit_payload(study_dir)
    gaps = detect_gaps(study_dir)
    resolved = _resolved_keys(state)
    totals = state.get('totals') or {}
    verified = [claim for claim in payload.get('claims') or [] if isinstance(claim, dict) and claim.get('verdict') == 'supported']
    unverified = [claim for claim in payload.get('claims') or [] if isinstance(claim, dict) and claim.get('verdict') in ('open', 'exceeds_evidence')]
    blocked = [gap for gap in gaps if not gap.get('actionable') and (not gap.get('analysis_actionable'))]
    pending = [gap for gap in gaps if (gap.get('actionable') or gap.get('analysis_actionable')) and gap.get('key') not in resolved]
    needs_collection = [gap for gap in pending if gap.get('actionable') and gap_state(state, str(gap['key'])) == 'open']
    needs_analysis = [gap for gap in pending if gap_state(state, str(gap['key'])) == 'collected' or (gap.get('analysis_actionable') and gap_state(state, str(gap['key'])) == 'open')]
    needs_assessment = [gap for gap in pending if gap_state(state, str(gap['key'])) == 'analyzed']
    state_counts = _gap_state_counts(state, [gap for gap in gaps if gap.get('actionable') or gap.get('analysis_actionable')])
    lines: List[str] = [f"# 研究闭环报告：{payload.get('study_title') or state.get('study_id')}", '', f"- 闭环：`{state.get('loop_id')}`", f"- 状态：{state.get('status')} / 停止原因：{state.get('stop_reason') or '-'}", f"- 轮次：{len(state.get('rounds') or [])}；采集记录：{totals.get('records', 0)}；候选证据组：{len(state.get('candidates') or [])}；人工评估：{len(state.get('evaluations') or [])}", f"- 授权：{(state.get('authorization') or {}).get('by') or '未授权'}", f"- 缺口状态：open {state_counts['open']} / collected {state_counts['collected']} / analyzed {state_counts['analyzed']} / resolved {state_counts['resolved']} / unresolvable {state_counts['unresolvable']}", '', '## 已验证结论（仅指现有材料通过审计门）', '']
    if verified:
        lines.extend((f"- {claim.get('id')} {claim.get('title')} — 证据链与反证齐全，仍需人工语义复核与业务签收。" for claim in verified))
    else:
        lines.append('- 目前没有通过审计的验证结论。')
    lines.extend(['', '## 未验证假设', ''])
    lines.extend(_claim_lines({'claims': unverified}) if unverified else ['- 无未定判断。'])
    lines.extend(['', '## 无法自动验证 / 阻断', ''])
    if blocked:
        for gap in blocked:
            reason = gap.get('blocked_reason') or '需要人工写作或外部数据，不在采集范围内'
            lines.append(f"- [{gap.get('kind')}] {gap.get('detail')}（{reason}）")
    else:
        lines.append('- 无记录在案的阻断项。')
    lines.extend(['', '## 仍需补证', ''])
    open_gaps = needs_collection + needs_analysis
    if open_gaps:
        for gap in open_gaps:
            stage = '待分析' if gap.get('analysis_actionable') or gap_state(state, str(gap['key'])) == 'collected' else '待采集'
            lines.append(f"- [{gap.get('id')} {gap.get('kind')} / {stage}] {gap.get('detail')}" + (f"；建议查询：`{gap.get('query_seed')}`" if gap.get('query_seed') else ''))
    else:
        lines.append('- 无未覆盖的可采集缺口。')
    lines.extend(['', '## 待人工评估（采集与分析已不能自动闭合）', ''])
    if needs_assessment:
        for gap in needs_assessment:
            entry = (state.get('gap_states') or {}).get(str(gap['key'])) or {}
            lines.append(f"- [{gap.get('id')} {gap.get('kind')}] {gap.get('detail')}；分析：`{entry.get('analysis_ref') or '-'}`；评估：`askovo loop assess STUDY --gap {gap.get('key')} --verdict resolved|unresolvable --by NAME`")
        lines.append('')
        lines.append('评估是人工语义判断，系统只记录；未评估的分析结果不会被当成缺口已闭合。')
    else:
        lines.append('- 无待评估缺口。')
    lines.extend(['', '## 候选证据（待人工定级与关联）', ''])
    candidates = state.get('candidates') or []
    if candidates:
        for item in candidates:
            ids = ', '.join((str(value) for value in (item.get('record_ids') or [])[:5]))
            lines.append(f"- {item.get('gap_key')} ← {item.get('platform')} `{item.get('query')}`（{item.get('records')} 条；样例 {ids or '-'}；run {item.get('run_id')}）")
        lines.append('')
        lines.append('候选记录没有证据等级，也不会被审计计入；人工定级并写入判断后才改变结论。')
    else:
        lines.append('- 本轮没有新增候选材料。')
    lines.extend(['', '## 下一最佳研究动作候选（不自动执行）', ''])
    for gap in gaps:
        best = gap.get('next_best_action') if isinstance(gap.get('next_best_action'), dict) else {}
        if not best:
            continue
        compared = ', '.join((str(item.get('action')) for item in gap.get('research_action_candidates') or []))
        if best.get('action') == 'stop':
            stop = best.get('stop_decision') if isinstance(best.get('stop_decision'), dict) else {}
            lines.append(f"- [{gap.get('id')} {gap.get('key')}] **stop**：{best.get('rationale')}；StopDecision={stop.get('status')}（独立门控，不参与正收益评分）。")
            for (name, criterion) in (stop.get('criteria') or {}).items():
                lines.append(f"  - {name}: {criterion.get('value')}（要求 {criterion.get('required')}）；依据：{criterion.get('rationale')}；来源：{criterion.get('basis_ref')}")
        else:
            lines.append(f"- [{gap.get('id')} {gap.get('key')}] **{best.get('action')}**：{best.get('rationale')}；不确定性下降 {best.get('expected_uncertainty_reduction')}，相对成本 {best.get('cost')}，决策改变潜力 {best.get('decision_change_potential')}，评分 {best.get('priority_score')}。")
        lines.append(f"  - 可改变的决定：{best.get('decision_it_can_change')}；已比较：{compared}。")
        if not gap.get('actionable'):
            lines.append('  - 原缺口不可自动采集；这里仅新增任务候选，不改变 actionable 或 validated。')
    if not any((isinstance(gap.get('next_best_action'), dict) for gap in gaps)):
        lines.append('- 当前没有缺口候选。')
    lines.extend(['', '## 下一步', ''])
    next_actions = list(payload.get('next_actions') or [])
    for gap in open_gaps[:5]:
        action = '分析' if gap.get('analysis_actionable') or gap_state(state, str(gap['key'])) == 'collected' else '补采'
        next_actions.append(f"{action} {gap.get('key')}：" + (gap.get('query_seed') or gap.get('detail') or ''))
    for gap in needs_assessment[:3]:
        next_actions.append(f"评估缺口 {gap.get('key')}：`askovo loop assess` 记录 resolved 或 unresolvable")
    for item in candidates[:3]:
        next_actions.append(f"复核 {item.get('run_id')} 的 {item.get('records')} 条候选记录，定级后写入判断 {item.get('judgment_id') or ''}".strip())
    if not next_actions:
        next_actions.append('没有待办；补充业务签收或开始写作。')
    lines.extend((f'- {action}' for action in next_actions))
    lines.extend(['', '## 边界', '', cli_module().AUDIT_BOUNDARY, ''])
    path = summary_path(study_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    markdown = '\n'.join(lines)
    path.write_text(markdown, encoding='utf-8')
    return {'status': state.get('status'), 'stop_reason': state.get('stop_reason'), 'path': str(path), 'markdown': markdown, 'verified': len(verified), 'unverified': len(unverified), 'blocked': len(blocked), 'pending': len(pending), 'awaiting_assessment': len(needs_assessment)}
