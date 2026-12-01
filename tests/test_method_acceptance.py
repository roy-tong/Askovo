"""A-01：宿主提交的方法选择，必须有可复核的接受/拒绝判定。

复审要求的是「语义路由」：宿主 Agent 自己选方法（它读懂业务问题），Askovo 负责
校验并留痕，而不是再写一个猜意图的引擎。`research_method_selection()` 早就允许
显式方法优先，但它自己声明「这是方法学指引，不是验收判决」——于是拼错的方法、
跨阶段的组合、没有输入的方法、以及要用访谈支撑总体发生率，过去都能一路走到底。

本文件锁定新增判层的行为：

* 未知方法 id / 清空方法 → FAIL，不去猜；
* 偏离问题形态默认方法 → 没有理由就 UNCHECKED（规则 7 要求说明并留痕）；
  默认方法或其子集不需要理由；
* 方法目录声明的证据形态和风险旗 → 缺什么就列出什么，不当作已具备；
* 方法目录明说做不到的主张 → FAIL；没声明支持也没声明不支持的 → UNCHECKED；
* **语义是否最合适永远 UNCHECKED**：结构通过不能冒充「方法选对了」。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "askovo" / "scripts"))

import method_acceptance  # noqa: E402
import sure_engine  # noqa: E402
sys.path.pop(0)


def _check(row, name):
    return next(item for item in row["checks"] if item["check"] == name)


class MethodAcceptanceTests(unittest.TestCase):
    def test_unknown_method_fails_and_lists_the_id(self):
        payload = method_acceptance.assess(
            "为什么用户激活率下降", methods=["analytics-cohort", "not-a-method"])
        self.assertEqual("FAIL", payload["status"])
        self.assertEqual(["not-a-method"], payload["unknown_methods"])
        row = next(item for item in payload["methods"] if item["method_id"] == "not-a-method")
        self.assertEqual("FAIL", _check(row, "method_known")["status"])

    def test_no_methods_is_not_an_empty_pass(self):
        payload = method_acceptance.assess("为什么用户激活率下降", methods=[])
        self.assertEqual("FAIL", payload["status"])
        self.assertIn("空集合", method_acceptance.render(payload))

    def test_default_methods_need_no_reason(self):
        payload = method_acceptance.assess(
            "为什么用户激活率下降", methods=["analytics-cohort", "telemetry-monitoring"])
        self.assertFalse(payload["reason_required"])
        self.assertEqual("matches_question_shape", payload["reason_basis"])

    def test_subset_of_default_also_needs_no_reason(self):
        payload = method_acceptance.assess("为什么用户激活率下降", methods=["analytics-cohort"])
        self.assertFalse(payload["reason_required"])
        self.assertEqual("default_subset", payload["reason_basis"])

    def test_override_without_a_reason_stays_unchecked(self):
        payload = method_acceptance.assess(
            "访谈一下用户对定价的看法", methods=["discovery-interview"])
        self.assertTrue(payload["reason_required"])
        self.assertEqual("unexplained_proposal", payload["reason_basis"])
        self.assertEqual("UNCHECKED", payload["status"])
        self.assertIn("第 7 条", method_acceptance.REASON_RULE)

    def test_override_with_a_reason_is_recorded_and_accepted(self):
        payload = method_acceptance.assess(
            "访谈一下用户对定价的看法", methods=["discovery-interview"],
            reason="定价顾虑需要关键事件叙述，价格实验没有可拒绝的报价对象",
            have=["participants_or_responses"])
        self.assertEqual("host_override", payload["reason_basis"])
        self.assertEqual("PASS", _check(payload["methods"][0], "inputs_present")["status"])
        self.assertEqual("PASS", payload["status"])
        self.assertEqual("READY", payload["execution_readiness"])
        self.assertEqual("HOST_JUDGED", payload["semantic_fit"])
        self.assertEqual("NOT_REQUIRED", payload["independent_review"])
        self.assertIn("关键事件叙述", method_acceptance.render(payload))

    def test_missing_inputs_and_clearances_are_named(self):
        payload = method_acceptance.assess(
            "为什么用户激活率下降", methods=["analytics-cohort"])
        row = payload["methods"][0]
        self.assertEqual("UNCHECKED", _check(row, "inputs_present")["status"])
        self.assertIn("event_pipeline", "、".join(_check(row, "inputs_present")["missing"]))
        self.assertEqual("UNCHECKED", _check(row, "clearances_present")["status"])
        self.assertIn("data_protection_review",
                      "、".join(_check(row, "clearances_present")["missing"]))

    def test_have_list_is_self_reported_not_verified(self):
        payload = method_acceptance.assess(
            "为什么用户激活率下降", methods=["analytics-cohort"],
            have=["event_pipeline", "transaction_records",
                  "production_access_grant", "data_protection_review"])
        self.assertEqual("PASS", _check(payload["methods"][0], "inputs_present")["status"])
        self.assertIn("have_claims", payload["not_checked"])
        self.assertIn("没有被逐项核验", payload["not_checked"]["have_claims"])

    def test_unsupported_claim_fails_against_the_catalog(self):
        payload = method_acceptance.assess(
            "访谈一下用户对定价的看法", methods=["discovery-interview"],
            reason="想先听用户怎么说", have=["participants_or_responses"],
            claims=["performance"])
        row = payload["methods"][0]
        self.assertEqual("FAIL", _check(row, "claim_supported")["status"])
        self.assertEqual("FAIL", payload["status"])

    def test_undeclared_claim_is_unchecked_not_supported(self):
        payload = method_acceptance.assess(
            "访谈一下用户对定价的看法", methods=["discovery-interview"],
            reason="想先听用户怎么说", have=["participants_or_responses"],
            claims=["commercial"])
        self.assertEqual("UNCHECKED",
                         _check(payload["methods"][0], "claim_supported")["status"])

    def test_high_impact_choice_requires_independent_review_without_blocking_structure(self):
        payload = method_acceptance.assess(
            "访谈一下用户对定价的看法", methods=["discovery-interview"],
            reason="需要理解关键事件", have=["participants_or_responses"],
            decision_impact="high")
        self.assertEqual("PASS", payload["structural_validity"])
        self.assertEqual("READY", payload["execution_readiness"])
        self.assertEqual("PENDING", payload["independent_review"])

    def test_semantic_fit_is_never_passed_by_structure(self):
        payload = method_acceptance.assess(
            "为什么用户激活率下降", methods=["analytics-cohort", "telemetry-monitoring"],
            have=["event_pipeline", "transaction_records",
                  "production_access_grant", "data_protection_review"],
            claims=["commercial"])
        self.assertEqual("HOST_JUDGED", payload["semantic_fit"])
        self.assertEqual("HOST_JUDGED",
                         _check(payload["methods"][0], "semantic_fit")["status"])
        self.assertIn("宿主", payload["not_checked"]["semantic_fit"])

    def test_stage_and_domain_mismatch_are_reported(self):
        # packaging-test 只声明 consumer 领域、concept/prototype 阶段
        payload = method_acceptance.assess(
            "包装上的宣称会不会被误读", methods=["packaging-test"],
            reason="需要货架发现与宣称理解", stage="pricing", domain="software")
        row = payload["methods"][0]
        self.assertEqual("UNCHECKED", _check(row, "stage_fit")["status"])
        self.assertEqual("UNCHECKED", _check(row, "domain_fit")["status"])

    def test_conclusion_boundary_always_comes_from_the_catalog(self):
        payload = method_acceptance.assess(
            "访谈一下用户对定价的看法", methods=["discovery-interview"],
            reason="先理解场景")
        boundaries = payload["methods"][0]["conclusion_boundary"]
        self.assertIn("population_prevalence", boundaries)
        self.assertIn("population_prevalence", method_acceptance.render(payload))

    def test_input_table_covers_every_evidence_form_in_the_catalog(self):
        catalog = sure_engine.methods()
        forms = {form for method in catalog.values()
                 for form in method.get("evidence_forms") or []}
        self.assertEqual(set(), forms - set(method_acceptance.INPUT_BY_EVIDENCE_FORM))

    def test_risk_flag_table_covers_every_flag_in_the_catalog(self):
        catalog = sure_engine.methods()
        flags = {flag for method in catalog.values()
                 for flag in method.get("risk_flags") or []}
        self.assertEqual(set(), flags - set(method_acceptance.CLEARANCE_BY_RISK_FLAG))

    def test_unknown_alternates_are_reported_separately(self):
        payload = method_acceptance.assess(
            "为什么用户激活率下降", methods=["analytics-cohort"],
            alternates=["telemetry-monitoring", "guessed-method"])
        self.assertEqual(["guessed-method"], payload["unknown_alternates"])
        self.assertEqual([], payload["unknown_methods"])


if __name__ == "__main__":
    unittest.main()
