"""Structural architecture invariants for Askovo.

Prevents regressions of dropped stages in RESEARCH_MODE_BY_STAGE, unreachable
stages/intents in keyword routers, drifted risk flags across constants vs
method-catalog vs method_acceptance, and uncovered methods in INSTRUMENT_RULES.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

from askovo.core import catalog, constants, instruments, modes

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "skills" / "askovo" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import method_acceptance  # noqa: E402


class AskovoArchitectureInvariantsTest(unittest.TestCase):
    def test_stages_and_research_mode_by_stage_exact_parity(self):
        self.assertEqual(set(constants.STAGES), set(constants.RESEARCH_MODE_BY_STAGE))
        self.assertEqual(set(constants.STAGES), set(constants.REASONING_STAGE_FOCUS))
        # prototype must resolve to validate (not default discover)
        res = modes.detect_research_mode("", stage="prototype")
        self.assertEqual("validate", res["mode"])

    def test_every_declared_stage_and_intent_is_reachable(self):
        stage_probes = {
            "discovery": "这个机会值不值得做",
            "concept": "对比两个包装概念方案",
            "prototype": "样机原型可用性与交互体验",
            "validation": "做 beta 试点验证",
            "pricing": "定价多少钱用户愿意付费",
            "prelaunch": "上线前预发布核查",
            "postlaunch": "上市后留存与复购下滑",
            "audit": "审计这份评估报告证据够不够",
        }
        self.assertEqual(set(constants.STAGES), set(stage_probes))
        for stage, text in stage_probes.items():
            with self.subTest(stage=stage):
                self.assertEqual(stage, catalog.detect_stage(text)["stage"])

        intent_probes = {
            "route": "随便聊聊产品想法",
            "plan": "帮我制定研究设计计划",
            "instruments": "准备访谈提纲和问卷脚本",
            "import": "导入已有外部数据",
            "sources": "哪些平台有数据数据源",
            "collect": "批量采集抓取公开帖子",
            "analyze": "对证据做聚类归纳分析",
            "audit": "复核审计证据够不够",
            "deliver": "写一份决策纪要 memo 报告",
        }
        self.assertEqual(set(constants.INTENTS), set(intent_probes))
        for intent, text in intent_probes.items():
            with self.subTest(intent=intent):
                self.assertEqual(intent, catalog.detect_intent(text)["intent"])

    def test_explicit_research_object_overrides_generic_writing_verbs(self):
        for text in ("帮我写一份访谈提纲", "帮我做一份访谈提纲", "请生成问卷脚本"):
            with self.subTest(text=text):
                self.assertEqual("instruments", catalog.detect_intent(text)["intent"])
        self.assertEqual("import", catalog.detect_intent("导入这份访谈报告")["intent"])
        self.assertEqual("deliver", catalog.detect_intent("写一份访谈分析报告")["intent"])

    def test_risk_flags_single_source_parity_across_catalog_rules_and_acceptance(self):
        mc = json.loads((REPO_ROOT / "skills" / "askovo" / "assets" / "method-catalog.json").read_text(encoding="utf-8"))
        catalog_flags = set()
        for m in mc.get("methods") or []:
            catalog_flags.update(m.get("risk_flags") or [])
        rule_flags = {flag for flag, _ in constants.RISK_RULES}
        self.assertEqual(rule_flags, set(constants.HIGH_RISK_FLAGS))
        self.assertTrue(catalog_flags <= rule_flags, f"Catalog risk flags missing from RISK_RULES: {catalog_flags - rule_flags}")
        self.assertEqual(rule_flags, set(method_acceptance.CLEARANCE_BY_RISK_FLAG))

    def test_every_catalog_method_is_covered_by_instrument_rules(self):
        mc = json.loads((REPO_ROOT / "skills" / "askovo" / "assets" / "method-catalog.json").read_text(encoding="utf-8"))
        catalog_methods = {m["id"] for m in mc.get("methods") or []}
        covered = set()
        for method_ids in instruments.INSTRUMENT_RULES.values():
            covered.update(method_ids)
        missing = catalog_methods - covered
        self.assertEqual(set(), missing, f"Methods in method-catalog.json missing from INSTRUMENT_RULES: {missing}")


if __name__ == "__main__":
    unittest.main()
