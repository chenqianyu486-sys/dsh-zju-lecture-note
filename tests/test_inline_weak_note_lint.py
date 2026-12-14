# -*- coding: utf-8 -*-
"""句中 ``[弱注]`` 与 ``[弱注: …]`` 不是合法语法：检查阶段报错，双链路 PDF 均不静默排版。"""

import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mcp_server  # noqa: E402
from zju_lecture.note_lint import ERROR, WARN, check_markdown  # noqa: E402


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

    def test_code_or_math_adjacent_cannot_hide_inline_weak_note(self):
        for body in (
            "`code` [弱注] 补充说明。",
            "$x=1$ [弱注] 补充说明。",
            "$a$ [弱注] 补充说明 $b$",
            "`code`[弱注] 补充",
            "$x$[弱注] 补充",
            "`[弱注]` [弱注] 漏了",
            "`$` [弱注] `$`",
            "结论成立。$x>0$ [弱注] 补充说明。",
            "结论成立。`foo` [弱注] 补充说明。",
            "Done. $x>0$ [弱注] note.",
            "Done. `foo` [弱注] note.",
            "[强调] $x>0$ [弱注] 补充说明。",
            "[直觉] `foo` [弱注] 补充说明。",
            "[弱注] $x>0$ [弱注] 补充说明。",
            "> $x=1$ [弱注] 补充说明。",
            "> `foo` [弱注] 补充说明。",
            "> 结论成立。$x>0$ [弱注] 补充说明。",
        ):
            self.assertIn((ERROR, "inline_weak_note"), _codes("## 一节\n\n" + body + "\n"), body)

    def test_nested_quote_and_invalid_alert_are_error(self):
        for body in (
            ">> [弱注] 补充说明。",
            "> > [弱注] 补充说明。",
            "> 第一段\n> > [弱注] 补充说明。",
            "> [!INFO] [弱注] 补充说明。",
            "> 第一行\n> [!FOO] [弱注] 补充说明。",
            "[!NOTE] [弱注] 补充说明。",
            "[!IMPORTANT] [弱注] 补充说明。",
        ):
            self.assertIn((ERROR, "inline_weak_note"), _codes("## 一节\n\n" + body + "\n"), body)

    def test_colon_variant_is_error_without_duplicate_unknown_marker(self):
        for body in (
            "结论成立 [弱注: 这里省略细节]。",
            "结论成立 [弱注：这里省略细节]。",
            "[弱注: 这里省略了高阶项推导过程]",
            "[弱注: 略]",
            "> [弱注：略]",
        ):
            codes = _codes("## 一节\n\n" + body + "\n")
            self.assertIn((ERROR, "inline_weak_note"), codes, body)
        # 行首短 `[弱注: 略]` 不再叠加一条 `unknown_marker` 警告
        self.assertNotIn((WARN, "unknown_marker"), _codes("## 一节\n\n[弱注: 略]\n"))

    def test_abnormal_dollar_cannot_bypass_inline_weak_note(self):
        for body in (
            "$$x=1$$ [弱注] 补充说明。",
            "$$x=1$$。[弱注] 补充说明。",
            "> $$x=1$$ [弱注] 补充说明。",
            r"价格 \$5 [弱注] 含税 \$10",
            "$a$ 和 $b [弱注] 补充 $c$",
            "$$ x=1\ny=2\n$$\n\n正常行 [弱注] 漏检检查",
            "$$\nx=1\ny=2 $$\n\n正常行 [弱注] 漏检检查",
            "$$\nx=1\ny=2 $$ [弱注] 尾行漏检",
        ):
            self.assertIn((ERROR, "inline_weak_note"), _codes("## 一节\n\n" + body + "\n"), body)

    def test_supported_forms_pass(self):
        for body in (
            "[弱注] 块级补充。",
            "[弱注]\n投影第 53 页。",
            "> [弱注] 引用内块级。",
            "> [!IMPORTANT] [弱注] 引用内块级。",
            "正文结束。[弱注] 句末标点之后另起一段。",
            "See `x`. [弱注] note.",
            "See $x$. [弱注] note.",
            "> See `x`. [弱注] note.",
            "> See $x$. [弱注] note.",
            "[强调] 注意：[弱注] 补充说明。",
            "> [!IMPORTANT] [易错] 老师强调（含 [00:16]）：边界。[弱注] 投影笔误。",
            "代码 `[弱注]`、`[弱注: 示例]` 与公式 $[弱注]$ 里的不算。",
        ):
            self.assertNotIn(
                (ERROR, "inline_weak_note"), _codes("## 一节\n\n" + body + "\n"), body
            )

    def test_fenced_code_ignored(self):
        text = "## 一节\n\n```\n句中 [弱注] 示例\n[弱注: 示例]\n```\n"
        self.assertNotIn((ERROR, "inline_weak_note"), _codes(text))

    def test_reading_pdf_and_study_notes_compile_both_block_inline_weak_note(self):
        bad_note = "# 标题\n\n## 一节\n\n这是正文 $x=1$ [弱注] 补充说明。\n"
        with tempfile.TemporaryDirectory() as tmpdir:
            note_path = os.path.join(tmpdir, "知识总结-测试.md")
            with open(note_path, "w", encoding="utf-8") as handle:
                handle.write(bad_note)
            env = {
                "ZJU_WORKSPACE": tmpdir,
                "ZJU_ENABLE_STUDY_NOTES": "1",
            }
            with mock.patch.dict(os.environ, env, clear=False):
                # 阅读版 PDF 门禁：不调用编译器，直接跳过
                with mock.patch("zju_lecture.handout.compile_handout_file") as m_handout:
                    pdf_lines = mcp_server._render_note_pdf(note_path, bad_note)
                self.assertFalse(m_handout.called)
                self.assertTrue(any("PDF 跳过" in line and "[弱注]" in line for line in pdf_lines))

                # 填空笔记编译门禁：不调用 render_typst / compile_project，直接返回错误
                with mock.patch.object(mcp_server, "render_typst") as m_render:
                    result = mcp_server.handle_tool_call(
                        "zju_build_study_notes",
                        {"mode": "compile", "draft_path": note_path},
                    )
                self.assertFalse(m_render.called)
                self.assertIn("错误:", result)
                self.assertIn("[弱注]", result)


if __name__ == "__main__":
    unittest.main()
