# -*- coding: utf-8 -*-
"""v2.2.4：框与证明跨段渲染（qed 落点）的回归。

守四件事：

1. **证明一直写到下一个标记/标题**：块级公式与段落都留在 ``#proof[… ]`` 里。
   旧实现遇到空行或 ``$$`` 就收尾，qed 方块停在第一段末尾 —— 实地讲义里
   看起来像「证明到这就结束了」，读者会被误导。
2. **定理/定义/例同样跨段**：陈述里的块级公式、解法的步骤列表不再甩到框外。
3. **单段装置不吸收后面的正文**：``[练习]`` / ``[边注]`` / ``[强调]`` 只吃
   标记行那一句，后面的段落仍然是正文（带段首缩进）。
4. **渲染几何**：编译出来的 PDF 里，qed 方块确实落在证明正文的最后一行，
   而不是第一行（像素 + 文本坐标双重校验；缺 poppler/Pillow 时跳过）。
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from zju_lecture.handout import compile_handout, render_handout  # noqa: E402
from zju_lecture.study_notes import (  # noqa: E402
    block_boundary, find_typst, render_typst, split_review_labels,
)

PROOF_NOTE = """## 一小节

[定理] 延迟性质 —— 若 $L[f(t)] = F(s)$，则

$$
L[f(t-t_0)u(t-t_0)] = e^{-s t_0} F(s)
$$

[证明] 直接用定义，把积分区间拆开：

$$
A = \\int_0^{+\\infty} f(t) \\mathrm{d}t
$$

令 $u = t - t_0$，则下限仍是 $0$：

$$
B = e^{-s t_0} F(s)
$$

关键是那个截断因子：不写 $u(t-t_0)$，公式就不成立。

[练习] 算一算。
"""


def _proof_fragment(typst: str) -> str:
    """截出 ``#proof[…]`` 那一段；用下一个装置/标题作右边界。"""
    start = typst.index("#proof[")
    tail = typst[start:]
    boundary = re.search(r"\n\n#(yourturn|recall|theorem|definition|example)\[|\n\n= ",
                         tail)
    return tail[: boundary.start()] if boundary else tail


