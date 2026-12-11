"""Askovo package module: ``askovo.commands.study_cmds``."""
from __future__ import annotations

from pathlib import Path
import argparse
import json
import sys

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import decide  # noqa: E402
import decision_brief  # noqa: E402
import decision_review  # noqa: E402
import evidence_page  # noqa: E402
import issue_structuring  # noqa: E402
import notification_outbox  # noqa: E402
import proof_export  # noqa: E402
import research_delta  # noqa: E402
import research_loop  # noqa: E402
import research_run  # noqa: E402
import research_watch  # noqa: E402
import research_watch_resolution  # noqa: E402
import write_integrity  # noqa: E402

from askovo.audit.study_audit import _design_gate_failure


def command_research(args: argparse.Namespace) -> int:
    """Plan, explicitly authorize and execute a bounded research action list."""
    try:
        study_dir = Path(args.study_dir).resolve()
        if args.action == "plan":
            if not args.actions:
                raise research_run.ResearchRunError("research plan requires --actions FILE")
            state = research_run.prepare(study_dir, Path(args.actions), reset=args.reset)
            print(json.dumps(state, ensure_ascii=False, indent=2))
            return 0
        if args.action == "authorize":
            state = research_run.authorize(study_dir, by=args.by)
            print(json.dumps({"status": "authorized",
                              "authorization": state.get("authorization"),
                              "run_id": state.get("run_id")}, ensure_ascii=False, indent=2))
            return 0
        if args.action == "status":
            print(json.dumps(research_run.status(study_dir), ensure_ascii=False, indent=2))
            return 0
        if args.action != "run":
            raise research_run.ResearchRunError("unknown research action: %s" % args.action)
        if args.actions:
            research_run.prepare(study_dir, Path(args.actions), reset=args.reset)
        state = research_run.load_state(study_dir)
        if args.authorize:
            state = research_run.authorize(study_dir, by=args.by)
        if not state.get("authorization"):
            raise research_run.ResearchRunError(
                "research actions are not authorized; run `askovo research authorize STUDY --by NAME` "
                "or pass --authorize")
        failure = _design_gate_failure(study_dir)
        if failure is not None:
            print(json.dumps(failure, ensure_ascii=False, indent=2))
            return 1
        result = research_run.run(
            study_dir, max_steps=args.max_steps, analyze=args.analyze)
        summary = research_run.status(study_dir)
        payload = {"status": summary["status"], "run_id": summary["run_id"],
                   "counts": summary["counts"], "budget": summary["budget"],
                   "analysis": result.get("analysis") is not None}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 3 if summary["status"] == "blocked" else 0
    except research_run.ResearchRunError as exc:
        print(json.dumps({"status": "error", "reason": str(exc)},
                         ensure_ascii=False, indent=2))
        message = str(exc).lower()
        return 4 if ("not authorized" in message or "authorization" in message) else 2
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" %
                          (type(exc).__name__, exc)}, ensure_ascii=False, indent=2))
        return 2


