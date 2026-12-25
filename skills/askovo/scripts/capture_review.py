"""Named-human review is the only bridge from page captures into evidence.

``askovo capture page`` writes untrusted candidates under
``01-sources/captures/``. Acceptance normalizes one reviewed record through the
existing import normalizer and appends it to the canonical
``02-data/evidence.jsonl``. It never authors a demand judgment, a seven-node
chain, a decision record, or a business conclusion.
"""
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

EVIDENCE_RELATIVE = Path("02-data/evidence.jsonl")
CAPTURES_RELATIVE = Path("01-sources/captures")
TRAIL_RELATIVE = Path("01-sources/captures/review-trail.jsonl")
SOURCE_PLAN_RELATIVE = Path("01-sources/source-plan.csv")

# A visible page can document context, a stated need, or current practice. A
# reviewer may choose a lower level, but OCR/capture never unlocks E3/E4/E5 on
# its own: E3 is reachable only through an explicit concept-test record.
CAPTURE_EVIDENCE_LEVELS = ("E0", "E1", "E2")
CAPTURE_LEVEL_CAP = "E2"
CAPTURE_CONCEPT_LEVEL = "E3"
CONCEPT_TEST_FIELDS = ("stimulus", "sample_size", "response_metric", "result")
# Evidence levels are derived from the source type, the reviewed text and the
# reviewer's observation — never taken from a self-declared --evidence-level.
# The flag is only a cap; a request above the derivation is registered lower.
# 本模块只可能产出 E0–E3（来源类型推不出接受/付费），所以这里是正本的子集视图，
# 不是另一张尺子。只支持 E0–E3 是有意的：任何记录若带了 E4±/E5 而落进这里，
# `LEVEL_ORDER[level]` 会 KeyError，那正是"来源类型不该推出这个等级"该有的响动。
_CAPTURE_LEVELS = ("E0", "E1", "E2", "E3")
LEVEL_ORDER = {level: sure_engine.EVIDENCE_ORDER[level] for level in _CAPTURE_LEVELS}
LEVEL_DERIVATION_VERSION = "askovo-level-derivation/1"
LEVEL_MIN_SUBSTANTIVE_CHARS = 20
OBSERVATION_MODES = ("context", "statement", "practice")
CORPUS_ROLES = ("direct_solution", "open_scene", "substitute_rejector",
                "post_purchase_support", "control")
SOURCE_FAMILY = "capture"
CAPTURE_SCHEMA = "askovo.page-capture/1"

_SOURCE_PLAN_FIELDS = ("corpus_role", "source_family", "route_or_query", "target_records",
                       "cap_share", "access_status", "known_bias")
_PROVENANCE_FIELDS = (
    "platform", "capture_id", "capture_url", "capture_final_url", "capture_platform",
    "capture_screenshot", "capture_screenshot_ref", "capture_screenshot_sha256",
    "capture_text_sha256", "capture_ocr_engine", "capture_ocr_text",
    "capture_ocr_text_sha256", "capture_text_source", "captured_at", "collected_at",
    "source_url", "text_excerpt", "reviewed_by", "reviewed_at", "human_review_status",
    "review_confirmation", "boundary",
)


class CaptureReviewError(ValueError):
    """A capture review rule was violated; carries a stable reason code."""

    def __init__(self, message: str, reason_code: str = "INTERNAL_ERROR",
                 suggestion: str = "") -> None:
        super().__init__(message)
        self.reason_code = reason_code
        self.suggestion = suggestion

import types as _types
import importlib as _importlib
from dataclasses import MISSING as _LAZY_DEFAULT
_part_0 = _importlib.import_module('capture_review_modules.part_1')
_part_1 = _importlib.import_module('capture_review_modules.part_2')
_part_2 = _importlib.import_module('capture_review_modules.part_3')
def _bind_local(value,g):
    if not isinstance(value,_types.FunctionType): return value
    fn=_types.FunctionType(value.__code__,g,value.__name__,value.__defaults__,value.__closure__)
    fn.__kwdefaults__=value.__kwdefaults__;fn.__annotations__=dict(getattr(value,'__annotations__',{}));fn.__dict__.update(getattr(value,'__dict__',{}))
    return fn
_g=globals()
for _n in ['_now', '_sha_text', '_bare_sha_text', '_capture_path', '_load_capture', '_read_evidence', '_source_plan_payload', '_capture_text', 'derive_capture_level', '_validate_capture_material', '_evidence_record']:
    _v=getattr(_part_0,_n,None)
    if _v is not None:
        _v=_bind_local(_v,_g);setattr(_part_0,_n,_v);_g[_n]=_v
for _n in ['validate_evidence_record', 'list_candidates', '_load_concept_test']:
    _v=getattr(_part_1,_n,None)
    if _v is not None:
        _v=_bind_local(_v,_g);setattr(_part_1,_n,_v);_g[_n]=_v
for _n in ['accept', 'reject']:
    _v=getattr(_part_2,_n,None)
    if _v is not None:
        _v=_bind_local(_v,_g);setattr(_part_2,_n,_v);_g[_n]=_v
del _n, _v
