"""Research execution & workflow CLI subparsers: capture, collect, loop, decide, watch, queue."""
from __future__ import annotations

import argparse

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import capture_plan  # noqa: E402
import decision_brief  # noqa: E402
import decision_review  # noqa: E402
import decide  # noqa: E402
import evidence_page  # noqa: E402
import issue_structuring  # noqa: E402
import research_watch  # noqa: E402
import sure_engine  # noqa: E402

from askovo.commands.capture_cmds import (
    command_browser,
    command_capture,
    command_capture_plan,
    command_collect,
    command_queue_run,
)
from askovo.commands.intel_cmds import (
    command_execution_verify,
    command_decide_why,
    command_intel,
    command_next,
)
from askovo.commands.study_cmds import (
    command_brief,
    command_decide,
    command_delta,
    command_issues,
    command_loop,
    command_page,
    command_proof,
    command_research,
    command_review,
    command_watch,
)


def register_research_parsers(subparsers: argparse._SubParsersAction) -> None:
    collect_parser = subparsers.add_parser(
        "collect", help="run a platform collector with quota, manifest and dedup"
    )
    collect_parser.add_argument("study_dir")
    collect_parser.add_argument("--platform", required=True)
    collect_parser.add_argument("--query", required=True)
    collect_parser.add_argument("--limit", type=int, default=100)
    collect_parser.add_argument("--account", default="", help="persistent account_id or handle")
    collect_parser.add_argument("--account-policy", help="account-quotas.json path; defaults to the persistent user policy")
    collect_parser.add_argument("--dry-run", action="store_true")
    collect_parser.add_argument("--fixture", help="local JSONL/CSV fixture for offline collection")
    collect_parser.add_argument("--cdp-url", help="Chrome DevTools endpoint, e.g. http://127.0.0.1:9222")
    collect_parser.add_argument("--url", help="authorized visible page URL for CDP")
    collect_parser.add_argument("--ack-terms", action="store_true", help="acknowledge platform terms and authorized session")
    collect_parser.add_argument(
        "--attach-existing", action="store_true",
        help="attach to the exact already-open authorized page instead of opening a new tab",
    )
    collect_parser.add_argument(
        "--fallback-public", action="store_true",
        help="when API credentials or a local browser are unavailable, fall back to keyless public "
             "endpoints or public web search indexing (labelled transparently in the manifest) "
             "instead of halting the task",
    )
    collect_parser.add_argument(
        "--site", default="",
        help="optional sub-site for multi-site platforms (e.g. Stack Exchange site such as blender, gamedev, photography)",
    )
    collect_parser.set_defaults(func=command_collect)

    browser_parser = subparsers.add_parser(
        "browser",
        help="inspect, launch, or stop the local isolated CDP browser and probe WebBridge readiness",
    )
    browser_sub = browser_parser.add_subparsers(dest="browser_action", required=True)
    browser_status_parser = browser_sub.add_parser(
        "status", help="check installed browsers, loopback CDP port, open tabs, and WebBridge daemon"
    )
    browser_status_parser.add_argument("--port", type=int, default=9222)
    browser_status_parser.add_argument("--cdp-url", default="")
    browser_status_parser.add_argument("--daemon-url", default="", help="optional local WebBridge URL")
    browser_status_parser.set_defaults(func=command_browser)

    browser_launch_parser = browser_sub.add_parser(
        "launch",
        help="launch (or reuse) an isolated local Chrome/Chromium/Edge with loopback CDP enabled",
    )
    browser_launch_parser.add_argument("--port", type=int, default=9222)
    browser_launch_parser.add_argument("--profile", default="", help="persistent isolated profile directory (default ~/.askovo/browser-profile)")
    browser_launch_parser.add_argument("--open-platforms", default="", help="comma-separated platforms to open tabs for, e.g. x,reddit,youtube,bilibili")
    browser_launch_parser.add_argument("--url", action="append", default=[], help="initial http(s) URL to open (repeatable)")
    browser_launch_parser.add_argument("--binary", default="", help="explicit path to Chrome/Chromium/Edge executable")
    browser_launch_parser.add_argument("--wait", type=float, default=12.0, help="seconds to wait for CDP readiness")
    browser_launch_parser.set_defaults(func=command_browser)

    browser_stop_parser = browser_sub.add_parser(
        "stop", help="stop the local browser previously launched by `askovo browser launch`"
    )
    browser_stop_parser.add_argument("--port", type=int, default=9222)
    browser_stop_parser.set_defaults(func=command_browser)

    browser_tabs_parser = browser_sub.add_parser(
        "tabs", help="list open visible tabs on the loopback CDP browser with platform tags"
    )
    browser_tabs_parser.add_argument("--port", type=int, default=9222)
    browser_tabs_parser.add_argument("--cdp-url", default="")
    browser_tabs_parser.set_defaults(func=command_browser)

    capture_parser = subparsers.add_parser(
        "capture", help="capture an authorized visible page via CDP, then review the "
                        "candidate: only `accept --by NAME` registers evidence")
    capture_sub = capture_parser.add_subparsers(dest="capture_action", required=True)
    capture_page_parser = capture_sub.add_parser(
        "page", help="capture an authorized visible page (text + screenshot + optional OCR)")
    capture_page_parser.add_argument("study_dir")
    capture_page_parser.add_argument("--url", required=True, help="authorized visible page URL")
    capture_page_parser.add_argument("--cdp-url", default="", help="Chrome DevTools endpoint (default http://127.0.0.1:9222)")
    capture_page_parser.add_argument("--ack-terms", action="store_true", help="acknowledge platform terms and your authorization to view this page")
    capture_page_parser.add_argument("--ocr", action="store_true", help="run local macOS Vision OCR on the screenshot")
    capture_page_parser.add_argument("--wait", type=float, default=2.0, help="seconds to wait before capture")
    capture_page_parser.add_argument("--attach-existing", action="store_true",
                                     help="attach to an exact already-open visible page; do not navigate or create a tab")
    capture_list_parser = capture_sub.add_parser("list", help="list capture candidates and their review status")
    capture_list_parser.add_argument("study_dir")
    capture_accept_parser = capture_sub.add_parser(
        "accept", help="register one reviewed capture into the evidence store (named human required)")
    capture_accept_parser.add_argument("study_dir")
    capture_accept_parser.add_argument("--capture", required=True, help="capture id from `capture list`")
    capture_accept_parser.add_argument("--by", default="", help="named human reviewer")
    capture_accept_parser.add_argument("--evidence-level", default="",
                                       help="requested cap only: E0/E1/E2, or E3 with --concept-test; "
                                            "the registered level is derived from the source "
                                            "structure and the review (a higher request is downgraded)")
    capture_accept_parser.add_argument("--observation", default="", choices=("", "context", "statement", "practice"),
                                       help="what the reviewer actually observed: context/statement/"
                                            "practice; E2 requires practice")
    capture_accept_parser.add_argument("--concept-test", default="",
                                       help="JSON record enabling E3: stimulus/sample_size/"
                                            "response_metric/result")
    capture_accept_parser.add_argument("--corpus-role", default="open_scene")
    capture_accept_parser.add_argument("--context-key", default="")
    capture_accept_parser.add_argument("--from", dest="from_text", default="page", choices=("page", "ocr"),
                                       help="register the page text or the OCR text")
    capture_reject_parser = capture_sub.add_parser(
        "reject", help="mark a candidate rejected; the evidence store is never touched")
    capture_reject_parser.add_argument("study_dir")
    capture_reject_parser.add_argument("--capture", required=True)
    capture_reject_parser.add_argument("--by", default="", help="named human reviewer")
    capture_reject_parser.add_argument("--reason", default="", help="why this page is not evidence")
    plan_parser = capture_sub.add_parser(
        "plan", help="build, authorize and track a bounded evidence capture plan; "
                     "a plan is never evidence and candidates still need named review")
    plan_sub = plan_parser.add_subparsers(dest="plan_action", required=True)

    plan_build_parser = plan_sub.add_parser(
        "build", help="freeze a draft plan from one chain's next_test")
    plan_build_parser.add_argument("study_dir")
    plan_build_parser.add_argument("--chain", required=True)
    plan_build_parser.add_argument("--out", default="", help="output dir (default 04-findings/capture-plans/<plan_id>)")
    plan_build_parser.add_argument("--version", default="1")
    plan_build_parser.add_argument("--objective", default="")
    plan_build_parser.add_argument("--research-question", default="")
    plan_build_parser.add_argument("--methods", default="", help="comma list: interview,survey,diary,task_observation")
    plan_build_parser.add_argument("--participant-segment", default="")
    plan_build_parser.add_argument("--participant-criteria", default="")
    plan_build_parser.add_argument("--participant-count", type=int, default=None)
    plan_build_parser.add_argument("--consent-boundary", default="")
    plan_build_parser.add_argument("--consent-recording", default="")
    plan_build_parser.add_argument("--consent-withdrawal", default="")
    plan_build_parser.add_argument("--consent-data-handling", default="")
    plan_build_parser.add_argument("--stop", action="append", default=[], help="stop condition (repeatable)")
    plan_build_parser.add_argument("--trigger", action="append", default=[], help="re-authorization trigger (repeatable)")
    plan_build_parser.add_argument("--window-start", default="")
    plan_build_parser.add_argument("--window-end", default="")
    plan_build_parser.add_argument("--at", default="")
    plan_build_parser.set_defaults(func=command_capture_plan)

    plan_submit_parser = plan_sub.add_parser("submit", help="submit a draft plan for named review")
    plan_submit_parser.add_argument("plan")
    plan_submit_parser.add_argument("--actor", required=True)
    plan_submit_parser.add_argument("--note", default="")
    plan_submit_parser.add_argument("--at", default="")
    plan_submit_parser.set_defaults(func=command_capture_plan)

    plan_review_parser = plan_sub.add_parser("review", help="record one named human review decision")
    plan_review_parser.add_argument("plan")
    plan_review_parser.add_argument("--reviewer", required=True)
    plan_review_parser.add_argument("--decision", required=True, choices=capture_plan.REVIEW_DECISIONS)
    plan_review_parser.add_argument("--note", default="")
    plan_review_parser.add_argument("--ref", default="")
    plan_review_parser.add_argument("--at", default="")
    plan_review_parser.set_defaults(func=command_capture_plan)

    plan_authorize_parser = plan_sub.add_parser(
        "authorize", help="authorize a reviewed plan; missing stop conditions or consent block it")
    plan_authorize_parser.add_argument("plan")
    plan_authorize_parser.add_argument("--by", required=True)
    plan_authorize_parser.add_argument("--ref", default="")
    plan_authorize_parser.add_argument("--at", default="")
    plan_authorize_parser.set_defaults(func=command_capture_plan)

    plan_start_parser = plan_sub.add_parser("start", help="mark an authorized plan as collecting")
    plan_start_parser.add_argument("plan")
    plan_start_parser.add_argument("--actor", required=True)
    plan_start_parser.add_argument("--at", default="")
    plan_start_parser.set_defaults(func=command_capture_plan)

    plan_import_parser = plan_sub.add_parser(
        "import", help="import notes as candidates (evidence_level stays null)")
    plan_import_parser.add_argument("plan")
    plan_import_parser.add_argument("--candidates", required=True, help="JSON array or {candidates: [...]}")
    plan_import_parser.add_argument("--at", default="")
    plan_import_parser.set_defaults(func=command_capture_plan)

    plan_withdraw_parser = plan_sub.add_parser("withdraw", help="withdraw authorization; candidates become unusable")
    plan_withdraw_parser.add_argument("plan")
    plan_withdraw_parser.add_argument("--actor", required=True)
    plan_withdraw_parser.add_argument("--reason", required=True)
    plan_withdraw_parser.add_argument("--at", default="")
    plan_withdraw_parser.set_defaults(func=command_capture_plan)

    plan_close_parser = plan_sub.add_parser("close", help="close a plan; no further imports")
    plan_close_parser.add_argument("plan")
    plan_close_parser.add_argument("--actor", required=True)
    plan_close_parser.add_argument("--note", default="")
    plan_close_parser.add_argument("--at", default="")
    plan_close_parser.set_defaults(func=command_capture_plan)

    plan_counter_parser = plan_sub.add_parser(
        "counter", help="append counter evidence; the frozen source snapshot is never rewritten")
    plan_counter_parser.add_argument("plan")
    plan_counter_parser.add_argument("--summary", required=True)
    plan_counter_parser.add_argument("--ref", default="")
    plan_counter_parser.add_argument("--source-ref", default="")
    plan_counter_parser.add_argument("--observed-at", default="")
    plan_counter_parser.add_argument("--note", default="")
    plan_counter_parser.add_argument("--at", default="")
    plan_counter_parser.set_defaults(func=command_capture_plan)

    plan_render_parser = plan_sub.add_parser("render", help="re-render the plan documents")
    plan_render_parser.add_argument("plan")
    plan_render_parser.add_argument("--out", default="")
    plan_render_parser.set_defaults(func=command_capture_plan)

    plan_screen_parser = plan_sub.add_parser(
        "screen", help="export named participant eligibility/consent screening without recruiting")
    plan_screen_parser.add_argument("--plan", required=True)
    plan_screen_parser.add_argument("--file", required=True, help="participant screening review JSON")
    plan_screen_parser.add_argument("--by", required=True)
    plan_screen_parser.add_argument("--at", default="")
    plan_screen_parser.add_argument("--out", required=True, help="new roster JSON; never overwritten")
    plan_screen_parser.set_defaults(func=command_capture_plan)

    plan_invitations_parser = plan_sub.add_parser(
        "invitations", help="create private eligibility tokens and a public hash registry; never sends them")
    plan_invitations_parser.add_argument("--plan", required=True)
    plan_invitations_parser.add_argument("--file", required=True, help="participant screening roster JSON")
    plan_invitations_parser.add_argument("--experiment-id", required=True)
    plan_invitations_parser.add_argument("--out", required=True, help="new private invitation JSON")
    plan_invitations_parser.set_defaults(func=command_capture_plan)

    plan_show_parser = plan_sub.add_parser("show", help="print the stored plan JSON")
    plan_show_parser.add_argument("plan")
    plan_show_parser.set_defaults(func=command_capture_plan)

    plan_experiment_parser = plan_sub.add_parser(
        "export-experiment",
        help="project a capture plan and explicit host design into the shared experiment contract")
    plan_experiment_parser.add_argument("--plan", required=True)
    plan_experiment_parser.add_argument("--design", required=True,
                                        help="JSON hypothesis/design/registration; never inferred")
    plan_experiment_parser.add_argument("--out", required=True,
                                        help="new JSON path; existing files are never overwritten")
    plan_experiment_parser.set_defaults(func=command_capture_plan)

    plan_candidate_review = plan_sub.add_parser(
        "review-candidate",
        help="accept one candidate into canonical evidence or reject it, with named review")
    plan_candidate_review.add_argument("--plan", required=True)
    plan_candidate_review.add_argument("--candidate", required=True)
    plan_candidate_review.add_argument("--decision", required=True, choices=("accept", "reject"))
    plan_candidate_review.add_argument("--by", required=True)
    plan_candidate_review.add_argument("--reason", required=True)
    plan_candidate_review.add_argument("--observation", default="statement",
                                       choices=("context", "statement", "practice"))
    plan_candidate_review.add_argument("--corpus-role", default="open_scene")
    plan_candidate_review.add_argument("--evidence-level", default="",
                                       choices=("", "E0", "E1", "E2"))
    plan_candidate_review.add_argument("--at", default="")
    plan_candidate_review.set_defaults(func=command_capture_plan)

    capture_parser.set_defaults(func=command_capture)

    research_parser = subparsers.add_parser(
        "research",
        help="plan, authorize and execute a bounded research action list; no source is "
             "collected until the operator explicitly authorizes the current plan",
    )
    research_parser.add_argument("action", choices=("plan", "authorize", "run", "status"))
    research_parser.add_argument("study_dir")
    research_parser.add_argument("--actions", help="action-list JSON (plan/run)")
    research_parser.add_argument("--reset", action="store_true", help="replace an existing run state")
    research_parser.add_argument("--authorize", action="store_true",
                                 help="authorize the current action-list hash before running")
    research_parser.add_argument("--by", default="operator",
                                 help="named operator recorded in the authorization (default: operator)")
    research_parser.add_argument("--max-steps", type=int, default=1,
                                 help="execute at most N pending actions (default 1, max 20)")
    research_parser.add_argument("--analyze", action="store_true",
                                 help="run descriptive analysis after successful collection")
    research_parser.set_defaults(func=command_research)

    loop_parser = subparsers.add_parser(
        "loop",
        help="detect research gaps and run bounded, re-audited collection rounds inside an "
             "authorized envelope; candidates wait for human evidence review",
    )
    loop_parser.add_argument("action",
                             choices=("plan", "authorize", "run", "status", "report", "assess", "map", "advise", "strategy"))
    loop_parser.add_argument("study_dir")
    loop_parser.add_argument("--reset", action="store_true", help="replace an existing loop state")
    loop_parser.add_argument("--authorize", action="store_true",
                             help="authorize the recorded envelope before running")
    loop_parser.add_argument("--by", default="operator",
                             help="named operator recorded in the authorization (default: operator)")
    loop_parser.add_argument("--max-rounds", type=int, default=3,
                             help="planning cap on rounds (default 3, max 20)")
    loop_parser.add_argument("--max-actions", type=int, default=3,
                             help="planning cap on actions per round (default 3, max 20)")
    loop_parser.add_argument("--max-records", type=int, default=300,
                             help="planning cap on collected records (default 300, max 5000)")
    loop_parser.add_argument("--gap", default="",
                             help="assess: gap key, e.g. claim:D02:commercial")
    loop_parser.add_argument("--verdict", default="",
                             help="assess: resolved or unresolvable")
    loop_parser.add_argument("--reason", default="",
                             help="assess: why the gap is closed or cannot be closed")
    loop_parser.add_argument("--evidence", action="append", default=[],
                             help="assess: evidence id that closes the gap (repeatable)")
    loop_parser.add_argument("--hypothesis", default="",
                             help="assess: optional study hypothesis id this gap tests")
    loop_parser.add_argument("--file", default="",
                             help="map: JSON file with host-supplied evidence mappings")
    loop_parser.set_defaults(func=command_loop)

    decide_parser = subparsers.add_parser(
        "decide",
        help="one-question decide orchestrator: register, plan and track a decision task over "
             "the authorized research loop (dry run by default; never authorizes or assesses)",
    )
    decide_parser.add_argument(
        "action", choices=("start", "status", "result", "brief", "backlog", "review", "delta",
                           "cancel"),
        help="start = register/plan; status = C-01 projection; result = brief + evidence index "
             "+ validation backlog; brief = partial decision brief; backlog = engineering "
             "backlog projection; review/delta = expert entries; cancel = stop reading")
    decide_parser.add_argument("task_id", nargs="?", default="",
                               help="task id for status/review/brief/delta/cancel")
    decide_parser.add_argument("--workspace", default="",
                               help="decide workspace holding tasks/ and studies/ "
                                    "(default: $ASKOVO_DECIDE_HOME or ./askovo-decide)")
    decide_parser.add_argument("--input", "--scope", dest="input", default="",
                               help="start: askovo.decision-task/1 JSON file (PRD §2.2)")
    decide_parser.add_argument("--question", default="",
                               help="start: inline decision question (alternative to --input)")
    decide_parser.add_argument("--repo", default="",
                               help="start: owner/name repository the question is about")
    decide_parser.add_argument("--decision-type", default="",
                               help="start: prioritize_features or validate_hypothesis")
    decide_parser.add_argument("--mode", default="", choices=("", "discover", "validate", "optimize"),
                               help="start: PRD §2.4 research-mode alias "
                                    "(discover -> prioritize_features, validate -> validate_hypothesis)")
    decide_parser.add_argument("--max-records", type=int, default=decide.DEFAULT_MAX_RECORDS,
                               help="start: hard record cap for the run (default 200)")
    decide_parser.add_argument("--fixture", default="",
                               help="start: authorized offline export used instead of a live read")
    decide_parser.add_argument("--deadline", default="", help="start: decision deadline")
    decide_parser.add_argument("--approved-by", default="",
                               help="start: named owner declaring the authorization "
                                    "(a declaration only; the loop still needs its own authorize)")
    decide_parser.add_argument("--allowed-source", action="append", default=[],
                               help="start: approved source platform (repeatable; default github)")
    decide_parser.add_argument("--study", default="",
                               help="start: bind an existing study instead of scaffolding one")
    decide_parser.add_argument("--task", default="",
                               help="start: resume this task id instead of creating one")
    decide_parser.add_argument("--run", action="store_true",
                               help="start: advance past planning, gated by the loop's own "
                                    "human authorization")
    decide_parser.add_argument("--dry-run", action="store_true",
                               help="start: explicit dry run (the default); plans without reading")
    decide_parser.add_argument("--format", default="auto", choices=("auto", "json", "md"),
                               help="status: business summary in a terminal, JSON otherwise; "
                                    "brief: Markdown only with md (default auto)")
    decide_parser.add_argument("--by", default="", help="cancel/review: named operator")
    decide_parser.add_argument("--since", default="", help="delta: baseline, e.g. latest-accepted")
    decide_parser.set_defaults(func=command_decide)

    delta_parser = subparsers.add_parser(
        "delta",
        help="incremental research delta: append-only evidence snapshots, "
             "added/changed/deleted sources, affected nodes, counter-evidence impact "
             "and needs_re_review (never rewrites an approved decision)",
    )
    delta_parser.add_argument("action", choices=("sync", "show", "status", "approve"),
                              help="sync = compare + append a version; show = one delta; "
                                   "status = versions + freshness; approve = human "
                                   "DecisionSnapshot")
    delta_parser.add_argument("study_dir")
    delta_parser.add_argument("--file", default="",
                              help="sync: local authorized issue export (.jsonl/.json); no network")
    delta_parser.add_argument("--authorized-by", default="",
                              help="sync: named human confirming the export's access and data rights")
    delta_parser.add_argument("--since", default="", help="sync: created_at lower bound (YYYY-MM-DD)")
    delta_parser.add_argument("--label", default="", help="sync: keep only issues carrying this label")
    delta_parser.add_argument("--question", default="", help="sync: the decision question")
    delta_parser.add_argument("--version", default="", help="show: delta version (default latest)")
    delta_parser.add_argument("--format", default="json", choices=("json", "md"),
                              help="output format (default json)")
    delta_parser.add_argument("--by", default="", help="approve: named human recorder")
    delta_parser.add_argument("--approval-ref", default="",
                              help="approve: sign-off reference (a declaration, not a proof)")
    delta_parser.add_argument("--option", default="", help="approve: chosen option id, e.g. option-A")
    delta_parser.add_argument("--decision-id", default="", help="approve: decision id (default DS-<nnn>)")
    delta_parser.set_defaults(func=command_delta)

    proof_parser = subparsers.add_parser(
        "proof", help="export a read-only Prove Anything Proof Bundle from the canonical study")
    proof_sub = proof_parser.add_subparsers(dest="proof_action", required=True)
    proof_export_parser = proof_sub.add_parser("export", help="write a new proof-bundle directory")
    proof_export_parser.add_argument("study_dir")
    proof_export_parser.add_argument("--out", required=True, help="new output directory; never overwritten")
    proof_export_parser.add_argument("--by", required=True, help="named artifact reviewer")
    proof_export_parser.add_argument("--task", default="", help="optional decide task id")
    proof_export_parser.add_argument(
        "--classification", choices=("private", "synthetic", "public-redacted"), default="private")
    proof_export_parser.set_defaults(func=command_proof)

    brief_parser = subparsers.add_parser(
        "brief",
        help="decision brief: the nine-section PRD §2.3 projection of the canonical chain, "
             "with a stale gate that blocks formal delivery",
    )
    brief_parser.add_argument("study_dir")
    brief_parser.add_argument("--format", default="json", choices=("json", "md"),
                              help="output format (default json; both are written to 06-report/)")
    brief_parser.add_argument("--task", default="", help="optional decide task id to bind")
    brief_parser.add_argument("--question", default="", help="override the decision question")
    brief_parser.add_argument("--chain", default="",
                              help="chain id to project when the study has several chains")
    brief_parser.add_argument("--output", default="",
                              help="output directory (default: <study>/06-report)")
    brief_parser.set_defaults(func=command_brief)

    page_parser = subparsers.add_parser(
        "page",
        help="single-judgment evidence page: an L0 read-only projection of one chain node "
             "(supporting/counter evidence, reasoning edges, gaps, falsification, review signals)",
    )
    page_parser.add_argument("study_dir")
    page_parser.add_argument("--chain", default="",
                             help="chain id to project when the study has several chains")
    page_parser.add_argument("--node", default="",
                             help="node id (scene/user/pain/need/feature/product/business); "
                                  "default: scene")
    page_parser.add_argument("--html", default="",
                             help="write a self-contained HTML page here (refuses to overwrite)")
    page_parser.add_argument("--json", action="store_true",
                             help="print the full projection as JSON")
    page_parser.set_defaults(func=command_page)

    issues_parser = subparsers.add_parser(
        "issues",
        help="issue -> user task / demand structuring: snapshot an authorized export, "
             "extract machine candidates, and let a named human accept or reject them",
    )
    issues_parser.add_argument(
        "action",
        choices=("import", "extract", "list", "edit", "accept", "reject", "status",
                 "report", "recover"),
        help="import = snapshot + normalize a local export; extract = machine candidates; "
             "list/edit = review; accept/reject = human decision into the canonical chain; "
             "status/report = projections")
    issues_parser.add_argument("study_dir")
    issues_parser.add_argument("--file", default="",
                               help="import: local GitHub issue export (.jsonl or .json); no network")
    issues_parser.add_argument("--authorized-by", default="",
                               help="import: named human confirming the export's access and data rights")
    issues_parser.add_argument("--since", default="", help="import: created_at lower bound (YYYY-MM-DD)")
    issues_parser.add_argument("--label", default="", help="import: keep only issues carrying this label")
    issues_parser.add_argument("--retention-rule", default="",
                               help="import: retention rule recorded in the manifest")
    issues_parser.add_argument("--question", default="", help="import/extract: the decision question")
    issues_parser.add_argument("--candidate", default="", help="edit/accept/reject: candidate id, e.g. IC-01")
    issues_parser.add_argument("--by", default="", help="edit/accept/reject: named human reviewer")
    issues_parser.add_argument("--set", dest="set_values", action="append", default=[],
                               help="edit/accept: field=value override (repeatable)")
    issues_parser.add_argument("--evidence-level", default="",
                               help="accept: E0-E5; capped by the candidate's claim kind")
    issues_parser.add_argument("--status", default="",
                               help="accept/list: judgment status (accept, default hypothesis) "
                                    "or candidate status filter (list)")
    issues_parser.add_argument("--judgment-id", default="", help="accept: demand judgment id (default D<nn>)")
    issues_parser.add_argument("--context-key", default="", help="accept: shared context key for the judgment")
    issues_parser.add_argument("--reason", default="", help="reject: why the candidate is not adoptable")
    issues_parser.add_argument("--claim-kind", default="", help="list: filter by claim kind")
    issues_parser.add_argument("--limit", type=int, default=50, help="list: page size (default 50)")
    issues_parser.add_argument("--apply", action="store_true",
                               help="recover: replay the journal instead of only reporting it")
    issues_parser.set_defaults(func=command_issues)

    review_parser = subparsers.add_parser(
        "review",
        help="deterministic decision review: audit gate, evidence, decision readiness, "
             "falsifiability, bias and deliverable freshness",
    )
    review_parser.add_argument("study_dir")
    review_parser.add_argument("--json", action="store_true", help="machine-readable review")
    review_parser.set_defaults(func=command_review)

    watch_parser = subparsers.add_parser(
        "watch", help="persist recurring research reviews; use run for external ticks or serve for product ticks")
    watch_sub = watch_parser.add_subparsers(dest="watch_action", required=True)
    watch_create = watch_sub.add_parser("create", help="create a due local-review watch")
    watch_create.add_argument("study_dir")
    watch_create.add_argument("--question", required=True)
    watch_create.add_argument("--interval-hours", required=True, type=float)
    watch_create.add_argument("--by", required=True, help="named research owner")
    watch_create.add_argument("--delta-file", default="", help="authorized local issue export for each due run")
    watch_create.add_argument("--delta-authorized-by", default="", help="named export/data-rights authorizer")
    watch_create.add_argument("--now", default="", help=argparse.SUPPRESS)
    watch_create.set_defaults(func=command_watch)
    watch_status = watch_sub.add_parser("status", help="show watches and whether they are due")
    watch_status.add_argument("study_dir")
    watch_status.add_argument("--due", action="store_true", help="show only due active watches")
    watch_status.add_argument("--now", default="", help=argparse.SUPPRESS)
    watch_status.set_defaults(func=command_watch)
    watch_run = watch_sub.add_parser(
        "run", help="run due local decision reviews; never collects or promotes evidence")
    watch_run.add_argument("study_dir")
    watch_run.add_argument("--watch-id", default="")
    watch_run.add_argument("--now", default="", help=argparse.SUPPRESS)
    watch_run.set_defaults(func=command_watch)
    watch_execute = watch_sub.add_parser(
        "execute", help="run an already-authorized research action plan before due local reviews")
    watch_execute.add_argument("study_dir")
    watch_execute.add_argument("--watch-id", default="")
    watch_execute.add_argument("--max-steps", type=int, default=1)
    watch_execute.add_argument("--now", default="", help=argparse.SUPPRESS)
    watch_execute.set_defaults(func=command_watch)
    watch_serve = watch_sub.add_parser(
        "serve", help="run due watches from Askovo without a host agent")
    watch_serve.add_argument("study_dir")
    watch_serve.add_argument("--watch-id", default="")
    watch_serve.add_argument("--once", action="store_true")
    watch_serve.add_argument("--poll-seconds", type=float, default=300.0)
    watch_serve.add_argument("--max-cycles", type=int, default=0)
    watch_serve.add_argument("--now", default="", help=argparse.SUPPRESS)
    watch_serve.set_defaults(func=command_watch)
    watch_notifications = watch_sub.add_parser(
        "notifications", help="list watch events not confirmed delivered")
    watch_notifications.add_argument("study_dir")
    watch_notifications.set_defaults(func=command_watch)
    for action in ("pause", "resume"):
        watch_state = watch_sub.add_parser(action)
        watch_state.add_argument("study_dir")
        watch_state.add_argument("watch_id")
        watch_state.add_argument("--now", default="", help=argparse.SUPPRESS)
        watch_state.set_defaults(func=command_watch)
    watch_resolution = watch_sub.add_parser(
        "resolution", help="project one watch problem into ovo.problem-resolution/1; read-only")
    watch_resolution.add_argument("study_dir")
    watch_resolution.add_argument("watch_id")
    watch_resolution.set_defaults(func=command_watch)

    queue_parser = subparsers.add_parser(
        "queue", help="durable collection queue: init/add/run/status/retry"
    )
    queue_sub = queue_parser.add_subparsers(dest="queue_command", required=True)
    queue_init = queue_sub.add_parser("init", help="create the SQLite queue")
    queue_init.add_argument("study_dir")
    queue_init.set_defaults(func=sure_engine.cli_queue_init)
    queue_add = queue_sub.add_parser("add", help="enqueue a collection job")
    queue_add.add_argument("study_dir")
    queue_add.add_argument("--platform", required=True)
    queue_add.add_argument("--query", required=True)
    queue_add.add_argument("--limit", type=int, default=100)
    queue_add.add_argument("--fixture")
    queue_add.add_argument("--cdp-url")
    queue_add.add_argument("--url", help="CDP target page URL")
    queue_add.add_argument("--ack-terms", action="store_true")
    queue_add.add_argument("--max-attempts", type=int, default=3)
    queue_add.set_defaults(func=sure_engine.cli_queue_add)
    queue_run = queue_sub.add_parser("run", help="run workers until the queue drains")
    queue_run.add_argument("study_dir")
    queue_run.add_argument("--workers", type=int, default=2)
    queue_run.add_argument("--min-interval", type=float, default=None, help="override per-platform seconds")
    queue_run.add_argument("--lease-seconds", type=float, default=300)
    queue_run.add_argument("--account", default="", help="persistent account_id or handle for this run")
    queue_run.add_argument("--account-policy", help="account-quotas.json path; defaults to the persistent user policy")
    queue_run.set_defaults(func=command_queue_run)
    queue_status = queue_sub.add_parser("status", help="show queue counts and recent errors")
    queue_status.add_argument("study_dir")
    queue_status.set_defaults(func=sure_engine.cli_queue_status)
    queue_retry = queue_sub.add_parser("retry", help="move failed jobs back to pending")
    queue_retry.add_argument("study_dir")
    queue_retry.set_defaults(func=sure_engine.cli_queue_retry)

    intel_parser = subparsers.add_parser("intel", help="continuous product/market intelligence tracking (ASK-02)")
    intel_sub = intel_parser.add_subparsers(dest="intel_action", required=True)
    intel_init = intel_sub.add_parser("init", help="initialize continuous product-intel tracker and schedule")
    intel_init.add_argument("study_dir")
    intel_init.add_argument("--subject", required=True)
    intel_init.add_argument("--competitor", action="append", default=[])
    intel_init.add_argument("--pricing-signal", action="append", default=[])
    intel_init.add_argument("--demand-signal", action="append", default=[])
    intel_init.add_argument("--interval-seconds", type=int, default=86400)
    intel_init.add_argument("--authorization-id", default="")
    intel_init.add_argument("--authorization-expires-at", default="")
    intel_init.add_argument("--now", default="", help=argparse.SUPPRESS)
    intel_init.set_defaults(func=command_intel)
    intel_ingest = intel_sub.add_parser("ingest", help="ingest timestamped intelligence observations and diff baseline")
    intel_ingest.add_argument("study_dir")
    intel_ingest.add_argument("--observations-file", default="")
    intel_ingest.add_argument("--observations-json", default="")
    intel_ingest.add_argument("--observed-at", default="")
    intel_ingest.set_defaults(func=command_intel)
    intel_status_p = intel_sub.add_parser("status", help="show business-first continuous intel status")
    intel_status_p.add_argument("study_dir")
    intel_status_p.add_argument("--format", choices=("json", "md"), default="json")
    intel_status_p.add_argument("--now", default="", help=argparse.SUPPRESS)
    intel_status_p.set_defaults(func=command_intel)
    intel_due = intel_sub.add_parser("due", help="evaluate authorization and schedule due status (fail-closed)")
    intel_due.add_argument("study_dir")
    intel_due.add_argument("--authorization-revoked", action="store_true")
    intel_due.add_argument("--format", choices=("json", "md"), default="json")
    intel_due.add_argument("--now", default="", help=argparse.SUPPRESS)
    intel_due.set_defaults(func=command_intel)

    why_p = subparsers.add_parser("decide-why", help="explain why a recorded product decision was made and what changed since (ASK-171)")
    why_p.add_argument("study_dir")
    why_p.add_argument("--decision-id", default="", help="one decision id; omit to list every recorded decision")
    why_p.set_defaults(func=command_decide_why)

    verify_p = subparsers.add_parser("execution-verify", help="verify research execution capability metrics (ASK-01)")
    verify_p.add_argument("study_dir")
    verify_p.add_argument("--format", choices=("json", "md"), default="json")
    verify_p.set_defaults(func=command_execution_verify)

    next_p = subparsers.add_parser("next", help="check the next recommended study or decision step")
    next_p.add_argument("study_dir")
    next_p.add_argument("--format", choices=("json", "md"), default="json")
    next_p.set_defaults(func=command_next)