class TestReadingHandoutSpans(unittest.TestCase):
    def setUp(self):
        self.rendered = render_handout(PROOF_NOTE)
        self.typst = self.rendered.typst

    def test_proof_keeps_following_math_and_paragraphs(self):
        fragment = _proof_fragment(self.typst)
        self.assertIn("直接用定义", fragment)
        self.assertIn("$ A = ", fragment)
        self.assertIn("$ B = ", fragment)
        self.assertIn("关键是那个截断因子", fragment)
        self.assertEqual(self.typst.count("#proof["), 1)

    def test_proof_ends_before_the_next_device(self):
        fragment = _proof_fragment(self.typst)
        self.assertNotIn("#yourturn", fragment)
        self.assertIn("#yourturn[算一算。", self.typst)

    def test_theorem_box_keeps_its_display_math(self):
        start = self.typst.index('#theorem("1.1"')
        end = self.typst.index("#proof[")
        fragment = self.typst[start:end]
        self.assertIn("L[f(t-t_0)u(t-t_0)]", fragment)
        self.assertIn("$", fragment)

    def test_proof_stops_at_the_next_heading(self):
        text = (
            "## 一节\n\n"
            "[证明] 直接算：\n\n$$\na = b\n$$\n\n"
            "## 二节\n\n"
            "下一节后的正文。\n"
        )
        typst = render_handout(text).typst
        proof = _proof_fragment(typst)
        self.assertIn("$ a = b $", proof)
        self.assertNotIn("下一节后的正文", proof)
        self.assertIn("#h(2em)下一节后的正文。", typst)

    def test_step_list_stays_inside_the_example_box(self):
        text = (
            "## 一节\n\n"
            "[例] 求积分 —— 用留数定理。\n\n"
            "解：分两步。\n\n"
            "- 先找奇点；\n"
            "- 再算留数。\n"
        )
        typst = render_handout(text).typst
        start = typst.index("#example(")
        fragment = typst[start:]
        self.assertIn("解：分两步。", fragment)
        self.assertIn("- 先找奇点；", fragment)
        self.assertIn("- 再算留数。", fragment)

    def test_bold_pseudo_heading_ends_the_span(self):
        # 讲义里用「整行粗体 + 时间码」当小标题；它属于下一个话题，
        # 不能被前一个例子/定理框吞进去。
        text = (
            "## 一节\n\n"
            "[例] 题面 —— 解。\n\n"
            "第一步先化简。\n\n"
            "**下一个话题** `[00:22]`\n\n"
            "[定理] 结论 —— 正文\n"
        )
        typst = render_handout(text).typst
        self.assertIn("#example(\"1.1\", title: [题面])[解。\n\n第一步先化简。]", typst)
        self.assertIn("#h(2em)*下一个话题*", typst)

    def test_review_labels_get_their_own_line(self):
        # 模型常把「题目 / 切入点 / 关键步骤 / 易错点」写进同一段；
        # 框里排成一大坨很难读，渲染时在标签前断段。
        text = (
            "## 一节\n\n"
            "[例] 题面 —— 求 $X$。题目：条件。切入点：思路。关键步骤：步骤。易错点：坑。\n"
        )
        typst = render_handout(text).typst
        for label in ("题目：条件。", "切入点：思路。", "关键步骤：步骤。", "易错点：坑。"):
            self.assertIn(label, typst)
        self.assertNotIn("求 $X$。题目：", typst)

    def test_bold_lead_with_timecode_ends_the_span(self):
        # `**矛盾从哪里来** `[00:05]`：…` 是小标题 + 正文，不是定理陈述的一部分；
        # 旧规则只认「整行粗体」，这类抬头会被定理框整段吞掉。
        text = (
            "## 一节\n\n"
            "[定理] 麦克斯韦方程组 —— 四个方程为\n\n"
            "$$\n\\nabla\\cdot\\mathbf{D}=\\rho\n$$\n\n"
            "配合本构关系才封闭。\n\n"
            "**矛盾从哪里来** `[00:05]`–`[00:06]`：对同一回路取两个曲面。\n\n"
            "**怎么修**：补上位移电流。\n"
        )
        typst = render_handout(text).typst
        self.assertIn("配合本构关系才封闭。]", typst)
        self.assertIn("#h(2em)*矛盾从哪里来*", typst)
        self.assertIn("#h(2em)*怎么修*", typst)

    def test_example_review_labels_do_not_end_the_span(self):
        text = (
            "## 一节\n\n"
            "[例] 题面 —— 求 $X$。\n"
            "**题目**：条件。\n"
            "**切入点**：思路。\n"
            "**关键步骤**：步骤。\n"
            "**易错点**：坑。\n\n"
            "**历史意义** `[00:31]`：下一话题。\n"
        )
        typst = render_handout(text).typst
        example = typst[typst.index("#example("):typst.index("#h(2em)*历史意义*")]
        for label in ("题目", "切入点", "关键步骤", "易错点"):
            self.assertIn("*" + label + "*", example)
        self.assertIn("#h(2em)*历史意义*", typst)

    def test_unknown_marker_ends_the_span_without_printing_brackets(self):
        text = (
            "## 一节\n\n"
            "[定义] 坡印廷矢量 —— 能流密度\n\n"
            "推导要点。\n\n"
            "[推导] 能量密度 —— 具体形式\n\n"
            "结论：只用 $E$ 表达。\n"
        )
        typst = render_handout(text).typst
        self.assertIn("[能流密度\n\n推导要点。]", typst)
        self.assertNotIn("[推导]", typst)
        # 推导按旧规范的 Proof 排：Proof. + 块末 qed，不套框。
        self.assertIn("#proof[能量密度 —— 具体形式", typst)

    def test_quote_block_ends_the_span(self):
        text = (
            "## 一节\n\n"
            "[定理] 结论 —— 正文。\n\n"
            "证明性的补充一段。\n\n"
            "> [!IMPORTANT]\n"
            "> 老师强调的注意事项。\n"
        )
        typst = render_handout(text).typst
        self.assertIn("[正文。\n\n证明性的补充一段。]", typst)
        theorem = typst[typst.index('#theorem("1.1"'):typst.index("#keypoint[")]
        self.assertNotIn("老师强调的注意事项", theorem)

    def test_important_is_a_blue_paragraph_not_a_box(self):
        text = "## 一节\n\n> [!IMPORTANT]\n> 这是重点提示。\n"
        typst = render_handout(text).typst
        self.assertIn("#keypoint[*重点*　这是重点提示。]", typst)
        self.assertNotIn(")[*重点*", typst)

    def test_important_inline_body_is_a_blue_paragraph(self):
        text = "## 一节\n\n> [!IMPORTANT] 这是同行重点。\n"
        typst = render_handout(text).typst
        self.assertIn("#keypoint[*重点*　这是同行重点。]", typst)
        self.assertNotIn("[!IMPORTANT] 这是同行重点", typst)

    def test_warning_inline_body_keeps_alert_label(self):
        text = "## 一节\n\n> [!WARNING] 第一行。\n> 第二行。\n"
        typst = render_handout(text).typst
        self.assertIn("*注意*　第一行。第二行。", typst)
        self.assertNotIn("[!WARNING] 第一行", typst)

    def test_derivation_qed_lands_before_the_warning_paragraph(self):
        text = (
            "## 一节\n\n"
            "[推导] 推导正文：\n\n"
            "$$\na = b\n$$\n\n"
            "结论：成立。\n\n"
            "⚠ 原字幕有误。\n\n"
            "- 本节无例题。\n"
        )
        typst = render_handout(text).typst
        start = typst.index("#proof[")
        proof = typst[start:typst.index("#h(2em)\u26a0", start)]
        self.assertIn("结论：成立。", proof)
        self.assertNotIn("原字幕有误", proof)

    def test_plain_lead_with_timecode_ends_the_span(self):
        text = (
            "## 一节\n\n"
            "[定理] 最大功率传输 —— 条件是 $R_L=R_{th}$。\n\n"
            "老师反复强调的方法论 `[01:15]`：\n\n"
            "1. 先做戴维南等效；\n"
            "2. 再代条件。\n"
        )
        typst = render_handout(text).typst
        self.assertIn("条件是 $R_L=", typst)
        self.assertIn("。]", typst)
        self.assertIn("#h(2em)老师反复强调的方法论", typst)

    def test_proof_ignores_plain_leads(self):
        text = (
            "## 一节\n\n"
            "[证明] 直接算：\n\n"
            "第一步 `[00:12]`：先化简。\n\n"
            "第二步 `[00:13]`：再代入。\n\n"
            "[练习] 算一算。\n"
        )
        typst = render_handout(text).typst
        proof = _proof_fragment(typst)
        self.assertIn("第一步", proof)
        self.assertIn("第二步", proof)

    def test_example_review_labels_with_timecode_stay_inside(self):
        text = (
            "## 一节\n\n"
            "[例] 题面 —— 求 $X$。\n\n"
            "关键步骤 `[00:12]`：先化简。\n\n"
            "[定理] 结论 —— 正文\n"
        )
        typst = render_handout(text).typst
        example = typst[typst.index("#example("):typst.index('#theorem("1.2"')]
        self.assertIn("关键步骤", example)

    def test_trailing_separator_does_not_leak_into_the_body(self):
        text = (
            "## 一节\n\n"
            "[例] 例 1：题目名称 ——\n\n"
            "**题目**：题面。\n"
        )
        typst = render_handout(text).typst
        self.assertIn("title: [例 1：题目名称]", typst)
        self.assertIn(")[*题目*：题面。]", typst)

    def test_single_line_devices_do_not_absorb(self):
        text = (
            "## 一节\n\n"
            "[练习] 题面。\n\n"
            "这一句是正文。\n\n"
            "[边注] 想一想？\n\n"
            "这一句也是正文。\n"
        )
        typst = render_handout(text).typst
        self.assertIn("#yourturn[题面。", typst)
        self.assertIn("#recall[想一想？]", typst)
        self.assertIn("#h(2em)这一句是正文。", typst)
        self.assertIn("#h(2em)这一句也是正文。", typst)

    def test_label_at_the_end_of_a_span_still_resolves(self):
        text = (
            "## 一节\n\n"
            "[定理] 留数定理 —— 正文。\n\n"
            "$$\n\\oint_C f \\, \\mathrm{d}z = 0\n$$\n\n"
            "<def:res>\n\n"
            "## 二节\n\n"
            "由 @def:res 可得。\n"
        )
        rendered = render_handout(text)
        self.assertIn("<def:res>", rendered.typst)
        self.assertIn("#link(<def:res>)[1.1]", rendered.typst)
        self.assertNotIn("\\<def:res\\>", rendered.typst)

    def test_paragraphs_inside_boxes_count_toward_the_ratio(self):
        text = (
            "## 一节\n\n"
            "[定义] a —— b\n\n[定理] c —— d\n\n[例] e —— f\n\n"
            + "\n\n".join("正文第 %d 段。" % index for index in range(8))
            + "\n"
        )
        rendered = render_handout(text)
        self.assertTrue(
            any("方框:正文" in item for item in rendered.warnings),
            rendered.warnings,
        )


