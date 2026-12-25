"""Research Loop: gap-driven, bounded, re-audited research rounds.

The loop turns SURE's own audit signals into collection actions, executes them
round by round inside an authorized envelope, re-audits after every round and
stops with a review-ready record of what is verified, unverified and blocked.

It is deterministic orchestration, not judgment:

- it never assigns an evidence level, edits a judgment, or marks a claim
  ``validated``;
- collected records become *candidates* in ``04-findings/loop-candidates.json``
  and wait for human semantic review;
- it may only act inside the envelope recorded at authorization time: allowed
  platforms, per-action record limit, round and record budget;
- platform policy, study scope, the Design gate and drained connectors still
  block actions exactly as they do for ``askovo research``.

State lives at ``04-findings/research-loop.json`` and is written atomically.
"""
from __future__ import annotations
from dataclasses import MISSING as _LAZY_DEFAULT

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

STATE_RELATIVE = Path("04-findings/research-loop.json")
CANDIDATES_RELATIVE = Path("04-findings/loop-candidates.json")
SUMMARY_RELATIVE = Path("05-audit/research-loop-summary.md")
SCHEMA_VERSION = "1.0"
KIND = "askovo.research-loop"

DEFAULT_MAX_ROUNDS = 3
DEFAULT_MAX_ACTIONS_PER_ROUND = 3
DEFAULT_MAX_RECORDS = 300
ACTION_LIMIT_CAP = 100
CANDIDATE_SAMPLE_IDS = 20  # display sample in reports
MAX_RECORD_IDS = 200  # stored ids per candidate, so a mapping can cite any record

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
NODE_INTENT = {
    "scene": "problem",
    "user": "problem",
    "pain": "problem",
    "need": "problem",
    "feature": "solution",
    "product": "solution",
    "business": "commercial",
}
CHAIN_INTENT = {"problem": "problem", "solution": "solution", "commercial": "commercial"}
COLLECTED = {"collected"}
FATAL_RESULTS = {"lease_lost"}
GAP_STATES = ("open", "collected", "analyzed", "resolved", "unresolvable")
ASSESS_VERDICTS = ("resolved", "unresolvable")
ANALYSIS_RELATIVE = Path("04-findings/loop-analysis")
EXECUTIONS_RELATIVE = Path("04-findings/loop-executions.json")
EVALUATIONS_RELATIVE = Path("04-findings/loop-evaluations.json")
MAPPINGS_RELATIVE = Path("04-findings/loop-mappings.json")
LOCAL_ANALYSIS_GAP_KINDS = {"unwritten_node", "claim_needs_decision"}
MAPPING_STANCES = ("supports", "contradicts", "contextual")
ANALYSIS_VERSION = "1"
PLACEHOLDERS = {"", "tbd", "todo", "待填写", "待确认", "待补充", "n/a", "na", "none", "null"}

_CLI: Any = None


class LoopError(ValueError):
    """A rule of the loop was violated (state, authorization or envelope)."""


class DesignGateError(LoopError):
    """The study Design gate does not pass, so no collection may start."""


class InterruptedRunError(LoopError):
    """A round stopped mid-action; the journal needs human inspection."""


# --------------------------------------------------------------------------- #
# binding to the CLI module (single source of truth for audit/verdict logic)
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# sources
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# gap detection
# --------------------------------------------------------------------------- #


RESEARCH_ACTION_KINDS = ("collect", "analyze", "experiment", "request_external_evidence", "stop")

# Research modes change which action is usually most decisive. They never turn
# an authorization candidate into an automatically executable action; they only
# reweight the transparent planning heuristic.
MODE_ACTION_WEIGHTS = {
    "discover": {"collect": 1.15, "analyze": 0.90, "experiment": 1.05,
                 "request_external_evidence": 1.00},
    "validate": {"collect": 0.90, "analyze": 0.95, "experiment": 1.20,
                 "request_external_evidence": 1.15},
    "optimize": {"collect": 0.85, "analyze": 1.25, "experiment": 0.95,
                 "request_external_evidence": 1.00},
}
MODE_RATIONALE = {
    "discover": "Discover：先扩大机会空间、替代方案与目标人群样本",
    "validate": "Validate：优先能推翻当前假设的行为、实验或外部证据",
    "optimize": "Optimize：先诊断已有数据断点、替代解释与上游假设",
}
_ACTION_ORDER = {name: index for index, name in enumerate(RESEARCH_ACTION_KINDS)}
STOP_DECISION_KIND = "askovo.stop-decision"
STOP_DECISION_SCHEMA = "1.0"


