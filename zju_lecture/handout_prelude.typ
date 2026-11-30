// ─────────────────────────────────────────────────────────────
// 讲义阅读版 PDF 的自包含模板（不依赖 Typst Universe 包）。
//
// 单一来源：zju_lecture/handout_prelude.typ
// 由 zju_lecture/handout.py 读入并内联进 main.typ。
//
// 视觉语言与 scholia 填空笔记同一套（见 format-spec.md）：
//   蓝 = 结论（定理 / 边注的 ?）· 青绿 = 定义 · 琥珀 = 例子 / 练习
//   灰 = 次要（页码 / 边注）· 近黑 = 正文
// 正文是主角：淡彩块只为「需要被编号、被回指」的内容而存在。
//
// 为什么不用 @preview/scholia：讲义 PDF 是默认链路，第一次编译就去
// Typst 包注册表拉依赖，会把「本地排版」变成一次网络请求；这里用
// 标准 Typst 排版，离线也能编译，也不引入额外的第三方包与字体表。
// ─────────────────────────────────────────────────────────────

// ── 1. 配色 ──
// 单一来源是 prelude.typ 的 `#let soft-palette`（见 format-spec.md §5）；
// 这一块由 `python tools/sync_palette.py` 生成，不要手改：
// 改配色只改 prelude.typ，再跑同步脚本（--check 会在测试里守住三处一致）。
// 深色主题由上游 scholia 自带，这本模板只做浅色阅读版。
#let palette = (
  bg: rgb("#FDFDFB"),       // 纸白：页面底色
  ink: rgb("#1A1A1C"),      // 正文
  muted: rgb("#6F7683"),    // 页码 / 边注 / aside
  hairline: rgb("#DBDFE6"), // 分隔线 / 书写位横线
  thm: rgb("#33609B"),      // 蓝 · 结论族
  def: rgb("#20705F"),      // 青绿 · 定义族
  eg: rgb("#8F6218"),       // 琥珀 · 例子族
  warn: rgb("#6350A8"),     // 紫 · 易错（项目扩展）
  rule: rgb("#93A6C4"),     // 标题下横线
  fillin: rgb("#8E97A3"),   // 填空线
)

// 淡彩底：把强调色朝纸白混 9%。
#let tint(base, strength: 9%) = color.mix((base, strength), (palette.bg, 100% - strength))

// ── 2. 字体：默认可再分发 ──
// 上游 scholia 的 heading / sans / mono 首选 Optima / Avenir Next / Menlo 是
// 商业专有字体；Typst 会把命中的字体子集内嵌进 PDF，那份 PDF 就不适合再分发。
// 所以这里默认用 SIL OFL 的 STIX Two，再退到 Typst 运行时内嵌的 Libertinus /
// sans 角色（直觉块、方框标签、边注）用 Noto Sans / Liberation / DejaVu + Noto Sans SC：
// New Computer Modern / DejaVu —— 任何机器都出字，且产物可以对外分享。
//
// 中文第一顺位是插件自带的 **Notes Kai SC**（LXGW WenKai 的 GB2312 子集，
// OFL，见 zju_lecture/fonts/FONT-NOTICE.md）：参考图的楷体观感在任何机器上
// 都能复现；第二顺位 Notes Serif SC（Noto Serif SC 子集）提供宋体兜底。
// 生僻字不在子集里时，Typst 会继续往后回退到 Noto Serif SC / Source Han
// Serif SC（皆 OFL）；再往后没有系统商业字体，宁可缺字也不把 SimSun /
// Microsoft YaHei 的子集嵌进可分发的 PDF。
#let fonts = (
  body: (
    "STIX Two Text", "Libertinus Serif",
    "Notes Kai SC", "Notes Serif SC",
    "Noto Serif SC", "Source Han Serif SC",
  ),
  heading: (
    "STIX Two Text", "Libertinus Serif",
    "Notes Kai SC", "Notes Serif SC",
    "Noto Serif SC", "Source Han Serif SC",
  ),
  sans: (
    "Noto Sans", "Liberation Sans", "DejaVu Sans",
    "Notes Kai SC", "Notes Serif SC", "Noto Serif SC", "Source Han Serif SC",
  ),
  mono: ("DejaVu Sans Mono", "Notes Kai SC", "Notes Serif SC"),
)
// #let fonts = (
//   body: ("STIX Two Text", "Libertinus Serif", "Noto Serif SC", "Songti SC", "SimSun"),
//   heading: ("Optima", "Libertinus Serif", "Noto Serif SC", "Songti SC", "SimSun"),
//   sans: ("Avenir Next", "Libertinus Serif", "Noto Sans SC", "Microsoft YaHei"),
//   mono: ("Menlo", "DejaVu Sans Mono"),
// )

