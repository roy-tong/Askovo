"""Host-facing MCP profile for Askovo (task surface vs full debug surface)."""
from __future__ import annotations

import os
from typing import Any

#: Host-facing task profile (default). Exposes only the professional task entry,
#: decision control, audit and delivery tools (10 tools). Set
#: ``ASKOVO_MCP_PROFILE=full`` to expose the full internal debug surface.
TASK_TOOL_NAMES = frozenset({
    "askovo_route", "askovo_do", "askovo_decide_start", "askovo_decide_status",
    "askovo_decide_result", "askovo_audit", "askovo_deliver", "askovo_check",
    "askovo_primary_research", "askovo_research_watch",
})
DEFAULT_PROFILE = "task"
MCP_PROFILE = os.environ.get("ASKOVO_MCP_PROFILE", DEFAULT_PROFILE).strip().lower()


def profile() -> str:
    return os.environ.get("ASKOVO_MCP_PROFILE", DEFAULT_PROFILE).strip().lower() or DEFAULT_PROFILE


def visible_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if profile() != "full":
        return [tool for tool in tools if tool.get("name") in TASK_TOOL_NAMES]
    return list(tools)


def allows(tools: list[dict[str, Any]], name: str) -> bool:
    return profile() == "full" or name in {tool.get("name") for tool in visible_tools(tools)}
