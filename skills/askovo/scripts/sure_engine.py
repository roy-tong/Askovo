"""SURE research engine — thin compatibility facade over the ``askovo`` 7-node package.

SURE = Structured User Research with Evidence. It owns domain/stage detection,
method selection, evidence rules, claim boundaries and safety gates. askovo is
the product surface (CLI/Skill/MCP) and calls this engine; do not install or
invoke the engine separately.

Standard library only. Python 3.9+.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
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

from askovo.analysis import answer as _analysis_answer  # noqa: E402
from askovo.analysis import boundary as _analysis_boundary  # noqa: E402
from askovo.analysis import corpus as _analysis_corpus  # noqa: E402
from askovo.chain import context_export as _chain_context_export  # noqa: E402
from askovo.chain import economics as _chain_economics  # noqa: E402
from askovo.chain import editor as _chain_editor  # noqa: E402
from askovo.chain import nodes as _chain_nodes  # noqa: E402
from askovo.chain import psm as _chain_psm  # noqa: E402
from askovo.chain import render as _chain_render  # noqa: E402
from askovo.market import dynamic_market as _market_dynamic_market  # noqa: E402
from askovo.market import dynamic_market_derive as _market_dynamic_market_derive  # noqa: E402
from askovo.market import dynamic_market_render as _market_dynamic_market_render  # noqa: E402
from askovo.portfolio import product_portfolio as _portfolio_product_portfolio  # noqa: E402
from askovo.portfolio import product_portfolio_render as _portfolio_product_portfolio_render  # noqa: E402
from askovo.chain import schema as _chain_schema  # noqa: E402
from askovo.collection import browser_bridge as _collection_browser_bridge  # noqa: E402
from askovo.collection import cdp_capture as _collection_cdp_capture  # noqa: E402
from askovo.collection import cdp_extractors as _collection_cdp_extractors  # noqa: E402
from askovo.collection import cdp_transport as _collection_cdp_transport  # noqa: E402
from askovo.collection import collectors as _collection_collectors  # noqa: E402
from askovo.collection import field_notes as _collection_field_notes  # noqa: E402
from askovo.collection import platform_fit as _collection_platform_fit  # noqa: E402
from askovo.collection import policies as _collection_policies  # noqa: E402
from askovo.collection import public_collectors as _collection_public_collectors  # noqa: E402
from askovo.collection import queue as _collection_queue  # noqa: E402
from askovo.collection import queue_store as _collection_queue_store  # noqa: E402
from askovo.collection import storage as _collection_storage  # noqa: E402
from askovo.commands import engine_cmds as _commands_engine_cmds  # noqa: E402
from askovo.core import catalog as _core_catalog  # noqa: E402
from askovo.core import compat as _core_compat  # noqa: E402
from askovo.core import constants as _core_constants  # noqa: E402
from askovo.core import instruments as _core_instruments  # noqa: E402
from askovo.core import modes as _core_modes  # noqa: E402
from askovo.core import paths as _core_paths  # noqa: E402
from askovo.core import routing as _core_routing  # noqa: E402
from askovo.core import study_init as _core_study_init  # noqa: E402
from askovo.delivery import analysis_view as _delivery_analysis_view  # noqa: E402
from askovo.delivery import decision_view as _delivery_decision_view  # noqa: E402
from askovo.delivery import gates as _delivery_gates  # noqa: E402
from askovo.delivery import plan_narrative as _delivery_plan_narrative  # noqa: E402
from askovo.delivery import plan_view as _delivery_plan_view  # noqa: E402
from askovo.delivery import projections as _delivery_projections  # noqa: E402
from askovo.evidence import ingest as _evidence_ingest  # noqa: E402
from askovo.evidence import qualification as _evidence_qualification  # noqa: E402
from askovo.evidence import store as _evidence_store  # noqa: E402

_core_compat.ensure_scripts_on_path()
import delivery_projection  # noqa: E402
import external_bridge  # noqa: E402
import needs_delivery  # noqa: E402
import role_catalog  # noqa: E402
import study_context  # noqa: E402
import web_surface  # noqa: E402

_ENGINE_MODULES = (
    _core_paths,
    _core_constants,
    _core_catalog,
    _core_modes,
    _core_routing,
    _core_instruments,
    _core_study_init,
    _chain_schema,
    _chain_nodes,
    _chain_render,
    _chain_editor,
    _chain_context_export,
    _chain_economics,
    _chain_psm,
    _market_dynamic_market,
    _market_dynamic_market_derive,
    _market_dynamic_market_render,
    _portfolio_product_portfolio,
    _portfolio_product_portfolio_render,
    _evidence_store,
    _evidence_ingest,
    _evidence_qualification,
    _collection_field_notes,
    _collection_policies,
    _collection_platform_fit,
    _collection_storage,
    _collection_queue_store,
    _collection_cdp_transport,
    _collection_cdp_extractors,
    _collection_browser_bridge,
    _collection_cdp_capture,
    _collection_public_collectors,
    _collection_collectors,
    _collection_queue,
    _analysis_corpus,
    _analysis_answer,
    _analysis_boundary,
    _delivery_projections,
    _delivery_decision_view,
    _delivery_plan_narrative,
    _delivery_plan_view,
    _delivery_analysis_view,
    _delivery_gates,
    _commands_engine_cmds,
)

_core_compat.install_patch_sync(
    globals(),
    _ENGINE_MODULES,
    extra_exports={
        "shutil": shutil,
        "subprocess": subprocess,
        "time": time,
        "study_context": study_context,
        "external_bridge": external_bridge,
        "delivery_projection": delivery_projection,
        "needs_delivery": needs_delivery,
        "role_catalog": role_catalog,
        "web_surface": web_surface,
    },
)