// ── 3. 版面：右侧留出 3.9cm 的边注栏（左 2.4 / 右 3.9 / 上 2.0 / 下 2.3）──
#set page(
  paper: "a4",
  margin: (left: 2.4cm, right: 3.9cm, top: 2.0cm, bottom: 2.3cm),
  // 纸白而不是纯白：与 palette.bg 一致，淡彩色块也朝这个底色混。
  fill: palette.bg,
  footer: context align(right, text(font: fonts.sans, size: 0.8em, fill: palette.muted)[
    #counter(page).display()
  ]),
)

#set text(font: fonts.body, size: 11pt, lang: "zh", fill: palette.ink)
#show math.equation: set text(font: ("STIX Two Math", "New Computer Modern Math"))

// 中文正文：段首缩进由渲染器写 #h(2em)（与位置无关），这里只负责
// 行距、段距、列表与标题。段间距略大于行间距。
#set par(
  justify: false,
  leading: 0.72em,
  spacing: 0.95em,
  first-line-indent: 0pt,
)
// 块级公式的上下间距**显式**给出，不跟随 par.spacing（否则一压段距就重叠）。
// 长公式防溢出（不改正常公式）：
//   1. 未超容器宽度 → 原样居中输出；
//   2. 轻度超宽（≥ 80%）→ 等比微缩保持单行；
//   3. 明显超宽（< 80%）→ 尝试在顶层关系/二元运算符或逗号处自动折行（短左端对齐到 =），
//      折行后若仍超宽或不可拆分（矩阵 / cases / 宽分式），再等比缩放至容器宽度内，避免出框/跑出页边。
#let _eq-align = $&$.body
#let _eq-op-before = (
  "[=]", "[+]", "[−]", "[-]", "[≈]", "[≤]", "[≥]", "[≠]",
  "[⇒]", "[⇔]", "[→]", "[↦]",
)
#let _eq-op-after = ("[,]", "[;]")
#let _eq-open-delims = ("[(]", "[[]", "[{]", "[⟨]")
#let _eq-close-delims = ("[)]", "[]]", "[}]", "[⟩]")
#let _eq-is-space(ch) = ch == [ ] or ch.func() == h

#let _eq-trim(items) = {
  let out = items
  while out.len() > 0 and _eq-is-space(out.first()) { out = out.slice(1) }
  while out.len() > 0 and _eq-is-space(out.last()) { out = out.slice(0, out.len() - 1) }
  out
}

#let _eq-split-chunks(children) = {
  let chunks = ()
  let cur = ()
  let depth = 0
  for ch in children {
    let r = repr(ch)
    if r in _eq-open-delims {
      depth += 1
      cur.push(ch)
    } else if r in _eq-close-delims {
      if depth > 0 { depth -= 1 }
      cur.push(ch)
    } else if depth == 0 and r in _eq-op-before and cur.len() > 0 {
      let head = _eq-trim(cur)
      if head.len() > 0 {
        chunks.push(head)
        cur = (ch,)
      } else {
        cur.push(ch)
      }
    } else if depth == 0 and r in _eq-op-after {
      cur.push(ch)
      let head = _eq-trim(cur)
      if head.len() > 0 { chunks.push(head) }
      cur = ()
    } else {
      cur.push(ch)
    }
  }
  let tail = _eq-trim(cur)
  if tail.len() > 0 { chunks.push(tail) }
  chunks
}

