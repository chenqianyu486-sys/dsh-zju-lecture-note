# -*- coding: utf-8 -*-
"""讲义 → 填空式学习笔记（底稿 → Typst → PDF）。

为什么单独一个模块
------------------
讲义是 Markdown，笔记是 Typst，中间夹着两次性质完全不同的转换：

1. **内容重排**：把讲义的叙述拆成「直觉 / 定义 / 定理 / 证明 / 练习 / 边注」，
   并决定哪里该挖空。这是**判断题**，属于人或模型（见 ``skills/scholia-notes/SKILL.md``
   第一阶段）。
2. **排版转换**：把受限语法的底稿翻译成 Typst 并编译。这是**计算题**，由本模块做
   （SKILL.md 第二阶段）。

本模块只做第 2 件事，所以它可以是确定的、可测的：底稿语法受限 → 转换规则固定 →
同一份底稿永远编译出同一份 PDF。

不做什么
--------
不替使用者「总结」讲义、不判断哪句是定理、不自动挖空。
自动挖空等于把「考什么」的决定权从读者/教师手里拿走，而那恰恰是这份笔记的意义。

字体与分发
----------
默认会覆盖 ``body`` / ``math`` / ``heading`` / ``sans`` 为 ``STIX Two``（SIL OFL）
或 Typst 内嵌字体，避免上游默认表里的商业专有字体（Optima / Avenir Next / Menlo /
Songti SC）子集进入可再分发的 PDF。残留风险见 ``skills/scholia-notes/SKILL.md``
「字体与分发」一节——``note`` / ``sidenote`` / ``label-it`` 直接读包内 default-fonts，
``fonts:`` 覆盖进不去，要彻底可控只能 vendor 上游包。

只依赖标准库。
"""

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from itertools import count
from typing import Dict, List, Optional, Sequence, Tuple

from .markdown_code import (
    IMAGE_LINE_RE, INLINE_CODE_RE, code_block_typst, fenced_line_flags,
    is_fence_close, opening_fence, transform_prose,
)

__all__ = [
    "StudyNotesError",
    "DraftResult",
    "RenderResult",
    "CompileResult",
    "build_draft",
    "render_typst",
    "compile_project",
    "find_typst",
    "latex_to_typst",
    "pad_inline_math",
    "split_quote_alert",
    "is_quote_alert_line",
    "is_quote_inline_marker",
    "split_quote_segments",
    "ListItem",
    "parse_list_span",
    "format_list_items_typst",
    "collect_note_extra",
    "collect_practice_extra",
    "is_overview_section",
    "parse_timeline_list",
    "parse_timeline_table",
]


class StudyNotesError(Exception):
    """底稿/讲义不合法，或环境缺前置条件（典型是没装 Typst）。"""


# --------------------------------------------------------------------------- 常量

#: 底稿行标记 → (Typst 调用, 形态)
#:
#: 形态说明：
#:   ``single`` —— 单个内容块：``#call[内容]``
#:   ``knot``   —— 标题/来源标签/正文 的可选组合，见 :func:`_render_knot`
#:   ``none``   —— 不带内容（``[分隔]``）
MARKERS: Dict[str, Tuple[Optional[str], str]] = {
    "直觉": ("note", "single"),
    "定义": ("definition", "knot"),
    "公理": ("axiom", "knot"),
    "假设": ("assumption", "knot"),
    "记号": ("notation", "knot"),
    "定理": ("theorem", "knot"),
    "引理": ("lemma", "knot"),
    "命题": ("proposition", "knot"),
    "推论": ("corollary", "knot"),
    "例": ("example", "knot"),
    "例子": ("example", "knot"),
    "旁注": ("remark", "single"),
    "证明": ("proof", "single"),
    "练习": ("yourturn", "single"),
    "边注": ("recall", "single"),
    "边注!": ("sidenote", "single"),
    "强调": ("accent", "single"),
    "易错": ("warn", "single"),
    "弱注": ("aside", "single"),
    "触发": ("trigger", "single"),
    "分隔": (None, "none"),
}

#: 底稿里允许直接以 `#` 开头的 Typst 助手。其余的 `#` 一律转义成字面量。
TYPST_HELPERS = frozenset({
    "accent", "mark-key", "warn", "aside", "divider", "note", "definition",
    "theorem", "lemma", "proposition", "corollary", "example", "proof",
    "yourturn", "recall", "sidenote", "trigger", "remark", "TODO", "workspace",
    "label-it", "cover", "scholia", "use-palette", "fillin", "timeline",
    "text", "emph", "strong", "box", "block", "table", "figure", "heading", "list",
})

#: 标题与正文之间的分隔符（长破折号优先，其次是两侧带空格的短横线）。
_KNOT_SEPARATORS = ("——", "—", " - ", " – ", " -", "- ")

#: 填空线：连续 4 个及以上下划线算一个空位。
_FILLIN_RE = re.compile(r"_{4,}")

#: 标题里手写的编号：渲染器自己编号，这里只负责剥掉。
#:
#: 两条链路共用同一套规则（阅读版从本模块 import），避免「A 剥了、B 没剥」
#: 导致同一份底稿在两种 PDF 里标题不一致。
HEADING_NUM_RES = (
    # 中文序号：一、 / （二） / 三.
    re.compile(r"^[（(]?[一二三四五六七八九十百零〇]+[）)]?[、.．,，:：)）]\s*"),
    # 带点分层的阿拉伯编号：2.1 / 2.1.3（必须整体剥掉，否则会剩一个「1」）
    re.compile(r"^\d+(?:\.\d+)+"),
    # 单层阿拉伯编号：1. / 2、 / 3（后面必须有分隔符或空格）
    re.compile(r"^\d{1,2}(?:[、.．,，:：)）]|\s+)"),
)


def strip_heading_number(title: str) -> str:
    """剥掉标题里手写的编号（``一、`` / ``1.2`` / ``3 ``）。

    渲染器会给标题自动编号；手写编号会叠成「1 1.」，见 format-spec.md §3。
    """
    for pattern in HEADING_NUM_RES:
        stripped = pattern.sub("", title, count=1)
        if stripped != title:
            return stripped.strip()
    return title

#: 每节的框（所有类型合计）上限。超过就是「滥用」——
#: 口径见 ``skills/scholia-notes/references/format-spec.md`` §2.2。
KNOT_BUDGET_PER_SECTION = 2

#: 方框 : 正文段落 的目标比值。1:8 比较稳，1:4 偏多。
KNOT_RATIO_TARGET = 8
KNOT_RATIO_TOO_MANY = 4

#: 块级公式的上下间距。**显式**给出，不让它依赖 ``par.spacing`` ——
#: 否则一调段间距，公式就会贴到上下段落上（实测直接重叠）。
EQUATION_BLOCK_SPACING = "1.6em"

#: 方程组（``cases``）相邻分支的间距。Typst 默认 ``0% + 0.2em``，带分式的
#: 两行几乎贴在一起（实测分子压到上一行分母）；0.6em 留出呼吸又不散架。
#: 列距由转换器在条件列前补 ``quad``（cases 的列距是固定值，set 不了）。
CASES_ROW_GAP = "0.6em"

#: 中文正文的排版参数（口径见 ``format-spec.md`` §1.2）：
#:
#: - **段首空两格**：用 ``#h(2em)`` 显式顶首行，**不用** ``par.first-line-indent``。
#:   Typst 只在「前一个兄弟元素是段落」时才应用首行缩进；标题后、块后、图后、
#:   公式后的段落一律不缩进（实测）。而 ``#h(2em)`` 是行内元素，
#:   放在段首就会把首行顶开两格、第二行回到版心 —— 与位置无关，处处一致。
#: - **段间距略大于行间距**（``spacing: 0.95em`` vs ``leading: 0.72em``）：
#:   段落之间比行与行之间多一点点留白，段落看得出来，但不至于让人以为换了一节。
BODY_LEADING = "0.72em"
BODY_SPACING = "0.95em"

#: 段首缩进两格的实现：行内空白顶开首行。
BODY_INDENT = "#h(2em)"

#: 行内公式的上下留白（见 ``typography-spec.md`` §3.2）。
#:
#: Typst 的行内数学盒子高度是**固定值**（11pt 下实测 0.68em，与内容无关）：
#: 分式的分子/分母、根式、大算子的上下限会溢出这个盒子，直接压到邻行上
#: （带 ``\frac`` 的行，墨迹比行盒低约 7pt，与下一行重叠 1–4pt）。所以留白
#: 只能显式给，分两处：
#:
#: * prelude 里的 ``#show math.equation.where(block: false)`` 给**每个**行内
#:   公式补 ``top`` / ``bottom`` 这一点（上下标也吃到了）；
#: * 渲染器 :func:`pad_inline_math` 只给「结构上会撑高」的公式再补
#:   ``INLINE_MATH_TALL_INSET`` 的下留白 —— 固定留白按最大高度给，会把只有
#:   ``$x$`` 的行也撑松，整页节奏就散了。
INLINE_MATH_INSET_TOP = "0.12em"
INLINE_MATH_INSET_BOTTOM = "0.10em"
INLINE_MATH_TALL_INSET = "0.30em"

#: 「结构上会撑高」的行内公式，按**转换后的 Typst 形态**判断。
#: 两条链路（阅读版 / 填空笔记）共用同一张表，改这里就两边同时生效。
#:
#: 尾部的 ``(?![A-Za-z])`` 不能用 ``\b``：Typst 里大算子几乎总带下标
#: （``integral_Omega``、``sum_(k=1)^n``），而 ``_`` 在正则里算单词字符，
#: ``\b`` 在那里根本不断词，结果「有积分/求和的行」全被漏掉。
_TALL_INLINE_MATH_RE = re.compile(
    r"\b(?:frac|sqrt|root|binom|mat|cases)\s*\("
    r"|(?:integral|sum|prod|coprod|union|inter|limsup|liminf|lim)(?![A-Za-z])"
)


def pad_inline_math(math: str) -> str:
    """给「会撑高」的行内公式补下留白，返回可直接写进段落的 Typst 片段。

    ``math`` 是 ``$…$`` 形式的 Typst 数学。只有分式、根式、矩阵、大算子的
    上下限这类**结构上必然溢出**的公式才补 —— 见
    :data:`INLINE_MATH_TALL_INSET` 的注释。块级公式（``$ … $``）不补：
    它的上下间距由 ``block: true`` 的那条 show 规则负责。
    """
    if not (math.startswith("$") and math.endswith("$")) or len(math) < 3:
        return math
    inner = math[1:-1]
    if inner.startswith("$") or inner[:1].isspace():
        return math
    if not _TALL_INLINE_MATH_RE.search(inner):
        return math
    return "#box(inset: (bottom: " + INLINE_MATH_TALL_INSET + "), " + math + ")"


#: 列表排版：序号之间留出呼吸（0.3em 实测相邻条目几乎粘在一起），
#: 取 0.7em —— 介于「紧凑」与段间距 0.95em 之间。`-` 与 `+` 同一组参数，
#: 阅读版模板（handout_prelude.typ）与这里必须一致。
LIST_SPACING = "0.7em"
LIST_INDENT = "1.5em"

#: Typst 助手调用的开头（`#mark-key[` …）。
_HELPER_RE = re.compile(
    r"#(" + "|".join(
        sorted((re.escape(name) for name in TYPST_HELPERS), key=len, reverse=True)
    ) + r")\["
)

#: 证明骨架里的缺口标记：`[缺口: 关键那一步]`
_GAP_RE = re.compile(r"\[缺口\s*[:：]\s*([^\]]*)\]")

#: 自测题块：`<details><summary>答案</summary>…</details>`。
#: 阅读版与填空版都把它排成「题干琥珀框 + 框外答案」，题目与答案不再糊成一片。
_DETAILS_START_RE = re.compile(r"^<details\b", re.IGNORECASE)
_DETAILS_END_RE = re.compile(r"^</details\s*>", re.IGNORECASE)
_SUMMARY_LINE_RE = re.compile(r"<summary[^>]*>(.*?)</summary\s*>", re.IGNORECASE)

#: 自测题的编号写法：模型最常用 `**1.**`，也兼容 `1.` / `1、`。
_QUESTION_NUMBER_RE = re.compile(r"^\*\*\s*(\d+)\s*[.．、)）]\s*\*\*\s*")


def split_question_number(text: str) -> Tuple[str, str]:
    """把「**1.** 题干」拆成 ``("1", "题干")``；没有编号时返回 ``("", 原文)``。"""
    stripped = text.strip()
    match = _QUESTION_NUMBER_RE.match(stripped)
    if not match:
        return "", stripped
    return match.group(1), stripped[match.end():].strip()

#: 复习版例题的四段式标签。模型常把它们写进同一段（「…跳起来。切入点：…」），
#: 方框里会排成一大坨；渲染时在这些标签前断段，一条一行。
_REVIEW_LABEL_RE = re.compile(r"(?<=[。！？；])(题目|切入点|关键步骤|易错点|易错)\s*[：:]")


def split_review_labels(text: str) -> List[str]:
    """按「题目 / 切入点 / 关键步骤 / 易错点」把一段正文拆成多段。

    只在这些标签**紧跟句末标点**（或位于段首）时断段，正文一个字都不改 ——
    断的是排版段落，不是内容。标签排在段首时本来就在新行，不重复拆。
    """
    pieces: List[str] = []
    start = 0
    for match in _REVIEW_LABEL_RE.finditer(text):
        if match.start() <= start:
            continue
        pieces.append(text[start:match.start()])
        start = match.start()
    pieces.append(text[start:])
    return [piece.strip() for piece in pieces if piece.strip()]

#: 行首标记：`[定义] …`
_MARKER_RE = re.compile(r"^\[([^\]\n]{1,8})\]\s*(.*)$")

#: 句末标点后紧跟的底稿标记（如 `[直觉] ……。[强调] ……`）：模型常把 `[强调]` /
#: `[易错]` / `[弱注]` 当成行内标记直接接在句号后面，导致前面的 `[直觉]`（或其他
#: 装置）把整句吞进去并把 `[强调]` 原样印成字面量。在正文里按句末边界拆到新行，
#: 两条 PDF 链路都能把它当独立装置渲染，且不会误伤代码、公式或列表项。
_INLINE_MARKER_NAMES = "|".join(
    re.escape(name) for name in sorted(MARKERS, key=len, reverse=True)
)
_INLINE_CJK_CLOSE = r"(?:\*\*|\*|__|_|[”’」』）)])*"
_INLINE_EN_CLOSE = r"(?:\*\*|\*|__|_|[\"'\)])*"
_INLINE_MARKER_SPLIT_RE = re.compile(
    rf"((?:[。！？；：]{_INLINE_CJK_CLOSE}|[A-Za-z\)\]`'\"*_\x00][.!?;]{_INLINE_EN_CLOSE})\s*)"
    rf"(\[(?:{_INLINE_MARKER_NAMES})\])"
    rf"(?=\s*\S)"
)
_INLINE_DIVIDER_SPLIT_RE = re.compile(
    rf"((?:[。！？；：]{_INLINE_CJK_CLOSE}|[A-Za-z\)\]`'\"*_\x00][.!?;]{_INLINE_EN_CLOSE})\s*)"
    rf"(\[分隔\])"
    rf"(?=\s|$)"
)
_INLINE_DIVIDER_TAIL_RE = re.compile(r"^(\[分隔\])[ \t]+(\S.*)$")
_UNWRAPPABLE_OUTER_MARKERS = "|".join(
    re.escape(name)
    for name in sorted(
        (
            key
            for key, (call, shape) in MARKERS.items()
            if shape == "single" and call != "proof"
        ),
        key=len,
        reverse=True,
    )
)
_STACKED_MARKER_RE = re.compile(
    rf"^\[(?:{_UNWRAPPABLE_OUTER_MARKERS})\][ \t]*(\[(?:{_INLINE_MARKER_NAMES})\](?=\s*\S).*)$"
)
_INLINE_DOLLAR_MATH_RE = re.compile(r"(?<!\$)\$(?!\$)([^$\n]+?)(?<!\$)\$(?!\$)")


def split_inline_markers(text: str) -> str:
    """把紧跟在句末标点后的底稿标记（如 `。[强调] …`）拆到新行。

    假定外层已通过 :func:`transform_prose` 保护围栏与行内代码；这里额外保护单行
    `$…$` 公式并跳过 `$$` 块级公式、列表、表格、引用与标题行。
    """
    out: List[str] = []
    in_display = False
    for raw_line in text.splitlines(keepends=True):
        if raw_line.endswith("\n"):
            line, ending = raw_line[:-1], "\n"
        else:
            line, ending = raw_line, ""
        stripped = line.strip()
        if stripped == "$$":
            in_display = not in_display
            out.append(raw_line)
            continue
        if (
            in_display
            or not stripped
            or stripped.startswith(("$$", ">", "|", "#"))
            or _is_list_line(line)
        ):
            out.append(raw_line)
            continue

        math_prefix = "\x00ZJU-MATH\x00"
        while math_prefix in line:
            math_prefix += "\x00"
        kept_math: List[Tuple[str, str]] = []

        def protect_math(match: "re.Match[str]") -> str:
            token = f"{math_prefix}{len(kept_math)}\x00"
            kept_math.append((token, match.group(0)))
            return token

        protected = _INLINE_DOLLAR_MATH_RE.sub(protect_math, line)
        rewritten = _INLINE_MARKER_SPLIT_RE.sub(
            lambda m: m.group(1).rstrip(" \t") + "\n" + m.group(2),
            protected,
        )
        rewritten = _INLINE_DIVIDER_SPLIT_RE.sub(
            lambda m: m.group(1).rstrip(" \t") + "\n" + m.group(2),
            rewritten,
        )
        expanded: List[str] = []
        for sub in rewritten.split("\n"):
            while True:
                stacked = _STACKED_MARKER_RE.match(sub.lstrip())
                if not stacked:
                    break
                sub = stacked.group(1)
            tail = _INLINE_DIVIDER_TAIL_RE.match(sub.lstrip())
            if tail:
                expanded.append(tail.group(1))
                expanded.append(tail.group(2))
            else:
                expanded.append(sub)
        rewritten = "\n".join(expanded)

        for token, original in kept_math:
            rewritten = rewritten.replace(token, original)
        out.append(rewritten + ending)
    return "".join(out)

#: 行尾原生 label：`<def:xxx>`
_LABEL_RE = re.compile(r"\s*<([A-Za-z][A-Za-z0-9_.:-]*)>\s*$")

#: 原生交叉引用：`@def:xxx`
_REF_RE = re.compile(r"@[A-Za-z][A-Za-z0-9_.:-]*")
#: 行内代码 span（`` `…` ``）。Typst 的反引号是 raw，内容原样输出。
_INLINE_CODE_RE = INLINE_CODE_RE

#: 独占一行的公式：``$ … $``。
#:
#: Typst 只有在 ``$`` 之后有空白时，才把它当**块级公式**（居中 + 独立上下间距）；
#: 写成 ``$x$`` 的话，它只是「一行里的行内公式」—— 靠左排，还把首行缩进吃掉。
_DISPLAY_MATH_RE = re.compile(r"^\$([^$]+)\$$")

#: Markdown 有序列表 → Typst 的 ``+ ``
_OL_RE = re.compile(r"^(\s*)\d+[.)]\s+")
#: 无序列表项。`**粗体**` 不会被误判（`*` 后面紧跟的是 `*`，不是空白）。
_BULLET_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")

#: Markdown 表格行
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")

#: Markdown 水平分隔线。`---` 在 Typst markup 里会被智能标点排成一个
#: 孤立的「–」；底稿里出现时必须映射成 `#divider`，不能当普通段落。
_HR_RE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")

#: 伪标题：整行只有一段粗体（可带 `[mm:ss]` 时间码）。讲义里常拿它当小标题，
#: 它是**下一个话题**的抬头，不属于前一个装置的正文；跨段收集到这里收尾。
_PSEUDO_HEADING_RE = re.compile(
    r"^\*\*[^*\n]{1,40}\*\*(?:\s*`?\[\d{1,2}:\d{2}(?::\d{2})?\]`?)?\s*$"
)
#: 独占一行的粗体子标签（冒号写在粗体内且不带时间码），如 `**解法：**`、`**充分性：**`。
#: 在 `[例]` / `[证明]` 内它是引出后续列表或公式的子标签，不应被当成新话题伪标题截断。
_BOLD_COLON_SOLO_RE = re.compile(r"^\*\*[^*\n]{1,40}[：:]\*\*\s*$")

#: 行内粗体小标题：`**矛盾从哪里来** \`[00:05]\`–\`[00:06]\`：…`。
#: 它和整行粗体的伪标题是同一个意思（下一个话题的抬头），只是后面直接接了正文。
#: 例题四段式的标签（`**题目**：` 等）必须排除，否则 `[例]` 会被拆散。
_BOLD_LEAD_RE = re.compile(
    r"^\*\*([^*\n]{1,40})\*\*\s*"
    r"((?:`?\[\d{1,2}:\d{2}(?::\d{2})?\]`?\s*"
    r"(?:[–—~-]\s*`?\[\d{1,2}:\d{2}(?::\d{2})?\]`?)?\s*)?)"
    r"[：:]"
)
_REVIEW_HEAD_LABELS = frozenset({"题目", "切入点", "关键步骤", "易错点", "易错"})

