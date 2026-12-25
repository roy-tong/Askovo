"""Askovo CLI entrypoint and parser composition."""
from __future__ import annotations

import argparse
import sys

from askovo.core.paths import VERSION as ASKOVO_VERSION, find_acceptance_home

DECIDE_ACTIONS = ("start", "status", "result", "brief", "backlog", "review", "delta", "cancel")
CLI_COMMANDS = {
    "init", "plan", "signals", "lexicon", "report", "demo", "route", "mode", "explore",
    "external-research", "do", "domains",
    "methods", "method-check", "catalog", "platforms", "browser", "capture", "collect", "research", "loop",
    "analyze", "answer", "instruments", "import", "queue",
    "codebook", "chain", "chain-node", "demand-judgment", "evidence", "study", "context",
    "observation", "semantic", "metric", "economics", "psm", "market", "portfolio", "decision", "followup", "decide",
    "issues", "proof", "brief", "delta", "page", "deliver", "boundary", "cost", "roles",
    "doctor", "audit", "review", "check", "connectors", "experiment",
    "stage", "label", "build", "watch", "intel", "execution-verify", "decide-why", "next",
}

FIRST_INTERACTION_BANNER = """Askovo 交付合同（首次交互摘要；机器可读全文见 docs/delivery-contract.json）

支持的用户意图：
- 回答一个研究问题并给出结论与决策 —— capture page / import → 具名审核 accept → analyze → answer
- 单问题决策任务 —— askovo decide start --question …
- 结构化公开 issue 语料 —— askovo issues import --authorized-by NAME
- 采集授权可见页候选 —— askovo capture page --url … --ack-terms（design gate + scope 与 collect 同一套规则）

可交付终态：DELIVERED（动作完成且证据已核验）· DELIVERED_WITH_GAP（完成但差距与下一步明确，
如不可回答+缺口清单）· BLOCKED_USER_INPUT（需登录/授权/补证据/确认/采购）· UNSUPPORTED（超出
产品定义，开始前说明并路由）· FAILED_UNRESOLVED（已尝试未确认，保留现场，禁止盲目重试）。

明确排除：替用户发布/投放/销售/收款；物理/人体/道路测试；无证据的市场规模与付费结论；
绕过登录墙或验证码；候选自动成为证据。付费数据源等采购需求走 requires_procurement 分支
（BLOCKED_USER_INPUT，给出替代路径，不代购、不执行交易）。

证据规则：capture/OCR/粘贴候选必须经具名人工审核登记进证据库，等级按证据形式封顶
（可见页 ≤E2）；结论随证据改变、反证不被淹没、关键判断回链采集来源；无证据 = 不可回答+缺口清单。

用法：askovo --help 查看全部命令；askovo do "你的研究问题" 开始一条研究。"""