#let _eq-wrap-lines(it, max-w) = {
  if it.body.func() != [].func() { return none }
  let children = it.body.at("children", default: ())
  if children.len() == 0 { return none }
  for ch in children {
    let f = ch.func()
    if ch == linebreak() or repr(ch) == "align-point()" or f == math.cases or f == math.mat {
      return none
    }
  }
  let chunks = _eq-split-chunks(children)
  if chunks.len() <= 1 { return none }

  let lines = ()
  let cur = chunks.at(0)
  for idx in range(1, chunks.len()) {
    let chunk = chunks.at(idx)
    let cand = cur + ([ ],) + chunk
    let probe = [#math.equation(block: true, cand.join()) <_zju_eq_fitted>]
    if measure(probe).width <= max-w {
      cur = cand
    } else {
      lines.push(cur)
      cur = chunk
    }
  }
  lines.push(cur)
  if lines.len() <= 1 { return none }

  let first = lines.at(0)
  let eq-pos = none
  for i in range(first.len()) {
    if repr(first.at(i)) in ("[=]", "[≈]", "[≤]", "[≥]", "[≠]") {
      eq-pos = i
      break
    }
  }
  let can-align = false
  if eq-pos != none and eq-pos > 0 and eq-pos < first.len() - 1 {
    let lhs-probe = [#math.equation(block: true, first.slice(0, eq-pos).join()) <_zju_eq_fitted>]
    if measure(lhs-probe).width <= max-w * 0.40 {
      can-align = true
    }
  }

  let formatted = if can-align {
    let lhs = first.slice(0, eq-pos).join()
    let rel = first.at(eq-pos)
    let rhs = _eq-trim(first.slice(eq-pos + 1)).join()
    let out = (lhs + [ ] + _eq-align + rel + [ ] + rhs,)
    for idx in range(1, lines.len()) {
      let ln = _eq-trim(lines.at(idx))
      if repr(ln.at(0)) in ("[=]", "[≈]", "[≤]", "[≥]", "[≠]") {
        out.push(_eq-align + "" + ln.join())
      } else {
        out.push(_eq-align + math.quad + "" + ln.join())
      }
    }
    out
  } else {
    let out = (first.join(),)
    for idx in range(1, lines.len()) {
      let ln = _eq-trim(lines.at(idx))
      if repr(ln.at(0)) in _eq-op-before {
        out.push("" + ln.join())
      } else {
        out.push(ln.join())
      }
    }
    out
  }
  [#math.equation(block: true, numbering: it.numbering, formatted.join(linebreak())) <_zju_eq_fitted>]
}

#let fit-block-equation(it, spacing: 1.6em) = {
  if it.at("label", default: none) == <_zju_eq_fitted> {
    it
  } else {
    block(above: spacing, below: spacing, width: 100%, layout(size => context {
      let eq-w = measure(it).width
      if eq-w <= size.width {
        align(center, it)
      } else {
        let ratio = size.width / eq-w
        let target = if ratio < 0.80 {
          let wrapped = _eq-wrap-lines(it, size.width * 0.96)
          if wrapped != none { wrapped } else { it }
        } else {
          it
        }
        let tw = measure(target).width
        let rendered = if tw > size.width {
          scale(calc.max(1%, (size.width - 1pt) / tw * 100%), reflow: true, target)
        } else {
          target
        }
        align(center, [#rendered <_zju_eq_fitted>])
      }
    }))
  }
}

#show math.equation.where(block: true): set block(above: 1.6em, below: 1.6em)
#show math.equation.where(block: true): fit-block-equation
// 方程组（cases）分支间距：默认 0.2em 会让带分式的相邻两行贴在一起。
#set math.cases(gap: 0.6em)

// 行内公式的上下留白。Typst 的行内数学盒子高度是固定值（11pt 下约 0.68em，
// 与内容无关）：分式的分子/分母、根式、大算子的上下限会溢出盒子、压到邻行
// （实测带 \frac 的行，墨迹比行盒低约 7pt，与下一行重叠 1–4pt）。这里给每个
// 行内公式补一点，渲染器再对「结构上会撑高」的公式补下留白（见
// typography-spec.md §3.2；两处数值由 tests/test_typography_unified.py 绑定）。
#show math.equation.where(block: false): it => box(
  inset: (top: 0.12em, bottom: 0.10em),
  it,
)

// 列表：序号之间留出呼吸。0.3em 实测太挤（相邻条目几乎粘在一起），
// 0.7em 介于「紧凑」与段间距 0.95em 之间；`+` 有序列表用同一组参数。
#set list(indent: 1.5em, spacing: 0.7em)
#set enum(indent: 1.5em, spacing: 0.7em)
#set heading(numbering: "1.1")

// ── 4. 标题：编号灰蓝 + 标题蓝，一级标题下一条细横线（参考图的样式）──
// 标题后的间距比 2.2.1 略大：小节标题与正文之间留出呼吸，
// 读者一眼能看出「新的一节从这里开始」（规范见 typography-spec.md §2）。
#show heading: set text(font: fonts.heading)
#show heading.where(level: 1): it => block(width: 100%, above: 24pt, below: 12pt)[
  #text(size: 15pt, weight: "bold", fill: palette.muted)[#counter(heading).display()]
  #h(0.7em)
  #text(size: 15pt, weight: "bold", fill: palette.thm)[#it.body]
  #v(1pt)
  #line(length: 100%, stroke: 1.1pt + palette.rule)
]
#show heading.where(level: 2): it => block(above: 22pt, below: 0.85em)[
  #text(size: 12.5pt, weight: "bold", fill: palette.def)[#counter(heading).display() #it.body]
]
#show heading.where(level: 3): it => block(above: 9pt, below: 0.65em)[
  #text(size: 11.5pt, weight: "bold", fill: palette.thm)[#it.body]
]

