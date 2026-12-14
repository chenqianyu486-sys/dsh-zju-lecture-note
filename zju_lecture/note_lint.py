# -*- coding: utf-8 -*-
"""
Lecture-note Markdown render lint.

Static checks only — no rendering, no network, zero dependencies.
The rules mirror the "公式书写规范" section of the skill instructions, so a
generated note can be validated mechanically instead of trusted blindly.

Two severity levels:

* ``error`` — the note will visibly break in a Markdown renderer
  (a table column cut in half, an unrendered formula, a collapsed block).
* ``warn``  — the note renders, but breaks the agreed notation convention.
"""

import os
import re
import secrets
import shutil
import stat
import tempfile
import time
from typing import List, NamedTuple

from .markdown_code import INLINE_CODE_RE, fenced_line_flags
from .study_notes import (
    MARKERS, _QUOTE_ALERT_RE, _UNKNOWN_MARKER_RE, _is_list_line,
    _structural_label_lines, split_inline_markers,
)

ERROR = "error"
WARN = "warn"

# Inline math: ``$...$`` but not ``$$...$$``.
_INLINE_MATH_RE = re.compile(r"(?<!\$)\$(?!\$)(.+?)(?<!\$)\$(?!\$)", re.DOTALL)

# A literal pipe inside math. Only ``\|`` is a legal escape; ``\lvert`` and
# friends contain no pipe character at all, so any bare ``|`` is a real one.
_BARE_PIPE_RE = re.compile(r"(?<!\\)\|")

# ``\frac12`` / ``\frac{1}2`` — braces are mandatory on both sides.
_FRAC_NO_BRACE_RE = re.compile(r"\\frac\s*(?!\{)")
_FRAC_DENOM_NO_BRACE_RE = re.compile(r"\\frac\s*\{[^{}]*\}\s*(?!\{)")

_DFRAC_RE = re.compile(r"\\dfrac\b")

# ``\text{...}`` holding CJK — different renderers fall back differently.
_TEXT_CMD_RE = re.compile(r"\\text\{([^}]*)\}")
_CJK_RE = re.compile(r"[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]")

# A bare imaginary unit. ``x_i`` and ``\mathrm{i}`` are fine; ``i`` is not.
# ``\mathrm{d}i`` 里的 i 是「电流」，前面紧挨着 ``}``；不排除它就会把
# ``$L\frac{\mathrm{d}i}{\mathrm{d}t}$`` 误报成虚数单位（实地会话踩过）。
# ``i(t)`` 同理：那是随时间变化的电流。
_BARE_IMAG_RE = re.compile(r"(?<![A-Za-z0-9_{}])i(?![A-Za-z0-9_])(?!\(t\))")
_IMAG_CMD_RE = re.compile(r"\\mathrm\{[ij]\}")

#: 复数语境信号。物理 / 电路课里裸 `i` 绝大多数是**电流**（LC 回路、
#: 交流电、相量），一律按虚数单位报警，Agent 会把正确的物理量手改成
#: ``\mathrm{i}``（实地会话：一份讲义为此改了 3 处、多排一轮 PDF）。
#: 只有句子里真的出现复数用语，或公式里出现 ``i^2`` / ``e^{iθ}` / ``\pm i``
#: 这类铁证时才报。
_COMPLEX_WORD_RE = re.compile(
    r"复数|虚数|虚部|实部|共轭|复平面|复变|复指数|复振幅|相量|欧拉|"
    r"解析函数|留数|幅角|复根|特征根"
)
_COMPLEX_MATH_RE = re.compile(
    r"i\s*\^\s*\{?\s*2|e\s*\^\s*\{?\s*\\?i|\\pm\s*i|\\mp\s*i|"
    r"i\s*\\pi|i\s*\\omega|i\s*\\theta|i\s*\\varphi|\\sqrt\{\s*-\s*1\s*\}"
)


def _complex_context(math: str, line: str) -> bool:
    """这一行的裸 ``i`` 有没有可能是真的虚数单位。"""
    if _COMPLEX_WORD_RE.search(line):
        return True
    return bool(_COMPLEX_MATH_RE.search(math))

_INLINE_CODE_RE = INLINE_CODE_RE