#: 短引导词 + 时间码 + 冒号：`推导要点 \`[00:43]\`–\`[00:45]\`：…`。
#: 与粗体小标题同一个意思，只是作者没加粗；框在这一行收尾。证明块例外 ——
#: 证明的 qed 必须落在整段推导的末尾，不能因为一个「第一步 [00:12]：」就截断。
_PLAIN_LEAD_RE = re.compile(
    r"^([\u4e00-\u9fff][^\s：:，。；、（）()]{0,11})\s*"
    r"`?\[\d{1,2}:\d{2}(?::\d{2})?\]`?\s*"
    r"(?:[–—~-]\s*`?\[\d{1,2}:\d{2}(?::\d{2})?\]`?\s*)?"
    r"[：:]"
)

#: 未知的中文块标记：`[推导] …`。只认中文标签 —— 行首的 `[1]` 引用、公式里
#: 的 `[S]` 都不是标记。跨段收集在这里收尾，渲染时按加粗小标题排，
#: 不再把方括号原样印进 PDF。
_UNKNOWN_MARKER_RE = re.compile(r"^\[([\u4e00-\u9fff][^\]\n]{0,7})\]\s*(.*)$")

#: 斜杠分式：`\partial D/\partial t`、`\mathrm{d}i/\mathrm{d}t`、
#: `\sqrt{\mu_0/\varepsilon_0}`。这些写法在行内会与上下标挤在一起，
#: 渲染层统一改成 `\frac{…}{…}`；只处理**明确的微分/根式**，不碰一般 `a/b`。
_DERIVATIVE_SLASH_RE = re.compile(
    r"\\partial\s+([A-Za-z](?:_\{?[A-Za-z0-9]+\}?)?)"
    r"\s*/\s*\\partial\s+([A-Za-z](?:_\{?[A-Za-z0-9]+\}?)?)"
)
_DIFFERENTIAL_SLASH_RE = re.compile(
    r"\\mathrm\{d\}\s*([A-Za-z])\s*/\s*\\mathrm\{d\}\s*([A-Za-z])"
)
_SQRT_SLASH_RE = re.compile(
    r"\\sqrt\{\s*([A-Za-z0-9_{}\\]+?)\s*/\s*([A-Za-z0-9_{}\\]+?)\s*\}"
)

#: Typst 注释 / 无意义空白
_BLANK_RE = re.compile(r"^\s*$")


# ------------------------------------------------------------------ LaTeX → Typst

#: LaTeX 符号 → Typst 符号（直接替换，不带参数）。
_LATEX_SYMBOLS: Dict[str, str] = {
    "cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓",
    "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥",
    "ne": "≠", "neq": "≠", "approx": "≈", "equiv": "≡", "sim": "∼",
    "propto": "∝", "in": "∈", "notin": "∉",
    "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇",
    "cup": "∪", "cap": "∩", "emptyset": "∅",
    "to": "→", "rightarrow": "→", "leftarrow": "←",
    "Rightarrow": "⇒", "Leftarrow": "⇐", "Leftrightarrow": "⇔",
    # 双向箭头 / 垂直 / 平行：实地会话（sub_id 1990907）里 `\perp` 与
    # `\leftrightarrow` 漏映射，PDF 直接 `unknown variable: leftrightarrow`，
    # 讲义只能「PDF 跳过」再由 Agent 手改公式。这里补齐常用关系符号。
    "leftrightarrow": "↔", "rightleftarrows": "⇄", "leftrightarrows": "⇆",
    "rightleftharpoons": "⇌", "updownarrow": "↕", "Updownarrow": "⇕",
    "hookrightarrow": "↪", "hookleftarrow": "↩",
    "longleftrightarrow": "⟷", "Longleftrightarrow": "⟺",
    "nearrow": "↗", "searrow": "↘", "nwarrow": "↖", "swarrow": "↙",
    "uparrow": "↑", "downarrow": "↓",
    "perp": "⊥", "parallel": "∥", "nparallel": "∦",
    "doteq": "≐", "asymp": "≍", "bowtie": "⋈",
    "models": "⊨", "vdash": "⊢", "dashv": "⊣", "top": "⊤", "bot": "⊥",
    "mapsto": "↦", "infty": "∞", "partial": "∂", "nabla": "∇",
    "sum": "sum", "prod": "product", "int": "integral",
    "iint": "∬", "iiint": "∭", "oint": "∮", "coprod": "product",
    "forall": "∀", "exists": "∃", "neg": "¬", "land": "∧", "lor": "∨",
    "dots": "dots", "cdots": "dots", "ldots": "dots",
    # 空白命令不能映射成空格：Typst 的数学模式会把连续空格折叠成一个普通
    # 词间距（约等于「没有」），于是 `a \qquad b` 排成 `ab`，四条麦克斯韦方程
    # 挤成 `0∇×H` 这种看起来像乘法的东西。Typst 侧本来就有 `quad`（1em）与
    # `wide`（2em），直接映射，语义与排版都对。
    "quad": "quad", "qquad": "wide",
    ",": "thin", ";": "med", ":": "med", "!": "",
    "alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta",
    "epsilon": "epsilon", "varepsilon": "epsilon", "zeta": "zeta",
    "eta": "eta", "theta": "theta", "vartheta": "theta", "iota": "iota",
    "kappa": "kappa", "lambda": "lambda", "mu": "mu", "nu": "nu",
    "xi": "xi", "pi": "pi", "rho": "rho", "sigma": "sigma",
    "tau": "tau", "upsilon": "upsilon", "phi": "phi", "varphi": "phi",
    "chi": "chi", "psi": "psi", "omega": "omega",
    "Gamma": "Gamma", "Delta": "Delta", "Theta": "Theta", "Lambda": "Lambda",
    "Xi": "Xi", "Pi": "Pi", "Sigma": "Sigma", "Upsilon": "Upsilon",
    "Phi": "Phi", "Psi": "Psi", "Omega": "Omega",
    "sin": "sin", "cos": "cos", "tan": "tan", "cot": "cot",
    "log": "log", "ln": "ln", "exp": "exp", "lim": "lim",
    "det": '"det"', "dim": '"dim"', "ker": '"ker"', "deg": '"deg"',
    "gcd": '"gcd"', "arg": '"arg"', "max": '"max"', "min": '"min"',
    "sup": '"sup"', "inf": '"inf"', "Pr": '"Pr"',
    # 省略号 / 竖排省略号（Typst 的符号名与 LaTeX 不同，这里直接给字符）
    "cdots": "dots", "vdots": "⋮", "ddots": "⋱",
    # 绝对值 / 范数 / 集合分隔。amsmath 的 `\lVert` / `\rVert` 与 `\|` 是范数
    # 竖线，早先漏映射：`\lVert x \rVert` 直接印成 `lVert x rVert`，
    # `\left\lVert … \right\rVert` 更惨，被 `\left` 分支整段吞掉（竖线消失）。
    "lvert": "|", "rvert": "|", "vert": "|", "mid": "|", "Vert": "‖",
    "lVert": "‖", "rVert": "‖", "|": "‖",
    # 花括号本身在 Typst 数学里就是字面量，直接放行
    "{": "{", "}": "}",
    # 定界符尺寸命令只是排版开关，后面的括号由正常流程输出；
    # 不映射的话 `\big(` 会印出单词 `big`。
    "big": "", "Big": "", "bigg": "", "Bigg": "",
    "bigl": "", "bigr": "", "Bigl": "", "Bigr": "",
    "biggl": "", "biggr": "", "Biggl": "", "Biggr": "",
    "middle": "",
    # 百分号：Typst 数学里 `%` 是合法符号，映射一下免得 note_lint 误报「未映射」
    "%": "%",
    # 反斜杠 + 空格：LaTeX 的显式空格（`0,\ 1,\ 2`）
    " ": " ",
    # 长箭头
    "Longrightarrow": "⟹", "Longleftarrow": "⟸", "Longleftrightarrow": "⟺",
    "implies": "⟹", "impliedby": "⟸", "iff": "⟺",
    # 复合
    "circ": "compose",
    # 定义号：Typst **没有** `triangleq` 这个符号（会报 unknown variable），
    # 只能退到 Unicode。讲义里「记作」「定义作」常用它，漏掉就整份 PDF 挂。
    "triangleq": "≙",
    # `\not` 单独走一条分支（见 latex_to_typst），这里只收它拆不动的近亲。
    "nrightarrow": "↛", "nleftarrow": "↚",
    "nRightarrow": "⇏", "nLeftarrow": "⇍", "nleftrightarrow": "↮",
    # 双曲函数
    "sinh": "sinh", "cosh": "cosh", "tanh": "tanh", "coth": "coth",
    "arcsin": "arcsin", "arccos": "arccos", "arctan": "arctan",
    # 几何 / 逻辑 / 集合杂项（用 Unicode 字符，避免依赖 Typst 的符号名）
    "square": "□", "blacksquare": "■", "checkmark": "✓", "triangle": "△",
    "ast": "∗", "star": "⋆", "bullet": "•",
    "oplus": "⊕", "otimes": "⊗", "odot": "⊙",
    "ll": "≪", "gg": "≫", "cong": "≅", "simeq": "≃",
    "preceq": "⪯", "succeq": "⪰", "leqslant": "⩽", "geqslant": "⩾",
    "setminus": "∖", "varnothing": "∅", "bigcup": "⋃", "bigcap": "⋂",
    "langle": "⟨", "rangle": "⟩",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
    "prime": "′", "ell": "ℓ", "hbar": "ℏ", "Re": "ℜ", "Im": "ℑ",
    "angle": "∠", "degree": "°", "therefore": "∴", "because": "∵",
    # 排版开关：Typst 里没有对应物，静默去掉
    "displaystyle": "", "textstyle": "", "scriptstyle": "",
    "limits": "", "nolimits": "",
}

#: 需要一个花括号参数、且 Typst 侧同名函数的 LaTeX 命令。
_LATEX_FUNCTIONS: Dict[str, str] = {
    "overline": "overline", "underline": "underline", "hat": "hat",
    # Typst 0.15 的 `bar` 不是上划线（会排成 |u|），`\bar` 走 overline。
    "tilde": "tilde", "bar": "overline", "vec": "vec", "dot": "dot",
    "ddot": "ddot", "widehat": "hat", "widetilde": "tilde",
}

#: 双参数函数（第一个参数是可选的根指数）。
_LATEX_FRACTIONS = ("frac", "dfrac", "tfrac", "cfrac")

#: 需要引号的多字母算子。
_LATEX_OPERATORNAME = ("operatorname", "operatorname*")

_LATEX_COMMAND_RE = re.compile(r"\\([A-Za-z]+|.)")

#: Typst 数学里已经存在的函数名：裸词直接放行，不会报 ``unknown variable``。
_TYPST_MATH_FUNCTIONS = frozenset({
    "sin", "cos", "tan", "cot", "sec", "csc",
    "sinh", "cosh", "tanh", "coth",
    "arcsin", "arccos", "arctan",
    "log", "ln", "exp", "lim", "det", "dim", "ker",
    "deg", "gcd", "arg", "max", "min", "sup", "inf", "mod", "lcm", "sgn",
})

#: 讲义里常以裸词出现的算子/缩写：转成直立文本，而不是逐字母拆开。
_TYPST_UPRIGHT_WORDS = frozenset({
    "Res", "res", "rank", "Rank", "diag", "trace", "tr", "span",
    "BVP", "IVP", "PDE", "PDEs", "ODE", "ODEs",
    "SVD", "LU", "QR", "FFT", "LHS", "RHS",
})

#: 在 Typst 数学里**可以裸写**的名字（函数 / 符号）。
#:
#: 这张表存在的唯一理由是让 :func:`latex_to_typst` **幂等**：
#: 转换器自己会产出 ``frac(…)``、``cal(L)``、``sum_(…)``、``quad``、``"Res"``，
#: 如果第二次再跑转换，这些名字会被 :func:`_plain_word` 当成「多字母变量」
#: 逐字母拆成 ``f r a c`` / ``s u m`` —— 编译报 ``unknown variable``，
#: 而 Agent 只会看到一份「莫名其妙坏掉」的公式。实测（Typst 0.15.1）这些
#: 名字裸写都能编译；``triangleq`` 不能，所以它走 Unicode。
_TYPST_BARE_NAMES = (
    _TYPST_MATH_FUNCTIONS
    | frozenset(w for w in _LATEX_SYMBOLS.values() if re.fullmatch(r"[A-Za-z]+", w))
    | frozenset({
        "frac", "sqrt", "root", "cal", "frak", "bold", "upright", "op",
        "bb", "RR", "NN", "ZZ", "CC", "QQ",
        "mat", "cases", "quad", "wide", "thin", "med", "slash", "comma",
        "product", "integral", "sum", "dots",
        "overbrace", "underbrace", "overline", "underline",
        "hat", "tilde", "bar", "vec", "dot", "ddot", "compose", "degree",
        "attach", "stretch",
    })
)

#: 矩阵类环境 → Typst ``mat`` 的分隔符（``None`` 表示不画括号）。
_MATRIX_DELIMS: Dict[str, Optional[str]] = {
    "pmatrix": "(",
    "bmatrix": "[",
    "Bmatrix": "{",
    "vmatrix": "|",
    "Vmatrix": "‖",
    "matrix": None,
    "smallmatrix": None,
    "array": None,
}

#: 对齐类环境：按行拆开后用 Typst 的 ``\`` 换行 + ``&`` 对齐。
_ALIGN_ENVS = frozenset({
    "aligned", "align", "align*", "alignedat", "alignedat*",
    "gathered", "split", "multline", "multline*", "eqnarray", "eqnarray*",
})



#: Typst 侧**有对应写法**的 LaTeX 命令。
#:
#: 给 :mod:`zju_lecture.note_lint` 用：讲义里出现这张表以外的命令，说明
#: 自动排版 PDF 时这一份会整份编译失败 —— 以前这种问题只在写完 PDF 才暴露，
#: 而 Markdown 规范检查还报「通过」，两句话互相打脸。
_SUPPORTED_LATEX_COMMANDS = frozenset(
    set(_LATEX_SYMBOLS)
    | set(_LATEX_FUNCTIONS)
    | set(_LATEX_FRACTIONS)
    | set(_LATEX_OPERATORNAME)
    | set(_MATRIX_DELIMS)
    | set(_ALIGN_ENVS)
    | {
        "left", "right", "begin", "end", "sqrt", "not",
        "mathrm", "mathit", "mathsf", "mathtt", "mathbb",
        "mathcal", "mathscr", "mathfrak", "mathbf", "boldsymbol",
        "overbrace", "underbrace", "hspace",
        "xrightarrow", "xleftarrow",
        "text", "textbf", "textit",
    }
)


def supported_latex_commands() -> "frozenset[str]":
    """返回 Typst 侧有对应写法的 LaTeX 命令集合（不含反斜杠）。"""
    return _SUPPORTED_LATEX_COMMANDS


def _read_group(text: str, index: int) -> Tuple[Optional[str], int]:
    """从 ``index`` 处读一个花括号组。

    返回 ``(内容, 结束后的下标)``；不是 ``{`` 开头时返回 ``(None, index)``。
    """
    if index >= len(text) or text[index] != "{":
        return None, index
    depth = 0
    for pos in range(index, len(text)):
        char = text[pos]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[index + 1:pos], pos + 1
    return None, index


def _read_bracket_group(text: str, index: int) -> Tuple[Optional[str], int]:
    """从 ``index`` 处读一个可嵌套花括号的方括号可选参数 ``[...]``。"""
    if index >= len(text) or text[index] != "[":
        return None, index
    bracket_depth = 0
    brace_depth = 0
    pos = index
    while pos < len(text):
        char = text[pos]
        if char == "\\":
            pos += 2
            continue
        if char == "{":
            brace_depth += 1
        elif char == "}" and brace_depth > 0:
            brace_depth -= 1
        elif char == "[" and brace_depth == 0:
            bracket_depth += 1
        elif char == "]" and brace_depth == 0:
            bracket_depth -= 1
            if bracket_depth == 0:
                return text[index + 1:pos], pos + 1
        pos += 1
    return None, index


def _typst_script(content: str) -> str:
    """把 ``{...}`` 里的下标/上标内容变成 Typst 的 ``(...)`` 形式。

    ``a_{ij}`` 在 Typst 里必须写成 ``a_(i j)``——``ij`` 会被当成一个标识符。

    内容先递归转换一遍：``a_{n=-\\infty}`` 里的 ``\\infty`` 不转换的话，
    到 Typst 那里就是一个不认识的变量名。

    **逐字母拆词只针对「还没转换过的裸字母串」。** 转换器自己会产出
    ``alpha`` / ``theta`` / ``compose`` 这类 Typst 名字，它们本身就是**一个**
    记号；早先不加区分地按 ``[A-Za-z]{2,}`` 拆，于是 ``29^{\\circ}`` 排成
    ``(c o m p o s e)``、``x^{\\alpha}`` 排成 ``(a l p h a)`` —— PDF 的右上角
    直接印出单词（实地会话 session-42baa52c 的 ``sin 29^{compose}``）。
    判据就是 :data:`_TYPST_BARE_NAMES`：能裸写的名字不拆，其余照旧拆。
    """
    text, _ = latex_to_typst(content)
    text = text.strip()
    if not text:
        return "()"
    if text == "compose":
        # LaTeX 把 ``29^{\\circ}`` 当角度写，``\\circ`` 在上下标里就是度数符号。
        # Typst 的 ``compose`` 是数学轴上的 ∘，``degree`` 才是 °。
        text = "degree"
    if re.fullmatch(r"[A-Za-z]{2,}", text) and text not in _TYPST_BARE_NAMES:
        return "(" + " ".join(text) + ")"
    # `=` 在上下标里补空格：Typst 对关系符号更宽容，但补上更稳。
    text = re.sub(r"\s*=\s*", " = ", text)
    return "(" + text + ")"


def _read_script_command(text: str, index: int) -> Tuple[Optional[str], int]:
    """从 ``index`` 处读一个**不带花括号**的上下标记号（只认反斜杠命令）。

    ``29^\\circ`` / ``\\sum_{n=1}^\\infty`` 里的记号没有花括号，Typst 侧要补一层
    ``(...)`` 才不会被后面紧跟的字母粘住。返回 ``(记号的原文, 结束后的下标)``。
    """
    match = _LATEX_COMMAND_RE.match(text, index)
    if not match:
        return None, index
    return text[index:match.end()], match.end()


def _read_environment(
    text: str, index: int, name: str
) -> Tuple[Optional[str], int]:
    """从 ``index`` 处读取 ``\\begin{name} … \\end{name}`` 的内部文本。

    返回 ``(内部文本, 结束后的下标)``；找不到配对的 ``\\end`` 时返回
    ``(None, len(text))``。同名环境可以嵌套，所以按出现次数配平。
    """
    open_tag = "\\begin{" + name + "}"
    close_tag = "\\end{" + name + "}"
    depth = 1
    start = index
    pos = index
    while pos < len(text):
        inner_open = text.find(open_tag, pos)
        inner_close = text.find(close_tag, pos)
        if inner_close == -1:
            return None, len(text)
        if inner_open != -1 and inner_open < inner_close:
            depth += 1
            pos = inner_open + len(open_tag)
            continue
        depth -= 1
        if depth == 0:
            return text[start:inner_close], inner_close + len(close_tag)
        pos = inner_close + len(close_tag)
    return None, len(text)


def _plain_word(word: str) -> str:
    """把数学里裸写的多字母词变成 Typst 认得的写法。

    Typst 的数学模式把 ``AC`` / ``st`` / ``BVP`` 当成**未知变量**（编译直接失败），
    LaTeX 却把 ``AC`` 排成 ``A C``。规则尽量贴近 LaTeX 的原语义：

    - Typst 里能裸写的函数/符号（``sin`` / ``lim`` / ``frac`` / ``sum`` / ``cal`` …）原样放行；
    - 常见算子/缩写（``Res`` / ``diag`` / ``BVP`` …）转成直立文本；
    - 两个大写字母（``4AC`` 里的 ``AC``）按乘积拆成 ``A C``；
    - 纯小写词（``e^{-st}`` 里的 ``st``）同样逐字母拆开；
    - 其余（三个以上大写、混合大小写）按缩写处理成直立文本。

    第一条规则是**幂等**的关键：``frac``/``sum``/``quad`` 这些名字是转换器
    自己吐出来的，第二次转换必须原样放行，否则公式会被拆成一地字母。
    """
    if len(word) == 1:
        return word
    if word in _TYPST_BARE_NAMES:
        return word
    if word in _TYPST_MATH_FUNCTIONS:
        return word
    if word in _TYPST_UPRIGHT_WORDS:
        return 'upright("' + word + '")'
    if len(word) == 2 and word.isupper():
        return word[0] + " " + word[1]
    if word.islower():
        return " ".join(word)
    return 'upright("' + word + '")'


def _escape_case_commas(converted: str) -> str:
    """把 ``cases`` 子项里**顶层**的标点逗号换成 ``comma`` 符号。

    Typst 的 ``cases(…)`` 用逗号分隔分支：LaTeX 里 ``expr, & cond`` 的收尾逗号、
    条件里的 ``x \\ge 0, t > 0`` 若原样留下，会被当成**换行**，条件就散成碎行、
    对齐全乱（实测截图）。函数调用 / 元组括号与引号里的逗号是参数或内容
    （``frac(a, b)``、``(x, t)``），保持原样；字面花括号里的逗号仍是标点。
    """
    out: List[str] = []
    depth = 0
    in_quote = False
    escaped = False
    for index, char in enumerate(converted):
        if escaped:
            out.append(char)
            escaped = False
            continue
        if char == "\\":
            # 保留反斜杠；下一个字符是转义目标（\{ / \} / 换行），不参与配平。
            out.append(char)
            escaped = True
            continue
        if char == '"':
            in_quote = not in_quote
        elif not in_quote:
            if char in "([{":
                depth += 1
            elif char in ")]}":
                depth = max(0, depth - 1)
            elif char == "," and depth == 0:
                # 前后各留一个空格，但不要和原文已有空白叠成两个。
                if out and not out[-1].isspace():
                    out.append(" ")
                out.append("comma")
                if index + 1 < len(converted) and not converted[index + 1].isspace():
                    out.append(" ")
                continue
        out.append(char)
    return "".join(out)


