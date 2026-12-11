# Source fragment 7 of askovo.py; executed by the facade.
from __future__ import annotations

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="askovo",
        description="One entry for software/hardware/consumer/automotive/mobile research: route, plan, collect, analyze, deliver.",
    )
    parser.add_argument("--version", action="version", version=f"Askovo {ASKOVO_VERSION}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    init_parser = subparsers.add_parser("init", help="create a study workspace from the bundled template")
    init_parser.add_argument("study_dir")
    init_parser.add_argument("--study-id", required=True)
    init_parser.add_argument("--title", required=True)
    init_parser.add_argument("--decision", required=True)
    init_parser.add_argument(
        "--platform",
        action="append",
        choices=("reddit", "x", "youtube", "amazon", "jd", "taobao", "kickstarter"),
        default=[],
        help="copy and enable a platform route template; repeat for multiple platforms",
    )
    init_parser.set_defaults(func=command_init)

    plan_parser = subparsers.add_parser(
        "plan",
        help="turn goal, region, sample size, and platform types into a study workspace, "
        "quotas, feasibility report, and collection tasks",
    )
    plan_parser.add_argument("study_dir")
    plan_parser.add_argument("--goal", required=True, help="research target: product, user, or scene")
    plan_parser.add_argument(
        "--region",
        required=True,
        choices=("cn", "overseas", "global"),
        help="sampling region; recorded as context, not verified residence",
    )
    plan_parser.add_argument(
        "--sample-size", required=True, type=int, help="target record volume, e.g. 100000"
    )
    plan_parser.add_argument(
        "--platform-types",
        required=True,
        help="comma-separated: forum,social,video,ecommerce,crowdfunding",
    )
    plan_parser.add_argument(
        "--mode",
        choices=("standard", "unnamed_experience", "unnamed-experience"),
        default="standard",
        help="unnamed-experience runs the grounding phase first: edge-language mining, "
        "substitute-behavior archaeology, psychophysical dimensions, and literature anchors "
        "produce the lexicon and scope before keyword routes are designed",
    )
    plan_parser.add_argument("--market", help="optional market label such as us or de")
    plan_parser.add_argument("--languages", help="comma-separated language codes, e.g. en,zh")
    plan_parser.add_argument(
        "--time-window", help="START:END ISO dates, e.g. 2025-01-01:2026-08-31"
    )
    plan_parser.add_argument("--decision", help="decision question this study must inform")
    plan_parser.add_argument("--study-id", help="defaults to a generated dated id")
    plan_parser.add_argument("--title", help="defaults to the goal text")
    plan_parser.add_argument(
        "--force",
        action="store_true",
        help="existing study: write a plan proposal under 01-sources/plan-proposal/ "
        "without overwriting study.json or source-plan.csv",
    )
    plan_parser.set_defaults(func=command_plan)

    signals_parser = subparsers.add_parser(
        "signals", help="compute deterministic corpus signals from evidence.jsonl"
    )
    signals_parser.add_argument("study_dir")
    signals_parser.set_defaults(func=command_signals)

    lexicon_parser = subparsers.add_parser(
        "lexicon",
        help="compute lexicon term yield and stock-corpus sufficiency for an "
        "unnamed-experience study",
    )
    lexicon_parser.add_argument("study_dir")
    lexicon_parser.add_argument(
        "--min-per-term",
        type=int,
        help="minimum graded records per lexicon term for sufficiency; exit 1 when insufficient",
    )
    lexicon_parser.set_defaults(func=command_lexicon)

    report_parser = subparsers.add_parser(
        "report", help="assemble a Chinese research-status report from study artifacts"
    )
    report_parser.add_argument("study_dir")
    report_parser.add_argument(
        "--output", help="report path; defaults to 06-report/research-status.md"
    )
    report_parser.set_defaults(func=command_report)

    demo_parser = subparsers.add_parser(
        "demo", help="run the bundled synthetic sample in a temporary directory"
    )
    demo_parser.add_argument(
        "--story",
        choices=("default", "fullstack"),
        default="default",
        help="default = mobile pet-check sample; fullstack = developer CLI log-triage sample",
    )
    demo_parser.set_defaults(func=command_demo)

    route_parser = subparsers.add_parser(
        "route", help="detect product domain, stage, intent and risk from a request"
    )
    route_parser.add_argument("need", help="natural-language research request")
    route_parser.add_argument("--domain", choices=tuple(sure_engine.domain_packs().keys()))
    route_parser.add_argument("--stage", choices=sure_engine.STAGES)
    route_parser.add_argument("--intent", choices=sure_engine.INTENTS)
    route_parser.add_argument("--json", action="store_true")
    route_parser.set_defaults(func=sure_engine.cli_route)

    mode_parser = subparsers.add_parser(
        "mode",
        help="detect discover/validate/optimize and show the research entry contract",
    )
    mode_parser.add_argument("need", help="natural-language research request")
    mode_parser.add_argument("--mode", choices=sure_engine.RESEARCH_MODES)
    mode_parser.add_argument("--stage", choices=sure_engine.STAGES)
    mode_parser.add_argument("--json", action="store_true")
    mode_parser.set_defaults(func=sure_engine.cli_mode)

    explore_parser = subparsers.add_parser(
        "explore",
        help="scaffold the five-layer opportunity space for a 0->1 study",
    )
    explore_parser.add_argument("study_dir")
    explore_parser.add_argument("--force", action="store_true")
    explore_parser.add_argument("--json", action="store_true")
    explore_parser.set_defaults(func=sure_engine.cli_explore)

    external_parser = subparsers.add_parser(
        "external-research",
        help="run a host-provided research command and store candidate sources",
    )
    external_parser.add_argument("study_dir")
    external_parser.add_argument("--command", required=True,
                                 help="外部研究命令；输出一个 JSON 对象到 stdout")
    external_parser.add_argument("--question", default="")
    external_parser.add_argument("--timeout", type=int, default=900)
    external_parser.add_argument("--authorize", action="store_true",
                                 help="required: the adapter runs with the current user's privileges")
    external_parser.add_argument("--trusted-local", action="store_true",
                                 help="A-06 escape hatch: run an unregistered --command "
                                      "(still needs --authorize; recorded in the run)")
    external_parser.add_argument("--output", default="",
                                 help="output file inside the study "
                                      "(default 04-findings/external-research/<run_id>.json)")
    external_parser.add_argument("--max-stdout-bytes", type=int, default=None,
                                 help="lower the stdout cap (cannot exceed the 256 KiB default)")
    external_parser.add_argument("--max-stderr-bytes", type=int, default=None,
                                 help="lower the stderr cap (cannot exceed the 64 KiB default)")
    external_parser.add_argument("--json", action="store_true")
    external_parser.set_defaults(func=sure_engine.cli_external_research)

    do_parser = subparsers.add_parser(
        "do", help="route and scaffold a study in one step (the single entry point)"
    )
    do_parser.add_argument("need", help="natural-language research request")
    do_parser.add_argument("--study", help="workspace path; defaults to ./askovo-<domain>-<stage>")
    do_parser.add_argument("--domain", choices=tuple(sure_engine.domain_packs().keys()))
    do_parser.add_argument("--stage", choices=sure_engine.STAGES)
    do_parser.add_argument("--intent", choices=sure_engine.INTENTS)
    do_parser.add_argument("--dry-run", action="store_true", help="route only; write nothing")
    do_parser.add_argument("--ack-risk", action="store_true", help="acknowledge safety/ethics review")
    do_parser.add_argument("--force", action="store_true")
    do_parser.add_argument("--json", action="store_true")
    do_parser.set_defaults(func=sure_engine.cli_do)

    domains_parser = subparsers.add_parser("domains", help="list product research packs")
    domains_parser.add_argument("--json", action="store_true")
    domains_parser.set_defaults(func=sure_engine.cli_domains)

    methods_parser = subparsers.add_parser("methods", help="list methods for a domain and stage")
    methods_parser.add_argument("--domain", required=True, choices=tuple(sure_engine.domain_packs().keys()))
    methods_parser.add_argument("--stage", choices=sure_engine.STAGES)
    methods_parser.add_argument("--json", action="store_true")
    methods_parser.set_defaults(func=sure_engine.cli_methods)

    method_check_parser = subparsers.add_parser(
        "method-check",
        help="accept or reject a host-proposed method selection (structure, reason, inputs, claims)",
    )
    method_check_parser.add_argument("question", nargs="?", default="",
                                     help="research question the methods are meant to answer")
    method_check_parser.add_argument("--method", action="append", default=[], metavar="ID",
                                     help="proposed method id from `askovo catalog`（可重复）")
    method_check_parser.add_argument("--reason", default="",
                                     help="why these methods instead of the question-shape default")
    method_check_parser.add_argument("--have", action="append", default=[], metavar="ITEM",
                                     help="inputs/clearances the caller claims to have（声明；可重复）")
    method_check_parser.add_argument("--material-ref", action="append", default=[], nargs=3,
                                     metavar=("METHOD_ID", "STUDY_DIR", "RECORD_ID"),
                                     help="verify an existing method-bound imported/collected record read-only（可重复）")
    method_check_parser.add_argument("--execution-receipt", action="append", default=[], nargs=2,
                                     metavar=("METHOD_ID", "PATH"),
                                     help="verify a collection manifest or local run directory read-only（可重复）")
    method_check_parser.add_argument("--claim", action="append", default=[],
                                     choices=sure_engine.CLAIM_TYPES,
                                     help="claim the selection is meant to support（可重复）")
    method_check_parser.add_argument("--alternate", action="append", default=[], metavar="ID",
                                     help="other method ids considered（可重复）")
    method_check_parser.add_argument("--domain", choices=tuple(sure_engine.domain_packs().keys()))
    method_check_parser.add_argument("--stage", choices=sure_engine.STAGES)
    method_check_parser.add_argument("--decision-impact", choices=("routine", "high"), default="routine",
                                     help="high 影响决策需独立复核；不改变结构/执行状态")
    method_check_parser.add_argument("--independent-review", default="", metavar="FILE",
                                     help="reviewer receipt bound to independent_review_basis")
    method_check_parser.add_argument("--sufficiency-units", type=int, default=None,
                                     help="已声明的材料充分性门槛（材料单元数）；不声明则保持 UNCHECKED")
    method_check_parser.add_argument("--sufficiency-basis", default="",
                                     help="门槛依据，例如样本设计或饱和判断")
    method_check_parser.add_argument("--json", action="store_true")
    method_check_parser.set_defaults(func=method_acceptance.cli_method_check)

    catalog_parser = subparsers.add_parser("catalog", help="show the method catalog")
    catalog_parser.add_argument("--domain", choices=tuple(sure_engine.domain_packs().keys()))
    catalog_parser.add_argument("--stage", choices=sure_engine.STAGES)
    catalog_parser.add_argument("--json", action="store_true")
    catalog_parser.set_defaults(func=sure_engine.cli_catalog)

    platforms_parser = subparsers.add_parser(
        "platforms", help="rank platforms by data availability, access mode and evidence fit"
    )
    platforms_parser.add_argument("need", help="research question or data request")
    platforms_parser.add_argument("--domain", choices=tuple(sure_engine.domain_packs().keys()))
    platforms_parser.add_argument("--claim-type", action="append", choices=sure_engine.CLAIM_TYPES)
    platforms_parser.add_argument("--bulk", action="store_true", help="prefer platforms with bulk access")
    platforms_parser.add_argument(
        "--field-notes", action="store_true",
        help="show the field-verified restriction/solution notes for the ranked platforms",
    )
    platforms_parser.add_argument(
        "--platform", help="filter to one platform id (catalog platform or a field-note source type)",
    )
    platforms_parser.add_argument(
        "--strategies", action="store_true",
        help="show the cross-platform collection strategies (rotation, lanes, quota, cooldowns)",
    )
    platforms_parser.add_argument(
        "--policies", action="store_true",
        help="show the enforced CDP runtime budgets (cell goto, timeout cooldown, session time-box)",
    )
    platforms_parser.add_argument(
        "--collection-policies", action="store_true",
        help="show collection-side policy cards (access modes, budget, stop signals, dated sources)",
    )
    platforms_parser.add_argument("--json", action="store_true")
    platforms_parser.set_defaults(func=sure_engine.cli_platforms)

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
    collect_parser.set_defaults(func=command_collect)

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

    analyze_parser = subparsers.add_parser(
        "analyze", help="normalize, dedup and describe collected material"
    )
    analyze_parser.add_argument("study_dir")
    analyze_parser.add_argument("--question", help="optional question to match quotes against")
    analyze_parser.add_argument(
        "--semantic", action="store_true",
        help="add constrained LLM candidate themes/mechanisms/counterexamples "
             "(default off; no config falls back to deterministic analysis)")
    analyze_parser.add_argument(
        "--semantic-provider", choices=("auto", "openai", "offline", "host"), default="auto",
        help="auto uses ASKOVO_LLM_* when configured; offline is a deterministic stub; "
             "host writes a task for the host agent instead of calling a model")
    analyze_parser.add_argument(
        "--allow-external", action="store_true",
        help="authorize sending source text to a non-loopback model endpoint")
    analyze_parser.add_argument(
        "--semantic-max-records", type=int, default=120,
        help="cap on records sent to the semantic layer (default 120)")
    analyze_parser.add_argument(
        "--semantic-batch-size", type=int, default=20,
        help="records per model batch (default 20)")
    analyze_parser.add_argument(
        "--retrieval", choices=("auto", "keyword", "embedding"), default="auto",
        help="candidate-record retrieval before batching; embedding falls back to keyword")
    analyze_parser.set_defaults(func=sure_engine.cli_analyze)

    answer_parser = subparsers.add_parser(
        "answer",
        help="answer the decision question from reviewed evidence: conclusion + "
             "decision + back-links, or unanswerable + gap list (never invented)",
    )
    answer_parser.add_argument("study_dir")
    answer_parser.add_argument("--question", default="",
                               help="override the decision question (default: study.decision.question)")
    answer_parser.set_defaults(func=sure_engine.cli_answer)

    instruments_parser = subparsers.add_parser(
        "instruments", help="generate interview/observation/test instruments for a study"
    )
    instruments_parser.add_argument("study_dir")
    instruments_parser.set_defaults(func=sure_engine.cli_instruments)

    import_parser = subparsers.add_parser(
        "import", help="import interviews, CSV, JSONL or text as evidence"
    )
    import_parser.add_argument("study_dir")
    import_parser.add_argument("file")
    import_parser.add_argument("--source-family", default="imported")
    import_parser.add_argument("--evidence-form", default="self_report")
    import_parser.add_argument("--claim-type", default="need", choices=sure_engine.CLAIM_TYPES)
    import_parser.add_argument("--method-id", default="imported")
    import_parser.add_argument("--evidence-level", default="E1",
                               help="reviewed level for the imported material (capped by --evidence-form)")
    import_parser.add_argument("--corpus-role", default="open_scene")
    import_parser.add_argument("--context-key", default="")
    import_parser.add_argument("--observation-unit", default="",
                               help="观察单元；默认取 --source-family。不同单元不合并成样本总数")
    demand_group = import_parser.add_mutually_exclusive_group()
    demand_group.add_argument("--demand-facing", dest="demand_facing", action="store_true",
                              default=None, help="该单元可作为需求证据（默认按来源族判断）")
    demand_group.add_argument("--no-demand-facing", dest="demand_facing", action="store_false",
                              help="该单元不是需求证据（如 leads、评测会话）")
    import_parser.set_defaults(func=sure_engine.cli_import)

    codebook_parser = subparsers.add_parser("codebook", help="scaffold a claim-type codebook")
    codebook_parser.add_argument("study_dir")
    codebook_parser.set_defaults(func=sure_engine.cli_codebook)

    chain_parser = subparsers.add_parser(
        "chain", help="scaffold and render the scene-user-pain-need-feature-product-business reasoning chain"
    )
    chain_parser.add_argument("study_dir")
    chain_parser.set_defaults(func=sure_engine.cli_chain)
    chain_sub = chain_parser.add_subparsers(dest="chain_action")
    chain_set = chain_sub.add_parser("set", help="set a chain-level field and append a change_log entry")
    chain_set.add_argument("--chain", default="", help="chain id or 1-based index; defaults to the first chain")
    chain_set.add_argument("--field", required=True, help="title/context_key/demand_judgment_id/next_test/counter_evidence_ids/gaps/alternative_explanations/human_review")
    chain_set.add_argument("--value-json", required=True, help="JSON value for --field")
    chain_set.add_argument("--note", default="", help="why this edit is made; recorded in change_log.decision")
    chain_set.set_defaults(func=sure_engine.cli_chain)

    demand_parser = subparsers.add_parser("demand-judgment", help="create a traceable demand judgment without hand-editing JSON")
    demand_parser.add_argument("study_dir")
    demand_sub = demand_parser.add_subparsers(dest="judgment_action", required=True)
    demand_create = demand_sub.add_parser("create", help="create one demand judgment with evidence references")
    demand_create.add_argument("--id", required=True)
    demand_create.add_argument("--title", required=True)
    demand_create.add_argument("--user-role", required=True)
    demand_create.add_argument("--scene", required=True)
    demand_create.add_argument("--task", required=True)
    demand_create.add_argument("--current-substitute", required=True)
    demand_create.add_argument("--friction", required=True)
    demand_create.add_argument("--consequence", required=True)
    demand_create.add_argument("--solution", required=True)
    demand_create.add_argument("--acceptance-conditions", required=True)
    demand_create.add_argument("--problem-evidence", action="append", default=[])
    demand_create.add_argument("--solution-evidence", action="append", default=[])
    demand_create.add_argument("--commercial-evidence", action="append", default=[])
    demand_create.add_argument("--counter-evidence", action="append", default=[])
    demand_create.add_argument("--context-key", default="")
    demand_create.add_argument("--next-test", required=True)
    demand_create.set_defaults(func=sure_engine.cli_demand_judgment)

    evidence_parser = subparsers.add_parser("evidence", help="correct imported evidence metadata through an audited path")
    evidence_parser.add_argument("study_dir")
    evidence_sub = evidence_parser.add_subparsers(dest="evidence_action", required=True)
    evidence_set = evidence_sub.add_parser("set", help="correct evidence_form and level, with E3 concept-test evidence")
    evidence_set.add_argument("record_id")
    evidence_set.add_argument("--field", required=True, help="currently only evidence_form")
    evidence_set.add_argument("--value-json", required=True)
    evidence_set.add_argument("--evidence-level", required=True)
    evidence_set.add_argument("--concept-test", default="", help="JSON record required for E3")
    evidence_set.add_argument("--note", default="")
    evidence_set.set_defaults(func=sure_engine.cli_evidence)
    evidence_retract = evidence_sub.add_parser("retract", help="撤销误导入证据；保留原文，不再参与分析或审计")
    evidence_retract.add_argument("record_id")
    evidence_retract.add_argument("--by", required=True)
    evidence_retract.add_argument("--reason", required=True)
    evidence_retract.set_defaults(func=sure_engine.cli_evidence)
    evidence_restore = evidence_sub.add_parser("restore", help="恢复先前撤销的证据及其原文")
    evidence_restore.add_argument("record_id")
    evidence_restore.add_argument("--by", required=True)
    evidence_restore.set_defaults(func=sure_engine.cli_evidence)

    study_parser = subparsers.add_parser("study", help="update explicit study contract fields without hand-editing study.json")
    study_parser.add_argument("study_dir")
    study_sub = study_parser.add_subparsers(dest="study_action", required=True)
    study_set = study_sub.add_parser("set", help="set a supported dotted study contract field")
    study_set.add_argument("--field", required=True, help="for example decision.owner or scope.allowed_sources")
    study_set.add_argument("--value-json", required=True)
    study_set.add_argument("--note", default="")
    study_set.set_defaults(func=sure_engine.cli_study)

    chain_node_parser = subparsers.add_parser(
        "chain-node",
        help="edit one canonical chain node (writes machine truth + change_log; never audits)",
    )
    chain_node_parser.add_argument("study_dir")
    chain_node_sub = chain_node_parser.add_subparsers(dest="chain_node_action", required=True)
    chain_node_show = chain_node_sub.add_parser(
        "show", help="show one node (or the whole chain) and its bound evidence; read-only"
    )
    chain_node_show.add_argument("--chain", default="", help="chain id or 1-based index; defaults to the first chain")
    chain_node_show.add_argument("--node", default="", help=f"one of: {', '.join(sure_engine.REASONING_NODES)}")
    chain_node_show.set_defaults(func=sure_engine.cli_chain_node)

    chain_node_set = chain_node_sub.add_parser(
        "set", help="set statement/rationale/status on one node and append a change_log entry"
    )
    chain_node_set.add_argument("--chain", default="", help="chain id or 1-based index; defaults to the first chain")
    chain_node_set.add_argument("--node", required=True, help=f"one of: {', '.join(sure_engine.REASONING_NODES)}")
    chain_node_set.add_argument("--statement", default=None)
    chain_node_set.add_argument("--rationale", default=None)
    chain_node_set.add_argument("--status", default=None, help=f"one of: {', '.join(sure_engine.CHAIN_NODE_STATUSES)}")
    chain_node_set.add_argument("--field", default=None, help="typed task field; see supported fields in docs/cli.md")
    chain_node_set.add_argument("--value-json", default=None, help="JSON value for --field; arrays for list-valued fields")
    chain_node_set.add_argument("--note", default="", help="why this edit is made; recorded in change_log.decision")
    chain_node_set.set_defaults(func=sure_engine.cli_chain_node)

    for action_name, action_help in (
        ("bind-evidence", "bind existing evidence ids to one node"),
        ("unbind-evidence", "remove evidence ids from one node"),
    ):
        action_parser = chain_node_sub.add_parser(action_name, help=action_help)
        action_parser.add_argument("--chain", default="", help="chain id or 1-based index; defaults to the first chain")
        action_parser.add_argument("--node", required=True, help=f"one of: {', '.join(sure_engine.REASONING_NODES)}")
        action_parser.add_argument(
            "--evidence", action="append", required=True,
            help="evidence id from 02-data/evidence.jsonl; repeat for multiple ids",
        )
        action_parser.add_argument("--note", default="", help="why this edit is made; recorded in change_log.decision")
        action_parser.set_defaults(func=sure_engine.cli_chain_node)

    context_parser = subparsers.add_parser(
        "context",
        help="export a Growovo-verifiable research context (payload file + sha256 envelope)",
    )
    context_sub = context_parser.add_subparsers(dest="context_action", required=True)
    context_export = context_sub.add_parser(
        "export",
        help="write one immutable context version; hypothesis stays hypothesis downstream",
    )
    context_export.add_argument("study_dir")
    context_export.add_argument("--out", required=True, help="output directory for the payload + envelope files")
    context_export.add_argument(
        "--context-id", default="",
        help="defaults to askovo-<study id>; Growovo keys imported contexts on (context_id, version)",
    )
    context_export.add_argument(
        "--version", default="",
        help="defaults to reasoning-<hash12 of product-reasoning.json>; an existing version is never overwritten",
    )
    context_export.add_argument(
        "--approved-by", required=True,
        help="who approved handing this research context to a downstream product",
    )
    context_export.add_argument(
        "--value-event", action="append", required=True,
        help="what counts as a value event downstream; repeatable; the engine never invents it",
    )
    context_export.add_argument(
        "--non-goal", action="append", default=[],
        help="extra non-goal on top of product/business node non_goals; repeatable",
    )
    context_export.add_argument(
        "--chain", default="", help="chain id or 1-based index; default exports every chain",
    )
    context_export.add_argument("--market", default="", help="optional scope.market")
    context_export.add_argument("--time-window", default="", help="optional scope.time_window")
    context_export.set_defaults(func=sure_engine.cli_context_export)

    observation_parser = subparsers.add_parser(
        "observation",
        help="record product behaviour observations with explicit scope and untested conditions",
    )
    observation_sub = observation_parser.add_subparsers(
        dest="observation_action", required=True)
    observation_record = observation_sub.add_parser(
        "record", help="validate one observation file and store it append-only")
    observation_record.add_argument("file")
    observation_record.add_argument("--store", required=True, help="observation store directory")
    observation_record.add_argument("--replace", action="store_true",
                                    help="overwrite an un-reviewed file with the same id")
    observation_record.add_argument("--json", action="store_true")
    observation_record.set_defaults(func=observation.cmd_record)
    observation_list = observation_sub.add_parser(
        "list", help="list stored observations with their scope")
    observation_list.add_argument("--store", required=True)
    observation_list.add_argument("--json", action="store_true")
    observation_list.set_defaults(func=observation.cmd_list)
    observation_validate = observation_sub.add_parser(
        "validate", help="check one observation file without storing it")
    observation_validate.add_argument("file")
    observation_validate.add_argument("--json", action="store_true")
    observation_validate.set_defaults(func=observation.cmd_validate)
    observation_export = observation_sub.add_parser(
        "export", help="append claim lines to STUDY/01-sources/observations.jsonl (E2 only)")
    observation_export.add_argument("--store", required=True)
    observation_export.add_argument("--study", required=True)
    observation_export.add_argument("--json", action="store_true")
    observation_export.set_defaults(func=observation.cmd_export)

    semantic_parser = subparsers.add_parser(
        "semantic",
        help="review constrained semantic candidates; accepted ones export as E2 observations")
    semantic_sub = semantic_parser.add_subparsers(dest="semantic_action", required=True)
    semantic_list = semantic_sub.add_parser(
        "list", help="list candidates with critic findings and review state")
    semantic_list.add_argument("study_dir")
    semantic_list.add_argument("--json", action="store_true")
    semantic_list.set_defaults(func=semantic_candidates.cmd_list)
    semantic_review = semantic_sub.add_parser(
        "review", help="named accept/reject; a candidate with no critic pass is refused")
    semantic_review.add_argument("study_dir")
    semantic_review.add_argument("--candidate", required=True)
    semantic_review.add_argument("--decision", required=True, choices=("accept", "reject"))
    semantic_review.add_argument("--reviewer", required=True)
    semantic_review.add_argument("--note", default="")
    semantic_review.add_argument("--json", action="store_true")
    semantic_review.set_defaults(func=semantic_candidates.cmd_review)
    semantic_support = semantic_sub.add_parser(
        "support", help="record whether the cited quotes entail, partly support or contradict a candidate")
    semantic_support.add_argument("study_dir")
    semantic_support.add_argument("--candidate", required=True)
    semantic_support.add_argument("--entailment", required=True,
                                  choices=semantic_candidates.ENTAILMENTS)
    semantic_support.add_argument("--context", required=True, choices=("intact", "broken"))
    semantic_support.add_argument("--generalization-risk", required=True,
                                  choices=semantic_candidates.GENERALIZATION_RISKS)
    semantic_support.add_argument("--checker", default="human",
                                  choices=semantic_candidates.SUPPORT_CHECKERS)
    semantic_support.add_argument("--reviewer", required=True)
    semantic_support.add_argument("--note", default="")
    semantic_support.add_argument("--override", action="store_true",
                                  help="allow an unsupported claim with a named reason")
    semantic_support.add_argument("--json", action="store_true")
    semantic_support.set_defaults(func=semantic_candidates.cmd_support)
    semantic_import = semantic_sub.add_parser(
        "import", help="validate and import a host-agent semantic response")
    semantic_import.add_argument("study_dir")
    semantic_import.add_argument("--file", required=True)
    semantic_import.add_argument("--by", required=True)
    semantic_import.add_argument("--json", action="store_true")
    semantic_import.set_defaults(func=semantic_candidates.cmd_import)
    semantic_export = semantic_sub.add_parser(
        "export", help="export accepted candidates as E2 collected-statement observations")
    semantic_export.add_argument("study_dir")
    semantic_export.add_argument("--store", default="",
                                 help="observation store (default: STUDY/01-sources/semantic-observations)")
    semantic_export.add_argument("--by", required=True, help="reviewer name; must match the accept record")
    semantic_export.add_argument("--product", default="")
    semantic_export.add_argument("--region", default="")
    semantic_export.add_argument("--export-now", action="store_true",
                                 help="also run observation export into 01-sources/observations.jsonl")
    semantic_export.add_argument("--against-snapshot", default="",
                                 help="allow a clearly labelled historical export bound to this corpus hash")
    semantic_export.add_argument("--json", action="store_true")
    semantic_export.set_defaults(func=semantic_candidates.cmd_export)
    semantic_validate = semantic_sub.add_parser(
        "validate", help="validate a candidate document against a study's records")
    semantic_validate.add_argument("study_dir")
    semantic_validate.add_argument("file")
    semantic_validate.add_argument("--json", action="store_true")
    semantic_validate.set_defaults(func=semantic_candidates.cmd_validate)

    metric_parser = subparsers.add_parser(
        "metric", help="map the chain's need.measure to the OVO Lab metric contract (Growovo gauge + Verovo criteria)"
    )
    metric_sub = metric_parser.add_subparsers(dest="metric_action", required=True)
    metric_map = metric_sub.add_parser("map", help="write metric-map.json from the canonical chain")
    metric_map.add_argument("study_dir")
    metric_map.add_argument("--chain", default="", help="chain id; defaults to the first chain")
    metric_map.add_argument("--out", default="", help="output path; defaults to STUDY/04-findings/metric-map.json")
    metric_map.set_defaults(func=command_metric)

    economics_parser = subparsers.add_parser(
        "economics",
        help="project the business node's unit economics (arithmetic projection; null means unknown, never zero)",
    )
    economics_parser.add_argument("study_dir")
    economics_parser.set_defaults(func=sure_engine.cli_economics)

    psm_parser = subparsers.add_parser(
        "psm",
        help="van Westendorp price-sensitivity projection from a four-question CSV (stated intent, not paid behavior)",
    )
    psm_parser.add_argument("study_dir")
    psm_parser.add_argument("--input", required=True, help="CSV with too_cheap/cheap/expensive/too_expensive columns")
    psm_parser.add_argument("--currency", default="未注明币种", help="currency label for the report only")
    psm_parser.set_defaults(func=sure_engine.cli_psm)

    decision_parser = subparsers.add_parser(
        "decision",
        help="record, adopt, list and replay decisions; adoption is a separate owner receipt",
    )
    decision_parser.add_argument("action", choices=("record", "adopt", "list", "replay", "memory"))
    decision_parser.add_argument("study_dir")
    decision_parser.add_argument("--include-study", action="append", default=[],
                                 help="memory: additional explicitly selected research workspace")
    decision_parser.add_argument("--chain", "--chain-id", dest="chain", default="", help="existing chain id, required for record")
    decision_parser.add_argument("--record-id", default="", help="replay/adopt one DecisionRecord id")
    decision_parser.add_argument("--version", type=int, help="replay a specific version")
    decision_parser.add_argument("--by", "--decision-maker", dest="by", default="", help="record: decision-maker; adopt: accountable owner")
    decision_parser.add_argument("--scope", default="", help="adopt: exact scope the owner adopted")
    decision_parser.add_argument("--adoption-evidence", action="append", default=[],
                                 help="adopt: observable receipt/source; repeatable, never inferred from a brief")
    decision_parser.add_argument("--decision", default="", help="record: chosen action; defaults to the chain gate")
    decision_parser.add_argument("--hypothesis", default="", help="record: declared study hypothesis id")
    decision_parser.add_argument("--observation", action="append", default=[],
                                 help="record: observed note; repeatable, never an automatic evidence upgrade")
    decision_parser.add_argument("--evidence", action="append", default=[],
                                 help="record: registered evidence id supporting the observation; repeatable")
    decision_parser.add_argument(
        "--contradiction", "--contradictory-evidence", dest="contradiction",
        action="append", default=[],
        help=("record: registered evidence id with an existing contradicts/counter mapping; repeatable. "
              "Triggers safe hold + confidence downgrade after an initial record"),
    )
    decision_parser.add_argument(
        "--recommendation", default="",
        help="record: optional replacement recommendation; without it contradiction uses deterministic safe hold",
    )
    decision_parser.add_argument("--revision", default="", help="record: what changed since the parent version")
    decision_parser.add_argument("--next-action", default="", help="record: defaults to chain.next_test")
    decision_parser.add_argument("--json", action="store_true", help="replay JSON instead of readable Markdown")
    decision_parser.set_defaults(func=command_decision)

    followup_parser = subparsers.add_parser(
        "followup",
        help="append decision follow-ups (choice/delivery/outcome) and read the receipt projection",
    )
    followup_parser.add_argument("action", choices=("add", "import", "receipt", "list"))
    followup_parser.add_argument("study_dir")
    followup_parser.add_argument("--decision", default="", help="existing DecisionRecord id, e.g. DR-PR01-001")
    followup_parser.add_argument("--choice", choices=decision_followup.CHOICE_STATES, default="",
                                 help="add: accepted/rejected/deferred")
    followup_parser.add_argument("--owner", default="", help="add: person accountable for following up")
    followup_parser.add_argument("--source", default="", help="add: receipt or note this follow-up comes from")
    followup_parser.add_argument("--delivery-state", choices=decision_followup.DELIVERY_STATES, default="unknown",
                                 help="add: delivery is a separate axis; shipped needs a reference")
    followup_parser.add_argument("--delivery-ref", action="append", default=[],
                                 help="add: local receipt/path; repeatable. External URLs stay unverified")
    followup_parser.add_argument("--outcome-state", choices=decision_followup.OUTCOME_STATES, default="unknown",
                                 help="add: observed requires at least one complete event")
    followup_parser.add_argument("--event", action="append", default=[],
                                 help="add: observed outcome event as JSON; repeatable")
    followup_parser.add_argument("--window-start", default="", help="add: observation window start (ISO time)")
    followup_parser.add_argument("--window-end", default="", help="add: observation window end (ISO time)")
    followup_parser.add_argument("--attribution", default="",
                                 help="add: attribution basis; never turns observation into causality")
    followup_parser.add_argument("--causality", choices=decision_followup.CAUSALITY_STATES, default="not_claimed")
    followup_parser.add_argument("--reviewer", default="")
    followup_parser.add_argument("--reviewed-at", default="")
    followup_parser.add_argument("--note", default="", help="add: reason; required for rejected/deferred")
    followup_parser.add_argument("--notification-authorized", action="store_true",
                                 help="add: record a local authorization only; this CLI has no outbound channel")
    followup_parser.add_argument("--notification-ref", default="",
                                 help="add: authorization reference; required when authorized")
    followup_parser.add_argument("--events", default="",
                                 help='import: JSON file with a list or {"events": [...]}')
    followup_parser.add_argument("--markdown", action="store_true", help="receipt: readable Markdown (default)")
    followup_parser.add_argument("--json", action="store_true", help="receipt: receipt JSON")
    followup_parser.add_argument("--html", action="store_true", help="receipt: self-contained HTML")
    followup_parser.add_argument("--write", action="store_true",
                                 help="receipt: write receipt.json/md/html under 06-report")
    followup_parser.add_argument("--out-dir", default="", help="receipt: override the receipt output directory")
    followup_parser.add_argument("--at", default="", help="deterministic timestamp for tests/replays")
    followup_parser.set_defaults(func=command_followup)

    deliver_parser = subparsers.add_parser(
        "deliver", help="assemble the business plan, decision package, MRD, PRD, BRD, memo and tracker deliverables"
    )
    deliver_parser.add_argument("study_dir")
    deliver_parser.add_argument("--kind", choices=("memo", "report", "mrd", "prd", "brd", "ops", "decision", "tracker", "signoff", "plan", "needs", "analysis", "role", "lifecycle", "web"), default="memo")
    deliver_parser.add_argument("--role", help="kind=role: role id/name whose deliverable is projected from the canonical chain")
    deliver_parser.add_argument("--deliverable", help="kind=role: deliverable id/name; defaults to the role's first")
    deliver_parser.add_argument("--industry", help="kind=role: override the study industry context")
    deliver_parser.add_argument("--chain", help="kind=role: canonical chain id when no bound workplan exists or to select its target")
    deliver_parser.add_argument("--baseline", help="kind=needs: previous study directory or product-reasoning.json for semantic comparison")
    deliver_parser.add_argument("--strict", action="store_true",
                                help="audit_failed 时不返回 0（草稿仍写出，便于自动化拦截）")
    deliver_parser.set_defaults(func=command_deliver)

    boundary_parser = subparsers.add_parser(
        "boundary",
        help="F2 boundary audit: Added/Missing/Inflated between a requirements doc and an AI-produced doc (lexical candidates, human review)",
    )
    boundary_parser.add_argument("study_dir")
    boundary_parser.add_argument("--requirements", required=True, help="path to the original requirements/intent doc")
    boundary_parser.add_argument("--output", required=True, help="path to the AI-produced doc (PRD/spec)")
    boundary_parser.add_argument("--match-threshold", type=float, default=0.30)
    boundary_parser.add_argument("--inflate-ratio", type=float, default=3.0)
    boundary_parser.set_defaults(func=sure_engine.cli_boundary)

    cost_parser = subparsers.add_parser(
        "cost",
        help="F4 verification cost log: manual minutes per task with optional no-tool baseline",
    )
    cost_parser.add_argument("study_dir")
    cost_parser.add_argument("action", choices=("log", "report"))
    cost_parser.add_argument("--task", help="log: task name")
    cost_parser.add_argument("--minutes", type=int, help="log: positive integer minutes")
    cost_parser.add_argument("--baseline-minutes", type=int, help="log: no-tool baseline for the same task")
    cost_parser.add_argument("--note", default="")
    cost_parser.set_defaults(func=sure_engine.cli_cost)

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

    roles_parser = subparsers.add_parser(
        "roles",
        help="80 role families: responsibilities, KPI definitions, SOPs, handoffs, 11 industry contexts and deliverable templates",
    )
    roles_sub = roles_parser.add_subparsers(dest="action", required=True)
    roles_list = roles_sub.add_parser("list", help="list/search roles and show lifecycle/industry metadata")
    roles_list.add_argument("--lifecycle", choices=[f"L{number:02d}" for number in range(1, 11)])
    roles_list.add_argument("--industry")
    roles_list.add_argument("--query", help="search role names, aliases, responsibilities and deliverables")
    roles_list.add_argument("--json", action="store_true")
    roles_list.set_defaults(func=role_catalog.command_roles)
    roles_show = roles_sub.add_parser("show", help="show one role card with full SOP/KPI/deliverable definitions")
    roles_show.add_argument("role", help="R09, 09, a role name or a common alias")
    roles_show.add_argument("--industry", help="apply one of the 11 industry context overlays")
    roles_show.add_argument("--json", action="store_true")
    roles_show.set_defaults(func=role_catalog.command_roles)
    roles_recommend = roles_sub.add_parser("recommend", help="assemble a role team from goal, industry and study stage")
    roles_recommend.add_argument("goal", help="product/business goal or task")
    roles_recommend.add_argument("--industry", help="11-industry context; inferred from the goal when omitted")
    roles_recommend.add_argument("--stage", choices=sure_engine.STAGES)
    roles_recommend.add_argument("--base-domain", choices=tuple(sure_engine.domain_packs().keys()), help="constrain industry inference to the routed SURE base domain")
    roles_recommend.add_argument("--lifecycle", choices=[f"L{number:02d}" for number in range(1, 11)])
    roles_recommend.add_argument("--task", choices=role_catalog.TASK_TYPES, help="task type; inferred from the goal/stage when omitted")
    roles_recommend.add_argument("--scale", choices=tuple(role_catalog.SCALE_CAPS), help="team size mode: lean/standard/cross_functional")
    roles_recommend.add_argument("--json", action="store_true")
    roles_recommend.set_defaults(func=role_catalog.command_roles)
    roles_scaffold = roles_sub.add_parser("scaffold", help="write a task-sized SOP/KPI/RACI/template workbench")
    roles_scaffold.add_argument("study_dir")
    roles_scaffold.add_argument("--role", action="append", default=[], help="role id/name; repeat to override automatic recommendation")
    roles_scaffold.add_argument("--industry", help="override the study industry context")
    roles_scaffold.add_argument("--chain", help="canonical chain id; required when the study has multiple chains")
    roles_scaffold.add_argument("--task", choices=role_catalog.TASK_TYPES, help="task type; inferred from the decision question when omitted")
    roles_scaffold.add_argument("--scale", choices=tuple(role_catalog.SCALE_CAPS), help="team size mode for automatic selection")
    roles_scaffold.add_argument("--all-templates", action="store_true", help="generate every selected role's templates instead of only this task's outputs")
    roles_scaffold.add_argument("--overwrite", action="store_true", help="existing workbench: preview added/modified/deleted files; writes nothing without --confirm")
    roles_scaffold.add_argument("--confirm", action="store_true", help="with --overwrite: back up the existing workbench, then replace it atomically")
    roles_scaffold.add_argument("--force", action="store_true", help="deprecated: never overwrites an existing workbench; use --overwrite --confirm")
    roles_scaffold.add_argument("--json", action="store_true")
    roles_scaffold.set_defaults(func=role_catalog.command_roles)
    roles_workplan_set = roles_sub.add_parser("workplan-set", help="update role owner, timebox and SOP status without editing workplan.json")
    roles_workplan_set.add_argument("study_dir")
    roles_workplan_set.add_argument("--role", required=True, help="assigned role id, e.g. R09")
    roles_workplan_set.add_argument("--owner", default="", help="named owner for this role")
    roles_workplan_set.add_argument("--timebox", default="", help="human-readable timebox label, e.g. next week")
    roles_workplan_set.add_argument("--start", default="", help="timebox start date")
    roles_workplan_set.add_argument("--end", default="", help="timebox end date")
    roles_workplan_set.add_argument("--step", default="", help="SOP step id, e.g. R09-S01")
    roles_workplan_set.add_argument("--status", default="", choices=["not_started", "in_progress", "blocked", "review_pending", "done"])
    roles_workplan_set.set_defaults(func=role_catalog.command_roles)

    roles_template = roles_sub.add_parser("template", help="render one role deliverable template without creating findings")
    roles_template.add_argument("role")
    roles_template.add_argument("--deliverable", help="deliverable id or name; defaults to the first")
    roles_template.add_argument("--industry")
    roles_template.add_argument("--output", help="write Markdown to this path instead of stdout")
    roles_template.add_argument("--force", action="store_true")
    roles_template.add_argument("--json", action="store_true")
    roles_template.set_defaults(func=role_catalog.command_roles)

    doctor_parser = subparsers.add_parser("doctor", help="check catalog, packs, method refs and version")
    doctor_parser.set_defaults(func=sure_engine.cli_doctor)

    audit_parser = subparsers.add_parser(
        "audit",
        help="audit a study and explain what the evidence can support (gates + signals + claim verdicts)",
    )
    audit_parser.add_argument("study_dir")
    audit_parser.add_argument(
        "--claim", help="limit the report to claims whose id/title/status matches this text"
    )
    audit_parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    audit_parser.set_defaults(func=command_audit)

    check_parser = subparsers.add_parser("check", help="audit one research stage")
    check_parser.add_argument("study_dir")
    check_parser.add_argument("--stage", choices=STAGES, default="full")
    check_parser.add_argument("--write-report", action="store_true")
    check_parser.add_argument("--format", choices=("auto", "json", "text"), default="auto",
                              help="auto=终端用 text、管道用 json（默认 auto）")
    check_parser.set_defaults(func=command_check)

    experiment_parser = subparsers.add_parser(
        "experiment", help="execute registered demand-validation experiments")
    experiment_sub = experiment_parser.add_subparsers(dest="experiment_kind", required=True)
    landing_parser = experiment_sub.add_parser(
        "landing", help="loopback-only randomized landing-page experiment")
    landing_sub = landing_parser.add_subparsers(dest="landing_action", required=True)
    landing_create = landing_sub.add_parser("create")
    landing_create.add_argument("--spec", required=True)
    landing_create.add_argument("--out", required=True)
    landing_create.set_defaults(func=command_experiment)
    landing_status = landing_sub.add_parser("status")
    landing_status.add_argument("--dir", required=True)
    landing_status.set_defaults(func=command_experiment)
    landing_export = landing_sub.add_parser("export")
    landing_export.add_argument("--dir", required=True)
    landing_export.add_argument("--design", required=True)
    landing_export.add_argument("--out", required=True)
    landing_export.set_defaults(func=command_experiment)
    landing_deploy = landing_sub.add_parser(
        "deploy", help="run a named-authorized external deployment adapter bound to the experiment source hash")
    landing_deploy.add_argument("--dir", required=True)
    landing_deploy.add_argument("--adapter", required=True)
    landing_deploy.add_argument("--out", required=True, help="new deployment receipt JSON")
    landing_deploy.set_defaults(func=command_experiment)
    landing_serve = landing_sub.add_parser("serve")
    landing_serve.add_argument("--dir", required=True)
    landing_serve.add_argument("--host", default="127.0.0.1")
    landing_serve.add_argument("--port", type=int, default=8000)
    landing_serve.set_defaults(func=command_experiment)

    prototype_parser = experiment_sub.add_parser(
        "prototype", help="local pre-registered prototype task observation and shared export")
    prototype_sub = prototype_parser.add_subparsers(dest="prototype_action", required=True)
    prototype_create = prototype_sub.add_parser("create")
    prototype_create.add_argument("--spec", required=True)
    prototype_create.add_argument("--out", required=True)
    prototype_create.set_defaults(func=command_experiment)
    prototype_import = prototype_sub.add_parser("import")
    prototype_import.add_argument("--dir", required=True)
    prototype_import.add_argument("--file", required=True, help="local observation JSON array or JSONL")
    prototype_import.add_argument("--by", required=True, help="named observation importer")
    prototype_import.set_defaults(func=command_experiment)
    prototype_status = prototype_sub.add_parser("status")
    prototype_status.add_argument("--dir", required=True)
    prototype_status.set_defaults(func=command_experiment)
    prototype_export = prototype_sub.add_parser("export")
    prototype_export.add_argument("--dir", required=True)
    prototype_export.add_argument("--out", required=True)
    prototype_export.set_defaults(func=command_experiment)

    survey_parser = experiment_sub.add_parser(
        "survey", help="loopback-only primary-research questionnaire")
    survey_sub = survey_parser.add_subparsers(dest="survey_action", required=True)
    survey_create = survey_sub.add_parser("create")
    survey_create.add_argument("--spec", required=True)
    survey_create.add_argument("--out", required=True)
    survey_create.set_defaults(func=command_survey)
    survey_status = survey_sub.add_parser("status")
    survey_status.add_argument("--dir", required=True)
    survey_status.set_defaults(func=command_survey)
    survey_export = survey_sub.add_parser("export-candidates")
    survey_export.add_argument("--dir", required=True)
    survey_export.add_argument("--out", required=True)
    survey_export.set_defaults(func=command_survey)
    survey_serve = survey_sub.add_parser("serve")
    survey_serve.add_argument("--dir", required=True)
    survey_serve.add_argument("--host", default="127.0.0.1")
    survey_serve.add_argument("--port", type=int, default=8000)
    survey_serve.set_defaults(func=command_survey)

    diary_parser = experiment_sub.add_parser(
        "diary", help="local pre-registered longitudinal diary entries and anonymous aggregates")
    diary_sub = diary_parser.add_subparsers(dest="diary_action", required=True)
    diary_create = diary_sub.add_parser("create")
    diary_create.add_argument("--spec", required=True)
    diary_create.add_argument("--out", required=True)
    diary_create.set_defaults(func=command_experiment)
    diary_import = diary_sub.add_parser("import")
    diary_import.add_argument("--dir", required=True)
    diary_import.add_argument("--file", required=True, help="local diary entry JSON array or JSONL")
    diary_import.add_argument("--by", required=True, help="named diary importer")
    diary_import.set_defaults(func=command_experiment)
    diary_status = diary_sub.add_parser("status")
    diary_status.add_argument("--dir", required=True)
    diary_status.add_argument("--at", default="", help="deterministic current timestamp for due cells")
    diary_status.set_defaults(func=command_experiment)
    diary_export = diary_sub.add_parser("export")
    diary_export.add_argument("--dir", required=True)
    diary_export.add_argument("--out", required=True)
    diary_export.set_defaults(func=command_experiment)

    connector_parser = subparsers.add_parser(
        "connectors", help="list reviewed open-source connector decisions"
    )
    connector_parser.add_argument(
        "--platform",
        choices=_connector_platform_choices(),
    )
    connector_parser.add_argument(
        "--include-blocked",
        action="store_true",
        help="include rejected repositories and their reasons",
    )
    connector_parser.set_defaults(func=command_connectors)

    stage_parser = subparsers.add_parser(
        "stage",
        help="forward to a consolidated dataset-pipeline stage script (scripts/stages/); "
        "everything after the stage name is passed through verbatim",
    )
    stage_parser.add_argument(
        "stage_name",
        choices=STAGE_COMMANDS,
        help="label-feedback, build-primary-dataset, audit-workbook, ... (see scripts/stages/README.md)",
    )
    stage_parser.add_argument("stage_args", nargs=argparse.REMAINDER)
    stage_parser.set_defaults(func=command_stage)

    label_parser = subparsers.add_parser(
        "label",
        help="rule-label the raw records of an analysis project (label_feedback stage); "
        "labels are candidate discovery, never gold evidence",
    )
    label_parser.add_argument("project_dir", help="analysis project dir with config/taxonomy.json and data/raw")
    label_parser.add_argument("stage_args", nargs=argparse.REMAINDER)
    label_parser.set_defaults(func=command_label)

    build_parser = subparsers.add_parser(
        "build",
        help="build the primary analysis dataset of an analysis project (build-primary-dataset stage)",
    )
    build_parser.add_argument("project_dir", help="analysis project dir with config/taxonomy.json and data/raw")
    build_parser.add_argument("stage_args", nargs=argparse.REMAINDER)
    build_parser.set_defaults(func=command_build)
    return parser
