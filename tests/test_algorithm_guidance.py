# -*- coding: utf-8 -*-
"""回归测试：避免对非算法类课程过度引导算法框与复杂度标注。"""

import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel_path):
    with io.open(os.path.join(ROOT, rel_path), encoding="utf-8") as handle:
        return handle.read()


class TestAlgorithmGuidanceScope(unittest.TestCase):
    """算法与复杂度只在计算机算法类课程按需使用，禁止套用到微积分/概率论等课程。"""

    def test_main_skill_scopes_algorithm_guidance(self):
        text = read(os.path.join("skills", "zju-lecture-summarizer", "SKILL.md"))
        self.assertIn("### ④ 公式书写规范（硬性约定，违反会破坏渲染）", text)
        self.assertIn("仅限计算机算法类课程", text)
        self.assertIn("非算法类课程**禁止**", text)
        self.assertIn("不要自造 `[算法]` 等未定义标记", text)

        for forbidden in (
            "### ④ 数学与算法呈现",
            "必须给出伪代码或关键步骤分解",
            "## 三、公式与算法清单",
        ):
            self.assertNotIn(forbidden, text)

    def test_adapters_do_not_force_algorithms_globally(self):
        dsh_prompt = read(os.path.join("adapters", "deepseek_harness", "system_prompt.txt"))
        self.assertNotIn("三、公式与算法清单", dsh_prompt)
        self.assertNotIn("输出结构严格包含五大部分", dsh_prompt)
        self.assertIn("非算法类课程不要硬套算法框或复杂度标注", dsh_prompt)

        codex_prompt = read(os.path.join("adapters", "openai_codex", "assistant_instructions.md"))
        self.assertNotIn("Formulas & Algorithm checklist", codex_prompt)
        self.assertNotIn("The note must follow this structure", codex_prompt)
        self.assertIn("never force algorithm boxes or complexity labels", codex_prompt)

    def test_prompts_require_overview_opening_and_flexible_body(self):
        """固定以「本节速览」及时间线格式开头，其余模块自由编排。"""
        skill_text = read(os.path.join("skills", "zju-lecture-summarizer", "SKILL.md"))
        self.assertIn("## 本节速览", skill_text)
        self.assertIn("- `[00:03–00:25]` **知识板块标题**", skill_text)
        self.assertIn("- **核心结论**：", skill_text)
        self.assertIn("竖向时间线", skill_text)
        self.assertIn("后续正文模块", skill_text)

        for rel in (
            os.path.join("lib", "index.js"),
            "mcp_server.py",
            os.path.join("adapters", "deepseek_harness", "system_prompt.txt"),
            os.path.join("adapters", "openai_codex", "assistant_instructions.md"),
        ):
            text = read(rel)
            self.assertIn("## 本节速览", text, msg=f"{rel} 缺少固定开篇引导")
            self.assertIn("核心结论", text, msg=f"{rel} 缺少速览核心结论约定")

        # 校验 SKILL.md 里的开篇示例可直接被阅读版 PDF 渲染为封面 + 时间线且无告警
        from zju_lecture.handout import render_handout

        start = skill_text.index("# <课程名>：<本节核心主题>")
        end = skill_text.index("```", start)
        sample = skill_text[start:end].strip() + "\n\n## 核心原理\n\n正文内容 `[00:10]`。\n"
        rendered = render_handout(sample)
        self.assertEqual(rendered.warnings, [])
        self.assertIn("#cover(", rendered.typst)
        self.assertIn("#timeline(", rendered.typst)
        self.assertEqual(rendered.blocks.get("timeline"), 1)


if __name__ == "__main__":
    unittest.main()
