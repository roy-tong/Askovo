"""A-02 one-question decide orchestrator: a read-only layer over the Research Loop.

`askovo decide` turns one decision question (``askovo.decision-task/1``) into a
tracked research task. It composes existing capabilities instead of building a
second fact chain:

- the study workspace and the canonical seven-node chain come from the study
  template (``_create_workspace``), never a parallel truth;
- collection runs through ``research_loop`` and only after a human
  ``loop authorize``; this module never authorizes and never calls
  ``loop assess`` (candidates wait for human semantic review);
- delivery is a partial, gap-listing projection of the canonical artifacts
  (``decision_review`` + loop state), never an invented conclusion.

Product-layer states (PRD A-02, a projection over loop state, not a second
canonical state machine)::

    created -> scoped -> collecting -> analyzed -> review_required
            -> brief_ready -> delivered
    exceptions: needs_input | blocked | interrupted | cancelled

Every status carries the C-01 delegation fields (``next_actor``,
``next_required_action``, ``blocked_reason_code``, ``last_updated_at``,
``has_pending_external_effect``, ``artifact_refs``) and failures carry stable
``reason_code`` values from the C-01 error registry instead of prose that
looks like success.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import contracts as _c01_contracts, decision_brief
import decision_review
import research_delta
import research_loop
import sure_engine

SCHEMA = "askovo.decision-task/1"
KIND = "askovo.decide-task"
TASK_SCHEMA_VERSION = "1.0"
BRIEF_KIND = "askovo.decide-brief"

DECISION_TYPES: Dict[str, Dict[str, Any]] = {
    "prioritize_features": {
        "primary_deliverable": "decision_brief",
        "minimal_roles": ["product_manager", "user_researcher"],
        "focus": "rank user problems and candidate features by evidence-weighted impact",
    },
    "validate_hypothesis": {
        "primary_deliverable": "decision_brief",
        "minimal_roles": ["user_researcher", "business_analyst"],
        "focus": "test declared hypotheses against collected behavior and counter-evidence",
    },
}

PRODUCT_STATES = (
    "created", "scoped", "collecting", "analyzed", "review_required",
    "brief_ready", "delivered", "needs_input", "blocked", "interrupted", "cancelled",
)
# C-01 §3 error registry. decide emits a subset; the full registry is listed so
# mappings stay inside the frozen vocabulary.
REASON_CODES = (
    "INPUT_REQUIRED", "AUTH_REQUIRED", "REVIEW_REQUIRED", "UNSUPPORTED_SCOPE",
    "POLICY_DENIED", "RATE_LIMITED", "STALE_SOURCE",
    "INDETERMINATE_EXTERNAL_ACTION", "ARTIFACT_PARTIAL", "INTERNAL_ERROR",
)
DEFAULT_MAX_RECORDS = 200
LOOP_MAX_RECORDS = 5000  # research_loop envelope bound
DEFAULT_MAX_ROUNDS = 3
DEFAULT_MAX_ACTIONS = 3

_STATE_REASONS = {
    "needs_input": "INPUT_REQUIRED",
    "review_required": "REVIEW_REQUIRED",
    "blocked": "INTERNAL_ERROR",
}

#: `ovo.task-result/1` 的六个业务态。正本是
#: ovo-lab/contracts/task-result.schema.json 的 `properties.status.enum`。
#: Askovo 可以单独安装，运行时读不到那个兄弟目录，所以这里声明同一份取值，
#: 由 ovo-lab/tests/test_schema_registry_coverage.py 静态比对。
#: 改这里必须同步那份 schema，否则家族测试失败。
TASK_RESULT_STATUSES = (
    "running", "waiting_external", "needs_decision",
    "partial_result", "completed", "unable_to_complete",
)

#: C-01-Lite 对外的六个词（`_DELEGATION_STATE` 的取值域，与族词汇
#: `lifecycle.ux` 同一组）。以前这六个词只作为字面量散在判断里，没有一处声明
#: 合法取值，改错一个词会静默落到 `_DELEGATION_STATE.get(state, "BLOCKED")`。
DELEGATION_STATES = (
    "NEEDS_INPUT", "READY", "NEEDS_REVIEW", "BLOCKED", "PARTIAL", "DELIVERED",
)

#: 对外词 → 业务态。`task_result_view` 用它，不再在函数体里内联一份。
_DELEGATION_TO_RESULT = {
    "READY": "running",
    "NEEDS_INPUT": "waiting_external",
    "NEEDS_REVIEW": "needs_decision",
    "PARTIAL": "partial_result",
    "DELIVERED": "completed",
    "BLOCKED": "unable_to_complete",
}

#: `status_markdown` 的两张按状态取值的文案表。提出来是因为它们以前内联在函数里，
#: 六个键和 `TASK_RESULT_STATUSES` 对不对得上没人检查——少一个键就是渲染时
#: KeyError，多一个键就是一句永远读不到的话。
TASK_RESULT_HEADLINES = {
    "completed": "研究交付已完成，可以进入业务验收。",
    "partial_result": "已交付阶段研究结果，未覆盖部分单独保留。",
    "running": "研究任务已建立，可以按现有计划继续推进。",
    "waiting_external": "需要补充研究资源或授权，已有任务和成果已保留。",
    "needs_decision": "需要产品负责人作出业务决策。",
    "unable_to_complete": "当前无法完成全部研究，已保留可恢复的任务状态。",
}

TASK_RESULT_NEXT_STEPS = {
    "completed": "查看研究交付并判断是否采纳产品建议。",
    "partial_result": "先查看已交付内容；未覆盖部分保留在同一任务中，无需重新建设研究。",
    "running": "按现有研究计划继续执行；无需你解读内部技术状态。",
    "waiting_external": "只需补充上述资源或授权，之后可从现有任务恢复。",
    "needs_decision": "请处理上述业务决策；专业执行和技术恢复不需要你操作。",
    "unable_to_complete": "先查看已有成果；只有受影响的工作需要恢复或补充条件。",
}


class DecideError(ValueError):
    """A decide rule was violated; always carries a C-01 reason code."""

    def __init__(self, message: str, reason_code: str = "INTERNAL_ERROR",
                 suggestion: str = "") -> None:
        super().__init__(message)
        self.reason_code = reason_code if reason_code in REASON_CODES else "INTERNAL_ERROR"
        self.suggestion = suggestion


# --------------------------------------------------------------------------- #
# input contract
# --------------------------------------------------------------------------- #

def _sha(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def normalize_input(raw: Any) -> Dict[str, Any]:
    """Validate and normalize an askovo.decision-task/1 document.

    Raises :class:`DecideError` with ``INPUT_REQUIRED`` (missing facts) or
    ``UNSUPPORTED_SCOPE`` (decision type / source outside the first batch).
    The task never degrades an unsupported request into a look-alike success.
    """
    if not isinstance(raw, dict):
        raise DecideError("decision task must be a JSON object", "INPUT_REQUIRED")
    schema = str(raw.get("schema") or SCHEMA)
    if schema != SCHEMA:
        raise DecideError(
            f"unsupported schema {schema!r}; expected {SCHEMA}", "UNSUPPORTED_SCOPE",
            "keep askovo.decision-task/1 or omit the schema field")
    question = " ".join(str(raw.get("question") or "").split())
    if not question:
        raise DecideError("question is required", "INPUT_REQUIRED",
                          "state the one decision question, e.g. 下一版先修哪些问题")
    decision_type = str(raw.get("decision_type") or "").strip()
    if not decision_type:
        raise DecideError("decision_type is required", "INPUT_REQUIRED",
                          "first batch: prioritize_features, validate_hypothesis")
    if decision_type not in DECISION_TYPES:
        raise DecideError(
            f"unsupported decision_type {decision_type!r}; first batch supports: "
            + ", ".join(sorted(DECISION_TYPES)), "UNSUPPORTED_SCOPE",
            "choose prioritize_features or validate_hypothesis; other types need a later ticket")
    product = raw.get("product") if isinstance(raw.get("product"), dict) else {}
    repo = str(product.get("repo") or "").strip()
    if not repo or "/" not in repo:
        raise DecideError(
            "product.repo is required as owner/name for a repository-bound decision task",
            "INPUT_REQUIRED",
            'pass --repo owner/name, or use `askovo do "your question" --domain software` '
            'for a natural-language research plan without a repository')
    kind = str(product.get("kind") or "github_repository")
    if kind != "github_repository":
        raise DecideError(
            f"unsupported product.kind {kind!r}; first batch supports github_repository",
            "UNSUPPORTED_SCOPE")

    authorization = raw.get("authorization") if isinstance(raw.get("authorization"), dict) else {}
    allowed_raw = authorization.get("allowed_sources")
    allowed_raw = allowed_raw if isinstance(allowed_raw, list) else []
    platforms = sure_engine.platform_index()
    allowed: List[str] = []
    for item in allowed_raw:
        name = str(item or "").strip().lower()
        if not name:
            continue
        if name not in platforms:
            raise DecideError(
                f"unsupported source {name!r}; supported platforms: "
                + ", ".join(sorted(platforms)), "UNSUPPORTED_SCOPE",
                "import an authorized export instead of an unsupported live source")
        if name not in allowed:
            allowed.append(name)
    max_records = authorization.get("max_records", DEFAULT_MAX_RECORDS)
    if isinstance(max_records, bool) or not isinstance(max_records, int):
        raise DecideError("authorization.max_records must be an integer", "INPUT_REQUIRED")
    if not 1 <= max_records <= LOOP_MAX_RECORDS:
        raise DecideError(
            f"authorization.max_records must be 1..{LOOP_MAX_RECORDS}", "INPUT_REQUIRED")
    scope = raw.get("source_scope") if isinstance(raw.get("source_scope"), dict) else {}
    fixture = str(scope.get("fixture") or "").strip() or None
    if fixture and allowed and "github" not in allowed and not Path(fixture).is_file():
        raise DecideError("source_scope.fixture does not exist", "INPUT_REQUIRED")
    if fixture and not Path(fixture).is_file():
        raise DecideError(f"source_scope.fixture does not exist: {fixture}", "INPUT_REQUIRED")

    normalized = {
        "schema": SCHEMA,
        "question": question,
        "product": {"kind": kind, "repo": repo},
        "decision_type": decision_type,
        "audience": raw.get("audience") if isinstance(raw.get("audience"), dict) else {},
        "source_scope": {
            "issues": bool(scope.get("issues", True)),
            "discussions": bool(scope.get("discussions", False)),
            "updated_since": str(scope.get("updated_since") or "") or None,
            "fixture": fixture,
        },
        "authorization": {
            "approved_by": str(authorization.get("approved_by") or "").strip() or None,
            "allowed_sources": allowed,
            "max_records": int(max_records),
        },
        "deadline": str(raw.get("deadline") or "").strip() or None,
        "delivery": (raw.get("delivery") if isinstance(raw.get("delivery"), dict)
                     else {"primary": "decision_brief", "secondary": []}),
    }
    return normalized


def input_hash(normalized: Dict[str, Any]) -> str:
    """Deterministic task identity: same question/scope/authorization, same id."""
    digest_source = {key: value for key, value in normalized.items() if key != "schema"}
    return _sha(digest_source)


def task_id_for(normalized: Dict[str, Any]) -> str:
    return "A-TASK-" + input_hash(normalized)[:8].upper()


# --------------------------------------------------------------------------- #
# task storage (atomic task.json + append-only run-log.jsonl)
# --------------------------------------------------------------------------- #

def default_workspace() -> Path:
    return Path(os.environ.get("ASKOVO_DECIDE_HOME") or "./askovo-decide").resolve()


def _task_dir(workspace: Path, task_id: str) -> Path:
    return Path(workspace).resolve() / "tasks" / task_id


def _task_path(workspace: Path, task_id: str) -> Path:
    return _task_dir(workspace, task_id) / "task.json"


def _log_path(workspace: Path, task_id: str) -> Path:
    return _task_dir(workspace, task_id) / "run-log.jsonl"


def _save_task(workspace: Path, task: Dict[str, Any]) -> None:
    path = _task_path(workspace, str(task.get("task_id")))
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".decide-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(json.dumps(task, ensure_ascii=False, indent=2) + "\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, str(path))
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _append_log(workspace: Path, task_id: str, event: Dict[str, Any]) -> None:
    path = _log_path(workspace, task_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"at": _now(), **event}
    with path.open("a", encoding="utf-8") as out:  # append-only run journal
        out.write(json.dumps(entry, ensure_ascii=False) + "\n")


def load_task(workspace: Path, task_id: str) -> Dict[str, Any]:
    path = _task_path(workspace, task_id)
    if not path.is_file():
        raise DecideError(f"unknown decide task {task_id!r} under {Path(workspace).resolve()}",
                          "INPUT_REQUIRED", "check `askovo decide status` task ids")
    task = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(task, dict):
        raise DecideError(f"task file for {task_id} is corrupt", "INTERNAL_ERROR")
    return task


@contextmanager
def _lock(workspace: Path, task_id: str):
    try:
        import fcntl
    except ImportError:  # pragma: no cover - Windows keeps the state machine
        fcntl = None
    if fcntl is None:
        yield
        return
    path = _task_dir(workspace, task_id) / ".lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise DecideError("decide task is already executing", "INTERNAL_ERROR")
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _transition(workspace: Path, task: Dict[str, Any], state: str, *,
                reason_code: Optional[str] = None, detail: str = "") -> None:
    if state not in PRODUCT_STATES:
        raise DecideError(f"unknown product state {state!r}", "INTERNAL_ERROR")
    previous = task.get("state")
    task["state"] = state
    task["updated_at"] = _now()
    entry = {"state": state, "at": _now(),
             "reason_code": reason_code or _STATE_REASONS.get(state),
             "detail": detail[:400]}
    history = task.setdefault("phase_history", [])
    if (history and history[-1].get("state") == entry["state"]
            and history[-1].get("reason_code") == entry["reason_code"]):
        # Re-observing the same gate is not a new phase: refresh it in place so a
        # retried `--run` does not pile up identical history entries.
        history[-1] = entry
    else:
        history.append(entry)
    _save_task(workspace, task)
    _append_log(workspace, str(task["task_id"]), {
        "event": "transition", "from": previous, "to": state,
        "reason_code": entry["reason_code"], "detail": detail[:400]})


# --------------------------------------------------------------------------- #
# study binding and planning
# --------------------------------------------------------------------------- #

def _import_fixture(study_dir: Path, source: Path) -> str:
    """Copy an authorized export into the study and return its study-relative path.

    ``research_loop.eligible_sources`` only accepts fixtures inside the study
    directory: a study must own the snapshot it later cites. Copying keeps the
    offline route reproducible and leaves the caller's export untouched.
    """
    study_dir = Path(study_dir).resolve()
    target_dir = study_dir / "01-sources" / "authorized"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / Path(source).name
    if Path(source).resolve() != target.resolve():
        shutil.copyfile(str(Path(source).resolve()), str(target))
    return str(target.relative_to(study_dir))


def _bind_study(workspace: Path, task_id: str, study: Dict[str, Any]) -> None:
    """Record a bound study under ``<workspace>/studies`` (one binding per task)."""
    studies = Path(workspace).resolve() / "studies"
    studies.mkdir(parents=True, exist_ok=True)
    (studies / f"{task_id}.json").write_text(json.dumps({
        "schema_version": TASK_SCHEMA_VERSION,
        "kind": KIND,
        "task_id": task_id,
        "mode": study.get("mode"),
        "study_dir": study.get("dir"),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _scaffold_study(workspace: Path, task: Dict[str, Any]) -> Path:
    """Create the study from the bundled template; placeholders stay assumptions."""
    study_dir = Path(workspace).resolve() / "studies" / str(task["task_id"])
    task_input = task["input"]
    cli = research_loop.cli_module()
    cli._create_workspace(study_dir, str(task["study"]["study_id"]),
                          task_input["question"], task_input["question"], [])
    study_path = study_dir / "study.json"
    study = json.loads(study_path.read_text(encoding="utf-8"))
    decision = study.setdefault("decision", {})
    decision["question"] = task_input["question"]
    decision["owner"] = task_input["authorization"].get("approved_by") or "待填写"
    if task_input.get("deadline"):
        decision["deadline"] = task_input["deadline"]
    if not decision.get("options"):
        decision["options"] = ["优先处理候选问题（待证据复核）", "先补证据再排期", "暂不处理"]
    scope = study.setdefault("scope", {})
    scope["allowed_sources"] = list(task_input["authorization"]["allowed_sources"])
    updated_since = (task_input.get("source_scope") or {}).get("updated_since")
    window = scope.setdefault("source_time_window", {})
    if isinstance(window, dict) and updated_since:
        window["start"] = updated_since
    fixture = (task_input.get("source_scope") or {}).get("fixture")
    if fixture:
        fixtures = study.setdefault("research_loop", {}).setdefault("fixtures", {})
        fixtures["github"] = _import_fixture(study_dir, Path(fixture))
    else:
        adapters = study.get("source_adapters") if isinstance(study.get("source_adapters"), dict) else {}
        for platform in scope["allowed_sources"]:
            if isinstance(adapters.get(platform), dict):
                adapters[platform]["enabled"] = True
    study_path.write_text(json.dumps(study, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return study_dir


def _study_dir_of(workspace: Path, task: Dict[str, Any]) -> Path:
    entry = task.get("study") or {}
    path = Path(str(entry.get("dir") or ""))
    if not path.is_absolute():
        path = Path(workspace).resolve() / path
    return path


def _declared_fixture(task: Dict[str, Any]) -> bool:
    """True when the task itself names an authorized offline export."""
    scope = (task.get("input") or {}).get("source_scope") or {}
    return bool(scope.get("fixture"))


def _declared_authorization(task: Dict[str, Any]) -> bool:
    """True only when the task declares a named owner *and* an approved source.

    This is a declaration, not a grant: the research loop still requires its own
    human ``loop authorize`` before a single record is read (C-01 §2 red line).
    """
    authorization = (task.get("input") or {}).get("authorization") or {}
    return bool(authorization.get("approved_by")) and bool(authorization.get("allowed_sources"))


def _plan(workspace: Path, task: Dict[str, Any]) -> None:
    """Scope the task: check sources, plan the loop once, record the digest."""
    if task.get("plan", {}).get("planned"):
        return  # idempotent: planning happens exactly once per task
    if not _declared_authorization(task):
        # C-01: a task without a declared owner and at least one approved source
        # is not authorized. Refuse before any study plan or read exists.
        task["state_detail"] = {
            "reason": "no declared authorization for any source",
            "import_tasks": _import_tasks(task, []),
        }
        _transition(workspace, task, "needs_input", reason_code="AUTH_REQUIRED",
                    detail="a named owner must declare allowed_sources before decide plans or reads")
        return
    study_dir = _study_dir_of(workspace, task)
    sources = research_loop.eligible_sources(study_dir)
    if not sources:
        blockers = research_loop._source_blockers(study_dir)
        task["state_detail"] = {
            "reason": "no eligible authorized source",
            "import_tasks": _import_tasks(task, blockers),
        }
        _transition(workspace, task, "needs_input", reason_code="AUTH_REQUIRED",
                    detail="no eligible source: provide authorization and an adapter or export")
        return
    try:
        state = research_loop.plan(
            study_dir,
            max_rounds=DEFAULT_MAX_ROUNDS,
            max_actions_per_round=DEFAULT_MAX_ACTIONS,
            max_records_total=int(task["input"]["authorization"]["max_records"]),
            reset=False,
        )
    except research_loop.LoopError as exc:
        task["state_detail"] = {"reason": str(exc)}
        _transition(workspace, task, "needs_input", reason_code="INPUT_REQUIRED",
                    detail=f"study loop state conflict: {exc}")
        return
    envelope = state.get("envelope") or {}
    task["plan"] = {
        "planned": True,
        "deliverable": (task["input"].get("delivery") or {}).get("primary") or "decision_brief",
        "minimal_roles": DECISION_TYPES[task["input"]["decision_type"]]["minimal_roles"],
        "focus": DECISION_TYPES[task["input"]["decision_type"]]["focus"],
        "digest": {
            "envelope": {key: envelope.get(key) for key in
                         ("max_rounds", "max_actions_per_round", "max_records_total",
                          "max_records_per_action", "allowed_platforms", "platform_modes")},
            "sources": [{"platform": s.get("platform"), "mode": s.get("mode")} for s in sources],
            "gap_counts": research_loop.gap_counts(state.get("gaps") or []),
        },
    }
    task["budget"] = {
        "max_records": int(envelope.get("max_records_total") or 0),
        "max_rounds": int(envelope.get("max_rounds") or 0),
        "used_records": 0,
        "rounds_used": 0,
    }
    _transition(workspace, task, "scoped",
                detail="loop plan written; awaiting human authorization, no reading yet")


def _import_tasks(task: Dict[str, Any], blockers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Concrete human tasks that make the task runnable; never a fake route."""
    tasks: List[Dict[str, Any]] = []
    for blocker in blockers:
        tasks.append({
            "action": "unblock_source",
            "platform": blocker.get("platform"),
            "detail": blocker.get("reason"),
        })
    if not tasks:
        authorization = (task.get("input") or {}).get("authorization") or {}
        sources = authorization.get("allowed_sources") or []
        tasks.append({
            "action": "authorize_sources",
            "detail": "authorization.allowed_sources is empty; declare the platforms the "
                      "owner approved (first batch: public github reads or an authorized export)",
        })
        if not sources:
            tasks.append({
                "action": "import_authorized_export",
                "detail": "place an authorized export under 01-sources/ and reference it via "
                          "source_scope.fixture (offline route, no live reads)",
            })
        else:
            tasks.append({
                "action": "import_authorized_export",
                "detail": "no enabled adapter for "
                          + ", ".join(str(s) for s in sources)
                          + "; import an authorized export via source_scope.fixture",
            })
    return tasks


