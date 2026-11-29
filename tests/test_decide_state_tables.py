#!/usr/bin/env python3
"""`decide.py` 的状态词表：声明了就要被执行，不声明就等于不存在。

2026-11-29 三产品复审 N-A1 记录的问题：`decide.py` 里 `created` / `scoped` /
`collecting` / `delivered` / `needs_input` / `needs_review` / `running` /
`waiting_external` 等状态以字面量散在上下两千行里，其中

* 内部状态（`PRODUCT_STATES`）当时已有声明，`_transition` 也真的拿它做校验；
* 对外六词（`NEEDS_INPUT/READY/NEEDS_REVIEW/BLOCKED/PARTIAL/DELIVERED`）只有
  `_DELEGATION_STATE` 的一张映射表，取值域没有声明，改错一个词会静默落进
  `.get(state, "BLOCKED")` 兜底；
* `ovo.task-result/1` 的六个业务态**根本没有声明**，而是三份内联表各写一遍
  （一处映射、两处按状态的文案），少一个键就是渲染时 `KeyError`。

现在三张词表都在 `decide.py` 顶部声明。本文件只做一件事：把它们和执行处对上。

这里不测业务逻辑，只测**这些表本身**。
"""
from __future__ import annotations

import ast
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "askovo" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import decide  # noqa: E402

# `ovo-acceptance` 是族级共享运行时，在仓库上面一层。Askovo 可以 pip 单独安装，
# 那个目录不在时与家族口径相关的断言跳过；在的时候必须真比。
FAMILY_TASK_RESULT_SCHEMA = (ROOT.parent / "ovo-acceptance" / "contracts"
                             / "task-result.schema.json")


class InternalStateVocabularyTest(unittest.TestCase):
    def test_every_internal_state_has_a_delegation_word(self):
        self.assertEqual(sorted(decide.PRODUCT_STATES), sorted(decide._DELEGATION_STATE),
                         "PRODUCT_STATES 与 _DELEGATION_STATE 的键必须一一对应；"
                         "对不上的状态会静默落进 .get(state, 'BLOCKED')")

    def test_every_delegation_word_is_declared(self):
        undeclared = sorted(set(decide._DELEGATION_STATE.values())
                            - set(decide.DELEGATION_STATES))
        self.assertEqual([], undeclared,
                         "这些对外词不在 DELEGATION_STATES 里：%r" % (undeclared,))

    def test_every_declared_delegation_word_is_reachable(self):
        unused = sorted(set(decide.DELEGATION_STATES)
                        - set(decide._DELEGATION_STATE.values()))
        self.assertEqual([], unused, "DELEGATION_STATES 里这些词没有任何状态映射到：%r" % (unused,))


class TaskResultVocabularyTest(unittest.TestCase):
    def test_the_mapping_covers_the_declared_words_and_nothing_else(self):
        self.assertEqual(sorted(decide.DELEGATION_STATES),
                         sorted(decide._DELEGATION_TO_RESULT),
                         "对外词与业务态的映射表漏了词或多出了词")

    def test_the_mapping_only_lands_in_declared_statuses(self):
        undeclared = sorted(set(decide._DELEGATION_TO_RESULT.values())
                            - set(decide.TASK_RESULT_STATUSES))
        self.assertEqual([], undeclared,
                         "_DELEGATION_TO_RESULT 产出未声明的业务态：%r" % (undeclared,))

    def test_both_message_tables_cover_every_status(self):
        # 少一个键 = 渲染到那个状态时 KeyError；多一个键 = 一句永远读不到的话。
        for name in ("TASK_RESULT_HEADLINES", "TASK_RESULT_NEXT_STEPS"):
            table = getattr(decide, name)
            self.assertEqual(sorted(decide.TASK_RESULT_STATUSES), sorted(table),
                             "%s 的键必须与 TASK_RESULT_STATUSES 相等" % name)

    @unittest.skipUnless(FAMILY_TASK_RESULT_SCHEMA.is_file(),
                         "ovo-acceptance 不在，Askovo 单独安装中")
    def test_the_declared_statuses_are_the_family_ones(self):
        schema = json.loads(FAMILY_TASK_RESULT_SCHEMA.read_text(encoding="utf-8"))
        family = schema["properties"]["status"]["enum"]
        self.assertEqual(sorted(family), sorted(decide.TASK_RESULT_STATUSES),
                         "decide.TASK_RESULT_STATUSES 与 ovo.task-result/1 的 enum 不一致")


class ProjectionUsesTheDeclaredTablesTest(unittest.TestCase):
    """函数体里不该再出现第二份**表**。

    拿业务态做比较（`status == "running"`、`status in ("waiting_external", ...)`）是
    正常用法，不在此列；要收掉的是"按状态取值"的第二份字典——那种表漏一个键就会
    在渲染时炸，而它和声明表之间的对齐没有任何地方检查。
    """

    def _functions(self):
        tree = ast.parse((SCRIPTS / "decide.py").read_text(encoding="utf-8"))
        return tree, {node.name: node for node in tree.body
                      if isinstance(node, ast.FunctionDef)}

    @staticmethod
    def _is_the_document(node):
        """`ovo.task-result/1` 文档本身的字段名（`completed` 等）不是词表。"""
        for key, value in zip(node.keys, node.values):
            if (isinstance(key, ast.Constant) and key.value == "schema"
                    and isinstance(value, ast.Constant)
                    and value.value == "ovo.task-result/1"):
                return True
        return False

    def test_the_projection_does_not_redeclare_a_status_table(self):
        _, functions = self._functions()
        for name in ("task_result_view", "status_markdown"):
            function = functions[name]
            for node in ast.walk(function):
                if not isinstance(node, ast.Dict) or self._is_the_document(node):
                    continue
                keys = {key.value for key in node.keys
                        if isinstance(key, ast.Constant) and isinstance(key.value, str)}
                redeclared = sorted(keys & set(decide.TASK_RESULT_STATUSES))
                self.assertEqual([], redeclared,
                                 "%s 里又内联了一张按状态取值的表（键 %r）；"
                                 "用模块级的 TASK_RESULT_HEADLINES / TASK_RESULT_NEXT_STEPS"
                                 % (name, redeclared))

    def test_the_declared_tables_are_actually_used(self):
        tree, _ = self._functions()
        loaded = {node.id for node in ast.walk(tree)
                  if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)}
        for name in ("TASK_RESULT_HEADLINES", "TASK_RESULT_NEXT_STEPS",
                     "_DELEGATION_TO_RESULT"):
            self.assertIn(name, loaded, "%s 声明了却没有被任何代码读取" % name)


if __name__ == "__main__":
    unittest.main()
