"""Unit tests for ASK-01 research execution capability verification."""
from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from askovo.analysis import execution_metrics as em
from askovo.analysis.execution_metrics import SCHEMA, evaluate_study_execution
from askovo.commands.main import main as cli_main
from skills.askovo.scripts import askovo_mcp

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample-study"
FULLSTACK = ROOT / "examples" / "sample-study-fullstack"
DYNAMIC = ROOT / "examples" / "dynamic-market-sample"


class ExecutionMetricsTests(unittest.TestCase):
    def test_bundled_example_studies(self) -> None:
        for path in (SAMPLE, FULLSTACK):
            res = evaluate_study_execution(path)
            self.assertEqual(SCHEMA, res["schema"])
            self.assertEqual("PASS_WITH_GAP", res["verdict"])
            self.assertTrue(res["is_synthetic_fixture"])
            metrics = res["metrics"]
            self.assertEqual(1.0, metrics["novel_insight_rate"]["rate"])
            self.assertEqual(7, metrics["novel_insight_rate"]["validated_claim_count"])
            self.assertEqual(1.0, metrics["key_hypothesis_validation_rate"]["rate"])
            self.assertEqual(1, metrics["key_hypothesis_validation_rate"]["validated"])
            self.assertEqual(0, metrics["key_hypothesis_validation_rate"]["falsified"])
            self.assertAlmostEqual(2 / 7, metrics["counter_evidence_discovery_rate"]["rate"], places=4)
            self.assertTrue(metrics["decision_contribution"]["has_actionable_decision"])
            self.assertEqual("uncollected", metrics["human_minutes_per_decision"]["status"])
            self.assertIsNone(metrics["human_minutes_per_decision"]["value"])
            self.assertEqual("ovo.business-view/1", res["business_view"]["schema"])

        dyn = evaluate_study_execution(DYNAMIC)
        self.assertEqual("UNPROVEN", dyn["verdict"])
        self.assertEqual(1, dyn["metrics"]["key_hypothesis_validation_rate"]["unproven"])
        self.assertEqual("uncollected", dyn["metrics"]["human_minutes_per_decision"]["status"])

    def test_complete_production_like_study_passes_with_measured_effort_and_followups(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "prod-study"
            (root / "03-evidence").mkdir(parents=True)
            (root / "02-data").mkdir(parents=True)
            (root / "04-findings" / "decision-records").mkdir(parents=True)
            (root / "04-findings" / "deltas").mkdir(parents=True)

            # `askovo init` writes a route for every study; a production-like
            # fixture carries the methods chosen for its question (ASK-176).
            (root / "route.json").write_text(json.dumps({
                "schema": "askovo.route/1", "selected_methods": [{"id": "pricing_sensitivity"}],
            }), encoding="utf-8")
            (root / "study.json").write_text(json.dumps({
                "study_id": "prod-pricing-study-2026",
                "title": "Enterprise workflow pricing study",
                "decision": {"question": "Should we launch usage-based billing for SMB teams?"},
                "hypotheses": [
                    {"id": "H1", "statement": "SMB teams prefer usage-based pricing over seat tiers",
                     "falsified_if": "Over 40% reject unpredictable invoices", "status": "falsified"},
                    {"id": "H2", "statement": "Predictable team bundles reduce churn in renewal cycles",
                     "falsified_if": "Renewal rate stays flat in pilot", "status": "validated"},
                ],
            }), encoding="utf-8")

            evidence = [
                {"record_id": "E1", "evidence_level": "E2", "source_family": "interview", "source_ref": "int-01"},
                {"record_id": "E2", "evidence_level": "E4+", "source_family": "pilot", "source_ref": "pilot-02"},
                {"record_id": "E3", "evidence_level": "E4-", "source_family": "interview", "source_ref": "int-03",
                 "stance": "contradicts"},
            ]
            (root / "03-evidence" / "evidence.jsonl").write_text(
                "\n".join(json.dumps(r) for r in evidence) + "\n", encoding="utf-8",
            )

            (root / "04-findings" / "product-reasoning.json").write_text(json.dumps({
                "chains": [{
                    "id": "PR01", "status": "decided", "counter_evidence_ids": ["E3"],
                    "human_review": {"status": "approved", "reviewer": "pm-lead"},
                    "nodes": {
                        "pain": {"status": "validated", "evidence_ids": ["E1"],
                                 "statement": "Unpredictable invoice spikes trigger finance freezes"},
                        "business": {"status": "validated", "evidence_ids": ["E2"],
                                     "statement": "SMB teams prefer usage-based pricing over seat tiers",
                                     "gate": {"decision": "Pivot to capped team bundles"}},
                    },
                }],
            }), encoding="utf-8")

            (root / "04-findings" / "decision-records" / "dr-01.json").write_text(json.dumps({
                "record_id": "DR-01", "decision": "Pivot from metered billing to capped team bundles",
                "action_type": "pivot", "invalidated_hypotheses": ["H1"],
            }), encoding="utf-8")
            (root / "04-findings" / "deltas" / "d-01.json").write_text(json.dumps({
                "delta_id": "DELTA-01", "invalidated_hypotheses": ["H1"],
            }), encoding="utf-8")
            (root / "04-findings" / "decision-followups.jsonl").write_text(
                json.dumps({"decision_id": "DR-01", "choice_state": "accepted", "delivery_state": "shipped"}) + "\n",
                encoding="utf-8",
            )
            (root / "02-data" / "verify-log.jsonl").write_text(
                json.dumps({"ts": "2026-12-15T10:00:00", "task": "review", "minutes": 45}) + "\n",
                encoding="utf-8",
            )

            res = evaluate_study_execution(root)
            self.assertEqual("PASS", res["verdict"])
            self.assertFalse(res["is_synthetic_fixture"])
            # One claim is novel, one restates H1 verbatim -> 0.5 novel insight rate
            self.assertEqual(0.5, res["metrics"]["novel_insight_rate"]["rate"])
            self.assertEqual(1, res["metrics"]["novel_insight_rate"]["restated_assumption_count"])
            self.assertEqual(1, res["metrics"]["key_hypothesis_validation_rate"]["validated"])
            self.assertEqual(1, res["metrics"]["key_hypothesis_validation_rate"]["falsified"])
            self.assertEqual(0, res["metrics"]["key_hypothesis_validation_rate"]["unproven"])
            self.assertAlmostEqual(1 / 3, res["metrics"]["counter_evidence_discovery_rate"]["rate"], places=4)
            self.assertIn("pivot", res["metrics"]["decision_contribution"]["action_types"])
            self.assertIn("invalidated_hypothesis", res["metrics"]["decision_contribution"]["action_types"])
            self.assertEqual(1, res["metrics"]["decision_contribution"]["adopted_count"])
            self.assertEqual("measured", res["metrics"]["human_minutes_per_decision"]["status"])
            self.assertEqual(15.0, res["metrics"]["human_minutes_per_decision"]["value"])

    def test_missing_study_contract_fails_honestly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = evaluate_study_execution(tmp)
            self.assertEqual("FAIL", res["verdict"])
            self.assertEqual("ovo.business-view/1", res["business_view"]["schema"])

    def test_cli_and_mcp_audit_integration(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["execution-verify", str(SAMPLE), "--format", "json"])
        self.assertEqual(0, rc)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(SCHEMA, parsed["schema"])

        md_buf = io.StringIO()
        with redirect_stdout(md_buf):
            rc_md = cli_main(["execution-verify", str(SAMPLE), "--format", "md"])
        self.assertEqual(0, rc_md)
        self.assertIn("Askovo 需求研究", md_buf.getvalue())

        with tempfile.TemporaryDirectory() as tmp:
            study = Path(tmp) / "study"
            shutil.copytree(SAMPLE, study)
            mcp_res = askovo_mcp._run_tool("askovo_audit", {"study_dir": str(study), "execution_verify": True})
            self.assertEqual(0, mcp_res["exit_code"])
            self.assertEqual(SCHEMA, mcp_res["result"]["execution_verification"]["schema"])



    def test_chinese_paraphrase_counts_as_restated_but_semantic_novelty_stays_unchecked(self) -> None:
        from askovo.analysis import execution_metrics as em

        self.assertGreaterEqual(em._jaccard("智能体会先重试外部工具再报告失败", "AI 代理会先重试外部工具再报告失败"), 0.5)
        novel = em._compute_novel_insight_rate(
            {"decision": {"question": "智能体会先重试外部工具再报告失败"}},
            {"chains": [{"nodes": {"pain": {"status": "validated", "statement": "AI 代理会先重试外部工具再报告失败",
                                            "evidence_ids": ["E1"]}}}]},
            [], {"E1": {"evidence_level": "E2", "source_family": "interview", "source_ref": "interview-01"}},
        )
        self.assertEqual(1, novel["restated_assumption_count"])
        self.assertEqual(0, novel["novel_count"])
        self.assertEqual("UNCHECKED", novel["semantic_novelty"]["status"])
        self.assertEqual(em.NOVELTY_METHOD, novel["method"])
        # A different claim about the same topic is not a restatement.
        distinct = em._compute_novel_insight_rate(
            {"decision": {"question": "智能体会先重试外部工具再报告失败"}},
            {"chains": [{"nodes": {"pain": {"status": "validated", "statement": "工具超时后放弃执行与重试次数正相关",
                                            "evidence_ids": ["E1"]}}}]},
            [], {"E1": {"evidence_level": "E2", "source_family": "interview", "source_ref": "interview-01"}},
        )
        self.assertEqual(0, distinct["restated_assumption_count"])
        self.assertEqual(1, distinct["novel_count"])

    def test_empty_claim_and_metadata_only_evidence_do_not_count_as_novelty(self) -> None:
        empty = em._compute_novel_insight_rate(
            {}, {"chains": [{"nodes": {"pain": {
                "statement": "", "status": "validated", "evidence_ids": ["E1"],
            }}}]}, [], {"E1": {"source_type": "secondary"}},
        )
        self.assertIsNone(empty["rate"])
        self.assertEqual(0, empty["validated_claim_count"])

        unsupported = em._compute_novel_insight_rate(
            {}, {"chains": [{"nodes": {"pain": {
                "statement": "A substantive but unsupported statement", "status": "validated", "evidence_ids": ["E1"],
            }}}]}, [], {"E1": {"source_type": "secondary"}},
        )
        self.assertEqual(0.0, unsupported["rate"])
        self.assertEqual(0, unsupported["evidence_backed_count"])

    def test_skipped_records_are_reported_and_lower_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "evidence.jsonl"
            path.write_text('{"record_id": "E1"}\nnot json\n[1, 2]\n{"record_id": "E2"}\n', encoding="utf-8")
            skipped = []
            rows = em._read_jsonl(path, skipped=skipped)
        self.assertEqual(["E1", "E2"], [r["record_id"] for r in rows])
        self.assertEqual([2, 3], [s["line"] for s in skipped])

    def test_change_tracking_separates_new_information_from_changed_conclusions(self) -> None:
        decisions = em._compute_decision_contribution({}, [], [], [
            {"delta_id": "d1", "new_evidence_ids": ["E9"]},
            {"delta_id": "d2", "decision_update": "Switch to seat tiers"},
            {"delta_id": "d3", "invalidated_hypotheses": ["H1"]},
        ])
        self.assertEqual({"conclusion_changed": 1, "hypothesis_invalidated": 1, "new_information": 1},
                         decisions["change_tracking"])

    def test_invalidated_hypothesis_enters_needs_review(self) -> None:
        hyp = em._compute_hypothesis_validation(
            {"hypotheses": [{"id": "H1", "statement": "a", "falsified_if": "x", "status": "validated"}]},
            {}, [], [], [{"invalidated_hypotheses": ["H1"]}], {},
        )
        self.assertEqual(["H1"], hyp["needs_review"])


if __name__ == "__main__":
    unittest.main()