class TestFillInDraftSpans(unittest.TestCase):
    def test_proof_keeps_following_math_and_paragraphs(self):
        draft = (
            "## 一节\n\n"
            "[证明] 直接用定义：\n\n$$\na = b\n$$\n\n"
            "所以成立。\n"
        )
        typst = render_typst(draft).typst
        self.assertIn("#proof[直接用定义：", typst)
        self.assertIn("$ a = b $", typst)
        self.assertIn("所以成立。]", typst)
        self.assertNotIn("#h(2em)所以成立。", typst)

    def test_knot_keeps_its_display_math(self):
        draft = (
            "## 一节\n\n"
            "[定理] 延迟性质 —— 若 $L[f] = F(s)$，则\n\n"
            "$$\nL[f(t-t_0)] = e^{-s t_0}F(s)\n$$\n"
        )
        typst = render_typst(draft).typst
        start = typst.index("#theorem[")
        fragment = typst[start:]
        self.assertIn("e^(-s t_0)F(s)", fragment)
        self.assertIn("]", fragment)

    def test_standalone_label_inside_a_span_resolves(self):
        draft = (
            "## 一节\n\n"
            "[定理] 留数定理 —— 正文。\n\n"
            "$$\n\\oint_C f \\, \\mathrm{d}z = 0\n$$\n\n"
            "<def:res>\n\n"
            "## 二节\n\n"
            "由 @def:res 可得。\n"
        )
        rendered = render_typst(draft)
        self.assertIn("<def:res>", rendered.typst)
        self.assertIn("@def:res", rendered.typst)
        self.assertIn("def:res", rendered.labels)

    def test_bold_pseudo_heading_ends_the_span(self):
        draft = (
            "## 一节\n\n"
            "[证明] 直接算：\n\n$$\na = b\n$$\n\n"
            "**下一小节** `[00:22]`\n\n"
            "下一小节的正文。\n"
        )
        typst = render_typst(draft).typst
        self.assertIn("#proof[直接算：\n\n$ a = b $]", typst)
        self.assertIn("#h(2em)*下一小节*", typst)

    def test_bold_lead_with_timecode_ends_the_span(self):
        draft = (
            "## 一节\n\n"
            "[定理] 麦克斯韦方程组 —— 四个方程为\n\n"
            "$$\n\\nabla\\cdot\\mathbf{D}=\\rho\n$$\n\n"
            "配合本构关系才封闭。\n\n"
            "**矛盾从哪里来** `[00:05]`–`[00:06]`：对同一回路取两个曲面。\n"
        )
        typst = render_typst(draft).typst
        self.assertIn("配合本构关系才封闭。]", typst)
        self.assertIn("#h(2em)*矛盾从哪里来*", typst)

    def test_plain_lead_with_timecode_ends_the_span(self):
        draft = (
            "## 一节\n\n"
            "[定义] 坡印廷矢量 —— 能流密度\n\n"
            "$$\nS = wv\n$$\n\n"
            "推导要点 `[00:43]`–`[00:45]`：$S=wv$，方向沿传播方向。\n"
        )
        typst = render_typst(draft).typst
        self.assertIn("能流密度\n\n$ S = w v $]", typst)
        self.assertIn("#h(2em)推导要点", typst)

    def test_proof_ignores_plain_leads(self):
        draft = (
            "## 一节\n\n"
            "[证明] 直接算：\n\n"
            "第一步 `[00:12]`：先化简。\n\n"
            "第二步 `[00:13]`：再代入。\n"
        )
        typst = render_typst(draft).typst
        proof = typst[typst.index("#proof["):]
        self.assertIn("第二步", proof)
        self.assertTrue(proof.rstrip().endswith("再代入。]"))

    def test_example_review_labels_do_not_end_the_span(self):
        draft = (
            "## 一节\n\n"
            "[例] 题面 —— 求 $X$。\n"
            "**题目**：条件。\n"
            "**易错点**：坑。\n\n"
            "**历史意义** `[00:31]`：下一话题。\n"
        )
        typst = render_typst(draft).typst
        body = typst[typst.index("#example"):typst.index("#h(2em)*历史意义*")]
        self.assertIn("*题目*", body)
        self.assertIn("*易错点*", body)
        self.assertIn("#h(2em)*历史意义*", typst)

    def test_unknown_marker_ends_the_span_without_printing_brackets(self):
        draft = (
            "## 一节\n\n"
            "[定义] 坡印廷矢量 —— 能流密度\n\n"
            "推导要点。\n\n"
            "[推导] 能量密度 —— 具体形式\n\n"
            "结论：只用 $E$ 表达。\n"
        )
        typst = render_typst(draft).typst
        self.assertIn("推导要点。]", typst)
        self.assertNotIn("[推导]", typst)
        # 推导按旧规范的 Proof 排：Proof. + 块末 qed，不套框。
        self.assertIn("#proof[能量密度 —— 具体形式", typst)

    def test_important_becomes_a_keypoint_paragraph(self):
        draft = "## 一节\n\n> [!IMPORTANT]\n> 这是重点提示。\n"
        typst = render_typst(draft).typst
        self.assertIn("#keypoint[*重点*　这是重点提示。]", typst)
        self.assertNotIn("[!IMPORTANT]", typst)

    def test_important_inline_body_becomes_a_keypoint_paragraph(self):
        draft = "## 一节\n\n> [!IMPORTANT] 这是同行重点。\n"
        typst = render_typst(draft).typst
        self.assertIn("#keypoint[*重点*　这是同行重点。]", typst)
        self.assertNotIn("[!IMPORTANT] 这是同行重点", typst)

    def test_warning_inline_body_becomes_a_quoted_alert(self):
        draft = "## 一节\n\n> [!WARNING] 第一行。\n> 第二行。\n"
        typst = render_typst(draft).typst
        self.assertIn("#quoted[*注意*　第一行。第二行。]", typst)
        self.assertNotIn("[!WARNING] 第一行", typst)

    def test_derivation_qed_lands_before_the_warning_paragraph(self):
        draft = (
            "## 一节\n\n"
            "[推导] 推导正文：\n\n"
            "$$\na = b\n$$\n\n"
            "结论：成立。\n\n"
            "⚠ 原字幕有误。\n"
        )
        typst = render_typst(draft).typst
        start = typst.index("#proof[")
        proof = typst[start:typst.index("#h(2em)\u26a0", start)]
        self.assertIn("结论：成立。", proof)
        self.assertNotIn("原字幕有误", proof)

    def test_review_labels_get_their_own_line(self):
        draft = (
            "## 一节\n\n"
            "[例] 题面 —— 求 $X$。题目：条件。切入点：思路。关键步骤：步骤。易错点：坑。\n"
        )
        typst = render_typst(draft).typst
        self.assertIn("题目：条件。\n\n切入点：思路。", typst)
        self.assertNotIn("求 $X$。题目：", typst)

    def test_single_line_devices_stay_single(self):
        draft = (
            "## 一节\n\n"
            "[练习] 题面。\n\n"
            "这一句是正文。\n"
        )
        typst = render_typst(draft).typst
        self.assertIn("#yourturn[题面。 #workspace(n: 3)]", typst)
        self.assertIn("#h(2em)这一句是正文。", typst)

    def test_paragraph_count_includes_span_content(self):
        draft = (
            "## 一节\n\n"
            "[定理] 结论 —— 正文\n\n"
            "$$\na = b\n$$\n\n"
            "推论一段。\n"
        )
        rendered = render_typst(draft)
        self.assertGreaterEqual(rendered.paragraphs, 1)


