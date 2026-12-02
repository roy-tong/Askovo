from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "skills/askovo/scripts/askovo.py"


def run_cli(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CLI), *argv],
                          text=True, capture_output=True)


class CorpusReconciliationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.study = self.root / "study"
        created = run_cli("init", str(self.study), "--study-id", "reconcile",
                          "--title", "多源语料对账", "--decision", "能否把 leads 与评测会话当成需求证据")
        self.assertEqual(0, created.returncode, created.stderr)

    def write_csv(self, name: str, rows: list[tuple[str, str]], url_prefix: str) -> Path:
        path = self.root / name
        lines = ["record_id,text,source_url"]
        for record_id, text in rows:
            lines.append(f'{record_id},"{text}",{url_prefix}/{record_id}')
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def import_csv(self, path: Path, family: str, *extra: str) -> dict:
        done = run_cli("import", str(self.study), str(path),
                       "--source-family", family, *extra)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def signals(self) -> dict:
        done = run_cli("signals", str(self.study))
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def test_mixed_units_are_kept_separate_and_leads_do_not_count_as_demand(self) -> None:
        self.import_csv(self.write_csv(
            "leads.csv", [(f"L{i}", f"Lead {i} downloaded the report") for i in range(5)],
            "https://example.com/lead"), "leads")
        self.import_csv(self.write_csv(
            "evals.csv", [(f"E{i}", f"Evaluation session {i} failed step three") for i in range(4)],
            "https://eval.example.com"), "evaluation")
        self.import_csv(self.write_csv(
            "forum.csv", [(f"D{i}", f"User discussion {i}: reconciling invoices is painful")
                          for i in range(3)],
            "https://forum.example.com"), "forum")

        payload = self.signals()
        reconciliation = payload["corpus_reconciliation"]
        self.assertFalse(reconciliation["merge_allowed"])
        self.assertEqual("keep_separate", reconciliation["decision"])
        self.assertEqual(["forum"], reconciliation["demand_facing_units"])
        self.assertEqual(["evaluation", "leads"], reconciliation["non_demand_units"])
        self.assertEqual(9, reconciliation["excluded_non_demand_records"])
        self.assertEqual({"forum": 3}, reconciliation["demand_evidence_by_unit"])
        self.assertFalse(payload["chain_readiness"]["problem_E1_E2_is_demand_evidence"])
        self.assertEqual(3, payload["chain_readiness"]["demand_by_observation_unit"]["forum"]["problem_E1_E2"])

    def test_explicit_demand_facing_override_is_respected(self) -> None:
        self.import_csv(self.write_csv(
            "leads.csv", [(f"L{i}", f"Prospect {i} described the same billing pain")
                          for i in range(2)],
            "https://example.com/lead"), "leads", "--demand-facing")
        payload = self.signals()
        reconciliation = payload["corpus_reconciliation"]
        self.assertTrue(reconciliation["merge_allowed"])
        self.assertEqual("single_unit", reconciliation["decision"])
        self.assertEqual(["leads"], reconciliation["demand_facing_units"])
        self.assertEqual({"leads": 2}, reconciliation["demand_evidence_by_unit"])

    def test_analyze_writes_the_reconciliation_section(self) -> None:
        self.import_csv(self.write_csv(
            "leads.csv", [("L1", "Lead downloaded the report")], "https://example.com/lead"),
            "leads")
        self.import_csv(self.write_csv(
            "forum.csv", [("D1", "User discussion: invoices are painful")],
            "https://forum.example.com"), "forum")
        done = run_cli("analyze", str(self.study))
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        markdown = (self.study / "04-findings/analysis.md").read_text(encoding="utf-8")
        self.assertIn("观察单元对账", markdown)
        self.assertIn("keep_separate", markdown)
        analysis = json.loads((self.study / "04-findings/analysis.json").read_text(encoding="utf-8"))
        self.assertFalse(analysis["corpus_reconciliation"]["merge_allowed"])

    def test_single_demand_unit_is_not_treated_as_a_population(self) -> None:
        self.import_csv(self.write_csv(
            "forum.csv", [("D1", "User discussion: invoices are painful")],
            "https://forum.example.com"), "forum")
        payload = self.signals()
        self.assertTrue(payload["corpus_reconciliation"]["merge_allowed"])
        self.assertEqual("single_unit", payload["corpus_reconciliation"]["decision"])
        self.assertIn("记录数仍不等于用户数", payload["corpus_reconciliation"]["reason"])


if __name__ == "__main__":
    unittest.main()
