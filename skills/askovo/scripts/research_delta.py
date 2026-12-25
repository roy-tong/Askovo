"""A-05 incremental research delta: append-only evidence snapshots.

One decision question keeps accumulating public issue material. This module
answers "what changed since the accepted decision, and does it still hold?"
without ever rewriting history:

- **append-only snapshots** — every real change produces a new
  ``04-findings/deltas/vNNN-<hash>/`` directory. An older version is never
  rewritten, so a deleted or edited record keeps its previous content, hash and
  acquisition basis (A25).
- **identity, not content** — ``added`` / ``changed`` / ``deleted`` are keyed by
  source id plus ``updated_at``. An edited issue is not new evidence, and an
  author rename is not a new observed user (A26); a stable user id proves the
  same person, and a login-only rename is recorded as ``identity_drift`` for
  human review instead of inflating the user count.
- **idempotent sync** — the same export twice is a no-op: no new version, no new
  index line, and a delta that says 无变化 instead of pretending to have produced
  a version (A24).
- **never auto-approve** — a new counter-evidence raises ``needs_re_review`` and
  lists the current-vs-accepted difference; the approved DecisionSnapshot is
  byte-identical before and after (A27). The predicate is shared with
  :mod:`decision_brief` so the two entries cannot disagree.
- **degraded read** — an unreachable or unauthorized source still shows the last
  good snapshot, marked ``stale`` with the reason and the last success time
  (A28).

The delta is a read-only projection: it writes derived artifacts under
``04-findings/deltas/`` and ``06-report/`` and never edits the canonical chain,
the demand judgments or the evidence store.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import decision_brief
import issue_structuring

SCHEMA = "askovo.decision-delta/1"
SNAPSHOT_SCHEMA = "askovo.decision-snapshot/1"
SCHEMA_VERSION = "1.0"

DELTAS_RELATIVE = Path("04-findings/deltas")
INDEX_NAME = "index.jsonl"
STATE_NAME = "state.json"
EVIDENCE_NAME = "evidence.jsonl"
SNAPSHOT_NAME = "snapshot.json"
DELTA_NAME = "delta.json"
DECISION_SNAPSHOTS_SUBDIR = "decision-snapshots"
REPORT_RELATIVE = Path("06-report")
DELTA_MD_NAME = "decision-delta.md"
CANONICAL_REF = "04-findings/product-reasoning.json"
JUDGMENTS_RELATIVE = "04-findings/demand-judgments.json"

#: Fields whose difference makes a source "changed". Identity and timestamps are
#: included so an author rename or an edit is visible, but never a new record.
CONTENT_FIELDS = (
    "title", "body", "state", "author_ref", "author_login", "author_id",
    "created_at", "updated_at", "author_association", "labels", "comments",
)

BOUNDARY = (
    "Delta 是只读投影：它比较两次授权导出的来源身份与更新时间，列出新增/变更/删除记录、"
    "受影响节点、反证影响与是否需要重审。它不分配证据等级、不自动批准、不自动推翻已签决定；"
    "历史快照永不覆盖。"
)


class DeltaError(ValueError):
    """A delta rule was violated; always carries a C-01 reason code."""

    def __init__(self, message: str, reason_code: str = "INPUT_REQUIRED",
                 suggestion: str = "") -> None:
        super().__init__(message)
        self.reason_code = reason_code
        self.suggestion = suggestion


# --------------------------------------------------------------------------- #
# records
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# state + snapshots
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# sync
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# read-side projections
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# markdown (四块)
# --------------------------------------------------------------------------- #

import types as _types
import importlib as _importlib
from dataclasses import MISSING as _LAZY_DEFAULT
_part_0 = _importlib.import_module('research_delta_modules.part_1')
_part_1 = _importlib.import_module('research_delta_modules.part_2')
_part_2 = _importlib.import_module('research_delta_modules.part_3')
_part_3 = _importlib.import_module('research_delta_modules.part_4')
def _bind_local(value,g):
    if not isinstance(value,_types.FunctionType): return value
    fn=_types.FunctionType(value.__code__,g,value.__name__,value.__defaults__,value.__closure__)
    fn.__kwdefaults__=value.__kwdefaults__;fn.__annotations__=dict(getattr(value,'__annotations__',{}));fn.__dict__.update(getattr(value,'__dict__',{}))
    return fn
_g=globals()
for _n in ['_now', '_sha_text', '_digest', '_study', '_load', '_read_jsonl', '_issue_ref', '_labels', '_comments', '_record', '_evidence_text', '_deltas_dir', '_index', '_state', '_save_state', '_record_error', '_latest_snapshot']:
    _v=getattr(_part_0,_n,None)
    if _v is not None:
        _v=_bind_local(_v,_g);setattr(_part_0,_n,_v);_g[_n]=_v
for _n in ['sync', '_next_version', '_write_version', '_affected_nodes']:
    _v=getattr(_part_1,_n,None)
    if _v is not None:
        _v=_bind_local(_v,_g);setattr(_part_1,_n,_v);_g[_n]=_v
for _n in ['_identity', '_current_recommendation', '_accepted_snapshot', '_differences', '_freshness', '_next_action', 'show', 'status', 'approve', '_previous_decision_id']:
    _v=getattr(_part_2,_n,None)
    if _v is not None:
        _v=_bind_local(_v,_g);setattr(_part_2,_n,_v);_g[_n]=_v
for _n in ['render_markdown']:
    _v=getattr(_part_3,_n,None)
    if _v is not None:
        _v=_bind_local(_v,_g);setattr(_part_3,_n,_v);_g[_n]=_v
del _n, _v
