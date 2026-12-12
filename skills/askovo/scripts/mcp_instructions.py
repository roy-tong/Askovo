"""Host-facing MCP instructions for the Askovo server (profile-aware)."""
from __future__ import annotations

TASK_SERVER_INSTRUCTIONS = (
    "Askovo product and business reasoning, deterministic surface for product managers, user "
    "researchers, user operations, market analysis, requirements analysis and business analysis. "
    "Default profile exposes the 10 professional task tools: start with askovo_route or askovo_do "
    "across software / hardware / consumer / automotive / mobile. The primary spine is "
    "scene -> user -> pain -> need -> feature -> product -> business. "
    "(1) askovo_do scaffolds the study and product-reasoning.json; "
    "(2) askovo_decide_start / askovo_decide_status / askovo_decide_result manage one decision "
    "question as a resumable task (dry run by default; decide never authorizes or assesses); "
    "(3) askovo_audit checks product/business rationales, evidence gates and per-claim verdicts; "
    "(4) askovo_deliver assembles the business plan, corpus analysis, chain-led memo, MRD, PRD, "
    "BRD, ops or tracker; askovo_check runs the low-level evidence gate; "
    "(5) askovo_primary_research exposes local survey/landing/prototype/diary workflows (serve, "
    "public recruitment and candidate accept/reject remain outside MCP); "
    "(6) askovo_research_watch creates and explicitly ticks durable local decision-review watches. "
    "Internal debug tools remain in the CLI (or ASKOVO_MCP_PROFILE=full). "
    "exit codes: 1 = failed gate or claim exceeding evidence, 3 = no feasible platform or "
    "adapter, 4 = safety/ethics gate not acknowledged. These are research statuses to report, "
    "never reasons to substitute a commercial provider, merchant API, saved login, internal "
    "endpoint, or browser automation. Records are not users; convenience samples do not "
    "support prevalence or market-size claims. For judgment rules read the Skill, not just "
    "these tools."
)

FULL_SERVER_INSTRUCTIONS = (
    TASK_SERVER_INSTRUCTIONS
    + " Full debug profile additionally exposes askovo_roles, askovo_chain, askovo_platforms, "
    "askovo_collect, askovo_analyze, askovo_semantic and askovo_plan."
)

SERVER_INSTRUCTIONS = TASK_SERVER_INSTRUCTIONS


def instructions_for_profile(profile_name: str = "task") -> str:
    return FULL_SERVER_INSTRUCTIONS if str(profile_name or "").strip().lower() == "full" else TASK_SERVER_INSTRUCTIONS