#: 带命名空间的 label（如 ``<def:x>`` / ``<thm:main>``）。HTML 标签不带冒号，
#: 所以这里用冒号过滤，避免把 <details> / <summary> 当成笔记 label。
_NOTE_LABEL_RE = re.compile(r"<([A-Za-z][A-Za-z0-9_.:-]*)>")

#: 「本该是方框、却被写成小标题或粗体」。这类写法在 PDF 里只是小标题 / 粗体，
#: 拿不到方框的编号、配色与左侧竖线 —— 实测一份 3.5 万字的讲义里 10 处「例 N」
#: 全写成 `#### 例 N：…`，导出后整页没有一个框。
_PSEUDO_BOX_HEADING_RE = re.compile(
    r"^#{2,6}\s*(?:例|例题|定理|定义|引理|推论|命题|证明)\s*[\d一二三四五六七八九十]*\s*[：:.、]"
)
_PSEUDO_BOX_BOLD_RE = re.compile(
    r"^\*\*(?:例|例题|定理|定义|引理|推论|命题|证明)[^*]{0,24}\*\*"
)


class Issue(NamedTuple):
    """One lint finding."""

    line: int
    level: str
    code: str
    message: str
    hint: str
    excerpt: str


def _excerpt(line: str, limit: int = 120) -> str:
    line = line.strip()
    return line if len(line) <= limit else line[: limit - 1] + "…"


def _iter_inline_math(line: str):
    """Yield ``(start_offset, math_body)`` for each inline formula."""
    for match in _INLINE_MATH_RE.finditer(line):
        yield match.start(1), match.group(1)


_LATEX_CMD_RE = re.compile(r"\\([A-Za-z]+)")


def unmapped_latex_commands(text: str, known=None) -> List[str]:
    """公式里出现、但 Typst 侧**没有对应写法**的 LaTeX 命令。

    以前这类命令（``\\triangleq``、``\\not``、``\\overset`` …）只有等到
    自动排版 PDF 时才会以 ``unknown variable: triangleq`` 的形式炸出来，
    而 Markdown 规范检查同时报「通过 —— 未发现问题」—— 两句话互相打脸，
    Agent 只能自己 grep 源码猜是哪个命令。

    判断口径直接取 :mod:`zju_lecture.study_notes` 的转换表，所以不会
    和实际渲染能力漂移：那张表里没有的，PDF 一定转不动。
    """
    if known is None:
        from .study_notes import supported_latex_commands

        known = supported_latex_commands()
    return sorted(
        {f"\\{match.group(1)}" for match in _LATEX_CMD_RE.finditer(text)
         if match.group(1) not in known}
    )


#: 弱注只有「块级装置」一种写法：`[弱注]` 必须在行首（或紧跟句末标点，由渲染器
#: 拆成独立一行）。写在句中间或写成 `[弱注: …]` 没有对应语法，渲染器无法识别，
#: 只会把字面量原样印进 PDF —— 在这里直接报错，不静默吞掉。
_WEAK_MARK = "[弱注]"
_WEAK_COLON_RE = re.compile(r"\[弱注\s*[:：]")
_DISPLAY_PAIR_RE = re.compile(r"\$\$.+?\$\$")
_UNESCAPED_INLINE_MATH_RE = re.compile(
    r"(?<!\\)(?<!\$)\$(?!\$)([^$\n]+?)(?<!\\)(?<!\$)\$(?!\$)"
)
_UNESCAPED_SINGLE_DOLLAR_RE = re.compile(r"(?<!\\)(?<!\$)\$(?!\$)")
_OPAQUE_TOKEN = "\x00Z\x00"