def command_loop(args: argparse.Namespace) -> int:
    """Detect gaps, plan and run bounded research rounds inside an authorized envelope."""
    try:
        study_dir = Path(args.study_dir).resolve()
        if args.action == "plan":
            state = research_loop.plan(
                study_dir,
                max_rounds=args.max_rounds,
                max_actions_per_round=args.max_actions,
                max_records_total=args.max_records,
                reset=args.reset,
            )
            print(json.dumps({
                "status": state["status"],
                "loop_id": state["loop_id"],
                "envelope": state["envelope"],
                "sources": state["sources"],
                "research_mode": state.get("research_mode") or {},
                "gaps": research_loop.gap_counts(state["gaps"]),
                "next_best_actions": research_loop.next_best_actions(state["gaps"]),
                "external_validation_tasks": state.get("external_validation_tasks") or [],
                "state_path": str(research_loop.state_path(study_dir)),
            }, ensure_ascii=False, indent=2))
            return 0
        if args.action == "authorize":
            state = research_loop.authorize(study_dir, by=args.by)
            print(json.dumps({"status": "authorized",
                              "authorization": state.get("authorization"),
                              "loop_id": state.get("loop_id")}, ensure_ascii=False, indent=2))
            return 0
        if args.action == "status":
            print(json.dumps(research_loop.status(study_dir), ensure_ascii=False, indent=2))
            return 0
        if args.action == "report":
            result = research_loop.report(study_dir)
            print(json.dumps({key: value for key, value in result.items() if key != "markdown"},
                             ensure_ascii=False, indent=2))
            return 0
        if args.action == "assess":
            result = research_loop.assess(
                study_dir,
                gap_key=args.gap,
                verdict=args.verdict,
                by=args.by,
                reason=args.reason or "",
                evidence_ids=args.evidence or [],
                hypothesis_id=args.hypothesis or "",
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "strategy":
            planning = getattr(args, "planning", None)
            if getattr(args, "file", ""):
                planning = json.loads(Path(args.file).read_text(encoding="utf-8"))
            print(json.dumps(research_loop.strategy(study_dir, planning), ensure_ascii=False, indent=2))
            return 0
        if args.action == "advise":
            print(json.dumps(research_loop.advise(study_dir), ensure_ascii=False, indent=2))
            return 0
        if args.action == "map":
            if not args.file:
                raise research_loop.LoopError("map requires --file with a mappings JSON")
            document = json.loads(Path(args.file).read_text(encoding="utf-8"))
            items = document.get("mappings") if isinstance(document, dict) else document
            result = research_loop.map_candidates(study_dir, mappings=items, by=args.by)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action != "run":
            raise research_loop.LoopError("unknown loop action: %s" % args.action)
        if args.authorize:
            research_loop.authorize(study_dir, by=args.by)
        result = research_loop.run(study_dir)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 3 if result.get("status") == "blocked" else 0
    except research_loop.InterruptedRunError as exc:
        print(json.dumps({"status": "needs_review", "reason": str(exc)},
                         ensure_ascii=False, indent=2))
        return 3
    except research_loop.DesignGateError as exc:
        print(json.dumps({"status": "design_gate_failed", "reason": str(exc)},
                         ensure_ascii=False, indent=2))
        return 1
    except research_loop.LoopError as exc:
        print(json.dumps({"status": "error", "reason": str(exc)},
                         ensure_ascii=False, indent=2))
        message = str(exc).lower()
        return 4 if "authoriz" in message else 2
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" %
                          (type(exc).__name__, exc)}, ensure_ascii=False, indent=2))
        return 2


def command_decide(args: argparse.Namespace) -> int:
    """A-02 one-question decide orchestrator (PRD §2.4).

    ``start`` defaults to a dry run: it registers the task, writes the loop plan
    and stops before any read. Reading requires ``--run`` *and* a human
    ``askovo loop authorize``; ``decide`` never authorizes and never assesses.
    """
    action = str(getattr(args, "action", "") or "")
    workspace = Path(getattr(args, "workspace", "") or decide.default_workspace()).resolve()
    task_id = str(getattr(args, "task", "") or getattr(args, "task_id", "") or "").strip()
    dry_run = bool(getattr(args, "dry_run", False))
    run = bool(getattr(args, "run", False))
    try:
        if action == "start" and dry_run and run:
            raise decide.DecideError(
                "--run and --dry-run are mutually exclusive; drop --dry-run to execute",
                "INPUT_REQUIRED")
        if action == "start":
            raw_input = getattr(args, "task_input", None)
            input_file = str(getattr(args, "input", "") or "").strip()
            question = str(getattr(args, "question", "") or "").strip()
            if raw_input is not None and input_file:
                raise decide.DecideError(
                    "start takes one input: a task file (--input) or flags (--question/--repo)",
                    "INPUT_REQUIRED")
            if input_file:
                path = Path(input_file).resolve()
                if not path.is_file():
                    raise decide.DecideError(f"task file does not exist: {path}", "INPUT_REQUIRED")
                try:
                    raw_input = json.loads(path.read_text(encoding="utf-8"))
                except json.JSONDecodeError as exc:
                    raise decide.DecideError(
                        f"task file is not valid JSON: {path} ({exc})", "INPUT_REQUIRED")
            elif raw_input is not None:
                pass  # MCP supplies the askovo.decision-task/1 document directly
            elif task_id:
                if question:
                    raise decide.DecideError(
                        "resume takes --input FILE (to re-check the frozen input) or no input "
                        "at all; --question alone cannot be verified", "INPUT_REQUIRED")
            else:
                if not question:
                    raise decide.DecideError(
                        "decide start needs --input TASK.json or --question TEXT",
                        "INPUT_REQUIRED",
                        "the question is the one fact decide cannot invent")
                raw_input = decide.task_from_flags(
                    question=question,
                    repo=str(getattr(args, "repo", "") or ""),
                    decision_type=str(getattr(args, "decision_type", "") or ""),
                    max_records=int(getattr(args, "max_records", decide.DEFAULT_MAX_RECORDS)),
                    fixture=str(getattr(args, "fixture", "") or ""),
                    deadline=str(getattr(args, "deadline", "") or ""),
                    approved_by=str(getattr(args, "approved_by", "") or ""),
                    allowed_sources=list(getattr(args, "allowed_source", []) or []) or None,
                )
            if raw_input is not None:
                raw_input = decide.apply_mode(raw_input, str(getattr(args, "mode", "") or ""))
            document = decide.start(
                workspace, raw_input=raw_input, task_id=task_id or None,
                run=run,
                study_dir=(Path(args.study).resolve()
                           if str(getattr(args, "study", "") or "").strip() else None),
            )
        elif action == "status":
            document = decide.status(workspace, task_id)
        elif action == "brief":
            document = decide.brief(workspace, task_id,
                                    fmt=str(getattr(args, "format", "") or "json"))
        elif action == "result":
            document = decide.result(workspace, task_id)
        elif action == "backlog":
            document = decide.backlog(workspace, task_id,
                                      fmt=str(getattr(args, "format", "") or "json"))
        elif action == "cancel":
            document = decide.cancel(workspace, task_id,
                                     by=str(getattr(args, "by", "") or ""))
        elif action == "review":
            document = decide.review(workspace, task_id,
                                     by=str(getattr(args, "by", "") or ""))
        elif action == "delta":
            document = decide.delta(workspace, task_id,
                                    since=str(getattr(args, "since", "") or ""))
        else:
            raise decide.DecideError(f"unknown decide action {action!r}", "UNSUPPORTED_SCOPE")
    except decide.DecideError as exc:
        print(json.dumps({
            "status": "refused",
            "reason_code": exc.reason_code,
            "reason": str(exc),
            "suggestion": exc.suggestion or None,
            "next_required_action": exc.suggestion or None,
        }, ensure_ascii=False, indent=2))
        return 2
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    output_format = str(getattr(args, "format", "") or "auto")
    if action == "brief" and output_format == "md":
        print(document.get("markdown") or "")
    elif action == "backlog" and output_format == "md":
        print(document.get("markdown") or "")
    elif action == "status" and (output_format == "md" or
                                 (output_format == "auto" and sys.stdout.isatty())):
        print(decide.status_markdown(document))
    else:
        print(json.dumps(document, ensure_ascii=False, indent=2))
    # A-04's stale gate must hold on every entry, not only `askovo brief`:
    # a stale decision is a valid but undeliverable research status (exit 1).
    if action in ("brief", "result", "backlog") and document.get("artifact_status") == "stale":
        return 1
    if action == "review" and document.get("review_status") == "fail":
        return 1
    return 0


