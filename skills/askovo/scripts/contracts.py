"""C-01 four-contract projections for Askovo."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Sequence


def _askovo_version() -> str:
    version_file = Path(__file__).resolve().parents[3] / "VERSION"
    if version_file.is_file():
        return version_file.read_text(encoding="utf-8").strip()
    return "2.37.0"


def export_c01_bundle(
    *,
    task_id: str,
    study_id: str,
    question: str = "Product decision research",
    status: str = "completed",
    completed: Sequence[str] = (),
    observations: Sequence[str] = (),
    evidence_refs: Sequence[str] = (),
    authorization_ref: str = "",
    business_owner_id: str = "owner-unassigned",
    workspace_id: str = "askovo-workspace",
) -> Dict[str, Dict[str, Any]]:
    """Build Askovo's four C-01 projections using shared ``ovo_acceptance.adapters``."""
    from ovo_acceptance import adapters

    task_result = {
        "schema": "ovo.task-result/1",
        "task_id": str(task_id or f"askovo:{study_id}"),
        "product": "askovo",
        "status": str(status or "completed"),
        "completed": list(completed) or [f"askovo study {study_id} decision brief prepared"],
        "observations": list(observations) or ["seven-node product-reasoning chain checked"],
        "evidence_refs": list(evidence_refs) or [f"{study_id}/04-findings/product-reasoning.json"],
        "missing_conditions": [],
        "next_actions": [],
        "user_decision_required": str(status or "completed") == "needs_decision",
        "resume_ref": f"askovo:study:{study_id}",
    }
    delegated_task = adapters.delegated_task_record(
        task_id=task_result["task_id"],
        product="askovo",
        goal_type="product_decision_research",
        goal_ref=question,
        workspace_id=workspace_id,
        requested_artifacts=["decision_brief", "product_reasoning", "proof_bundle"],
        business_owner_id=business_owner_id,
        authorization_ref=authorization_ref,
        state="delivered" if status == "completed" else "running",
    )
    result_receipt = adapters.receipt_from_task_result(
        task_result,
        origin_version=_askovo_version(),
        subject_id=study_id,
        source_ref=f"{study_id}/04-findings/product-reasoning.json",
        workspace_id=workspace_id,
    )
    service_capability = adapters.capability_descriptor("askovo")
    return {
        "task_result": task_result,
        "delegated_task": delegated_task,
        "result_receipt": result_receipt,
        "service_capability": service_capability,
    }


__all__ = ["export_c01_bundle"]
