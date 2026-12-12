from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from askovo.portfolio.product_portfolio import (
    template,
    validate_product_portfolio,
    portfolio_warnings,
    derive_product_portfolio,
)


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "skills/askovo/scripts/askovo.py"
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


def valid_portfolio() -> dict:
    data = template({"study_id": "ovo-lab-ipd"})
    data["portfolio_scope"].update(
        {
            "portfolio_id": "OVO-LAB",
            "name": "OVO Lab",
            "owner": "Founder",
            "time_window": {"start": "2026-12", "end": "2027-12"},
            "products": ["verovo", "askovo", "growovo"],
            "shared_assets": ["ovo-lab"],
            "decision_cadence": "Every four weeks",
        }
    )
    data["sources"] = [
        {"id": "S1", "kind": "family_bp", "title": "OVO Lab BP V4.2", "url": "", "accessed_at": "2026-12-12"},
        {"id": "S2", "kind": "product_doc", "title": "Verovo IPD-01", "url": "", "accessed_at": "2026-12-12"},
    ]
    data["markets"] = [
        {
            "market_id": "MKT-VEROVO",
            "name": "AI spend verification",
            "definition": "Buyer-side verification for usage-based AI services",
            "buyer_roles": ["Economic Buyer", "Data Owner"],
            "buying_process": "Real period -> verification -> pay/hold/evidence",
            "competition": ["FinOps", "AI Observability"],
            "evidence_status": "hypothesis",
        },
        {
            "market_id": "MKT-ASKOVO",
            "name": "Product research",
            "definition": "Product and market decisions for founders and product teams",
            "buyer_roles": ["Product Owner", "Research Lead"],
            "buying_process": "Decision -> research -> evidence -> decision",
            "competition": ["General Deep Research", "Research agencies"],
            "evidence_status": "hypothesis",
        },
        {
            "market_id": "MKT-GROWOVO",
            "name": "B2B growth execution",
            "definition": "Authorized B2B acquisition and follow-up",
            "buyer_roles": ["Founder", "Growth Lead"],
            "buying_process": "Targets/authorization -> batch -> receipts/results",
            "competition": ["Outreach tools", "Human SDR"],
            "evidence_status": "hypothesis",
        },
    ]

    def product(product_id: str, name: str, market_id: str) -> dict:
        return {
            "product_id": product_id,
            "name": name,
            "stage": "validation",
            "market_ids": [market_id],
            "target_segment": "Target segment",
            "problem": "Problem",
            "value_proposition": "Value",
            "product_boundary": "Boundary",
            "non_goals": ["Do not do X"],
            "business_model": "Project or subscription",
            "investment_hypothesis": "Investment hypothesis",
            "evidence_refs": ["S1"],
            "status": "hypothesis",
        }

    data["products"] = [
        product("verovo", "Verovo", "MKT-VEROVO"),
        product("askovo", "Askovo", "MKT-ASKOVO"),
        product("growovo", "Growovo", "MKT-GROWOVO"),
    ]
    data["requirements"] = [
        {
            "requirement_id": "REQ-V-01",
            "product_id": "verovo",
            "segment": "AI service buyer",
            "job": "Verify the bill",
            "pain": "Evidence is scattered",
            "need": "Line-by-line verification",
            "priority": "P0",
            "evidence_refs": ["S2"],
            "status": "hypothesis",
        },
        {
            "requirement_id": "REQ-A-01",
            "product_id": "askovo",
            "segment": "Product manager",
            "job": "Make a product decision",
            "pain": "Reports without decisions",
            "need": "Reviewable judgment",
            "priority": "P0",
            "evidence_refs": ["S1"],
            "status": "hypothesis",
        },
        {
            "requirement_id": "REQ-G-01",
            "product_id": "growovo",
            "segment": "Growth lead",
            "job": "Get qualified opportunities",
            "pain": "Activity is not outcome",
            "need": "Authorized execution",
            "priority": "P0",
            "evidence_refs": ["S1"],
            "status": "hypothesis",
        },
    ]
    data["capabilities"] = [
        {
            "capability_id": "CAP-EVIDENCE",
            "name": "Evidence ledger",
            "products": ["verovo", "askovo", "growovo"],
            "shared": True,
            "maturity": "available",
            "dependency": "ovo-lab",
            "evidence_refs": ["S1"],
        },
        {
            "capability_id": "CAP-FINANCE",
            "name": "Financial verification",
            "products": ["verovo"],
            "shared": False,
            "maturity": "partial",
            "dependency": "buyer-ledger",
        },
    ]
    data["roadmap"] = [
        {
            "item_id": "RM-V-01",
            "product_id": "verovo",
            "horizon": "0-3m",
            "initiative": "Complete one real period",
            "capability_ids": ["CAP-FINANCE"],
            "dependency": "Real supplier",
            "success_metric": "Buyer disposition record",
            "investment": "P0",
            "status": "hypothesis",
        },
        {
            "item_id": "RM-A-01",
            "product_id": "askovo",
            "horizon": "3-6m",
            "initiative": "IPD portfolio research",
            "capability_ids": ["CAP-EVIDENCE"],
            "dependency": "One paid decision",
            "success_metric": "Decision adoption",
            "investment": "P1",
            "status": "hypothesis",
        },
        {
            "item_id": "RM-G-01",
            "product_id": "growovo",
            "horizon": "0-3m",
            "initiative": "One small authorized batch",
            "capability_ids": ["CAP-EVIDENCE"],
            "dependency": "Account authorization",
            "success_metric": "Qualified opportunity or meeting",
            "investment": "P1",
            "status": "hypothesis",
        },
    ]
    data["decisions"] = [
        {
            "decision_id": "D01",
            "decision": "Lead product",
            "options": ["Verovo", "Growovo", "Askovo"],
            "recommendation": "Verovo",
            "rationale": "Only product with a complete buyer-period chain",
            "owner": "Founder",
            "date": "2026-12-12",
            "status": "decided",
            "evidence_refs": ["S1"],
        }
    ]
    data["claims"] = [
        {
            "id": "C1",
            "statement": "Verovo is the only product with a complete buyer-period chain",
            "kind": "derived",
            "causal_level": "not_claimed",
            "basis": ["S1", "MKT-VEROVO"],
            "assumptions": ["A real period has not happened yet"],
            "counter_evidence": [],
            "status": "hypothesis",
        }
    ]
    data["hypotheses"] = [
        {
            "id": "H1",
            "statement": "One real period changes buyer action",
            "falsified_if": "The buyer takes no action",
            "status": "hypothesis",
            "evidence_refs": ["S1"],
        }
    ]
    data["claim_boundaries"] = ["Without a real period, the portfolio judgment remains a hypothesis"]
    data["links"] = {"chain_ids": ["PR01"], "product_repos": ["Askovo", "Growovo", "Verovo"]}
    return data