def command_delta(args: argparse.Namespace) -> int:
    """A-05 incremental research delta (PRD §3 A-05 / §10.2).

    ``sync`` compares an authorized export with the latest snapshot by source id
    and ``updated_at`` and appends a version only when something changed. History
    is never overwritten and an approved DecisionRecord is never mutated.
    """
    action = str(getattr(args, "action", "") or "")
    study_dir = Path(str(getattr(args, "study_dir", "") or "")).resolve()
    try:
        if action == "sync":
            document = research_delta.sync(
                study_dir, str(getattr(args, "file", "") or ""),
                authorized_by=str(getattr(args, "authorized_by", "") or ""),
                since=str(getattr(args, "since", "") or ""),
                label=str(getattr(args, "label", "") or ""),
                question=str(getattr(args, "question", "") or ""),
            )
        elif action == "show":
            document = research_delta.show(
                study_dir, version=str(getattr(args, "version", "") or ""))
        elif action == "status":
            document = research_delta.status(study_dir)
        elif action == "approve":
            document = research_delta.approve(
                study_dir,
                by=str(getattr(args, "by", "") or ""),
                approval_ref=str(getattr(args, "approval_ref", "") or ""),
                option=str(getattr(args, "option", "") or ""),
                decision_id=str(getattr(args, "decision_id", "") or ""),
            )
        else:
            raise research_delta.DeltaError(
                f"unknown delta action {action!r}", "UNSUPPORTED_SCOPE")
    except research_delta.DeltaError as exc:
        print(json.dumps({
            "status": "refused",
            "reason_code": exc.reason_code,
            "reason": str(exc),
            "suggestion": exc.suggestion or None,
            "next_required_action": exc.suggestion or None,
        }, ensure_ascii=False, indent=2))
        return 4 if exc.reason_code == "AUTH_REQUIRED" else 2
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    if str(getattr(args, "format", "") or "json") == "md":
        print(document.get("markdown") or research_delta.render_markdown(document))
    else:
        print(json.dumps({key: value for key, value in document.items() if key != "markdown"},
                         ensure_ascii=False, indent=2))
    return 1 if document.get("stale") else 0