class TestUnknownMarkerLint(unittest.TestCase):
    def test_unknown_marker_is_reported(self):
        from zju_lecture.note_lint import check_markdown

        issues = check_markdown("## 一节\n\n[推导] 能量密度 —— 具体形式\n")
        hits = [issue for issue in issues if issue.code == "unknown_marker"]
        self.assertEqual(len(hits), 1, issues)
        self.assertIn("推导", hits[0].message)

    def test_known_marker_is_not_reported(self):
        from zju_lecture.note_lint import check_markdown

        issues = check_markdown("## 一节\n\n[定义] 坡印廷矢量 —— 能流密度\n")
        self.assertFalse([issue for issue in issues if issue.code == "unknown_marker"])


# --------------------------------------------------------------- 渲染几何

def _poppler(name: str):
    """找真正是 Poppler 的可执行文件（Xpdf 的同名工具不支持 -bbox）。"""
    candidates = [shutil.which(name), "C:/texlive/2025/bin/windows/" + name + ".exe"]
    for candidate in candidates:
        if not candidate or not os.path.isfile(candidate):
            continue
        try:
            done = subprocess.run(
                [candidate, "-v"], capture_output=True, text=True, timeout=10
            )
        except (OSError, subprocess.SubprocessError):
            continue
        output = (done.stdout or "") + (done.stderr or "")
        if "Poppler" in output:
            return candidate
    return None


def _qed_center_y(png_path: str, page_width_pt: float):
    """在右侧边注栏里找 qed 方块（thm 蓝的实心矩形），返回中心 y（pt）。"""
    from PIL import Image

    image = Image.open(png_path).convert("RGB")
    width, height = image.size
    scale = width / page_width_pt  # px / pt
    target = (0x33, 0x60, 0x9B)
    pixels = image.load()
    rows = []
    for y in range(height):
        run = 0
        for x in range(int(width * 0.7), width):
            r, g, b = pixels[x, y]
            if abs(r - target[0]) <= 10 and abs(g - target[1]) <= 10 and abs(b - target[2]) <= 10:
                run += 1
                if run >= int(6 * scale):
                    rows.append(y)
                    break
            else:
                run = 0
    if not rows:
        return None
    return (min(rows) + max(rows)) / 2 / scale


class TestReviewLabelSplitter(unittest.TestCase):
    """「题目 / 切入点 / 关键步骤 / 易错点」的断段规则。"""

    def test_splits_after_a_sentence_end(self):
        self.assertEqual(
            split_review_labels("求 X。题目：A。切入点：B。"),
            ["求 X。", "题目：A。", "切入点：B。"],
        )

    def test_keeps_labels_that_are_not_at_a_sentence_boundary(self):
        text = "这道题的题目：求值。"
        self.assertEqual(split_review_labels(text), [text])

    def test_label_at_the_start_is_not_split_again(self):
        self.assertEqual(
            split_review_labels("题目：A。切入点：B。"),
            ["题目：A。", "切入点：B。"],
        )

    def test_plain_text_is_untouched(self):
        self.assertEqual(split_review_labels("没有标签的一段话。"), ["没有标签的一段话。"])


class TestQedGeometry(unittest.TestCase):
    """qed 方块必须落在证明最后一行，而不是第一行。"""

    def test_qed_sits_on_the_last_line_of_the_proof(self):
        typst = _poppler("typst") or None
        pdftoppm = _poppler("pdftoppm")
        pdftotext = _poppler("pdftotext")
        if not (pdftoppm and pdftotext):
            self.skipTest("没有 poppler 的 pdftoppm/pdftotext")
        try:
            from PIL import Image  # noqa: F401
        except ImportError:
            self.skipTest("没有 Pillow")

        note = (
            "## 一节\n\n"
            "[定理] 延迟性质 —— 若 $L[f] = F(s)$，则\n\n"
            "$$\nL[f(t-t_0)u(t-t_0)] = e^{-s t_0} F(s)\n$$\n\n"
            "[证明] 直接用定义，把积分区间拆开：\n\n"
            "$$\nA = B\n$$\n\n"
            "令 $u = t - t_0$，则下限仍是 $0$，代入即可：\n\n"
            "$$\nC = D\n$$\n\n"
            "关键是那个截断因子：不写 $u(t-t_0)$，公式就不成立，证毕。\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "note.pdf")
            rendered = render_handout(note, workspace_root=tmp)
            result = compile_handout(rendered.typst, pdf, workspace_root=tmp)
            if not result.ok:
                self.skipTest("编译不出 PDF：" + "；".join(result.errors))
            image_prefix = os.path.join(tmp, "page")
            subprocess.run(
                [pdftoppm, "-r", "150", "-png", "-singlefile", "-f", "1", "-l", "1",
                 pdf, image_prefix],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            square_y = _qed_center_y(image_prefix + ".png", 595.28)
            self.assertIsNotNone(square_y, "没有找到 qed 方块")
            boxes = subprocess.run(
                [pdftotext, "-f", "1", "-l", "1", "-bbox", pdf, "-"],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
            ).stdout
        words = []
        for match in re.finditer(
            r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]+)</word>',
            boxes,
        ):
            words.append(
                (
                    float(match.group(1)),
                    float(match.group(2)),
                    float(match.group(3)),
                    float(match.group(4)),
                    match.group(5),
                )
            )
        proof = [word for word in words if word[4].startswith("Proof.")]
        self.assertTrue(proof, "没有找到 Proof. 标记")
        # 页脚页码在 790pt 以下；正文最后一行的 y 取页脚以上的最大值。
        body = [word for word in words if word[1] < 760]
        last = max(body, key=lambda word: word[3])
        first_y = (proof[0][1] + proof[0][3]) / 2
        last_y = (last[1] + last[3]) / 2
        # 方块在最后一行（允许 ±1 行高），而不是第一行。
        self.assertLess(abs(square_y - last_y), 18, (square_y, last_y, first_y))
        self.assertGreater(square_y, first_y + 40, (square_y, first_y))


