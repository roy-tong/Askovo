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
* **语义是否最合适始终 HOST_JUDGED**：结构通过不能冒充「方法选对了」。
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "askovo" / "scripts"))

import diary_study  # noqa: E402
import landing_experiment  # noqa: E402
import method_acceptance  # noqa: E402
import prototype_experiment  # noqa: E402
import sure_engine  # noqa: E402
import survey_experiment  # noqa: E402
sys.path.pop(0)


def _check(row, name):
    return next(item for item in row["checks"] if item["check"] == name)


class MethodAcceptanceTests(unittest.TestCase):
    def test_named_method_review_is_bound_and_separate_from_execution(self):
        options = {"methods": ["survey-ua"], "reason": "measure candidate uptake",
                   "decision_impact": "high"}
        pending = method_acceptance.assess("What do users choose?", **options)
        self.assertEqual("PENDING", pending["independent_review"])
        self.assertFalse(pending["decision_ready"])
        self.assertIn("independent_review_pending", pending["decision_blockers"])
        receipt = {
            "basis": pending["independent_review_basis"], "researcher": "owner",
            "researcher_role": "product lead", "reviewer": "method-specialist",
            "reviewer_role": "independent method reviewer",
            "reviewer_org": "external review group", "researcher_org": "product team",
            "conflict_statement": "no financial or reporting relationship",
            "access_scope": ["method check", "study evidence"], "decision": "ACCEPTED",
            "reviewed_at": "2026-12-09T10:00:00+08:00",
            "note": "The scope matches the registered population."}
        reviewed = method_acceptance.assess("What do users choose?", independent_receipt=receipt, **options)
        self.assertEqual("ACCEPTED", reviewed["independent_review"])
        self.assertFalse(reviewed["independence"]["identity_verified"])
        self.assertEqual("named_attestation", reviewed["independence"]["basis"])
        self.assertEqual("DIFFERENT_ORG", reviewed["independence"]["org_relation"])
        self.assertEqual(pending["execution_readiness"], reviewed["execution_readiness"])
        with self.assertRaisesRegex(ValueError, "different method check"):
            method_acceptance.assess("Changed question", independent_receipt=receipt, **options)
        with self.assertRaisesRegex(ValueError, "distinct"):
            method_acceptance.assess("What do users choose?",
                                     independent_receipt=dict(receipt, reviewer=" OWNER "), **options)
        with self.assertRaisesRegex(ValueError, "conflict-of-interest"):
            method_acceptance.assess(
                "What do users choose?",
                independent_receipt=dict(receipt, conflict_statement=""), **options)
        with self.assertRaisesRegex(ValueError, "roles"):
            method_acceptance.assess(
                "What do users choose?",
                independent_receipt=dict(receipt, reviewer_role=""), **options)
        with self.assertRaisesRegex(ValueError, "actually accessed"):
            method_acceptance.assess(
                "What do users choose?",
                independent_receipt=dict(receipt, access_scope=[]), **options)
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            method_acceptance.assess(
                "What do users choose?",
                independent_receipt=dict(receipt, reviewed_at="2026-12-09T10:00:00"), **options)
        unknown_org = method_acceptance.assess(
            "What do users choose?",
            independent_receipt={key: value for key, value in receipt.items()
                                 if key not in ("reviewer_org", "researcher_org")}, **options)
        self.assertEqual("UNKNOWN", unknown_org["independence"]["org_relation"])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def have_for(self, method_id):
        required = method_acceptance.required_inputs(sure_engine.methods()[method_id])
        return required["inputs"] + required["clearances"]

    def assess_execution(self, method_id, path, **changes):
        kwargs = {
            "reason": "the fixture records actual local execution",
            "have": self.have_for(method_id),
            "execution_receipts": [(method_id, str(path))],
        }
        kwargs.update(changes)
        return method_acceptance.assess("本地方法是否实际执行", methods=[method_id], **kwargs)

    def make_import(self, method_id="discovery-interview", record_id="R1", name=""):
        study = self.root / ("study-" + (name or record_id))
        (study / "02-data").mkdir(parents=True)
        (study / "01-sources").mkdir()
        (study / "study.json").write_text(json.dumps({"product_domain": "software"}),
                                          encoding="utf-8")
        source = self.root / ((name or record_id) + ".jsonl")
        source.write_text(json.dumps({
            "record_id": record_id, "text": "A specific observed research event",
            "method_id": method_id, "evidence_form": "self_report",
        }) + "\n", encoding="utf-8")
        sure_engine.import_material(study, source, method_id=method_id)
        return study

    def make_collection(self, records=1, name="collection"):
        study = self.root / name
        (study / "02-data").mkdir(parents=True)
        (study / "01-sources").mkdir()
        (study / "study.json").write_text(json.dumps({"study_id": name}), encoding="utf-8")
        raw_records = [{"id": "raw-1", "text": "Observed public research text"}
                       for _ in range(records)]
        normalized = [sure_engine._normalize_platform_record(raw, "hackernews", "run-1", "fixture")
                      for raw in raw_records]
        written = sure_engine._write_run(
            study, "hackernews", "run-1", normalized,
            {"stop_reason": "completed", "requested_records": records}, raw_records)
        return Path(written["manifest"])

    def make_survey(self, responses=1, name="survey"):
        root = self.root / name
        spec = {
            "schema": survey_experiment.SCHEMA, "survey_id": name, "title": "Local survey",
            "context_key": "method-check", "consent_notice": "local fixture",
            "registered_by": "owner", "registered_at": "2026-11-24T00:00:00Z",
            "max_responses": 2,
            "questions": [{"question_id": "q1", "text": "What happened?", "kind": "text"}],
        }
        survey_experiment.create(spec, root)
        if responses:
            with survey_experiment._connect(root) as connection:
                connection.execute("INSERT INTO participants(participant_id,created_at) VALUES('p1','2026-11-25')")
            survey_experiment._submit(root, spec, "p1", {"q1": "Observed answer"})
        return root

    def make_landing(self, exposures=1, name="landing"):
        root = self.root / name
        spec = {
            "schema": landing_experiment.SCHEMA, "experiment_id": name,
            "hypothesis": {"statement": "B beats A", "falsification_condition": "B does not beat A"},
            "registered_by": "owner", "registered_at": "2026-11-24T00:00:00Z",
            "conversion_definition": "registration", "consent_notice": "local fixture",
            "max_exposures": 2, "population": "local fixture", "planned_sample_per_arm": 1,
            "window": {"start": "2020-01-01T00:00:00Z", "end": "2030-01-01T00:00:00Z"},
            "comparability": {"same_task_set": True, "same_acceptance_rubric": True,
                              "same_budget": True, "controlled_variables": [], "known_differences": []},
            "variants": [
                {"arm_id": "control", "role": "control", "title": "A", "body": "A", "cta_label": "Go"},
                {"arm_id": "treatment", "role": "treatment", "title": "B", "body": "B", "cta_label": "Go"},
            ],
        }
        landing_experiment.create(spec, root)
        if exposures:
            with landing_experiment._connect(root) as connection:
                connection.execute(
                    "INSERT INTO assignments(participant_id,arm_id,assigned_at) VALUES('p1','control','2026-11-25')")
            landing_experiment._record_event(root, name, "p1", "control", "exposure",
                                             at="2026-11-25T10:00:00Z")
        return root

    def make_prototype(self, observations=1, name="prototype"):
        root = self.root / name
        spec = {
            "schema": prototype_experiment.SCHEMA, "experiment_id": name,
            "hypothesis": {"statement": "Users complete it", "falsification_condition": "They cannot"},
            "registered_by": "owner", "registered_at": "2026-11-24T00:00:00Z",
            "population": "local fixture", "planned_sample_per_arm": 1, "max_participants": 2,
            "window": {"start": "2026-11-24T00:00:00Z", "end": "2026-11-30T00:00:00Z"},
            "comparability": {"same_task_set": True, "same_acceptance_rubric": True,
                              "same_budget": True, "controlled_variables": [], "known_differences": []},
            "consent_notice": "local fixture",
            "tasks": [{"task_id": "task-1", "instruction": "Complete it", "success_criteria": "Saved"}],
        }
        prototype_experiment.create(spec, root)
        if observations:
            prototype_experiment.import_observations(root, [{
                "observation_id": "obs-1", "participant_ref": "p1", "task_id": "task-1",
                "observed_at": "2026-11-25T10:00:00Z", "success": True,
                "duration_seconds": 30, "assistance_required": False, "error_count": 0,
                "source_ref": "local:obs-1", "consent_ref": "consent-1", "observed_by": "observer",
            }], imported_by="owner")
        return root

    def make_diary(self, entries=1, name="diary"):
        root = self.root / name
        spec = {
            "schema": diary_study.SCHEMA, "study_id": name, "objective": "Observe days",
            "prompt": "What happened?", "consent_notice": "local fixture",
            "registered_by": "owner", "registered_at": "2026-11-24T00:00:00Z",
            "window": {"start": "2026-11-24T00:00:00Z", "end": "2026-11-30T00:00:00Z"},
            "schedule": ["2026-11-25"],
            "participants": [{"participant_ref": "p1", "screening_ref": "screening:p1"}],
        }
        diary_study.create(spec, root)
        if entries:
            diary_study.import_entries(root, [{
                "entry_id": "entry-1", "participant_ref": "p1", "scheduled_date": "2026-11-25",
                "submitted_at": "2026-11-25T20:00:00Z", "response": "Observed diary event",
                "source_ref": "local:entry-1", "consent_ref": "consent:p1", "consent_state": "accepted",
            }], imported_by="owner")
        return root

    @staticmethod
    def snapshot(root):
        return {str(path.relative_to(root)): path.read_bytes()
                for path in Path(root).rglob("*") if path.is_file()}

    def test_unknown_method_fails_and_lists_the_id(self):
        payload = method_acceptance.assess(
            "为什么用户激活率下降", methods=["analytics-cohort", "not-a-method"])
        self.assertEqual("FAIL", payload["status"])
        self.assertEqual(["not-a-method"], payload["unknown_methods"])
        row = next(item for item in payload["methods"] if item["method_id"] == "not-a-method")
        self.assertEqual("FAIL", _check(row, "method_known")["status"])
        self.assertEqual("BLOCKED", payload["execution_readiness"])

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
        self.assertEqual("PASS", payload["structural_validity"])
        self.assertEqual("NOT_READY", payload["execution_readiness"])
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

    def test_have_list_is_a_declaration_and_is_not_sufficient_for_ready(self):
        payload = method_acceptance.assess(
            "为什么用户激活率下降", methods=["analytics-cohort"],
            have=["event_pipeline", "transaction_records",
                  "production_access_grant", "data_protection_review"])
        self.assertEqual("PASS", _check(payload["methods"][0], "inputs_present")["status"])
        self.assertEqual("PASS", payload["structural_validity"])
        self.assertEqual("NOT_READY", payload["execution_readiness"])
        self.assertIn("have_claims", payload["not_checked"])
        self.assertIn("声明", payload["not_checked"]["have_claims"])
        self.assertEqual("UNCHECKED", payload["methods"][0]["verification"]["status"])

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
        self.assertEqual("NOT_READY", payload["execution_readiness"])
        self.assertEqual("PENDING", payload["independent_review"])

    def test_independent_review_basis_binds_raw_evidence_hashes(self):
        study = self.make_import()
        first = method_acceptance.assess(
            "访谈是否发生", methods=["discovery-interview"],
            reason="fixture", have=["participants_or_responses"],
            material_refs=[("discovery-interview", str(study), "R1")],
            decision_impact="high")
        self.assertTrue(first["evidence_binding"])
        hashes = first["evidence_binding"][0]["hashes"]
        self.assertIn("record_sha256", hashes)
        self.assertIn("raw_sha256", hashes)
        raw = next((study / "02-data" / "raw").glob("*.jsonl"))
        raw.write_text(raw.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        second = method_acceptance.assess(
            "访谈是否发生", methods=["discovery-interview"],
            reason="fixture", have=["participants_or_responses"],
            material_refs=[("discovery-interview", str(study), "R1")],
            decision_impact="high")
        self.assertNotEqual(first["independent_review_basis"],
                            second["independent_review_basis"])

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

    def test_imported_material_is_verified_by_method_and_raw_bytes(self):
        study = self.make_import()
        evidence_path = study / "02-data/evidence.jsonl"
        record = json.loads(evidence_path.read_text(encoding="utf-8").splitlines()[0])
        external_raw = self.root / "R1.jsonl"
        record["source_ref"] = str(external_raw)
        evidence_path.write_text(json.dumps(record) + "\n", encoding="utf-8")
        before = self.snapshot(study)
        raw_before = external_raw.read_bytes()
        payload = method_acceptance.assess(
            "访谈材料是否已执行", methods=["discovery-interview"],
            reason="verified imported material", have=self.have_for("discovery-interview"),
            material_refs=[("discovery-interview", str(study), "R1")])
        self.assertEqual("PASS", payload["structural_validity"])
        self.assertEqual("READY", payload["execution_readiness"])
        result = payload["methods"][0]["verification"]["material_refs"][0]
        self.assertEqual("PASS", result["status"])
        self.assertEqual("imported_record", result["kind"])
        self.assertEqual(before, self.snapshot(study))
        self.assertEqual(raw_before, external_raw.read_bytes())

    def test_material_ref_rejects_missing_record_cross_method_and_missing_raw_bytes(self):
        study = self.make_import()
        cases = [
            ("missing_record", "discovery-interview", "missing"),
            ("cross_method", "survey-ua", "R1"),
        ]
        for name, method_id, record_id in cases:
            with self.subTest(name=name):
                payload = method_acceptance.assess(
                    "材料引用是否可核验", methods=[method_id], reason="fixture",
                    have=self.have_for(method_id),
                    material_refs=[(method_id, str(study), record_id)])
                self.assertEqual("PASS", payload["structural_validity"])
                self.assertEqual("NOT_READY", payload["execution_readiness"])
                self.assertEqual("UNCHECKED",
                                 payload["methods"][0]["verification"]["material_refs"][0]["status"])
        evidence_path = study / "02-data/evidence.jsonl"
        record = json.loads(evidence_path.read_text(encoding="utf-8").splitlines()[0])
        raw_path = Path(record["source_ref"])
        raw_path.unlink()
        before = self.snapshot(study)
        payload = method_acceptance.assess(
            "访谈材料是否已执行", methods=["discovery-interview"], reason="fixture",
            have=self.have_for("discovery-interview"),
            material_refs=[("discovery-interview", str(study), "R1")])
        self.assertEqual("NOT_READY", payload["execution_readiness"])
        self.assertIn("raw", payload["methods"][0]["verification"]["material_refs"][0]["detail"])
        self.assertEqual(before, self.snapshot(study))
        self.assertFalse(raw_path.exists())

    def test_collection_manifest_requires_non_empty_raw_receipt(self):
        manifest = self.make_collection()
        document = json.loads(manifest.read_text(encoding="utf-8"))
        external_raw = self.root / "external-collection.jsonl"
        external_raw.write_bytes(Path(document["raw_file"]).read_bytes())
        document["raw_file"] = str(external_raw)
        manifest.write_text(json.dumps(document), encoding="utf-8")
        study_before = self.snapshot(manifest.parents[2])
        raw_before = external_raw.read_bytes()
        payload = self.assess_execution("desk-secondary-research", manifest)
        self.assertEqual("READY", payload["execution_readiness"])
        receipt = payload["methods"][0]["verification"]["execution_receipts"][0]
        self.assertEqual("collection_manifest", receipt["kind"])
        self.assertEqual(1, receipt["observed_count"])
        self.assertEqual(study_before, self.snapshot(manifest.parents[2]))
        self.assertEqual(raw_before, external_raw.read_bytes())
        empty = self.make_collection(records=0, name="empty-collection")
        payload = self.assess_execution("desk-secondary-research", empty)
        self.assertEqual("NOT_READY", payload["execution_readiness"])

    def assess_collection_material(self, manifest):
        study = manifest.parents[2]
        normalized_path = study / "02-data/normalized.jsonl"
        record = json.loads(normalized_path.read_text(encoding="utf-8").splitlines()[0])
        return method_acceptance.assess(
            "采集材料是否绑定原始记录", methods=["desk-secondary-research"], reason="fixture",
            have=self.have_for("desk-secondary-research"),
            material_refs=[("desk-secondary-research", str(study), record["record_id"])])

    def test_collection_receipt_rejects_object_only_and_unrelated_run_raw_rows(self):
        for name, raw in (
                ("object-only", {}),
                ("unrelated-run", {"collection_run_id": "other-run", "source_record_id": "raw-1",
                                   "text": "Unrelated content"})):
            with self.subTest(name=name):
                manifest = self.make_collection(name=name)
                document = json.loads(manifest.read_text(encoding="utf-8"))
                Path(document["raw_file"]).write_text(json.dumps(raw) + "\n", encoding="utf-8")
                payload = self.assess_execution("desk-secondary-research", manifest)
                self.assertEqual("NOT_READY", payload["execution_readiness"])

    def test_collection_receipt_rejects_mismatched_manifest_run_identity(self):
        manifest = self.make_collection(name="mismatched-manifest")
        document = json.loads(manifest.read_text(encoding="utf-8"))
        document["run_id"] = "other-run"
        manifest.write_text(json.dumps(document), encoding="utf-8")
        payload = self.assess_execution("desk-secondary-research", manifest)
        self.assertEqual("NOT_READY", payload["execution_readiness"])

    def test_collection_observed_count_comes_from_qualifying_raw_rows(self):
        manifest = self.make_collection(name="count-from-raw")
        document = json.loads(manifest.read_text(encoding="utf-8"))
        document["reached_records"] = 99
        manifest.write_text(json.dumps(document), encoding="utf-8")
        raw_path = Path(document["raw_file"])
        valid = json.loads(raw_path.read_text(encoding="utf-8").splitlines()[0])
        raw_path.write_text(json.dumps({}) + "\n" + json.dumps(valid) + "\n", encoding="utf-8")
        payload = self.assess_execution("desk-secondary-research", manifest)
        self.assertEqual("READY", payload["execution_readiness"])
        receipt = payload["methods"][0]["verification"]["execution_receipts"][0]
        self.assertEqual(1, receipt["observed_count"])

    def test_collected_material_requires_selected_run_record_and_nonempty_contents(self):
        for name, selected_text, raw in (
                ("unrelated-raw-record", None,
                 {"collection_run_id": "run-1", "source_record_id": "another", "text": "Other text"}),
                ("empty-selected-text", "", None),
                ("empty-raw-text", None,
                 {"collection_run_id": "run-1", "source_record_id": "raw-1", "text": ""})):
            with self.subTest(name=name):
                manifest = self.make_collection(name=name)
                study = manifest.parents[2]
                if selected_text is not None:
                    normalized_path = study / "02-data/normalized.jsonl"
                    selected = json.loads(normalized_path.read_text(encoding="utf-8").splitlines()[0])
                    selected["text"] = selected_text
                    normalized_path.write_text(json.dumps(selected) + "\n", encoding="utf-8")
                if raw is not None:
                    document = json.loads(manifest.read_text(encoding="utf-8"))
                    Path(document["raw_file"]).write_text(json.dumps(raw) + "\n", encoding="utf-8")
                payload = self.assess_collection_material(manifest)
                self.assertEqual("NOT_READY", payload["execution_readiness"])

    def test_imported_material_requires_matching_nonempty_raw_record(self):
        for name, raw in (
                ("object-only", {}),
                ("unrelated-record", {"record_id": "R2", "text": "Other text"}),
                ("empty-raw-text", {"record_id": "R1", "text": ""})):
            with self.subTest(name=name):
                study = self.make_import(record_id="R1", name="import-" + name)
                evidence_path = study / "02-data/evidence.jsonl"
                selected = json.loads(evidence_path.read_text(encoding="utf-8").splitlines()[0])
                Path(selected["source_ref"]).write_text(json.dumps(raw) + "\n", encoding="utf-8")
                before = self.snapshot(study)
                payload = method_acceptance.assess(
                    "导入材料是否绑定原始记录", methods=["discovery-interview"], reason="fixture",
                    have=self.have_for("discovery-interview"),
                    material_refs=[("discovery-interview", str(study), "R1")])
                self.assertEqual("NOT_READY", payload["execution_readiness"])
                self.assertEqual(before, self.snapshot(study))

    def test_shallow_collection_manifest_path_is_not_ready_instead_of_raising(self):
        document = {"collection_run_id": "run-1", "run_id": "run-1",
                    "reached_records": 1, "raw_file": "/raw.jsonl"}
        with mock.patch.object(Path, "read_text", return_value=json.dumps(document)):
            result = method_acceptance._verify_collection("desk-secondary-research", Path("/manifest.json"))
        self.assertEqual("UNCHECKED", result["status"])

    class _FakeDocuments:
        def __init__(self, text, pages=None):
            self.text = text
            self.pages = pages

        def parse(self, path):
            document = {"text": self.text, "tables": [], "backend": "fake"}
            if self.pages is not None:
                document["pages"] = self.pages
            return document

    def make_binary_import(self, text, name="binary", locator=None, hash_value=""):
        study = self.root / ("study-" + name)
        (study / "02-data").mkdir(parents=True)
        (study / "01-sources").mkdir()
        (study / "study.json").write_text(json.dumps({"product_domain": "software"}),
                                          encoding="utf-8")
        raw = self.root / (name + ".pdf")
        raw.write_bytes(b"%PDF-1.4\nfixture\n%%EOF\n")
        record = {"record_id": "B1", "text": text, "method_id": "discovery-interview",
                  "evidence_form": "self_report", "source_ref": str(raw)}
        if locator:
            record["source_locator"] = locator
        if hash_value:
            record["source_sha256"] = hash_value
        (study / "02-data/evidence.jsonl").write_text(
            json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
        return study, raw

    def set_binary_hash(self, study, raw):
        import hashlib
        evidence = study / "02-data/evidence.jsonl"
        record = json.loads(evidence.read_text(encoding="utf-8").splitlines()[0])
        record["source_sha256"] = "sha256:" + hashlib.sha256(raw.read_bytes()).hexdigest()
        evidence.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")

    def verify_binary(self, study):
        return method_acceptance.assess(
            "二进制材料是否可核验", methods=["discovery-interview"], reason="fixture",
            have=self.have_for("discovery-interview"),
            material_refs=[("discovery-interview", str(study), "B1")])

    def material_result(self, payload):
        return payload["methods"][0]["verification"]["material_refs"][0]

    def test_binary_document_without_parser_stays_unchecked(self):
        study, _ = self.make_binary_import("供应商账单显示本季度多收 270 美元")
        with mock.patch.object(method_acceptance.shared_capabilities,
                               "content_module", return_value=None):
            payload = self.verify_binary(study)
        result = self.material_result(payload)
        self.assertEqual("UNCHECKED", result["status"])
        self.assertIn("parser", result["detail"])
        self.assertEqual("NOT_READY", payload["execution_readiness"])

    def test_binary_document_content_mismatch_stays_unchecked(self):
        study, _ = self.make_binary_import("供应商账单显示本季度多收 270 美元")
        fake = self._FakeDocuments("完全不相关的季度总结")
        with mock.patch.object(method_acceptance.shared_capabilities,
                               "content_module", return_value=fake):
            payload = self.verify_binary(study)
        result = self.material_result(payload)
        self.assertEqual("UNCHECKED", result["status"])
        self.assertIn("differs", result["detail"])

    def test_binary_document_parser_error_stays_unchecked(self):
        study, _ = self.make_binary_import("供应商账单显示本季度多收 270 美元")
        fake = mock.Mock()
        fake.parse.side_effect = RuntimeError("corrupt pdf")
        with mock.patch.object(method_acceptance.shared_capabilities,
                               "content_module", return_value=fake):
            payload = self.verify_binary(study)
        result = self.material_result(payload)
        self.assertEqual("UNCHECKED", result["status"])
        self.assertIn("cannot be parsed", result["detail"])

    def test_binary_document_hash_mismatch_stays_unchecked(self):
        study, _ = self.make_binary_import(
            "供应商账单显示本季度多收 270 美元", hash_value="sha256:deadbeef")
        fake = self._FakeDocuments("供应商账单显示本季度多收 270 美元")
        with mock.patch.object(method_acceptance.shared_capabilities,
                               "content_module", return_value=fake):
            payload = self.verify_binary(study)
        result = self.material_result(payload)
        self.assertEqual("UNCHECKED", result["status"])
        self.assertIn("hash", result["detail"])
        self.assertTrue(result["document_sha256"].startswith("sha256:"))

    def test_binary_document_content_and_hash_match_is_ready(self):
        text = "供应商账单显示本季度多收 270 美元"
        study, raw = self.make_binary_import(text)
        self.set_binary_hash(study, raw)
        fake = self._FakeDocuments("年度报告。\n\n" + text)
        with mock.patch.object(method_acceptance.shared_capabilities,
                               "content_module", return_value=fake):
            payload = self.verify_binary(study)
        result = self.material_result(payload)
        self.assertEqual("PASS", result["status"])
        self.assertEqual("fake", result["parser"])
        self.assertTrue(result["document_sha256"].startswith("sha256:"))
        self.assertEqual("READY", payload["execution_readiness"])

    def test_binary_page_locator_requires_page_text(self):
        text = "供应商账单显示本季度多收 270 美元"
        study, _ = self.make_binary_import(
            text, locator={"page": 2, "quote": text})
        no_pages = self._FakeDocuments("封面\n\n" + text)
        with mock.patch.object(method_acceptance.shared_capabilities,
                               "content_module", return_value=no_pages):
            payload = self.verify_binary(study)
        self.assertEqual("UNCHECKED", self.material_result(payload)["status"])
        with_pages = self._FakeDocuments(text, pages=["封面", text])
        with mock.patch.object(method_acceptance.shared_capabilities,
                               "content_module", return_value=with_pages):
            payload = self.verify_binary(study)
        self.assertEqual("PASS", self.material_result(payload)["status"])
        self.assertTrue(self.material_result(payload)["page_verified"])

    def test_one_verified_record_is_observed_but_not_sufficient(self):
        study = self.make_import()
        payload = method_acceptance.assess(
            "访谈材料是否已执行", methods=["discovery-interview"], reason="fixture",
            have=self.have_for("discovery-interview"),
            material_refs=[("discovery-interview", str(study), "R1")])
        row = payload["methods"][0]
        self.assertEqual("PASS", row["stages"]["method_applicable"]["status"])
        self.assertEqual("PASS", row["stages"]["ready_to_execute"]["status"])
        self.assertEqual("PASS", row["stages"]["evidence_observed"]["status"])
        self.assertEqual("UNCHECKED", row["stages"]["evidence_sufficient"]["status"])
        self.assertIn("门槛", row["stages"]["evidence_sufficient"]["detail"])
        self.assertEqual("NOT_RUN", row["stages"]["decision_delivered"]["status"])
        self.assertEqual("UNCHECKED", payload["stages"]["evidence_sufficient"])
        self.assertEqual("READY", payload["execution_readiness"])

    def test_declared_threshold_controls_sufficiency(self):
        study = self.make_import()
        kwargs = dict(
            methods=["discovery-interview"], reason="fixture",
            have=self.have_for("discovery-interview"),
            material_refs=[("discovery-interview", str(study), "R1")])
        below = method_acceptance.assess(
            "访谈材料是否已执行",
            sufficiency={"min_observed_units": 2, "basis": "两位独立受访者"}, **kwargs)
        self.assertEqual("UNCHECKED",
                         below["methods"][0]["stages"]["evidence_sufficient"]["status"])
        self.assertIn("低于声明门槛 2",
                      below["methods"][0]["stages"]["evidence_sufficient"]["detail"])
        met = method_acceptance.assess(
            "访谈材料是否已执行",
            sufficiency={"min_observed_units": 1, "basis": "单次深访足够回答这个问题"}, **kwargs)
        self.assertEqual("PASS", met["methods"][0]["stages"]["evidence_sufficient"]["status"])
        self.assertIn("不代表代表性",
                      met["methods"][0]["stages"]["evidence_sufficient"]["detail"])

    def test_structural_pass_without_material_is_ready_to_execute_only(self):
        payload = method_acceptance.assess(
            "访谈材料是否已执行", methods=["discovery-interview"], reason="fixture",
            have=self.have_for("discovery-interview"))
        row = payload["methods"][0]
        self.assertEqual("PASS", row["stages"]["ready_to_execute"]["status"])
        self.assertEqual("UNCHECKED", row["stages"]["evidence_observed"]["status"])
        self.assertEqual("NOT_READY", payload["execution_readiness"])

    def test_missing_inputs_block_ready_to_execute(self):
        payload = method_acceptance.assess(
            "访谈材料是否已执行", methods=["discovery-interview"], reason="fixture",
            have=[])
        row = payload["methods"][0]
        self.assertEqual("UNCHECKED", row["stages"]["ready_to_execute"]["status"])
        self.assertIn("participants_or_responses",
                      row["stages"]["ready_to_execute"]["missing_inputs"])



    def test_all_local_runtime_receipts_are_nonempty_read_only_and_sanitized(self):
        cases = [
            ("survey-ua", self.make_survey()),
            ("ab-test", self.make_landing()),
            ("prototype-usability", self.make_prototype()),
            ("diary-study", self.make_diary()),
        ]
        for method_id, run_dir in cases:
            with self.subTest(method_id=method_id):
                before = self.snapshot(run_dir)
                payload = self.assess_execution(method_id, run_dir)
                self.assertEqual("PASS", payload["structural_validity"])
                self.assertEqual("READY", payload["execution_readiness"])
                receipt = payload["methods"][0]["verification"]["execution_receipts"][0]
                self.assertEqual("PASS", receipt["status"])
                self.assertEqual(1, receipt["observed_count"])
                self.assertEqual(before, self.snapshot(run_dir))
                serialized = json.dumps(payload, ensure_ascii=False)
                self.assertNotIn("Observed answer", serialized)
                self.assertNotIn("Observed diary event", serialized)
                self.assertNotIn('"p1"', serialized)

    def test_runtime_verification_explicitly_closes_read_only_sqlite_connections(self):
        survey = self.make_survey()
        connections = []
        real_connect = sqlite3.connect

        class TrackingConnection(sqlite3.Connection):
            closed = False

            def close(self):
                self.closed = True
                super().close()

        def tracked_connect(*args, **kwargs):
            kwargs["factory"] = TrackingConnection
            connection = real_connect(*args, **kwargs)
            connections.append(connection)
            return connection

        with mock.patch.object(method_acceptance.sqlite3, "connect", side_effect=tracked_connect):
            payload = self.assess_execution("survey-ua", survey)
        self.assertEqual("READY", payload["execution_readiness"])
        self.assertTrue(connections)
        self.assertTrue(all(connection.closed for connection in connections))

    def test_empty_runtime_receipts_do_not_make_methods_ready(self):
        cases = [
            ("survey-ua", self.make_survey(responses=0, name="empty-survey")),
            ("ab-test", self.make_landing(exposures=0, name="empty-landing")),
            ("prototype-usability", self.make_prototype(observations=0, name="empty-prototype")),
            ("diary-study", self.make_diary(entries=0, name="empty-diary")),
        ]
        for method_id, run_dir in cases:
            with self.subTest(method_id=method_id):
                before = self.snapshot(run_dir)
                payload = self.assess_execution(method_id, run_dir)
                self.assertEqual("PASS", payload["structural_validity"])
                self.assertEqual("NOT_READY", payload["execution_readiness"])
                self.assertEqual(before, self.snapshot(run_dir))

    def test_runtime_receipt_cannot_be_bound_to_another_method(self):
        survey = self.make_survey()
        payload = self.assess_execution("diary-study", survey)
        self.assertEqual("NOT_READY", payload["execution_readiness"])
        receipt = payload["methods"][0]["verification"]["execution_receipts"][0]
        self.assertEqual("UNCHECKED", receipt["status"])
        self.assertIn("bound", receipt["detail"])

    def test_multiple_methods_require_distinct_verified_artifacts(self):
        shared = self.make_survey(name="shared-survey")
        methods = ["survey-ua", "concept-test"]
        have = self.have_for("survey-ua") + self.have_for("concept-test")
        payload = method_acceptance.assess(
            "两个方法是否分别执行", methods=methods, reason="distinct execution", have=have,
            execution_receipts=[("survey-ua", str(shared)), ("concept-test", str(shared))])
        self.assertEqual("NOT_READY", payload["execution_readiness"])
        for row in payload["methods"]:
            self.assertIn("distinct", row["verification"]["execution_receipts"][0]["detail"])
        second = self.make_survey(name="second-survey")
        payload = method_acceptance.assess(
            "两个方法是否分别执行", methods=methods, reason="distinct execution", have=have,
            execution_receipts=[("survey-ua", str(shared)), ("concept-test", str(second))])
        self.assertEqual("READY", payload["execution_readiness"])

    def test_receipt_does_not_replace_have_declarations(self):
        survey = self.make_survey()
        payload = self.assess_execution("survey-ua", survey, have=[])
        self.assertEqual("UNCHECKED", payload["structural_validity"])
        self.assertEqual("NOT_READY", payload["execution_readiness"])

    def test_verified_high_impact_method_keeps_review_and_host_boundaries(self):
        survey = self.make_survey()
        payload = self.assess_execution("survey-ua", survey, decision_impact="high")
        self.assertEqual("READY", payload["execution_readiness"])
        self.assertEqual("HOST_JUDGED", payload["semantic_fit"])
        self.assertEqual("PENDING", payload["independent_review"])
        self.assertFalse(payload["decision_ready"])
        self.assertIn("independent_review_pending", payload["decision_blockers"])
        self.assertTrue(payload["evidence_binding"])
        self.assertTrue(all(item["hashes"] for item in payload["evidence_binding"]))

    def test_malformed_paths_and_refs_are_not_ready_without_mutating_inputs(self):
        malformed = self.root / "malformed.json"
        malformed.write_text("{not-json", encoding="utf-8")
        payload = self.assess_execution("survey-ua", malformed)
        self.assertEqual("PASS", payload["structural_validity"])
        self.assertEqual("NOT_READY", payload["execution_readiness"])
        self.assertEqual("{not-json", malformed.read_text(encoding="utf-8"))
        for refs in (
                {"material_refs": [("survey-ua", "only-two-fields")]},
                {"execution_receipts": ["ab"]}):
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                method_acceptance.assess(
                    "bad ref", methods=["survey-ua"], reason="fixture",
                    have=self.have_for("survey-ua"), **refs)

    def test_cli_accepts_repeatable_material_and_execution_references(self):
        study = self.make_import()
        survey = self.make_survey()
        command = [
            sys.executable, str(ROOT / "skills/askovo/scripts/askovo.py"), "method-check",
            "两个方法是否都有观察", "--method", "discovery-interview", "--method", "survey-ua",
            "--reason", "one imported material and one local run", "--have", "participants_or_responses",
            "--material-ref", "discovery-interview", str(study), "R1",
            "--execution-receipt", "survey-ua", str(survey), "--json",
        ]
        result = subprocess.run(command, check=False, capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr + result.stdout)
        payload = json.loads(result.stdout)
        self.assertEqual("PASS", payload["structural_validity"])
        self.assertEqual("READY", payload["execution_readiness"])


if __name__ == "__main__":
    unittest.main()