// ── 5. 装置：直觉 / 定义 / 定理 / 例 / 证明 / 练习 / 边注 ──
// 框只给「需要编号、会被回指」的内容；其余用 accent / warn / aside。

#let _knot-color(tone) = if tone == "def" {
  palette.def
} else if tone == "eg" {
  palette.eg
} else {
  palette.thm
}

#let knot(label, number, body, title: none, tone: "thm") = block(
  width: 100%,
  breakable: true,
  fill: tint(_knot-color(tone)),
  stroke: (left: 2.2pt + _knot-color(tone)),
  inset: (left: 12pt, right: 11pt, top: 8pt, bottom: 8pt),
  above: 10pt,
  below: 10pt,
  {
    set align(left)
    text(font: fonts.sans, weight: "bold", fill: _knot-color(tone))[#label #number]
    if title != none {
      text(font: fonts.heading, style: "italic", fill: palette.ink)[ (#title)]
    }
    text(font: fonts.sans, weight: "bold", fill: _knot-color(tone))[.]
    h(0.4em)
    body
  },
)

#let theorem(number, body, title: none) = knot("Theorem", number, body, title: title)
#let lemma(number, body, title: none) = knot("Lemma", number, body, title: title)
#let proposition(number, body, title: none) = knot("Proposition", number, body, title: title)
#let corollary(number, body, title: none) = knot("Corollary", number, body, title: title)
#let definition(number, body, title: none) = knot("Definition", number, body, title: title, tone: "def")
#let axiom(number, body, title: none) = knot("Axiom", number, body, title: title, tone: "def")
#let assumption(number, body, title: none) = knot("Assumption", number, body, title: title, tone: "def")
#let notation(number, body, title: none) = knot("Notation", number, body, title: title, tone: "def")
#let example(number, body, title: none) = knot("Example", number, body, title: title, tone: "eg")

// 直觉：去底色·细蓝左竖线轻块（thm），不显示「直觉」前缀。
// 块内正文**不缩进**（与填空笔记一致）：左竖线与左内边距已经把内容与正文分开。
// 带紧随列表时通过 lead 传入首行引导语（蓝字、纯色不描边）；单句/长段直接排正文。
#let note(body, lead: none) = block(
  width: 100%,
  breakable: true,
  stroke: (left: 1.0pt + palette.thm),
  inset: (left: 11pt, right: 6pt, top: 3pt, bottom: 4pt),
  above: 8pt,
  below: 8pt,
  {
    set align(left)
    set text(font: fonts.sans, size: 0.92em, fill: palette.ink)
    set list(indent: 1.0em, spacing: 0.45em)
    set enum(indent: 1.0em, spacing: 0.45em)
    if lead != none {
      block(above: 0pt, below: 0.55em)[
        #text(weight: "bold", fill: palette.thm)[#lead]
      ]
      [#body]
    } else {
      [#body]
    }
  },
)

// 练习：淡琥珀底 + 左侧竖线 + 三行书写位。
#let workspace(n: 3) = {
  v(1pt)
  for _ in range(n) {
    line(length: 100%, stroke: 0.3pt + palette.hairline)
    v(9pt)
  }
}

#let yourturn(body) = block(
  width: 100%,
  breakable: true,
  fill: tint(palette.eg),
  stroke: (left: 2pt + palette.eg),
  inset: (left: 11pt, right: 10pt, top: 7pt, bottom: 8pt),
  above: 9pt,
  below: 9pt,
  {
    set align(left)
    text(font: fonts.sans, weight: "bold", fill: palette.eg)[Your turn.]
    h(0.3em)
    body
    workspace(n: 3)
  },
)

// 自测题：题干复用「例」的琥珀方框；答案排在框外（淡灰左线 + 「答案」标签），
// 题目与答案之间因此有一道清楚的边界。渲染器把 `<details>` 块映射成这两个装置。
#let selftest(number, body) = block(
  width: 100%,
  breakable: true,
  fill: tint(palette.eg),
  stroke: (left: 2pt + palette.eg),
  inset: (left: 11pt, right: 10pt, top: 7pt, bottom: 7pt),
  above: 14pt,
  below: 2pt,
  {
    set align(left)
    text(font: fonts.sans, weight: "bold", size: 0.92em, fill: palette.eg)[自测题 #number]
    h(0.4em)
    body
  },
)

#let answer(label, body) = block(
  width: 100%,
  breakable: true,
  inset: (left: 12pt, right: 10pt),
  stroke: (left: 1.2pt + palette.hairline),
  above: 4pt,
  below: 16pt,
  {
    set align(left)
    text(font: fonts.sans, weight: "bold", size: 0.9em, fill: palette.muted)[#label]
    v(0.25em)
    body
  },
)

// 证明：不套框，只给斜体 Proof. 与行末的 qed 方块。
// qed 用 box(rect(...)) 而不是裸 rect：rect 是块级元素，会另起一行；
// 填空笔记链路的 mark() 也是 box，两条链路的方块才会都落在行末。
#let proof(body) = block(above: 6pt, below: 8pt, {
  text(font: fonts.heading, style: "italic", fill: palette.muted)[Proof.]
  h(0.4em)
  body
  h(1fr)
  box(baseline: 1pt, rect(width: 6pt, height: 6pt, fill: palette.thm, radius: 0.5pt, inset: 0pt))
})