@dataclass(frozen=True)
class StopDecision:
    """Independent, declaration-based stop gate; never a positive utility score.

    All three criteria must be explicit. Unknown or missing criteria mean keep
    researching (or choose another candidate), never "stop for stop's sake".
    The declarations and their basis come from the study/gap contract; this
    class does not invent measured uncertainty, money, probability or risk.
    """

    evidence_sufficient_for_decision: Optional[bool]
    remaining_unknowns_can_change_decision: Optional[bool]
    continued_research_marginal_value_not_worth_cost_or_risk: Optional[bool]
    basis: Dict[str, Dict[str, str]]
    source_ref: str

    @property
    def should_stop(self) -> bool:
        return (
            self.evidence_sufficient_for_decision is True
            and self.remaining_unknowns_can_change_decision is False
            and self.continued_research_marginal_value_not_worth_cost_or_risk is True
        )

    def as_dict(self) -> Dict[str, Any]:
        criteria = {
            "evidence_sufficient_for_decision": self.evidence_sufficient_for_decision,
            "remaining_unknowns_can_change_decision": self.remaining_unknowns_can_change_decision,
            "continued_research_marginal_value_not_worth_cost_or_risk": (
                self.continued_research_marginal_value_not_worth_cost_or_risk
            ),
        }
        expected = {
            "evidence_sufficient_for_decision": True,
            "remaining_unknowns_can_change_decision": False,
            "continued_research_marginal_value_not_worth_cost_or_risk": True,
        }
        blocking = [
            f"{name} must be {str(value).lower()} (recorded: {criteria[name]})"
            for name, value in expected.items() if criteria[name] is not value
        ]
        return {
            "kind": STOP_DECISION_KIND,
            "schema_version": STOP_DECISION_SCHEMA,
            "should_stop": self.should_stop,
            "status": "stop" if self.should_stop else "not_eligible",
            "priority": "highest" if self.should_stop else "not_eligible",
            "selection_rule": (
                "Stop wins only when evidence is sufficient, remaining unknowns cannot change "
                "the decision, and continued research value is declared below its cost/risk."
            ),
            "scoring": "independent_gate_not_a_positive_utility_score",
            "source_ref": self.source_ref,
            "criteria": {
                name: {
                    "value": value,
                    "required": expected[name],
                    "met": value is expected[name],
                    **self.basis.get(name, {}),
                }
                for name, value in criteria.items()
            },
            "blocking_reasons": blocking,
            "boundary": (
                "Declarations are transparent decision inputs, not measured value, causal proof "
                "or automatic evidence validation. Record restart conditions with the stop decision."
            ),
        }


# --------------------------------------------------------------------------- #
# planning and authorization
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# run
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# report
# --------------------------------------------------------------------------- #

import types as _types
import importlib as _importlib
_part_0 = _importlib.import_module('loop_modules.analysis_1')
_part_1 = _importlib.import_module('loop_modules.analysis_2')
_part_2 = _importlib.import_module('loop_modules.core_1')
_part_3 = _importlib.import_module('loop_modules.core_2')
_part_4 = _importlib.import_module('loop_modules.core_3')
_part_5 = _importlib.import_module('loop_modules.delivery_1')
_part_6 = _importlib.import_module('loop_modules.execution_1')
_part_7 = _importlib.import_module('loop_modules.planning_1')
def _rebind_facade_function(value, g):
    if not isinstance(value, _types.FunctionType):
        return value
    bound = _types.FunctionType(value.__code__, g, value.__name__, value.__defaults__, value.__closure__)
    bound.__kwdefaults__ = value.__kwdefaults__
    bound.__annotations__ = dict(getattr(value, '__annotations__', {}))
    bound.__dict__.update(getattr(value, '__dict__', {}))
    return bound