def has_inline_weak_note(raw: str) -> bool:
    """原始单行 ``raw`` 里是否有无法渲染的行内 ``[弱注]`` 或 ``[弱注: …]``。"""
    if "[弱注" not in raw:
        return False
    # 与渲染器（transform_prose / split_inline_markers）保持一致：
    # 行内代码与公式用非空白且以 ``\x00`` 结尾的占位符遮盖，绝不能替成空格，
    # 否则 `$x$ [弱注]`、句末标点与 `[弱注]` 间夹公式/代码会漏检，且 `See $x$. [弱注]` 会误报。
    protected = _INLINE_CODE_RE.sub(_OPAQUE_TOKEN, raw)
    body = protected.strip()
    if body.startswith(">"):
        # 只剥一层 `>`，与 study_notes.split_quote_alert 一致；
        # 嵌套 `> > [弱注]` 不会被渲染器识别为标记，必须报错。
        body = body[1:].lstrip()
        alert = _QUOTE_ALERT_RE.match(body)
        if alert:
            body = (alert.group(2) or "").strip()
    if not body:
        return False

    starts_display = body.startswith("$$")
    body = _DISPLAY_PAIR_RE.sub(_OPAQUE_TOKEN, body)
    if len(_UNESCAPED_SINGLE_DOLLAR_RE.findall(body)) % 2 == 0:
        body = _UNESCAPED_INLINE_MATH_RE.sub(_OPAQUE_TOKEN, body)

    if "[弱注" not in body:
        return False
    if _WEAK_COLON_RE.search(body):
        return True
    if _WEAK_MARK not in body:
        return False
    if starts_display or body.startswith("|") or _is_list_line(body):
        # 块级公式开头、表格单元格、列表项里均不会把 `[弱注]` 渲染成块级装置。
        return True
    for sub in split_inline_markers(body).split("\n"):
        if sub.lstrip().find(_WEAK_MARK, 1) != -1:
            return True
    return False


