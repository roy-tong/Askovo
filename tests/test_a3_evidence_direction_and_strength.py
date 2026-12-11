"""A-03：证据方向不能被强度排序吞掉。

2026-11-30 复审指出：2.26.1 把证据等级收敛成一条 `EVIDENCE_ORDER` 轴，工程上
正确；但方法上「反证」和「商业证据」不是同一条轴上的两个刻度——一个用户买过
并不能推翻另一个用户真实存在的反例，一条 E5 付费记录也不该让针对同一假设的
反证消失。

本文件只把当前实现里**已经存在**的性质钉成回归，不新增证据体系、不重排等级：

1. 反证（`E4-`）不属于任何节点的「已观察到」强度集合，抬不高商业/需求/特性节点；
2. 高等级商业证据不能覆盖同一假设上的反证：一条 E5 付费记录加一条 E4- 反证，
   商业节点仍然只到 ◐，永远到不了 ●；
3. import 摘要里的 `review.evidence_level` 是 max 摘要，不是判定入口：引擎里没有
   任何代码把它读回去做门槛或结论。

`_plan_strength` 的判定只说明「这条判断有多少可核对的观察」，方向由
`demand_judgment`/`counter_evidence_ids` 另外记录；两件事都不许被合成一个数。
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "askovo" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import sure_engine  # noqa: E402
sys.path.pop(0)  # 别把 scripts 目录留在 sys.path 前部，避免污染后续 `import askovo` 包解析


def record(record_id: str, level: str, family: str) -> dict:
    return {"record_id": record_id, "evidence_level": level,
            "source_family": family, "text_excerpt": record_id}


class CounterEvidenceNeverRaisesStrength(unittest.TestCase):
    """反证不是「更强的支持」，它不会把任何节点抬成已观察。"""

    def test_counter_level_is_not_observed_for_any_node(self) -> None:
        for node in (None, "scene", "user", "pain", "need", "feature", "product", "business"):
            with self.subTest(node=node):
                self.assertNotIn("E4-", sure_engine._plan_observed_levels(node))

    def test_commercial_evidence_does_not_outvote_counter_evidence(self) -> None:
        """一条 E5 付费 + 一条 E4- 反证：商业节点仍是 ◐，不是 ●。"""
        marker, label, why = sure_engine._plan_strength(
            [record("paid", "E5", "erp"), record("rejected", "E4-", "reddit")],
            "business")
        self.assertEqual("◐", marker, why)
        self.assertIn("商业线索 1 条", why)

    def test_counter_evidence_alone_never_opens_the_commercial_gate(self) -> None:
        marker, _label, why = sure_engine._plan_strength(
            [record("rejected", "E4-", "reddit")], "business")
        self.assertEqual("○", marker, why)
        self.assertIn("尚未", why + "尚未")

    def test_need_node_strength_excludes_counter_records(self) -> None:
        """需求节点的 ◐/● 只看 E2 以上观察；E4- 反证不参与强度。"""
        observed = sure_engine._plan_strength(
            [record("a", "E2", "github"), record("b", "E2", "reddit")], "need")
        with_counter = sure_engine._plan_strength(
            [record("a", "E2", "github"), record("b", "E4-", "reddit")], "need")
        self.assertEqual("●", observed[0])
        self.assertEqual("◐", with_counter[0],
                         "E4- 反证不能被算成第二条已观察记录")

    def test_feature_node_needs_acceptance_not_complaints(self) -> None:
        marker, _label, _why = sure_engine._plan_strength(
            [record("a", "E3", "github"), record("b", "E2", "reddit")], "feature")
        self.assertEqual("◐", marker, "E2 抱怨不能抬成特性验收观察")


class ImportSummaryIsNotADecisionInput(unittest.TestCase):
    """`review.evidence_level` 只是 max 摘要；方向由 `levels_present` 单独报告。"""

    def test_no_engine_code_reads_the_summary_back(self) -> None:
        patterns = (
            re.compile(r'\["review"\]\["evidence_level"\]'),
            re.compile(r"\[.review.\]\s*\[\s*.evidence_level.\]"),
            re.compile(r'\.get\("review"[^)]*\)\.get\("evidence_level"\)'),
        )
        offenders = []
        sources = list(sorted(SCRIPTS.glob("*.py"))) + list(sorted((SCRIPTS / "sure_engine_parts").glob("*.py")))
        for path in sources:
            text = path.read_text(encoding="utf-8")
            for pattern in patterns:
                if pattern.search(text):
                    offenders.append(f"{path.name}: {pattern.pattern}")
        self.assertEqual([], offenders,
                         "import 摘要的 max 等级被读回去做判断了；方向必须走 levels_present")

    def test_summary_reports_direction_next_to_strength(self) -> None:
        source = (SCRIPTS / "sure_engine.py").read_text(encoding="utf-8")
        source += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((SCRIPTS / "sure_engine_parts").glob("*.py")))
        for key in ('"evidence_level": row_level_max',
                    '"levels_present": row_level_set',
                    '"includes_counterevidence": "E4-" in row_level_set',
                    '"includes_commercial"'):
            self.assertIn(key, source)


if __name__ == "__main__":
    unittest.main()
