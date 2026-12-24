"""Askovo package module: ``askovo.commands.capture_cmds``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import argparse
import json
import os

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import capture_plan  # noqa: E402
import capture_review  # noqa: E402
import decision_followup  # noqa: E402
import decision_review  # noqa: E402
import experiment_export  # noqa: E402
import participant_screening  # noqa: E402
import primary_candidate_review  # noqa: E402
import study_context  # noqa: E402
import sure_engine  # noqa: E402
import write_integrity  # noqa: E402

from askovo.audit.models import ASKOVO_VERSION
from askovo.audit.study_audit import _design_gate_failure, audit_study
from askovo.collection import browser_bridge


def command_decision(args: argparse.Namespace) -> int:
    """Record and replay versioned decisions inside the canonical reasoning chain."""
    study_dir = Path(args.study_dir).resolve()
    try:
        if args.action == "memory":
            result = decision_review.research_memory([study_dir, *(Path(path) for path in args.include_study)])
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "record":
            result = decision_review.record_decision(
                study_dir,
                chain_id=args.chain,
                by=args.by,
                decision=args.decision or "",
                hypothesis_id=args.hypothesis or "",
                observations=args.observation or [],
                evidence_ids=args.evidence or [],
                revision=args.revision or "",
                next_action=args.next_action or "",
                contradiction_ids=args.contradiction or [],
                recommendation=args.recommendation or "",
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "adopt":
            result = decision_review.adopt_decision(
                study_dir,
                record_id=args.record_id or "",
                by=args.by,
                scope=args.scope or "",
                adoption_evidence=args.adoption_evidence or [],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "list":
            result = decision_review.list_decision_records(study_dir, chain_id=args.chain or "")
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        result = decision_review.replay_decision(
            study_dir,
            chain_id=args.chain or "",
            record_id=args.record_id or "",
            version=args.version,
        )
        if getattr(args, "json", False):
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(result["markdown"])
        return 0
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2


def command_followup(args: argparse.Namespace) -> int:
    """Append and project decision follow-ups; never writes canonical reasoning."""
    study_dir = Path(args.study_dir).resolve()
    try:
        if args.action == "add":
            result = decision_followup.append_followup(
                study_dir,
                decision_id=args.decision,
                choice_state=args.choice,
                owner_ref=args.owner,
                source_ref=args.source,
                delivery_state=args.delivery_state or "unknown",
                delivery_refs=args.delivery_ref or [],
                outcome_state=args.outcome_state or "unknown",
                outcome_events=[json.loads(item) for item in args.event or []],
                observation_window=(
                    {"start": args.window_start, "end": args.window_end}
                    if args.window_start or args.window_end else None
                ),
                attribution=args.attribution or "",
                causality_state=args.causality or "not_claimed",
                reviewer=args.reviewer or "",
                reviewed_at=args.reviewed_at or "",
                note=args.note or "",
                notification_authorized=bool(args.notification_authorized),
                notification_ref=args.notification_ref or "",
                at=args.at or "",
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "import":
            payload = json.loads(Path(args.events).read_text(encoding="utf-8"))
            events = payload.get("events") if isinstance(payload, dict) else payload
            result = decision_followup.import_outcome_events(
                study_dir, decision_id=args.decision, events=events or [], at=args.at or "")
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "receipt":
            if getattr(args, "write", False):
                result = decision_followup.write_receipt(
                    study_dir, args.decision, out_dir=args.out_dir or None, at=args.at or "")
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0
            receipt = decision_followup.build_receipt(
                study_dir, args.decision, at=args.at or "")
            if args.html:
                print(decision_followup.render_receipt_html(receipt))
                return 0
            if args.json:
                print(json.dumps(receipt, ensure_ascii=False, indent=2))
                return 0
            print(decision_followup.render_receipt_md(receipt))
            return 0
        result = decision_followup.list_followups(study_dir, decision_id=args.decision or "")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"status": "error", "reason": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False, indent=2))
        return 2


def command_deliver(args: argparse.Namespace) -> int:
    """Deliver from a fresh full audit, never from a stale audit.json."""
    study_dir = Path(args.study_dir).resolve()
    try:
        if args.kind != "needs" and getattr(args, "baseline", None):
            raise ValueError("--baseline is only supported for --kind needs")
        context = study_context.StudyContext(study_context.StudyRepository(study_dir))
        with context.activate():
            audit = audit_study(study_dir, "full")
            result = sure_engine.deliver(
                study_dir,
                args.kind,
                audit=audit,
                role_id=getattr(args, "role", None),
                industry=getattr(args, "industry", None),
                deliverable_id=getattr(args, "deliverable", None),
                chain_id=getattr(args, "chain", None),
                baseline=getattr(args, "baseline", None),
            )
    except (OSError, json.JSONDecodeError, ValueError, write_integrity.IntegrityError) as exc:
        result = sure_engine.delivery_error(study_dir, args.kind, exc)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if getattr(args, "strict", False) and (
            result.get("audit_status") not in (None, "pass")
            or result.get("status") in ("blocked", "audit_failed", "no_artifact")):
        return 1
    return 1 if result.get("status") == "blocked" else 0


def _split_choices(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return [item.strip() for item in str(value).split(",") if item.strip()]


def command_capture_plan(args: argparse.Namespace) -> int:
    action = str(getattr(args, "plan_action", "") or "")
    try:
        if action == "build":
            plan = capture_plan.build_plan(
                Path(args.study_dir), args.chain,
                plan_version=args.version or "1",
                objective=args.objective or "",
                research_question=args.research_question or "",
                methods=_split_choices(args.methods),
                target_participants={
                    "segment": args.participant_segment or "",
                    "criteria": args.participant_criteria or "",
                    "count": args.participant_count,
                },
                consent={
                    "boundary": args.consent_boundary or "",
                    "recording": args.consent_recording or "",
                    "withdrawal": args.consent_withdrawal or "",
                    "data_handling": args.consent_data_handling or "",
                },
                stop_conditions=list(args.stop or []),
                triggers=list(args.trigger or []),
                window={"start": args.window_start or "",
                        "end": args.window_end or ""},
                at=args.at)
            out = Path(args.out) if args.out else (
                Path(args.study_dir) / capture_plan.PLANS_SUBDIR
                / plan["plan_id"])
            stored = capture_plan.store_plan(plan, out)
            files = capture_plan.write_plan(stored["plan"], out)
            print(json.dumps({
                "status": "built" if stored["status"] == "created" else "unchanged",
                "plan_id": plan["plan_id"],
                "plan_version": plan["plan_version"],
                "plan_hash": stored["plan_hash"],
                "state": stored["plan"]["state"],
                "path": stored["path"],
                "files": {key: str(value) for key, value in files.items()},
                "effects": plan["effects"],
            }, ensure_ascii=False, indent=2))
            return 0

        plan_path = Path(args.plan)
        plan = capture_plan.load_plan(plan_path)
        if action == "screen":
            document = participant_screening.build(
                plan, capture_plan.load_json(Path(args.file)),
                reviewed_by=args.by, reviewed_at=args.at)
            out = participant_screening.write_new(document, Path(args.out))
            print(json.dumps({"status": "exported", "schema": document["schema"],
                              "participants": len(document["participants"]),
                              "research_ready": document["summary"]["research_ready"],
                              "path": str(out)}, ensure_ascii=False, indent=2))
            return 0
        if action == "invitations":
            invitations = participant_screening.issue_tokens(
                capture_plan.load_json(Path(args.file)), args.experiment_id)
            out = participant_screening.write_new(invitations, Path(args.out))
            print(json.dumps({"status": "created", "schema": invitations["schema"],
                              "invitations": len(invitations["invitations"]),
                              "external_actions": 0, "path": str(out),
                              "boundary": "Private bearer-token file; no invitation was sent."},
                             ensure_ascii=False, indent=2))
            return 0
        if action == "show":
            print(json.dumps({"status": "ok", "plan": plan},
                             ensure_ascii=False, indent=2))
            return 0
        if action == "export-experiment":
            evidence_records = None
            study_dir = None
            if any(str(row.get("state") or "") == "accepted"
                   for row in plan.get("candidates") or [] if isinstance(row, dict)):
                study_dir = primary_candidate_review.study_root_for_plan(plan_path)
                evidence_records = primary_candidate_review.load_evidence_records(study_dir)
            document = experiment_export.from_capture_plan(
                plan, capture_plan.load_json(Path(args.design)), ASKOVO_VERSION,
                evidence_records=evidence_records, study_dir=study_dir)
            out = experiment_export.write_new(document, Path(args.out))
            print(json.dumps({
                "status": "exported", "schema": document["schema"],
                "experiment_id": document["experiment_id"],
                "state": document["state"], "observations": len(document["observations"]),
                "outcome": document["outcome"]["status"], "path": str(out),
            }, ensure_ascii=False, indent=2))
            return 0
        if action == "review-candidate":
            result = primary_candidate_review.review_candidate(
                plan_path, args.candidate, by=args.by, decision=args.decision,
                reason=args.reason, at=args.at, observation=args.observation,
                corpus_role=args.corpus_role, evidence_level=args.evidence_level)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if action == "render":
            out = Path(args.out) if args.out else plan_path.parent
            files = capture_plan.write_plan(plan, out)
            print(json.dumps({
                "status": "ok", "path": str(plan_path),
                "files": {key: str(value) for key, value in files.items()},
            }, ensure_ascii=False, indent=2))
            return 0
        if action == "submit":
            updated = capture_plan.submit_for_review(
                plan, actor=args.actor, at=args.at, note=args.note or "")
        elif action == "review":
            updated = capture_plan.record_review(
                plan, reviewer=args.reviewer, decision=args.decision,
                at=args.at, note=args.note or "", ref=args.ref or "")
        elif action == "authorize":
            updated = capture_plan.authorize(
                plan, authorized_by=args.by, authorized_at=args.at,
                authorization_ref=args.ref or "")
        elif action == "start":
            updated = capture_plan.start_collection(
                plan, actor=args.actor, at=args.at)
        elif action == "import":
            payload = capture_plan.load_json(Path(args.candidates))
            if isinstance(payload, dict):
                payload = payload.get("candidates")
            updated = capture_plan.import_candidates(
                plan, payload, at=args.at)
        elif action == "withdraw":
            updated = capture_plan.withdraw_authorization(
                plan, actor=args.actor, reason=args.reason, at=args.at)
        elif action == "close":
            updated = capture_plan.close_plan(
                plan, actor=args.actor, at=args.at, note=args.note or "")
        elif action == "counter":
            updated = capture_plan.record_counter_evidence(
                plan,
                {"ref": args.ref or "", "summary": args.summary,
                 "source_ref": args.source_ref or "",
                 "observed_at": args.observed_at or ""},
                at=args.at, note=args.note or "")
        else:
            raise capture_plan.CapturePlanError(
                f"unknown capture plan action {action!r}", "ACTION_UNKNOWN")
        capture_plan.save_plan(updated, plan_path)
        result = {
            "status": "ok",
            "action": action,
            "plan_id": updated.get("plan_id"),
            "plan_version": updated.get("plan_version"),
            "plan_hash": capture_plan.plan_hash(updated),
            "state": updated.get("state"),
            "path": str(plan_path),
        }
        if action == "import":
            last = updated.get("last_import") or {}
            result["added"] = last.get("added", 0)
            result["duplicates"] = last.get("duplicates", 0)
        if action == "authorize":
            result["authorization"] = updated["authorization"]["status"]
        if action == "review":
            result["review"] = (updated.get("review") or [{}])[-1]
    except capture_plan.CapturePlanError as exc:
        print(json.dumps({"status": "error", "reason": str(exc),
                          "reason_code": exc.reason_code,
                          "suggestion": exc.suggestion,
                          "missing": getattr(exc, "missing", [])},
                         ensure_ascii=False, indent=2))
        return 1
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(json.dumps({"status": "error",
                          "reason": f"{type(exc).__name__}: {exc}"[:500]},
                         ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def command_capture(args: argparse.Namespace) -> int:
    action = str(getattr(args, "capture_action", "") or "page")
    if action == "plan":
        return command_capture_plan(args)
    if action == "page":
        # P0.4 unified governance: capture goes through the same design gate as
        # collect; a second, laxer collection entrance is not allowed.
        failure = _design_gate_failure(Path(args.study_dir).resolve())
        if failure is not None:
            print(json.dumps(failure, ensure_ascii=False, indent=2))
            return 1
        cdp_base = (args.cdp_url or os.environ.get("MKT_CDP_URL")
                    or "http://127.0.0.1:9222")
        try:
            result = sure_engine.capture_page(
                Path(args.study_dir), args.url, cdp_base, bool(args.ack_terms),
                ocr=bool(args.ocr), wait_seconds=float(args.wait),
                attach_existing=bool(getattr(args, "attach_existing", False)))
        except (OSError, ValueError, RuntimeError, ConnectionError) as exc:
            result = {"status": "error", "reason": str(exc)[:500]}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result.get("status") == "captured":
            return 0
        if result.get("status") == "ocr_failed":
            return 2
        return 1
    # review actions: the only bridge from capture candidates into evidence
    try:
        if action == "list":
            result = capture_review.list_candidates(Path(args.study_dir))
        elif action == "accept":
            result = capture_review.accept(
                Path(args.study_dir), args.capture, by=args.by,
                evidence_level=args.evidence_level, corpus_role=args.corpus_role,
                context_key=args.context_key, from_text=args.from_text,
                concept_test=(Path(args.concept_test)
                              if getattr(args, "concept_test", "") else None),
                observation=getattr(args, "observation", ""))
        elif action == "reject":
            result = capture_review.reject(
                Path(args.study_dir), args.capture, by=args.by, reason=args.reason)
        else:
            result = {"status": "error", "reason": f"unknown capture action {action!r}"}
    except capture_review.CaptureReviewError as exc:
        print(json.dumps({"status": "error", "reason": str(exc),
                          "reason_code": exc.reason_code,
                          "suggestion": exc.suggestion}, ensure_ascii=False, indent=2))
        return 1
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"status": "error",
                          "reason": f"{type(exc).__name__}: {exc}"[:500]},
                         ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def command_collect(args: argparse.Namespace) -> int:
    if not getattr(args, "dry_run", False):
        failure = _design_gate_failure(Path(args.study_dir).resolve())
        if failure is not None:
            print(json.dumps(failure, ensure_ascii=False, indent=2))
            return 1
    return sure_engine.cli_collect(args)


def command_queue_run(args: argparse.Namespace) -> int:
    failure = _design_gate_failure(Path(args.study_dir).resolve())
    if failure is not None:
        print(json.dumps(failure, ensure_ascii=False, indent=2))
        return 1
    return sure_engine.cli_queue_run(args)


def command_browser(args: argparse.Namespace) -> int:
    """Manage the local isolated CDP browser and probe WebBridge readiness."""
    action = str(getattr(args, "browser_action", "") or "status")
    port = int(getattr(args, "port", browser_bridge.DEFAULT_CDP_PORT) or browser_bridge.DEFAULT_CDP_PORT)
    cdp_base = str(getattr(args, "cdp_url", "") or f"http://127.0.0.1:{port}")
    try:
        if action == "status":
            result = browser_bridge.browser_status(
                cdp_base=cdp_base,
                daemon_url=getattr(args, "daemon_url", None) or None,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if action == "launch":
            platforms = _split_choices(getattr(args, "open_platforms", ""))
            urls = list(getattr(args, "url", []) or [])
            profile = Path(args.profile) if getattr(args, "profile", "") else None
            result = browser_bridge.launch_browser(
                port=port,
                profile_dir=profile,
                urls=urls,
                platforms=platforms,
                binary=getattr(args, "binary", None) or None,
                wait_seconds=float(getattr(args, "wait", 12.0)),
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result.get("status") in {"launched", "already_running"} else 1
        if action == "stop":
            result = browser_bridge.stop_browser(port=port)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result.get("status") in {"stopped", "not_managed"} else 1
        if action == "tabs":
            result = browser_bridge.list_browser_tabs(cdp_base=cdp_base)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result.get("status") == "ok" else 1
        print(json.dumps({"status": "error", "reason": f"unknown browser action: {action}"},
                         ensure_ascii=False, indent=2))
        return 2
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}, ensure_ascii=False, indent=2))
        return 2
