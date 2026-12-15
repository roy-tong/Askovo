"""Unit tests for ASK-02 continuous product & market intelligence tracking."""
from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from askovo.commands.main import main as cli_main
from askovo.market.continuous_intel import (
    SCHEMA,
    SNAPSHOT_SCHEMA,
    SNAPSHOTS_RELATIVE,
    STATE_RELATIVE,
    evaluate_intel_due,
    ingest_snapshot,
    init_intel_tracker,
    intel_status,
)
from skills.askovo.scripts import askovo_mcp

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample-study"


class ContinuousIntelTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.study = Path(tmp.name) / "study"
        shutil.copytree(SAMPLE, self.study)

    def test_init_ingest_diff_conflicts_and_status(self) -> None:
        uninit = intel_status(self.study)
        self.assertFalse(uninit["initialized"])
        self.assertEqual("UNPROVEN", uninit["verdict"])

        reasoning_before = (self.study / "04-findings" / "product-reasoning.json").read_text(encoding="utf-8")

        state = init_intel_tracker(
            self.study,
            "Mobile pet camera market",
            competitors=[{"name": "PetCamPro", "positioning": "Fixed HD camera"}],
            pricing_signals=[{"entity": "PetCamPro", "plan": "Pro", "price": 29.0, "unit": "USD/month"}],
            demand_signals=[{"topic": "blind-spot check", "direction": "rising"}],
            interval_seconds=3600,
            authorization_id="auth-intel-01",
            authorization_expires_at="2026-12-20T00:00:00Z",
            now="2026-12-15T00:00:00Z",
        )
        self.assertEqual(SCHEMA, state["schema"])
        self.assertEqual("ovo.managed-schedule/1", state["schedule"]["schema"])
        self.assertTrue((self.study / STATE_RELATIVE).is_file())

        snap = ingest_snapshot(
            self.study,
            {
                "competitors": [
                    {"name": "PetCamPro", "positioning": "Mobile camera with physical shutter"},
                    {"name": "RovePet", "positioning": "Low-cost roaming pet camera"},
                ],
                "pricing_signals": [
                    {"entity": "PetCamPro", "plan": "Pro", "price": 19.0, "unit": "USD/month"},
                ],
                "demand_signals": [
                    {"topic": "blind-spot check", "direction": "falling",
                     "summary": "Privacy rejection persists in indoor home camera threads"},
                ],
                "counter_evidence": [
                    {"conflicts_with": "study.hypotheses.H1.falsified_if",
                     "summary": "Household members still reject roaming cameras even with physical shutter"},
                ],
                "source_refs": ["https://example.com/petcam-pricing"],
            },
            observed_at="2026-12-15T06:00:00Z",
        )
        self.assertEqual(SNAPSHOT_SCHEMA, snap["schema"])
        self.assertTrue(snap["material_change"])
        self.assertTrue(snap["needs_re_review"])
        self.assertEqual(2, len(snap["diff"]["competitor_moves"]))
        self.assertEqual(-10.0, snap["diff"]["pricing_changes"][0]["price_delta"])
        self.assertTrue(snap["diff"]["demand_shifts"][0]["direction_flipped"])
        self.assertGreaterEqual(len(snap["conflicts"]), 2)
        self.assertTrue(any(r["action"] == "re_open_decision_gate" for r in snap["recommendations"]))
        self.assertTrue((self.study / SNAPSHOTS_RELATIVE).is_file())

        # Canonical product-reasoning.json is never mutated
        reasoning_after = (self.study / "04-findings" / "product-reasoning.json").read_text(encoding="utf-8")
        self.assertEqual(reasoning_before, reasoning_after)

        st = intel_status(self.study, now="2026-12-15T07:00:00Z")
        self.assertTrue(st["initialized"])
        self.assertEqual(1, st["snapshot_count"])
        self.assertTrue(st["needs_re_review"])
        self.assertEqual("ovo.business-view/1", st["business_view"]["schema"])
        self.assertGreaterEqual(st["changes_summary"]["conflicts"], 2)

    def test_evaluate_intel_due_fails_closed_on_expiry_and_revocation(self) -> None:
        init_intel_tracker(
            self.study, "Pricing watch",
            interval_seconds=3600,
            authorization_id="auth-exp-01",
            authorization_expires_at="2026-12-16T00:00:00Z",
            now="2026-12-15T00:00:00Z",
        )
        ok = evaluate_intel_due(self.study, now="2026-12-15T12:00:00Z")
        self.assertTrue(ok["due"])
        self.assertEqual("PASS", ok["verdict"])
        self.assertFalse(ok["escalation_required"])

        expired = evaluate_intel_due(self.study, now="2026-12-17T00:00:00Z")
        self.assertFalse(expired["due"])
        self.assertEqual("EXPIRED", expired["verdict"])
        self.assertTrue(expired["paused"])
        self.assertTrue(expired["escalation_required"])
        self.assertEqual("authorization_expired", expired["blocked_reason_code"])

        # Re-init and verify explicit revocation pauses fail-closed
        init_intel_tracker(self.study, "Revocation test", interval_seconds=3600, now="2026-12-15T00:00:00Z")
        revoked = evaluate_intel_due(self.study, now="2026-12-15T02:00:00Z", authorization_revoked=True)
        self.assertFalse(revoked["due"])
        self.assertEqual("BLOCKED", revoked["verdict"])
        self.assertTrue(revoked["paused"])
        self.assertEqual("authorization_revoked", revoked["blocked_reason_code"])

    def test_cli_intel_lifecycle_and_mcp_audit(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main([
                "intel", "init", str(self.study), "--subject", "Competitor pricing",
                "--competitor", "Alpha", "--interval-seconds", "3600",
                "--authorization-id", "auth-cli-1", "--authorization-expires-at", "2026-12-20T00:00:00Z",
                "--now", "2026-12-15T00:00:00Z",
            ])
        self.assertEqual(0, rc)
        self.assertEqual(SCHEMA, json.loads(buf.getvalue())["schema"])

        obs = json.dumps({"competitor_moves": [{"entity": "Alpha", "summary": "Launched free tier", "stance": "contradicts"}]})
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = cli_main(["intel", "ingest", str(self.study), "--observations-json", obs, "--observed-at", "2026-12-15T02:00:00Z"])
        self.assertEqual(0, rc2)
        self.assertTrue(json.loads(buf2.getvalue())["needs_re_review"])

        buf3 = io.StringIO()
        with redirect_stdout(buf3):
            rc3 = cli_main(["intel", "status", str(self.study), "--format", "md", "--now", "2026-12-15T03:00:00Z"])
        self.assertEqual(0, rc3)
        self.assertIn("Askovo 需求研究", buf3.getvalue())

        buf4 = io.StringIO()
        with redirect_stdout(buf4):
            rc4 = cli_main(["intel", "due", str(self.study), "--now", "2026-12-25T00:00:00Z"])
        self.assertEqual(1, rc4)
        self.assertEqual("EXPIRED", json.loads(buf4.getvalue())["verdict"])

        mcp_res = askovo_mcp._run_tool("askovo_audit", {"study_dir": str(self.study), "intel_status": True})
        self.assertEqual(0, mcp_res["exit_code"])
        self.assertTrue(mcp_res["result"]["product_intel"]["initialized"])


if __name__ == "__main__":
    unittest.main()
