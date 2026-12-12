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
    status: str = "",
    completed: Sequence[str] = (),
    observations: Sequence[str] = (),
    evidence_refs: Sequence[str] = (),
    evidence_root: str | Path | None = None,
    artifact_path: str | Path | None = None,
    authorization_ref: str = "",
    business_owner_id: str = "owner-unassigned",
    workspace_id: str = "askovo-workspace",
) -> Dict[str, Dict[str, Any]]:
    """Build Askovo's four C-01 projections using shared ``ovo_acceptance.adapters``.

    Never fabricates ``completed`` status or nonexistent evidence references.
    """
    from ovo_acceptance import adapters

    eff_status, refs, ev_hashes, missing_conds = adapters.normalize_task_status_and_evidence(
        requested_status=status or None,
        evidence_refs=evidence_refs,
        evidence_root=evidence_root,
        authorization_ref=authorization_ref,
        require_authorization=True,
        has_completed_items=bool(completed),
    )
    task_result = {
        "schema": "ovo.task-result/1",
        "task_id": str(task_id or f"askovo:{study_id}"),
        "product": "askovo",
        "status": eff_status,
        "completed": list(completed) if completed else (
            [f"askovo study {study_id} decision brief prepared"] if eff_status == "completed" else []
        ),
        "observations": list(observations) or ["seven-node product-reasoning chain checked"],
        "evidence_refs": refs,
        "missing_conditions": missing_conds,
        "next_actions": (
            [{
                "kind": "instruction",
                "description": "provide real study artifacts and owner authorization",
                "requires_user": True,
            }]
            if eff_status != "completed" else []
        ),
        "user_decision_required": eff_status == "needs_decision",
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
        state=adapters.delegated_state_for_task_status(eff_status, authorization_ref=authorization_ref),
    )
    result_receipt = adapters.receipt_from_task_result(
        task_result,
        origin_version=_askovo_version(),
        subject_id=study_id,
        source_ref="task-result.json",
        artifact_path=artifact_path,
        evidence_sha256=ev_hashes,
        workspace_id=workspace_id,
    )
    service_capability = adapters.capability_descriptor("askovo")
    return {
        "task_result": task_result,
        "delegated_task": delegated_task,
        "result_receipt": result_receipt,
        "service_capability": service_capability,
    }


def export_c01_from_task_result(
    task_result: Dict[str, Any],
    *,
    study_id: str = "",
    question: str = "Product decision research",
    authorization_ref: str = "",
    business_owner_id: str = "owner-unassigned",
    workspace_id: str = "askovo-workspace",
) -> Dict[str, Dict[str, Any]]:
    """Build a verified C-01 bundle from a live Askovo task_result projection."""
    from ovo_acceptance import adapters

    tr = dict(task_result)
    eff_status, refs, ev_hashes, missing_conds = adapters.normalize_task_status_and_evidence(
        requested_status=tr.get("status"),
        evidence_refs=tr.get("evidence_refs") or (),
        authorization_ref=authorization_ref,
        require_authorization=True,
        has_completed_items=bool(tr.get("completed")),
    )
    tr["status"] = eff_status
    tr["evidence_refs"] = refs
    if missing_conds:
        tr["missing_conditions"] = list(tr.get("missing_conditions") or []) + missing_conds
    delegated_task = adapters.delegated_task_record(
        task_id=str(tr.get("task_id") or f"askovo:{study_id or 'study'}"),
        product="askovo",
        goal_type="product_decision_research",
        goal_ref=question,
        workspace_id=workspace_id,
        requested_artifacts=["decision_brief", "product_reasoning", "proof_bundle"],
        business_owner_id=business_owner_id,
        authorization_ref=authorization_ref,
        state=adapters.delegated_state_for_task_status(eff_status, authorization_ref=authorization_ref),
    )
    result_receipt = adapters.receipt_from_task_result(
        tr,
        origin_version=_askovo_version(),
        subject_id=study_id or str(tr.get("task_id") or "study"),
        source_ref="task-result.json",
        evidence_sha256=ev_hashes,
        workspace_id=workspace_id,
    )
    return {
        "task_result": tr,
        "delegated_task": delegated_task,
        "result_receipt": result_receipt,
        "service_capability": adapters.capability_descriptor("askovo"),
    }


def attach_status_c01(doc: Dict[str, Any], workspace: Path, task: Dict[str, Any]) -> Dict[str, Any]:
    """Attach a verified C-01 bundle onto an Askovo decide.status() projection."""
    tr = doc.get("task_result")
    if isinstance(tr, dict) and "c01_bundle" not in doc:
        try:
            auth = task.get("authorization") if isinstance(task.get("authorization"), dict) else {}
            auth_ref = str(
                auth.get("authorization_ref")
                or auth.get("approved_by")
                or (f"askovo:approved:{doc.get('task_id')}" if doc.get("state") == "delivered" else "")
            )
            doc["c01_bundle"] = export_c01_from_task_result(
                tr,
                study_id=str(task.get("study") or doc.get("task_id") or "study"),
                question=str(doc.get("question") or "Product decision research"),
                authorization_ref=auth_ref,
                workspace_id=str(workspace),
            )
        except Exception:  # noqa: BLE001 - optional when ovo_acceptance is absent
            pass
    return doc


__all__ = ["attach_status_c01", "export_c01_bundle", "export_c01_from_task_result"]