def _convert_environment(name: str, inner: str) -> Tuple[str, List[str]]:
    """把 LaTeX 环境改写成 Typst 数学。

    支持矩阵族（``pmatrix`` / ``bmatrix`` / ``Bmatrix`` / ``vmatrix`` /
    ``Vmatrix`` / ``matrix`` / ``smallmatrix`` / ``array``）、``cases``、
    对齐族（``aligned`` / ``align`` / ``gathered`` / ``split`` …）与 ``equation``。
    转不动的环境把内部内容按普通公式转换，并**点名**而不是静默丢掉。
    """
    warnings: List[str] = []
    body = re.sub(
        r"\\(?:hline|midrule|toprule|bottomrule)|\\cline\{[^}]*\}", " ", inner
    )
    body = re.sub(r"\\\\\s*\[[^\]]*\]", r"\\\\", body)  # 行距参数 `\\[2pt]`
    rows = [row.strip() for row in re.split(r"\\\\", body) if row.strip()]
    if not rows:
        return "", warnings

    def convert_cell(cell: str) -> str:
        converted, issues = latex_to_typst(cell.strip())
        warnings.extend(issues)
        return converted.strip()

    def matrix_columns() -> List[str]:
        return [", ".join(convert_cell(cell) for cell in row.split("&")) for row in rows]

    if name in _MATRIX_DELIMS:
        columns = matrix_columns()
        delimiter = _MATRIX_DELIMS[name]
        if delimiter is None:
            return "mat(delim: #none, " + "; ".join(columns) + ")", warnings
        if delimiter == "(":
            return "mat(" + "; ".join(columns) + ")", warnings
        return (
            'mat(delim: "' + delimiter + '", ' + "; ".join(columns) + ")"
        ), warnings

    if name == "cases":
        entries = []
        for row in rows:
            cells = [
                _escape_case_commas(convert_cell(cell)) for cell in row.split("&")
            ]
            # 条件列前补一 em：cases 的列距是固定值，不补的话最宽那一行的
            # 条件会贴到表达式的分式上。单列（无 &）不补。
            cells = [cells[0]] + ["quad " + cell for cell in cells[1:]]
            entries.append(" & ".join(cells))
        return "cases(" + ", ".join(entries) + ")", warnings

    if name in _ALIGN_ENVS:
        return (" \\ ").join(convert_cell(row) for row in rows), warnings

    if name in ("equation", "equation*", "math", "displaymath"):
        return convert_cell(body), warnings

    warnings.append(
        "\\begin{" + name + "}（环境未识别，内容按普通公式转换，建议手工检查）"
    )
    return convert_cell(body), warnings


def _normalize_slash_fractions(expression: str) -> str:
    r"""把明确的斜杠分式改写成 ``\frac{…}{…}``。

    实地会话里 ``\partial D/\partial t`` 被原样排成 ``∂D/∂t``，和上下标挤在
    一起像错位的堆叠分式；当时只能让 Agent 写脚本逐条替换。这里在渲染层做
    一次机械归一化，源 Markdown 保持原样（别的阅读器里斜杠也读得通）。

    只处理 ``\partial …/\partial …``、``\mathrm{d}…/\mathrm{d}…`` 与
    ``\sqrt{…/…}``；**不碰一般的 ``a/b``**（可能是单位 ``m/s`` 或普通除法）。
    """
    expression = _DERIVATIVE_SLASH_RE.sub(
        r"\\frac{\\partial \1}{\\partial \2}", expression
    )
    expression = _DIFFERENTIAL_SLASH_RE.sub(
        r"\\frac{\\mathrm{d}\1}{\\mathrm{d}\2}", expression
    )

    def _sqrt_fraction(match: "re.Match[str]") -> str:
        numerator, denominator = match.group(1).strip(), match.group(2).strip()
        # 只处理单层的 ``a/b``；``a/b/c`` 这种歧义写法留给人工判断。
        if "/" in numerator or "/" in denominator:
            return match.group(0)
        # 回调返回值按字面量使用，不像 re.sub 的替换串那样需要写双反斜杠。
        return r"\sqrt{\frac{" + numerator + r"}{" + denominator + r"}}"

    return _SQRT_SLASH_RE.sub(_sqrt_fraction, expression)


def _flatten_inline_slashes(converted: str) -> str:
    """把**行内**数学里的 ``/`` 换成平排的 ``slash``。

    Typst 数学里 ``a/b`` 默认就是上下分式：``$1/r$`` 会排成一道竖着的分数，
    把整行行距顶高（实地会话里 Agent 为此把十几处 ``1/r`` 手改成 ``r^{-1}``）。
    行内保留平排的斜杠才像正常句子，块级公式仍然要真分式，所以只有行内
    调用本函数。引号里的文本（``upright("m/s")``、``"W/m"``）原样保留。
    """
    out: List[str] = []
    in_quote = False
    for char in converted:
        if char == '"':
            in_quote = not in_quote
            out.append(char)
            continue
        if char == "/" and not in_quote:
            out.append(" slash ")
            continue
        out.append(char)
    return "".join(out)


def latex_to_typst(expression: str, inline: bool = False) -> Tuple[str, List[str]]:
    """把一段 LaTeX 数学改写成 Typst 数学。

    返回 ``(改写结果, 无法机械转换的片段列表)``。转换不了的**不静默丢弃**：
    它们会被列出来交给上层报告，因为「编译报错」比「悄悄改错公式」好发现得多。

    ``inline=True`` 表示这段数学会排在一句话中间：此时 ``a/b`` 保留平排的
    斜杠，不排成顶高行距的堆叠分式（块级公式仍走默认的真分式）。
    """
    expression = _normalize_slash_fractions(expression)
    warnings: List[str] = []
    out: List[str] = []
    index = 0
    length = len(expression)

    def _emit(word: str, next_index: int) -> None:
        r"""输出一个词形片段，并保证它不会和左右相邻的字母粘成一个标识符。

        Typst 把连续的字母当成一个变量（``ntheta`` / ``Abold`` 都会直接报
        unknown variable），而 LaTeX 里 ``n\theta``、``A\mathbf{x}`` 很常见。
        """
        if not word:
            return
        if out and out[-1] and out[-1][-1].isalnum():
            out.append(" ")
        out.append(word)
        if next_index < length and expression[next_index].isalnum():
            out.append(" ")

    while index < length:
        char = expression[index]

        # 引号串已经是 Typst 文本（`"Res"` / `"d"` / `upright("Re")`），原样搬运。
        # 不这么做的话，第二次转换会把 `"Res"` 里的字母再跑一遍 `_plain_word`，
        # 变成 `"upright("Res")"` —— 引号嵌套错位，编译直接挂。
        if char == '"':
            close_quote = expression.find('"', index + 1)
            if close_quote != -1:
                out.append(expression[index:close_quote + 1])
                index = close_quote + 1
                continue

        if char == "\\":
            match = _LATEX_COMMAND_RE.match(expression, index)
            if not match:
                out.append("\\")
                index += 1
                continue
            command = match.group(1)
            index = match.end()

            if command == "not":
                # `\not` 是个前缀：它否定的是**后面那个**符号。
                # 原来直接吐一个裸词 `not`，PDF 里就印成 "F(s) not → 0"，
                # 语义全反了。这里吃掉紧跟的符号换成否定的 Unicode 字符。
                negated = {
                    "=": "≠", "to": "↛", "rightarrow": "↛", "in": "∉",
                    "ni": "∌", "subset": "⊄", "supset": "⊅",
                    "equiv": "≢", "approx": "≉", "sim": "≁",
                    "le": "≰", "leq": "≰", "ge": "≱", "geq": "≱",
                    "lt": "≮", "gt": "≯", "exists": "∄",
                    "parallel": "∦",
                }
                following = _LATEX_COMMAND_RE.match(expression, index)
                if following and following.group(1) in negated:
                    _emit(negated[following.group(1)], following.end())
                    index = following.end()
                    continue
                if index < length and expression[index] in negated:
                    _emit(negated[expression[index]], index + 1)
                    index += 1
                    continue
                warnings.append("\\not")
                _emit("¬", index)
                continue

            if command in ("left", "right"):
                # `\left⟨分隔符⟩ … \right⟨分隔符⟩` 里**分隔符本身要留下来**。
                # 早先只认 `\{` / `\}`，其余分两种坏法：`\left\lvert`、
                # `\left\|`、`\left\lVert` 被整段吞掉（绝对值 / 范数竖线消失），
                # `\left.` 又把那个点的字面量印进 PDF。这里按符号表落字符，
                # `\left.` / `\right.` 是不可见分隔符，直接跳过。
                if index < length and expression[index] == "\\":
                    nxt = _LATEX_COMMAND_RE.match(expression, index)
                    if nxt:
                        name = nxt.group(1)
                        index = nxt.end()
                        if name == ".":
                            continue
                        if name in ("{", "}"):
                            out.append("\\" + name)
                            continue
                        _emit(_LATEX_SYMBOLS.get(name, name), index)
                        continue
                    index += 1
                    continue
                if index < length and expression[index] == ".":
                    index += 1
                    continue
                continue

            if command in _LATEX_FRACTIONS:
                numerator, next_index = _read_group(expression, index)
                if numerator is None:
                    warnings.append(f"\\{command}")
                    out.append(command)
                    continue
                denominator, next_index = _read_group(expression, next_index)
                if denominator is None:
                    warnings.append(f"\\{command}")
                    out.append(command)
                    index = next_index
                    continue
                _emit(f"frac({latex_to_typst(numerator)[0]}, {latex_to_typst(denominator)[0]})", next_index)
                index = next_index
                continue

            if command == "sqrt":
                root_index = index
                if root_index < length and expression[root_index] == "[":
                    close = expression.find("]", root_index)
                    if close == -1:
                        warnings.append("\\sqrt")
                        out.append("sqrt")
                        continue
                    degree = expression[root_index + 1:close]
                    radicand, next_index = _read_group(expression, close + 1)
                    if radicand is None:
                        warnings.append("\\sqrt")
                        out.append("sqrt")
                        index = next_index
                        continue
                    _emit(
                        f"root({latex_to_typst(degree)[0]}, {latex_to_typst(radicand)[0]})",
                        next_index,
                    )
                    index = next_index
                    continue
                radicand, next_index = _read_group(expression, index)
                if radicand is None:
                    warnings.append("\\sqrt")
                    out.append("sqrt")
                    continue
                _emit(f"sqrt({latex_to_typst(radicand)[0]})", next_index)
                index = next_index
                continue

            if command in _LATEX_FUNCTIONS:
                argument, next_index = _read_group(expression, index)
                if argument is None:
                    # LaTeX 允许省略花括号：`\bar z_0`、`\vec v`。
                    # 这里连它后面的上下标一起读进来，才是 `\bar{z_0}` 的语义。
                    if index < length:
                        # 先跳过空白：`\bar z_0` 的重音作用在 z 上，不是空格上。
                        start = index
                        while start < length and expression[start].isspace():
                            start += 1
                        nxt = _LATEX_COMMAND_RE.match(expression, start)
                        base_end = nxt.end() if nxt else start + 1
                        cursor = base_end
                        while cursor < length and expression[cursor] in "_^":
                            if cursor + 1 < length and expression[cursor + 1] == "{":
                                _, after = _read_group(expression, cursor + 1)
                                if after != cursor + 1:
                                    cursor = after
                                    continue
                            cursor += 2
                        atom = expression[start:cursor]
                        _emit(
                            f"{_LATEX_FUNCTIONS[command]}({latex_to_typst(atom)[0]})",
                            cursor,
                        )
                        index = cursor
                        continue
                    warnings.append(f"\\{command}")
                    _emit(_LATEX_FUNCTIONS[command], next_index)
                    index = next_index
                    continue
                _emit(f"{_LATEX_FUNCTIONS[command]}({latex_to_typst(argument)[0]})", next_index)
                index = next_index
                continue

            if command == "text" or command == "textbf" or command == "textit":
                argument, next_index = _read_group(expression, index)
                if argument is None:
                    warnings.append(f"\\{command}")
                    out.append("upright")
                    index = next_index
                    continue
                escaped = argument.replace('"', '\\"')
                _emit(f'upright("{escaped}")', next_index)
                index = next_index
                continue

            if command in ("mathrm", "mathit", "mathsf", "mathtt"):
                argument, next_index = _read_group(expression, index)
                if argument is None:
                    warnings.append(f"\\{command}")
                    index = next_index
                    continue
                # 单个字母（\mathrm{d} 里的 d）直接放行：它多半是微分符号，
                # 套上 upright() 之后就没法再跟后面的字母配对了。
                if len(argument.strip()) == 1 and argument.strip().isascii() and argument.strip().isalpha():
                    # 单字母（\mathrm{d} 里的 d）用直立文本包起来：既保留微分符号的
                    # 直立字形，又不会和后面的 x 粘成未知变量 `dx`。
                    _emit('"' + argument.strip() + '"', next_index)
                elif "\\" in argument:
                    # 参数里还有 LaTeX 命令（`\mathrm{\mu F}`、`\mathrm{\Omega}`）：
                    # 先递归转成 Typst 数学再交给 upright()。直接塞进字符串会把
                    # 反斜杠当字面量印出来（PDF 里就是 `\mu F`）。
                    converted, issues = latex_to_typst(argument)
                    warnings.extend(issues)
                    _emit("upright(" + converted + ")", next_index)
                else:
                    escaped = argument.replace('"', '\\"')
                    _emit(f'upright("{escaped}")', next_index)
                index = next_index
                continue

            if command == "mathbb":
                argument, next_index = _read_group(expression, index)
                if argument is None:
                    warnings.append("\\mathbb")
                    _emit("bb", next_index)
                    index = next_index
                    continue
                mapping = {"R": "RR", "N": "NN", "Z": "ZZ", "C": "CC", "Q": "QQ"}
                symbol = mapping.get(argument.strip())
                if symbol is None:
                    # E/P/H 等没有专用符号，保留原字母交给 bb()，不能一律回退成 RR。
                    converted, issues = latex_to_typst(argument)
                    warnings.extend(issues)
                    symbol = "bb(" + converted + ")"
                _emit(symbol, next_index)
                index = next_index
                continue

            if command in _LATEX_OPERATORNAME:
                argument, next_index = _read_group(expression, index)
                if argument is None:
                    warnings.append(f"\\{command}")
                    _emit('""', next_index)
                    index = next_index
                    continue
                name_text = argument.strip()
                if re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", name_text):
                    # 算子名是裸词（rank / Res / diag）：直接进引号，别让
                    # `_plain_word` 把它改成 upright(...)。
                    _emit('"' + name_text + '"', next_index)
                else:
                    _emit('"' + latex_to_typst(name_text)[0] + '"', next_index)
                index = next_index
                continue

            if command in ("mathcal", "mathscr"):
                argument, next_index = _read_group(expression, index)
                if argument is None:
                    warnings.append("\\" + command)
                    index = next_index
                    continue
                _emit("cal(" + latex_to_typst(argument)[0] + ")", next_index)
                index = next_index
                continue

            if command == "mathfrak":
                argument, next_index = _read_group(expression, index)
                if argument is None:
                    warnings.append("\\mathfrak")
                    index = next_index
                    continue
                _emit("frak(" + latex_to_typst(argument)[0] + ")", next_index)
                index = next_index
                continue

            if command in ("mathbf", "boldsymbol"):
                argument, next_index = _read_group(expression, index)
                if argument is None:
                    warnings.append("\\" + command)
                    index = next_index
                    continue
                _emit("bold(" + latex_to_typst(argument)[0] + ")", next_index)
                index = next_index
                continue

            if command in ("overbrace", "underbrace"):
                argument, next_index = _read_group(expression, index)
                if argument is None:
                    warnings.append("\\" + command)
                    index = next_index
                    continue
                _emit(command + "(" + latex_to_typst(argument)[0] + ")", next_index)
                index = next_index
                continue

            if command in ("xrightarrow", "xleftarrow"):
                arrow = "→" if command == "xrightarrow" else "←"
                below_raw, next_index = _read_bracket_group(expression, index)
                above_raw, next_index = _read_group(expression, next_index)
                if above_raw is None:
                    warnings.append(f"\\{command}")
                    _emit(arrow, next_index)
                    index = next_index
                    continue
                above_t, issues_a = latex_to_typst(above_raw)
                warnings.extend(issues_a)
                above_t = above_t.strip()
                below_t = ""
                if below_raw is not None:
                    below_raw_t, issues_b = latex_to_typst(below_raw)
                    warnings.extend(issues_b)
                    below_t = below_raw_t.strip()
                if above_t and below_t:
                    rendered = f"attach(stretch({arrow}), t: {above_t}, b: {below_t})"
                elif above_t:
                    rendered = f"attach(stretch({arrow}), t: {above_t})"
                elif below_t:
                    rendered = f"attach(stretch({arrow}), b: {below_t})"
                else:
                    rendered = arrow
                _emit(rendered, next_index)
                index = next_index
                continue

            if command == "hspace":
                argument, next_index = _read_group(expression, index)
                if argument is None:
                    warnings.append("\\hspace")
                out.append(" ")
                index = next_index
                continue

            if command in ("begin", "end"):
                argument, next_index = _read_group(expression, index)
                if argument is None:
                    warnings.append("\\" + command)
                    index = next_index
                    continue
                name = argument.strip()
                if command == "end":
                    warnings.append("\\end{" + name + "}（多余的结束标记）")
                    index = next_index
                    continue
                if name == "array" or name.startswith("alignedat"):
                    # 紧跟环境的列格式 / 对齐点个数（`{cc}`、`{2}`），转换时忽略。
                    _, after_spec = _read_group(expression, next_index)
                    if after_spec != next_index:
                        next_index = after_spec
                inner, after = _read_environment(expression, next_index, name)
                if inner is None:
                    warnings.append(
                        "\\begin{" + name + "}（找不到配对的 \\end，内容已跳过）"
                    )
                    index = after
                    continue
                converted, issues = _convert_environment(name, inner)
                warnings.extend(issues)
                _emit(converted, after)
                index = after
                continue

            if command in _LATEX_SYMBOLS:
                symbol = _LATEX_SYMBOLS[command]
                if symbol in ("{", "}"):
                    # 花括号是字面量；保留反斜杠才能让 f(f(x)) == f(x)
                    # （早先输出裸 `{`，二次转换会丢掉反斜杠）。
                    out.append("\\" + symbol)
                else:
                    _emit(symbol, index)
                continue

            warnings.append(f"\\{command}")
            _emit(command, index)
            continue

        if char.isascii() and char.isalpha():
            match = re.match(r"[A-Za-z]+", expression[index:])
            word = match.group(0) if match else char
            if len(word) == 2 and word[0] == "d":
                # 微分约定：`dz` / `dx` 在 Typst 里是未知变量，要拆成 `d z`。
                out.append("d " + word[1])
                index += 2
                continue
            out.append(_plain_word(word))
            index += len(word)
            continue

        if char == "_" or char == "^":
            if index + 1 < length and expression[index + 1] == "{":
                content, next_index = _read_group(expression, index + 1)
                if content is not None:
                    out.append(char + _typst_script(content))
                    index = next_index
                    continue
            # 不带花括号的命令：`29^\circ`、`x^\alpha`、`\sum_{n=1}^\infty`。
            # 只有反斜杠命令需要补括号；裸字母/数字（`x_1`、`a_n`）在 Typst 里
            # 本来就是一个记号，动了反而破坏既有输出、也会破坏幂等。
            if index + 1 < length and expression[index + 1] == "\\":
                token, after = _read_script_command(expression, index + 1)
                if token is not None:
                    converted = latex_to_typst(token)[0].strip()
                    if converted:
                        if converted == "compose":
                            converted = "degree"
                        out.append(char + "(" + converted + ")")
                        index = after
                        continue
            out.append(char)
            index += 1
            continue

        out.append(char)
        index += 1

    converted = "".join(out)
    if inline:
        converted = _flatten_inline_slashes(converted)
    return converted, warnings


# ------------------------------------------------------------- Typst 行内转义

_PLACEHOLDER_RE = re.compile("\x00(\\d+)\x00")
_COUNTER = count()


def _protect(text: str, pattern: re.Pattern, builder) -> Tuple[str, List[Tuple[str, str]]]:
    """把 ``pattern`` 命中的片段替换成唯一占位符。

    返回 ``(替换后的文本, [(占位符, 原文)])``。占位符必须**全局唯一**：
    早先用「每轮从 0 开始编号」，结果后一轮的第一个占位符和前一轮的第一个
    撞号，恢复时会把两段内容互相顶掉。
    """
    kept: List[Tuple[str, str]] = []

    def _replace(match):
        token = "\x00{}\x00".format(next(_COUNTER))
        kept.append((token, builder(match)))
        return token

    return pattern.sub(_replace, text), kept