def make_study(tmp: Path, data: dict | None = None) -> Path:
    study = tmp / "study"
    (study / "04-findings").mkdir(parents=True, exist_ok=True)
    (study / "study.json").write_text(
        json.dumps({"study_id": "ovo-lab-ipd", "title": "OVO Lab IPD"}),
        encoding="utf-8",
    )
    if data is not None:
        (study / "04-findings" / "product-portfolio.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return study


class ProductPortfolioModuleTests(unittest.TestCase):
    def test_valid_portfolio(self) -> None:
        self.assertEqual([], validate_product_portfolio(valid_portfolio()))

    def test_template_is_an_empty_canvas(self) -> None:
        data = template({"study_id": "x"})
        self.assertEqual("askovo.product-portfolio/1", data["schema"])
        self.assertEqual([], data["products"])

    def test_unknown_market_reference_fails(self) -> None:
        data = valid_portfolio()
        data["products"][0]["market_ids"] = ["MKT-NOPE"]
        errors = validate_product_portfolio(data)
        self.assertTrue(any("market_ids references unknown id" in item for item in errors))

    def test_unknown_capability_in_roadmap_fails(self) -> None:
        data = valid_portfolio()
        data["roadmap"][0]["capability_ids"] = ["CAP-NOPE"]
        errors = validate_product_portfolio(data)
        self.assertTrue(any("capability_ids references unknown id" in item for item in errors))

    def test_inferred_claim_requires_assumptions(self) -> None:
        data = valid_portfolio()
        data["claims"].append(
            {
                "id": "C2",
                "statement": "Verovo will win",
                "kind": "inferred",
                "causal_level": "not_claimed",
                "basis": ["S1"],
                "assumptions": [],
                "counter_evidence": [],
                "status": "hypothesis",
            }
        )
        errors = validate_product_portfolio(data)
        self.assertTrue(any("inferred claim requires assumptions" in item for item in errors))

    def test_charter_gap_and_shared_capability(self) -> None:
        data = valid_portfolio()
        data["products"][0]["business_model"] = ""
        derived = derive_product_portfolio(data)["derived"]
        gap = next(item for item in derived["charter_gaps"] if item["product_id"] == "verovo")
        self.assertIn("business_model", gap["missing"])
        self.assertEqual(["Evidence ledger"], [item["name"] for item in derived["shared_capabilities"]])

    def test_roadmap_groups_by_horizon(self) -> None:
        derived = derive_product_portfolio(valid_portfolio())["derived"]
        groups = {item["horizon"]: item for item in derived["roadmap_by_horizon"]}
        self.assertEqual(2, len(groups["0-3m"]["items"]))
        self.assertEqual(1, len(groups["3-6m"]["items"]))
        self.assertEqual([], groups["6-12m"]["items"])

    def test_warnings_cover_missing_market_and_evidence(self) -> None:
        data = valid_portfolio()
        data["products"][0]["market_ids"] = []
        data["decisions"][0]["evidence_refs"] = []
        warnings = portfolio_warnings(data)
        self.assertTrue(any("has no market" in item for item in warnings))
        self.assertTrue(any("decision D01 has no evidence" in item for item in warnings))


class ProductPortfolioCliTests(unittest.TestCase):
    def test_cli_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = make_study(Path(tmp), valid_portfolio())
            for action in ("validate", "derive", "render", "status"):
                completed = run_cli("portfolio", action, str(study))
                self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
            report = (study / "06-report" / "product-portfolio.md").read_text(encoding="utf-8")
            for heading in ("组合地图", "市场机会", "客户需求", "产品 Charter", "能力地图", "路线图", "决策与边界"):
                self.assertIn(heading, report)
            status = json.loads(run_cli("portfolio", "status", str(study)).stdout)
            self.assertEqual(3, status["counts"]["products"])
            self.assertIn("next_actions", status)

    def test_init_refuses_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = make_study(Path(tmp))
            first = run_cli("portfolio", "init", str(study))
            second = run_cli("portfolio", "init", str(study))
            self.assertEqual(0, first.returncode, first.stdout + first.stderr)
            self.assertEqual(2, second.returncode)

    def test_validate_reports_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = valid_portfolio()
            data["products"][0]["market_ids"] = ["MKT-NOPE"]
            study = make_study(Path(tmp), data)
            completed = run_cli("portfolio", "validate", str(study))
            self.assertEqual(1, completed.returncode)
            payload = json.loads(completed.stdout)
            self.assertTrue(any("market_ids references unknown id" in item for item in payload["errors"]))

    def test_check_includes_product_portfolio(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = Path(tmp) / "study"
            shutil.copytree(SAMPLE_STUDY, study)
            data = valid_portfolio()
            data["links"]["chain_ids"] = ["PR01"]
            (study / "04-findings" / "product-portfolio.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            completed = run_cli("check", str(study), "--stage", "full")
            self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
            checks = {item["id"]: item for item in json.loads(completed.stdout)["checks"]}
            self.assertIn("product_portfolio", checks)

    def test_orphan_portfolio_report_warns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = Path(tmp) / "study"
            shutil.copytree(SAMPLE_STUDY, study)
            data = valid_portfolio()
            data["links"]["chain_ids"] = []
            (study / "04-findings" / "product-portfolio.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            (study / "06-report").mkdir(exist_ok=True)
            (study / "06-report" / "product-portfolio.md").write_text("# orphan\n", encoding="utf-8")
            completed = run_cli("check", str(study), "--stage", "full")
            self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
            checks = {item["id"]: item for item in json.loads(completed.stdout)["checks"]}
            self.assertEqual("warn", checks["product_portfolio_link"]["status"])


if __name__ == "__main__":
    unittest.main()
