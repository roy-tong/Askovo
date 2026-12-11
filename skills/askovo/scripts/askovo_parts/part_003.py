# Source fragment 4 of askovo.py; executed by the facade.
from __future__ import annotations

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
def _write_report(audit: Audit) -> tuple[Path, Path]:
    paths = _study_paths(audit.study_dir)
    paths["audit_dir"].mkdir(parents=True, exist_ok=True)
    json_path = paths["audit_dir"] / "latest.json"
    md_path = paths["audit_dir"] / "latest.md"
    payload = audit.as_dict()
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Askovo audit",
        "",
        f"- Status: **{audit.status}**",
        f"- Stage: `{audit.requested_stage}`",
        f"- Study: `{audit.study_dir}`",
        "",
        "## Checks",
        "",
        "| Stage | Check | Status | Detail |",
        "| --- | --- | --- | --- |",
    ]
    for finding in audit.findings:
        detail = finding.detail.replace("|", "\\|")
        lines.append(f"| {finding.stage} | `{finding.check_id}` | {finding.status} | {detail} |")
    lines.extend(
        [
            "",
            "## Interpretation boundary",
            "",
            payload["meaning"],
            "",
        ]
    )
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return json_path, md_path
def _cdp_adapter_config() -> dict[str, Any]:
    """Adapter declaration for the first-party CDP transport on any platform."""
    return {
        "enabled": True,
        "researcher_role": "external_third_party",
        "connector_id": CDP_TRANSPORT_CONNECTOR_ID,
        "connector_revision": ASKOVO_VERSION,
        "connector_license": CDP_TRANSPORT_LICENSE,
        "collection_mode": CDP_COLLECTION_MODE,
        "access_basis": CDP_TRANSPORT_ACCESS_BASIS,
        "policy_status": "approved_for_study",
        "terms_reviewed_at": "待填写",
        "data_rights_reviewed_at": "待填写",
        "data_rights_basis": "待填写",
        "retention_rule": "待填写",
        "allow_personal_data": False,
        "min_unique_contexts": 3,
        "max_context_share": 0.5,
        "max_single_day_share": 0.35,
        "require_original_source": True,
        "treat_ai_summaries_as_discovery_only": True,
    }
