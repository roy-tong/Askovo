from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from askovo.market.dynamic_market import template, validate_dynamic_market
from askovo.market.dynamic_market_derive import derive_dynamic_market, dynamic_market_warnings


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "skills/askovo/scripts/askovo.py"
SAMPLE_MARKET = ROOT / "examples/dynamic-market-sample/04-findings/dynamic-market.json"
SAMPLE_STUDY = ROOT / "examples/sample-study"


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )


def sample_market() -> dict:
    return json.loads(SAMPLE_MARKET.read_text(encoding="utf-8"))


def make_study(tmp: Path, market: dict | None = None) -> Path:
    study = tmp / "study"
    (study / "04-findings").mkdir(parents=True, exist_ok=True)
    (study / "study.json").write_text(
        json.dumps({"study_id": "dynamic-market-test", "title": "Dynamic market test"}),
        encoding="utf-8",
    )
    if market is not None:
        (study / "04-findings" / "dynamic-market.json").write_text(
            json.dumps(market, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return study


def linked_sample_study(tmp: Path) -> Path:
    study = tmp / "study"
    shutil.copytree(SAMPLE_STUDY, study)
    market = sample_market()
    market["links"]["chain_ids"] = ["PR01"]
    market["links"]["business_node_refs"] = ["PR01.business"]
    (study / "04-findings" / "dynamic-market.json").write_text(
        json.dumps(market, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    reasoning_path = study / "04-findings" / "product-reasoning.json"
    reasoning = json.loads(reasoning_path.read_text(encoding="utf-8"))
    reasoning["chains"][0]["nodes"]["business"]["dynamic_market"] = {
        "ref": "04-findings/dynamic-market.json",
        "claim_ids": ["CL1"],
        "status": "hypothesis",
    }
    reasoning_path.write_text(json.dumps(reasoning, ensure_ascii=False, indent=2), encoding="utf-8")
    return study


class DynamicMarketModuleTests(unittest.TestCase):
    def test_sample_is_valid(self) -> None:
        self.assertEqual([], validate_dynamic_market(sample_market()))

    def test_template_is_an_empty_canvas(self) -> None:
        data = template({"study_id": "x"})
        self.assertEqual("askovo.dynamic-market/1", data["schema"])
        self.assertEqual([], data["offers"])
        self.assertEqual([], data["claims"])

    def test_price_range_and_source_are_checked(self) -> None:
        data = sample_market()
        data["offers"][0]["price"]["low"] = 30
        data["offers"][0]["price"]["high"] = 20
        data["offers"][0]["price"]["source_ref"] = "S404"
        errors = validate_dynamic_market(data)
        self.assertTrue(any("price.low is greater than high" in item for item in errors))
        self.assertTrue(any("source_ref references unknown id" in item for item in errors))

    def test_price_basis_override_is_explicit(self) -> None:
        data = sample_market()
        data["offers"][0]["price"]["basis"] = "transaction_price"
        errors = validate_dynamic_market(data)
        self.assertTrue(any("without basis_override_reason" in item for item in errors))
        data["offers"][0]["price"]["basis_override_reason"] = "Only transaction price was available"
        self.assertEqual([], validate_dynamic_market(data))

    def test_demand_metric_override_is_explicit(self) -> None:
        data = sample_market()
        data["demand_observations"][0]["metric_type"] = "delivery"
        errors = validate_dynamic_market(data)
        self.assertTrue(any("without metric_override_reason" in item for item in errors))
        data["demand_observations"][0]["metric_override_reason"] = "Observed delivery count only"
        self.assertEqual([], validate_dynamic_market(data))

    def test_inferred_claim_requires_assumptions(self) -> None:
        data = sample_market()
        data["claims"].append(
            {
                "id": "CL3",
                "statement": "Beta entry caused Alpha growth",
                "kind": "inferred",
                "causal_level": "not_claimed",
                "basis": ["D1"],
                "assumptions": [],
                "counter_evidence": [],
                "status": "hypothesis",
                "source_refs": [],
            }
        )
        errors = validate_dynamic_market(data)
        self.assertTrue(any("inferred claim requires assumptions" in item for item in errors))

    def test_response_to_can_reference_a_later_event(self) -> None:
        data = sample_market()
        data["offer_events"][0]["response_to"] = "EV2"
        self.assertEqual([], validate_dynamic_market(data))

    def test_unknown_claim_may_have_no_basis(self) -> None:
        data = sample_market()
        data["claims"].append(
            {
                "id": "CL6",
                "statement": "The switching source is unknown",
                "kind": "unknown",
                "causal_level": "not_claimed",
                "basis": [],
                "assumptions": [],
                "counter_evidence": [],
                "status": "unknown",
                "source_refs": [],
            }
        )
        self.assertEqual([], validate_dynamic_market(data))

    def test_observed_claim_requires_a_source(self) -> None:
        data = sample_market()
        data["claims"].append(
            {
                "id": "CL7",
                "statement": "A price is 20 USD",
                "kind": "observed",
                "causal_level": "not_claimed",
                "basis": ["P1"],
                "assumptions": [],
                "counter_evidence": [],
                "status": "supported",
                "source_refs": [],
            }
        )
        errors = validate_dynamic_market(data)
        self.assertTrue(any("source_refs must not be empty" in item for item in errors))

    def test_mechanism_supported_requires_mechanism_evidence(self) -> None:
        data = sample_market()
        data["claims"].append(
            {
                "id": "CL8",
                "statement": "Beta entry changed buyer choice",
                "kind": "inferred",
                "causal_level": "mechanism_supported",
                "basis": ["C1"],
                "assumptions": ["Buyers considered both"],
                "counter_evidence": [],
                "status": "hypothesis",
                "source_refs": [],
            }
        )
        errors = validate_dynamic_market(data)
        self.assertTrue(any("mechanism_supported requires mechanism_evidence" in item for item in errors))
        data["claims"][-1]["mechanism_evidence"] = ["C1"]
        self.assertEqual([], validate_dynamic_market(data))

    def test_included_offers_must_resolve(self) -> None:
        data = sample_market()
        data["market_scope"]["included_offers"].append("NOPE")
        errors = validate_dynamic_market(data)
        self.assertTrue(any("included_offers references unknown offer" in item for item in errors))

    def test_causal_level_requires_its_evidence(self) -> None:
        data = sample_market()
        data["claims"].append(
            {
                "id": "CL4",
                "statement": "Beta entry caused Alpha growth",
                "kind": "inferred",
                "causal_level": "causally_identified",
                "basis": ["D1"],
                "assumptions": ["No other change"],
                "counter_evidence": [],
                "status": "supported",
                "source_refs": [],
            }
        )
        errors = validate_dynamic_market(data)
        self.assertTrue(any("causally_identified requires identification_refs" in item for item in errors))

    def test_derive_overlap_gap_and_share(self) -> None:
        data = sample_market()
        data["offers"].append(
            {
                "offer_id": "C",
                "company_id": "CO-A",
                "company": "Alpha",
                "product": "Agent C",
                "own": True,
                "comparison_unit": "plan",
                "product_segment": "agent",
                "body_type": "software",
                "powertrain": "cloud",
                "seats": 0,
                "status": "on_sale",
                "valid_from": "2024-05",
                "valid_to": None,
                "price": {
                    "basis": "subscription_price",
                    "low": 30,
                    "high": 40,
                    "unit": "USD/month",
                    "as_of": "2024-05",
                    "source_ref": "S1",
                },
                "source_refs": ["S1"],
                "evidence_ids": [],
            }
        )
        data["market_scope"]["included_offers"].append("C")
        derived = derive_dynamic_market(data)["derived"]
        ladder = {item["from"]: item for item in derived["own_ladder"]}
        self.assertEqual(10.0, ladder["A"]["gap"])
        self.assertEqual("relative_white_space", ladder["A"]["kind"])
        latest = derived["market_performance"][-1]
        self.assertEqual("A", latest["offer_id"])
        self.assertEqual(0.16, latest["share"])

    def test_warnings_cover_thin_evidence_and_causal_language(self) -> None:
        data = sample_market()
        data["customer_choice_evidence"] = []
        data["claims"].append(
            {
                "id": "CL5",
                "statement": "Beta caused Alpha growth",
                "kind": "inferred",
                "causal_level": "not_claimed",
                "basis": ["D1"],
                "assumptions": ["No other change"],
                "counter_evidence": [],
                "status": "hypothesis",
                "source_refs": [],
            }
        )
        warnings = dynamic_market_warnings(data)
        self.assertTrue(any("direct but no customer_choice_evidence" in item for item in warnings))
        self.assertTrue(any("causal language without a causal_level" in item for item in warnings))


class DynamicMarketCliTests(unittest.TestCase):
    def test_cli_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = make_study(Path(tmp), sample_market())
            for action in ("validate", "derive", "render", "status"):
                completed = run_cli("market", action, str(study))
                self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
            report = (study / "06-report" / "dynamic-market.md").read_text(encoding="utf-8")
            for heading in (
                "市场演化地图",
                "竞争定位地图",
                "消费者价值地图",
                "竞争响应地图",
                "市场表现地图",
                "判断与证据边界",
            ):
                self.assertIn(heading, report)
            status = json.loads(run_cli("market", "status", str(study)).stdout)
            self.assertEqual(2, status["counts"]["offers"])
            self.assertEqual(1, status["counts"]["customer_choice"])
            self.assertIn("next_actions", status)

    def test_init_refuses_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = make_study(Path(tmp))
            first = run_cli("market", "init", str(study))
            second = run_cli("market", "init", str(study))
            self.assertEqual(0, first.returncode, first.stdout + first.stderr)
            self.assertEqual(2, second.returncode)

    def test_check_warns_on_orphan_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = linked_sample_study(Path(tmp))
            reasoning_path = study / "04-findings" / "product-reasoning.json"
            reasoning = json.loads(reasoning_path.read_text(encoding="utf-8"))
            reasoning["chains"][0]["nodes"]["business"].pop("dynamic_market", None)
            reasoning_path.write_text(json.dumps(reasoning, ensure_ascii=False, indent=2), encoding="utf-8")
            (study / "06-report").mkdir(exist_ok=True)
            (study / "06-report" / "dynamic-market.md").write_text("# orphan\n", encoding="utf-8")
            completed = run_cli("check", str(study), "--stage", "full")
            self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
            payload = json.loads(completed.stdout)
            checks = {item["id"]: item for item in payload["checks"]}
            self.assertEqual("warn", checks["dynamic_market_link"]["status"])

    def test_linked_market_passes_and_mrd_includes_section(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = linked_sample_study(Path(tmp))
            completed = run_cli("check", str(study), "--stage", "full")
            self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
            checks = {item["id"]: item for item in json.loads(completed.stdout)["checks"]}
            self.assertNotIn("dynamic_market_link", checks)
            delivered = run_cli("deliver", str(study), "--kind", "mrd")
            self.assertEqual(0, delivered.returncode, delivered.stdout + delivered.stderr)
            mrd = (study / "06-report" / "mrd.md").read_text(encoding="utf-8")
            self.assertIn("动态市场结构", mrd)
            self.assertIn("价格口径", mrd)

    def test_business_market_ref_rejects_path_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = linked_sample_study(Path(tmp))
            reasoning_path = study / "04-findings" / "product-reasoning.json"
            reasoning = json.loads(reasoning_path.read_text(encoding="utf-8"))
            reasoning["chains"][0]["nodes"]["business"]["dynamic_market"]["ref"] = "../dynamic-market.json"
            reasoning_path.write_text(json.dumps(reasoning, ensure_ascii=False, indent=2), encoding="utf-8")
            completed = run_cli("check", str(study), "--stage", "full")
            self.assertEqual(1, completed.returncode, completed.stdout + completed.stderr)
            payload = json.loads(completed.stdout)
            detail = next(item["detail"] for item in payload["checks"] if item["id"] == "product_reasoning")
            self.assertIn("study-relative path", detail)

    def test_unknown_business_claim_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = linked_sample_study(Path(tmp))
            reasoning_path = study / "04-findings" / "product-reasoning.json"
            reasoning = json.loads(reasoning_path.read_text(encoding="utf-8"))
            reasoning["chains"][0]["nodes"]["business"]["dynamic_market"]["claim_ids"] = ["NOPE"]
            reasoning_path.write_text(json.dumps(reasoning, ensure_ascii=False, indent=2), encoding="utf-8")
            completed = run_cli("check", str(study), "--stage", "full")
            self.assertEqual(1, completed.returncode, completed.stdout + completed.stderr)
            payload = json.loads(completed.stdout)
            detail = next(item["detail"] for item in payload["checks"] if item["id"] == "product_reasoning")
            self.assertIn("unknown claim", detail)


if __name__ == "__main__":
    unittest.main()