class TestImageEndsSpan(unittest.TestCase):
    """独立图片行收尾跨段装置（v2.2.13：BJT 讲义图 7 被吞进 π 定义框）。

    编译退出码 0 抓不到这种错位，只能靠 main.typ / 逐页 PNG；这里在渲染层
    把「#figure 不能出现在 #definition(...)[…] 里」钉死。
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        with open(os.path.join(self.tmp.name, "fig.png"), "wb") as fh:
            fh.write(b"\x89PNG\r\n\x1a\n")  # _resolve_image 只要求文件存在
        self.note_path = os.path.join(self.tmp.name, "note.md")

    def _render(self, text: str) -> str:
        return render_handout(
            text, workspace_root=self.tmp.name, note_path=self.note_path
        ).typst

    def test_standalone_image_ends_the_definition_span(self):
        text = (
            "## 2.5 小节\n\n"
            "[定义] 混合 π 模型 —— 三条约定。\n\n"
            "- 第一条。\n- 第二条。\n\n"
            "![图 7](fig.png)\n"
            "*图 7：T 型电路*\n\n"
            "[定义] T 型等效电路 —— 正文。\n"
        )
        typst = self._render(text)
        start = typst.index('#definition("1.1"')
        # 第一个框的闭合括号：定义正文末尾紧跟的 "]"。
        def_close = typst.index("]\n", start)
        figure_at = typst.index("#figure")
        self.assertLess(def_close, figure_at)
        self.assertIn("- 第二条。", typst[start:def_close])
        self.assertNotIn("T 型电路", typst[start:def_close])
        self.assertIn('#figure(image("/fig.png", width: 100%)', typst)
        self.assertIn("#h(2em)_图 7：T 型电路_", typst)

    def test_first_image_after_marker_stays_in_the_box(self):
        text = (
            "## 一节\n\n"
            "[例] 例 1 ——\n\n"
            "![题面](fig.png)\n\n"
            "$$\na = b\n$$\n"
        )
        typst = self._render(text)
        example = typst[typst.index('#example("1.1"'):]
        self.assertIn("#figure", example)
        self.assertIn("$ a = b $", example)

    def test_image_ends_a_proof_without_moving_qed(self):
        text = (
            "## 一节\n\n"
            "[证明] 直接算：\n\n"
            "$$\na = b\n$$\n\n"
            "![配图](fig.png)\n\n"
            "收尾段落在图后。\n"
        )
        typst = self._render(text)
        figure = typst.index("#figure")
        proof = typst[typst.index("#proof["):figure]
        self.assertIn("$ a = b $", proof)
        self.assertNotIn("收尾段落在图后", proof)
        self.assertIn("#h(2em)收尾段落在图后", typst)

    def test_inline_image_is_not_a_boundary(self):
        text = (
            "## 一节\n\n"
            "[定义] 混合模型 —— 正文。\n\n"
            "前面有字 ![小图](fig.png) 后面也有字。\n"
        )
        typst = self._render(text)
        definition = typst[typst.index('#definition("1.1"'):]
        self.assertIn("前面有字", definition)
        self.assertIn("后面也有字", definition)
        self.assertNotIn("#figure", definition)

    def test_label_on_marker_line_survives_the_image_boundary(self):
        text = (
            "## 一节\n\n"
            "[定义] π 模型 —— 正文 <def:pi>\n\n"
            "![图](fig.png)\n"
        )
        typst = self._render(text)
        self.assertIn("<def:pi>", typst)
        self.assertEqual(typst.count("<def:pi>"), 1)
        self.assertIn('"1.1"', typst)

    def test_fill_in_chain_also_ends_at_the_image(self):
        draft = (
            "## 一节\n\n"
            "[定义] π 模型 —— 三条约定。\n\n"
            "![图 7](fig.png)\n\n"
            "T 型正文。\n"
        )
        typst = render_typst(draft).typst
        def_end = typst.index("三条约定。") + len("三条约定。")
        def_end = typst.index("]", def_end)
        fig_pos = typst.index("fig.png")
        self.assertGreater(fig_pos, def_end)
        self.assertIn("#h(2em)T 型正文。", typst)

    def test_block_boundary_direct_cases(self):
        self.assertTrue(block_boundary("![x](a.png)"))
        self.assertTrue(block_boundary("![x](a.png)", proof=True))
        self.assertFalse(block_boundary("![x](a.png)", after_marker=True))
        self.assertFalse(block_boundary("有字 ![x](a.png) 也有字"))
        self.assertFalse(block_boundary("![x](a.png \"题注\")", after_marker=True))
        self.assertTrue(block_boundary("---"))
        self.assertTrue(block_boundary("<details>"))
        self.assertFalse(block_boundary("**思路分析**：先看边界。", example=True))
        self.assertFalse(block_boundary("**解法：**", example=True))
        self.assertTrue(block_boundary("**周期函数的处理**", example=True))
        self.assertTrue(block_boundary("**历史意义** `[00:31]`：下一话题。", example=True))
        self.assertFalse(block_boundary("**充分性**：设 $x>0$。", proof=True))
        self.assertFalse(block_boundary("**第一步：**", proof=True))
        self.assertTrue(block_boundary("**应用** `[00:31]`：下一话题。", proof=True))
        self.assertTrue(block_boundary("**怎么修**：补位移电流。", example=False))

    def test_example_free_bold_labels_stay_inside_box_in_both_pipelines(self):
        text = (
            "## 一节\n\n"
            "[例] 求导示例 —— 求 $f(x)=x^2$ 的导数。\n\n"
            "**思路切入**：利用幂函数求导法则。\n\n"
            "**思路分析**：把指数提前。\n\n"
            "**解法：**\n\n"
            "1. 写出幂函数求导公式；\n"
            "2. 代入得 $f'(x)=2x$。\n\n"
            "**注意**：常数项导数为 0。\n\n"
            "**历史意义** `[00:31]`：下一话题。\n"
        )
        handout_typst = render_handout(text).typst
        handout_ex = handout_typst[
            handout_typst.index("#example("):handout_typst.index("#h(2em)*历史意义*")
        ]
        for label in ("思路切入", "思路分析", "解法：", "注意"):
            self.assertIn("*" + label + "*", handout_ex)
        self.assertIn("#h(2em)*历史意义*", handout_typst)

        study_typst = render_typst(text).typst
        study_ex = study_typst[
            study_typst.index("#example["):study_typst.index("#h(2em)*历史意义*")
        ]
        for label in ("思路切入", "思路分析", "解法：", "注意"):
            self.assertIn("*" + label + "*", study_ex)
        self.assertIn("#h(2em)*历史意义*", study_typst)

    def test_proof_bold_substeps_stay_inside_proof_in_both_pipelines(self):
        text = (
            "## 一节\n\n"
            "[证明] 分两步完成：\n\n"
            "**充分性**：设 $x>0$，显然成立。\n\n"
            "**必要性：**\n\n"
            "1. 反设 $x\\le 0$；\n"
            "2. 导出矛盾。\n\n"
            "**工程应用** `[00:45]`：下一话题。\n"
        )
        handout_typst = render_handout(text).typst
        handout_proof = handout_typst[
            handout_typst.index("#proof["):handout_typst.index("#h(2em)*工程应用*")
        ]
        self.assertIn("*充分性*", handout_proof)
        self.assertIn("*必要性：*", handout_proof)
        self.assertIn("导出矛盾", handout_proof)

        study_typst = render_typst(text).typst
        study_proof = study_typst[
            study_typst.index("#proof["):study_typst.index("#h(2em)*工程应用*")
        ]
        self.assertIn("*充分性*", study_proof)
        self.assertIn("*必要性：*", study_proof)
        self.assertIn("导出矛盾", study_proof)


class TestHrDividerBoundary(unittest.TestCase):
    """水平分隔线 ``---`` 必须收尾跨段装置并在框外排成 ``#divider``（不能变成框末 ``—``）。"""

    def test_definition_ends_before_hr_in_both_pipelines(self):
        text = (
            "## 一节\n\n"
            "[定义] 总体 ——\n"
            "1. 有限总体。\n\n"
            "---\n\n"
            "## 下一节\n\n"
            "正文。\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            start = typst.index("#definition")
            divider_at = typst.index("#divider", start)
            between = typst[start:divider_at]
            self.assertNotIn("---", between)
            self.assertIn("]\n", between)
            self.assertLess(divider_at, typst.index("= 下一节"))

    def test_example_ends_before_hr_in_both_pipelines(self):
        text = (
            "## 一节\n\n"
            "[例] 题面 —— 解。\n\n"
            "- 易错点。\n\n"
            "---\n\n"
            "下一段正文。\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            start = typst.index("#example")
            divider_at = typst.index("#divider", start)
            between = typst[start:divider_at]
            self.assertNotIn("---", between)
            self.assertIn("易错点。", between)
            self.assertIn("#h(2em)下一段正文。", typst[divider_at:])


class TestIntuitionAttachedListAndSchemeC(unittest.TestCase):
    """``[直觉]`` 收编紧随列表并采用方案 C（去底色 + 2pt 蓝左竖线）。"""

    def test_attached_list_moves_into_note_with_lead(self):
        text = (
            "## 一节\n\n"
            "[直觉] 不等式放大的几何本质 `[00:45]`：\n"
            "- 第一点；\n"
            "- 第二点。\n\n"
            "普通正文段落。\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("#note(lead: [不等式放大的几何本质", typst)
            note_start = typst.index("#note(lead:")
            next_para = typst.index("#h(2em)普通正文段落。")
            fragment = typst[note_start:next_para]
            self.assertIn("- 第一点；", fragment)
            self.assertIn("- 第二点。", fragment)

    def test_colon_plus_blank_line_also_attaches_list(self):
        text = (
            "## 一节\n\n"
            "[直觉] 要点如下：\n\n"
            "- 第一点；\n"
            "- 第二点。\n\n"
            "普通正文段落。\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("#note(lead: [要点如下：])", typst)
            self.assertIn("#h(2em)普通正文段落。", typst)

    def test_single_sentence_note_keeps_plain_call_and_body_outside(self):
        text = "## 一节\n\n[直觉] 单句直觉。\n\n普通正文。\n"
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("#note[单句直觉。]", typst)
            self.assertNotIn("#note(lead:", typst)
            self.assertIn("#h(2em)普通正文。", typst)

    def test_templates_use_scheme_c_left_bar_without_fill(self):
        handout_tpl = os.path.join(ROOT, "zju_lecture", "handout_prelude.typ")
        vendored_lib = os.path.join(
            ROOT, "zju_lecture", "typst-packages", "preview", "scholia", "0.1.0", "src", "lib.typ"
        )
        for path in (handout_tpl, vendored_lib):
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            note_def = text[text.index("#let note("):text.index("#let ", text.index("#let note(") + 5)]
            self.assertNotIn("fill: tint(", note_def, path)
            self.assertIn("1.0pt +", note_def, path)
            self.assertIn("thm", note_def, path)
            self.assertNotIn("[直觉]", note_def, path)
            self.assertIn("below: 0.55em", note_def, path)
            self.assertIn("lead: none", note_def, path)


class TestPracticeStemAbsorption(unittest.TestCase):
    """``[练习]`` 收编多行题干/公式/子问（至 ``<details>``），避免割裂与误判 ``#selftest``。"""

    def test_practice_stem_with_display_math_before_details(self):
        text = (
            "## 自测题\n\n"
            "[练习] 1. 设随机变量：\n\n"
            "$$\nY_n = x\n$$\n\n"
            "试求 $c$。\n\n"
            "<details>\n<summary>查看答案</summary>\n\n解：$c=1$。\n\n</details>\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertNotIn("#selftest", typst)
            start = typst.index("#yourturn[")
            ans = typst.index('#answer("查看答案")[')
            fragment = typst[start:ans]
            self.assertIn(r"1\. 设随机变量：", fragment)
            self.assertIn("$ Y_n = x $", fragment)
            self.assertIn("试求 $c$。", fragment)
            self.assertNotIn("+ 设随机变量", fragment)
            self.assertIn("解：$c=1$。", typst[ans:])

    def test_practice_stem_with_subquestions_before_details(self):
        text = (
            "## 自测题\n\n"
            "[练习] 2. 分别求出：\n"
            "1. 第一小问；\n"
            "2. 第二小问。\n\n"
            "<details>\n<summary>答案</summary>\n\n解。\n\n</details>\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertNotIn("#selftest", typst)
            start = typst.index("#yourturn[")
            ans = typst.index('#answer("答案")[')
            fragment = typst[start:ans]
            self.assertIn(r"2\. 分别求出：", fragment)
            self.assertIn("+ 第一小问；", fragment)
            self.assertIn("+ 第二小问。", fragment)

    def test_practice_without_details_attaches_list_not_prose(self):
        text = (
            "## 一节\n\n"
            "[练习] 思考以下两点：\n"
            "- 条件 A；\n"
            "- 条件 B。\n\n"
            "这一句是普通正文。\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            start = typst.index("#yourturn[")
            body = typst.index("#h(2em)这一句是普通正文。")
            fragment = typst[start:body]
            self.assertIn("- 条件 A；", fragment)
            self.assertIn("- 条件 B。", fragment)

    def test_practice_still_stops_before_unrelated_body_and_later_selftest(self):
        text = (
            "## 一节\n\n"
            "[练习] 题面。\n\n"
            "中间是普通正文。\n\n"
            "**1.** 自测题。\n\n"
            "<details>\n<summary>答案</summary>\n\n解。\n\n</details>\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("#yourturn[题面。", typst)
            self.assertIn("#h(2em)中间是普通正文。", typst)
            self.assertIn("#selftest(1)[自测题。]", typst)


class TestIntuitionDoesNotSwallowEmphasis(unittest.TestCase):
    """``[直觉]`` 不得吞掉句末内联 ``[强调]``/``[易错]``/``[弱注]`` 或紧随结构块。"""

    def test_inline_emphasis_after_intuition_splits_out_of_note(self):
        text = (
            "## 一节\n\n"
            "[直觉] 把无穷维空间上的线性问题投影到正交基上 [00:53]-[00:54]。"
            "[强调] 该方法强依赖方程与边界的线性性 [00:54]。\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            note_at = typst.index("#note[")
            accent_at = typst.index("#accent[")
            self.assertLess(note_at, accent_at)
            note_fragment = typst[note_at:accent_at]
            self.assertNotIn("强调", note_fragment)
            self.assertNotIn("强依赖", note_fragment)
            self.assertIn("该方法强依赖方程与边界的线性性", typst[accent_at:])

    def test_multiple_inline_markers_and_divider_with_math(self):
        text = (
            "## 一节\n\n"
            "[直觉] 这意味着 $x = 1$。[强调] 必须线性。[易错] 别漏掉 $x \\neq 0$。[分隔] 后续正文。\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("#note[这意味着", typst)
            self.assertIn("#accent[必须线性。]", typst)
            self.assertIn("#warn[别漏掉", typst)
            self.assertIn("#divider", typst)
            self.assertIn("#h(2em)后续正文。", typst)
            self.assertNotIn(r"\[强调\]", typst)
            self.assertNotIn(r"\[易错\]", typst)
            self.assertNotIn(r"\[分隔\]", typst)

    def test_inline_code_and_list_items_are_not_split(self):
        text = (
            "## 一节\n\n"
            "[直觉] 用法见 `[强调] 示例`。\n\n"
            "- 第一项。[强调] 仍属于列表。\n"
            "- 第二项。\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("#note[用法见 ", typst)
            self.assertIn("[强调] 示例", typst)
            self.assertNotIn("#accent[", typst)
            self.assertIn("- 第一项。", typst)
            self.assertIn("- 第二项。", typst)

    def test_intuition_stops_before_adjacent_blocks_without_blank_line(self):
        cases = [
            ("> [!IMPORTANT]\n> 重点内容。", "#keypoint["),
            ("> 引用内容。", "引用内容。"),
            ("⚠ 提醒内容。", "⚠ 提醒内容。"),
            ("**伪标题**", "*伪标题*"),
            ("[推导] 推导内容。", "#proof[推导内容。]"),
            ("![图](a.png)", "a.png"),
        ]
        for follower, expected_tail in cases:
            text = f"## 一节\n\n[直觉] 一句话直觉。\n{follower}\n"
            for typst in (render_handout(text).typst, render_typst(text).typst):
                self.assertIn("#note[一句话直觉。]", typst, follower)
                note_end = typst.index("#note[一句话直觉。]") + len("#note[一句话直觉。]")
                if expected_tail != "a.png":
                    self.assertIn(expected_tail, typst[note_end:], follower)


class TestEmphasisBlocksDoNotSwallowEachOther(unittest.TestCase):
    """``> [!IMPORTANT]`` 与 ``[强调]``/``[易错]``/``[弱注]`` 不得相互吞并。"""

    def test_important_only_wrapping_warn_and_aside_splits_without_empty_keypoint(self):
        variants = (
            (
                "## 一节\n\n"
                "> [!IMPORTANT]\n"
                "> [易错]老师反复强调（含课后答疑 [00:16]）：外力脉冲必须放在最高阶初值上。"
                "[弱注]投影第 39 页幻灯片有笔误，上文已修正。\n"
            ),
            (
                "## 一节\n\n"
                "> [!IMPORTANT] [易错]老师反复强调（含课后答疑 [00:16]）：外力脉冲必须放在最高阶初值上。"
                "[弱注]投影第 39 页幻灯片有笔误，上文已修正。\n"
            ),
        )
        for text in variants:
            for typst in (render_handout(text).typst, render_typst(text).typst):
                self.assertNotIn("#keypoint[", typst)
                self.assertNotIn(r"\[易错\]", typst)
                self.assertNotIn(r"\[弱注\]", typst)
                self.assertIn("#warn[老师反复强调", typst)
                self.assertIn("#aside[投影第 39 页幻灯片有笔误，上文已修正。]", typst)
                self.assertIn("#warn[老师反复强调", typst)
                warn_end = typst.index("#warn[")
                aside_at = typst.index("#aside[")
                self.assertLess(warn_end, aside_at)
                self.assertIn("\n\n#aside[", typst)

    def test_important_body_and_trailing_markers_split_into_distinct_blocks(self):
        text = (
            "## 一节\n\n"
            "> [!IMPORTANT]\n"
            "> 必须保证边界条件满足齐次性。\n"
            "> [易错] 不要把非齐次项塞进低阶初值。\n"
            "> [弱注] 教材第 4 章给出了等价推导。\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("#keypoint[*重点*　必须保证边界条件满足齐次性。]", typst)
            self.assertIn("#warn[不要把非齐次项塞进低阶初值。]", typst)
            self.assertIn("#aside[教材第 4 章给出了等价推导。]", typst)
            self.assertNotIn(r"\[易错\]", typst)
            self.assertNotIn(r"\[弱注\]", typst)

    def test_consecutive_quote_alerts_without_blank_line_do_not_merge(self):
        text = (
            "## 一节\n\n"
            "> [!IMPORTANT] 第一条重点。\n"
            "> [!WARNING] 第二条注意。\n"
        )
        handout_typst = render_handout(text).typst
        self.assertIn("#keypoint[*重点*　第一条重点。]", handout_typst)
        self.assertIn("*注意*　第二条注意。", handout_typst)
        self.assertNotIn("[!WARNING]", handout_typst)

        study_typst = render_typst(text).typst
        self.assertIn("#keypoint[*重点*　第一条重点。]", study_typst)
        self.assertIn("#quoted[*注意*　第二条注意。]", study_typst)
        self.assertNotIn("[!WARNING]", study_typst)

    def test_inline_markers_after_bold_colon_and_stacked_markers(self):
        text = (
            "## 一节\n\n"
            "[强调] **重点结论。**[易错] 别漏掉符号。\n\n"
            "[强调] **Important.** [易错] Trap.\n\n"
            "[强调] 注意：[弱注] 补充说明。\n\n"
            "[强调] [易错] 叠放标记只保留内层语义。\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("#accent[*重点结论。*]", typst)
            self.assertIn("#warn[别漏掉符号。]", typst)
            self.assertIn("#accent[*Important.*]", typst)
            self.assertIn("#warn[Trap.]", typst)
            self.assertIn("#accent[注意：]", typst)
            self.assertIn("#aside[补充说明。]", typst)
            self.assertIn("#warn[叠放标记只保留内层语义。]", typst)
            self.assertNotIn(r"\[易错\]", typst)
            self.assertNotIn(r"\[弱注\]", typst)

    def test_inline_code_and_list_inside_quote_are_not_falsely_split(self):
        text = (
            "## 一节\n\n"
            "> [!IMPORTANT]\n"
            "> 用法见 `[易错] 示例`。\n"
            "> - 第一项。[强调] 仍属于列表。\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("#keypoint[*重点*　", typst)
            self.assertIn("[易错] 示例", typst)
            self.assertNotIn("#warn[", typst)
            self.assertNotIn("#accent[", typst)

    def test_emphasis_marker_inside_details_answer_is_rendered(self):
        text = (
            "## 一节\n\n"
            "**1.** 题干。\n\n"
            "<details>\n"
            "<summary>答案</summary>\n\n"
            "解答正文。\n\n"
            "[易错] 答案里的易错点。\n\n"
            "</details>\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("#selftest(1)[题干。]", typst)
            self.assertIn("#warn[答案里的易错点。]", typst)
            self.assertNotIn(r"\[易错\]", typst)

    def test_aside_inside_quote_or_on_next_line_omits_marker_label(self):
        quoted_variants = (
            (
                "## 一节\n\n"
                "> [弱注] 投影第 53 页（截图第 57 页）在列出 $\\psi_n$ 的积分表达式时，"
                "被积函数误印成了 $\\varphi(\\xi)$，实际应为 $\\psi(\\xi)$。\n"
            ),
            "## 一节\n\n> [弱注]\n> 投影第 53 页。\n",
        )
        for text in quoted_variants:
            handout_typst = render_handout(text).typst
            self.assertIn("left: 2pt", handout_typst)
            self.assertIn("#aside[投影第 53 页", handout_typst)
            self.assertNotIn("弱注", handout_typst)

            study_typst = render_typst(text).typst
            self.assertIn("#quoted[\n#aside[投影第 53 页", study_typst)
            self.assertNotIn("弱注", study_typst)

        bare = "## 一节\n\n[弱注]\n投影第 53 页。\n"
        for typst in (render_handout(bare).typst, render_typst(bare).typst):
            self.assertIn("#aside[投影第 53 页。]", typst)
            self.assertNotIn("弱注", typst)
            self.assertNotIn("#quoted", typst)


class TestOrderedListNumbering(unittest.TestCase):
    """有序列表中间夹块级公式、代码块或被正文打断时不得重置回 ``1.``。"""

    def test_indented_display_math_between_ordered_items_keeps_single_enum(self):
        text = (
            "## 一、冲激法\n\n"
            "1. 代入方程并逐项比较系数：\n\n"
            "   $$\n"
            "   \\begin{cases}\n"
            "   T_n'(t) + a T_n(t) = f_n(t), & t > 0 \\\\\n"
            "   T_n(0) = \\varphi_n\n"
            "   \\end{cases}\n"
            "   $$\n\n"
            "2. 求解模态方程：\n\n"
            "   $$\n"
            "   T_n(t) = e^(-t)\n"
            "   $$\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("+ 代入方程并逐项比较系数：\n\n  $ cases(", typst)
            self.assertIn("\n\n+ 求解模态方程：\n\n  $ T_n(t) = ", typst)

    def test_unindented_display_math_between_ordered_items_stays_inside_item(self):
        text = (
            "## 一节\n\n"
            "1. 第一步：\n\n"
            "$$\n"
            "x = 1\n"
            "$$\n\n"
            "2. 第二步：\n\n"
            "$$\n"
            "x = 2\n"
            "$$\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("+ 第一步：\n\n  $ x = 1 $\n\n+ 第二步：", typst)

    def test_explicit_non_one_start_after_interruption_uses_enum_item(self):
        text = (
            "## 一节\n\n"
            "1. 第一步。\n\n"
            "[易错] 别漏掉边界条件。\n\n"
            "2. 第二步。\n"
            "3. 第三步。\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("+ 第一步。", typst)
            self.assertIn("#warn[别漏掉边界条件。]", typst)
            self.assertIn("#enum.item(2)[第二步。]", typst)
            self.assertIn("+ 第三步。", typst)

    def test_ordered_list_with_code_and_para_inside_example_keeps_numbering(self):
        text = (
            "## 一节\n\n"
            "[例] 数值迭代 —— 按两步计算：\n\n"
            "1. 初始化：\n\n"
            "   ```python\n"
            "   x = 0\n"
            "   ```\n\n"
            "   补充说明。\n\n"
            "2. 迭代更新。\n"
        )
        for typst in (render_handout(text).typst, render_typst(text).typst):
            self.assertIn("+ 初始化：\n\n  #raw(", typst)
            self.assertIn("\n\n  补充说明。\n\n+ 迭代更新。", typst)

    @unittest.skipUnless(find_typst(), "本机没有 Typst，跳过真实编译")
    def test_compiled_pdf_preserves_ordered_numbers_around_equations(self):
        try:
            from pypdf import PdfReader
        except ImportError:
            self.skipTest("缺少 pypdf，跳过 PDF 文本校验")

        text = (
            "# 标题\n\n"
            "## 一、步骤\n\n"
            "1. 第一步推导：\n\n"
            "   $$\n"
            "   a = b\n"
            "   $$\n\n"
            "2. 第二步结论。\n"
        )
        rendered = render_handout(text)
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = os.path.join(directory, "out.pdf")
            result = compile_handout(rendered.typst, pdf_path, workspace_root=directory)
            self.assertTrue(result.ok, result.errors[:4])
            extracted = "\n".join(page.extract_text() for page in PdfReader(pdf_path).pages)
            self.assertIn("1. 第一步推导：", extracted)
            self.assertIn("2. 第二步结论。", extracted)


if __name__ == "__main__":
    unittest.main()