# --------------------------------------------------------------------------- #
# execution (gated by the loop's own human authorization)
# --------------------------------------------------------------------------- #

_BLOCKED_REASONS = {
    "awaiting_external_validation": "REVIEW_REQUIRED",
    "connector_blocked": "RATE_LIMITED",
}


def _execute(workspace: Path, task: Dict[str, Any]) -> None:
    """Advance a planned task as far as the human gates allow; never past them."""
    study_dir = _study_dir_of(workspace, task)
    if not task.get("plan", {}).get("planned"):
        _plan(workspace, task)  # retried on every --run: the human may have fixed the input
        if not task.get("plan", {}).get("planned"):
            return  # needs_input: nothing to execute
    loop = research_loop.load_state_or_none(study_dir)
    if loop is None:
        raise DecideError("study loop state vanished; re-run decide start", "INTERNAL_ERROR")

    if task.get("state") == "cancelled":
        raise DecideError(
            f"task {task['task_id']} was cancelled by "
            f"{(task.get('cancel') or {}).get('by', 'operator')}; create a new task for a new run",
            "POLICY_DENIED")

    # Scope integrity: the authorized envelope must stay inside the declared sources.
    envelope = loop.get("envelope") or {}
    allowed = {str(s) for s in task["input"]["authorization"]["allowed_sources"]}
    outside = [p for p in (envelope.get("allowed_platforms") or []) if str(p) not in allowed]
    if outside:
        task["state_detail"] = {"reason": "authorized envelope exceeds declared sources",
                                "platforms": outside}
        _transition(workspace, task, "blocked", reason_code="POLICY_DENIED",
                    detail="envelope platforms outside authorization: " + ", ".join(map(str, outside)))
        return

    status_name = str(loop.get("status") or "")
    if status_name == "needs_review":
        task["state_detail"] = {
            "reason": "a collection action was interrupted; the journal needs inspection",
            "loop_state": str(research_loop.state_path(study_dir)),
        }
        _transition(workspace, task, "interrupted",
                    detail="interrupted run: inspect the loop journal and reconcile; "
                           "interrupted actions are never auto-repeated")
        return
    if status_name in ("completed", "blocked"):
        _absorb_terminal(workspace, task, study_dir)  # idempotent re-run protection
        return
    if not loop.get("authorization"):
        task["state_detail"] = {
            "reason": "research loop envelope is not human-authorized",
            "next": f"askovo loop authorize {study_dir} --by NAME",
        }
        if _declared_fixture(task):
            # The task names an authorized export, so the plan is runnable and the
            # only remaining gate is the human `loop authorize`. Stay `scoped` (the
            # C-01 awaiting_authorization projection) instead of inventing a failure.
            _save_task(workspace, task)
            _append_log(workspace, str(task["task_id"]), {
                "event": "run_gated", "reason_code": "AUTH_REQUIRED",
                "detail": "human loop authorize required; no record read"})
            return
        _transition(workspace, task, "needs_input", reason_code="AUTH_REQUIRED",
                    detail="decide cannot self-authorize; a named operator must run loop authorize")
        return

    if task.get("state") not in ("collecting",):
        _transition(workspace, task, "collecting",
                    detail="executing the authorized research loop envelope")
    try:
        research_loop.run(study_dir)
    except research_loop.InterruptedRunError as exc:
        task["state_detail"] = {"reason": str(exc),
                                "loop_state": str(research_loop.state_path(study_dir))}
        _transition(workspace, task, "interrupted",
                    detail=f"interrupted: {exc}; reconcile before any replay")
        return
    except research_loop.DesignGateError as exc:
        task["state_detail"] = {"reason": str(exc)}
        _transition(workspace, task, "needs_input", reason_code="INPUT_REQUIRED",
                    detail=f"design gate failed: {exc}")
        return
    except research_loop.LoopError as exc:
        task["state_detail"] = {"reason": str(exc)}
        _transition(workspace, task, "blocked", reason_code="INTERNAL_ERROR", detail=str(exc))
        return
    _absorb_terminal(workspace, task, study_dir)


