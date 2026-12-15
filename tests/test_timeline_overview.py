# -*- coding: utf-8 -*-
"""课堂总结速览时间线呈现优化的回归测试。

守住 7 件事：
1. 双行列表、同行分隔、宽松列表、子列表要点、纯标题项、分段反引号时间段均正常解析为 `#timeline`；
2. 既有三列表格（`时间段 | 知识板块 | 一句话要点`）在两条链路均自动升级为 `#timeline`；
3. 非回归：普通三列表保持 `#table`；非速览节单时间点列表保持普通列表；单条时间线项保持普通列表；
   时间线后紧跟普通列表项（无空行）正确拆开；
4. 速览节内的单时间点列表渲染为 `#timeline`；
5. 行内公式、行内代码、粗体与特殊字符正常转义，`note_lint.check_markdown` 无误报；
6. 时间线不计入方框预算（`knot`）；
7. 真实 Typst 编译（阅读版、填空浅色、填空深色）均零报错通过。
"""

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from zju_lecture import handout, note_lint, study_notes  # noqa: E402
from zju_lecture.handout import compile_handout, render_handout  # noqa: E402
from zju_lecture.study_notes import (  # noqa: E402
    build_draft,
    compile_project,
    find_typst,
    is_overview_section,
    parse_timeline_list,
    parse_timeline_table,
    render_typst,
)


TIMELINE_SAMPLE = r"""# 概率论与数理统计 第 7 讲：大数定律

> **来源**：智云课堂 (sub_id: `123456`) | **时长**：约 `01:30:00`
> **上课时间**：`2026-11-28`

## 一、本课速览

- `[00:00–00:15]` **多元正态分布性质回顾与习题**
  线性变换不变性、不相关即独立性，及二元正态五参数线性组合方差计算
- `[00:16–00:37]` **依概率收敛概念与分析性质**
  样本均值逼近理论均值的数学刻画（$n \to \infty$ 时大偏差事件发生概率趋向于 0）
- `[00:38–00:56]` **Markov 与 Chebyshev 不等式**
  概率与方差/高阶矩定量联系的放大技术，为大数定律证明提供理论工具
- `[00:57–01:29]` **三大经典弱大数定律**
  切比雪夫（方差一致有界）、辛钦（i.i.d. 仅需期望存在）、伯努利大数定律（频率稳定于概率）

- **核心结论**：大数定律刻画了随机现象在大量重复试验下的统计规律性。
"""


