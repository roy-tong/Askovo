#!/usr/bin/env python3
"""Research Loop: gap detection, authorized envelope, bounded rounds and candidates."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "skills/askovo/scripts/askovo.py"
MCP_SERVER = ROOT / "skills/askovo/scripts/askovo_mcp.py"
SAMPLE = ROOT / "examples/sample-study"


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CLI), *args],
                          capture_output=True, text=True, timeout=180)


def run_mcp(*requests: dict) -> list[dict]:
    import os

    lines = "\n".join(json.dumps(request) for request in requests) + "\n"
    completed = subprocess.run([sys.executable, str(MCP_SERVER)], input=lines,
                               check=False, capture_output=True, text=True, timeout=180,
                               env=dict(os.environ, ASKOVO_MCP_PROFILE="full"))
    return [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]


def tool_payload(response: dict) -> dict:
    return json.loads(response["result"]["content"][0]["text"])


class LoopHelpers:
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.study = self.dir / "study"
        shutil.copytree(SAMPLE, self.study)

    # -- helpers ---------------------------------------------------------- #

    def write_study(self, *, allowed=("github",), gap="two", break_design=False) -> None:
        study_json = self.study / "study.json"
        data = json.loads(study_json.read_text(encoding="utf-8"))
        data["scope"]["allowed_sources"] = list(allowed)
        if "github" in allowed:
            data["research_loop"] = {"fixtures": {"github": "01-sources/authorized/export.jsonl"}}
            auth = self.study / "01-sources" / "authorized"
            auth.mkdir(parents=True, exist_ok=True)
            rows = [
                {"id": "l1", "title": "privacy of a roaming check",
                 "text": "I would not let a camera roam my home while I am away; privacy matters more.",
                 "url": "https://github.com/o/r/issues/10", "author": "u1",
                 "created_at": "2026-02-01", "claim_type": "commercial", "evidence_form": "self_report"},
                {"id": "l2", "title": "sitter already covers this",
                 "text": "We already pay a sitter; another subscription is hard to justify.",
                 "url": "https://github.com/o/r/issues/11", "author": "u2",
                 "created_at": "2026-02-02", "claim_type": "commercial", "evidence_form": "self_report"},
            ]
            (auth / "export.jsonl").write_text(
                "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
        if break_design:
            data["decision"]["question"] = "待确认"
        study_json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

        if gap in ("one", "two"):
            judgments_path = self.study / "04-findings" / "demand-judgments.json"
            judgments = json.loads(judgments_path.read_text(encoding="utf-8"))
            entry = {
                "id": "D02",
                "context_key": "",
                "title": "Remote owners will pay a monthly fee for bounded mobile checks",
                "user_role": "Remote pet owners",
                "scene": "Away from home",
                "task": "Check on the pet",
                "current_substitute": "Fixed cameras",
                "friction": "Blind spots",
                "consequence": "Delayed care",
                "solution": "Mobile check subscription",
                "acceptance_conditions": "Privacy controls",
                "problem_evidence_ids": ["R01"],
                "solution_evidence_ids": [],
                "commercial_evidence_ids": ["R04", "R06"] if gap == "one" else [],
                "counter_evidence_ids": ["R05"] if gap == "one" else [],
                "status": "hypothesis",
                "confidence": "low",
                "gaps": ["No paid-behavior evidence"],
                "next_test": "Offer a paid pilot",
            }
            judgments.append(entry)
            judgments_path.write_text(json.dumps(judgments, ensure_ascii=False, indent=2),
                                      encoding="utf-8")

    def plan(self, *extra: str) -> tuple[subprocess.CompletedProcess, dict]:
        completed = run_cli("loop", "plan", str(self.study), *extra)
        return completed, json.loads(completed.stdout)

    def authorize(self, by: str = "tester") -> subprocess.CompletedProcess:
        return run_cli("loop", "authorize", str(self.study), "--by", by)

    # -- tests ------------------------------------------------------------ #


class AdaptiveResearchTest(LoopHelpers, unittest.TestCase):
    def test_host_selects_specific_fixture_and_run_rechecks(self):
        self.write_study()
        self.assertEqual(0, self.plan()[0].returncode)
        self.assertEqual(0, self.authorize().returncode)
        def request(planning):
            response = run_mcp({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "name": "askovo_research_loop", "arguments": {"study_dir": str(self.study),
                "action": "strategy", "planning": planning}}})[0]
            return tool_payload(response)["result"]
        packet = request({})["request"]
        choices = [k for k, row in packet["catalog"].items() if row["kind"] == "collect" and row["eligible"]]
        choice = choices[-1]
        later = "analysis|" + packet["catalog"][choice]["scope"]
        self.assertFalse(packet["catalog"][later]["available"])
        p = dict(basis=packet["basis"], producer_id="fixture-host", decision="plan", reason="close a gap",
                 alternative="wait for interview", revisit_when="after one observation", phases=[
                 dict(scope="sample", start_when="now", choices=[choice], rationale="one source",
                      observe="candidate records", stop_if="no access"),
                 dict(scope="same gap", start_when="local collection receipt arrives", choices=[later],
                      rationale="inspect the sample", observe="review candidate", stop_if="empty sample")])
        plan = request({"proposal": p})["plan"]
        proc = run_cli("loop", "run", str(self.study))
        self.assertEqual(0, proc.returncode, proc.stdout)
        state = json.loads((self.study / "04-findings/research-loop.json").read_text())
        self.assertEqual(plan["decision_id"], state["rounds"][0]["strategy_decision_id"])
        self.assertEqual([choice], [a["attempt_key"] for a in state["rounds"][0]["actions"]])
        next_read = request({})
        self.assertEqual("awaiting_host", next_read["status"])
        self.assertTrue(next_read["request"]["catalog"][later]["available"])
        self.assertEqual(1, len(state["rounds"]))


class ResearchLoopTests(LoopHelpers, unittest.TestCase):

    def test_plan_uses_research_mode_weights(self) -> None:
        self.write_study()
        weights = {}
        for mode in ("discover", "optimize"):
            target = self.dir / f"study-{mode}"
            shutil.copytree(self.study, target)
            study_json = target / "study.json"
            data = json.loads(study_json.read_text(encoding="utf-8"))
            data["research_mode"] = {"mode": mode, "entry_node": "scene"}
            study_json.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            completed = run_cli("loop", "plan", str(target))
            self.assertEqual(0, completed.returncode, completed.stderr + completed.stdout)
            payload = json.loads(completed.stdout)
            self.assertEqual(mode, payload["research_mode"]["mode"])
            state = json.loads(Path(payload["state_path"]).read_text(encoding="utf-8"))
            found = None
            for gap in state.get("gaps") or []:
                for candidate in gap.get("research_action_candidates") or []:
                    if candidate.get("action") == "collect":
                        found = candidate
                        break
                if found:
                    break
            self.assertIsNotNone(found, state.get("gaps"))
            self.assertEqual(mode, found["research_mode"])
            weights[mode] = found["mode_weight"]
        self.assertGreater(weights["discover"], weights["optimize"])

    def test_validate_mode_hands_off_to_external_validation(self) -> None:
        self.write_study()
        study_json = self.study / "study.json"
        data = json.loads(study_json.read_text(encoding="utf-8"))
        data["research_mode"] = {"mode": "validate", "entry_node": "need"}
        study_json.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        completed = run_cli("loop", "plan", str(self.study))
        self.assertEqual(0, completed.returncode, completed.stderr + completed.stdout)
        payload = json.loads(completed.stdout)
        tasks = payload["external_validation_tasks"]
        self.assertTrue(tasks, payload.get("next_best_actions"))
        self.assertIn(tasks[0]["recommended_action"],
                      {"experiment", "request_external_evidence"})
        best = payload["next_best_actions"][0]["candidate"]
        self.assertIn(best["action"], {"experiment", "request_external_evidence"})

    def test_plan_reports_gaps_sources_and_envelope(self) -> None:
        self.write_study(gap="two")
        completed, payload = self.plan()
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        self.assertEqual("planned", payload["status"])
        self.assertFalse(payload["envelope"]["allowed_platforms"] == [])
        self.assertEqual(["github"], payload["envelope"]["allowed_platforms"])
        self.assertEqual("fixture", payload["envelope"]["platform_modes"]["github"])
        self.assertGreaterEqual(payload["gaps"]["actionable"], 2)
        self.assertTrue((self.study / "04-findings" / "research-loop.json").is_file())

    def test_plan_twice_requires_reset(self) -> None:
        self.write_study(gap="two")
        self.plan()
        completed, payload = self.plan()
        self.assertEqual(2, completed.returncode)
        self.assertIn("already exists", payload["reason"])
        completed, payload = self.plan("--reset")
        self.assertEqual(0, completed.returncode, completed.stdout)

    def test_run_without_authorization_is_refused(self) -> None:
        self.write_study(gap="two")
        self.plan()
        completed = run_cli("loop", "run", str(self.study))
        self.assertEqual(4, completed.returncode, completed.stdout)
        self.assertIn("not authorized", json.loads(completed.stdout)["reason"])

    def test_authorized_run_collects_candidates_and_writes_report(self) -> None:
        self.write_study(gap="two")
        self.plan()
        authorized = self.authorize()
        self.assertEqual(0, authorized.returncode, authorized.stdout + authorized.stderr)

        completed = run_cli("loop", "run", str(self.study))
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        status = json.loads(completed.stdout)
        self.assertTrue(status["authorized"])
        self.assertGreaterEqual(status["totals"]["records"], 1)
        self.assertGreaterEqual(status["candidates"], 1)
        self.assertIn(status["status"], {"completed", "blocked"})

        candidates_path = self.study / "04-findings" / "loop-candidates.json"
        self.assertTrue(candidates_path.is_file())
        candidates = json.loads(candidates_path.read_text(encoding="utf-8"))["candidates"]
        self.assertGreaterEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual("proposed", candidate["status"])
        self.assertIsNone(candidate["proposed_evidence_level"])
        self.assertTrue(candidate["record_ids"])

        report = run_cli("loop", "report", str(self.study))
        self.assertEqual(0, report.returncode, report.stdout + report.stderr)
        report_payload = json.loads(report.stdout)
        markdown = Path(report_payload["path"]).read_text(encoding="utf-8")
        self.assertIn("已验证结论", markdown)
        self.assertIn("未验证假设", markdown)
        self.assertIn("候选证据", markdown)
        self.assertIn("边界", markdown)
        boundary = json.loads(candidates_path.read_text(encoding="utf-8"))["boundary"]
        self.assertIn("never assigns an evidence level", boundary)

    def test_single_gap_run_stops_awaiting_semantic_review(self) -> None:
        self.write_study(gap="one")
        self.plan()
        self.authorize()
        completed = run_cli("loop", "run", str(self.study))
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        status = json.loads(completed.stdout)
        self.assertEqual("completed", status["status"])
        self.assertEqual("awaiting_semantic_review", status["stop_reason"])
        self.assertEqual(1, status["candidates"])

    def test_envelope_tamper_invalidates_authorization(self) -> None:
        self.write_study(gap="two")
        self.plan()
        self.authorize()
        state_path = self.study / "04-findings" / "research-loop.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["envelope"]["allowed_platforms"] = []
        state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        completed = run_cli("loop", "run", str(self.study))
        self.assertEqual(4, completed.returncode, completed.stdout)
        self.assertIn("stale", json.loads(completed.stdout)["reason"])

    def test_design_gate_blocks_collection(self) -> None:
        self.write_study(gap="two", break_design=True)
        self.plan()
        self.authorize()
        completed = run_cli("loop", "run", str(self.study))
        self.assertEqual(1, completed.returncode, completed.stdout)
        self.assertEqual("design_gate_failed", json.loads(completed.stdout)["status"])
        self.assertFalse((self.study / "02-data" / "normalized.jsonl").is_file())

    def test_platform_without_adapter_is_not_actionable(self) -> None:
        self.write_study(allowed=("youtube",), gap="two")
        completed, payload = self.plan()
        self.assertEqual(0, completed.returncode, completed.stdout)
        self.assertEqual([], payload["envelope"]["allowed_platforms"])
        self.assertEqual(0, payload["gaps"]["actionable"])
        self.assertIn("blocked_source", payload["gaps"]["by_kind"])
        self.authorize()
        run = run_cli("loop", "run", str(self.study))
        self.assertEqual(3, run.returncode, run.stdout)
        status = json.loads(run.stdout)
        self.assertEqual("blocked", status["status"])
        self.assertEqual("no_actionable_source", status["stop_reason"])

    def test_interrupted_state_requires_review_before_rerun(self) -> None:
        self.write_study(gap="two")
        self.plan()
        self.authorize()
        state_path = self.study / "04-findings" / "research-loop.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["status"] = "running"
        state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        first = run_cli("loop", "run", str(self.study))
        self.assertEqual(3, first.returncode, first.stdout)
        self.assertEqual("needs_review", json.loads(first.stdout)["status"])
        second = run_cli("loop", "run", str(self.study))
        self.assertEqual(3, second.returncode, second.stdout)

    def test_loop_never_edits_judgments(self) -> None:
        self.write_study(gap="two")
        judgments = self.study / "04-findings" / "demand-judgments.json"
        before = judgments.read_bytes()
        self.plan()
        self.authorize()
        completed = run_cli("loop", "run", str(self.study))
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        self.assertEqual(before, judgments.read_bytes())

    def test_mcp_exposes_loop_and_never_authorizes(self) -> None:
        self.write_study(gap="two")
        self.plan()
        responses = run_mcp(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "test", "version": "0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "askovo_research_loop",
                        "arguments": {"study_dir": str(self.study), "action": "run"}}},
        )
        by_id = {response.get("id"): response for response in responses}
        names = {tool["name"] for tool in by_id[2]["result"]["tools"]}
        self.assertIn("askovo_research_loop", names)
        result = tool_payload(by_id[3])
        self.assertEqual(4, result["exit_code"])
        self.assertIn("not authorized", result["result"]["reason"])


class GapLifecycleTests(LoopHelpers, unittest.TestCase):
    """Golden case: collected material must be analyzed, then assessed by a human."""

    def _run_and_status(self) -> dict:
        self.write_study(gap="one")
        self.plan()
        self.authorize()
        completed = run_cli("loop", "run", str(self.study))
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        return json.loads(completed.stdout)

    def _analyzed_gap(self, status: dict) -> str:
        state = json.loads((self.study / "04-findings" / "research-loop.json")
                           .read_text(encoding="utf-8"))
        keys = [key for key, entry in (state.get("gap_states") or {}).items()
                if isinstance(entry, dict) and entry.get("state") == "analyzed"]
        self.assertTrue(keys, state.get("gap_states"))
        return keys[0]

    def test_collected_material_is_analyzed_but_never_auto_resolved(self) -> None:
        status = self._run_and_status()
        self.assertEqual("awaiting_semantic_review", status["stop_reason"])
        self.assertGreaterEqual(status["gaps"]["analyzed"], 1)
        self.assertEqual(0, status["gaps"]["resolved"])
        self.assertEqual(0, status["gaps"]["covered"])
        self.assertTrue((self.study / "04-findings" / "loop-analysis").is_dir())
        analyses = list((self.study / "04-findings" / "loop-analysis").glob("*.json"))
        self.assertTrue(analyses)
        analysis = json.loads(analyses[0].read_text(encoding="utf-8"))
        self.assertEqual("review_ready", analysis["verdict"])
        self.assertEqual("1", analysis["analysis_version"])
        self.assertTrue(analysis["input_fingerprint"])
        self.assertIn("does not assign an evidence level", analysis["boundary"])
        state = json.loads((self.study / "04-findings" / "research-loop.json")
                           .read_text(encoding="utf-8"))
        self.assertEqual(1, state["totals"]["analyses"])
        kinds = [action.get("kind") for round_ in state["rounds"] for action in round_["actions"]]
        self.assertIn("analyze", kinds)
        analyze_actions = [action for round_ in state["rounds"] for action in round_["actions"]
                           if action.get("kind") == "analyze"]
        self.assertFalse(analyze_actions[0]["result"]["reused"])

    def test_analysis_reuses_identical_input_fingerprint(self) -> None:
        status = self._run_and_status()
        gap = self._analyzed_gap(status)
        state_path = self.study / "04-findings" / "research-loop.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["gap_states"][gap]["state"] = "collected"
        state["attempted"].pop(f"analysis|{gap}", None)
        state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

        rerun = run_cli("loop", "run", str(self.study))
        self.assertEqual(0, rerun.returncode, rerun.stdout + rerun.stderr)
        state = json.loads(state_path.read_text(encoding="utf-8"))
        analyze_actions = [action for round_ in state["rounds"] for action in round_["actions"]
                           if action.get("kind") == "analyze"]
        self.assertGreaterEqual(len(analyze_actions), 2)
        self.assertTrue(analyze_actions[-1]["result"]["reused"])
        self.assertEqual(1, state["totals"]["analyses"])

    def test_assess_resolves_gap_and_writes_evaluation(self) -> None:
        status = self._run_and_status()
        gap = self._analyzed_gap(status)
        completed = run_cli("loop", "assess", str(self.study), "--gap", gap,
                            "--verdict", "resolved", "--by", "reviewer",
                            "--evidence", "R01", "--reason", "two paid records close the gap")
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(1, payload["gaps"]["resolved"])
        self.assertEqual("resolved", payload["evaluation"]["verdict"])
        self.assertEqual("human_assessment", payload["evaluation"]["level"])
        evaluations = json.loads((self.study / "04-findings" / "loop-evaluations.json")
                                 .read_text(encoding="utf-8"))
        self.assertEqual("human_assessment", evaluations["evaluations"][0]["level"])

    def test_assess_links_declared_hypothesis(self) -> None:
        status = self._run_and_status()
        gap = self._analyzed_gap(status)
        completed = run_cli("loop", "assess", str(self.study), "--gap", gap,
                            "--verdict", "resolved", "--by", "reviewer",
                            "--evidence", "R01", "--hypothesis", "H1")
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual("H1", payload["evaluation"]["hypothesis_id"])

    def test_assess_rejects_unknown_hypothesis(self) -> None:
        status = self._run_and_status()
        gap = self._analyzed_gap(status)
        rejected = run_cli("loop", "assess", str(self.study), "--gap", gap,
                           "--verdict", "resolved", "--by", "reviewer",
                           "--evidence", "R01", "--hypothesis", "H404")
        self.assertEqual(2, rejected.returncode, rejected.stdout)
        self.assertIn("unknown hypothesis", json.loads(rejected.stdout)["reason"])

    def test_assess_rejects_resolved_without_evidence(self) -> None:
        status = self._run_and_status()
        gap = self._analyzed_gap(status)
        completed = run_cli("loop", "assess", str(self.study), "--gap", gap,
                            "--verdict", "resolved", "--by", "reviewer")
        self.assertEqual(2, completed.returncode, completed.stdout)
        self.assertIn("evidence reference", json.loads(completed.stdout)["reason"])

    def test_assess_rejects_unregistered_evidence(self) -> None:
        status = self._run_and_status()
        gap = self._analyzed_gap(status)
        completed = run_cli("loop", "assess", str(self.study), "--gap", gap,
                            "--verdict", "resolved", "--by", "reviewer",
                            "--evidence", "R99")
        self.assertEqual(2, completed.returncode, completed.stdout)
        self.assertIn("not registered", json.loads(completed.stdout)["reason"])

    def test_assess_rejects_unresolvable_without_reason(self) -> None:
        status = self._run_and_status()
        gap = self._analyzed_gap(status)
        completed = run_cli("loop", "assess", str(self.study), "--gap", gap,
                            "--verdict", "unresolvable", "--by", "reviewer")
        self.assertEqual(2, completed.returncode, completed.stdout)
        self.assertIn("reason", json.loads(completed.stdout)["reason"])

    def test_report_lists_gaps_awaiting_assessment(self) -> None:
        self._run_and_status()
        report = run_cli("loop", "report", str(self.study))
        self.assertEqual(0, report.returncode, report.stdout + report.stderr)
        payload = json.loads(report.stdout)
        self.assertGreaterEqual(payload["awaiting_assessment"], 1)
        markdown = Path(payload["path"]).read_text(encoding="utf-8")
        self.assertIn("待人工评估", markdown)
        self.assertIn("loop assess", markdown)

    def test_planner_decisions_are_typed(self) -> None:
        status = self._run_and_status()
        state = json.loads((self.study / "04-findings" / "research-loop.json")
                           .read_text(encoding="utf-8"))
        decisions = [round_.get("decision") for round_ in state["rounds"]]
        self.assertIn("continue_collecting", decisions)
        self.assertIn("analyze_existing", decisions)
        self.assertEqual("stop_with_reason", status["last_decision"])

    def test_map_validates_provenance_and_never_assigns_evidence_level(self) -> None:
        self._run_and_status()
        candidates = json.loads((self.study / "04-findings" / "loop-candidates.json")
                                .read_text(encoding="utf-8"))["candidates"]
        record_id = candidates[0]["record_ids"][0]
        mapping_file = self.dir / "mappings.json"
        mapping_file.write_text(json.dumps({"mappings": [{
            "record_id": record_id,
            "hypothesis_id": "H1",
            "stance": "supports",
            "quote": "privacy matters more",
            "locator": "https://github.com/o/r/issues/10",
        }]}), encoding="utf-8")
        completed = run_cli("loop", "map", str(self.study),
                            "--file", str(mapping_file), "--by", "researcher")
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(1, payload["added"])
        document = json.loads((self.study / "04-findings" / "loop-mappings.json")
                              .read_text(encoding="utf-8"))
        mapping = document["mappings"][0]
        self.assertEqual("host_supplied_mapping", mapping["level"])
        self.assertNotIn("evidence_level", mapping)
        self.assertFalse(document["boundary"].startswith("validated"))

    def test_advise_reports_insufficient_before_mapping(self) -> None:
        self._run_and_status()
        completed = run_cli("loop", "advise", str(self.study))
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertGreaterEqual(len(payload["advice"]), 1)
        self.assertEqual("insufficient", payload["advice"][0]["recommendation"])
        self.assertIn("not an assessment", payload["boundary"])

    def test_advise_reads_mapped_support_and_contradiction(self) -> None:
        status = self._run_and_status()
        candidates = json.loads((self.study / "04-findings" / "loop-candidates.json")
                                .read_text(encoding="utf-8"))["candidates"]
        record_id = candidates[0]["record_ids"][0]
        mapping_file = self.dir / "advice-map.json"
        for stance, expected in (("supports", "resolved_candidate"),
                                 ("contradicts", "conflicted")):
            mapping_file.write_text(json.dumps({"mappings": [{
                "record_id": record_id,
                "hypothesis_id": "H1",
                "stance": stance,
                "quote": "privacy matters more",
            }]}), encoding="utf-8")
            mapped = run_cli("loop", "map", str(self.study),
                             "--file", str(mapping_file), "--by", "researcher")
            self.assertEqual(0, mapped.returncode, mapped.stdout + mapped.stderr)
            advised = run_cli("loop", "advise", str(self.study))
            self.assertEqual(0, advised.returncode, advised.stdout + advised.stderr)
            advice = json.loads(advised.stdout)["advice"][0]
            self.assertEqual(expected, advice["recommendation"])
            self.assertEqual(1, advice["supports"])
            self.assertEqual(1 if stance == "contradicts" else 0, advice["contradicts"])

    def test_map_rejects_unknown_hypothesis_and_short_quote(self) -> None:
        self._run_and_status()
        candidates = json.loads((self.study / "04-findings" / "loop-candidates.json")
                                .read_text(encoding="utf-8"))["candidates"]
        record_id = candidates[0]["record_ids"][0]
        bad = self.dir / "bad-map.json"
        bad.write_text(json.dumps({"mappings": [{
            "record_id": record_id, "hypothesis_id": "H404",
            "stance": "supports", "quote": "privacy matters more",
        }]}), encoding="utf-8")
        completed = run_cli("loop", "map", str(self.study),
                            "--file", str(bad), "--by", "researcher")
        self.assertEqual(2, completed.returncode, completed.stdout)
        self.assertIn("unknown hypothesis", json.loads(completed.stdout)["reason"])

        short = self.dir / "short-map.json"
        short.write_text(json.dumps({"mappings": [{
            "record_id": record_id, "hypothesis_id": "H1",
            "stance": "supports", "quote": "ok",
        }]}), encoding="utf-8")
        completed = run_cli("loop", "map", str(self.study),
                            "--file", str(short), "--by", "researcher")
        self.assertEqual(2, completed.returncode, completed.stdout)
        self.assertIn("quote", json.loads(completed.stdout)["reason"])

    def test_map_rejects_quote_not_in_record(self) -> None:
        """A2-1 冻结样例（已修复）：改写/编造的引文不得通过出处核验。

        map_candidates 的文档一直声称 "checks that the quote exists in a
        collected record"，但实现只查长度；改写过的 quote（非记录原文的
        逐字片段）曾照样入库。出处核验必须逐字。
        """
        self._run_and_status()
        candidates = json.loads((self.study / "04-findings" / "loop-candidates.json")
                                .read_text(encoding="utf-8"))["candidates"]
        record_id = candidates[0]["record_ids"][0]
        fabricated = self.dir / "fabricated-map.json"
        fabricated.write_text(json.dumps({"mappings": [{
            "record_id": record_id, "hypothesis_id": "H1",
            "stance": "supports",
            "quote": "privacy matters more than a camera roaming the house",
        }]}), encoding="utf-8")
        completed = run_cli("loop", "map", str(self.study),
                            "--file", str(fabricated), "--by", "researcher")
        self.assertEqual(2, completed.returncode, completed.stdout)
        self.assertIn("quote not found in record", json.loads(completed.stdout)["reason"])
        # 全部映射原子提交：失败的批次不落盘（文件缺失同样算零映射）
        mappings_path = self.study / "04-findings" / "loop-mappings.json"
        if mappings_path.is_file():
            document = json.loads(mappings_path.read_text(encoding="utf-8"))
            self.assertEqual(0, len(document["mappings"]))

    def test_loop_proposes_no_mappings_autonomously(self) -> None:
        """A2-2 冻结失败样例（工作包②，自主证据智能）：绊线而非认可。

        采集记录里已有与 H1 直接矛盾的逐字原文（"I would not let a camera
        roam my home"），但闭环当前只能等宿主/评审提供映射：run 之后映射库
        为空、advise 全部 insufficient。自动候选映射（loop 自行提出带逐字
        出处、标注 auto_proposed 的候选映射，且能改变下一轮研究动作）合入
        后，本测试必然失败，届时改写为"闭环能自主提出候选映射且出处逐字
        可核"的断言并删除此说明。
        """
        self._run_and_status()
        mappings_path = self.study / "04-findings" / "loop-mappings.json"
        if mappings_path.is_file():
            mappings = json.loads(mappings_path.read_text(encoding="utf-8"))
            self.assertEqual(0, len(mappings["mappings"]))
        completed = run_cli("loop", "advise", str(self.study))
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        advice = json.loads(completed.stdout)["advice"]
        self.assertTrue(advice)
        self.assertTrue(all(item["recommendation"] == "insufficient" for item in advice))


if __name__ == "__main__":
    unittest.main()