def _protect_helpers(text: str) -> Tuple[str, List[Tuple[str, str]]]:
    """保护 ``#mark-key[…]`` 这类助手调用（含配平的右括号）。

    只保护开括号是不够的：内容里的 ``]`` 会被后面的转义规则打散，
    助手调用就废了。
    """
    kept: List[Tuple[str, str]] = []
    out: List[str] = []
    index = 0
    length = len(text)
    while index < length:
        match = _HELPER_RE.match(text, index)
        if not match:
            out.append(text[index])
            index += 1
            continue
        cursor = match.end()
        depth = 1
        while cursor < length and depth:
            if text[cursor] == "[":
                depth += 1
            elif text[cursor] == "]":
                depth -= 1
            cursor += 1
        if depth:
            # 括号不配平：当普通文本处理，别把后面全吞掉。
            out.append(text[index])
            index += 1
            continue
        token = "\x00{}\x00".format(next(_COUNTER))
        kept.append((token, text[index:cursor]))
        out.append(token)
        index = cursor
    return "".join(out), kept


def _math_pattern() -> re.Pattern:
    return re.compile(r"\$[^$]*\$")


def _restore(text: str, kept: Sequence[Tuple[str, str]]) -> str:
    for token, value in kept:
        text = text.replace(token, value)
    return text


def typst_string(value: str) -> str:
    """Typst 的字符串字面量（与 handout 的 ``_json_string`` 同义）。"""
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def escape_typst_text(text: str, known_labels: Optional[Sequence[str]] = None) -> str:
    """把一段 Markdown 文本转成可以直接放进 Typst markup 的形式。

    Typst 的 markup 有几个会咬人的地方，这里逐个处理：

    * ``_`` 是强调符号 → ``a_1`` 会被渲染成斜体，必须写成 ``a\\_1``；
    * ``\\`` 是转义符 → 必须双写；
    * ``[`` 会开内容块 → 底稿里的 ``[1]``（引用标记）必须写成 ``\\[1]``；
    * ``#`` 在词首会开代码模式 → 正文里的 ``C#`` 必须写成 ``C\\#``。

    已知助手的调用（``#mark-key[…]``）、数学（``$…$``）、填空线（``____``）
    与指向已知 label 的回指，先摘出来保护，免得被转义规则打散。
    """
    if not text:
        return ""

    # 行内代码优先保护：反引号里在 Typst 是 raw，**不转义才对**。
    # 此前把 `` `[00:20]` `` 转成 `` `\\[00:20\\]` ``，PDF 里就带着反斜杠念出来。
    protected, kept_code = _protect(text, _INLINE_CODE_RE, lambda m: m.group(0))
    protected, kept_math = _protect(protected, _math_pattern(), lambda m: pad_inline_math(m.group(0)))
    protected, kept_helper = _protect_helpers(protected)
    protected, kept_fill = _protect(
        protected, _FILLIN_RE, lambda m: "#fillin(width: 2.2cm)"
    )

    # Markdown 的 `**粗体**` 在 Typst 里是 `*粗体*`：两边的星号直接投过去
    # 会触发 `warning: no text within stars`，加粗失效、还多一行告警。
    # 只认成对的 `**`，单个 `*` 不动（它可能是正文里的乘号或脚注）。
    protected = re.sub(r"\*\*(?!\s)([^*\n]+?)(?<!\s)\*\*", r"*\1*", protected)

    if known_labels is None:
        protected, kept_ref = _protect(protected, _REF_RE, lambda m: m.group(0))
    else:
        allowed = set(known_labels)

        def _ref_builder(match):
            name = match.group(0)[1:]
            # 指向未知 label 的回指按字面量处理：正文里的邮箱
            # （foo@example.com）不该被 Typst 当成引用而报错。
            # 保留完整原文（含名字与下划线），只转义 @ 和 _，不能把名字删掉。
            return (match.group(0) if name in allowed
                    else "\\" + match.group(0).replace("_", "\\_"))

        protected, kept_ref = _protect(protected, _REF_RE, _ref_builder)

    # 顺序要紧：先转义反斜杠本身，再转义 `_` 等字符 ——
    # 反过来会把 `_` 刚加上的那个反斜杠再转义一次，变成 `\\_`。
    protected = protected.replace("\\", "\\\\")
    protected = protected.replace("_", "\\_")
    protected = protected.replace("#", "\\#")
    protected = protected.replace("[", "\\[")
    protected = protected.replace("]", "\\]")
    protected = protected.replace("<", "\\<")
    protected = protected.replace(">", "\\>")
    protected = protected.replace("@", "\\@")

    restored = _restore(protected, kept_code)
    restored = _restore(restored, kept_math)
    restored = _restore(restored, kept_helper)
    restored = _restore(restored, kept_fill)
    restored = _restore(restored, kept_ref)
    return restored


#: 正文转义的旧名字；保留给调用方与既有测试。
escape_typst = escape_typst_text


def escape_typst_string(value: str) -> str:
    """Typst 字符串字面量内部转义（不含外层引号）。

    ``escape_typst_text`` 是给 markup 用的，不转义双引号——把它塞进
    ``"…"`` 里，一个 ``"`` 就能闭合字符串并注入 ``#read(...)``。
    这里按 Typst 的字符串语法转义 ``\\``、``"``、换行与制表符，并剥掉
    裸 ``\\r``（Typst 只认 ``\\n``）。
    """
    text = str(value if value is not None else "").replace("\r\n", "\n")
    text = text.replace("\r", "")
    out: List[str] = []
    for char in text:
        if char == "\\":
            out.append("\\\\")
        elif char == '"':
            out.append('\\"')
        elif char == "\n":
            out.append("\\n")
        elif char == "\t":
            out.append("\\t")
        else:
            out.append(char)
    return "".join(out)


# --------------------------------------------------------------------- 结果类型


@dataclass
class DraftResult:
    """讲义 → 填空底稿 的结果。"""

    text: str
    warnings: List[str] = field(default_factory=list)
    title: str = ""
    sections: int = 0