// 旁注：不套框，斜体青绿。
#let remark(body) = block(above: 8pt, below: 8pt, {
  text(font: fonts.heading, style: "italic", fill: palette.def)[Remark.]
  h(0.4em)
  body
})

// 边注：Tufte 式右栏。`box(width: 0pt)` 把锚点固定在正文行内，
// 再用 place 把内容推进右侧留白（dx 由页面宽度与锚点位置算出）。
#let sidenote(body, symbol: none) = box(
  width: 0pt,
  context {
    let anchor = here().position()
    let note-width = 2.6cm
    // 版心右边界 = 21cm - 3.9cm = 17.1cm；边注左边界 = 21 - 2.6 - 0.6 = 17.8cm，
    // 因此边注与版心的实际间距是 0.7cm（不是 0.6cm；0.6cm 是边注到页边的距离）。
    let dx = page.width - anchor.x - note-width - 0.6cm
    place(
      top + left,
      dx: dx,
      box(width: note-width, {
        set align(left)
        set text(font: fonts.sans, size: 0.82em, fill: palette.muted)
        set par(leading: 0.5em, spacing: 0.4em)
        if symbol != none {
          text(fill: palette.thm, weight: "bold")[#symbol]
          h(0.25em)
        }
        body
      }),
    )
  },
)
#let recall(body) = sidenote(body, symbol: [?])

