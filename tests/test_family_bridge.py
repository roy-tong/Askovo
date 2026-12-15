"""Unit tests for Askovo's OVO family bridge (OVO-01/03/04/06 & VER-01) and CLI ``next``."""
from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from askovo.commands.intel_cmds import next_step_for_study
from askovo.commands.main import main as cli_main
from askovo.delivery import family_bridge as fb
from askovo.market.continuous_intel import ingest_snapshot, init_intel_tracker
from skills.askovo.scripts import mcp_profile

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample-study"


class FamilyBridgeTests(unittest.TestCase):
    def test_task_interface_verbs_and_next_alias(self) -> None:
        manifest = fb.build_askovo_task_manifest()
        self.assertEqual("ovo.task-interface/1", manifest["schema"])
        self.assertEqual(list(fb.CANONICAL_VERBS), manifest["canonical_verbs"])
        self.assertEqual("advance", manifest["aliases"]["next"])

        for verb in fb.CANONICAL_VERBS:
            binding = fb.resolve_task_verb(verb)
            self.assertEqual("askovo", binding["product"])
            self.assertEqual(verb, binding["verb"])
            self.assertTrue(binding["cli"])
            self.assertTrue(binding["mcp"])

        next_binding = fb.resolve_task_verb("next")
        self.assertEqual("advance", next_binding["verb"])
        self.assertEqual("next", next_binding["alias"])

        env = fb.normalize_askovo_task_call("next", {"task_id": "study-01"})
        self.assertEqual("advance", env["verb"])
        self.assertEqual("next", env["alias"])
        self.assertEqual("PASS", env["verdict"])

    def test_risk_policy_and_business_view(self) -> None:
        self.assertEqual("low", fb.classify_askovo_risk("internal_deck"))
        self.assertEqual("standard", fb.classify_askovo_risk("research_brief"))
        self.assertEqual("elevated", fb.classify_askovo_risk("research_brief", external_write=True))
        self.assertEqual("high", fb.classify_askovo_risk("research_brief", financial=True))

        blocked = fb.evaluate_askovo_risk_gate(
            "standard",
            [{"check_id": "evidence", "verdict": "PASS"}],
            has_confirmation=False,
        )
        self.assertFalse(blocked["allowed"])
        self.assertEqual("BLOCKED", blocked["verdict"])

        allowed = fb.evaluate_askovo_risk_gate(
            "standard",
            [{"check_id": "evidence", "verdict": "PASS"}],
            has_confirmation=True,
        )
        self.assertTrue(allowed["allowed"])
        self.assertEqual("PASS", allowed["verdict"])

        view = fb.project_askovo_business_view({
            "task_id": "T-01", "status": "completed",
            "outcome_summary": "研究已完成并形成决策建议", "deliverables": ["决策简报"],
        })
        self.assertEqual("ovo.business-view/1", view["schema"])
        self.assertEqual("askovo", view["product"])
        md = fb.render_askovo_business_markdown(view)
        self.assertIn("决策简报", md)

    def test_execution_usage_record_matches_verovo_contract(self) -> None:
        rec = fb.build_execution_usage_record(
            task_id="study-01", run_id="run-01", step_id="execution-verify",
            capability_id="askovo.execution_verify", wall_seconds=1.25,
            tokens_in=100, tokens_out=40,
        )
        self.assertEqual("ovo.execution-usage/1", rec["schema"])
        self.assertEqual("askovo", rec["product"])
        self.assertFalse(rec["financialized"])
        self.assertEqual(1.25, rec["resources"]["wall_seconds"])
        self.assertEqual(1, rec["attempts"]["count"])
        self.assertEqual("succeeded", rec["outcome"]["status"])
        self.assertEqual("unreviewed", rec["outcome"]["acceptance_state"])

    def test_fail_soft_standalone_mode_without_ovo_acceptance(self) -> None:
        with mock.patch.object(fb, "_load_ovo_module", return_value=None):
            self.assertFalse(fb.has_ovo_acceptance())
            self.assertEqual("FAIL", fb.aggregate_verdict(errors=1))
            self.assertEqual("UNPROVEN", fb.aggregate_verdict(unchecked=1))
            self.assertEqual("PASS_WITH_GAP", fb.aggregate_verdict(warnings=1))
            self.assertEqual("PASS", fb.aggregate_verdict())

            self.assertEqual("advance", fb.resolve_task_verb("next")["verb"])
            env = fb.normalize_askovo_task_call("delegate", {"goal": "Validate pricing"})
            self.assertEqual("ovo.task-interface/1", env["schema"])

            gate = fb.evaluate_askovo_risk_gate("elevated", [{"check_id": "c1", "verdict": "PASS"}])
            self.assertFalse(gate["allowed"])

            view = fb.project_askovo_business_view({"task_id": "t1", "status": "running", "summary": "进行中"})
            self.assertEqual("ovo.business-view/1", view["schema"])
            self.assertIn("Askovo", fb.render_askovo_business_markdown(view))

            sched = fb.create_managed_schedule(
                "intel:t1", 3600, authorization_expires_at="2026-12-16T00:00:00Z", now="2026-12-15T00:00:00Z",
            )
            due_ok = fb.evaluate_managed_schedule_due(sched, now="2026-12-15T10:00:00Z")
            self.assertTrue(due_ok["due"])
            due_exp = fb.evaluate_managed_schedule_due(sched, now="2026-12-17T00:00:00Z")
            self.assertFalse(due_exp["due"])
            self.assertEqual("EXPIRED", due_exp["verdict"])
            self.assertTrue(sched["paused"])

    def test_cli_next_and_mcp_task_profile_budget(self) -> None:
        self.assertLessEqual(len(mcp_profile.TASK_TOOL_NAMES), 10)

        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "empty"
            empty.mkdir()
            step0 = next_step_for_study(empty)
            self.assertEqual("delegate", step0["canonical_verb"])

            study = Path(tmp) / "study"
            shutil.copytree(SAMPLE, study)
            step1 = next_step_for_study(study)
            self.assertEqual("review", step1["canonical_verb"])

            init_intel_tracker(study, "Watch", now="2026-12-15T00:00:00Z")
            ingest_snapshot(study, {"competitor_moves": [{"entity": "X", "summary": "New entrant", "stance": "contradicts"}]},
                            observed_at="2026-12-15T01:00:00Z")
            step2 = next_step_for_study(study)
            self.assertEqual("needs_decision", step2["status"])
            self.assertIn("askovo intel status", step2["recommended_command"])

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["next", str(study), "--format", "json"])
            self.assertEqual(0, rc)
            self.assertEqual("askovo.next-step/1", json.loads(buf.getvalue())["schema"])


if __name__ == "__main__":
    unittest.main()