def check_markdown(text: str) -> List[Issue]:
    """Check a lecture-note Markdown document and return the findings."""
    issues: List[Issue] = []
    lines = text.split("\n")
    structural_labels = _structural_label_lines(lines)

    in_display = False
    display_start = 0

    for idx, (raw, is_code) in enumerate(zip(lines, fenced_line_flags(lines)), start=1):
        stripped = raw.strip()

        # Fenced code blocks: never lint their contents.
        if is_code:
            continue

        # Block display math: ``$$`` alone on its own line.
        if stripped == "$$":
            if not in_display:
                in_display = True
                display_start = idx
                if idx > 1 and lines[idx - 2].strip() != "":
                    issues.append(Issue(
                        idx, ERROR, "display_not_isolated",
                        "块级公式 `$$` 之前必须留一个空行",
                        "部分渲染器要求 `$$` 块前后各有一个空行，否则整块不渲染。",
                        _excerpt(lines[idx - 2]),
                    ))
            else:
                in_display = False
                if idx < len(lines) and lines[idx].strip() != "":
                    issues.append(Issue(
                        idx, ERROR, "display_not_isolated",
                        "块级公式 `$$` 之后必须留一个空行",
                        "部分渲染器要求 `$$` 块前后各有一个空行，否则整块不渲染。",
                        _excerpt(lines[idx]),
                    ))
            continue

        if in_display:
            closing_inline = "$$" in stripped
            math_part = stripped.split("$$", 1)[0] if closing_inline else stripped
            for command in unmapped_latex_commands(math_part):
                issues.append(Issue(
                    idx, WARN, "latex_unmapped",
                    f"块级公式里的 `{command}` 没有 Typst 对应写法",
                    "换成等价写法或删掉；留在文中会让自动排版的 PDF 整份编译失败"
                    "（Markdown 本身不受影响）。",
                    _excerpt(stripped),
                ))
            if closing_inline:
                issues.append(Issue(
                    idx, ERROR, "display_inline",
                    "块级公式必须独占一行，不能写成 `$$...$$`",
                    "把 `$$` 放到独立的两行上，中间是公式内容。",
                    _excerpt(stripped),
                ))
                in_display = False
                tail = stripped.split("$$", 1)[1].strip()
                if tail and has_inline_weak_note("$$ " + tail):
                    issues.append(Issue(
                        idx, ERROR, "inline_weak_note",
                        "`[弱注]` 只能作为块级标记使用，不支持句中写法或 `[弱注: …]`",
                        "`[弱注]` 是块级装置：另起一行写 `[弱注] 补充说明`，或接在句末标点之后；"
                        "句中的补充请改成括号 / 破折号，或删去。PDF 会因此跳过。",
                        _excerpt(stripped),
                    ))
            continue

        # Inline code spans are not math.
        probe = _INLINE_CODE_RE.sub(" ", raw)

        # 普通段落末尾的 <def:x> 没有编号，不能作为 @def:x 的链接目标。
        # 阅读版会软降级成字面量，填空版也走同一口径；这里提前给作者可操作提示。
        misplaced = []
        for match in _NOTE_LABEL_RE.finditer(probe):
            name = match.group(1)
            if ":" not in name:
                continue
            if structural_labels.get(idx - 1) == name:
                continue
            misplaced.append(name)
        if misplaced:
            rendered = "、".join(f"<{name}>" for name in misplaced)
            issues.append(Issue(
                idx, WARN, "label_not_structural",
                f"标签 {rendered} 没有挂在结构块上",
                "标签需挂在 [定义]/[定理]/[证明] 等标记块或标题末尾；"
                "普通段落末尾不会被编号，回指会按字面量保留。",
                _excerpt(stripped),
            ))

        if "$$" in probe:
            issues.append(Issue(
                idx, ERROR, "display_inline",
                "块级公式必须独占一行，不能写成 `$$...$$`",
                "把 `$$` 放到独立的两行上，中间是公式内容。",
                _excerpt(stripped),
            ))
            # 非规范多行块级公式（如首行 `$$ x=1`，仅有奇数个 `$$`）也要切入
            # in_display，否则后续闭合的独占 `$$` 会反向开启 in_display 并跳过全文。
            if probe.count("$$") % 2 == 1:
                in_display = True
                display_start = idx
            # Keep the inner formula in scope so its own problems (a missing
            # brace, a bare pipe) are reported in the same pass.
            probe = re.sub(r"\$\$(.+?)\$\$", r"$\1$", probe)

        is_table_row = probe.lstrip().startswith("|")

        pseudo = _PSEUDO_BOX_HEADING_RE.match(stripped) or _PSEUDO_BOX_BOLD_RE.match(stripped)
        if pseudo:
            issues.append(Issue(
                idx, WARN, "pseudo_box",
                "这几行写成了小标题/粗体，PDF 里不会排成方框",
                "改成 `[例] 例 1：标题 —— 正文`（`[定义]` / `[定理]` / `[证明]` 同理）："
                "方框才有编号、主题色与左侧竖线，读者一眼能认出这是哪一类内容。",
                _excerpt(stripped),
            ))

        unknown = _UNKNOWN_MARKER_RE.match(probe.strip())
        if (
            unknown
            and unknown.group(1) not in MARKERS
            and not _WEAK_COLON_RE.match(probe.strip())
        ):
            issues.append(Issue(
                idx, WARN, "unknown_marker",
                f"未知标记 `[{unknown.group(1)}]`，PDF 里只会排成加粗小标题",
                "换成已支持的标记（`[定义]` / `[定理]` / `[证明]` / `[例]` / `[直觉]` / "
                "`[强调]` / `[弱注]` 等），或去掉方括号写成普通段落。",
                _excerpt(stripped),
            ))

        if has_inline_weak_note(raw):
            issues.append(Issue(
                idx, ERROR, "inline_weak_note",
                "`[弱注]` 只能作为块级标记使用，不支持句中写法或 `[弱注: …]`",
                "`[弱注]` 是块级装置：另起一行写 `[弱注] 补充说明`，或接在句末标点之后；"
                "句中的补充请改成括号 / 破折号，或删去。PDF 会因此跳过。",
                _excerpt(stripped),
            ))

        # Per-formula checks.
        for offset, body in _iter_inline_math(probe):
            line_no = idx
            body_stripped = body.strip()

            if is_table_row and _BARE_PIPE_RE.search(body):
                issues.append(Issue(
                    line_no, ERROR, "table_bare_pipe",
                    "表格单元格内的公式出现裸竖线 `|`，会把该列截断",
                    "绝对值/模一律写 `\\lvert ... \\rvert`。",
                    _excerpt(stripped),
                ))

            if _FRAC_NO_BRACE_RE.search(body_stripped):
                issues.append(Issue(
                    line_no, ERROR, "frac_no_brace",
                    "分式的分子未用花括号",
                    "写成 `\\frac{分子}{分母}`，不要写 `\\frac12`。",
                    _excerpt(stripped),
                ))
            elif _FRAC_DENOM_NO_BRACE_RE.search(body_stripped):
                issues.append(Issue(
                    line_no, ERROR, "frac_no_brace",
                    "分式的分母未用花括号",
                    "写成 `\\frac{分子}{分母}`，不要写 `\\frac{1}2`。",
                    _excerpt(stripped),
                ))

            if _DFRAC_RE.search(body_stripped):
                issues.append(Issue(
                    line_no, WARN, "dfrac_used",
                    "使用了 `\\dfrac`",
                    "行内与独立公式统一用 `\\frac`；行内 `\\dfrac` 会被放大、行距失控。",
                    _excerpt(stripped),
                ))

            for command in unmapped_latex_commands(body_stripped):
                issues.append(Issue(
                    line_no, WARN, "latex_unmapped",
                    f"公式里的 `{command}` 没有 Typst 对应写法",
                    "换成等价写法或删掉；自动排版的 PDF 会因为它整份编译失败"
                    "（Markdown 本身不受影响）。",
                    _excerpt(stripped),
                ))

            for text_match in _TEXT_CMD_RE.finditer(body_stripped):
                if _CJK_RE.search(text_match.group(1)):
                    issues.append(Issue(
                        line_no, WARN, "text_cjk",
                        "`\\text{}` 里放了中文",
                        "中文说明写到公式外面，避免不同渲染器的字体回退差异。",
                        _excerpt(stripped),
                    ))
                    break

            imag_probe = _IMAG_CMD_RE.sub(" ", body_stripped)
            if _BARE_IMAG_RE.search(imag_probe) and _complex_context(imag_probe, stripped):
                issues.append(Issue(
                    line_no, WARN, "bare_imaginary_unit",
                    "虚数单位写成了裸 `i`",
                    "统一写 `\\mathrm{i}`，避免与变量名混淆。",
                    _excerpt(stripped),
                ))

        # Unbalanced inline math on this line.
        if probe.count("$") % 2 == 1:
            issues.append(Issue(
                idx, ERROR, "inline_math_unclosed",
                "行内公式的 `$` 没有成对闭合",
                "检查这一行的 `$` 数量是否为偶数。",
                _excerpt(stripped),
            ))

        # Collapsible blocks must span multiple lines. Tags mentioned inside
        # inline code spans are documentation, not real markup.
        if "<details>" in probe and "</details>" in probe:
            issues.append(Issue(
                idx, ERROR, "details_single_line",
                "`<details>` 与 `</details>` 写在同一行",
                "折叠块必须写成多行形式，否则块内的 Markdown 与公式都不会渲染。",
                _excerpt(stripped),
            ))
        elif "</summary>" in probe and probe.split("</summary>", 1)[1].strip():
            issues.append(Issue(
                idx, ERROR, "summary_inline_content",
                "`<summary>` 后面同一行还有正文",
                "`<summary>` 与正文之间留一个空行，正文才会作为 Markdown 解析。",
                _excerpt(stripped),
            ))

    if in_display:
        issues.append(Issue(
            display_start, ERROR, "display_unclosed",
            "块级公式 `$$` 没有闭合",
            "补上结束用的 `$$` 独占行。",
            "",
        ))

    return issues


