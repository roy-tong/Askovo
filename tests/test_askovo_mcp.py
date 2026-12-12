from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MCP_SERVER = ROOT / "skills/askovo/scripts/askovo_mcp.py"


def run_mcp(*requests: dict, profile: str = "full") -> list[dict]:
    import os

    lines = "\n".join(json.dumps(request) for request in requests) + "\n"
    env = dict(os.environ)
    if profile:
        env["ASKOVO_MCP_PROFILE"] = profile
    else:
        env.pop("ASKOVO_MCP_PROFILE", None)
    completed = subprocess.run(
        [sys.executable, str(MCP_SERVER)],
        input=lines,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    return [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]


def tool_payload(response: dict) -> dict:
    content = response["result"]["content"]
    return json.loads(content[0]["text"])


class AskvoMcpServerTests(unittest.TestCase):
    def test_cost_tool_does_not_round_or_coerce_invalid_minutes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = Path(tmp)
            (study / "study.json").write_text("{}", encoding="utf-8")
            arguments = {"action": "log", "study_dir": tmp, "task": "review"}
            calls = [
                {"jsonrpc": "2.0", "id": index, "method": "tools/call", "params": {
                    "name": "askovo_cost", "arguments": dict(arguments, **values),
                }}
                for index, values in enumerate([
                    {"minutes": True}, {"minutes": 2.5}, {"minutes": 2, "baseline_minutes": False},
                    {"minutes": 2, "baseline_minutes": 3.8},
                ], start=1)
            ]
            responses = run_mcp(*calls)
            self.assertEqual(4, len(responses))
            for response in responses:
                self.assertEqual(2, tool_payload(response)["exit_code"])
            self.assertFalse((study / "02-data" / "verify-log.jsonl").exists())

    def test_package_entry_forwards_tools_flag(self) -> None:
        import os

        completed = subprocess.run(
            [sys.executable, str(ROOT / "askovo/mcp.py"), "--tools"],
            check=False, capture_output=True, text=True, timeout=120,
            env=dict(os.environ, ASKOVO_MCP_PROFILE="full"),
        )
        self.assertEqual(0, completed.returncode, completed.stderr)
        tools = json.loads(completed.stdout)["tools"]
        self.assertIn("askovo_plan", {tool["name"] for tool in tools})

    def test_handshake_lists_tools_and_calls_registry(self) -> None:
        responses = run_mcp(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "0"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "askovo_connectors", "arguments": {"platform": "x"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "askovo_platform_map", "arguments": {}},
            },
        )
        by_id = {response.get("id"): response for response in responses}
        initialize = by_id[1]["result"]
        self.assertEqual("askovo", initialize["serverInfo"]["name"])
        self.assertIn("tools", initialize["capabilities"])
        self.assertIn("askovo_plan", initialize["instructions"])
        self.assertIn("exit codes", initialize["instructions"])
        tool_names = {tool["name"] for tool in by_id[2]["result"]["tools"]}
        self.assertIn("askovo_plan", tool_names)
        self.assertIn("askovo_report", tool_names)
        self.assertIn("askovo_lexicon", tool_names)
        self.assertIn("askovo_audit", tool_names)
        self.assertIn("askovo_chain", tool_names)
        for name in ("askovo_route", "askovo_do", "askovo_platforms", "askovo_collect",
                     "askovo_research", "askovo_analyze"):
            self.assertIn(name, tool_names)

        connectors = tool_payload(by_id[3])
        self.assertEqual(0, connectors["exit_code"])
        self.assertEqual(["x-tweepy"], [item["id"] for item in connectors["result"]["connectors"]])

        platform_map = tool_payload(by_id[4])
        self.assertEqual(0, platform_map["exit_code"])
        self.assertEqual(
            "supported", platform_map["result"]["platforms"]["reddit"]["registry_decision"]
        )



    def test_method_check_tool_exposes_read_only_execution_references(self) -> None:
        responses = run_mcp(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            {
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {
                    "name": "askovo_method_check",
                    "arguments": {
                        "question": "Has the survey actually run?", "method": ["survey-ua"],
                        "reason": "local execution check", "have": ["participants_or_responses"],
                    },
                },
            },
        )
        tools = responses[0]["result"]["tools"]
        tool = next((row for row in tools if row["name"] == "askovo_method_check"), None)
        self.assertIsNotNone(tool)
        properties = tool["inputSchema"]["properties"]
        self.assertIn("material_ref", properties)
        self.assertIn("execution_receipt", properties)
        self.assertIn("result", responses[1])
        payload = tool_payload(responses[1])
        self.assertEqual(0, payload["exit_code"])
        self.assertEqual("PASS", payload["result"]["structural_validity"])
        self.assertEqual("NOT_READY", payload["result"]["execution_readiness"])

    def test_single_entry_route_and_platform_plan_through_mcp(self) -> None:
        responses = run_mcp(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "askovo_route",
                    "arguments": {"need": "手机相机夜景和续航"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "askovo_do",
                    "arguments": {"need": "手机相机夜景和续航", "dry_run": True},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "askovo_platforms",
                    "arguments": {"need": "手机相机夜景的用户抱怨", "domain": "mobile", "bulk": True},
                },
            },
        )
        by_id = {response.get("id"): response for response in responses}
        routed = tool_payload(by_id[1])
        self.assertEqual(0, routed["exit_code"])
        self.assertEqual("mobile", routed["result"]["domain"])
        self.assertIn("recommended_methods", routed["result"])
        dry = tool_payload(by_id[2])
        self.assertEqual(0, dry["exit_code"])
        self.assertEqual("mobile", dry["result"]["domain"])
        platforms = tool_payload(by_id[3])
        self.assertEqual(0, platforms["exit_code"])
        ids = [item["id"] for item in platforms["result"]["recommended"]]
        self.assertIn("reddit", ids)

    def test_plan_then_check_through_mcp_tools(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            study_dir = str(Path(directory) / "study")
            responses = run_mcp(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "askovo_plan",
                        "arguments": {
                            "study_dir": study_dir,
                            "goal": "AI glasses complaints overseas",
                            "region": "overseas",
                            "sample_size": 5000,
                            "platform_types": "forum,social",
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "askovo_check",
                        "arguments": {"study_dir": study_dir, "stage": "design"},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "askovo_collect",
                        "arguments": {
                            "study_dir": study_dir, "platform": "reddit", "query": "glasses",
                            "fixture": str(Path(directory) / "unused.jsonl"), "dry_run": False,
                        },
                    },
                },
            )
            by_id = {response.get("id"): response for response in responses}
            planned = tool_payload(by_id[1])
            self.assertEqual(0, planned["exit_code"])
            self.assertEqual(
                ["reddit", "discord", "github", "hackernews", "x", "instagram"],
                planned["result"]["feasible_platforms"],
            )
            self.assertEqual(5000, sum(planned["result"]["platform_quotas"].values()))
            self.assertEqual([], planned["result"]["unavailable_platforms"])
            study = json.loads((Path(study_dir) / "study.json").read_text(encoding="utf-8"))
            self.assertTrue(study["source_adapters"]["x"]["enabled"])
            self.assertEqual(
                "cdp-authorized-visible-page", study["source_adapters"]["x"]["connector_id"]
            )
            design = tool_payload(by_id[2])
            self.assertEqual(1, design["exit_code"])
            self.assertEqual("fail", design["result"]["status"])
            collected = tool_payload(by_id[3])
            self.assertEqual(1, collected["exit_code"])
            self.assertEqual("design_gate_failed", collected["result"]["status"])

    def test_document_tool_extracts_local_text_with_provenance(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "research.txt"
            destination = Path(directory) / "research.md"
            source.write_text("Observed support request", encoding="utf-8")
            responses = run_mcp(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                 "params": {"name": "askovo_document",
                            "arguments": {"source": str(source), "output": str(destination)}}},
            )
            names = {row["name"] for row in responses[0]["result"]["tools"]}
            self.assertIn("askovo_document", names)
            payload = tool_payload(responses[1])
            self.assertEqual(0, payload["exit_code"])
            self.assertEqual("unreviewed", payload["result"]["review_status"])
            self.assertEqual("Observed support request", destination.read_text())
            self.assertTrue(Path(payload["result"]["manifest"]).exists())

    def test_missing_required_argument_returns_invalid_params(self) -> None:
        responses = run_mcp(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "askovo_plan", "arguments": {"goal": "no paths"}},
            }
        )
        error = responses[0].get("error")
        self.assertIsNotNone(error)
        self.assertEqual(-32602, error["code"])
        self.assertIn("study_dir", error["message"])

    def test_boolean_arguments_reject_strings(self) -> None:
        responses = run_mcp(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "askovo_do",
                    "arguments": {"need": "SaaS retention churn", "dry_run": "false"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "askovo_do",
                    "arguments": {"need": "SaaS retention churn", "dry_run": True, "ack_risk": "false"},
                },
            },
        )
        for response in responses:
            self.assertEqual(-32602, response["error"]["code"])
            self.assertIn("must be a boolean", response["error"]["message"])

    def test_unknown_tool_returns_invalid_params(self) -> None:
        responses = run_mcp(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "askovo_telepathy", "arguments": {}},
            }
        )
        self.assertEqual(-32602, responses[0]["error"]["code"])

    def test_stage_tool_forwards_and_validates(self) -> None:
        responses = run_mcp(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "askovo_stage",
                    "arguments": {"stage": "label-feedback", "args": ["--help"]},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "askovo_stage", "arguments": {"stage": "no-such-stage"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "askovo_stage",
                    "arguments": {"stage": "audit-workbook", "args": "label-feedback"},
                },
            },
        )
        by_id = {response.get("id"): response for response in responses}
        help_call = tool_payload(by_id[1])
        self.assertEqual(0, help_call["exit_code"])
        unknown = tool_payload(by_id[2])
        self.assertEqual(2, unknown["exit_code"])
        self.assertEqual("error", unknown["result"]["status"])
        bad_args = by_id[3].get("error")
        self.assertIsNotNone(bad_args)
        self.assertEqual(-32602, bad_args["code"])
        self.assertIn("array of strings", bad_args["message"])



    def test_read_only_page_brief_and_delta_tools_are_exposed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            study = Path(directory) / "study"
            shutil.copytree(ROOT / "examples/sample-study", study)
            responses = run_mcp(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                    "name": "askovo_page",
                    "arguments": {"study_dir": str(study), "node": "need"}}},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
                    "name": "askovo_brief", "arguments": {"study_dir": str(study)}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
                    "name": "askovo_delta",
                    "arguments": {"action": "status", "study_dir": str(study)}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {
                    "name": "askovo_delta",
                    "arguments": {"action": "sync", "study_dir": str(study)}}},
            )
            names = {row["name"] for row in responses[0]["result"]["tools"]}
            for name in ("askovo_page", "askovo_brief", "askovo_delta"):
                self.assertIn(name, names)
            page = tool_payload(responses[1])
            self.assertEqual(0, page["exit_code"], page)
            self.assertEqual("askovo.evidence-page/1", page["result"]["schema"])
            brief = tool_payload(responses[2])
            self.assertIn(brief["exit_code"], (0, 1))
            self.assertEqual("askovo.decision-brief/1", brief["result"]["schema"])
            status = tool_payload(responses[3])
            self.assertEqual(0, status["exit_code"], status)
            refused = responses[4]
            self.assertIn("sync stays CLI-only",
                          json.dumps(refused, ensure_ascii=False))

