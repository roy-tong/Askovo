#!/usr/bin/env python3
"""Initialize and audit an askovo research study.

Thin compatibility facade over the ``askovo`` package. Preserves direct script
execution, ``spec_from_file_location`` loading, ``research_loop.bind_cli`` and
monkeypatch propagation without shadowing ``sys.modules["askovo"]``.
"""
from __future__ import annotations

import sys
from pathlib import Path


def _ensure_askovo_package() -> None:
    existing = sys.modules.get("askovo")
    if existing is not None and hasattr(existing, "__path__"):
        return
    script_file = Path(__file__).resolve()
    for ancestor in script_file.parents:
        if (ancestor / "askovo" / "__init__.py").is_file():
            text = str(ancestor)
            inserted = False
            if not sys.path or sys.path[0] != text:
                sys.path.insert(0, text)
                inserted = True
            try:
                import askovo  # noqa: F401
            finally:
                if inserted and sys.path and sys.path[0] == text:
                    sys.path.pop(0)
                if text not in sys.path:
                    sys.path.append(text)
            return


_ensure_askovo_package()

if __name__ == "__main__" and sys.argv[1:] and (
        sys.argv[1] in ("--help", "-h", "--version", "init", "import", "analyze")):
    from askovo.commands.main import main as _script_main
    raise SystemExit(_script_main())

from askovo.audit import design_checks as _audit_design_checks  # noqa: E402
from askovo.audit import models as _audit_models  # noqa: E402
from askovo.audit import platform_checks as _audit_platform_checks  # noqa: E402
from askovo.audit import platform_config as _audit_platform_config  # noqa: E402
from askovo.audit import reporting as _audit_reporting  # noqa: E402
from askovo.audit import study_audit as _audit_study_audit  # noqa: E402
from askovo.chain import validator as _chain_validator  # noqa: E402
from askovo.commands import capture_cmds as _commands_capture_cmds  # noqa: E402
from askovo.commands import main as _commands_main  # noqa: E402
from askovo.commands import parser_chain as _commands_parser_chain  # noqa: E402
from askovo.commands import parser_core as _commands_parser_core  # noqa: E402
from askovo.commands import parser_research as _commands_parser_research  # noqa: E402
from askovo.commands import stage_cmds as _commands_stage_cmds  # noqa: E402
from askovo.commands import study_cmds as _commands_study_cmds  # noqa: E402
from askovo.core import compat as _core_compat  # noqa: E402
from askovo.planning import allocation as _planning_allocation  # noqa: E402
from askovo.planning import plan_cmd as _planning_plan_cmd  # noqa: E402
from askovo.planning import signals as _planning_signals  # noqa: E402
from askovo.planning import status_report as _planning_status_report  # noqa: E402

_core_compat.ensure_scripts_on_path()
import capture_plan  # noqa: E402
import capture_review  # noqa: E402
import decide  # noqa: E402
import decision_brief  # noqa: E402
import decision_followup  # noqa: E402
import decision_review  # noqa: E402
import diary_study  # noqa: E402
import evidence_page  # noqa: E402
import experiment_export  # noqa: E402
import issue_structuring  # noqa: E402
import landing_deployment  # noqa: E402
import landing_experiment  # noqa: E402
import method_acceptance  # noqa: E402
import notification_outbox  # noqa: E402
import observation  # noqa: E402
import participant_screening  # noqa: E402
import primary_candidate_review  # noqa: E402
import proof_export  # noqa: E402
import prototype_experiment  # noqa: E402
import research_delta  # noqa: E402
import research_loop  # noqa: E402
import research_run  # noqa: E402
import research_watch  # noqa: E402
import research_watch_resolution  # noqa: E402
import role_catalog  # noqa: E402
import semantic_candidates  # noqa: E402
import study_context  # noqa: E402
import sure_engine  # noqa: E402
import survey_experiment  # noqa: E402
import write_integrity  # noqa: E402

_CLI_MODULES = (
    _audit_models,
    _audit_platform_config,
    _audit_platform_checks,
    _audit_design_checks,
    _chain_validator,
    _audit_study_audit,
    _audit_reporting,
    _planning_allocation,
    _planning_plan_cmd,
    _planning_signals,
    _planning_status_report,
    _commands_study_cmds,
    _commands_capture_cmds,
    _commands_stage_cmds,
    _commands_parser_core,
    _commands_parser_research,
    _commands_parser_chain,
    _commands_main,
)

_FACADE = _core_compat.install_patch_sync(
    globals(),
    _CLI_MODULES,
    extra_exports={
        "sure_engine": sure_engine,
        "method_acceptance": method_acceptance,
        "research_run": research_run,
        "research_loop": research_loop,
        "decision_review": decision_review,
        "notification_outbox": notification_outbox,
        "decide": decide,
        "decision_brief": decision_brief,
        "research_delta": research_delta,
        "research_watch": research_watch,
        "research_watch_resolution": research_watch_resolution,
        "issue_structuring": issue_structuring,
        "capture_review": capture_review,
        "capture_plan": capture_plan,
        "experiment_export": experiment_export,
        "primary_candidate_review": primary_candidate_review,
        "participant_screening": participant_screening,
        "landing_experiment": landing_experiment,
        "landing_deployment": landing_deployment,
        "prototype_experiment": prototype_experiment,
        "survey_experiment": survey_experiment,
        "diary_study": diary_study,
        "decision_followup": decision_followup,
        "role_catalog": role_catalog,
        "evidence_page": evidence_page,
        "proof_export": proof_export,
        "observation": observation,
        "semantic_candidates": semantic_candidates,
        "study_context": study_context,
        "write_integrity": write_integrity,
    },
)

if _FACADE is not None:
    research_loop.bind_cli(_FACADE)

if __name__ == "__main__":
    raise SystemExit(_commands_main.main())
