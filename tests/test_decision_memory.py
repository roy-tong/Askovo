"""ASK-171: decision memory answers why a decision was made without inventing a reason."""
import json
import tempfile
import unittest
from pathlib import Path

from askovo.analysis.decision_memory import decision_memory
from askovo.commands.main import main as cli_main


def _study(root: Path) -> None:
    (root / "03-evidence").mkdir(parents=True)
    (root / "04-findings" / "decision-records").mkdir(parents=True)
    (root / "04-findings" / "deltas").mkdir(parents=True)
    (root / "study.json").write_text(json.dumps({
        "study_id": "mem-1",
        "hypotheses": [{"id": "H1", "statement": "SMB teams prefer usage-based pricing"}],
    }), encoding="utf-8")
    (root / "03-evidence" / "evidence.jsonl").write_text(
        json.dumps({"record_id": "E1", "evidence_level": "E2", "source_family": "interview", "statement": "12 of 20 SMB buyers asked for metered billing"}) + "\n"
        + json.dumps({"record_id": "E2", "evidence_level": "E4", "source_family": "pilot", "statement": "Pilot churn fell 6pp"}) + "\n",
        encoding="utf-8")
    (root / "04-findings" / "decision-records" / "d-1.json").write_text(json.dumps({
        "record_id": "D-1", "decision": "Launch usage-based billing for SMB teams",
        "rationale": "Buyers asked for metered billing and the pilot reduced churn",
        "evidence_ids": ["E1", "E2", "E-MISSING"], "hypothesis_ids": ["H1"],
        "decided_by": "roy", "decided_at": "2026-12-01T00:00:00+00:00",
    }), encoding="utf-8")
    (root / "04-findings" / "decision-records" / "d-2.json").write_text(json.dumps({
        "record_id": "D-2", "decision": "Keep annual seats for enterprise",
        "evidence_ids": [],
    }), encoding="utf-8")
    (root / "04-findings" / "decision-followups.jsonl").write_text(
        json.dumps({"decision_id": "D-1", "choice_state": "accepted", "delivery_state": "delivered", "outcome_state": "unknown"}) + "\n",
        encoding="utf-8")
    (root / "04-findings" / "deltas" / "delta-1.json").write_text(json.dumps({
        "delta_id": "DL-1", "decision_id": "D-2", "decision_update": "Enterprise moves to seats + usage hybrid",
    }), encoding="utf-8")


class DecisionMemoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="askovo-mem-")
        self.root = Path(self.tmp.name) / "study"
        _study(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_why_is_reconstructed_from_recorded_rationale_and_evidence(self):
        got = decision_memory(self.root, "D-1")
        self.assertEqual("found", got["status"])
        item = got["decisions"][0]
        self.assertEqual("recorded", item["why"]["rationale_status"])
        self.assertIn("Buyers asked for metered billing", item["answer"])
        self.assertEqual(["E1", "E2"], [r["record_id"] for r in item["why"]["evidence_at_decision"]["records"]])
        self.assertEqual(["E-MISSING"], item["why"]["evidence_at_decision"]["missing_ids"])
        self.assertEqual("accepted", item["followup"]["choice_state"])
        self.assertEqual("standing", item["status"])
        self.assertIn("无法解析", item["answer"])

    def test_missing_rationale_stays_not_recorded_instead_of_being_inferred(self):
        item = decision_memory(self.root, "D-2")["decisions"][0]
        self.assertEqual("not_recorded", item["why"]["rationale_status"])
        self.assertIsNone(item["why"]["rationale"])
        self.assertIn("没有记录决策理由", item["answer"])
        # A later decision_update marks the earlier conclusion as superseded.
        self.assertEqual("superseded", item["status"])
        self.assertEqual(["conclusion_changed"], [c["kind"] for c in item["later_changes"]])

    def test_chain_delta_supersedes_only_its_named_chain(self):
        (self.root / "04-findings" / "product-reasoning.json").write_text(json.dumps({
            "chains": [{"id": chain, "title": chain, "status": "decided"} for chain in ("A", "B")],
        }), encoding="utf-8")
        (self.root / "04-findings" / "deltas" / "chain-a.json").write_text(json.dumps({
            "chain_id": "A", "decision_update": "Change only A",
        }), encoding="utf-8")
        got = decision_memory(self.root)
        statuses = {row["decision_id"]: row["status"] for row in got["decisions"]}
        self.assertEqual("superseded", statuses["chain:A"])
        self.assertEqual("standing", statuses["chain:B"])

    def test_unknown_id_and_cli(self):
        self.assertEqual("not_found", decision_memory(self.root, "NOPE")["status"])
        import contextlib
        import io

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli_main(["decide-why", str(self.root), "--decision-id", "D-1"])
        self.assertEqual(0, code)
        self.assertEqual("askovo.decision-memory/1", json.loads(out.getvalue())["schema"])


if __name__ == "__main__":
    unittest.main()