_g = globals()
for _name in ['candidates_path', '_candidate_entries', '_local_analysis_inputs', '_candidates_document', '_analysis_input_fingerprint', '_analyze_existing_study_data', '_analyze_gap', 'assess']:
    _value = getattr(_part_0, _name, None)
    if _value is not None:
        _value = _rebind_facade_function(_value, _g)
        setattr(_part_0, _name, _value)
        _g[_name] = _value
for _name in ['map_candidates']:
    _value = getattr(_part_1, _name, None)
    if _value is not None:
        _value = _rebind_facade_function(_value, _g)
        setattr(_part_1, _name, _value)
        _g[_name] = _value
for _name in ['bind_cli', '_load_cli_module', 'cli_module', '_now', '_sha', '_load_json', '_placeholder', '_seed', 'state_path', 'evaluations_path', 'mappings_path', 'executions_path', 'gap_state', '_set_gap_state', '_resolved_keys', '_gap_state_counts', '_slug', '_study', '_reasoning', '_save', '_lock', '_configured_fixtures', 'eligible_sources', '_source_blockers', '_query_for', '_claim_gaps', '_node_gaps', 'node_label', '_coverage_gaps']:
    _value = getattr(_part_2, _name, None)
    if _value is not None:
        _value = _rebind_facade_function(_value, _g)
        setattr(_part_2, _name, _value)
        _g[_name] = _value
for _name in ['detect_gaps', '_stop_decision', '_cost_level', '_envelope', 'load_state_or_none', 'load_state', '_check_authorization', 'authorize', '_record_ids', 'gap_counts', '_covered_keys', '_strategy_store', '_strategy_snapshot', 'strategy', '_executions_document', '_evaluations_document', '_mappings_document', 'advise', 'status', 'summary_path']:
    _value = getattr(_part_3, _name, None)
    if _value is not None:
        _value = _rebind_facade_function(_value, _g)
        setattr(_part_3, _name, _value)
        _g[_name] = _value
for _name in ['_claim_lines']:
    _value = getattr(_part_4, _name, None)
    if _value is not None:
        _value = _rebind_facade_function(_value, _g)
        setattr(_part_4, _name, _value)
        _g[_name] = _value
for _name in ['report']:
    _value = getattr(_part_5, _name, None)
    if _value is not None:
        _value = _rebind_facade_function(_value, _g)
        setattr(_part_5, _name, _value)
        _g[_name] = _value
for _name in ['run', '_run', '_execute_rounds']:
    _value = getattr(_part_6, _name, None)
    if _value is not None:
        _value = _rebind_facade_function(_value, _g)
        setattr(_part_6, _name, _value)
        _g[_name] = _value
for _name in ['_action_profile', 'research_action_candidates', 'next_best_actions', 'build_actions', 'plan', '_validate_action']:
    _value = getattr(_part_7, _name, None)
    if _value is not None:
        _value = _rebind_facade_function(_value, _g)
        setattr(_part_7, _name, _value)
        _g[_name] = _value
del _name, _value

# Re-apply decorator-built functions in facade namespace.
exec('@contextmanager\ndef _lock(study_dir: Path):\n    """POSIX cross-process lock; Windows keeps the state machine without fcntl."""\n    try:\n        import fcntl\n    except ImportError:  # pragma: no cover - Windows fallback\n        fcntl = None\n    if fcntl is None:\n        yield\n        return\n    path = state_path(study_dir).with_suffix(".lock")\n    path.parent.mkdir(parents=True, exist_ok=True)\n    with path.open("a") as handle:\n        try:\n            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)\n        except BlockingIOError:\n            raise LoopError("research loop is already executing")\n        try:\n            yield\n        finally:\n            fcntl.flock(handle, fcntl.LOCK_UN)\n\n', globals())