def _absorb_terminal(workspace: Path, task: Dict[str, Any], study_dir: Path) -> None:
    """Map a terminal loop status onto product states without re-running."""
    summary = research_loop.status(study_dir)
    loop_status = str(summary.get("status") or "")
    stop_reason = str(summary.get("stop_reason") or "")
    totals = summary.get("totals") or {}
    budget = task.setdefault("budget", {})
    budget["used_records"] = int(totals.get("records") or 0)
    budget["rounds_used"] = len(summary.get("rounds") or [])
    candidates = int(summary.get("candidates") or 0)

    if loop_status == "completed":
        if candidates:
            _transition(workspace, task, "analyzed",
                        detail="loop finished collecting and describing candidates")
            _transition(workspace, task, "review_required", reason_code="REVIEW_REQUIRED",
                        detail="candidates wait for human semantic review (loop assess); "
                               "decide never auto-assesses")
        elif stop_reason in ("no_new_material", "sources_exhausted", "no_actionable_source"):
            task["state_detail"] = {"reason": f"loop stopped: {stop_reason or 'no material'}",
                                    "import_tasks": _import_tasks(task, [])}
            _transition(workspace, task, "needs_input", reason_code="INPUT_REQUIRED",
                        detail=f"no new material ({stop_reason}); see import tasks")
        else:
            _transition(workspace, task, "analyzed", detail=f"loop stopped: {stop_reason}")
        return
    if loop_status == "blocked":
        reason_code = _BLOCKED_REASONS.get(stop_reason, "INPUT_REQUIRED")
        task["state_detail"] = {"reason": f"loop blocked: {stop_reason}"}
        _transition(workspace, task, "blocked" if stop_reason == "awaiting_external_validation"
                    else "needs_input", reason_code=reason_code,
                    detail=f"loop blocked: {stop_reason}")
        return
    if loop_status == "needs_review":
        task["state_detail"] = {"reason": "loop needs review after interruption",
                                "loop_state": str(research_loop.state_path(study_dir))}
        _transition(workspace, task, "interrupted", detail="loop needs_review; reconcile first")
        return
    # planned / authorized / running: nothing new to absorb
    if loop_status in ("planned", "authorized") and task.get("state") == "created":
        _transition(workspace, task, "scoped", detail="loop not yet run")


