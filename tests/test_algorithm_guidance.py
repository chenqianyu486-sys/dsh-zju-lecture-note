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
        self.assertIn("## 三、核心公式清单", text)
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
        self.assertIn("三、核心公式清单", dsh_prompt)
        self.assertIn("非算法类课程不要硬套算法框或复杂度标注", dsh_prompt)

        codex_prompt = read(os.path.join("adapters", "openai_codex", "assistant_instructions.md"))
        self.assertNotIn("Formulas & Algorithm checklist", codex_prompt)
        self.assertIn("Core Formulas checklist", codex_prompt)
        self.assertIn("never force algorithm boxes or complexity labels", codex_prompt)


if __name__ == "__main__":
    unittest.main()