// 速览时间线：无底色无外框，左侧细灰轴线 + 空心圆节点，右侧等宽时间段 + 粗体板块 + 一句话要点。
#let timeline(..items) = {
  let entries = items.pos()
  if entries.len() == 0 {
    return
  }
  let rail-x = 4pt
  let content-left = 15pt
  let inner-left = content-left - rail-x
  let dot-r = 2.6pt
  let halo-r = 4.6pt
  let dot-y = 5.8pt
  let item-gap = 20pt
  let line-w = 1.3pt
  let body-fill = color.mix((palette.ink, 65%), (palette.muted, 35%))
  let axis-stroke = (
    paint: color.mix((palette.muted, 42%), (palette.hairline, 58%)),
    thickness: line-w,
    cap: "round",
    dash: (0pt, 3.6pt),
  )

  block(width: 100%, breakable: true, above: 8pt, below: 12pt, inset: (left: rail-x))[
    #for (idx, item) in entries.enumerate() {
      let is-first = idx == 0
      let is-last = idx == entries.len() - 1
      let has-body = item.at("body", default: none) != none
      block(
        width: 100%,
        breakable: false,
        above: 0pt,
        below: 0pt,
        inset: (left: inner-left, bottom: if is-last { 0pt } else { item-gap }),
        stroke: if is-last { none } else { (left: axis-stroke) },
        {
          set align(left)
          if is-first and not is-last {
            place(
              top + left,
              dx: -inner-left - 1.5pt,
              dy: -0.5pt,
              rect(width: 3pt, height: dot-y + 0.5pt, fill: palette.bg, stroke: none),
            )
          } else if is-last and not is-first {
            place(
              top + left,
              dx: -inner-left,
              dy: 0pt,
              line(start: (0pt, 0pt), end: (0pt, dot-y), stroke: axis-stroke),
            )
          }
          place(
            top + left,
            dx: -inner-left - halo-r,
            dy: dot-y - halo-r,
            circle(radius: halo-r, fill: palette.bg, stroke: none),
          )
          place(
            top + left,
            dx: -inner-left - dot-r,
            dy: dot-y - dot-r,
            circle(radius: dot-r, fill: palette.bg, stroke: 1.0pt + palette.muted),
          )
          block(
            width: 100%,
            above: 0pt,
            below: if has-body { 11pt } else { 0pt },
            {
              set par(leading: 0.65em, spacing: 0.4em)
              text(font: fonts.mono, size: 0.72em, fill: palette.muted)[#("[" + item.time + "]")]
              h(0.55em)
              {
                show regex("[\u{2e80}-\u{9fff}\u{f900}-\u{faff}]"): set text(stroke: 0.32pt + palette.ink)
                text(font: fonts.heading, size: 1.04em, weight: "bold", fill: palette.ink)[#item.title]
              }
            },
          )
          if has-body {
            block(width: 100%, above: 0pt, below: 0pt, {
              set par(leading: 0.65em, spacing: 0.4em)
              text(size: 0.92em, fill: body-fill)[#item.body]
            })
          }
        },
      )
    }
  ]
}

// ── 6. 行内强调与辅助 ──
#let accent(body) = text(weight: "bold", fill: palette.thm)[#body]
#let warn(body) = text(weight: "bold", fill: palette.warn)[#body]
#let aside(body) = text(size: 0.9em, fill: palette.muted)[#body]
// 重点：蓝色文字段落（不是方框）。用于 `> [!IMPORTANT]`：块级容器只提供
// 段距与首行缩进，没有底色 / 竖线，读起来仍是正文。
#let keypoint(body) = block(
  width: 100%,
  above: 6pt,
  below: 6pt,
  {
    set text(fill: palette.thm)
    h(2em)
    body
  },
)
#let gap(hint) = text(font: fonts.sans, size: 0.92em, fill: palette.eg)[[ fill in: #hint ]]
#let fillin(width: 2.2cm) = box(
  width: width,
  height: 0.9em,
  stroke: (bottom: 0.6pt + palette.fillin),
)
#let divider = block(width: 100%, above: 0.6em, below: 0.6em)[
  #line(length: 100%, stroke: 0.4pt + palette.hairline)
]