class AskvoMcpProfileTests(unittest.TestCase):
    def test_default_profile_exposes_only_the_host_facing_entry_points(self) -> None:
        import os

        lines = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
        env = dict(os.environ)
        env.pop("ASKOVO_MCP_PROFILE", None)
        done = subprocess.run([sys.executable, str(MCP_SERVER)], input=lines,
                              capture_output=True, text=True, timeout=120, env=env)
        payload = json.loads(done.stdout.splitlines()[-1])
        names = {row["name"] for row in payload["result"]["tools"]}
        self.assertEqual(10, len(names))
        self.assertIn("askovo_do", names)
        self.assertIn("askovo_decide_result", names)
        self.assertNotIn("askovo_roles", names)
        self.assertNotIn("askovo_queue_run", names)

    def test_default_profile_refuses_hidden_tools(self) -> None:
        import os

        lines = json.dumps({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "askovo_roles", "arguments": {"action": "list"}}}) + "\n"
        env = dict(os.environ)
        env.pop("ASKOVO_MCP_PROFILE", None)
        done = subprocess.run([sys.executable, str(MCP_SERVER)], input=lines,
                              capture_output=True, text=True, timeout=120, env=env)
        payload = json.loads(done.stdout.splitlines()[-1])
        self.assertEqual(-32601, payload["error"]["code"])


if __name__ == "__main__":
    unittest.main()