def command_proof(args: argparse.Namespace) -> int:
    try:
        result = proof_export.export_proof(
            Path(args.study_dir).resolve(), Path(args.out).resolve(),
            by=str(args.by or ""), task_id=str(getattr(args, "task", "") or ""),
            classification=str(getattr(args, "classification", "private") or "private"),
        )
    except proof_export.ProofExportError as exc:
        print(json.dumps({"status": "refused", "reason_code": exc.reason_code,
                          "reason": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason_code": "INPUT_REQUIRED",
                          "reason": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def command_brief(args: argparse.Namespace) -> int:
    """A-04 Decision Brief: a read-only projection of the canonical chain (PRD §2.3).

    Exit 1 means the brief is `stale`: the reference is broken or the input drifted,
    so only a diagnostic draft is written and formal delivery is blocked.
    """
    study_dir = Path(str(getattr(args, "study_dir", "") or "")).resolve()
    try:
        document = decision_brief.build_and_write(
            study_dir,
            task_id=str(getattr(args, "task", "") or ""),
            question=str(getattr(args, "question", "") or ""),
            chain_id=str(getattr(args, "chain", "") or ""),
            output_dir=(Path(str(args.output)).resolve()
                        if str(getattr(args, "output", "") or "").strip() else None),
        )
    except decision_brief.BriefError as exc:
        print(json.dumps({
            "status": "refused",
            "reason_code": exc.reason_code,
            "reason": str(exc),
            "suggestion": exc.suggestion or None,
        }, ensure_ascii=False, indent=2))
        return 2
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    if str(getattr(args, "format", "") or "json") == "md":
        print(document["markdown"])
    else:
        print(json.dumps({key: value for key, value in document.items() if key != "markdown"},
                         ensure_ascii=False, indent=2))
    return 1 if document.get("artifact_status") == "stale" else 0


def command_page(args: argparse.Namespace) -> int:
    """A-05 single-judgment evidence page: an L0 read-only projection (PRD §3 A-05).

    Exit 1 means the page is `failed`, `stale` or `empty`: a source is
    unreadable, the reference is broken, the inputs drifted, or no chain is
    selected (several candidates without a DecisionRecord). Exit 2 means the
    write was refused (target exists) or the build raised.
    """
    study_dir = Path(str(getattr(args, "study_dir", "") or "")).resolve()
    try:
        page = evidence_page.build_evidence_page(
            study_dir,
            str(getattr(args, "chain", "") or ""),
            str(getattr(args, "node", "") or ""),
        )
        html_path = ""
        target = str(getattr(args, "html", "") or "").strip()
        if target:
            out = Path(target).resolve()
            if out.exists():
                print(json.dumps({
                    "status": "refused",
                    "reason_code": "INPUT_REQUIRED",
                    "detail": "OUTPUT_EXISTS",
                    "reason": "输出文件已存在；页面不覆盖既有文件，请换一个路径。",
                    "path": str(out),
                }, ensure_ascii=False, indent=2))
                return 2
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(evidence_page.render_html(page), encoding="utf-8")
            html_path = str(out)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    if bool(getattr(args, "json", False)):
        payload = dict(page)
        payload["html_path"] = html_path
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(evidence_page.render_summary(page))
        if html_path:
            print("\nHTML：%s" % html_path)
        print("\n命令仅供人工复制执行；本页不执行任何写操作。")
    return 1 if page.get("state") in ("failed", "stale", "empty") else 0


def command_issues(args: argparse.Namespace) -> int:
    """A-03 issue -> user task / demand structuring (PRD §3 A-03).

    ``import`` snapshots an authorized local export (never a live read) and
    normalizes its public issues; ``extract`` writes machine candidates; only a
    named human can ``accept`` one into the canonical evidence/judgment chain.
    """
    action = str(getattr(args, "action", "") or "")
    study_dir = Path(str(getattr(args, "study_dir", "") or "")).resolve()
    try:
        if action == "import":
            document = issue_structuring.import_export(
                study_dir,
                Path(str(getattr(args, "file", "") or "")),
                authorized_by=str(getattr(args, "authorized_by", "") or ""),
                since=str(getattr(args, "since", "") or ""),
                label=str(getattr(args, "label", "") or ""),
                question=str(getattr(args, "question", "") or ""),
                retention_rule=str(getattr(args, "retention_rule", "") or ""),
            )
        elif action == "extract":
            document = issue_structuring.extract_candidates(
                study_dir, question=str(getattr(args, "question", "") or ""))
        elif action == "list":
            document = issue_structuring.list_candidates(
                study_dir,
                status=str(getattr(args, "status", "") or ""),
                claim_kind=str(getattr(args, "claim_kind", "") or ""),
                limit=int(getattr(args, "limit", 50)),
            )
        elif action == "edit":
            document = issue_structuring.edit_candidate(
                study_dir, str(getattr(args, "candidate", "") or ""),
                by=str(getattr(args, "by", "") or ""),
                edits=issue_structuring._parse_edits(getattr(args, "set_values", []) or []),
            )
        elif action == "accept":
            document = issue_structuring.accept_candidate(
                study_dir, str(getattr(args, "candidate", "") or ""),
                by=str(getattr(args, "by", "") or ""),
                judgment_id=str(getattr(args, "judgment_id", "") or ""),
                context_key=str(getattr(args, "context_key", "") or ""),
                evidence_level=str(getattr(args, "evidence_level", "") or ""),
                status=str(getattr(args, "status", "") or "hypothesis"),
                edits=issue_structuring._parse_edits(getattr(args, "set_values", []) or []),
            )
        elif action == "reject":
            document = issue_structuring.reject_candidate(
                study_dir, str(getattr(args, "candidate", "") or ""),
                by=str(getattr(args, "by", "") or ""),
                reason=str(getattr(args, "reason", "") or ""),
            )
        elif action == "status":
            document = issue_structuring.status(study_dir)
        elif action == "recover":
            document = issue_structuring.recover(
                study_dir, apply=bool(getattr(args, "apply", False)))
            print(json.dumps(document, ensure_ascii=False, indent=2))
            return int(document.get("exit_code") or 0)
        elif action == "report":
            document = issue_structuring.report(study_dir)
            print(document["markdown"])
            return 0
        else:
            raise issue_structuring.IssueError(
                f"unknown issues action {action!r}", "UNSUPPORTED_SCOPE")
    except issue_structuring.IssueError as exc:
        print(json.dumps({
            "status": "refused",
            "reason_code": exc.reason_code,
            "reason": str(exc),
            "suggestion": exc.suggestion or None,
        }, ensure_ascii=False, indent=2))
        return 4 if exc.reason_code == "AUTH_REQUIRED" else 2
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(document, ensure_ascii=False, indent=2))
    return 0


def command_review(args: argparse.Namespace) -> int:
    """Deterministic decision review: evidence, readiness, falsifiability, bias, deliverables."""
    study_dir = Path(args.study_dir).resolve()
    try:
        result = decision_review.review(study_dir)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Askovo 决策复盘：{result.get('study_id')} — {result['status']}")
        print(f"- 不通过 {result['counts']['fail']}；待补强 {result['counts']['warn']}；"
              f"通过 {result['counts']['pass']}")
        for item in result["items"]:
            if item["status"] in ("fail", "warn"):
                print(f"- [{item['status']}] {item['detail']}")
                if item.get("next_action"):
                    print(f"  下一步：{item['next_action']}")
        print(f"- 报告：{result['markdown_path']}")
    return 1 if result["status"] == "fail" else 0


def command_watch(args: argparse.Namespace) -> int:
    study_dir = Path(args.study_dir).resolve()
    try:
        if args.watch_action == "resolution":
            result = research_watch_resolution.build(study_dir, args.watch_id)
        elif args.watch_action == "create":
            result = research_watch.create(
                study_dir, question=args.question, interval_hours=args.interval_hours,
                owner=args.by, now=args.now, delta_file=args.delta_file,
                delta_authorized_by=args.delta_authorized_by)
        elif args.watch_action == "status":
            result = research_watch.status(study_dir, now=args.now, due_only=args.due)
        elif args.watch_action == "run":
            result = research_watch.run_due(study_dir, watch_id=args.watch_id or "", now=args.now)
        elif args.watch_action == "execute":
            result = research_watch.execute_due(
                study_dir, watch_id=args.watch_id or "", now=args.now,
                max_steps=args.max_steps)
        elif args.watch_action == "serve":
            result = research_watch.serve(
                study_dir, watch_id=args.watch_id or "", now=args.now,
                once=bool(args.once), poll_seconds=float(args.poll_seconds),
                max_cycles=int(args.max_cycles))
        elif args.watch_action == "notifications":
            items = notification_outbox.pending(study_dir)
            result = {"schema": "askovo.research-watch-notifications/1",
                      "status": "ok", "pending": len(items), "items": items,
                      "outbox": str(notification_outbox._path(study_dir))}
        elif args.watch_action in ("pause", "resume"):
            result = research_watch.set_paused(
                study_dir, args.watch_id, args.watch_action == "pause", now=args.now)
        else:
            raise ValueError("unknown research watch action")
    except (OSError, ValueError, json.JSONDecodeError, write_integrity.IntegrityError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result.get("status") == "failed" else 0