def _group_by_code(issues: List[Issue]) -> List[List[Issue]]:
    """Group findings by ``code``, errors first, each group in line order."""
    groups = {}
    for issue in issues:
        groups.setdefault(issue.code, []).append(issue)
    ordered = sorted(
        groups.values(),
        key=lambda group: (0 if group[0].level == ERROR else 1, group[0].line),
    )
    return ordered


def _format_line_numbers(lines: List[int], limit: int) -> str:
    """``L108, L112, L119（共 59 处，其余 56 处已省略）`` — bounded line list."""
    if limit <= 0:
        return f"共 {len(lines)} 处"
    shown = lines[:limit]
    text = ", ".join(f"L{line}" for line in shown)
    if len(lines) > len(shown):
        text += f"（共 {len(lines)} 处，其余 {len(lines) - len(shown)} 处已省略）"
    else:
        text += f"（共 {len(lines)} 处）"
    return text


def format_report(path: str, issues: List[Issue], max_samples: int = 3) -> str:
    """Render the findings as the text the agent reads back.

    Findings are grouped by ``code``: a long note with 59 un-isolated ``$$``
    blocks used to repeat the same 问题 / 修法 / 原文 triple 59 times, which
    burned a large slice of the agent's context on pure noise. One block per
    code, with a bounded list of line numbers, carries the same information —
    and ``fix=true`` can still repair every one of them.

    ``max_samples`` bounds how many line numbers are listed per group
    (``0`` = count only). :func:`check_markdown` still returns the full list,
    so programmatic callers lose nothing.
    """
    errors = [i for i in issues if i.level == ERROR]
    warns = [i for i in issues if i.level == WARN]
    groups = _group_by_code(issues)

    header = f"错误 {len(errors)} | 警告 {len(warns)}"
    if issues:
        header += f" | 涉及 {len(groups)} 类问题"

    lines = [
        f"=== 讲义渲染规范检查 ({path}) ===",
        header,
        "",
    ]

    if not issues:
        lines.append("结论: 通过 —— 未发现问题。")
        return "\n".join(lines)

    for group in groups:
        first = group[0]
        tag = "错误" if first.level == ERROR else "警告"
        count = f" × {len(group)}" if len(group) > 1 else ""
        lines.append(f"[{tag}] {first.code}{count}")
        lines.append(f"  问题: {first.message}")
        lines.append(f"  修法: {first.hint}")
        lines.append(f"  位置: {_format_line_numbers([i.line for i in group], max_samples)}")
        samples = [i for i in group if i.excerpt][:max_samples]
        for sample in samples:
            lines.append(f"  示例: L{sample.line} · {sample.excerpt}")
        lines.append("")

    if errors:
        lines.append("结论: 不通过 —— 存在会破坏渲染的错误，请修正后重新检查。")
        lines.append(
            "提示: 若多项错误属于可机械修复的类型，可直接用 fix=true 回写后重新检查。"
        )
    else:
        lines.append("结论: 通过渲染检查（仅有规范性警告）。")
    return "\n".join(lines)