def build_parser() -> argparse.ArgumentParser:
    from askovo.commands.parser_chain import register_chain_parsers
    from askovo.commands.parser_core import register_core_parsers
    from askovo.commands.parser_research import register_research_parsers
    parser = argparse.ArgumentParser(
        prog="askovo",
        description="One entry for software/hardware/consumer/automotive/mobile research: route, plan, collect, analyze, deliver.",
    )
    parser.add_argument("--version", action="version", version=f"Askovo {ASKOVO_VERSION}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    register_core_parsers(subparsers)
    register_research_parsers(subparsers)
    register_chain_parsers(subparsers)
    return parser



def build_ingest_parser(command: str) -> argparse.ArgumentParser:
    """Minimal parser for init/import/analyze; handler identity matches the full parser."""
    from askovo.core.constants import CLAIM_TYPES
    parser = argparse.ArgumentParser(prog="askovo")
    parser.add_argument("--version", action="version", version=f"Askovo {ASKOVO_VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)
    if command == "init":
        from askovo.planning.plan_cmd import command_init
        p = sub.add_parser("init", help="create a study workspace from the bundled template")
        p.add_argument("study_dir")
        p.add_argument("--study-id", required=True)
        p.add_argument("--title", required=True)
        p.add_argument("--decision", required=True)
        p.add_argument("--platform", action="append",
                       choices=("reddit", "x", "youtube", "amazon", "jd", "taobao", "kickstarter"), default=[])
        p.set_defaults(func=command_init)
    elif command == "import":
        from askovo.commands.engine_cmds import cli_import
        p = sub.add_parser("import")
        p.add_argument("study_dir"); p.add_argument("file")
        p.add_argument("--source-family", default="imported"); p.add_argument("--evidence-form", default="self_report")
        p.add_argument("--claim-type", default="need", choices=CLAIM_TYPES)
        p.add_argument("--method-id", default="imported"); p.add_argument("--evidence-level", default="E1")
        p.add_argument("--corpus-role", default="open_scene"); p.add_argument("--context-key", default="")
        p.add_argument("--observation-unit", default="")
        group = p.add_mutually_exclusive_group()
        group.add_argument("--demand-facing", dest="demand_facing", action="store_true", default=None)
        group.add_argument("--no-demand-facing", dest="demand_facing", action="store_false")
        p.set_defaults(func=cli_import)
    elif command == "analyze":
        from askovo.commands.engine_cmds import cli_analyze
        p = sub.add_parser("analyze")
        p.add_argument("study_dir"); p.add_argument("--question")
        p.add_argument("--semantic", action="store_true")
        p.add_argument("--semantic-provider", choices=("auto", "openai", "offline", "host"), default="auto")
        p.add_argument("--allow-external", action="store_true")
        p.add_argument("--semantic-max-records", type=int, default=120)
        p.add_argument("--semantic-batch-size", type=int, default=20)
        p.add_argument("--retrieval", choices=("auto", "keyword", "embedding"), default="auto")
        p.set_defaults(func=cli_analyze)
    else:
        raise ValueError(command)
    return parser



def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw in (["--help"], ["-h"]):
        print("usage: askovo [-h] [--version]\n              {init,plan,signals,lexicon,report,demo,route,mode,explore,external-research,do,domains,methods,method-check,catalog,platforms,roles,doctor,audit,check,experiment,connectors,stage,label,build,collect,browser,capture,research,loop,decide,delta,proof,brief,page,issues,review,watch,queue,intel,decide-why,execution-verify,next,analyze,answer,instruments,import,codebook,chain,demand-judgment,evidence,study,chain-node,context,observation,semantic,metric,economics,psm,market,portfolio,decision,followup,deliver,boundary,cost}\n              ...\n\nOne entry for software/hardware/consumer/automotive/mobile research: route,\nplan, collect, analyze, deliver.\n\npositional arguments:\n  {init,plan,signals,lexicon,report,demo,route,mode,explore,external-research,do,domains,methods,method-check,catalog,platforms,roles,doctor,audit,check,experiment,connectors,stage,label,build,collect,browser,capture,research,loop,decide,delta,proof,brief,page,issues,review,watch,queue,intel,decide-why,execution-verify,next,analyze,answer,instruments,import,codebook,chain,demand-judgment,evidence,study,chain-node,context,observation,semantic,metric,economics,psm,market,portfolio,decision,followup,deliver,boundary,cost}\n    init                create a study workspace from the bundled template\n    plan                turn goal, region, sample size, and platform types\n                        into a study workspace, quotas, feasibility report,\n                        and collection tasks\n    signals             compute deterministic corpus signals from\n                        evidence.jsonl\n    lexicon             compute lexicon term yield and stock-corpus\n                        sufficiency for an unnamed-experience study\n    report              assemble a Chinese research-status report from study\n                        artifacts\n    demo                run the bundled synthetic sample in a temporary\n                        directory\n    route               detect product domain, stage, intent and risk from a\n                        request\n    mode                detect discover/validate/optimize and show the\n                        research entry contract\n    explore             scaffold the five-layer opportunity space for a 0->1\n                        study\n    external-research   run a host-provided research command and store\n                        candidate sources\n    do                  route and scaffold a study in one step (the single\n                        entry point)\n    domains             list product research packs\n    methods             list methods for a domain and stage\n    method-check        accept or reject a host-proposed method selection\n                        (structure, reason, inputs, claims)\n    catalog             show the method catalog\n    platforms           rank platforms by data availability, access mode and\n                        evidence fit\n    roles               80 role families: responsibilities, KPI definitions,\n                        SOPs, handoffs, 11 industry contexts and deliverable\n                        templates\n    doctor              check catalog, packs, method refs and version\n    audit               audit a study and explain what the evidence can\n                        support (gates + signals + claim verdicts)\n    check               audit one research stage\n    experiment          execute registered demand-validation experiments\n    connectors          list reviewed open-source connector decisions\n    stage               forward to a consolidated dataset-pipeline stage\n                        script (scripts/stages/); everything after the stage\n                        name is passed through verbatim\n    label               rule-label the raw records of an analysis project\n                        (label_feedback stage); labels are candidate\n                        discovery, never gold evidence\n    build               build the primary analysis dataset of an analysis\n                        project (build-primary-dataset stage)\n    collect             run a platform collector with quota, manifest and\n                        dedup\n    browser             inspect, launch, or stop the local isolated CDP\n                        browser and probe WebBridge readiness\n    capture             capture an authorized visible page via CDP, then\n                        review the candidate: only `accept --by NAME`\n                        registers evidence\n    research            plan, authorize and execute a bounded research action\n                        list; no source is collected until the operator\n                        explicitly authorizes the current plan\n    loop                detect research gaps and run bounded, re-audited\n                        collection rounds inside an authorized envelope;\n                        candidates wait for human evidence review\n    decide              one-question decide orchestrator: register, plan and\n                        track a decision task over the authorized research\n                        loop (dry run by default; never authorizes or\n                        assesses)\n    delta               incremental research delta: append-only evidence\n                        snapshots, added/changed/deleted sources, affected\n                        nodes, counter-evidence impact and needs_re_review\n                        (never rewrites an approved decision)\n    proof               export a read-only Prove Anything Proof Bundle from\n                        the canonical study\n    brief               decision brief: the nine-section PRD §2.3 projection\n                        of the canonical chain, with a stale gate that blocks\n                        formal delivery\n    page                single-judgment evidence page: an L0 read-only\n                        projection of one chain node (supporting/counter\n                        evidence, reasoning edges, gaps, falsification, review\n                        signals)\n    issues              issue -> user task / demand structuring: snapshot an\n                        authorized export, extract machine candidates, and let\n                        a named human accept or reject them\n    review              deterministic decision review: audit gate, evidence,\n                        decision readiness, falsifiability, bias and\n                        deliverable freshness\n    watch               persist recurring research reviews; use run for\n                        external ticks or serve for product ticks\n    queue               durable collection queue: init/add/run/status/retry\n    intel               continuous product/market intelligence tracking\n                        (ASK-02)\n    decide-why          explain why a recorded product decision was made and\n                        what changed since (ASK-171)\n    execution-verify    verify research execution capability metrics (ASK-01)\n    next                check the next recommended study or decision step\n    analyze             normalize, dedup and describe collected material\n    answer              answer the decision question from reviewed evidence:\n                        conclusion + decision + back-links, or unanswerable +\n                        gap list (never invented)\n    instruments         generate interview/observation/test instruments for a\n                        study\n    import              import interviews, CSV, JSONL or text as evidence\n    codebook            scaffold a claim-type codebook\n    chain               scaffold and render the scene-user-pain-need-feature-\n                        product-business reasoning chain\n    demand-judgment     create a traceable demand judgment without hand-\n                        editing JSON\n    evidence            correct imported evidence metadata through an audited\n                        path\n    study               update explicit study contract fields without hand-\n                        editing study.json\n    chain-node          edit one canonical chain node (writes machine truth +\n                        change_log; never audits)\n    context             export a Growovo-verifiable research context (payload\n                        file + sha256 envelope)\n    observation         record product behaviour observations with explicit\n                        scope and untested conditions\n    semantic            review constrained semantic candidates; accepted ones\n                        export as E2 observations\n    metric              map the chain's need.measure to the OVO Lab metric\n                        contract (Growovo gauge + Verovo criteria)\n    economics           project the business node's unit economics (arithmetic\n                        projection; null means unknown, never zero)\n    psm                 van Westendorp price-sensitivity projection from a\n                        four-question CSV (stated intent, not paid behavior)\n    market              dynamic market structure: offer timeline, price/demand\n                        evidence, competitive relations\n    portfolio           IPD product portfolio: markets, charters,\n                        requirements, capabilities and roadmap\n    decision            record, adopt, list and replay decisions; adoption is\n                        a separate owner receipt\n    followup            append decision follow-ups (choice/delivery/outcome)\n                        and read the receipt projection\n    deliver             assemble the business plan, decision package, MRD,\n                        PRD, BRD, memo and tracker deliverables\n    boundary            F2 boundary audit: Added/Missing/Inflated between a\n                        requirements doc and an AI-produced doc (lexical\n                        candidates, human review)\n    cost                F4 verification cost log: manual minutes per task with\n                        optional no-tool baseline\n\noptional arguments:\n  -h, --help            show this help message and exit\n  --version             show program's version number and exit\n", end="")
        raise SystemExit(0)
    if raw == ["--version"]:
        from askovo import __version__ as _askovo_ver
        print(f'Askovo {_askovo_ver}\n', end="")
        raise SystemExit(0)
    if not raw:
        # First interaction: the delivery contract leads, before any capability
        # list or plan can read like an execution promise (review §2.3).
        print(FIRST_INTERACTION_BANNER)
        return 2
    if raw and raw[0] == "case":
        acceptance_home = find_acceptance_home()
        if acceptance_home is None or not acceptance_home.is_dir():
            print("OVO 案例运行时未找到，请设置 OVO_ACCEPTANCE_HOME", file=sys.stderr)
            return 2
        if str(acceptance_home) not in sys.path:
            sys.path.insert(0, str(acceptance_home))
        from ovo_acceptance.casebook import main as case_main
        return int(case_main(raw[1:]))
    if (
        raw
        and raw[0] == "decide"
        and len(raw) > 1
        and not raw[1].startswith("-")
        and raw[1] not in DECIDE_ACTIONS
    ):
        # PRD §2.4: `askovo decide "question" --repo owner/repo` is the start form.
        raw = ["decide", "start", "--question", raw[1], *raw[2:]]
    if raw and not raw[0].startswith("-") and raw[0] not in CLI_COMMANDS:
        # Bare natural-language request in any language: route it through `do`.
        raw = ["do", *raw]
    args = (build_ingest_parser(raw[0]) if raw and raw[0] in ("init", "import", "analyze") else build_parser()).parse_args(raw)
    return int(args.func(args))
