"""Askovo CLI entrypoint and parser composition."""
from __future__ import annotations

import argparse
import sys

from askovo.audit.models import ASKOVO_VERSION, find_acceptance_home
from askovo.commands.parser_chain import register_chain_parsers
from askovo.commands.parser_core import register_core_parsers
from askovo.commands.parser_research import register_research_parsers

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


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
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
    args = build_parser().parse_args(raw)
    return int(args.func(args))
