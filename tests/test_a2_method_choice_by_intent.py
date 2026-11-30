"""A-02：专业方法选择要按业务问题形态走，且可被真实会话验证。

2026-11-30 复审的判断是「先别造 Method Selection Engine，先用五个真实问题测
宿主 Agent 会不会选对方法」。测下来发现的第一处失败不在宿主 Agent，而在确定性
路由层：`askovo route` 把阶段默认方法原样当结论，"为什么激活率下降" 拿到的是
情境访查，"竞品最近加了什么功能" 拿到的是访谈+日记+问卷。

本文件锁定修复后的行为：

* 常见业务问句按形态（churn / competitor / voice-of-customer / priority /
  willingness-to-pay / market-opportunity）选方法，并说明选择依据；
* 阶段默认方法只作为默认值：被形态替换时进 `deferred_method_ids`，不静默丢弃；
* 调用方显式传入的方法仍然优先，形态不覆盖人工选择；
* 形态用到的方法 id 必须都在 `assets/method-catalog.json` 里（不许指向不存在的
  方法），且案头研究不被当成实验或访谈。

这些断言只覆盖确定性层；宿主 Agent 在真实会话里是否照做，仍需要 O-01 的盲测。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "askovo" / "scripts"))

import sure_engine  # noqa: E402
sys.path.pop(0)  # 别把 scripts 目录留在 sys.path 前部，避免污染后续 `import askovo` 包解析

#: 复审原文里的五类问句 + 本次修复追加的两类；期望是「默认方法的第一项」。
EXPECTED = (
    ("为什么最近产品激活率下降", "churn-and-funnel", "analytics-cohort"),
    ("竞品最近增加了哪些功能", "competitor-change", "desk-secondary-research"),
    ("用户最希望优化的三个体验问题是什么", "voice-of-customer", "rma-review"),
    ("这个定价方案是否值得继续测试", "willingness-to-pay", "price-promo-test"),
    ("这个市场有没有机会", "market-opportunity", "desk-secondary-research"),
    ("先做哪个功能", "feature-priority", "maxdiff"),
    ("用户会不会为这个付费", "willingness-to-pay", "price-promo-test"),
)


class QuestionShapeSelectsTheMethod(unittest.TestCase):
    def test_review_questions_route_to_shape_appropriate_methods(self) -> None:
        for question, shape, first_method in EXPECTED:
            with self.subTest(question=question):
                selection = sure_engine.research_method_selection(question)
                ids = [item["id"] for item in selection["applicable_methods"]]
                self.assertEqual(shape, selection["question_shape"])
                self.assertTrue(selection["question_shape_label"])
                self.assertEqual("question_shape", selection["method_choice_basis"])
                self.assertEqual(first_method, ids[0], ids)

    def test_shape_methods_all_exist_in_the_catalog(self) -> None:
        catalog = sure_engine.methods()
        for shape_id, _label, keywords, method_ids in sure_engine.QUESTION_SHAPES:
            self.assertTrue(keywords, shape_id)
            for method_id in method_ids:
                self.assertIn(method_id, catalog,
                              f"{shape_id} 指向了不存在的方法 {method_id}")

    def test_desk_research_is_not_mistaken_for_an_experiment(self) -> None:
        selection = sure_engine.research_method_selection("市场有没有机会")
        profile = selection["sample_formation_mechanisms"][0]
        self.assertNotEqual("recruited_offer_or_delivery_experiment", profile["id"])

    def test_unrecognised_question_falls_back_to_purposive_default(self) -> None:
        selection = sure_engine.research_method_selection("帮我看看这个东西")
        self.assertEqual("", selection["question_shape"])
        self.assertEqual("default", selection["method_choice_basis"])
        self.assertEqual("contextual-inquiry",
                         selection["applicable_methods"][0]["id"])


class StageDefaultsYieldToTheQuestionShape(unittest.TestCase):
    """阶段默认方法只是默认值：被形态替换时要留痕，不能静默消失。"""

    def _stage_methods(self) -> list:
        catalog = sure_engine.methods()
        return [sure_engine._method_view(catalog[item])
                for item in ("discovery-interview", "diary-study", "survey-ua")]

    def test_shape_overrides_stage_default_and_reports_deferred(self) -> None:
        selection = sure_engine.research_method_selection(
            "为什么最近产品激活率下降", self._stage_methods(), stage_defaults=True)
        self.assertEqual("question_shape_over_stage_default",
                         selection["method_choice_basis"])
        self.assertEqual(["analytics-cohort", "telemetry-monitoring"],
                         [item["id"] for item in selection["applicable_methods"]])
        self.assertEqual(["discovery-interview", "diary-study", "survey-ua"],
                         selection["deferred_method_ids"])

    def test_stage_defaults_stand_when_no_shape_matches(self) -> None:
        selection = sure_engine.research_method_selection(
            "帮我看看这个东西", self._stage_methods(), stage_defaults=True)
        self.assertEqual("stage_default", selection["method_choice_basis"])
        self.assertEqual([], selection["deferred_method_ids"])
        self.assertEqual(["discovery-interview", "diary-study", "survey-ua"],
                         [item["id"] for item in selection["applicable_methods"]])

    def test_explicit_methods_win_over_the_shape(self) -> None:
        explicit = self._stage_methods()[:1]
        selection = sure_engine.research_method_selection(
            "为什么最近产品激活率下降", explicit)
        self.assertEqual("explicit", selection["method_choice_basis"])
        self.assertEqual(["discovery-interview"],
                         [item["id"] for item in selection["applicable_methods"]])


class RouteCarriesTheChoice(unittest.TestCase):
    """`askovo route` 的投影必须带上形态与依据，宿主 Agent 才能复核。"""

    def test_route_payload_explains_the_method_choice(self) -> None:
        route = sure_engine.route_request("为什么最近产品激活率下降", domain="software")
        selection = route["method_selection"]
        self.assertEqual("churn-and-funnel", selection["question_shape"])
        self.assertIn(selection["method_choice_basis"],
                      {"question_shape", "question_shape_over_stage_default"})
        self.assertIn("七节点链只在", selection["scope_note"])


if __name__ == "__main__":
    unittest.main()