# --------------------------------------------------------------------------- #
# public orchestration API (shared by CLI and MCP)
# --------------------------------------------------------------------------- #

def _ensure_plan(workspace: Path, task: Dict[str, Any]) -> None:
    """Fill in a missing plan; never rewind a phase.

    A dry ``decide start`` is read-only (PRD §2.4: the default shows the plan
    without reading). The A-02 product state machine only moves forward
    (``created -> scoped -> collecting -> analyzed -> review_required ->
    brief_ready -> delivered``), so re-submitting an identical task must not pull
    a task that already collected back to ``scoped`` and must not send its
    ``status`` next action back to "loop authorize". Only a task without a plan
    gets one derived; everything else is reported as it is.
    """
    if task.get("plan", {}).get("planned"):
        return
    _plan(workspace, task)


def _deliver_partial_after_run(workspace: Path, task_id: str) -> None:
    task = load_task(workspace, task_id)
    if str(task.get("state") or "") not in ("analyzed", "review_required"):
        return
    try:
        brief(workspace, task_id)
    except DecideError as exc:
        with _lock(workspace, task_id):
            task = load_task(workspace, task_id)
            detail = task.setdefault("state_detail", {})
            detail["partial_delivery_error"] = str(exc)
            _save_task(workspace, task)
            _append_log(workspace, task_id, {
                "event": "partial_delivery_failed", "reason_code": exc.reason_code,
                "detail": str(exc)})


