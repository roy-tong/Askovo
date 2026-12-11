"""Core CLI subparsers: study lifecycle, routing, planning, audit, experiments and roles."""
from __future__ import annotations

import argparse

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import method_acceptance  # noqa: E402
import role_catalog  # noqa: E402
import sure_engine  # noqa: E402

from askovo.audit.models import (
    CORPUS_ROLES,
    STAGES,
    _connector_platform_choices,
)
from askovo.audit.reporting import command_audit, command_check
from askovo.commands.stage_cmds import (
    STAGE_COMMANDS,
    command_build,
    command_experiment,
    command_label,
    command_stage,
    command_survey,
)
from askovo.planning.allocation import (
    GROUNDING_PATHS,
    LEXICON_TERM_TYPES,
    PLAN_MODES,
)
from askovo.planning.plan_cmd import (
    command_connectors,
    command_demo,
    command_init,
    command_plan,
)
from askovo.planning.signals import command_lexicon, command_signals
from askovo.planning.status_report import command_report


def register_core_parsers(subparsers: argparse._SubParsersAction) -> None:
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