# --------------------------------------------------------------------- autofix

_FRAC_PLAIN_RE = re.compile(r"\\frac\s*([A-Za-z0-9])\s*([A-Za-z0-9])")
_FRAC_NUM_ONLY_RE = re.compile(r"\\frac\s*([A-Za-z0-9])\s*(\{[^{}]*\})")
_FRAC_DEN_ONLY_RE = re.compile(r"\\frac\s*(\{[^{}]*\})\s*([A-Za-z0-9])")
_PAIRED_PIPE_RE = re.compile(r"\|([^|\\\n]+)\|")
_SINGLE_LINE_DETAILS_RE = re.compile(
    r"^(\s*)<details>\s*<summary>(.*?)</summary>(.*?)</details>\s*$"
)


def _fix_fracs(text: str) -> tuple:
    text, n1 = _FRAC_PLAIN_RE.subn(r"\\frac{\1}{\2}", text)
    text, n2 = _FRAC_NUM_ONLY_RE.subn(r"\\frac{\1}{\2}", text)
    text, n3 = _FRAC_DEN_ONLY_RE.subn(r"\\frac{\1}{\2}", text)
    return text, n1 + n2 + n3


def _fix_table_pipes_segment(line: str) -> tuple:
    """Turn ``|x|`` into ``\\lvert x\\rvert`` inside table-cell formulas."""
    changed = False

    def replace(match):
        nonlocal changed
        body = match.group(1)
        new_body, count = _PAIRED_PIPE_RE.subn(
            # The space after \lvert is mandatory: "\lverty" would be read as a
            # single undefined control sequence.
            lambda m: "\\lvert " + m.group(1).strip() + "\\rvert", body
        )
        if count:
            changed = True
        return "$" + new_body + "$"

    new_line = _INLINE_MATH_RE.sub(replace, line)
    return new_line, 1 if changed else 0


def _fix_table_pipes(line: str) -> tuple:
    """Fix table-cell pipes, skipping inline-code spans."""
    return _apply_outside_code(line, _fix_table_pipes_segment)


def _normalize_math(text: str) -> tuple:
    """``\\dfrac`` -> ``\\frac`` and ``\\frac12`` -> ``\\frac{1}{2}``.

    Inline-code spans are left alone: a note that shows ``\\frac12`` in backticks
    documents the wrong form on purpose, so rewriting it would turn the
    documentation into the finished form and hide the mistake.
    """

    def _segment(segment: str) -> tuple:
        count = 0
        if "\\dfrac" in segment:
            count += segment.count("\\dfrac")
            segment = segment.replace("\\dfrac", "\\frac")
        segment, frac_count = _fix_fracs(segment)
        return segment, count + frac_count

    return _apply_outside_code(text, _segment)


