"""7-node chain, evidence, analysis, semantics and delivery CLI subparsers."""
from __future__ import annotations

import argparse

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import decision_followup  # noqa: E402
import observation  # noqa: E402
import semantic_candidates  # noqa: E402
import sure_engine  # noqa: E402

from askovo.commands.capture_cmds import (
    command_decision,
    command_deliver,
    command_followup,
)
from askovo.planning.plan_cmd import command_metric


def register_chain_parsers(subparsers: argparse._SubParsersAction) -> None:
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

    market_parser = subparsers.add_parser(
        "market",
        help="dynamic market structure: offer timeline, price/demand evidence, competitive relations",
    )
    market_sub = market_parser.add_subparsers(dest="market_action", required=True)
    for action in ("init", "validate", "derive", "render", "status"):
        action_parser = market_sub.add_parser(action)
        action_parser.add_argument("study_dir")
        if action == "init":
            action_parser.add_argument("--force", action="store_true")
        action_parser.set_defaults(func=sure_engine.cli_market)

    portfolio_parser = subparsers.add_parser(
        "portfolio",
        help="IPD product portfolio: markets, charters, requirements, capabilities and roadmap",
    )
    portfolio_sub = portfolio_parser.add_subparsers(dest="portfolio_action", required=True)
    for action in ("init", "validate", "derive", "render", "status"):
        action_parser = portfolio_sub.add_parser(action)
        action_parser.add_argument("study_dir")
        if action == "init":
            action_parser.add_argument("--force", action="store_true")
        action_parser.set_defaults(func=sure_engine.cli_portfolio)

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