def start(workspace: Path, raw_input: Optional[Dict[str, Any]] = None, *,
          task_id: Optional[str] = None, run: bool = False,
          study_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Create (idempotently) or resume a decide task; reading stays gated."""
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)  # start owns its workspace root
    if task_id:
        with _lock(workspace, task_id):
            task = load_task(workspace, task_id)
            if task.get("state") == "cancelled":
                raise DecideError(
                    f"task {task_id} was cancelled by "
                    f"{(task.get('cancel') or {}).get('by', 'operator')}; create a new task",
                    "POLICY_DENIED")
            if raw_input is not None:
                normalized = normalize_input(raw_input)
                if input_hash(normalized) != task.get("input_hash"):
                    raise DecideError(
                        "input differs from the frozen task input; resume without --input "
                        "or create a new task", "INPUT_REQUIRED")
            if run:
                _execute(workspace, task)
            else:
                _ensure_plan(workspace, task)
        if run:
            _deliver_partial_after_run(workspace, task_id)
        return status(workspace, task_id)

    if raw_input is None:
        raise DecideError("decide start needs a decision task (--input FILE or MCP task object)",
                          "INPUT_REQUIRED")
    normalized = normalize_input(raw_input)
    new_id = task_id_for(normalized)
    with _lock(workspace, new_id):
        existing = None
        if _task_path(workspace, new_id).is_file():
            existing = load_task(workspace, new_id)  # A9: identical input resumes, never duplicates
        if existing is None:
            task = {
                "schema_version": TASK_SCHEMA_VERSION,
                "kind": KIND,
                "task_id": new_id,
                "input": normalized,
                "input_hash": input_hash(normalized),
                "created_at": _now(),
                "updated_at": _now(),
                "state": "created",
                "state_detail": {},
                "phase_history": [],
                "study": {},
                "plan": {"planned": False},
                "budget": {"max_records": int(normalized["authorization"]["max_records"]),
                           "max_rounds": DEFAULT_MAX_ROUNDS,
                           "used_records": 0, "rounds_used": 0},
                "artifacts": {},
            }
            _save_task(workspace, task)
            _append_log(workspace, new_id, {"event": "created", "to": "created",
                                            "detail": normalized["question"]})
            _transition(workspace, task, "created", detail="task registered")
            if not _declared_authorization(task):
                # D1 (PRD §3 A-02 细则 3/4, C-01 "read-only orchestrator"): the
                # authorization gate precedes **any** source touch. A task without
                # a named owner and an approved source gets neither a study
                # scaffold nor a copied byte — only the task record and the
                # import tasks a human needs.
                task["plan"] = {"planned": False}
                task["state_detail"] = {
                    "reason": "no declared authorization for any source",
                    "import_tasks": _import_tasks(task, []),
                }
                _transition(workspace, task, "needs_input", reason_code="AUTH_REQUIRED",
                            detail="a named owner must declare allowed_sources before decide "
                                   "creates a study or copies any source")
            else:
                if study_dir is not None:
                    task["study"] = {"mode": "bound", "dir": str(Path(study_dir).resolve())}
                    _bind_study(workspace, new_id, task["study"])
                else:
                    task["study"] = {"mode": "scaffolded",
                                     "study_id": "decide-" + new_id[-8:].lower(),
                                     "dir": None}
                    task["study"]["dir"] = str(_scaffold_study(workspace, task))
                task["artifacts"]["study"] = task["study"]["dir"]
                _save_task(workspace, task)
                _append_log(workspace, new_id, {
                    "event": "study_bound", "mode": task["study"]["mode"],
                    "study_dir": task["study"]["dir"]})
                _plan(workspace, task)
        else:
            task = existing
            if not run:
                _ensure_plan(workspace, task)
        if run:
            _execute(workspace, task)
    if run:
        _deliver_partial_after_run(workspace, new_id)
    return status(workspace, new_id)


def cancel(workspace: Path, task_id: str, *, by: str) -> Dict[str, Any]:
    """Cancel a task; further reading is refused and external effects stop."""
    operator = str(by or "").strip()
    if not operator:
        raise DecideError("cancel requires a named operator (--by)", "INPUT_REQUIRED")
    workspace = Path(workspace).resolve()
    with _lock(workspace, task_id):
        task = load_task(workspace, task_id)
        if task.get("state") == "delivered":
            raise DecideError("delivered tasks are immutable; cancel applies before delivery",
                              "POLICY_DENIED")
        task["cancel"] = {"by": operator, "at": _now()}
        _transition(workspace, task, "cancelled",
                    detail=f"cancelled by {operator}; no further reading or replay")
        return status(workspace, task_id)


def apply_mode(task: Dict[str, Any], mode: str) -> Dict[str, Any]:
    """Map the PRD §2.4 ``--mode`` research-mode alias onto ``decision_type``.

    ``discover``/``validate`` are the only first-batch modes; ``optimize`` is
    refused instead of silently downgraded to a different question type.
    """
    name = str(mode or "").strip().lower()
    if not name:
        return task
    mapping = {"discover": "prioritize_features", "validate": "validate_hypothesis"}
    if name not in mapping:
        raise DecideError(
            f"unsupported mode {name!r}; first batch supports discover, validate",
            "UNSUPPORTED_SCOPE",
            "choose discover or validate; optimize needs a later ticket")
    declared = str(task.get("decision_type") or "").strip()
    if declared and declared != mapping[name]:
        raise DecideError(
            f"--mode {name} maps to decision_type {mapping[name]!r} but "
            f"{declared!r} was requested; pass one of them", "INPUT_REQUIRED")
    task["decision_type"] = mapping[name]
    return task


def review(workspace: Path, task_id: str, *, by: str = "") -> Dict[str, Any]:
    """Run the deterministic professional review without promoting evidence."""
    workspace = Path(workspace).resolve()
    operator = str(by or "").strip() or "askovo-system-review"
    with _lock(workspace, task_id):
        task = load_task(workspace, task_id)
        study_dir = _study_dir_of(workspace, task)
        if not (study_dir / "study.json").is_file():
            raise DecideError("bound task is missing study.json", "INPUT_REQUIRED")
        try:
            review_payload = decision_review.review(study_dir)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise DecideError(f"professional review failed: {exc}", "INTERNAL_ERROR")
        task["artifacts"]["review_json"] = review_payload["json_path"]
        task["artifacts"]["review_md"] = review_payload["markdown_path"]
        _save_task(workspace, task)
        _append_log(workspace, task_id, {
            "event": "system_professional_review",
            "review_status": review_payload["status"],
            "reviewer_mode": "system_deterministic",
            "by": operator,
            "canonical_evidence_unchanged": True,
        })
        review_status = str(review_payload["status"])
        return {
            "schema_version": "1.0",
            "kind": "askovo.decision-review-system",
            "task_id": task_id,
            "study_id": review_payload.get("study_id"),
            "status": review_status,
            "review_status": review_status,
            "counts": copy.deepcopy(review_payload.get("counts") or {}),
            "review": review_payload,
            "system_review": True,
            "human_review": False,
            "canonical_evidence_unchanged": True,
            "independent_human_review_required": review_status == "fail",
            "reviewed_by": operator,
            "boundary": (
                "This is a deterministic system quality review over existing material, not an "
                "independent human expert review, business decision, demand proof or evidence promotion."
            ),
        }


def delta(workspace: Path, task_id: str, *, since: str = "") -> Dict[str, Any]:
    """Incremental delta for one decide task (PRD §2.4 / §10.2, A-05).

    ``--since latest-accepted`` compares the latest evidence snapshot with the
    last approved DecisionSnapshot. It never rewrites the approved record; a new
    counter-evidence only raises ``needs_re_review``.
    """
    workspace = Path(workspace).resolve()
    task = load_task(workspace, task_id)
    study_dir = _study_dir_of(workspace, task)
    if not (study_dir / "study.json").is_file():
        raise DecideError("bound study is missing study.json", "INPUT_REQUIRED",
                          "run `askovo decide start` with a valid --study first")
    try:
        document = research_delta.show(study_dir)
    except research_delta.DeltaError as exc:
        raise DecideError(str(exc), exc.reason_code, exc.suggestion)
    document = dict(document)
    document["since"] = str(since or "latest-accepted").strip() or "latest-accepted"
    document["task_id"] = task_id
    document["decision_type"] = (task.get("input") or {}).get("decision_type")
    return document


def task_from_flags(*, question: str = "", repo: str = "", decision_type: str = "",
                    max_records: int = DEFAULT_MAX_RECORDS, fixture: str = "",
                    deadline: str = "", approved_by: str = "",
                    allowed_sources: Optional[List[str]] = None) -> Dict[str, Any]:
    """Build an ``askovo.decision-task/1`` document from PRD §2.4 command flags.

    ``--question``/``--repo`` is the direct CLI form; the JSON document stays the
    canonical input. Declaring ``repo`` never authorizes a read on its own: the
    loop's human ``authorize`` step is still required.
    """
    return {
        "schema": SCHEMA,
        "question": question,
        "product": {"kind": "github_repository", "repo": repo},
        "decision_type": decision_type or "prioritize_features",
        "audience": {"description": "", "confidence": "declared"},
        "source_scope": {
            "issues": True,
            "discussions": False,
            "updated_since": None,
            "fixture": fixture or None,
        },
        "authorization": {
            "approved_by": approved_by or None,
            "allowed_sources": list(allowed_sources or ["github"]),
            "max_records": int(max_records),
        },
        "deadline": deadline or None,
        "delivery": {"primary": "decision_brief", "secondary": []},
    }


def _gap_view(study_dir: Path, loop_summary: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    view: Dict[str, Any] = {"total": 0, "unresolved": [], "by_state": {}}
    if loop_summary is None:
        return view
    gaps = loop_summary.get("gaps") or {}
    view["total"] = int(gaps.get("total") or 0)
    for key in ("open", "collected", "analyzed", "resolved", "unresolvable"):
        view["by_state"][key] = int(gaps.get(key) or 0)
    view["unresolved"] = int(gaps.get("open") or 0) + int(gaps.get("collected") or 0) \
        + int(gaps.get("analyzed") or 0)
    return view


def _next_step(workspace: Path, task: Dict[str, Any],
               loop_summary: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """C-01: every state has a concrete next actor and next required action."""
    state = str(task.get("state") or "created")
    study_dir = _study_dir_of(workspace, task)
    authorized = bool(loop_summary and loop_summary.get("authorized"))
    if state == "created":
        return {"next_actor": "delegating_agent",
                "next_required_action": "re-run `askovo decide start` to scope the task"}
    if state == "scoped":
        gate = f"`askovo loop authorize {study_dir} --by NAME` (human)"
        if authorized:
            return {"next_actor": "human_operator",
                    "next_required_action": f"{gate} already recorded; re-run "
                                            f"`askovo decide start --task {task['task_id']} "
                                            f"--run` to absorb the loop"}
        return {"next_actor": "human_operator",
                "next_required_action": f"{gate}, then `askovo decide start "
                                        f"--task {task['task_id']} --run`",
                "blocked_reason_code": "AUTH_REQUIRED"}
    if state == "needs_input":
        detail = task.get("state_detail") or {}
        reason = str(detail.get("reason") or "input missing")
        code = "AUTH_REQUIRED" if "authoriz" in reason.lower() or "source" in reason.lower() \
            else "INPUT_REQUIRED"
        parts = [reason]
        if detail.get("next"):
            parts.append(str(detail["next"]))
        import_tasks = detail.get("import_tasks") or []
        if import_tasks:
            parts.append("import tasks: " + json.dumps(import_tasks, ensure_ascii=False)[:400])
        return {"next_actor": "human_operator",
                "next_required_action": "; ".join(parts),
                "blocked_reason_code": code}
    if state == "collecting":
        return {"next_actor": "askovo",
                "next_required_action": "wait for the authorized loop run to finish; "
                                        "re-run `askovo decide start --task <id> --run` if it crashed"}
    if state in ("analyzed", "review_required"):
        return {"next_actor": "human_reviewer",
                "next_required_action": f"review candidates, then `askovo loop assess {study_dir} "
                                        f"--gap <key> --verdict resolved|unresolvable --by NAME` "
                                        f"(decide never auto-passes review)",
                "blocked_reason_code": "REVIEW_REQUIRED"}
    if state == "brief_ready":
        return {"next_actor": "business_owner",
                "next_required_action": f"read the partial brief "
                                        f"{_task_dir(workspace, str(task['task_id'])) / 'brief.md'}; "
                                        f"decision review/acceptance ships in a later ticket (A-04)",
                "blocked_reason_code": "REVIEW_REQUIRED"}
    if state == "delivered":
        return {"next_actor": "business_owner",
                "next_required_action": "validate the outcome; delivered never means decision_approved"}
    if state == "blocked":
        return {"next_actor": "human_operator",
                "next_required_action": str((task.get("state_detail") or {}).get("reason")
                                            or "resolve the blocked source or study contract"),
                "blocked_reason_code": "INTERNAL_ERROR"}
    if state == "interrupted":
        return {"next_actor": "human_operator",
                "next_required_action": "inspect 04-findings/research-loop.json and the collected "
                                        "files, reconcile the interrupted action, then re-plan "
                                        "explicitly (`askovo loop plan --reset`); "
                                        "decide never auto-replays interrupted actions"}
    if state == "cancelled":
        return {"next_actor": "delegating_agent",
                "next_required_action": "task cancelled; create a new decide task for a new run "
                                        "(inputs are idempotency-keyed)"}
    return {"next_actor": "human_operator", "next_required_action": "inspect the task log"}


def _artifact_refs(workspace: Path, task: Dict[str, Any]) -> List[str]:
    study_dir = _study_dir_of(workspace, task)
    refs: List[str] = []
    for relative in ("study.json", "04-findings/product-reasoning.json",
                     "04-findings/demand-judgments.json", "04-findings/research-loop.json",
                     "04-findings/loop-candidates.json", "06-decision-review.json",
                     "06-decision-review.md"):
        candidate = study_dir / relative
        if candidate.is_file():
            refs.append(str(candidate))
    task_dir = _task_dir(workspace, str(task["task_id"]))
    for name in ("brief.md", "brief.json"):
        candidate = task_dir / name
        if candidate.is_file():
            refs.append(str(candidate))
    refs.append(str(_log_path(workspace, str(task["task_id"]))))
    return refs



#: C-01-Lite 状态词表：内部状态 → 六个对外词（冻结，见
#: 01-AI资料/族级文档/研发交付/ovo-C01-Lite-最小委托契约-v1-20261115.md）。
_DELEGATION_STATE = {
    "created": "NEEDS_INPUT",
    "scoped": "READY",
    "collecting": "READY",
    "analyzed": "READY",
    "review_required": "NEEDS_REVIEW",
    "brief_ready": "PARTIAL",
    "needs_input": "NEEDS_INPUT",
    "blocked": "BLOCKED",
    "interrupted": "BLOCKED",
    "cancelled": "BLOCKED",
    "delivered": "DELIVERED",
}


def delegation_view(task: Dict[str, Any], step: Dict[str, Any],
                    refs: List[str]) -> Dict[str, Any]:
    """C-01-Lite 最小委托投影：八个字段 + 一句边界。

    只做投影：不改状态、不判断业务成立。外部 Agent 靠它回答「接下来谁做什么、
    为什么被拒、去哪恢复」，不靠读产品文档。
    """
    state = str(task.get("state") or "")
    # 兜底只为读旧版本写下的 task 文件；`_transition` 只写 PRODUCT_STATES，而
    # tests/test_decide_state_tables.py 钉住了 _DELEGATION_STATE 的键与
    # PRODUCT_STATES 相等，所以本版本产生的状态不会走到这个兜底里。
    mapped = _DELEGATION_STATE.get(state, "BLOCKED")
    gaps = task.get("gaps") if isinstance(task.get("gaps"), dict) else {}
    open_gaps = int(gaps.get("total") or 0)
    if mapped == "READY" and open_gaps:
        mapped = "PARTIAL"
    recovery = None
    if mapped == "BLOCKED" or state in ("interrupted", "needs_input"):
        recovery = ("askovo decide status %s（先核对 loop journal 再决定是否 reconcile）"
                    % (task.get("task_id") or "<task>"))
    actor_raw = str(step.get("next_actor") or "")
    if actor_raw.startswith("human") or actor_raw in ("business_owner", "reviewer"):
        actor = "human"
    elif "agent" in actor_raw:
        actor = "agent"
    elif actor_raw == "system":
        actor = "system"
    else:
        actor = "human"   # 未识别的责任人一律当人：不能把闸门交给机器
    scope = (task.get("input") or {}).get("authorization") or {}
    return {
        "task_id": str(task.get("task_id") or ""),
        "task_state": mapped,
        "next_actor": actor,
        "next_required_action": str(step.get("next_required_action") or ""),
        "blocked_reason_code": step.get("blocked_reason_code"),
        "result_ref": (refs[0] if refs else None),
        "authorization_scope": {
            "approved_by": scope.get("approved_by"),
            "allowed_sources": scope.get("allowed_sources") or [],
            "max_records": scope.get("max_records"),
        },
        "recovery_entry": recovery,
        "delegation_boundary": ("投影只说明任务推进到哪一步；DELIVERED 不等于决策已批准，"
                                "也不等于需求成立"),
    }


def task_result_view(task: Dict[str, Any], step: Dict[str, Any],
                     refs: List[str], gaps: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Project the shared business-result contract without changing task state."""
    task_id = str(task.get("task_id") or "")
    delegation = delegation_view(task, step, refs)
    status = _DELEGATION_TO_RESULT[delegation["task_state"]]
    reason_code = step.get("blocked_reason_code")
    if status == "running" and reason_code in ("AUTH_REQUIRED", "INPUT_REQUIRED"):
        status = "waiting_external"
    elif status == "running" and reason_code == "REVIEW_REQUIRED":
        status = "needs_decision"

    completed = []
    names = {Path(ref).name for ref in refs}
    if names & {"product-reasoning.json", "demand-judgments.json"}:
        completed.append("Research reasoning artifacts are available for review.")
    if names & {"brief.md", "brief.json"}:
        completed.append("The decision brief is available for business-owner review.")
    if str(task.get("state") or "") == "delivered":
        completed.append("The decision task was delivered; business acceptance remains separate.")
    unresolved = int((gaps or {}).get("unresolved") or 0)
    if status == "running" and unresolved and (completed or refs):
        status = "partial_result"

    missing = []
    if reason_code:
        scope = ("task_input" if status == "waiting_external" else
                 "research_review" if status == "needs_decision" else "task_execution")
        missing.append({
            "code": str(reason_code),
            "detail": str(step.get("next_required_action") or "Resolve the blocked condition."),
            "scope": scope,
            "blocking": True,
        })
    if unresolved and status != "completed":
        missing.append({
            "code": "RESEARCH_GAPS_OPEN",
            "detail": "%d research gap(s) remain unresolved." % unresolved,
            "scope": "research_evidence",
            "blocking": False,
        })
    actor_raw = str(step.get("next_actor") or "")
    requires_user = actor_raw.startswith("human") or actor_raw in ("business_owner", "reviewer")
    return {
        "schema": "ovo.task-result/1",
        "task_id": task_id,
        "product": "askovo",
        "status": status,
        "completed": completed,
        "observations": ["Current decision-task state: %s." % (task.get("state") or "unknown")],
        "evidence_refs": list(refs),
        "missing_conditions": missing,
        "next_actions": [{
            "kind": "instruction",
            "description": str(step.get("next_required_action") or "Inspect the task status."),
            "requires_user": requires_user,
        }],
        "user_decision_required": status == "needs_decision",
        "resume_ref": task_id,
    }


def status_markdown(document: Dict[str, Any]) -> str:
    result = document.get("task_result") or {}
    status = str(result.get("status") or "unable_to_complete")
    headlines = TASK_RESULT_HEADLINES
    lines = [
        "# 研究业务交付 · %s" % (document.get("task_id") or "unknown"),
        "",
        "**业务问题**：%s" % (document.get("question") or "未记录"),
        "",
        "**当前交付**：%s" % headlines[status],
    ]
    completed = result.get("completed") or []
    lines += ["", "## 已取得的结果"]
    if completed:
        lines.extend("- %s" % row for row in completed)
    else:
        lines.append("- 还没有可交付的研究结果；研究计划不会被视为业务成果。")

    missing = result.get("missing_conditions") or []
    if missing:
        lines += ["", "## 尚未完成"]
        messages = []
        for row in missing:
            code = str(row.get("code") or "")
            blocking = bool(row.get("blocking"))
            if code == "AUTH_REQUIRED":
                text = "需要确认可用的数据来源和授权；确认前不会访问未授权来源。"
            elif code == "INPUT_REQUIRED":
                text = "需要补充研究所需的业务背景或材料。"
            elif code == "REVIEW_REQUIRED":
                text = "需要产品负责人复审研究结论及其业务影响。"
            elif code == "STALE_SOURCE":
                text = "研究材料已变化，需要重新核对受影响的结论。"
            elif code == "INDETERMINATE_EXTERNAL_ACTION":
                text = "有外部动作结果未知，需要先核验，不会重复执行。"
            elif not blocking:
                text = "部分研究问题尚未覆盖；不影响先查看和使用已交付内容。"
            else:
                text = "部分研究条件尚未满足；受影响工作保留在同一任务中。"
            if text not in messages:
                messages.append(text)
        lines.extend("- %s" % row for row in messages)

    next_steps = TASK_RESULT_NEXT_STEPS
    lines += ["", "## 下一步", next_steps[status]]
    if not result.get("user_decision_required") and status not in ("waiting_external", "needs_decision"):
        lines += ["", "当前不需要你作出额外业务决策。"]
    lines += ["", "技术与审计详情：`askovo decide status %s --format json`" %
              (document.get("task_id") or "<task>"), ""]
    return "\n".join(lines)


def status(workspace: Path, task_id: str) -> Dict[str, Any]:
    """C-01 status projection: state, next actor/action, reason code, budget, gaps."""
    workspace = Path(workspace).resolve()
    task = load_task(workspace, task_id)
    study_dir = _study_dir_of(workspace, task)
    loop_summary = None
    if study_dir.is_dir() and (study_dir / "04-findings" / "research-loop.json").is_file():
        loop_summary = research_loop.status(study_dir)
        budget = task.setdefault("budget", {})
        budget["used_records"] = int((loop_summary.get("totals") or {}).get("records") or 0)
        budget["rounds_used"] = len(loop_summary.get("rounds") or [])
    step = _next_step(workspace, task, loop_summary)
    detail = task.get("state_detail") or {}
    pending_effects = str(task.get("state")) in ("collecting", "interrupted")
    refs = _artifact_refs(workspace, task)
    gaps = _gap_view(study_dir, loop_summary)
    return _c01_contracts.attach_status_c01({
        "schema": SCHEMA,
        "task_id": task.get("task_id"),
        "state": task.get("state"),
        "question": (task.get("input") or {}).get("question"),
        "decision_type": (task.get("input") or {}).get("decision_type"),
        "repo": ((task.get("input") or {}).get("product") or {}).get("repo"),
        "next_actor": step["next_actor"],
        "next_required_action": step["next_required_action"],
        "blocked_reason_code": step.get("blocked_reason_code"),
        "last_updated_at": task.get("updated_at"),
        "has_pending_external_effect": pending_effects,
        "artifact_refs": refs,
        "delegation": delegation_view(task, step, refs),
        "task_result": task_result_view(task, step, refs, gaps),
        "plan": task.get("plan") or {},
        "budget": task.get("budget") or {},
        "gaps": gaps,
        "candidates": int((loop_summary or {}).get("candidates") or 0),
        "loop_status": (loop_summary or {}).get("status"),
        "loop_stop_reason": (loop_summary or {}).get("stop_reason"),
        "study_dir": str(study_dir) if task.get("study") else None,
        "state_detail": detail if detail else None,
        "log_path": str(_log_path(workspace, str(task.get("task_id")))),
    }, workspace, task)


# --------------------------------------------------------------------------- #
# partial brief + result projection (read-only; never a second truth)
# --------------------------------------------------------------------------- #

def brief(workspace: Path, task_id: str, *, fmt: str = "json") -> Dict[str, Any]:
    """Project the A-04 Decision Brief for one task (read-only, never a second truth)."""
    workspace = Path(workspace).resolve()
    with _lock(workspace, task_id):
        task = load_task(workspace, task_id)
        if not task.get("study"):
            raise DecideError("task has no study yet; run decide start first", "INPUT_REQUIRED")
        study_dir = _study_dir_of(workspace, task)
        if not (study_dir / "study.json").is_file():
            raise DecideError("bound study is missing study.json", "INPUT_REQUIRED")
        try:
            document = decision_brief.build(
                study_dir, task_id=task_id,
                question=str((task.get("input") or {}).get("question") or ""))
        except decision_brief.BriefError as exc:
            raise DecideError(str(exc), exc.reason_code, exc.suggestion)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise DecideError(f"brief projection failed: {exc}", "INTERNAL_ERROR")
        task_dir = _task_dir(workspace, task_id)
        task_dir.mkdir(parents=True, exist_ok=True)
        document = decision_brief.write(study_dir, document, output_dir=task_dir,
                                        json_name="brief.json", md_name="brief.md")
        task["artifacts"]["brief_md"] = document["markdown_path"]
        task["artifacts"]["brief_json"] = document["json_path"]
        if str(task.get("state")) in ("analyzed", "review_required", "brief_ready"):
            _transition(workspace, task, "brief_ready",
                        reason_code=document["reason_code"] or "ARTIFACT_PARTIAL",
                        detail="decision brief written; gaps stay visible")
        else:
            _save_task(workspace, task)
            _append_log(workspace, task_id, {
                "event": "brief_written", "artifact_status": document["artifact_status"],
                "state_unchanged": task.get("state")})
        if fmt != "md":
            document = {key: value for key, value in document.items() if key != "markdown"}
        return document


def result(workspace: Path, task_id: str) -> Dict[str, Any]:
    """MCP high-level result: brief + evidence index + validation backlog + refs."""
    workspace = Path(workspace).resolve()
    document = brief(workspace, task_id)
    task = load_task(workspace, task_id)
    study_dir = _study_dir_of(workspace, task)
    candidates_doc: Dict[str, Any] = {"count": 0, "record_ids": [], "path": None}
    candidates_path = study_dir / "04-findings" / "loop-candidates.json"
    if candidates_path.is_file():
        try:
            candidates = json.loads(candidates_path.read_text(encoding="utf-8"))
            entries = candidates.get("candidates") or []
            record_ids: List[str] = []
            for entry in entries:
                for record_id in entry.get("record_ids") or []:
                    record_ids.append(str(record_id))
            candidates_doc = {"count": len(entries),
                              "record_ids": sorted(set(record_ids))[:50],
                              "path": str(candidates_path)}
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "task_id": task_id,
        "state": task.get("state"),
        "artifact_status": document["artifact_status"],
        "reason_code": document["reason_code"],
        "brief": document,
        "evidence_index": candidates_doc,
        "validation_backlog": document["next_validation"],
        "canonical_refs": document["canonical_refs"],
        "review_status": _review_status(study_dir),
        "decision_state": document["decision_state"],
        "delivery_state": document["delivery_state"],
        "outcome_state": document["outcome_state"],
        "causality_state": document["causality_state"],
        "boundary": document["boundary"],
    }