@dataclass
class RenderResult:
    """底稿 → Typst 的结果。

    ``paragraphs`` 与 ``devices`` 是给「格式规范检查」用的：
    正文段落数与各装置的使用次数。框（knot）多而正文少，就是「滥用框框」。
    """

    typst: str
    knots: List[Dict[str, object]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    labels: List[str] = field(default_factory=list)
    references: List[str] = field(default_factory=list)
    paragraphs: int = 0
    devices: Dict[str, int] = field(default_factory=dict)

    @property
    def knot_count(self) -> int:
        return len(self.knots)

    def ratio_text(self) -> str:
        """方框 : 正文段落 的比值文本。"""
        if self.paragraphs <= 0:
            return "无正文段落"
        return f"{self.knot_count} : {self.paragraphs}"

    def ratio_is_too_many(self) -> bool:
        """比值是否超过「框框滥用」的阈值（1:4）。"""
        if self.paragraphs <= 0:
            return self.knot_count > 0
        return self.knot_count * KNOT_RATIO_TOO_MANY > self.paragraphs


@dataclass
class CompileResult:
    """Typst → PDF 的结果。"""

    ok: bool
    pdf_path: str = ""
    png_paths: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    output: str = ""


# ----------------------------------------------------------------- 底稿 → Typst


def _split_knot_parts(text: str) -> List[str]:
    """拆出标题 / 来源标签 / 正文。

    支持两种写法：

    * ``标题 | 来源标签 | 正文``（三段，竖线分隔）
    * ``标题 —— 正文``（两段，破折号分隔）

    都匹配不到时，整段当正文（此时只渲染一个内容块，等价于「没有标题」）。
    """
    if "|" in text:
        parts = [part.strip() for part in text.split("|")]
        if len(parts) == 3:
            return parts
        if len(parts) == 2:
            return [parts[0], "", parts[1]]
    for separator in _KNOT_SEPARATORS:
        if separator in text:
            head, _, tail = text.partition(separator)
            return [head.strip(), "", tail.strip()]
    return ["", "", text.strip()]


def _render_gaps(body: str, known_labels: Sequence[str]) -> str:
    """把正文里的 ``[缺口: …]`` 转成 Typst 的 ``#TODO[…]``。

    底稿里证明骨架写成 ``(i) … (ii) … [缺口: 关键那一步]``，
    排版后这一段要变成一个醒目的待填空位，而不是普通文字。
    """
    if "[缺口" not in body:
        return escape_typst(body, known_labels)
    pieces: List[str] = []
    last = 0
    for match in _GAP_RE.finditer(body):
        pieces.append(escape_typst(body[last:match.start()], known_labels))
        pieces.append("#TODO[" + escape_typst(match.group(1).strip(), known_labels) + "]")
        last = match.end()
    pieces.append(escape_typst(body[last:], known_labels))
    return "".join(pieces)


def _render_knot(call: str, body: str, known_labels: Sequence[str]) -> Tuple[str, str]:
    """渲染一个 knot 调用。

    返回 ``(Typst 片段, 抽出的 label)``。

    位置参数的语义由 frame-it 决定：**最后一个块是正文，前面的是标题与标签**。
    写成 ``#knot[a][b][c]`` 而以为 a/b 是「标题/正文」，b 会被当成来源标签
    渲染成小字，而且**不会报错** —— 所以这里严格按 arity 生成。
    """
    label = ""
    match = _LABEL_RE.search(body)
    if match:
        label = match.group(1)
        body = body[: match.start()]

    title, tag, content = _split_knot_parts(body)
    title_typst = escape_typst(title, known_labels)
    tag_typst = escape_typst(tag, known_labels)
    content_typst = _render_gaps(content, known_labels)

    if tag:
        fragment = f"#{call}[{title_typst}][{tag_typst}][{content_typst}]"
    elif title:
        fragment = f"#{call}[{title_typst}][{content_typst}]"
    else:
        fragment = f"#{call}[{content_typst}]"

    if label:
        fragment += f" <{label}>"
    return fragment, label


def _render_marker(
    marker: str,
    body: str,
    known_labels: Sequence[str],
) -> Tuple[str, str]:
    """渲染一行底稿标记。返回 ``(Typst 片段, label)``。"""
    call, shape = MARKERS[marker]

    if shape == "none":
        return "#divider", ""
    if shape == "knot":
        assert call is not None
        return _render_knot(call, body, known_labels)
    assert call is not None

    label = ""
    match = _LABEL_RE.search(body)
    if match:
        label = match.group(1)
        body = body[: match.start()]

    if call == "yourturn":
        # 练习块里的短填空线**去掉**：块里已经有 `#workspace` 的书写横线，
        # 再来几条 2.2cm 的短下划线只会挤在题面里、还折行。正文里显式写的
        # 挖空（`____`）不受影响，仍然画成灰色填空线。
        # 必须在转义**之前**处理 —— 转义会把 `____` 变成 `#fillin(…)`，
        # 那时就已经找不到下划线了。
        body = _FILLIN_RE.sub(" ", body)

    content = _render_gaps(body, known_labels)
    if call == "sidenote":
        # `sidenote` 的 symbol 必须用圆括号，方括号写法直接报 unexpected argument。
        fragment = f"#sidenote([{content}], symbol: [!])"
    elif call == "yourturn":
        content = re.sub(r"^(\d+)\.(\s)", r"\1\\.\2", content)
        fragment = f"#yourturn[{content} #workspace(n: 3)]"
    else:
        fragment = f"#{call}[{content}]"
    if label:
        fragment += f" <{label}>"
    return fragment, label


def _marker_absorbs_blocks(name: str) -> bool:
    """框类装置与证明可以**跨段**：一直写到下一个标题或下一个标记。

    旧实现一次只读标记行那一行，紧跟着的块级公式与段落都会掉到装置外：
    定理框里的公式跑到框外，证明的 qed 方块停在第一段末尾，看起来像
    「证明到这就结束了」。讲义阅读版链路（``handout._absorbs_blocks``）
    用同一套规则，两条 PDF 的语义才一致。
    """
    call, shape = MARKERS[name]
    return call == "proof" or shape == "knot"


def _is_marker_line(text: str) -> bool:
    marker = _MARKER_RE.match(text)
    return bool(
        marker
        and (marker.group(1) in MARKERS or marker.group(1).startswith("缺口"))
    )


def block_boundary(
    text: str, proof: bool = False, after_marker: bool = False, example: bool = False
) -> bool:
    """跨段装置是否应该在这一行**收尾**（两条 PDF 链路共用）。

    框与证明本来就该跨段（v2.2.4：公式与段落不能掉出框外），但「跨段」不能
    等于「吞到下一个标题」：一份讲义里 `[定理]` 后面紧跟的普通段落往往是
    下一段讲解，`[定义]` 后面常跟着推导与结论。旧规则只认标题、已知标记与
    整行粗体，实地讲义里出现过一个定义框吞掉推导、提示块甚至列表的情况。

    这里补若干**结构性**边界，都是「作者显然在开一个新块」的信号：

    * 引用 / 提示块（``>``）—— 独立块，不属于上一个装置；
    * 以 ``⚠`` 开头的提醒段 —— 同样是独立提示，不应该被 qed 或方框包住；
    * 水平分隔线（``---`` / ``***`` / ``___``）与 ``<details>`` —— 独立结构，
      不能吞进框末（否则 ``---`` 会被 Typst 排成孤立破折号 ``—``）；
    * 独占一行的图片 —— 图片自带 figure 语义，不属于上一个装置；
      ``after_marker=True`` 时跳过：紧跟标记行的首图是题面截图，留在框内。
      ``proof=True`` 不豁免图片，否则 qed 会落到图后（见 TestQedGeometry）；
    * 粗体小标题 + 冒号（可带时间码）—— 例题四段式标签例外；
      ``example=True`` 或 ``proof=True`` 时，无时间码的自由粗体子标签（如 ``**思路分析**：``、
      ``**解法：**``、``**充分性**：``、``**第一步**：``）同样留在块内，仅带时间码的新话题抬头
      （``**历史意义** `[00:31]`：``）收尾；
    * 短引导词 + 时间码 + 冒号 —— 与上一条同义，只是没加粗；
      ``proof=True`` 时跳过，避免把证明从中间截断（qed 会停在半路）；
    * 未知的中文标记（``[推导]``）—— 作者想开新块，只是名字不在表里。

    普通段落、块级公式、列表、表格仍然留在装置里，证明与例题的多段正文不受影响。
    """
    stripped = text.strip()
    if not stripped:
        return False
    if re.match(r"^#{1,6}\s+", stripped):
        return True
    if _is_marker_line(stripped):
        return True
    if _PSEUDO_HEADING_RE.match(stripped):
        if not ((example or proof) and _BOLD_COLON_SOLO_RE.match(stripped)):
            return True
    if _HR_RE.match(stripped) or _DETAILS_START_RE.match(stripped):
        return True
    if stripped.startswith(">") or stripped.startswith("\u26a0"):
        return True
    if IMAGE_LINE_RE.match(stripped) and not after_marker:
        return True
    bold = _BOLD_LEAD_RE.match(stripped)
    if bold and bold.group(1).strip() not in _REVIEW_HEAD_LABELS:
        if not (example or proof) or bold.group(2).strip():
            return True
    if not proof:
        lead = _PLAIN_LEAD_RE.match(stripped)
        if lead and lead.group(1).strip() not in _REVIEW_HEAD_LABELS:
            return True
    unknown = _UNKNOWN_MARKER_RE.match(stripped)
    if unknown and unknown.group(1) not in MARKERS:
        return True
    return False


def _collect_block_lines(
    lines: Sequence[str],
    cursor: int,
    name: str = "",
) -> Tuple[List[str], int]:
    """收集标记行之后、到下一个标题/标记/新话题为止的底稿行（空行保留）。"""
    body: List[str] = []
    total = len(lines)
    proof = name == "证明"
    code_lines = list(fenced_line_flags(lines))
    seen_content = False
    # 题面截图例外只对 [例] 生效，理由同 handout._collect_marker_body。
    title_shot = name == "例"
    while cursor < total:
        raw = lines[cursor]
        stripped = raw.strip()
        if not code_lines[cursor] and stripped and block_boundary(
            stripped,
            proof=proof,
            after_marker=title_shot and not seen_content,
            example=title_shot,
        ):
            break
        if stripped:
            seen_content = True
        body.append(raw)
        cursor += 1
    while body and not body[0].strip():
        body.pop(0)
    while body and not body[-1].strip():
        body.pop()
    return body, cursor


def _lead_introduces_block(first: str) -> bool:
    """标记行首句是否以冒号收尾或为空（即明显在引出紧随的列表/公式）。"""
    text, _label = _split_trailing_label(first)
    text = text.strip()
    return not text or text.endswith(("：", ":"))


_LIST_ITEM_RE = re.compile(r"^(\s*)(?:([-*+])|(\d+)[.)])\s+(.*)$")


@dataclass
class ListItem:
    """解析后的单个 Markdown 列表项及其内嵌续接块（公式/代码/续段等）。"""

    level: int
    marker_indent: int
    ordered: bool
    number: Optional[int]
    head_lines: List[str]
    blocks: List[Tuple[str, List[str]]] = field(default_factory=list)


def _consume_fence_span(lines: Sequence[str], start: int) -> int:
    fence = opening_fence(lines[start].strip())
    if not fence:
        return start + 1
    marker, _info = fence
    idx = start + 1
    total = len(lines)
    while idx < total and not is_fence_close(lines[idx], marker):
        idx += 1
    return idx + 1 if idx < total else idx


def strip_fence_block(lines: Sequence[str]) -> Tuple[str, List[str]]:
    """剥去缩进围栏代码块的首尾围栏与共同缩进，返回 ``(info, body_lines)``。"""
    first = lines[0]
    lead_len = len(first) - len(first.lstrip(" \t"))
    fence = opening_fence(first.strip())
    info = fence[1] if fence else ""
    body_raw = list(lines[1:])
    if body_raw and fence and is_fence_close(body_raw[-1], fence[0]):
        body_raw = body_raw[:-1]
    body: List[str] = []
    for raw in body_raw:
        if lead_len and raw[:lead_len].strip() == "":
            body.append(raw[lead_len:])
        else:
            body.append(raw)
    return info, body


def parse_list_span(
    lines: Sequence[str],
    index: int,
    single_dollar_math: bool = False,
) -> Tuple[List[ListItem], int]:
    """收集从 ``index`` 开始的完整 Markdown 列表（含公式、代码与缩进续段）。

    遇到下列情况仍视为当前列表的延续，避免 Typst 因中间插入块级公式或空行而把
    有序列表截断并重置回 ``1.``：

    * 空行后紧接同类型或更深层级的列表项；
    * 空行后紧接缩进的块级公式 / 代码块 / 续写段落 / 引用 / 图片；
    * 列表项之间穿插的未缩进块级公式（只要公式后紧跟同类型或更深层级的列表项）。
    """
    root_match = _LIST_ITEM_RE.match(lines[index])
    assert root_match is not None
    root_indent = len(root_match.group(1).expandtabs(4))
    root_ordered = root_match.group(3) is not None

    items: List[ListItem] = []
    total = len(lines)
    code_lines = list(fenced_line_flags(lines))

    def math_span_at(pos: int) -> Optional[int]:
        if pos >= total or code_lines[pos]:
            return None
        stripped = lines[pos].strip()
        if single_dollar_math and _DISPLAY_MATH_RE.match(stripped):
            return pos + 1
        if stripped.startswith("$$"):
            return _consume_display_math_span(lines, pos, code_lines)
        return None

    def is_hard_stop(stripped: str) -> bool:
        return bool(
            re.match(r"^#{1,6}\s+", stripped)
            or _HR_RE.match(stripped)
            or _is_marker_line(stripped)
            or _UNKNOWN_MARKER_RE.match(stripped)
            or _DETAILS_START_RE.match(stripped)
            or _DETAILS_END_RE.match(stripped)
        )

    def target_item_for(raw_indent: int) -> ListItem:
        for item in reversed(items):
            if item.marker_indent < raw_indent:
                return item
        return items[-1]

    def continues_list_after(pos: int) -> bool:
        scan = pos
        while scan < total and not lines[scan].strip():
            scan += 1
        if scan >= total or code_lines[scan]:
            return False
        nxt_match = _LIST_ITEM_RE.match(lines[scan])
        if not nxt_match:
            return False
        nxt_ind = len(nxt_match.group(1).expandtabs(4))
        nxt_ord = nxt_match.group(3) is not None
        return nxt_ind > root_indent or nxt_ord == root_ordered

    while index < total:
        line = lines[index]
        stripped = line.strip()

        if not code_lines[index] and _LIST_ITEM_RE.match(line):
            match = _LIST_ITEM_RE.match(line)
            assert match is not None
            ind = len(match.group(1).expandtabs(4))
            is_ord = match.group(3) is not None
            num = int(match.group(3)) if is_ord else None
            items.append(
                ListItem(min(3, ind // 2), ind, is_ord, num, [match.group(4)], [])
            )
            index += 1
            continue

        if not stripped:
            probe = index
            while probe < total and not lines[probe].strip():
                probe += 1
            if probe >= total:
                break
            nxt = lines[probe]
            nxt_stripped = nxt.strip()
            if not code_lines[probe] and _LIST_ITEM_RE.match(nxt):
                match = _LIST_ITEM_RE.match(nxt)
                assert match is not None
                ind = len(match.group(1).expandtabs(4))
                is_ord = match.group(3) is not None
                if ind <= root_indent and is_ord != root_ordered:
                    break
                index = probe
                continue
            if nxt.startswith(("  ", "\t")) and not is_hard_stop(nxt_stripped):
                ind = len(nxt[: len(nxt) - len(nxt.lstrip(" \t"))].expandtabs(4))
                target = target_item_for(ind)
                math_end = math_span_at(probe)
                if math_end is not None:
                    target.blocks.append(("math", list(lines[probe:math_end])))
                    index = math_end
                    continue
                if opening_fence(nxt_stripped):
                    fence_end = _consume_fence_span(lines, probe)
                    target.blocks.append(("code", list(lines[probe:fence_end])))
                    index = fence_end
                    continue
                if nxt_stripped.startswith(">"):
                    q_end = probe
                    while q_end < total and lines[q_end].strip().startswith(">"):
                        if q_end > probe and is_quote_alert_line(lines[q_end]):
                            break
                        q_end += 1
                    target.blocks.append(("quote", list(lines[probe:q_end])))
                    index = q_end
                    continue
                if IMAGE_LINE_RE.match(nxt_stripped):
                    target.blocks.append(("image", [nxt_stripped]))
                    index = probe + 1
                    continue
                p_end = probe
                para_lines: List[str] = []
                while p_end < total:
                    pl = lines[p_end]
                    ps = pl.strip()
                    if (
                        not ps
                        or code_lines[p_end]
                        or _LIST_ITEM_RE.match(pl)
                        or math_span_at(p_end) is not None
                        or opening_fence(ps)
                        or is_hard_stop(ps)
                        or ps.startswith((">", "|"))
                        or IMAGE_LINE_RE.match(ps)
                    ):
                        break
                    para_lines.append(ps)
                    p_end += 1
                if para_lines:
                    target.blocks.append(("para", para_lines))
                    index = p_end
                    continue
                break
            math_end = math_span_at(probe)
            if math_end is not None and continues_list_after(math_end):
                items[-1].blocks.append(("math", list(lines[probe:math_end])))
                index = math_end
                continue
            break

        math_end = math_span_at(index)
        if math_end is not None:
            if line.startswith(("  ", "\t")):
                ind = len(line[: len(line) - len(line.lstrip(" \t"))].expandtabs(4))
                target_item_for(ind).blocks.append(("math", list(lines[index:math_end])))
                index = math_end
                continue
            if continues_list_after(math_end):
                items[-1].blocks.append(("math", list(lines[index:math_end])))
                index = math_end
                continue
            break

        if line.startswith(("  ", "\t")) and opening_fence(stripped):
            ind = len(line[: len(line) - len(line.lstrip(" \t"))].expandtabs(4))
            fence_end = _consume_fence_span(lines, index)
            target_item_for(ind).blocks.append(("code", list(lines[index:fence_end])))
            index = fence_end
            continue

        if (
            line.startswith(("  ", "\t"))
            and not is_hard_stop(stripped)
            and not stripped.startswith((">", "|"))
            and not IMAGE_LINE_RE.match(stripped)
        ):
            if items[-1].blocks:
                if items[-1].blocks[-1][0] == "para":
                    items[-1].blocks[-1][1].append(stripped)
                else:
                    items[-1].blocks.append(("para", [stripped]))
            else:
                items[-1].head_lines.append(stripped)
            index += 1
            continue

        if is_hard_stop(stripped) or _is_extra_nonprose_boundary(stripped) or stripped.startswith("|"):
            break
        if items[-1].blocks:
            break
        items[-1].head_lines.append(stripped)
        index += 1

    return items, index


def format_list_items_typst(
    items: Sequence[ListItem],
    render_head,
    render_block,
) -> str:
    """把解析好的列表项与内嵌块格式化为 Typst 列表（保留连续编号与非 1 起始编号）。"""
    out: List[str] = []
    ordered_started: Dict[int, bool] = {}
    has_blocks = any(item.blocks for item in items)

    for item in items:
        for deeper in [lv for lv in ordered_started if lv > item.level]:
            del ordered_started[deeper]

        head_typst = render_head(item)
        rendered_blocks = [
            render_block(btype, blines) for btype, blines in item.blocks
        ]
        rendered_blocks = [blk for blk in rendered_blocks if blk.strip()]
        pad = "  " * item.level
        inner_pad = "  " * (item.level + 1)
        indented_blocks = [
            "\n".join(inner_pad + ln if ln.strip() else "" for ln in blk.splitlines())
            for blk in rendered_blocks
        ]

        if not item.ordered:
            ordered_started.pop(item.level, None)
            entry = pad + "- " + head_typst
            if indented_blocks:
                entry += "\n\n" + "\n\n".join(indented_blocks)
        else:
            started = ordered_started.get(item.level, False)
            ordered_started[item.level] = True
            if not started and item.number is not None and item.number != 1:
                inner = head_typst
                if indented_blocks:
                    inner += "\n\n" + "\n\n".join(indented_blocks)
                entry = pad + f"#enum.item({item.number})[" + inner + "]"
            else:
                entry = pad + "+ " + head_typst
                if indented_blocks:
                    entry += "\n\n" + "\n\n".join(indented_blocks)
        out.append(entry)

    sep = "\n\n" if has_blocks else "\n"
    return sep.join(out)


def _is_list_line(line: str) -> bool:
    return bool(_BULLET_RE.match(line) or _OL_RE.match(line))


def _is_extra_nonprose_boundary(stripped: str) -> bool:
    """会打断列表懒续行或紧随贴靠块的 Markdown 结构开头。"""
    return bool(
        stripped.startswith("$$")
        or _TABLE_ROW_RE.match(stripped)
        or opening_fence(stripped)
        or stripped.startswith(">")
        or _HR_RE.match(stripped)
        or _DETAILS_START_RE.match(stripped)
        or _DETAILS_END_RE.match(stripped)
        or IMAGE_LINE_RE.match(stripped)
    )


def collect_note_extra(
    lines: Sequence[str],
    cursor: int,
    first: str,
) -> Tuple[List[str], int]:
    """为 ``[直觉]`` 收集紧随其后的列表（不吞入空行后的普通正文）。

    ``[直觉] 标题：\\n- 要点 1\\n- 要点 2`` 是常见写法；若不收编紧随列表，
    只有标题行进 ``#note``、下面列表全掉出框外。反过来，单句 ``[直觉] …\\n\\n普通正文``
    的下一段仍须保留为正文。
    """
    total = len(lines)
    code_lines = list(fenced_line_flags(lines))
    probe = cursor
    if _lead_introduces_block(first):
        while probe < total and not lines[probe].strip():
            probe += 1
    if probe >= total or code_lines[probe] or not _is_list_line(lines[probe]):
        return [], cursor

    extra: List[str] = []
    idx = probe
    while idx < total:
        raw = lines[idx]
        stripped = raw.strip()
        if not stripped:
            nxt = idx + 1
            while nxt < total and not lines[nxt].strip():
                nxt += 1
            if (
                nxt < total
                and not code_lines[nxt]
                and (
                    _is_list_line(lines[nxt])
                    or (
                        lines[nxt].startswith(("  ", "\t"))
                        and not block_boundary(lines[nxt].strip())
                    )
                )
            ):
                extra.append(raw)
                idx += 1
                continue
            break
        if code_lines[idx]:
            if raw.startswith(("  ", "\t")):
                extra.append(raw)
                idx += 1
                continue
            break
        if block_boundary(stripped):
            break
        if _is_list_line(raw) or raw.startswith(("  ", "\t")):
            extra.append(raw)
            idx += 1
            continue
        # 紧邻前一条列表项的非空懒续行（排除公式/表格/代码块等块级开头）
        if extra and extra[-1].strip() and not _is_extra_nonprose_boundary(stripped):
            extra.append(raw)
            idx += 1
            continue
        break

    while extra and not extra[-1].strip():
        extra.pop()
    return extra, (idx if extra else cursor)


def _consume_display_math_span(
    lines: Sequence[str],
    idx: int,
    code_lines: Sequence[bool],
) -> int:
    """若 ``lines[idx]`` 是块级公式 ``$$…$$`` 开头，返回其闭合后一行的下标。"""
    stripped = lines[idx].strip()
    if not stripped.startswith("$$"):
        return idx
    if stripped.count("$$") >= 2:
        return idx + 1
    idx += 1
    total = len(lines)
    while idx < total:
        if not code_lines[idx] and "$$" in lines[idx]:
            return idx + 1
        idx += 1
    return idx


def collect_practice_extra(
    lines: Sequence[str],
    cursor: int,
    first: str,
) -> Tuple[List[str], int]:
    """为 ``[练习]`` 收集题干里的紧随列表、块级公式与收尾提问（至 ``<details>`` 为止）。

    优先向前探测是否存在配套 ``<details>``：只跨过合法题干内容（列表、块级公式、
    冒号或块后收尾句），不跨过标题、标记、分隔线、``**1.**`` 独立题干或无关正文；
    找不到配套 ``<details>`` 时退回紧贴模式，只吸收紧随的列表或块级公式，绝不吞掉
    空行后的普通正文。
    """
    total = len(lines)
    code_lines = list(fenced_line_flags(lines))
    allows_blank_prose = _lead_introduces_block(first)

    # Pass 1: 沿连续题干结构向后探测配套的 <details>
    scan = cursor
    seen_attached = False
    while scan < total:
        raw = lines[scan]
        stripped = raw.strip()
        if not stripped:
            scan += 1
            continue
        if code_lines[scan]:
            break
        if _DETAILS_START_RE.match(stripped):
            extra = list(lines[cursor:scan])
            while extra and not extra[0].strip():
                extra.pop(0)
            while extra and not extra[-1].strip():
                extra.pop()
            if not extra:
                return [], cursor
            return extra, scan
        if block_boundary(stripped) or _QUESTION_NUMBER_RE.match(stripped):
            break
        if stripped.startswith("$$"):
            scan = _consume_display_math_span(lines, scan, code_lines)
            seen_attached = True
            continue
        if _DISPLAY_MATH_RE.match(stripped):
            scan += 1
            seen_attached = True
            continue
        if _is_list_line(raw):
            scan += 1
            seen_attached = True
            continue
        if raw.startswith(("  ", "\t")) and seen_attached:
            scan += 1
            continue
        if _is_extra_nonprose_boundary(stripped):
            break
        # 普通文本行：在冒号引导、已吸收公式/列表之后，或紧贴上一行（无空行）时可视为题干延续；
        # 允许作为收尾题干（其后应紧跟公式/列表或 <details>）。
        has_blank_before = scan > cursor and not lines[scan - 1].strip()
        if not has_blank_before or allows_blank_prose or seen_attached:
            scan += 1
            allows_blank_prose = False
            continue
        break

    # Pass 2: 无配套 <details>，只紧贴收集列表与块级公式
    probe = cursor
    if _lead_introduces_block(first):
        while probe < total and not lines[probe].strip():
            probe += 1
    if probe >= total or code_lines[probe]:
        return [], cursor

    extra = []
    idx = probe
    in_list = False
    while idx < total:
        raw = lines[idx]
        stripped = raw.strip()
        if not stripped:
            nxt = idx + 1
            while nxt < total and not lines[nxt].strip():
                nxt += 1
            if nxt < total and not code_lines[nxt] and (
                _is_list_line(lines[nxt])
                or lines[nxt].strip().startswith("$$")
                or _DISPLAY_MATH_RE.match(lines[nxt].strip())
                or (in_list and lines[nxt].startswith(("  ", "\t")) and not block_boundary(lines[nxt].strip()))
            ):
                extra.append(raw)
                idx += 1
                continue
            break
        if code_lines[idx] or block_boundary(stripped):
            break
        if stripped.startswith("$$"):
            end_idx = _consume_display_math_span(lines, idx, code_lines)
            extra.extend(lines[idx:end_idx])
            idx = end_idx
            in_list = False
            continue
        if _DISPLAY_MATH_RE.match(stripped):
            extra.append(raw)
            idx += 1
            in_list = False
            continue
        if _is_list_line(raw) or (in_list and raw.startswith(("  ", "\t"))):
            extra.append(raw)
            idx += 1
            in_list = True
            continue
        if in_list and not _is_extra_nonprose_boundary(stripped):
            extra.append(raw)
            idx += 1
            continue
        break

    while extra and not extra[0].strip():
        extra.pop(0)
    while extra and not extra[-1].strip():
        extra.pop()
    return extra, (idx if extra else cursor)


def _split_trailing_label(text: str) -> Tuple[str, str]:
    match = _LABEL_RE.search(text)
    if not match:
        return text.rstrip(), ""
    return text[: match.start()].rstrip(), match.group(1)


def _render_code_block(lines: Sequence[str], index: int) -> Tuple[str, int]:
    """消费从起始行 ``index`` 开始的围栏代码块，渲染成 ``#raw``，返回 (Typst, 下一行索引)。"""
    marker, info = opening_fence(lines[index])
    index += 1
    body: List[str] = []
    while index < len(lines) and not is_fence_close(lines[index], marker):
        body.append(lines[index])
        index += 1
    if index < len(lines):
        index += 1
    return code_block_typst(body, info), index


_STANDALONE_INLINE_CALLS = ("#accent[", "#warn[", "#aside[")


def _emit_study_fragment(out: List[str], fragment: str) -> None:
    """把渲染片段压入 ``out``；行内强调装置与相邻段落之间补空行免得粘连。"""
    if out and out[-1].strip() and (
        fragment.startswith(_STANDALONE_INLINE_CALLS)
        or out[-1].lstrip().startswith(_STANDALONE_INLINE_CALLS)
    ):
        out.append("")
    out.append(fragment)


def _render_quote_body_study(
    seg_lines: Sequence[str],
    known_labels: Sequence[str],
) -> str:
    items = split_quote_items(seg_lines)
    return " \\\n".join(
        escape_typst(join_cjk_lines(item), known_labels) for item in items
    )


def _render_quote_segment_study(
    kind: str,
    seg_lines: Sequence[str],
    known_labels: Sequence[str],
) -> Tuple[str, str]:
    """把引用块中的一段纯引用/alert 渲染成 ``#keypoint`` 或 ``#quoted``。"""
    body = _render_quote_body_study(seg_lines, known_labels)
    if kind == "IMPORTANT":
        return "#keypoint[*重点*　" + body + "]", "keypoint"
    if kind:
        label = {
            "WARNING": "注意", "CAUTION": "注意",
            "NOTE": "说明", "TIP": "提示",
        }.get(kind, "提示")
        return "#quoted[*" + label + "*　" + body + "]", "quote"
    return "#quoted[\n" + body + "\n]", "quote"


def _render_quote_block_study(
    quote_lines: Sequence[str],
    known_labels: Sequence[str],
    warnings: List[str],
) -> List[Tuple[str, str, str, int]]:
    """渲染 ``>`` 引用块，返回 ``[(Typst, label, 统计名, 段数), ...]``。

    普通 ``>`` 引用（非 ``[!IMPORTANT]`` 等 alert）若混入 ``[弱注]`` / ``[强调]`` /
    ``[易错]``，剥去方括号标签后仍留在 ``#quoted`` 的左竖线内；alert 块则拆成独立片段，
    避免把 ``[易错]`` / ``[弱注]`` 吞进 ``重点`` 蓝色段落。
    """
    kind, segments = split_quote_segments(quote_lines)
    if (
        not kind
        and segments
        and all(
            seg_type == "quote" or is_quote_inline_marker(seg_lines)
            for seg_type, seg_lines in segments
        )
    ):
        inner_parts: List[str] = []
        for seg_type, seg_lines in segments:
            if seg_type == "quote":
                inner_parts.append(_render_quote_body_study(seg_lines, known_labels))
            else:
                frag, _lb, _ck, _p = _render_marker_segment_study(
                    seg_lines, known_labels, warnings
                )
                inner_parts.append(frag)
        body = "\n\n".join(part for part in inner_parts if part.strip())
        return [("#quoted[\n" + body + "\n]", "", "quote", 0)]

    emitted: List[Tuple[str, str, str, int]] = []
    for seg_type, seg_lines in segments:
        if seg_type == "quote":
            frag, ck = _render_quote_segment_study(kind, seg_lines, known_labels)
            emitted.append((frag, "", ck, 0))
        else:
            emitted.append(_render_marker_segment_study(seg_lines, known_labels, warnings))
    return emitted


def _render_marker_segment_study(
    seg_lines: Sequence[str],
    known_labels: Sequence[str],
    warnings: List[str],
) -> Tuple[str, str, str, int]:
    """渲染引用块内拆出的标记段，返回 ``(Typst, label, 统计名, 段数)``。"""
    match = _MARKER_RE.match(seg_lines[0].strip())
    assert match is not None
    name = match.group(1)
    first = match.group(2)
    call, shape = MARKERS[name]
    if call is None:
        return "#divider", "", name, 0
    extra = list(seg_lines[1:])
    if call == "proof" or shape == "knot" or (name in ("直觉", "练习") and extra):
        fragment, label, body_paragraphs = _render_block_marker(
            name, first, extra, known_labels, warnings
        )
        return fragment, label, call or name, body_paragraphs
    joined = join_cjk_lines([first] + extra) if extra else first
    fragment, label = _render_marker(name, joined, known_labels)
    return fragment, label, call or name, 0


def _render_list_study(
    lines: Sequence[str],
    index: int,
    known_labels: Sequence[str],
    warnings: List[str],
) -> Tuple[str, int, int, int, int]:
    """用 ``parse_list_span`` 与 ``format_list_items_typst`` 渲染整段列表。

    返回 ``(Typst 片段, 下一行索引, 列表项数, 块级公式数, 代码块数)``。
    """
    items, next_index = parse_list_span(lines, index, single_dollar_math=True)
    eq_count = 0
    code_count = 0

    def render_head(item: ListItem) -> str:
        return escape_typst(join_cjk_lines(item.head_lines), known_labels)

    def render_block(btype: str, blines: Sequence[str]) -> str:
        nonlocal eq_count, code_count
        if btype == "math":
            eq_count += 1
            stripped = blines[0].strip()
            display = _DISPLAY_MATH_RE.match(stripped)
            if display:
                return "$ " + display.group(1) + " $"
            inner = " ".join(
                ln.strip() for ln in blines if ln.strip() and ln.strip() != "$$"
            )
            return "$ " + inner + " $"
        if btype == "code":
            code_count += 1
            info, body = strip_fence_block(blines)
            return code_block_typst(body, info)
        if btype == "quote":
            return "\n\n".join(
                frag
                for frag, _lb, _ck, _p in _render_quote_block_study(
                    blines, known_labels, warnings
                )
            )
        return escape_typst(join_cjk_lines(blines), known_labels)

    rendered = format_list_items_typst(items, render_head, render_block)
    return rendered, next_index, len(items), eq_count, code_count


def _collect_single_marker_body(
    lines: Sequence[str], cursor: int, body: str
) -> Tuple[str, int]:
    """当单段标记行自身为空（如 ``[弱注]\\n正文``）时，吸收紧随其后的连续文本行。"""
    if body.strip():
        return body, cursor
    collected: List[str] = []
    total = len(lines)
    while cursor < total:
        raw = lines[cursor]
        stripped = raw.strip()
        if (
            not stripped
            or block_boundary(stripped)
            or _is_extra_nonprose_boundary(stripped)
            or _DISPLAY_MATH_RE.match(stripped)
            or _is_list_line(raw)
        ):
            break
        collected.append(stripped)
        cursor += 1
    return (join_cjk_lines(collected) if collected else body), cursor


def _render_block_body(
    lines: Sequence[str],
    known_labels: Sequence[str],
    warnings: List[str],
) -> Tuple[str, int]:
    """把标记块内部的底稿行渲染成 Typst 内容（块内段落不缩进）。

    返回 ``(Typst 内容, 段落数)``：段落数要计入「方框 : 正文」的统计，
    否则内容一旦搬进装置，分母就凭空变小，批量误报「框框滥用」。
    """
    out: List[str] = []
    paragraphs = 0
    index = 0
    total = len(lines)
    while index < total:
        raw = lines[index]
        stripped = raw.strip()
        if opening_fence(raw):
            code, index = _render_code_block(lines, index)
            out.append(code)
            continue
        if not stripped:
            out.append("")
            index += 1
            continue
        if _HR_RE.match(stripped):
            out.append("#divider")
            index += 1
            continue
        marker = _MARKER_RE.match(stripped)
        if marker and marker.group(1) in MARKERS:
            name = marker.group(1)
            first = marker.group(2)
            call, shape = MARKERS[name]
            if call is None:
                out.append("#divider")
                index += 1
            elif call == "proof" or shape == "knot":
                extra, index = _collect_block_lines(lines, index + 1, name)
                fragment, _label, body_paragraphs = _render_block_marker(
                    name, first, extra, known_labels, warnings
                )
                _emit_study_fragment(out, fragment)
                paragraphs += body_paragraphs
            elif name == "直觉":
                extra, next_index = collect_note_extra(lines, index + 1, first)
                if extra:
                    fragment, _label, body_paragraphs = _render_block_marker(
                        name, first, extra, known_labels, warnings
                    )
                    _emit_study_fragment(out, fragment)
                    paragraphs += body_paragraphs
                    index = next_index
                else:
                    fragment, _label = _render_marker(name, first, known_labels)
                    _emit_study_fragment(out, fragment)
                    index += 1
            elif name == "练习":
                extra, next_index = collect_practice_extra(lines, index + 1, first)
                if extra:
                    fragment, _label, body_paragraphs = _render_block_marker(
                        name, first, extra, known_labels, warnings
                    )
                    _emit_study_fragment(out, fragment)
                    paragraphs += body_paragraphs
                    index = next_index
                else:
                    fragment, _label = _render_marker(name, first, known_labels)
                    _emit_study_fragment(out, fragment)
                    index += 1
            else:
                first, index = _collect_single_marker_body(lines, index + 1, first)
                fragment, _label = _render_marker(name, first, known_labels)
                _emit_study_fragment(out, fragment)
            continue
        if stripped.startswith(">"):
            quote_lines = [raw]
            index += 1
            while index < total and lines[index].strip().startswith(">"):
                if is_quote_alert_line(lines[index]):
                    break
                quote_lines.append(lines[index])
                index += 1
            for fragment, _label, _ck, body_paragraphs in _render_quote_block_study(
                quote_lines, known_labels, warnings
            ):
                _emit_study_fragment(out, fragment)
                paragraphs += body_paragraphs
            continue
        display = _DISPLAY_MATH_RE.match(stripped)
        if display:
            out.append("$ " + display.group(1) + " $")
            index += 1
            continue
        if _TABLE_ROW_RE.match(raw):
            rows: List[str] = []
            while index < total and _TABLE_ROW_RE.match(lines[index]):
                rows.append(lines[index])
                index += 1
            out.extend(_convert_table(rows, warnings))
            continue
        if _is_list_line(raw):
            rendered_list, index, _item_n, _eq_n, _code_n = _render_list_study(
                lines, index, known_labels, warnings
            )
            out.append(rendered_list)
            continue
        # 「题目 / 切入点 / 关键步骤 / 易错点」写在同一段里时，一条一行排开。
        for position, part in enumerate(split_review_labels(stripped)):
            if position:
                out.append("")
            out.append(_render_gaps(part, known_labels))
            paragraphs += 1
        index += 1
    while out and not out[0].strip():
        out.pop(0)
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out), paragraphs


def _render_label_paragraphs(text: str, known_labels: Sequence[str]) -> str:
    """把「题目：…。切入点：…」这类一行写全的正文按标签拆成多段。"""
    if not text.strip():
        return ""
    return "\n\n".join(
        _render_gaps(part, known_labels) for part in split_review_labels(text)
    )


def _render_block_marker(
    marker: str,
    first: str,
    extra: Sequence[str],
    known_labels: Sequence[str],
    warnings: List[str],
) -> Tuple[str, str, int]:
    """渲染一个跨段标记（标记行 + 后续正文行），返回 ``(Typst, label, 段落数)``。"""
    call, shape = MARKERS[marker]
    if call is None:
        return "#divider", "", 0

    first, label = _split_trailing_label(first)
    extra = list(extra)
    if not label:
        # 独占一行的 <label>（写在公式后面）也认。
        for position, raw_line in enumerate(extra):
            stripped_line = raw_line.strip()
            if not stripped_line:
                continue
            text, found = _split_trailing_label(stripped_line)
            if not found or text.strip():
                continue
            del extra[position]
            label = found
            break
    if not label:
        # <label> 写在最后一段末尾也很自然：两处都认，回指编号才不会悬空。
        for position in range(len(extra) - 1, -1, -1):
            if not extra[position].strip():
                continue
            text, found = _split_trailing_label(extra[position])
            if found:
                extra[position] = text
                if not text.strip():
                    del extra[position]
                label = found
            break

    if call == "yourturn":
        first = _FILLIN_RE.sub(" ", first)
        extra = [_FILLIN_RE.sub(" ", line) for line in extra]

    rest_typst, rest_paragraphs = _render_block_body(extra, known_labels, warnings)
    if shape == "knot":
        title, tag, content = _split_knot_parts(first)
        head = _render_label_paragraphs(content, known_labels)
        content_typst = "\n\n".join(part for part in (head, rest_typst) if part.strip())
        title_typst = escape_typst(title, known_labels)
        tag_typst = escape_typst(tag, known_labels)
        if tag:
            fragment = f"#{call}[{title_typst}][{tag_typst}][{content_typst}]"
        elif title:
            fragment = f"#{call}[{title_typst}][{content_typst}]"
        else:
            fragment = f"#{call}[{content_typst}]"
    else:
        head = _render_label_paragraphs(first, known_labels)
        content_typst = "\n\n".join(part for part in (head, rest_typst) if part.strip())
        if call == "sidenote":
            fragment = f"#sidenote([{content_typst}], symbol: [!])"
        elif call == "yourturn":
            head = re.sub(r"^(\d+)\.(\s)", r"\1\\.\2", head)
            content_typst = "\n\n".join(part for part in (head, rest_typst) if part.strip())
            if rest_typst.strip():
                fragment = f"#yourturn[{content_typst}\n\n#workspace(n: 3)]"
            else:
                fragment = f"#yourturn[{content_typst} #workspace(n: 3)]"
        elif call == "note":
            lead_typst = escape_typst(first.strip(), known_labels)
            if lead_typst and rest_typst.strip():
                fragment = f"#note(lead: [{lead_typst}])[{rest_typst}]"
            else:
                fragment = f"#note[{content_typst}]"
        else:
            fragment = f"#{call}[{content_typst}]"
    if label:
        fragment += f" <{label}>"
    return fragment, label, rest_paragraphs


def _collapse_display_math(text: str) -> str:
    """把跨行的 ``$$ … $$`` 块压成单行 ``$ … $``。

    行级解析器一次只看一行，跨行公式会被拆散；压成单行之后
    数学段能被完整地保护起来，不会被转义规则打散。
    """
    def _replace(match: "re.Match[str]") -> str:
        inner = match.group(1).strip()
        return "$" + " ".join(inner.split()) + "$"

    return re.sub(r"\$\$(.+?)\$\$", _replace, text, flags=re.DOTALL)


#: 已经出现在 Typst 数学里的词：二次转换时遇到它们要原样放行。
_TYPST_SAFE_WORDS = (
    frozenset(w for w in _LATEX_SYMBOLS.values() if re.fullmatch(r"[A-Za-z]+", w))
    | frozenset(_LATEX_FUNCTIONS.values())
    | frozenset({
        "frac", "sqrt", "root", "mat", "cases", "cal", "frak", "bold",
        "bb", "RR", "NN", "ZZ", "CC", "QQ",
        "upright", "op", "compose", "norm", "abs", "floor", "ceil", "round",
        "diag", "rank", "Res", "tr", "det", "lim", "max", "min", "sup", "inf",
        "wide", "thin", "med", "slash", "degree", "attach", "stretch",
    })
)


def _looks_like_typst_math(segment: str) -> bool:
    """判断一段 ``$…$`` 是不是**已经转好的** Typst 数学。

    ``build_draft`` 与 ``render_typst`` 都会调用转换器；如果第二次再把
    ``sum_(n = 1)`` 当成 LaTeX 处理，``sum`` 会被拆成 ``s u m``、``"Res"``
    会被套成 ``"upright("Res")"``。这里用「没有反斜杠、没有 ``_{``/``^{``、
    多字母词都在已知集合里」来识别 Typst，从而让转换幂等。
    """
    if "\\" in segment or "_{" in segment or "^{" in segment:
        return False
    cleaned = re.sub(r'"[^"]*"', " ", segment)
    for word in re.findall(r"[A-Za-z]+", cleaned):
        if len(word) == 1:
            continue
        if word not in _TYPST_SAFE_WORDS:
            return False
    return True


#: 引用块里「另起一条」的判断：行首是粗体标签（`**来源**：`）。
_QUOTE_ITEM_RE = re.compile(r"^\*\*[^*\n]{1,24}\*\*\s*(?:：|:|｜)")

#: 引用块里的项目符号。按行断开，别和上一行接成一句；标记统一成 `-`
#: （Typst 只认 `-` / `+`，`*` 会被当成强调符）。
_QUOTE_LIST_RE = re.compile(r"^[-*+]\s+")

#: 中日韩字符（判断软换行处要不要补空格）。
_CJK_CHAR_RE = re.compile(r"[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]")


#: GitHub 风格引用提示的首行：标记后可接同一行的正文。
_QUOTE_ALERT_RE = re.compile(
    r"^\[!(IMPORTANT|WARNING|CAUTION|NOTE|TIP)\](?:[ \t]+(.*))?$", re.I
)


_QUOTE_INLINE_MARKER_NAMES = frozenset({"强调", "易错", "弱注", "分隔"})


def is_quote_inline_marker(seg_lines: Sequence[str]) -> bool:
    """``[强调]`` / ``[易错]`` / ``[弱注]`` / ``[分隔]`` 可留在普通 ``>`` 引用左竖线内。"""
    if not seg_lines:
        return False
    match = _MARKER_RE.match(seg_lines[0].strip())
    return bool(match and match.group(1) in _QUOTE_INLINE_MARKER_NAMES)


def is_quote_alert_line(line: str) -> bool:
    """判断 ``> …`` 行剥去引用前缀后是否为 ``[!IMPORTANT]`` 等 alert 开头。"""
    stripped = line.strip()
    if not stripped.startswith(">"):
        return False
    return bool(_QUOTE_ALERT_RE.match(stripped[1:].lstrip()))


def split_quote_alert(lines: Sequence[str]) -> Tuple[str, List[str]]:
    """拆出引用块首行的 GitHub alert，并保留同一行的正文。

    同时兼容两种写法::

        > [!IMPORTANT]
        > 正文

        > [!IMPORTANT] 正文

    返回 ``(kind, cleaned_lines)``。``kind`` 是大写的 alert 类型；没有
    alert 时为空串。``cleaned_lines`` 已去掉行首 ``>``，可直接交给
    :func:`split_quote_items`。
    """
    kind = ""
    cleaned: List[str] = []
    for raw in lines:
        text = raw.strip()
        if text.startswith(">"):
            text = text[1:].lstrip()
        alert = None
        if not cleaned and not kind:
            alert = _QUOTE_ALERT_RE.match(text)
        if alert:
            kind = alert.group(1).upper()
            inline_body = (alert.group(2) or "").strip()
            if inline_body:
                cleaned.append(inline_body)
            continue
        cleaned.append(text)
    return kind, cleaned


def split_quote_segments(
    lines: Sequence[str],
) -> Tuple[str, List[Tuple[str, List[str]]]]:
    """把引用块拆成交替的 ``("quote", 行)`` 与 ``("marker", 行)`` 片段。

    作者/模型常把 ``[易错]`` / ``[强调]`` / ``[弱注]`` 等标记写进 ``> [!IMPORTANT]``
    里（或接在引用句末）。若整体包进 ``#keypoint`` / ``#quoted``，这些标记会被
    原样转义印出并吞成一团；这里在剥去 ``>`` 与 alert 抬头后先拆内联标记，再按
    标记行切分独立片段，空引用段不输出。
    """
    kind, cleaned = split_quote_alert(lines)
    if not cleaned:
        return kind, []
    normalized = transform_prose("\n".join(cleaned), split_inline_markers)
    split_lines = normalized.split("\n")
    code_lines = list(fenced_line_flags(split_lines))

    segments: List[Tuple[str, List[str]]] = []
    quote_buf: List[str] = []

    def flush_quote() -> None:
        if any(item.strip() for item in quote_buf):
            segments.append(("quote", list(quote_buf)))
        quote_buf.clear()

    cursor = 0
    total = len(split_lines)
    while cursor < total:
        raw = split_lines[cursor]
        stripped = raw.strip()
        marker = _MARKER_RE.match(stripped) if (not code_lines[cursor] and stripped) else None
        if marker and marker.group(1) in MARKERS:
            flush_quote()
            name = marker.group(1)
            first = marker.group(2)
            call, shape = MARKERS[name]
            if call is None:
                segments.append(("marker", [stripped]))
                cursor += 1
            elif call == "proof" or shape == "knot":
                extra, cursor = _collect_block_lines(split_lines, cursor + 1, name)
                segments.append(("marker", [raw] + extra))
            elif name == "直觉":
                extra, next_cursor = collect_note_extra(split_lines, cursor + 1, first)
                if extra:
                    segments.append(("marker", [raw] + extra))
                    cursor = next_cursor
                else:
                    segments.append(("marker", [raw]))
                    cursor += 1
            elif name == "练习":
                extra, next_cursor = collect_practice_extra(split_lines, cursor + 1, first)
                if extra:
                    segments.append(("marker", [raw] + extra))
                    cursor = next_cursor
                else:
                    segments.append(("marker", [raw]))
                    cursor += 1
            else:
                collected = [raw]
                cursor += 1
                while cursor < total:
                    cand = split_lines[cursor].strip()
                    if (
                        not cand
                        or code_lines[cursor]
                        or block_boundary(cand)
                        or cand.startswith(("$$", "|"))
                        or _is_list_line(split_lines[cursor])
                        or opening_fence(split_lines[cursor])
                        or _DETAILS_END_RE.match(cand)
                    ):
                        break
                    collected.append(split_lines[cursor])
                    cursor += 1
                segments.append(("marker", collected))
            continue
        quote_buf.append(raw)
        cursor += 1
    flush_quote()
    return kind, segments


def split_quote_items(lines: Sequence[str]) -> List[List[str]]:
    """把 ``> `` 引用块拆成「条目」，每个条目是一组需要接成一段的行。

    讲义开头的元信息是多个字段：``> **来源**：…`` / ``> **上课时间**：…``。
    把它们逐行接成一段，PDF 里就变成「时长：约 01:40:16 上课时间：未提供…」，
    三个字段粘成一句，读不出哪句是哪句（实地会话里 Agent 只能把引用块
    手改成普通段落）。这里在「以粗体标签开头的行」与项目符号行前断条，
    其余软换行照常接上。
    """
    items: List[List[str]] = []
    for raw in lines:
        text = raw.strip()
        if text.startswith(">"):
            text = text[1:]
        text = text.strip()
        if not text:
            continue
        if items and items[-1] and _QUOTE_ITEM_RE.match(text):
            items.append([text])
        elif items and _QUOTE_LIST_RE.match(text):
            items.append([_QUOTE_LIST_RE.sub("- ", text, count=1)])
        elif items:
            items[-1].append(text)
        else:
            items.append([_QUOTE_LIST_RE.sub("- ", text, count=1)])
    return items


def join_cjk_lines(lines: Sequence[str]) -> str:
    """把软换行的几行接成一段：两侧都是中日韩字符时不补空格。"""
    joined = ""
    for raw in lines:
        text = raw.strip()
        if not text:
            continue
        if not joined:
            joined = text
            continue
        if _CJK_CHAR_RE.match(joined[-1:]) and _CJK_CHAR_RE.match(text[:1]):
            joined += text
        else:
            joined += " " + text
    return joined


# ------------------------------------------------------------------ 速览时间线


_OVERVIEW_SECTION_RE = re.compile(
    r"(?:速览|总览|时间线|脉络|课程大纲|课堂节奏|概览|timeline|overview)",
    re.IGNORECASE,
)
_TS_ATOM_RE = re.compile(r"\d{1,2}:\d{2}(?::\d{2})?")
_TIMELINE_RANGE_HEAD_RE = re.compile(
    r"^(?P<raw>"
    r"(?:`\[\s*\d{1,2}:\d{2}(?::\d{2})?\s*[–—~～-]\s*\d{1,2}:\d{2}(?::\d{2})?\s*\]`)"
    r"|(?:`\s*\d{1,2}:\d{2}(?::\d{2})?\s*[–—~～-]\s*\d{1,2}:\d{2}(?::\d{2})?\s*`)"
    r"|(?:\[\s*\d{1,2}:\d{2}(?::\d{2})?\s*[–—~～-]\s*\d{1,2}:\d{2}(?::\d{2})?\s*\])"
    r"|(?:\d{1,2}:\d{2}(?::\d{2})?\s*[–—~～-]\s*\d{1,2}:\d{2}(?::\d{2})?)"
    r"|(?:`?\[?\d{1,2}:\d{2}(?::\d{2})?\]?`?\s*[–—~～-]\s*`?\[?\d{1,2}:\d{2}(?::\d{2})?\]?`?)"
    r")(?:\s*[:：](?!\d)\s*(?P<rest_colon>.*)|\s+(?P<rest_space>.*)|\s*$)"
)
_TIMELINE_SINGLE_HEAD_RE = re.compile(
    r"^(?P<raw>"
    r"(?:`\[\s*\d{1,2}:\d{2}(?::\d{2})?\s*\]`)"
    r"|(?:\[\s*\d{1,2}:\d{2}(?::\d{2})?\s*\])"
    r"|(?:`\s*\d{1,2}:\d{2}(?::\d{2})?\s*`)"
    r"|(?:\d{1,2}:\d{2}(?::\d{2})?)"
    r")(?:\s*[:：](?!\d)\s*(?P<rest_colon>.*)|\s+(?P<rest_space>.*)|\s*$)"
)
_TIMELINE_CELL_RANGE_RE = re.compile(
    r"^`?\[?\s*\d{1,2}:\d{2}(?::\d{2})?\s*\]?`?\s*[–—~～-]\s*`?\[?\s*\d{1,2}:\d{2}(?::\d{2})?\s*\]?`?$"
)
_TIMELINE_CELL_SINGLE_RE = re.compile(r"^`?\[?\s*\d{1,2}:\d{2}(?::\d{2})?\s*\]?`?$")
_TIMELINE_HDR_TIME_RE = re.compile(
    r"^(?:时间段|时间|时刻|时长|视频时间|time|timestamp)$", re.IGNORECASE
)
_TIMELINE_HDR_TITLE_RE = re.compile(
    r"^(?:知识板块|板块|模块|主题|章节|知识点|内容|核心主题|topic|section|module)$",
    re.IGNORECASE,
)
_TIMELINE_HDR_BODY_RE = re.compile(
    r"^(?:一句话要点|要点|摘要|核心内容|核心要点|简介|说明|概述|summary|notes?)$",
    re.IGNORECASE,
)
_TIMELINE_BOLD_HEAD_RE = re.compile(r"^\*\*([^*\n]+?)\*\*\s*(.*)$")


def is_overview_section(section_name: str) -> bool:
    """当前小节标题是否属于「课堂速览 / 时间线」类节。"""
    return bool(section_name and _OVERVIEW_SECTION_RE.search(section_name))


def _normalize_timeline_time(raw: str) -> str:
    """把各类时间戳写法归一化为 ``00:00–00:15`` 或 ``00:15``。"""
    parts = _TS_ATOM_RE.findall(raw or "")
    if len(parts) >= 2:
        return f"{parts[0]}–{parts[1]}"
    if len(parts) == 1:
        return parts[0]
    return raw.strip("`[] ")


def _strip_outer_bold(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("**") and stripped.endswith("**") and len(stripped) > 4:
        inner = stripped[2:-2]
        if "**" not in inner:
            return inner.strip()
    return stripped


def _split_timeline_title_summary(rest: str) -> Tuple[str, str]:
    """从时间线首行剩余部分拆出 ``(板块标题, 同行摘要)``。"""
    text = rest.strip()
    if not text:
        return "", ""
    bold = _TIMELINE_BOLD_HEAD_RE.match(text)
    if bold:
        title = bold.group(1).strip()
        tail = bold.group(2).strip()
        tail = re.sub(r"^(?:——|—|–|-|：|:|｜|\|)\s*", "", tail)
        return title, tail.strip()
    for sep in ("——", "：", ":", " — ", " – ", " - ", "｜", "|"):
        if sep in text:
            head, tail = text.split(sep, 1)
            head = head.strip()
            if head and len(head) <= 40 and not any(ch in head for ch in "。！？"):
                return _strip_outer_bold(head), tail.strip()
    return _strip_outer_bold(text), ""


def _match_timeline_line(
    raw_line: str, allow_single_ts: bool = False
) -> Optional[Tuple[str, str]]:
    """若 ``raw_line`` 是顶层无序列表的时间线节点开头，返回 ``(time_norm, rest)``。"""
    if raw_line.startswith((" ", "\t")):
        return None
    bullet = _BULLET_RE.match(raw_line)
    if not bullet:
        return None
    body = bullet.group(2).strip()
    match = _TIMELINE_RANGE_HEAD_RE.match(body)
    if not match and allow_single_ts:
        match = _TIMELINE_SINGLE_HEAD_RE.match(body)
    if not match:
        return None
    rest = match.group("rest_colon")
    if rest is None:
        rest = match.group("rest_space") or ""
    rest = rest.strip()
    if not rest:
        return None
    return _normalize_timeline_time(match.group("raw")), rest


def _collect_timeline_item_summary(
    lines: Sequence[str],
    cursor: int,
    code_lines: Sequence[bool],
    inline_summary: str,
) -> Tuple[str, int]:
    """收集单个时间线节点紧随其后的缩进要点 / 续行，返回 ``(summary, next_index)``。"""
    total = len(lines)
    chunks: List[str] = []
    plain_buf: List[str] = []
    if inline_summary:
        plain_buf.append(inline_summary)

    def flush_plain() -> None:
        if plain_buf:
            joined = join_cjk_lines(plain_buf)
            plain_buf.clear()
            if joined:
                chunks.append(joined)

    def is_indented_stop(text: str) -> bool:
        if (
            re.match(r"^#{1,6}\s+", text)
            or _is_marker_line(text)
            or _is_extra_nonprose_boundary(text)
        ):
            return True
        unknown = _UNKNOWN_MARKER_RE.match(text)
        return bool(unknown and unknown.group(1) not in MARKERS)

    while cursor < total:
        raw = lines[cursor]
        stripped = raw.strip()
        if not stripped:
            # 宽松列表（节点首行与缩进摘要/子要点之间带空行）：
            # 空行之后若是缩进续段或缩进子列表（且非围栏代码/非正文结构块），
            # 仍归当前时间线节点；回到顶格则结束当前节点，交由外层决定是否继续下一点。
            probe = cursor + 1
            while probe < total and not lines[probe].strip():
                probe += 1
            if (
                probe < total
                and not code_lines[probe]
                and lines[probe].startswith((" ", "\t"))
                and not is_indented_stop(lines[probe].strip())
            ):
                flush_plain()
                cursor = probe
                continue
            break
        if code_lines[cursor]:
            break
        # 顶层新列表项直接结束当前节点的续行收集
        if not raw.startswith((" ", "\t")) and _is_list_line(raw):
            break
        if raw.startswith((" ", "\t")):
            if is_indented_stop(stripped):
                break
            sub_bullet = _BULLET_RE.match(raw)
            sub_ol = _OL_RE.match(raw)
            if sub_bullet:
                flush_plain()
                chunks.append("- " + sub_bullet.group(2).strip())
                cursor += 1
                continue
            if sub_ol:
                flush_plain()
                chunks.append(stripped)
                cursor += 1
                continue
            plain_buf.append(stripped)
            cursor += 1
            continue
        if block_boundary(stripped) or _is_extra_nonprose_boundary(stripped):
            break
        # 非缩进懒续行
        plain_buf.append(stripped)
        cursor += 1

    flush_plain()
    return "\n".join(chunks), cursor


def parse_timeline_list(
    lines: Sequence[str],
    start: int,
    allow_single_ts: bool = False,
) -> Tuple[List[Tuple[str, str, str]], int]:
    """尝试从 ``start`` 行解析连续的速览时间线列表（≥ 2 条才命中）。

    返回 ``([(time_label, title, summary), ...], next_index)``；未命中时返回 ``([], start)``。
    """
    total = len(lines)
    if start < 0 or start >= total:
        return [], start
    code_lines = list(fenced_line_flags(lines))
    if code_lines[start]:
        return [], start

    items: List[Tuple[str, str, str]] = []
    cursor = start
    last_consumed = start

    while cursor < total:
        if code_lines[cursor]:
            break
        matched = _match_timeline_line(lines[cursor], allow_single_ts=allow_single_ts)
        if not matched:
            break
        time_label, rest = matched
        title, inline_summary = _split_timeline_title_summary(rest)
        if not title:
            break
        summary, next_idx = _collect_timeline_item_summary(
            lines, cursor + 1, code_lines, inline_summary
        )
        items.append((time_label, title, summary))
        last_consumed = next_idx

        # 项间允许存在空行；只有下一个非空行仍是时间线项才继续吸收。
        probe = next_idx
        while probe < total and not lines[probe].strip():
            probe += 1
        if (
            probe < total
            and not code_lines[probe]
            and _match_timeline_line(lines[probe], allow_single_ts=allow_single_ts)
        ):
            cursor = probe
            continue
        break

    if len(items) < 2:
        return [], start
    return items, last_consumed


def _split_gfm_row(row: str) -> List[str]:
    body = row.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    cells = re.split(r"(?<!\\)\|", body)
    return [cell.strip().replace("\\|", "|") for cell in cells]


def _clean_header_token(cell: str) -> str:
    return cell.strip().strip("*_`[]()（） ").strip()


def parse_timeline_table(rows: Sequence[str]) -> List[Tuple[str, str, str]]:
    """把既有 3 列速览表格（``时间段 | 知识板块 | 一句话要点``）识别为时间线。

    仅当表头三列分别匹配时间/板块/要点、且 ≥ 2 行数据第 1 列均为合法时间戳时命中，
    普通数据表格原样保持 ``#table``。
    """
    if len(rows) < 4 or not _TABLE_SEP_RE.match(rows[1]):
        return []
    header = _split_gfm_row(rows[0])
    if len(header) != 3:
        return []
    h0 = _clean_header_token(header[0])
    h1 = _clean_header_token(header[1])
    h2 = _clean_header_token(header[2])
    if not (
        _TIMELINE_HDR_TIME_RE.match(h0)
        and _TIMELINE_HDR_TITLE_RE.match(h1)
        and _TIMELINE_HDR_BODY_RE.match(h2)
    ):
        return []

    items: List[Tuple[str, str, str]] = []
    for raw_row in rows[2:]:
        if _TABLE_SEP_RE.match(raw_row):
            continue
        cells = _split_gfm_row(raw_row)
        if len(cells) != 3:
            return []
        t_cell = cells[0].strip()
        if not (
            _TIMELINE_CELL_RANGE_RE.match(t_cell)
            or _TIMELINE_CELL_SINGLE_RE.match(t_cell)
        ):
            return []
        title = _strip_outer_bold(cells[1])
        summary = cells[2].strip()
        if not title:
            return []
        items.append((_normalize_timeline_time(t_cell), title, summary))

    return items if len(items) >= 2 else []


def _render_timeline(
    items: Sequence[Tuple[str, str, str]],
    known_labels: Sequence[str],
) -> str:
    """把解析出的时间线节点渲染成 Typst ``#timeline(...)`` 调用。"""
    entries: List[str] = []
    for time_label, title, summary in items:
        title_typst = escape_typst(title, known_labels)
        if summary:
            body_lines = [
                escape_typst(part, known_labels)
                for part in summary.split("\n")
                if part.strip()
            ]
            body_typst = "[" + " \\\n".join(body_lines) + "]" if body_lines else "none"
        else:
            body_typst = "none"
        entries.append(
            f"  (time: {typst_string(time_label)}, title: [{title_typst}], body: {body_typst}),"
        )
    return "#timeline(\n" + "\n".join(entries) + "\n)"



def _convert_draft_math(text: str) -> Tuple[str, List[str]]:
    """把底稿里残留的 LaTeX 数学改写成 Typst 数学。

    底稿契约是「公式写 Typst 语法」，但人（和模型）很容易顺手写成 LaTeX；
    那种情况下的编译报错是 Typst 的 ``unknown variable: sum`` 之类，
    看不出「你写的是 LaTeX」。这里在编译前先改写一遍，并把改不动的点名。

    已经是 Typst 语法的数学没有反斜杠，原样通过。

    逐行处理：**独占一行**的 ``$ … $`` 是块级公式，``/`` 仍排上下分式；
    行内的 ``$…$`` 走 ``inline=True``，保留平排斜杠（见
    :func:`_flatten_inline_slashes`）。
    """
    warnings: List[str] = []
    result: List[str] = []
    for line in text.split("\n"):
        stripped = line.strip()
        display = _DISPLAY_MATH_RE.match(stripped)
        if display and stripped.count("$") == 2:
            inner = display.group(1)
            if _looks_like_typst_math(inner):
                converted, issues = inner, []
            else:
                converted, issues = latex_to_typst(inner)
            warnings.extend(issues)
            indent = line[:len(line) - len(line.lstrip())]
            result.append(indent + "$" + converted + "$")
            continue
        result.append(_convert_inline_spans(line, warnings))
    return "\n".join(result), warnings


def _convert_inline_spans(line: str, warnings: List[str]) -> str:
    """转换一行里的行内 ``$…$``（保留平排斜杠）。"""
    out: List[str] = []
    index = 0
    length = len(line)
    while index < length:
        if line[index] != "$":
            out.append(line[index])
            index += 1
            continue
        close = line.find("$", index + 1)
        if close == -1:
            out.append(line[index:])
            break
        inner = line[index + 1:close]
        if _looks_like_typst_math(inner):
            # 已经是 Typst 写法（没有 LaTeX 命令），但 `$1/r$` 这种纯斜杠
            # 也要在行内排平 —— 否则一条 `1/r` 就把行距顶高。
            out.append("$" + _flatten_inline_slashes(inner) + "$")
        else:
            converted, issues = latex_to_typst(inner, inline=True)
            warnings.extend(issues)
            out.append("$" + converted + "$")
        index = close + 1
    return "".join(out)


def _strip_html_comments(text: str) -> Tuple[str, List[str]]:
    """摘掉 HTML 注释（``<!-- … -->``），不渲染。

    底稿里可以写「只给自己看的提示」（比如「这节要不要用框？」），
    这些提示不该出现在 PDF 里，也不该被当成正文段落计数。
    """
    comments: List[str] = []

    def _replace(match: "re.Match[str]") -> str:
        comments.append(match.group(1).strip())
        return ""

    return re.sub(r"<!--(.*?)-->", _replace, text, flags=re.DOTALL), comments


def _structural_label_lines(lines: Sequence[str]) -> Dict[int, str]:
    """找出真正挂在结构上的 label，返回 ``行号(0-based) -> label``。

    讲义里的 ``<def:x>`` 只有挂在标题、定义/定理等标记块上才会被编号；
    普通段落末尾的 label 没有编号，不能作为 ``@def:x`` 的链接目标。
    这里与渲染器共用同一套 block_boundary 规则，避免「检查说合法、编译却失败」。
    """
    code_lines = list(fenced_line_flags(lines))
    found: Dict[int, str] = {}

    def trailing_label(raw: str) -> str:
        probe = INLINE_CODE_RE.sub(" ", raw)
        match = _LABEL_RE.search(probe)
        return match.group(1) if match else ""

    index = 0
    total = len(lines)
    while index < total:
        if code_lines[index]:
            index += 1
            continue
        probe = INLINE_CODE_RE.sub(" ", lines[index])
        stripped = probe.strip()
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            label = trailing_label(heading.group(2))
            if label:
                found[index] = label
            index += 1
            continue

        marker = _MARKER_RE.match(stripped)
        if marker and marker.group(1) in MARKERS:
            name = marker.group(1)
            label = trailing_label(marker.group(2))
            if label:
                found[index] = label
            elif _marker_absorbs_blocks(name):
                block: List[int] = []
                cursor = index + 1
                seen_content = False
                while cursor < total:
                    stripped = lines[cursor].strip()
                    if (
                        not code_lines[cursor]
                        and stripped
                        and block_boundary(
                            stripped,
                            proof=(name == "证明"),
                            after_marker=(name == "例") and not seen_content,
                            example=(name == "例"),
                        )
                    ):
                        break
                    if stripped:
                        seen_content = True
                    block.append(cursor)
                    cursor += 1

                # 与 _render_block_marker 的取 label 顺序保持一致：
                # 先找独占一行的 <label>，否则取最后一段末尾的 <label>。
                standalone = ""
                for position in block:
                    if code_lines[position]:
                        continue
                    line_probe = INLINE_CODE_RE.sub(" ", lines[position])
                    match = _LABEL_RE.search(line_probe)
                    if match and not line_probe[: match.start()].strip():
                        found[position] = match.group(1)
                        standalone = match.group(1)
                        break
                if not standalone:
                    for position in reversed(block):
                        if code_lines[position] or not lines[position].strip():
                            continue
                        label = trailing_label(lines[position])
                        if label:
                            found[position] = label
                        break
        index += 1
    return found


def render_typst(
    draft_text: str,
    theme: str = "light",
    convert_math: bool = True,
) -> RenderResult:
    """把填空底稿渲染成完整的 ``main.typ``。

    底稿语法见 ``skills/scholia-notes/references/mapping.md``。

    ``convert_math`` 默认开启：残留的 LaTeX 数学会被改写成 Typst 数学，
    改不动的那部分会进 :attr:`RenderResult.warnings`。
    """
    if theme not in ("light", "dark"):
        raise StudyNotesError(f"theme 只能是 light / dark，收到 {theme!r}")

    knots: List[Dict[str, object]] = []
    labels: List[str] = []
    warnings: List[str] = []

    math_warnings: List[str] = []

    def prepare_prose(text: str) -> str:
        text, _comments = _strip_html_comments(text)
        text = split_inline_markers(text)
        text = _collapse_display_math(text)
        if convert_math:
            text, issues = _convert_draft_math(text)
            math_warnings.extend(issues)
        return text

    # 转换只跑正文：围栏与行内代码里的公式/注释示例逐字节保留（见 markdown_code）。
    normalized = transform_prose(draft_text.replace("\r\n", "\n"), prepare_prose)
    if math_warnings:
        warnings.append(
            "底稿里还有 LaTeX 写法的数学（已尽量自动改写），以下片段无法机械转换，请手工改成 Typst 写法："
            + "、".join(sorted(set(math_warnings)))
        )

    # 第一遍：先把全文里定义过的 label 收集出来。回指只有指向这些 label 时
    # 才按 Typst 引用保留，否则正文里的邮箱会被当成引用而报错。
    # 代码示例里的 <label> / @ref 不算结构，只在正文里扫。
    prose_parts: List[str] = []
    transform_prose(normalized, lambda part: prose_parts.append(part) or part)
    prose_text = "".join(prose_parts)
    # 只把真正挂在标题/标记块上的 label 当结构目标。普通段落末尾的
    # <def:x> 没有编号，不能作为 @def:x 的链接目标；其回指按字面量降级。
    known_labels = sorted(set(_structural_label_lines(normalized.split("\n")).values()))

    section = ""
    in_cover = False
    paragraphs = 0
    devices: Dict[str, int] = {}
    lines_out: List[str] = []
    #: 已排版段落 → 原始 Markdown，用来在遇到 `<details>` 时把上一段改成题干框。
    paragraph_raw: Dict[int, str] = {}
    question_count = 0

    def _count(name: str, amount: int = 1) -> None:
        devices[name] = devices.get(name, 0) + amount

    # 逐行解析，但表格要一次吃完连续几行，所以用游标而不是 for。
    input_lines = normalized.split("\n")
    cursor = 0
    while cursor < len(input_lines):
        raw_line = input_lines[cursor]
        stripped = raw_line.strip()
        cursor += 1

        if not stripped:
            lines_out.append("")
            continue

        # 围栏代码整块排成 #raw：里面的 # 注释 / 公式 / 标记都是示例，不是结构。
        if opening_fence(raw_line):
            code, cursor = _render_code_block(input_lines, cursor - 1)
            lines_out.append(code)
            _count("code")
            continue

        # HTML 注释在预处理阶段已经摘掉了（见 _strip_html_comments）

        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level = len(heading.group(1))
            title = strip_heading_number(heading.group(2).strip())
            title, heading_label = _split_trailing_label(title)
            if level == 1 and title in ("封面", "Cover", "cover"):
                # 封面块由 _render_cover 单独处理：标题行与它下面的
                # `- key: value` 都不能再进正文，否则会在正文里多出一张列表。
                in_cover = True
                continue
            if in_cover:
                in_cover = False
            if 2 <= level <= 4:
                # 「每节」按**最小**的小节算：讲义常写成
                # `## 二、分章详解` 下面再挂 7 个 `### 2.1 …`，
                # 按 h2 统计会把 7 小节的框全算到同一节，明明每节 1–2 个
                # 却报「9 个，超预算」（实地会话里 Agent 为此纠结了很久）。
                section = title
            heading_typst = "=" * (level - 1) + " " + escape_typst(title, known_labels)
            if heading_label:
                heading_typst += f" <{heading_label}>"
                labels.append(heading_label)
            lines_out.append(heading_typst)
            continue

        if in_cover:
            if re.match(r"^-\s*[A-Za-z_]+\s*:", stripped):
                continue
            in_cover = False

        # 自测题：`**1.** 题干` + `<details><summary>答案</summary>…</details>`。
        # 题干换成琥珀方框（#selftest），答案排在框外（#answer + 灰色左边线），
        # 题目与答案因此有一道清楚的边界；旧实现会把标签原样印成 `<details>`。
        if _DETAILS_START_RE.match(stripped):
            last = len(lines_out) - 1
            while last >= 0 and not lines_out[last].strip():
                last -= 1
            raw_question = paragraph_raw.get(last)
            if raw_question:
                number, stem = split_question_number(raw_question)
                if number:
                    question_count = max(question_count, int(number))
                else:
                    question_count += 1
                    number = str(question_count)
                lines_out[last] = (
                    "#selftest(" + number + ")[" + escape_typst(stem, known_labels) + "]"
                )
                _count("selftest")
            label = "答案"
            content_lines: List[str] = []
            while cursor < len(input_lines):
                candidate = input_lines[cursor]
                candidate_text = candidate.strip()
                cursor += 1
                if _DETAILS_END_RE.match(candidate_text):
                    break
                summary = _SUMMARY_LINE_RE.search(candidate_text)
                if summary:
                    label = summary.group(1).strip() or label
                    continue
                content_lines.append(candidate)
            answer_typst, answer_paragraphs = _render_block_body(
                content_lines, known_labels, warnings
            )
            lines_out.append("#answer(" + typst_string(label) + ")[" + answer_typst + "]")
            paragraphs += answer_paragraphs
            _count("answer")
            continue

        marker = _MARKER_RE.match(stripped)
        if marker and (marker.group(1) in MARKERS or marker.group(1).startswith("缺口")):
            name = marker.group(1)
            body = marker.group(2)
            if name.startswith("缺口"):
                hint = body.split(":", 1)[1].strip() if ":" in body else body.strip()
                lines_out.append("#TODO[" + escape_typst(hint, known_labels) + "]")
                continue
            if _marker_absorbs_blocks(name):
                # 框与证明跨段：同一装置的公式、段落、列表都留在块内。
                extra, cursor = _collect_block_lines(input_lines, cursor, name)
                fragment, label, body_paragraphs = _render_block_marker(
                    name, body, extra, known_labels, warnings
                )
                paragraphs += body_paragraphs
            elif name == "直觉":
                extra, cursor = collect_note_extra(input_lines, cursor, body)
                if extra:
                    fragment, label, body_paragraphs = _render_block_marker(
                        name, body, extra, known_labels, warnings
                    )
                    paragraphs += body_paragraphs
                else:
                    fragment, label = _render_marker(name, body, known_labels)
            elif name == "练习":
                extra, cursor = collect_practice_extra(input_lines, cursor, body)
                if extra:
                    fragment, label, body_paragraphs = _render_block_marker(
                        name, body, extra, known_labels, warnings
                    )
                    paragraphs += body_paragraphs
                else:
                    fragment, label = _render_marker(name, body, known_labels)
            else:
                if MARKERS[name][0] is not None:
                    body, cursor = _collect_single_marker_body(input_lines, cursor, body)
                fragment, label = _render_marker(name, body, known_labels)
            _emit_study_fragment(lines_out, fragment)
            if label:
                labels.append(label)
            call = MARKERS[name][0]
            _count(call or name)
            if call and MARKERS[name][1] == "knot":
                knots.append({"call": call, "section": section})
            continue

        # 未知的中文标记（`[推导] …`）：作者想开一个新块，但名字不在 MARKERS 表里。
        # 推导按旧规范的 Proof 排（斜体 Proof. + 块末 qed，跨段、不套框）；
        # 其余未知标记按「加粗小标题 + 正文」兜底。note_lint 仍会提示改成已支持的标记。
        unknown = _UNKNOWN_MARKER_RE.match(stripped)
        if unknown:
            if unknown.group(1) == "推导":
                extra, cursor = _collect_block_lines(input_lines, cursor, "证明")
                fragment, label, body_paragraphs = _render_block_marker(
                    "证明", unknown.group(2), extra, known_labels, warnings
                )
                lines_out.append(fragment)
                paragraphs += body_paragraphs
                if label:
                    labels.append(label)
                _count("proof")
                continue
            lead = "**" + unknown.group(1) + "**"
            if unknown.group(2):
                lead += "　" + unknown.group(2)
            lines_out.append(BODY_INDENT + escape_typst(lead, known_labels))
            paragraph_raw[len(lines_out) - 1] = lead
            paragraphs += 1
            _count("paragraph")
            continue

        # Markdown 引用块。Typst **没有** `>` 引用语法（0.15 实测：`>` 会被
        # 当成字面量印出来，整段抬头变成「> 来源：… > 上课时间：…」），
        # 所以走 prelude 里的 `#quoted` 内容块；字段之间用行间断行。
        # `> [!IMPORTANT]` 这类 GitHub alert 先摘掉标记行：重点走 `#keypoint`
        # （规范蓝色的文字段落，不是方框），其余 alert 退化成带标签的灰色引用。
        if stripped.startswith(">"):
            quote_lines = [raw_line]
            while cursor < len(input_lines) and input_lines[cursor].strip().startswith(">"):
                if is_quote_alert_line(input_lines[cursor]):
                    break
                quote_lines.append(input_lines[cursor])
                cursor += 1
            for fragment, label, count_key, body_paragraphs in _render_quote_block_study(
                quote_lines, known_labels, warnings
            ):
                _emit_study_fragment(lines_out, fragment)
                paragraphs += body_paragraphs
                if label:
                    labels.append(label)
                _count(count_key)
            continue

        # Markdown 水平分隔线 → Typst 的细分隔线。不处理的话 `---` 会被
        # Typst 的智能标点排成一个孤立的「–」——实地会话里 Agent 为此写了
        # 一个通配脚本删 `---`，误伤了另外两份旧讲义。
        if _HR_RE.match(stripped):
            lines_out.append("#divider")
            _count("divider")
            continue

        # GFM 表格 → Typst `table`（速览三列表自动升级为 `#timeline`）。
        if _TABLE_ROW_RE.match(raw_line):
            rows = [raw_line]
            while cursor < len(input_lines) and _TABLE_ROW_RE.match(input_lines[cursor]):
                rows.append(input_lines[cursor])
                cursor += 1
            timeline_items = parse_timeline_table(rows)
            if timeline_items:
                lines_out.append(_render_timeline(timeline_items, known_labels))
                _count("timeline")
            else:
                lines_out.extend(_convert_table(rows, warnings))
                _count("table")
            continue

        # 速览时间线列表（`[00:00–00:15]` + 板块标题 + 摘要）
        timeline_items, next_cursor = parse_timeline_list(
            input_lines, cursor - 1, allow_single_ts=is_overview_section(section)
        )
        if timeline_items:
            lines_out.append(_render_timeline(timeline_items, known_labels))
            _count("timeline")
            cursor = next_cursor
            continue

        # 有序 / 无序列表（含内嵌公式、代码块、缩进续段与非 1 起始编号）。
        if _is_list_line(raw_line):
            rendered_list, next_cursor, item_n, eq_n, code_n = _render_list_study(
                input_lines, cursor - 1, known_labels, warnings
            )
            lines_out.append(rendered_list)
            _count("list", item_n)
            if eq_n:
                _count("equation", eq_n)
            if code_n:
                _count("code", code_n)
            cursor = next_cursor
            if (eq_n or code_n or "\n\n" in rendered_list) and cursor < len(input_lines) and input_lines[cursor].strip():
                lines_out.append("")
            continue

        # 独占一行的公式：Typst 只有在 `$` 之后有空白时，才把它当**块级公式**
        # （居中 + 独立的上下间距）。写成 `$x$` 的话它只是「一行里的行内公式」，
        # 会靠左排、还把首行缩进吃掉 —— 这里补上空格。
        display = _DISPLAY_MATH_RE.match(stripped)
        if display:
            lines_out.append("$ " + display.group(1) + " $")
            _count("equation")
            continue

        # 普通段落 —— 正文的主体。段首空两格。
        _emit_study_fragment(lines_out, BODY_INDENT + escape_typst(stripped, known_labels))
        paragraph_raw[len(lines_out) - 1] = stripped
        paragraphs += 1

    body_text = "\n".join(lines_out).strip()

    cover = _render_cover(normalized)
    # 中文字体族：插件自带的 Notes Kai SC（LXGW WenKai 子集，OFL）排第一，
    # 复现参考图的楷体观感；Notes Serif SC（Noto Serif SC 子集）兜底宋体。
    # 生僻字继续回退到 Noto / Source Han（OFL）；不把系统商业字体放进列表。
    cjk_fonts = (
        '"Notes Kai SC", "Notes Serif SC", "Noto Serif SC", '
        '"Source Han Serif SC"'
    )
    setup = [
        '#import "prelude.typ": *',
        f'#show: scholia.with(theme: "{theme}", prose: "notes", fonts: (cjk: ({cjk_fonts})))',
    ]
    if theme == "light":
        # 深色主题下 `use-palette` 会把内置 dark 卡覆盖回浅色，所以只给浅色用。
        setup.append("#show: use-palette")
    setup.extend([
        "",
        '#set text(lang: "zh")',
        "#set par(",
        "  justify: false,",
        f"  leading: {BODY_LEADING},",
        "  first-line-indent: 0pt,",
        f"  spacing: {BODY_SPACING},",
        ")",
        # 列表：序号之间留呼吸。Typst 默认间距在 11pt 中文下几乎贴在一起，
        # 与阅读版模板（handout_prelude.typ）用同一组参数。
        f"#set list(indent: {LIST_INDENT}, spacing: {LIST_SPACING})",
        f"#set enum(indent: {LIST_INDENT}, spacing: {LIST_SPACING})",
        # 块级公式的上下间距显式给出：它不能跟着 par.spacing 一起变，
        # 否则一调段间距，公式就贴到上下段落上；超宽时通过 prelude 的
        # `fit-block-equation` 自动折行/等比缩放到容器内，避免出框或跑出页边。
        "#show math.equation.where(block: true): set block("
        f"above: {EQUATION_BLOCK_SPACING}, below: {EQUATION_BLOCK_SPACING})",
        f"#show math.equation.where(block: true): it => fit-block-equation(it, spacing: {EQUATION_BLOCK_SPACING})",
        # 方程组分支间距：默认 0.2em 会让带分式的相邻两行贴在一起。
        f"#set math.cases(gap: {CASES_ROW_GAP})",
        # 行内公式的上下留白：Typst 的行内数学盒子高度固定，分式/根式会压到
        # 邻行（数值与含义见 INLINE_MATH_INSET_* 与 typography-spec.md §3.2）。
        "#show math.equation.where(block: false): it => box("
        f"inset: (top: {INLINE_MATH_INSET_TOP}, bottom: {INLINE_MATH_INSET_BOTTOM}), it)",
        "",
    ])

    typst = "\n".join(setup) + cover + "\n\n" + body_text + "\n"

    references = sorted(set(_REF_RE.findall(prose_text)))
    dangling = [ref for ref in references if ref[1:] not in known_labels]

    if dangling:
        warnings.append(
            "底稿里有未登记为结构标签的回指（已按字面量保留）："
            + "、".join(dangling)
            + "。标签需挂在 [定义]/[定理]/[证明] 等标记块或标题末尾；"
            "普通段落末尾不会被编号。"
        )

    over_budget = _over_budget_sections(knots)
    for name, count in over_budget:
        warnings.append(
            f"第「{name or '未命名'}」节有 {count} 个方框，超过每节 {KNOT_BUDGET_PER_SECTION} 个的视觉预算；"
            "按格式规范，把不需要被回指的那几条降级成普通段落 + [强调] 行内强调"
        )

    result = RenderResult(
        typst=typst,
        knots=knots,
        warnings=warnings,
        labels=labels,
        references=references,
        paragraphs=paragraphs,
        devices=devices,
    )
    if result.ratio_is_too_many():
        warnings.append(
            f"方框 : 正文段落 = {result.ratio_text()}，超过 1:{KNOT_RATIO_TOO_MANY} 的红线"
            f"（目标 ≤ 1:{KNOT_RATIO_TARGET}）；这份笔记的方框盖过了正文，"
            "把非关键的那几条改成普通段落"
        )
    return result


def _over_budget_sections(knots: Sequence[Dict[str, object]]) -> List[Tuple[str, int]]:
    """统计每节的 knot 合计，返回超预算的 ``(节名, 数量)``。"""
    counts: Dict[str, int] = {}
    for knot in knots:
        name = str(knot.get("section") or "")
        counts[name] = counts.get(name, 0) + 1
    return [
        (name, count)
        for name, count in counts.items()
        if count > KNOT_BUDGET_PER_SECTION
    ]


def _render_cover(draft_text: str) -> str:
    """渲染 ``# 封面`` 块。"""
    fields: Dict[str, str] = {}
    in_cover = False
    lines = draft_text.replace("\r\n", "\n").split("\n")
    for line, is_code in zip(lines, fenced_line_flags(lines)):
        if is_code:
            continue
        stripped = line.strip()
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level = len(heading.group(1))
            title = heading.group(2).strip()
            in_cover = level == 1 and title in ("封面", "Cover", "cover")
            continue
        if not in_cover:
            continue
        item = re.match(r"^-\s*([A-Za-z_]+)\s*:\s*(.*)$", stripped)
        if item:
            fields[item.group(1).lower()] = item.group(2).strip()

    if not fields:
        return ""

    # 全部走命名参数，值按字符串字面量转义；位置参数一旦被注入的引号打断，
    # 后面的 `#read(...)` 就会变成可执行代码。
    title = fields.get("title") or ""
    arguments = [f'title: "{escape_typst_string(title)}"']
    for key in ("subtitle", "author", "date", "kicker"):
        value = fields.get(key)
        if value:
            arguments.append(f'{key}: "{escape_typst_string(value)}"')
    return "#scholia-cover(" + ", ".join(arguments) + ")"


# ----------------------------------------------------------------- 讲义 → 底稿


def _convert_table(rows: Sequence[str], warnings: List[str]) -> List[str]:
    """把 Markdown 表格转成 Typst 的 ``table(...)`` 调用。"""
    parsed: List[List[str]] = []
    for row in rows:
        if _TABLE_SEP_RE.match(row):
            continue
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        parsed.append(cells)
    if not parsed:
        return []
    columns = max(len(row) for row in parsed)
    lines = ["#table(", f"  columns: ({', '.join(['1fr'] * columns)}),"]
    for index, row in enumerate(parsed):
        padded = row + [""] * (columns - len(row))
        cells = ", ".join("[" + escape_typst(cell) + "]" for cell in padded)
        if index == 0:
            lines.append(f"  table.header({cells}),")
        else:
            lines.append(f"  {cells},")
    lines.append(")")
    return lines


def build_draft(
    note_text: str,
    title: str = "",
    subtitle: str = "",
    author: str = "",
    date: str = "",
    kicker: str = "",
) -> DraftResult:
    """把讲义 Markdown 变成填空底稿骨架。

    做的是**搬运**：标题层级映射、正文原样保留（公式仍是 LaTeX）。
    **不做内容判断**：哪句是定理、哪里该挖空、哪些可选装置值得加，
    由上层（人或模型）决定。骨架只在文件头留一行可选装置说明，
    **不逐节塞 `[直觉]/[练习]/[边注]` 空占位** —— 那些空占位会让 Agent
    把步数花在删改占位上（实地会话实测近 20 次编辑）。
    """
    warnings: List[str] = []
    normalized = note_text.replace("\r\n", "\n")
    lines = normalized.split("\n")

    doc_title = title.strip()
    body_lines: List[str] = []
    in_cover = False
    for line, is_code in zip(lines, fenced_line_flags(lines)):
        if is_code:
            body_lines.append(line)
            continue
        stripped = line.strip()
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level = len(heading.group(1))
            head = heading.group(2).strip()
            if level == 1 and head in ("封面", "Cover", "cover"):
                in_cover = True
                continue
            if in_cover:
                in_cover = False
            if level == 1 and not doc_title:
                doc_title = head
                continue
        if in_cover:
            continue
        body_lines.append(line)

    # 按标题切块
    blocks: List[Dict[str, object]] = []
    current: Optional[Dict[str, object]] = None
    for line, is_code in zip(body_lines, fenced_line_flags(body_lines)):
        heading = None if is_code else re.match(r"^(#{2,6})\s+(.*)$", line.strip())
        if heading:
            current = {
                "level": len(heading.group(1)),
                "title": heading.group(2).strip(),
                "lines": [],
            }
            blocks.append(current)
            continue
        if current is None:
            current = {"level": 0, "title": "", "lines": []}
            blocks.append(current)
        current["lines"].append(line)

    out: List[str] = ["# 封面"]
    out.append(f"- title: {doc_title}")
    if subtitle:
        out.append(f"- subtitle: {subtitle}")
    if author:
        out.append(f"- author: {author}")
    if date:
        out.append(f"- date: {date}")
    if kicker:
        out.append(f"- kicker: {kicker}")
    out.append("")
    # 只留一行「可选装置」说明，不逐节塞空占位。实地会话里骨架给每节插
    # `[直觉]（用一句人话解释…）` / `[练习]` / `[边注]` 三条空占位，Agent
    # 花了近 20 次编辑删改它们 —— 这些应该由内容决定，不该由骨架代劳。
    out.append(
        "<!-- 可选装置：[直觉] 人话解释 / [练习] 自测 / [边注] 主动回忆；"
        "按内容添加，不需要就删掉，不要留空标记。 -->"
    )
    out.append("")

    for block in blocks:
        level = int(block["level"])
        block_title = str(block["title"])
        block_lines = list(block["lines"])
        # 去掉块首尾的空行：它们只是标题与段落之间的分隔，块之间会统一补。
        while block_lines and not block_lines[0].strip():
            block_lines.pop(0)
        while block_lines and not block_lines[-1].strip():
            block_lines.pop()

        if block_title:
            out.append("#" * level + " " + block_title)
            out.append("")

        out.extend(_convert_block(block_lines, warnings))

        # 块之间留一个空行；`<!-- … -->` 与正文互不影响。
        if out and out[-1].strip():
            out.append("")

    text = "\n".join(out).strip() + "\n"
    return DraftResult(
        text=text,
        warnings=warnings,
        title=doc_title,
        sections=len([block for block in blocks if int(block["level"]) == 2]),
    )


def _convert_block(lines: Sequence[str], warnings: List[str]) -> List[str]:
    """原样搬运一段正文。

    底稿的契约是**纯 Markdown + LaTeX 数学**（`references/format-spec.md` §1）：
    这里**不**把公式改写成 Typst、**不**把表格改成 ``#table(…)``、**不**把
    有序列表改成 ``+``。

    为什么曾经改过又改回来：转换只在 :func:`render_typst` 里做一次就够了。
    两处都转的话，模型按文档在底稿里继续写 LaTeX 时，第二次转换会把上一次
    已经转好的 ``frac(…)`` / ``cal(…)`` 当成多字母变量逐字母拆成 ``f r a c``、
    ``c a l`` —— 编译报 ``unknown variable``，而人看到的只是「公式莫名其妙坏了」。
    实测一次课为此白跑了 40 多个工具调用。
    """
    return list(lines)


# ------------------------------------------------------------------ 批量改稿


#: 一次 ``mode=patch`` 最多接受的修改条数（防止把整份文档拆成上千条）。
MAX_DRAFT_EDITS = 80


@dataclass
class PatchResult:
    """``apply_draft_edits`` 的结果。"""

    text: str
    applied: int = 0
    skipped: int = 0
    failures: List[str] = field(default_factory=list)


def _short(text: str, limit: int = 40) -> str:
    """把一段原文压成一行，用于失败报告里点名。"""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:limit] + "…"


def apply_draft_edits(
    text: str, edits: Sequence[Dict[str, object]]
) -> PatchResult:
    """把一批 ``old → new`` 修改**一次**写回底稿文本。

    为什么需要它：填空笔记的「挖空」是十几处零散的精确替换，逐条调用编辑
    工具就是十几次往返（实地会话 35 步里有 12 步花在这上面）。这里一次收
    完，逐条报告命中情况，Agent 不必为每一处空位单独发一次调用。

    每条修改默认要求 ``old`` **恰好出现一次**（重复时请加长上下文，或显式
    写 ``all: true`` 全部替换），避免「改到了不该改的那处」。
    """
    if len(edits) > MAX_DRAFT_EDITS:
        raise StudyNotesError(
            f"一次最多 {MAX_DRAFT_EDITS} 条修改，收到 {len(edits)} 条；请分两次调用"
        )

    result = text
    applied = 0
    skipped = 0
    failures: List[str] = []

    for index, item in enumerate(edits, start=1):
        if not isinstance(item, dict):
            failures.append(f"第 {index} 条不是 {{old, new}} 对象")
            continue
        old = str(item.get("old") or "")
        new = str(item.get("new") or "")
        replace_all = bool(item.get("all"))
        if not old:
            failures.append(f"第 {index} 条缺少 old")
            continue
        if old == new:
            skipped += 1
            continue
        occurrences = result.count(old)
        if occurrences == 0:
            failures.append(
                f"第 {index} 条原文未找到（可能已被前面的条目改过，或空格/换行不一致）："
                + _short(old)
            )
            continue
        if occurrences > 1 and not replace_all:
            failures.append(
                f"第 {index} 条原文出现 {occurrences} 次；加长 old 让它是唯一的，"
                "或设 all=true 全部替换：" + _short(old)
            )
            continue
        result = result.replace(old, new, -1 if replace_all else 1)
        applied += 1

    return PatchResult(text=result, applied=applied, skipped=skipped, failures=failures)


# ------------------------------------------------------------------ 编译


_TYPST_ENV = "ZJU_TYPST_BIN"


def find_typst() -> Optional[str]:
    """找到 ``typst`` 可执行文件（含插件自举的缓存副本）。找不到返回 ``None``。

    真正的查找顺序在 :mod:`zju_lecture.deps` 里：``ZJU_TYPST_BIN`` → 插件缓存
    → PATH → 常见安装目录。这里保留同名函数，是为了不打断既有调用方与测试。
    """
    from .deps import find_typst as _find

    return _find()


def _prelude_text() -> str:
    """读取随包分发的 prelude（淡彩 palette + 五个助手）。"""
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "prelude.typ")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()
    except OSError as exc:
        raise StudyNotesError(f"缺少随包 prelude 文件: {path}（{exc}）") from exc


def _run_typst(typst: str, args: Sequence[str], cwd: str, timeout: int) -> Tuple[int, str]:
    from .deps import typst_env

    try:
        completed = subprocess.run(
            [typst, *args],
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
            # Never hand the classroom cookie to the compiler subprocess.
            env=typst_env(),
        )
    except subprocess.TimeoutExpired:
        return 124, f"typst 编译超时（{timeout} 秒）。"
    except OSError as exc:
        return 127, f"无法启动 typst: {exc}"
    output = completed.stdout.decode("utf-8", errors="replace")
    return completed.returncode, output


#: 正式逐页 PNG 与内部临时页的文件名。临时名先落盘，成功导出后再和旧页对账。
_PNG_PAGE_RE = re.compile(r"^page-(\d+)\.png$")
_PNG_TEMP_RE = re.compile(r"^\.zju-page-(\d+)\.png$")
_PNG_TEMP_PATTERN = ".zju-page-{p}.png"


def compile_project(
    project_dir: str,
    typst_source: str,
    make_png: bool = True,
    pages: str = "",
    timeout: int = 180,
) -> CompileResult:
    """把渲染好的 Typst 写进 ``project_dir`` 并编译。

    会生成 ``main.typ`` / ``prelude.typ`` / ``out.pdf``（以及可选的 ``page-N.png``）。
    """
    from .deps import auto_install_enabled, compile_args, probe

    info = probe(auto_install=auto_install_enabled())
    if not info.ok or not info.path:
        detail = "；".join(info.notes) if info.notes else "原因未识别"
        raise StudyNotesError(
            f"Typst 不可用（{detail}）。运行 zju_doctor(install=true) 可自动安装，"
            f"或手动安装后设置 {_TYPST_ENV}。"
        )
    typst = info.path
    shared = compile_args(project_dir)

    os.makedirs(project_dir, exist_ok=True)
    main_path = os.path.join(project_dir, "main.typ")
    prelude_path = os.path.join(project_dir, "prelude.typ")
    with open(main_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(typst_source)
    with open(prelude_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(_prelude_text())

    pdf_path = os.path.join(project_dir, "out.pdf")
    args = ["compile", *shared, "--root", project_dir, "main.typ", "out.pdf"]
    code, output = _run_typst(typst, args, project_dir, timeout)

    errors = [line for line in output.splitlines() if "error:" in line]
    warnings = [
        line for line in output.splitlines()
        if "warning:" in line and "unknown font family" not in line
    ]

    result = CompileResult(
        ok=(code == 0 and not errors),
        pdf_path=pdf_path if os.path.exists(pdf_path) else "",
        errors=errors,
        warnings=warnings,
        output=output,
    )
    if code != 0 and not errors:
        result.errors.append(f"typst 退出码 {code}（输出见下）")

    if result.ok and make_png:
        # 先导出到临时页名，成功后再和旧 page-N.png 对账。这样：
        # - PNG 导出失败时，不会把上一轮旧页伪报成本次产物；
        # - 重编译页数变短时，能准确删除上一轮多出来的数字页；
        # - 用户自有的 page-diagram.png 等非数字页完全不受影响。
        temp_paths = [
            os.path.join(project_dir, name)
            for name in os.listdir(project_dir)
            if _PNG_TEMP_RE.fullmatch(name)
        ]
        temp_cleanup_failed = False
        for path in temp_paths:
            try:
                os.remove(path)
            except OSError as exc:
                temp_cleanup_failed = True
                result.warnings.append(
                    f"无法清理上次 PNG 临时文件 {os.path.basename(path)}：{exc}"
                )
        if temp_cleanup_failed:
            result.warnings.append("本次跳过逐页 PNG 导出；PDF 已成功生成。")
            return result

        png_args = ["compile", *shared, "--root", project_dir]
        if pages:
            png_args += ["--pages", pages]
        png_args += ["main.typ", _PNG_TEMP_PATTERN]
        png_code, png_output = _run_typst(typst, png_args, project_dir, timeout)
        if png_code != 0:
            result.warnings.append(
                "PDF 编译成功，但逐页 PNG 导出失败（不影响 PDF）：" +
                (png_output.strip().splitlines()[-1] if png_output.strip() else f"退出码 {png_code}")
            )
            # 清掉失败导出可能留下的半成品临时页，但不碰上一轮正式 page-N.png。
            for path in [
                os.path.join(project_dir, name)
                for name in os.listdir(project_dir)
                if _PNG_TEMP_RE.fullmatch(name)
            ]:
                try:
                    os.remove(path)
                except OSError:
                    pass
        else:
            generated = []
            for name in os.listdir(project_dir):
                match = _PNG_TEMP_RE.fullmatch(name)
                if match:
                    generated.append(
                        (int(match.group(1)), os.path.join(project_dir, name))
                    )
            generated.sort(key=lambda item: item[0])
            if not generated:
                result.warnings.append("PDF 编译成功，但本次 PNG 导出没有产生任何数字页。")
            else:
                new_names = {f"page-{number}.png" for number, _path in generated}
                # 删除上一轮多出来的数字页；仅匹配 page-<数字>.png。
                for name in os.listdir(project_dir):
                    if _PNG_PAGE_RE.fullmatch(name) and name not in new_names:
                        try:
                            os.remove(os.path.join(project_dir, name))
                        except OSError as exc:
                            result.warnings.append(
                                f"无法清理旧页面 {name}：{exc}"
                            )

                for number, temp_path in generated:
                    target = os.path.join(project_dir, f"page-{number}.png")
                    try:
                        os.replace(temp_path, target)
                    except OSError as exc:
                        result.warnings.append(
                            f"无法写入本次页面 {os.path.basename(target)}：{exc}"
                        )
                    else:
                        result.png_paths.append(target)

                # 极端情况下 rename 失败，清理残留临时页；正式数字页不受影响。
                for _number, temp_path in generated:
                    if not os.path.exists(temp_path):
                        continue
                    try:
                        os.remove(temp_path)
                    except OSError as exc:
                        result.warnings.append(
                            f"无法清理 PNG 临时文件 {os.path.basename(temp_path)}：{exc}"
                        )
                result.png_paths.sort(
                    key=lambda path: int(os.path.basename(path)[5:-4])
                )

    return result
