#!/usr/bin/env python3
"""证据等级表（Askovo 口径）：一张量表只能有合法刻度，且全仓库只能有一张序表。

这组用例针对的是一类很具体的病：**同一把尺子在多个文件里各写一份，写歪了没人发现**。

2026-11-29 复审发现的三处：

1. `"E4"` 是幽灵等级。等级词汇是 `E0 / E1 / E2 / E3 / E4- / E4+ / E5`
   （`sure_engine.EVIDENCE_LEVELS`），任何记录都不会带 `"E4"`。但
   `_PLAN_STRENGTH_OBSERVED`、`_plan_observed_levels()` 和 `web_surface` 的三张集合表
   里都写了它——6 处成员判断，全部永远为假，而且让读者以为这个等级存在。
2. `web_surface` 的三张集合表与 `sure_engine._plan_observed_levels()` 取值相同，
   但靠 `web_surface` 的注释声明"引擎注入正本"维持，没有任何断言。
   改一边、忘了另一边，页面标签和引擎强度就会各说各话。
3. 序表（把等级映射成数值、用来取 `max()` 的表）散在 5 个文件里各写一份，取值互不一致：
   `sure_engine.IMPORT_LEVEL_ORDER` 给 `E4-`/`E4+` 都记 4，另外两份记 4/5，
   `capture_review` 只到 E3、`primary_candidate_review` 只到 E2。同一个 `max()`
   落在不同调用点会给出不同的"这一行证据代表多强"，而没有任何地方会报错。

现在的结构：`sure_engine.EVIDENCE_ORDER` 是唯一正本，其余全是引用或按词汇截取的子集视图。
本文件锁住这一点——不是靠注释，是靠把源码扫一遍。

这里不测业务逻辑，只测**这些表本身**。
"""
from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "askovo" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import capture_review  # noqa: E402
import issue_structuring  # noqa: E402
import primary_candidate_review  # noqa: E402
import sure_engine  # noqa: E402
import web_surface  # noqa: E402

VOCABULARY = frozenset(sure_engine.EVIDENCE_LEVELS)

# 全部引用正本的模块级序表。加新模块时把它加进这里——用例会要求它等于正本
# （或等于正本按词汇截取的子集），而不是另写一份字面量。
ORDER_TABLES = {
    "sure_engine.EVIDENCE_ORDER": sure_engine.EVIDENCE_ORDER,
    "sure_engine.IMPORT_LEVEL_ORDER": sure_engine.IMPORT_LEVEL_ORDER,
    "issue_structuring._LEVEL_ORDER": issue_structuring._LEVEL_ORDER,  # noqa: SLF001
    "capture_review.LEVEL_ORDER": capture_review.LEVEL_ORDER,
    "primary_candidate_review.LEVEL_ORDER": primary_candidate_review.LEVEL_ORDER,
}


class LevelVocabularyTest(unittest.TestCase):
    def test_the_vocabulary_is_the_expected_seven(self):
        self.assertEqual(
            {"E0", "E1", "E2", "E3", "E4+", "E4-", "E5"},
            set(sure_engine.EVIDENCE_LEVELS))

    def test_vocabulary_is_derived_from_the_order_table(self):
        """词汇与序表必须同源，否则`level in EVIDENCE_LEVELS` 和
        `EVIDENCE_ORDER[level]` 会对同一个等级给出不同答案。"""
        self.assertEqual(set(sure_engine.EVIDENCE_ORDER), set(sure_engine.EVIDENCE_LEVELS))

    def test_no_table_mentions_a_level_outside_the_vocabulary(self):
        """`"E4"` 就是在这里被抓住的：它不在 EVIDENCE_LEVELS 里。"""
        offenders = []
        for table in (sure_engine._PLAN_STRENGTH_OBSERVED,  # noqa: SLF001
                      web_surface.OBSERVED_LEVELS,
                      web_surface.COMMERCIAL_LEVELS,
                      web_surface.ACCEPTANCE_LEVELS,
                      web_surface.FACT_LEVELS,
                      web_surface.SELF_LEVELS):
            offenders.extend(sorted(table - VOCABULARY))
        self.assertEqual([], offenders,
                         "这些等级不在 EVIDENCE_LEVELS 里：%r" % (sorted(set(offenders)),))

    def test_observed_levels_carry_no_counter_or_report_levels(self):
        """观察到的行为强度不能从反证(E4-)或自述(E0/E1)得来。"""
        for node in ("business", "feature", "product", None):
            levels = sure_engine._plan_observed_levels(node)  # noqa: SLF001
            self.assertFalse(levels & {"E0", "E1"}, (node, levels))
            self.assertNotIn("E4-", levels, node)


class WebSurfaceMirrorsEngineTest(unittest.TestCase):
    """页面投影用的三张表必须与引擎正本逐项相等。"""

    def test_observed_levels_match(self):
        self.assertEqual(set(sure_engine._plan_observed_levels(None)),
                         set(web_surface.OBSERVED_LEVELS))

    def test_commercial_levels_match(self):
        self.assertEqual(set(sure_engine._plan_observed_levels("business")),
                         set(web_surface.COMMERCIAL_LEVELS))

    def test_acceptance_levels_match(self):
        for node in ("feature", "product"):
            self.assertEqual(set(sure_engine._plan_observed_levels(node)),
                             set(web_surface.ACCEPTANCE_LEVELS), node)