class TestTimelineParsing(unittest.TestCase):
    def test_overview_section_detection(self):
        for title in ("本课速览", "本课总览", "课堂脉络", "时间线", "Course Overview", "Timeline"):
            self.assertTrue(is_overview_section(title), title)
        for title in ("分章详解", "高频考点预测", "自测题", "考试与作业信息"):
            self.assertFalse(is_overview_section(title), title)

    def test_multiline_list_parses_all_items(self):
        lines = TIMELINE_SAMPLE.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith("- `[00:00"))
        items, next_idx = parse_timeline_list(lines, start, allow_single_ts=True)
        self.assertEqual(len(items), 4)
        self.assertEqual(items[0][0], "00:00–00:15")
        self.assertEqual(items[0][1], "多元正态分布性质回顾与习题")
        self.assertIn("线性变换不变性", items[0][2])
        self.assertEqual(items[1][0], "00:16–00:37")
        self.assertIn(r"$n \to \infty$", items[1][2])
        # 紧随的空行与 `- **核心结论**` 不能被吃掉
        self.assertEqual(lines[next_idx].strip(), "")

    def test_inline_separators_loose_blank_lines_and_split_backticks(self):
        md = (
            "- `[00:00]`–`[00:15]` **甲板块**：第一段核心总结\n\n"
            "* 00:16-00:30 乙板块 —— 第二段核心总结\n\n"
            "- [00:31 ~ 00:45] **丙板块**\n"
            "  - 子要点一\n"
            "  - 子要点二\n"
            "- `00:46–01:00` 仅标题无摘要\n"
        )
        items, _ = parse_timeline_list(md.splitlines(), 0)
        self.assertEqual(len(items), 4)
        self.assertEqual(items[0], ("00:00–00:15", "甲板块", "第一段核心总结"))
        self.assertEqual(items[1], ("00:16–00:30", "乙板块", "第二段核心总结"))
        self.assertEqual(items[2], ("00:31–00:45", "丙板块", "- 子要点一\n- 子要点二"))
        self.assertEqual(items[3], ("00:46–01:00", "仅标题无摘要", ""))

    def test_loose_item_blank_line_before_indented_summary(self):
        md = (
            "# 概率论与数理统计\n\n"
            "## 一、本课速览\n\n"
            "- `[00:03–00:23]` **课程提醒、区间估计与枢轴量**\n\n"
            "  老师先提醒考试范围通知，随后回顾枢轴量三步法。\n\n"
            "- `[00:24–00:52]` **单个正态总体均值的 Z 区间与 t 区间**\n\n"
            "  **核心对照**：$\\sigma^2$ 已知用 $Z$，未知用 $t(n-1)$。\n\n"
            "  补一段说明。\n\n"
            "- `[00:53～01:11]` **成对数据与单个正态总体方差**\n\n"
            "  - 成对先作差\n\n"
            "  - 方差用 $\\chi^2(n-1)$\n\n"
            "- **核心结论**：\n"
            "  - 紧随其后的嵌套普通列表仍与时间线分离。\n\n"
            "普通正文不应被吸进时间线。\n"
        )
        lines = md.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith("- `[00:03"))
        items, next_idx = parse_timeline_list(lines, start, allow_single_ts=True)
        self.assertEqual(len(items), 3)
        self.assertEqual(
            items[0],
            ("00:03–00:23", "课程提醒、区间估计与枢轴量", "老师先提醒考试范围通知，随后回顾枢轴量三步法。"),
        )
        self.assertEqual(
            items[1],
            (
                "00:24–00:52",
                "单个正态总体均值的 Z 区间与 t 区间",
                "**核心对照**：$\\sigma^2$ 已知用 $Z$，未知用 $t(n-1)$。\n补一段说明。",
            ),
        )
        self.assertEqual(
            items[2],
            ("00:53–01:11", "成对数据与单个正态总体方差", "- 成对先作差\n- 方差用 $\\chi^2(n-1)$"),
        )
        self.assertEqual(lines[next_idx].strip(), "")
        for out in (render_handout(md).typst, render_typst(md).typst):
            self.assertIn("#timeline(", out)
            self.assertIn("课程提醒、区间估计与枢轴量", out)
            self.assertIn("- *核心结论*", out)
            self.assertGreater(out.index("核心结论"), out.index("成对先作差"))
            self.assertGreater(out.index("普通正文不应被吸进时间线"), out.index("核心结论"))

    def test_legacy_three_column_table_parses_to_timeline(self):
        rows = [
            "| 时间段 | 知识板块 | 一句话要点 |",
            "| :--- | :--- | :--- |",
            "| `00:03–00:25` | **拉普拉斯变换** | 定义、收敛域与基本性质 |",
            "| 00:25-00:50 | 留数计算 | 极点阶数判定与公式 |",
        ]
        items = parse_timeline_table(rows)
        self.assertEqual(
            items,
            [
                ("00:03–00:25", "拉普拉斯变换", "定义、收敛域与基本性质"),
                ("00:25–00:50", "留数计算", "极点阶数判定与公式"),
            ],
        )


class TestNonRegressionAndBoundaries(unittest.TestCase):
    def test_ordinary_three_column_table_stays_table(self):
        md = (
            "# 标题\n\n## 二、正章\n\n"
            "| 概念 | 记号 | 说明 |\n"
            "| :--- | :--- | :--- |\n"
            "| 留数 | $a_{-1}$ | 系数 |\n"
            "| 极点 | $z_0$ | 奇点 |\n"
        )
        for out in (render_handout(md).typst, render_typst(md).typst):
            self.assertIn("#table(", out)
            self.assertNotIn("#timeline(", out)

    def test_single_timestamp_in_non_overview_section_stays_list(self):
        md = (
            "# 标题\n\n## 五、高频考点预测\n\n"
            "- `[00:15]` **核心定义**：老师重点强调\n"
            "- `[00:42]` **典型例题**：期末必考\n"
        )
        h_out = render_handout(md).typst
        s_out = render_typst(md).typst
        for out in (h_out, s_out):
            self.assertNotIn("#timeline(", out)
            self.assertIn("- ", out)

    def test_single_timestamp_in_overview_section_renders_timeline(self):
        md = (
            "# 标题\n\n## 一、本课速览\n\n"
            "- `[00:05]` **引入**：问题背景\n"
            "- `[00:20]` **定理**：主结论推导\n"
        )
        self.assertIn("#timeline(", render_handout(md).typst)
        self.assertIn("#timeline(", render_typst(md).typst)

    def test_single_timeline_item_stays_normal_list(self):
        md = "# 标题\n\n## 一、本课速览\n\n- `[00:00–00:15]` **唯一一项**\n  内容。\n"
        self.assertNotIn("#timeline(", render_handout(md).typst)
        self.assertNotIn("#timeline(", render_typst(md).typst)

    def test_timeline_followed_immediately_by_normal_bullet_splits_cleanly(self):
        md = (
            "# 标题\n\n## 一、本课速览\n\n"
            "- `[00:00–00:15]` **甲** —— 要点一\n"
            "- `[00:15–00:30]` **乙** —— 要点二\n"
            "- **核心结论**：紧随其后的普通条目\n"
        )
        for out in (render_handout(md).typst, render_typst(md).typst):
            self.assertIn("#timeline(", out)
            self.assertIn("核心结论", out)
            # 核心结论不能被吸进 #timeline(...) 里面
            tl_end = out.index(")", out.index("#timeline("))
            # 确保核心结论在 #timeline 之后作为列表项渲染
            self.assertGreater(out.index("核心结论"), out.index("要点二"))
            self.assertIn("- *核心结论*", out)