def _backlog_priority(cost: str) -> str:
    return {"low": "P2", "medium": "P1", "high": "P0"}.get(str(cost or "low").strip(), "P2")


def _backlog_items(document: Dict[str, Any]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for index, action in enumerate(document.get("next_validation") or [], start=1):
        if not isinstance(action, dict):
            continue
        title = str(action.get("action") or "").strip()
        if not title:
            continue
        falsified = str(action.get("falsified_if") or "").strip()
        items.append({
            "id": "A-BL-%03d" % index,
            "kind": "validation",
            "title": title,
            "scope": str(action.get("requires") or "").strip() or "未记录",
            "owner": str(action.get("owner") or "product_owner"),
            "priority": _backlog_priority(str(action.get("cost") or "low")),
            "acceptance": ([f"反证条件被排除或确认：{falsified}"] if falsified else []),
            "stop_condition": str(action.get("stop_condition") or ""),
            "status": str(action.get("status") or "proposed"),
            "source": "decision_brief.next_validation",
        })
    return items


def backlog(workspace: Path, task_id: str, *, fmt: str = "json") -> Dict[str, Any]:
    """Project the A-04 Engineering Backlog from the Decision Brief (read-only).

    A coding agent can pick the items up directly; the projection never promotes
    evidence, approves the decision or promises a schedule.
    """
    workspace = Path(workspace).resolve()
    document = brief(workspace, task_id, fmt="json")
    items = _backlog_items(document)
    if not items:
        items.append({
            "id": "A-BL-001",
            "kind": "decision",
            "title": "登记决定、依据、未知与下一动作；不要自动升级为 validated",
            "scope": "离线",
            "owner": "product_owner",
            "priority": "P2",
            "acceptance": ["决定被记录，且未知保持未知"],
            "stop_condition": "决定被记录即停止",
            "status": "proposed",
            "source": "decision_brief.boundary",
        })
    payload: Dict[str, Any] = {
        "schema_version": "1.0",
        "kind": "askovo.engineering-backlog",
        "task_id": task_id,
        "artifact_status": document.get("artifact_status"),
        "decision_state": document.get("decision_state"),
        "delivery_state": document.get("delivery_state"),
        "review_status": document.get("review_status"),
        "items": items,
        "non_goals": [str(value) for value in (document.get("rejected_options") or [])
                      if str(value).strip()],
        "acceptance": [str(value) for value in (document.get("prd_acceptance") or [])
                       if str(value).strip()],
        "gaps": [str(value) for value in (document.get("gaps") or []) if str(value).strip()],
        "boundary": (
            "Backlog items are deterministic projections from the Decision Brief; they are "
            "proposals for engineering, not demand proof, schedule commitments or evidence promotion."
        ),
    }
    if fmt == "md":
        payload["markdown"] = _backlog_markdown(payload)
    return payload


def _backlog_markdown(payload: Dict[str, Any]) -> str:
    lines = [
        "# Engineering Backlog · %s" % payload.get("task_id"),
        "",
        "**决策状态**：%s｜**交付状态**：%s｜**复核状态**：%s" % (
            payload.get("decision_state") or "unknown",
            payload.get("delivery_state") or "unknown",
            payload.get("review_status") or "unknown"),
        "",
    ]
    for item in payload.get("items") or []:
        lines += [
            "## %s · %s" % (item["id"], item["title"]),
            "",
            "- 类型：%s｜优先级：%s｜负责人：%s" % (
                item["kind"], item["priority"], item["owner"]),
            "- 范围：%s" % (item.get("scope") or "未记录"),
        ]
        for row in item.get("acceptance") or []:
            lines.append("- 验收：%s" % row)
        if item.get("stop_condition"):
            lines.append("- 停止条件：%s" % item["stop_condition"])
        lines.append("")
    non_goals = payload.get("non_goals") or []
    if non_goals:
        lines += ["## 明确不做"] + ["- %s" % row for row in non_goals] + [""]
    gaps = payload.get("gaps") or []
    if gaps:
        lines += ["## 已知缺口"] + ["- %s" % row for row in gaps] + [""]
    lines += ["---", payload.get("boundary") or "", ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# brief helpers (deterministic projections only)
# --------------------------------------------------------------------------- #

def _review_status(study_dir: Path) -> str:
    path = Path(study_dir) / "06-decision-review.json"
    if not path.is_file():
        return "not_run"
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("status") or "unknown")
    except (OSError, json.JSONDecodeError):
        return "unknown"