class SingleOrderPerScaleTest(unittest.TestCase):
    """一台秤只能有一张序表：正本唯一，其余是引用或子集视图。"""

    def test_the_canonical_order_covers_the_whole_vocabulary(self):
        self.assertEqual(VOCABULARY, set(sure_engine.EVIDENCE_ORDER))

    def test_the_canonical_order_is_strictly_monotone(self):
        """序表必须严格单调：相等值会让 `max()` 的胜者取决于遍历顺序。"""
        ranks = [sure_engine.EVIDENCE_ORDER[level] for level in sorted(VOCABULARY)]
        self.assertEqual(sorted(set(ranks)), sorted(ranks),
                         "EVIDENCE_ORDER 里有重复取值：%r" % (sure_engine.EVIDENCE_ORDER,))

    def test_subset_views_agree_with_the_canonical_order(self):
        """只支持部分等级的模块，其序表必须是正本的子集视图，不能是另一张尺子。"""
        for name, table in ORDER_TABLES.items():
            self.assertTrue(set(table) <= VOCABULARY, name)
            for level, rank in table.items():
                self.assertEqual(sure_engine.EVIDENCE_ORDER[level], rank, (name, level))
            # 相对顺序也必须一致，否则两个模块对同两个等级的高低判断会打架。
            ordered = sorted(table, key=lambda level: table[level])
            self.assertEqual(ordered, sorted(ordered, key=lambda level: sure_engine.EVIDENCE_ORDER[level]),
                             "%s 的相对顺序与正本不一致" % (name,))

    def test_the_engine_order_is_the_only_literal_in_the_source_tree(self):
        """源码里不许再出现第二份等级→数字的字典字面量。

        这是本节最重要的一条：前四个用例只能检查**已知**的表，而这类问题的
        复发方式恰恰是"新文件里又写了一张"。所以这里直接扫源码：任何模块级
        `字典字面量`，只要键全是 E 级、值全是整数，就只能是 `sure_engine.py` 里那一张。
        """
        offenders = []
        sources = list(sorted(SCRIPTS.glob("*.py"))) + list(sorted((ROOT / "askovo").rglob("*.py")))
        for path in sources:
            rel = path.relative_to(ROOT).as_posix()
            for line, name in _literal_level_tables(path):
                if rel == "askovo/evidence/store.py" and name == "EVIDENCE_ORDER":
                    continue
                offenders.append("%s:%d %s" % (rel, line, name))
        self.assertEqual([], offenders,
                         "这些地方又复制了一份等级序表，应改为引用 "
                         "sure_engine.EVIDENCE_ORDER：%r" % (offenders,))

    def test_no_module_writes_into_the_shared_order_table(self):
        """别名意味着**同一个对象**被多处共享：谁往里写一笔，全仓库一起漂。

        以前的字面量副本是各自独立的 dict，误写只污染一处；收敛成别名后，
        误写的代价变成全局的。所以这条用例是收敛的必要配套，不是洁癖。
        """
        import re
        pattern = re.compile(r"(EVIDENCE_ORDER|IMPORT_LEVEL_ORDER|LEVEL_RANK|LEVEL_ORDER)"
                             r"\s*\[[^\]]+\]\s*=(?!=)")
        offenders = []
        sources = list(sorted(SCRIPTS.glob("*.py"))) + list(sorted((ROOT / "askovo").rglob("*.py")))
        for path in sources:
            for line, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if pattern.search(text) and not text.lstrip().startswith("#"):
                    offenders.append("%s:%d %s" % (path.name, line, text.strip()))
        self.assertEqual([], offenders, "有人往共享序表里写值：%r" % (offenders,))

    def test_counter_and_paid_evidence_are_ranked_by_the_owner_decision(self):
        """`E4-` 与 `E4+` 是不同结论类别（counter vs commercial），单据成序表本身无解。

        2026-11-29 的决定是**定为不同强度**：`E4-` < `E4+` < `E5`。
        这条用例锁住的是决定本身，防止有人"顺手"把两者改回并列——
        并列会让 `row_level_max` 的结果取决于遍历顺序（`max()` 返回第一个最大值）。
        """
        order = sure_engine.EVIDENCE_ORDER
        self.assertLess(order["E4-"], order["E4+"])
        self.assertLess(order["E4+"], order["E5"])
        # 分类判断仍走 claim 类别，不受序表取值影响。
        self.assertEqual("commercial", sure_engine._CLAIM_BY_LEVEL["E4+"])  # noqa: SLF001
        self.assertEqual("counter", sure_engine._CLAIM_BY_LEVEL["E4-"])  # noqa: SLF001
        self.assertNotIn("E4-", sure_engine.COMMERCIAL_EVIDENCE_LEVELS)


def _literal_level_tables(path: Path):
    """产出 `(行号, 变量名)`：模块级把等级映射成整数的字典/元组字面量。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        value = node.value
        if not isinstance(value, ast.Dict):
            continue
        try:
            mapping = ast.literal_eval(value)
        except ValueError:
            continue  # 引用了别的名字（正本或子集视图），不是字面量
        if not isinstance(mapping, dict) or not mapping:
            continue
        if (all(isinstance(k, str) and k.startswith("E") for k in mapping)
                and all(isinstance(v, int) and not isinstance(v, bool) for v in mapping.values())):
            for target in node.targets:
                yield node.lineno, getattr(target, "id", "<expr>")


if __name__ == "__main__":
    unittest.main()
