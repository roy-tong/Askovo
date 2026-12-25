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

def _claim_lines(payload: Dict[str, Any]) -> List[str]:
    lines: List[str] = []
    for claim in payload.get('claims') or []:
        if not isinstance(claim, dict):
            continue
        verdict = claim.get('verdict')
        mark = {'supported': '可支持', 'open': '未定', 'exceeds_evidence': '超出证据', 'rejected': '已拒绝', 'deprioritized': '已降级'}.get(verdict, str(verdict))
        lines.append(f"- {claim.get('id')} {claim.get('title')} — {mark}（最高证据 {claim.get('max_evidence_level')}，反证 {claim.get('counter_evidence')} 条）")
        for reason in claim.get('reasons') or []:
            lines.append(f'  - {reason}')
    return lines or ['- 无登记判断；先写 demand-judgments.json。']