class TestDualPipelineAndBudget(unittest.TestCase):
    def test_legacy_table_renders_timeline_in_both_pipelines(self):
        md = (
            "# 复变函数\n\n## 一、本课速览\n\n"
            "| 时间段 | 知识板块 | 一句话要点 |\n"
            "| :--- | :--- | :--- |\n"
            "| `00:03–00:25` | 留数定义 | 负一次幂系数 |\n"
            "| `00:26–00:50` | 留数定理 | 积分化留数和 |\n"
        )
        h_res = render_handout(md)
        s_res = render_typst(build_draft(md).text)
        self.assertIn("#timeline(", h_res.typst)
        self.assertIn("#timeline(", s_res.typst)
        self.assertEqual(h_res.blocks.get("timeline"), 1)
        self.assertEqual(s_res.devices.get("timeline"), 1)

    def test_inline_math_code_special_chars_and_lint(self):
        md = (
            "# 课程\n\n## 一、本课速览\n\n"
            "- `[00:00–00:15]` **变量 `x_1` 与 C#**\n"
            "  刻画 $n \\to \\infty$ 时 `a_1` 的收敛性与 [1] 号性质\n"
            "- `[00:16–00:30]` **第二部分**\n"
            "  补充 **加粗要点** 与 $O(h^2)$\n"
        )
        issues = note_lint.check_markdown(md)
        self.assertEqual([i for i in issues if i.level == note_lint.ERROR], [])
        h_typst = render_handout(md).typst
        s_typst = render_typst(md).typst
        for typst in (h_typst, s_typst):
            self.assertIn("#timeline(", typst)
            self.assertIn("C\\#", typst)
            self.assertIn("\\[1\\]", typst)
            self.assertIn("*加粗要点*", typst)

    def test_timeline_does_not_count_toward_box_budget(self):
        md = (
            TIMELINE_SAMPLE
            + "\n[定义] a —— b\n\n[定理] c —— d\n"
        )
        h_res = render_handout(md)
        s_res = render_typst(md)
        self.assertFalse(any("视觉预算" in w for w in h_res.warnings), h_res.warnings)
        self.assertFalse(any("视觉预算" in w for w in s_res.warnings), s_res.warnings)
        self.assertEqual(s_res.knot_count, 2)

    def test_templates_use_dashed_axis(self):
        for rel in (
            os.path.join("zju_lecture", "handout_prelude.typ"),
            os.path.join("zju_lecture", "prelude.typ"),
        ):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn('cap: "round"', text, rel)
            self.assertIn("dash: (0pt, 3.6pt)", text, rel)
            self.assertIn("stroke: axis-stroke", text, rel)


@unittest.skipUnless(find_typst(), "本机没有 Typst，跳过真实编译")
class TestTimelineCompiles(unittest.TestCase):
    def test_reading_and_study_notes_light_and_dark_compile(self):
        with tempfile.TemporaryDirectory() as tmp:
            h_res = render_handout(
                TIMELINE_SAMPLE, workspace_root=tmp, note_path=os.path.join(tmp, "n.md")
            )
            hc = compile_handout(h_res.typst, os.path.join(tmp, "handout.pdf"), workspace_root=tmp)
            self.assertTrue(hc.ok, hc.errors)

            draft = build_draft(TIMELINE_SAMPLE).text
            s_light = render_typst(draft, theme="light")
            sl_res = compile_project(os.path.join(tmp, "s_light"), s_light.typst, make_png=False)
            self.assertTrue(sl_res.ok, sl_res.errors)

            s_dark = render_typst(draft, theme="dark")
            sd_res = compile_project(os.path.join(tmp, "s_dark"), s_dark.typst, make_png=False)
            self.assertTrue(sd_res.ok, sd_res.errors)


if __name__ == "__main__":
    unittest.main()
