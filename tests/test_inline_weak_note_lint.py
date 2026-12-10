# -*- coding: utf-8 -*-
"""句中 ``[弱注]`` 不是合法语法：检查阶段报错，不静默排版。"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from zju_lecture.note_lint import ERROR, check_markdown  # noqa: E402


def _codes(text):
    return [(i.level, i.code) for i in check_markdown(text)]


class TestInlineWeakNote(unittest.TestCase):
    def test_mid_sentence_is_error(self):
        for body in (
            "这句话[弱注]补充说明继续。",
            "- 条目 [弱注] 补充",
            "[定义] 概念 —— 说明 [弱注] 补充",
            "## 标题 [弱注] x",
            "| a | [弱注] b |\n| - | - |",
            "> 引用里 [弱注] 句中",
        ):
            self.assertIn((ERROR, "inline_weak_note"), _codes("## 一节\n\n" + body + "\n"), body)

    def test_supported_forms_pass(self):
        for body in (
            "[弱注] 块级补充。",
            "[弱注]\n投影第 53 页。",
            "> [弱注] 引用内块级。",
            "正文结束。[弱注] 句末标点之后另起一段。",
            "[强调] 注意：[弱注] 补充说明。",
            "> [!IMPORTANT] [易错] 老师强调（含 [00:16]）：边界。[弱注] 投影笔误。",
            "代码 `[弱注]` 与公式 $[弱注]$ 里的不算。",
        ):
            self.assertNotIn(
                (ERROR, "inline_weak_note"), _codes("## 一节\n\n" + body + "\n"), body
            )

    def test_fenced_code_ignored(self):
        text = "## 一节\n\n```\n句中 [弱注] 示例\n```\n"
        self.assertNotIn((ERROR, "inline_weak_note"), _codes(text))


if __name__ == "__main__":
    unittest.main()