def _apply_outside_code(line: str, func) -> tuple:
    """Apply ``func`` to the parts of *line* outside inline-code spans.

    Backtick code spans are documentation about the rules, not formulas that
    obey them: a note saying ``frac12`` is wrong must keep saying so after an
    autofix. A span is delimited by a *run* of backticks, the way Markdown reads
    it, so ```frac12``` and ``a ` b`` stay intact. Returns
    ``(new_line, number_of_changes)``.
    """
    out = []
    changes = 0
    pos = 0
    in_code = False
    fence = 0
    idx = 0
    length = len(line)
    while idx < length:
        if line[idx] != "`":
            idx += 1
            continue
        run_end = idx
        while run_end < length and line[run_end] == "`":
            run_end += 1
        run = run_end - idx
        if not in_code:
            piece, count = func(line[pos:idx])
            out.append(piece)
            changes += count
            out.append(line[idx:run_end])
            in_code, fence, pos = True, run, run_end
        elif run == fence:
            out.append(line[pos:run_end])
            pos = run_end
            in_code, fence = False, 0
        idx = run_end
    if in_code:
        # Unclosed backtick: the rest is code, never rewrite it.
        out.append(line[pos:])
    else:
        piece, count = func(line[pos:])
        out.append(piece)
        changes += count
    return "".join(out), changes


#: Host-configurable backup directory. Empty = the default below.
BACKUP_DIR_ENV = "ZJU_BACKUP_DIR"

#: Default backup root, under the system temp directory.
_BACKUP_DIRNAME = "zju-lecture-backups"


def backup_directory() -> str:
    """Directory that receives pre-autofix backups.

    Backups used to land next to the note as ``<note>.md.bak``. Lectures live
    in the workspace root, so every ``fix=true`` added an untracked file to
    ``git status`` — noise the user never asked for. The default is now the
    system temp directory (returned as an absolute path in the report), and
    ``ZJU_BACKUP_DIR`` lets a host point it at a directory of its own.
    """
    override = os.environ.get(BACKUP_DIR_ENV, "").strip()
    directory = (
        os.path.abspath(os.path.expanduser(override))
        if override
        else os.path.join(tempfile.gettempdir(), _BACKUP_DIRNAME)
    )
    # 讲义原文的副本只给当前系统用户看：目录必须是 0700，而不是继承 umask。
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        os.chmod(directory, 0o700)
    except OSError:
        pass
    return directory


def _unique_backup_path(directory: str, source: str) -> str:
    """Predictable names let another local user pre-create/read the backup."""
    stem = os.path.splitext(os.path.basename(source))[0] or "note"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return os.path.join(directory, f"{stem}.{stamp}.{secrets.token_hex(4)}.bak")


def write_atomic(path: str, text: str) -> None:
    """Atomically replace ``path`` with ``text`` (UTF-8, LF newlines).

    The bytes go to a temporary file in the same directory and are renamed
    over the target, so a crash mid-write can never leave a half-written note.
    """
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".zju-note-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def write_with_backup(path: str, text: str, backup_dir: str = None) -> str:
    """Back ``path`` up, then atomically replace it. Returns the backup path.

    The backup is written before the replace, so a failed write never leaves
    the user without their original note. Raises ``OSError`` on failure; at
    that point the original file is still intact.

    ``backup_dir`` (or ``ZJU_BACKUP_DIR``) selects the destination; when it
    cannot be created the backup falls back to ``<path>.bak`` so the data is
    never silently unprotected.

    Symbolic links are refused before anything is copied: ``copyfile`` and a
    plain ``open`` would follow them and let a pre-planted link redirect the
    write outside the workspace.
    """
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            raise OSError(f"拒绝写入符号链接: {path}")
    except FileNotFoundError:
        pass

    directory = os.path.abspath(os.path.expanduser(backup_dir)) if backup_dir else backup_directory()
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        os.chmod(directory, 0o700)
        backup = _unique_backup_path(directory, path)
    except OSError:
        backup = path + ".bak"
    if os.path.islink(backup):
        raise OSError(f"拒绝写入符号链接备份: {backup}")
    shutil.copyfile(path, backup)
    try:
        os.chmod(backup, 0o600)
    except OSError:
        pass
    write_atomic(path, text)
    return backup