def _create_workspace(
    target: Path,
    study_id: str,
    title: str,
    decision: str,
    platforms: list[str],
    cdp_platforms: set[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    template = Path(__file__).resolve().parents[1] / "assets" / "study-template"
    if not template.is_dir():
        raise FileNotFoundError(f"study template not found: {template}")
    target.mkdir(parents=True, exist_ok=True)
    shutil.copytree(template, target, dirs_exist_ok=True)
    connector_template_files = {
        template.parent / "collection-manifest-template.json": (
            target / "01-sources" / "collection-manifest-template.json"
        ),
        template.parent / "raw-connector-envelope-template.jsonl": (
            target / "02-data" / "raw" / "raw-connector-envelope-template.jsonl"
        ),
    }
    for source, destination in connector_template_files.items():
        if source.is_file():
            shutil.copyfile(source, destination)
    study_path = target / "study.json"
    study = _load_json(study_path)
    study["study_id"] = study_id
    study["title"] = title
    study["method_version"] = ASKOVO_VERSION
    study["decision"]["question"] = decision
    cdp_platforms = set(cdp_platforms or ())
    platform_templates: list[str] = []
    for platform in sorted(set(platforms)):
        source = template.parent / f"{platform}-route-template.csv"
        destination = target / "01-sources" / f"{platform}-routes.csv"
        shutil.copyfile(source, destination)
        platform_templates.append(str(destination))
        adapters = study.get("source_adapters", {})
        if not isinstance(adapters, dict):
            continue
        if platform in cdp_platforms:
            adapters[platform] = _cdp_adapter_config()
            continue
        if isinstance(adapters.get(platform), dict):
            adapters[platform]["enabled"] = True
            if adapters[platform].get("connector_id") == CDP_TRANSPORT_CONNECTOR_ID:
                adapters[platform]["connector_revision"] = ASKOVO_VERSION
    study_path.write_text(json.dumps(study, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return study, platform_templates
def command_init(args: argparse.Namespace) -> int:
    target = Path(args.study_dir).resolve()
    if target.exists() and any(target.iterdir()):
        print(f"refusing to overwrite non-empty directory: {target}", file=sys.stderr)
        return 2
    try:
        _, platform_templates = _create_workspace(
            target, args.study_id, args.title, args.decision, list(args.platform)
        )
    except (FileNotFoundError, OSError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "status": "created",
                "study_dir": str(target),
                "platform_templates": platform_templates,
                "connector_templates": [
                    str(target / "01-sources" / "collection-manifest-template.json"),
                    str(target / "02-data" / "raw" / "raw-connector-envelope-template.jsonl"),
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0
LEVEL_RANK = sure_engine.EVIDENCE_ORDER
CHAIN_RULES = (
    ("problem", "problem_evidence_ids", {"E1", "E2"}),
    ("solution", "solution_evidence_ids", {"E3"}),
    ("commercial", "commercial_evidence_ids", {"E4+", "E5"}),
)
AUDIT_BOUNDARY = (
    "审计检查产品推理是否断链、现有材料能支持到哪一级：不证明需求或产品成功，不估计总体比例，"
    "不把方案接受当发布就绪，不把观察行为当因果，也不替代人工语义复核与专业签收。"
)
def _load_evidence_by_id(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    try:
        records = _load_jsonl(path)
    except (OSError, json.JSONDecodeError, ValueError):
        return {}
    evidence_by_id: dict[str, dict[str, Any]] = {}
    for record in records:
        # One validity rule with delivery (A-1): audit and deliver must not
        # disagree on whether a record counts as decision evidence.
        if sure_engine.is_qualified_evidence(record):
            evidence_by_id[str(record.get("record_id"))] = record
    return evidence_by_id
def _claim_verdicts(
    judgments: list[Any],
    evidence_by_id: dict[str, dict[str, Any]],
    require_counter: bool,
) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    for index, judgment in enumerate(judgments, start=1):
        if not isinstance(judgment, dict):
            continue
        claim_id = str(judgment.get("id") or index)
        status = str(judgment.get("status") or "")
        reasons: list[str] = []
        chains: dict[str, Any] = {}
        referenced: set[str] = set()

        for name, field, accepted in CHAIN_RULES:
            ids = [str(value) for value in (judgment.get(field) or []) if str(value)]
            referenced.update(ids)
            observed = sorted(
                {str(evidence_by_id[value]["evidence_level"]) for value in ids if value in evidence_by_id},
                key=lambda level: LEVEL_RANK.get(level, -1),
            )
            ok = bool(set(observed) & accepted)
            chains[name] = {"ok": ok, "levels": observed, "evidence_ids": ids}
            if not ok:
                reasons.append(f"缺 {name} 链（需要 {', '.join(sorted(accepted))}）")

        counter_ids = [
            str(value) for value in (judgment.get("counter_evidence_ids") or []) if str(value)
        ]
        referenced.update(counter_ids)
        if require_counter and not counter_ids:
            reasons.append("缺反证")

        unknown = sorted(value for value in referenced if value not in evidence_by_id)
        if unknown:
            reasons.append("引用不存在的证据：" + ", ".join(unknown))

        if status == "validated" and "E2" not in chains["problem"]["levels"]:
            reasons.append(
                "validated 判断缺 E2 行为证据：问题链只有口头陈述或背景，"
                "至少需要一条观察到替代/绕行/失败行为的证据"
            )

        if status == "validated":
            context_key = str(judgment.get("context_key") or "").strip()
            if not context_key:
                reasons.append("validated 判断缺 context_key")
            else:
                mismatched = sorted(
                    value for value in referenced
                    if value in evidence_by_id
                    and str(evidence_by_id[value].get("context_key") or "").strip() != context_key
                )
                if mismatched:
                    reasons.append("证据 context_key 不一致：" + ", ".join(mismatched))

        all_levels = sorted(
            {str(evidence_by_id[value]["evidence_level"]) for value in referenced if value in evidence_by_id},
            key=lambda level: LEVEL_RANK.get(level, -1),
        )
        max_level = all_levels[-1] if all_levels else "none"

        if status == "validated":
            verdict = "supported" if not reasons else "exceeds_evidence"
        elif status == "rejected":
            verdict = "rejected"
        elif status == "deprioritized":
            verdict = "deprioritized"
        else:
            verdict = "open"

        claims.append(
            {
                "id": claim_id,
                "title": str(judgment.get("title") or ""),
                "claimed_status": status,
                "confidence": str(judgment.get("confidence") or ""),
                "verdict": verdict,
                "max_evidence_level": max_level,
                "chains": chains,
                "counter_evidence": len(counter_ids),
                "gaps": [str(value) for value in (judgment.get("gaps") or [])],
                "next_test": str(judgment.get("next_test") or ""),
                "reasons": reasons,
            }
        )
    return claims
def _audit_next_actions(payload: dict[str, Any]) -> list[str]:
    actions: list[str] = []
    for claim in payload["claims"]:
        if claim["verdict"] == "exceeds_evidence":
            actions.append(
                f"把 {claim['id']} 降级为 needs-validation，或补齐：" + "；".join(claim["reasons"])
            )
    failed = {item["id"]: item for item in payload["checks"] if item["status"] == "fail"}
    if "study_contract" in failed:
        actions.append("补全 study.json 的决策问题、假设、证伪条件与停止规则")
    for check_id in sorted(failed):
        if check_id.endswith("_source_design"):
            actions.append(f"补全 {check_id[:-14]} 的 data_rights_basis / retention_rule / terms_reviewed_at")
    if "evidence_records" in failed:
        actions.append("按产品推理节点的缺口补采，不要用无关数据量填补质量门槛")
    if "product_reasoning" in failed:
        detail = failed["product_reasoning"].get("detail", "")
        actions.append("修复产品推理链的节点、推导理由或证据关联：" + detail)
    if "demand_judgments" in failed and not payload["claims"]:
        actions.append("补写 04-findings/demand-judgments.json，并为每条判断挂上证据 id")
    if not payload["claims"]:
        actions.append("先写至少一条 demand judgment，再跑 audit")
    return actions[:8]
def _render_audit_md(payload: dict[str, Any]) -> str:
    verdict_zh = "可支持" if payload["status"] == "pass" else "不可支持（或超出证据）"
    lines = [
        "# Askovo 审计结论",
        "",
        f"- 研究：`{payload['study_id']}` — {payload['study_title']}",
        f"- 方法版本：`{payload['method_version']}`"
        + (f"（⚠ {payload['version_warning']}）" if payload.get("version_warning") else ""),
        f"- 审计时间：{payload['generated_at']}",
        f"- 结论：**{verdict_zh}**",
        "",
    ]
    if payload.get("decision_question"):
        lines.extend(["## 要回答的决定", "", payload["decision_question"], ""])

    reasoning = payload.get("product_reasoning") or {}
    lines.extend(["## 产品推理主链", ""])
    if reasoning.get("chains"):
        lines.append(
            f"- 推理链：{reasoning.get('chains', 0)} 条；已形成产品决策：{reasoning.get('decided', reasoning.get('validated', 0))} 条"
        )
        supporting = reasoning.get("supporting_states", {})
        if supporting:
            lines.append("- 独立支撑状态：" + json.dumps(supporting, ensure_ascii=False))
        lines.append("")
        lines.append("| 节点 | 已填节点 | 证据支持节点 | 有证据引用 |")
        lines.append("| --- | --- | --- | --- |")
        for node in sure_engine.REASONING_NODES:
            item = reasoning.get("nodes", {}).get(node, {})
            lines.append(
                f"| {sure_engine.REASONING_NODE_LABELS[node]} | {item.get('total', 0)} | "
                f"{item.get('validated', 0)} | {item.get('with_evidence', 0)} |"
            )
        lines.append("- 注意：节点有证据不等于推导成立；每条 incoming rationale 与假设仍需人工审查。")
    else:
        lines.append("尚未建立产品推理链；当前结果只是旧版需求证据审计。")
    lines.append("")

    summary = payload["summary"]
    lines.extend(
        [
            "## 材料概况",
            "",
            f"- 证据记录：{summary['records']} 条",
            f"- 重复率：{summary['duplicate_rate']:.1%}",
            f"- 主导来源占比：{summary['dominant_source_share']:.1%}",
            f"- 判断：{summary['claims']} 条（可支持 {summary['supported']}、"
            f"超出证据 {summary['overclaims']}、未定 {summary['open']}）",
            "",
            "## 判断与证据",
            "",
        ]
    )
    if payload["claims"]:
        lines.append("| 判断 | 声称状态 | 最高证据 | 问题链 | 方案链 | 商业链 | 结论 |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        verdict_label = {
            "supported": "可支持",
            "exceeds_evidence": "**超出证据**",
            "open": "未定",
            "rejected": "已否决",
            "deprioritized": "降级",
        }
        for claim in payload["claims"]:
            chains = claim["chains"]
            tick = lambda key: "✓" if chains[key]["ok"] else "✗"
            lines.append(
                f"| {claim['id']} {claim['title']} | {claim['claimed_status']} | "
                f"{claim['max_evidence_level']} | {tick('problem')} | {tick('solution')} | "
                f"{tick('commercial')} | {verdict_label.get(claim['verdict'], claim['verdict'])} |"
            )
    else:
        lines.append("尚无 demand judgment。")
    lines.append("")

    qualification = payload.get("evidence_qualification") or {}
    flagged = qualification.get("needs_requalification") or []
    review_pending = qualification.get("review_required") or []
    if flagged or review_pending:
        lines.extend(["## 证据资格（A-01 正交维度）", ""])
        eligibility_counts = (qualification.get("counts") or {}).get("claim_eligibility") or {}
        lines.append(
            "- 结论资格分布：" + json.dumps(eligibility_counts, ensure_ascii=False)
            + f"；独立来源 {qualification.get('independent_sources', 0)} 个"
            + f"（共 {qualification.get('records_total', 0)} 条记录；复制不提升独立性）"
        )
        per_record = qualification.get("records") or {}
        for record_id in flagged:
            info = per_record.get(record_id) or {}
            reasons = "；".join(info.get("reasons") or []) or "跨维度冲突"
            lines.append(f"- 待重审 `{record_id}`：{reasons}")
        for record_id in review_pending:
            if record_id in flagged:
                continue
            lines.append(f"- 待人工审核 `{record_id}`：商业行为 × 来源不可核实，未授予商业资格")
        lines.append("")

    lines.extend(["## 缺口与下一步", ""])
    actions = payload.get("next_actions") or []
    if actions:
        lines.extend(f"- {action}" for action in actions)
    else:
        lines.append("- 未发现需要阻断的缺口；继续补采或进入写作。")
    lines.extend(["", "## 边界", "", payload["meaning"], ""])
    return "\n".join(lines)
def command_demo(args: argparse.Namespace) -> int:
    """Run the bundled synthetic sample in a temporary directory."""
    sample_dir = "sample-study-fullstack" if getattr(args, "story", "") == "fullstack" else "sample-study"
    source = next(
        (
            candidate for candidate in (
                Path(__file__).resolve().parents[3] / "examples" / sample_dir,
                Path(__file__).resolve().parents[1] / "examples" / sample_dir,
            )
            if candidate.is_dir()
        ),
        None,
    )
    if source is None:
        print("bundled sample not found in this installation", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / sample_dir
        shutil.copytree(source, target)
        return command_audit(
            argparse.Namespace(study_dir=str(target), claim=None, json=False)
        )
def audit_payload(root: Path, *, claim: str = "") -> dict[str, Any]:
    """Build the audit payload shared by `askovo audit` and the research loop.

    Raises ValueError when the study is missing, malformed, or the claim filter
    matches nothing; callers keep their own CLI error surface.
    """
    root = Path(root).resolve()
    study_path = root / "study.json"
    if not study_path.is_file():
        raise ValueError(f"missing study.json under {root}")
    study = _load_json(study_path)
    if not isinstance(study, dict):
        raise ValueError("study.json must contain an object")

    audit = audit_study(root, "full")
    paths = _study_paths(root)
    try:
        signals = _compute_signals(root, study)
    except (OSError, json.JSONDecodeError, ValueError):
        signals = {}
    evidence_by_id = _load_evidence_by_id(paths["evidence"])

    judgments: list[Any] = []
    if paths["judgments"].is_file():
        try:
            loaded = _load_json(paths["judgments"])
            if isinstance(loaded, list):
                judgments = loaded
        except (OSError, json.JSONDecodeError):
            judgments = []
    gates = study.get("quality_gates")
    if not isinstance(gates, dict):
        gates = {}
    require_counter = bool(gates.get("require_counter_evidence_for_validated", True))
    claims = _claim_verdicts(judgments, evidence_by_id, require_counter)

    focus = str(claim or "").strip()
    if focus:
        needle = focus.casefold()
        claims = [
            claim
            for claim in claims
            if needle in " ".join(
                [claim["id"], claim["title"], claim["claimed_status"]]
            ).casefold()
        ]
        if not claims:
            raise ValueError(f"no claim matched {focus!r}")

    overclaims = [claim for claim in claims if claim["verdict"] == "exceeds_evidence"]
    status = "pass" if audit.status == "pass" and not overclaims else "fail"
    # A-01 正交资格投影：不改写 evidence_level，只派生三属性并标记跨维度冲突
    evidence_qualification = sure_engine.evidence_qualification(list(evidence_by_id.values()))
    reasoning_summary = audit.metrics.get("product_reasoning", {})
    summary = {
        "records": int(signals.get("record_count", 0) or 0),
        "duplicate_rate": float(signals.get("normalized_duplicate_rate", 0.0) or 0.0),
        "dominant_source_share": float(signals.get("dominant_source_family_share", 0.0) or 0.0),
        "claims": len(claims),
        "supported": sum(1 for claim in claims if claim["verdict"] == "supported"),
        "overclaims": len(overclaims),
        "open": sum(1 for claim in claims if claim["verdict"] == "open"),
        "product_chains": int(reasoning_summary.get("chains", 0) or 0),
        "decided_product_chains": int(reasoning_summary.get("decided", 0) or 0),
    }
    payload: dict[str, Any] = {
        "status": status,
        "study_id": str(study.get("study_id", "")),
        "study_title": str(study.get("title", "")),
        "method_version": str(study.get("method_version") or ASKOVO_VERSION),
        "version_warning": (
            None
            if str(study.get("method_version") or ASKOVO_VERSION) == ASKOVO_VERSION
            else f"study records {study.get('method_version') or 'unknown'}; current runtime is {ASKOVO_VERSION}"
        ),
        "decision_question": str(
            (study.get("decision") if isinstance(study.get("decision"), dict) else {}).get(
                "question", ""
            )
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "checks": [item.as_dict() for item in audit.findings],
        "signals": signals,
        "claims": claims,
        "product_reasoning": reasoning_summary,
        "evidence_qualification": evidence_qualification,
        "summary": summary,
        "meaning": AUDIT_BOUNDARY,
    }
    payload["next_actions"] = _audit_next_actions(payload)
    return payload
def command_audit(args: argparse.Namespace) -> int:
    root = Path(args.study_dir).resolve()
    try:
        payload = audit_payload(root, claim=getattr(args, "claim", "") or "")
    except (OSError, json.JSONDecodeError) as exc:
        print(f"cannot parse study.json: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    summary = payload["summary"]
    paths = _study_paths(root)
    paths["audit_dir"].mkdir(parents=True, exist_ok=True)
    json_path = paths["audit_dir"] / "audit.json"
    md_path = paths["audit_dir"] / "audit.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(_render_audit_md(payload), encoding="utf-8")

    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"Askovo 审计：{payload['study_id']} — {payload['status']}")
        if payload.get("version_warning"):
            print(f"- 版本警告：{payload['version_warning']}")
        print(
            f"- 记录 {summary['records']} 条；重复率 {summary['duplicate_rate']:.1%}；"
            f"主导来源 {summary['dominant_source_share']:.1%}"
        )
        print(
            f"- 判断 {summary['claims']} 条：可支持 {summary['supported']}、"
            f"超出证据 {summary['overclaims']}、未定 {summary['open']}"
        )
        for action in payload["next_actions"][:3]:
            print(f"- 下一步：{action}")
        print(f"- 报告：{md_path}")
    return 0 if payload["status"] == "pass" else 1
def command_check(args: argparse.Namespace) -> int:
    audit = audit_study(Path(args.study_dir), args.stage)
    payload = audit.as_dict()
    if args.write_report:
        json_path, md_path = _write_report(audit)
        payload["report_files"] = [str(json_path), str(md_path)]
    fmt = getattr(args, "format", "auto")
    if fmt == "auto":
        fmt = "text" if sys.stdout.isatty() else "json"
    if fmt == "text":
        print(f"Askovo 研究门（{args.stage}）：{audit.status}")
        for check in payload.get("checks", []):
            if check.get("status") == "pass":
                continue
            print(f"- [{str(check.get('status', '')).upper()}] {check.get('id')}")
            for part in str(check.get("detail") or "").split("; "):
                if part:
                    print(f"    - {part}")
        print("- 下一步：按 `01-sources/fill-checklist.md` 的顺序补主链，再重跑 check")
        print("- 机器可读：加 `--format json`")
        return 0 if audit.status == "pass" else 1
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if audit.status == "pass" else 1
FAMILY_METRIC_CONTRACT = {
    "growovo_metric": "developer_activation_rate",
    "growovo_version": "1.0.0",
    "verovo_criteria": "buyer-acceptance-v1",
}
def _metric_map_payload(study_dir: Path, chain_id: str) -> dict[str, Any]:
    reasoning_path = study_dir / "04-findings" / "product-reasoning.json"
    if not reasoning_path.is_file():
        raise FileNotFoundError(
            f"缺少 {reasoning_path}：先用 `askovo chain {study_dir}` 写入七节点主链，再生成指标映射"
        )
    reasoning = json.loads(reasoning_path.read_text(encoding="utf-8"))
    chains = reasoning.get("chains") if isinstance(reasoning, dict) else None
    if not isinstance(chains, list) or not chains:
        raise ValueError("product-reasoning.json 没有 chains；先用 `askovo chain` 建立主链")
    chain: dict[str, Any] | None = None
    if chain_id:
        for item in chains:
            if isinstance(item, dict) and str(item.get("id")) == chain_id:
                chain = item
                break
        if chain is None:
            available = ", ".join(str(item.get("id")) for item in chains if isinstance(item, dict))
            raise ValueError(f"找不到链 {chain_id!r}；已有：{available}")
    else:
        chain = chains[0] if isinstance(chains[0], dict) else None
        if chain is None:
            raise ValueError("product-reasoning.json 的 chains[0] 不是对象")
    nodes = chain.get("nodes") if isinstance(chain.get("nodes"), dict) else {}
    need = nodes.get("need") if isinstance(nodes.get("need"), dict) else {}
    measure = str(need.get("measure") or "").strip()
    metric_id = str(need.get("metric_id") or "").strip()
    payload: dict[str, Any] = {
        "status": "mapped_with_gap",
        "chain_id": chain.get("id", ""),
        "askovo_metric_text": measure,
        "askovo_has_metric_id": bool(metric_id),
        "askovo_metric_id": metric_id or None,
        **FAMILY_METRIC_CONTRACT,
        "shared_registry": False,
        "consistent": False,
        "gap": "Askovo 只产出自由文本测量口径，无 metric id；三产品无共享注册表",
        "convergence_plan": [
            "统一 metric id 注册表",
            "把 need.measure 绑定到 metric id",
            "重跑映射使 consistent=true",
        ],
    }
    if not measure:
        payload["status"] = "mapped_with_gap"
        payload["gap"] = "need.measure 为空（主链需求节点未填写测量口径）；" + payload["gap"]
    return payload
def command_metric(args: argparse.Namespace) -> int:
    study_dir = Path(args.study_dir).resolve()
    try:
        payload = _metric_map_payload(study_dir, str(getattr(args, "chain", "") or ""))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(
            json.dumps(
                {
                    "status": "error",
                    "reason_code": "INPUT_REQUIRED",
                    "message": str(exc),
                },
                ensure_ascii=False,
                indent=1,
            )
        )
        return 2
    out = Path(args.out) if getattr(args, "out", "") else study_dir / "04-findings" / "metric-map.json"
    if not out.is_absolute():
        out = study_dir / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    payload["metric_map_file"] = str(out)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0
def command_connectors(args: argparse.Namespace) -> int:
    try:
        registry = _load_connector_registry()
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"cannot load connector registry: {exc}", file=sys.stderr)
        return 2
    connectors = [item for item in registry["connectors"] if isinstance(item, dict)]
    if args.platform:
        connectors = [item for item in connectors if item.get("platform") == args.platform]
    if not args.include_blocked:
        connectors = [item for item in connectors if item.get("decision") != "blocked"]
    connectors.sort(key=lambda item: (str(item.get("platform")), str(item.get("id"))))
    print(
        json.dumps(
            {
                "schema_version": registry.get("schema_version"),
                "reviewed_at": registry.get("reviewed_at"),
                "platform": args.platform,
                "include_blocked": args.include_blocked,
                "count": len(connectors),
                "connectors": connectors,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0
HISTORICAL_DEFAULT_WINDOW = ("2021-10-01", "2023-09-30")
def _allocate_platform_shares(
    platform_types: dict[str, str]
) -> tuple[dict[str, float], list[str]]:
    """Share sample volume across enabled platforms by platform-type weight.

    Applies an iterative cap so one platform stays under PLAN_MAX_PLATFORM_SHARE
    when at least two platforms are enabled; a lone platform takes everything and
    the caller records a single-family warning.
    """
    warnings: list[str] = []
    if not platform_types:
        return {}, warnings
    if len(platform_types) == 1:
        platform = next(iter(platform_types))
        warnings.append(
            f"{platform} is the only enabled platform; the study cannot pass "
            f"max_source_family_share={PLAN_MAX_PLATFORM_SHARE} without a second source family"
        )
        return {platform: 1.0}, warnings

    raw = {
        platform: PLAN_TYPE_WEIGHTS.get(platform_type, 0.1)
        for platform, platform_type in platform_types.items()
    }
    total = sum(raw.values())
    shares = {platform: value / total for platform, value in raw.items()}
    for _ in range(len(shares)):
        over = {p for p, s in shares.items() if s > PLAN_MAX_PLATFORM_SHARE}
        if not over:
            break
        for platform in over:
            shares[platform] = PLAN_MAX_PLATFORM_SHARE
        remainder = 1.0 - PLAN_MAX_PLATFORM_SHARE * len(over)
        under = {p: raw[p] for p in shares if p not in over}
        under_total = sum(under.values())
        if under_total <= 0:
            break
        for platform, value in under.items():
            shares[platform] = remainder * value / under_total
    return shares, warnings
def _allocate_whole_targets(weights: list[float], total: int) -> list[int]:
    """Allocate an exact total with one record minimum per positive route."""
    if not weights:
        return []
    if total < len(weights):
        raise ValueError(f"target {total} cannot cover {len(weights)} routes with a minimum of 1 each")
    safe_weights = [max(0.0, float(weight)) for weight in weights]
    weight_total = sum(safe_weights)
    if weight_total <= 0:
        safe_weights = [1.0] * len(weights)
        weight_total = float(len(weights))
    remaining = total - len(weights)
    raw_additions = [remaining * weight / weight_total for weight in safe_weights]
    allocated = [1 + int(addition) for addition in raw_additions]
    leftover = total - sum(allocated)
    order = sorted(
        range(len(weights)),
        key=lambda index: (-(raw_additions[index] - int(raw_additions[index])), index),
    )
    for index in order[:leftover]:
        allocated[index] += 1
    return allocated
def _scale_route_targets(routes_csv: Path, quota: int) -> None:
    if not routes_csv.is_file():
        return
    with routes_csv.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        fieldnames = list(reader.fieldnames or [])
    if not rows:
        return
    current_targets: list[int] = []
    for row in rows:
        try:
            current_targets.append(int(row.get("target_records", "0")))
        except (TypeError, ValueError):
            current_targets.append(0)
    if sum(current_targets) <= 0:
        return
    scaled = _allocate_whole_targets([float(value) for value in current_targets], quota)
    for row, value in zip(rows, scaled):
        row["target_records"] = str(value)
    with routes_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
def _write_planned_source_plan(
    source_plan_csv: Path, platform_quotas: dict[str, int]
) -> None:
    fieldnames = [
        "corpus_role",
        "source_family",
        "route_or_query",
        "target_records",
        "cap_share",
        "access_status",
        "known_bias",
        "reasoning_nodes",
    ]
    reasoning_targets = {
        "direct_solution": "feature;product",
        "open_scene": "scene;user;pain;need",
        "substitute_rejector": "pain;need;feature",
        "post_purchase_support": "feature;product",
        "control": "scene;user;pain",
    }
    rows = []
    for platform in sorted(platform_quotas):
        quota = platform_quotas[platform]
        role_targets = dict(zip(
            PLAN_ROLE_WEIGHTS,
            _allocate_whole_targets(list(PLAN_ROLE_WEIGHTS.values()), quota),
        ))
        for role, target in role_targets.items():
            rows.append(
                {
                    "corpus_role": role,
                    "source_family": platform,
                    "route_or_query": f"see 01-sources/{platform}-routes.csv",
                    "target_records": str(target),
                    "cap_share": "0.40",
                    "access_status": "planned",
                    "known_bias": PLAN_PLATFORM_BIAS.get(platform, ""),
                    "reasoning_nodes": reasoning_targets[role],
                }
            )
    with source_plan_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
