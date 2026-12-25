from __future__ import annotations
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import decision_brief
import issue_structuring
from dataclasses import MISSING as _LAZY_DEFAULT

def render_markdown(document: Dict[str, Any]) -> str:
    counts = document.get('counts') or {}
    identity = document.get('identity') or {}
    lines = [f"# Decision Delta：{document.get('study_id')}", '', f"- 版本：`{document.get('version')}`（supersedes：`{document.get('supersedes') or '无'}`）", f"- 变化：新增 {counts.get('added', 0)}、变更 {counts.get('changed', 0)}、删除 {counts.get('deleted', 0)}、未变 {counts.get('unchanged', 0)}", f"- 观测用户：{identity.get('observed_users', 0)}（上一版本 {identity.get('previous_observed_users', 0)}；identity_basis：`{identity.get('identity_basis')}`）", f"- `needs_re_review`：**{document.get('needs_re_review')}**；`decision_record_mutated`：**{document.get('decision_record_mutated')}**", f"- {document.get('message')}", '', '## 新增证据', '']
    if document.get('added'):
        for item in document['added']:
            lines.append(f"- `{item.get('source_id')}`（{item.get('issue_ref')}；作者：{item.get('author_ref')}；更新：{item.get('updated_at')}）：{str(item.get('title') or '')[:120]}")
    else:
        lines.append('- 无新增来源记录。')
    lines.extend(['', '## 已影响节点', ''])
    if document.get('affected_nodes'):
        for item in document['affected_nodes']:
            lines.append(f"- `{item.get('record_id')}` → {item.get('chain_id')}.{', '.join(item.get('nodes') or [])}：{item.get('why')}")
    else:
        lines.append('- 本次变化的记录未被任何 canonical 节点引用。')
    if document.get('changed'):
        lines.extend(['', '### 变更来源（旧版本保留）', ''])
        for item in document['changed']:
            lines.append(f"- `{item.get('source_id')}` 字段 {', '.join(item.get('fields') or [])}；旧版本：`{item.get('previous_ref')}`")
    if document.get('deleted'):
        lines.extend(['', '### 删除来源（快照保留）', ''])
        for item in document['deleted']:
            lines.append(f"- `{item.get('source_id')}`；旧版本：`{item.get('previous_ref')}`；获取依据：{item.get('acquisition_basis')}")
    lines.extend(['', '## 反证影响', ''])
    if document.get('counter_impact'):
        for item in document['counter_impact']:
            lines.append(f"- `{item.get('record_id')}`（{item.get('issue_ref') or '未知来源'}）：{item.get('why')}")
    else:
        lines.append('- 本次增量未涉及已登记的反证记录。')
    if identity.get('identity_drift'):
        lines.extend(['', '### 身份漂移（人工复核）', ''])
        for item in identity['identity_drift']:
            lines.append(f"- `{item.get('source_id')}`：{item.get('previous_author_ref')} → {item.get('current_author_ref')}（{item.get('basis')}）{item.get('detail')}")
    lines.extend(['', '## 建议是否重审', ''])
    if document.get('needs_re_review'):
        lines.append('- **建议重审**：新反证或已登记反证发生变化；已批准记录保持只读。')
        for reason in document.get('review_basis') or []:
            lines.append(f'  - {reason}')
    else:
        lines.append('- 暂不需要重审：未发现挑战当前决定的新材料。')
    accepted = document.get('accepted')
    lines.extend(['', '### current vs accepted', ''])
    if accepted:
        lines.append(f"- 已批准：`{accepted.get('decision_id')}`（approval_ref：{accepted.get('approval_ref') or '未记录'}；证据快照：`{accepted.get('evidence_snapshot_hash')}`）")
    else:
        lines.append('- 尚无已批准决定（`askovo delta approve --by NAME`）。')
    current = document.get('current') or {}
    lines.append(f"- 当前建议：{current.get('recommendation')}（decision_status：`{current.get('decision_status')}`）")
    for difference in document.get('differences') or []:
        lines.append(f"- 差异 `{difference.get('kind')}`：{difference.get('detail')}")
    lines.extend(['', '## 下一步', '', f"- {document.get('next_required_action')}", '', '## 边界', '', str(document.get('boundary') or ''), ''])
    return '\n'.join(lines)
