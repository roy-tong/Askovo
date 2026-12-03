from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "skills" / "askovo" / "assets"


class DomainPackConsistencyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = {row["id"]: row for row in
                       json.loads((ASSETS / "method-catalog.json")
                                  .read_text(encoding="utf-8"))["methods"]}
        cls.packs = {path.name: json.loads(path.read_text(encoding="utf-8"))
                     for path in sorted((ASSETS / "domain-packs").glob("*.json"))}
        cls.evidence_forms = set()
        for method in cls.catalog.values():
            cls.evidence_forms.update(method.get("evidence_forms") or [])

    def test_every_recommended_method_exists_and_fits_the_stage(self):
        problems = []
        for name, pack in self.packs.items():
            for stage, body in (pack.get("stages") or {}).items():
                for method_id in body.get("methods") or []:
                    method = self.catalog.get(method_id)
                    if method is None:
                        problems.append("%s/%s: unknown method %s" % (name, stage, method_id))
                    elif stage not in (method.get("lifecycle") or []):
                        problems.append("%s/%s: %s lifecycle is %s"
                                        % (name, stage, method_id, method.get("lifecycle")))
        self.assertEqual([], problems)

    def test_no_stage_lists_the_same_method_twice(self):
        for name, pack in self.packs.items():
            for stage, body in (pack.get("stages") or {}).items():
                methods = body.get("methods") or []
                with self.subTest(pack=name, stage=stage):
                    self.assertEqual(len(methods), len(set(methods)))

    def test_default_stage_is_declared(self):
        for name, pack in self.packs.items():
            with self.subTest(pack=name):
                self.assertIn(pack.get("default_stage"), pack.get("stages") or {})

    def test_evidence_plan_uses_known_forms_and_non_empty_targets(self):
        problems = []
        for name, pack in self.packs.items():
            for index, row in enumerate(pack.get("evidence_plan") or [], start=1):
                if not str(row.get("role") or "").strip():
                    problems.append("%s/evidence_plan[%d]: empty role" % (name, index))
                if not str(row.get("target") or "").strip():
                    problems.append("%s/evidence_plan[%d]: empty target" % (name, index))
                unknown = set(row.get("forms") or []) - self.evidence_forms
                if unknown:
                    problems.append("%s/evidence_plan[%d]: unknown forms %s"
                                    % (name, index, sorted(unknown)))
        self.assertEqual([], problems)

    def test_every_pack_has_a_stage_plan(self):
        for name, pack in self.packs.items():
            with self.subTest(pack=name):
                self.assertTrue(pack.get("stages"))
                self.assertTrue(any(body.get("methods")
                                    for body in pack["stages"].values()))


if __name__ == "__main__":
    unittest.main()