// ── 7. 代码 / 表格 / 图 / 链接 ──
#show raw.where(block: true): it => block(
  width: 100%,
  inset: 9pt,
  radius: 3pt,
  fill: rgb("#F6F7F9"),
  stroke: 0.4pt + palette.hairline,
  text(font: fonts.mono, size: 9pt)[#it],
)
#show raw.where(block: false): set text(font: fonts.mono, size: 0.9em)

#set table(inset: (x: 8pt, y: 5pt), stroke: none, align: left)
#show table: set text(size: 10pt)
#show table.cell.where(y: 0): set text(weight: "bold")

#show figure: set block(above: 8pt, below: 8pt)
#show figure.caption: set text(size: 9pt, fill: palette.muted)
#show link: set text(fill: palette.thm)

#show outline.entry: set text(size: 10.5pt)
#show outline.entry.where(level: 1): set block(above: 0.6em)

// ── 8. 封面 / 目录 ──
// 封面：独立页、无页码，排完把页码重置为 1（正文第一页从 1 开始）。
#let cover(title, subtitle: none, author: none, date: none, kicker: none) = {
  // 封面用左右对称的版心，才能在物理页面上真正居中（正文版心右侧留了边注栏）。
  page(footer: none, margin: (left: 2.5cm, right: 2.5cm, top: 2cm, bottom: 2.3cm))[
    #v(1fr)
    #align(center)[
      #if kicker != none {
        text(font: fonts.heading, size: 10pt, tracking: 3pt, fill: palette.muted)[#upper(kicker)]
        v(0.9cm)
      }
      #text(font: fonts.heading, weight: "bold", size: 30pt, tracking: 1.5pt, fill: palette.thm)[#title]
      #v(0.5cm)
      #line(length: 32%, stroke: 1pt + palette.rule)
      #if subtitle != none {
        v(0.5cm)
        text(font: fonts.sans, size: 13pt, fill: palette.muted)[#subtitle]
      }
    ]
    #v(1fr)
    #align(center)[
      #if author != none {
        text(font: fonts.sans, size: 11pt, tracking: 0.5pt, fill: palette.ink)[#author]
      }
      #if date != none {
        v(0.3em)
        text(font: fonts.sans, size: 9pt, tracking: 0.5pt, fill: palette.muted)[#date]
      }
    ]
    #v(1.6cm)
  ]
  counter(page).update(1)
}

// 目录：单独一页、无页码；之后把页码重置为 1，正文从 1 开始。
#let toc(depth: 2) = {
  page(footer: none)[
    #v(0.3cm)
    #text(font: fonts.heading, weight: "bold", size: 18pt, fill: palette.thm)[目录]
    #v(0.8em)
    #line(length: 100%, stroke: 0.8pt + palette.rule)
    #v(0.8em)
    #outline(title: none, depth: depth)
  ]
  counter(page).update(1)
}