def _isolate_display_blocks(lines: List[str]) -> tuple:
    """Give every multi-line ``$$`` block a blank line before and after it.

    ``check_markdown`` flags a ``$$`` block glued to prose, but the autofix
    could not repair it — a long note that missed the blank lines produced
    dozens of errors that were reported and never fixed. The rewrite is purely
    mechanical: insert one blank line, change no formula.

    Three details make it safe:

    * the open and the close marker are told apart by ``inside``: putting a
      blank line around *every* ``$$`` line would punch holes into the formula
      body;
    * fenced code blocks are skipped, so a document that *demonstrates* the
      rule keeps its example intact;
    * the indentation of the ``$$`` lines is left exactly as written, so a
      display block inside a list item stays inside that list.

    Returns ``(new_lines, number_of_inserted_blank_lines)``.
    """
    out: List[str] = []
    inside = False
    pending_blank = False
    fixed = 0

    def settle() -> None:
        nonlocal pending_blank
        if pending_blank:
            out.append("")
            pending_blank = False

    for line, is_code in zip(lines, fenced_line_flags(lines)):
        stripped = line.strip()
        if is_code:
            if pending_blank:
                pending_blank = False
                out.append("")
            out.append(line)
            continue

        if stripped == "$$":
            if not inside:
                if out and out[-1].strip() != "":
                    out.append("")
                    fixed += 1
                out.append(line)
                inside = True
            else:
                out.append(line)
                inside = False
                pending_blank = True
            continue

        if stripped == "":
            pending_blank = False
            out.append(line)
            continue

        settle()
        out.append(line)

    return out, fixed


def fix_markdown(text: str) -> tuple:
    """Apply the mechanical fixes and return ``(new_text, applied_notes)``.

    Only unambiguous, semantics-preserving rewrites are applied. Anything that
    needs a human decision (an unpaired pipe, a bare imaginary unit, a ``\\text{}``
    block holding Chinese) is left alone and stays reported by ``check_markdown``.
    """
    applied = []
    lines = text.split("\n")

    out = []
    display_fixed = 0
    math_fixed = 0
    pipe_fixed = 0
    details_fixed = 0

    for line, is_code in zip(lines, fenced_line_flags(lines)):
        stripped = line.strip()
        if is_code:
            out.append(line)
            continue

        # Single-line ``<details>`` block -> multi-line form.
        details_match = _SINGLE_LINE_DETAILS_RE.match(line)
        if details_match:
            indent = details_match.group(1)
            summary = details_match.group(2).strip()
            content = details_match.group(3).strip()
            out.append(f"{indent}<details>")
            out.append(f"{indent}<summary>{summary}</summary>")
            out.append("")
            out.append(f"{indent}{content}" if content else "")
            out.append("")
            out.append(f"{indent}</details>")
            details_fixed += 1
            continue

        # Single-line ``$$ ... $$`` -> an isolated three-line block.
        display_match = re.match(r"^(\s*)\$\$(.+)\$\$\s*$", line)
        if display_match and "`" not in line:
            indent = display_match.group(1)
            body, count = _normalize_math(display_match.group(2).strip())
            math_fixed += count
            out.append(indent + "$$")
            out.append(body)
            out.append(indent + "$$")
            display_fixed += 1
            continue

        # ``\dfrac`` -> ``\frac``; ``\frac12`` -> ``\frac{1}{2}``.
        # Inline-code spans are left alone: they document the rule, they do not
        # violate it. The skip lives inside ``_normalize_math`` so every caller
        # gets it.
        line, count = _normalize_math(line)
        math_fixed += count

        # Bare pipes inside table-cell formulas.
        if line.lstrip().startswith("|"):
            line, changed = _fix_table_pipes(line)
            if changed:
                pipe_fixed += 1

        out.append(line)

    out, isolated_fixed = _isolate_display_blocks(out)
    new_text = "\n".join(out)

    if display_fixed:
        applied.append(f"拆分 {display_fixed} 处单行 $$ 公式块为独占三行")
    if isolated_fixed:
        applied.append(f"为 {isolated_fixed} 处块级公式补全前后空行")
    if math_fixed:
        applied.append(f"统一 {math_fixed} 处分式写法（\\dfrac -> \\frac、\\frac 补花括号）")
    if pipe_fixed:
        applied.append(f"将 {pipe_fixed} 处表格公式内的裸竖线改为 \\lvert ... \\rvert")
    if details_fixed:
        applied.append(f"将 {details_fixed} 处单行 <details> 折叠块改为多行形式")

    return new_text, applied

