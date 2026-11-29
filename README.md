# 浙大智云课堂讲义插件（ZJU Lecture Agent Plugin）

[![](https://img.shields.io/badge/powered_by-dsh-4D6BFE?style=flat-square&logo=deepseek&logoColor=white)](https://github.com/deepseek-ai/deepseek-harness)

由 [`nzw806/zju-lecture-summerizer-`](https://github.com/nzw806/zju-lecture-summerizer-) 改编的 DeepSeek Harness 原生插件，提供开箱即用的体验。
面向 **DeepSeek Harness（dsh）**，以及任何兼容 mcp 及 skill 的 agent 客户端。

<img width="2288" height="916" alt="image" src="https://github.com/user-attachments/assets/a7c62c79-bb7a-4770-9893-859f75692059" />

## 开始使用

> 向 agent 发送以下提示词即可开始使用。
> ```text
> 帮我给你安装插件 https://github.com/chenqianyu486-sys/dsh-zju-lecture-note ，并在安装完成后给出使用引导。
> ```

- 安装 DeepSeek Harness。
- 进入插件 → 添加插件，填入 npm 包名 `dsh-zju-lecture-note` 或仓库链接 https://github.com/chenqianyu486-sys/dsh-zju-lecture-note 。
- 安装并启用插件。
- 首次使用**不需要配置 Cookie**：字幕被拒时，Agent 会调用 `zju_login` 打开独立登录窗口；你在窗口里正常登录，成功后窗口自动关闭并按系统能力保存登录态。
- 新会话输入 `/zju-lecture-summarizer` 总结课程；`/zju-lecture-summarizer-login` 管理登录；`/zju-lecture-summarizer-help` 排查 401/403 与依赖问题。例：
```text
/zju-lecture-summarizer 帮我总结课程内容 https://classroom.zju.edu.cn/livingroom?course_id=87517&sub_id=1988617&tenant_code=112
```
```text
/zju-lecture-summarizer-help 帮我解决当前无法使用的问题
```

> 把浙大智云课堂（`classroom.zju.edu.cn`）的课程回放，变成一份**能直接复习的讲义**：
> - Agent 生成结构化 Markdown ，并按内置排版器在本机排成易读的 PDF 讲义，单次总结成本约 ￥0.3，耗时约 1.5min 。
> - 字幕先匿名；401/403 时自动使用本机登录态重试一次。仍不可用时插件会打开独立登录窗口，你正常登录即可；登录态加密保存在系统凭据库（Windows DPAPI / macOS 钥匙串 / Linux 密钥环；没有可用凭据库时不落盘），不回显、不进入对话、不保存密码。
> - 核心只用 Python 标准库；PDF 排版所需的 Typst、中文字体与 Typst 包由插件自带或首次使用时自动准备。
> - **非官方工具**：与浙江大学及其「智云课堂」平台无隶属关系，也未获其背书。

## 功能特色

- **一句话出讲义**：给回放链接或 `sub_id`，Agent 抓字幕、写 Markdown、修公式、校验、命名，一次完成。
- **普通课堂与互动式课堂都能用**：支持 `classroom.zju.edu.cn/livingroom?...` 与
  `interactivemeta.cmc.zju.edu.cn/#/replay?...` 两种回放链接；主站失败时自动回退互动式课堂后端。
- **便捷获取登录态**：缺登录态导致 401/403 时自动打开独立登录窗口，登录后保存在本机，无需额外使用开发者工具。
- **装完即用**：缺少 Typst 时首次排版自动准备（可关）；中文字体与 Typst 包随插件分发，填空笔记离线也能编译。
- **自动 PDF**：使用内置脚本在本地排同名 PDF，无需额外 token 花销；PDF 失败不影响 Markdown 讲义。
- **填空式复习**：可选「填空式学习笔记」——基于 Typst scholia 模板排版的填空式学习笔记；配色与段落规范由本项目定义。
- **隐私优先**：常规工具不要求或读取 Cookie 参数，登录态不回显，Cookie/Bearer 输出脱敏；敏感文件拒绝；TLS 永不降级。当前版本仍有已知安全缺口，见 [SECURITY.md](SECURITY.md)。

PDF 渲染效果预览：
<img width="1098" height="1472" alt="image" src="https://github.com/user-attachments/assets/610d5f5d-5dd0-45bb-abfc-924e629132da" />

## 安装

### 1. DeepSeek Harness（dsh）

从 npm 安装（推荐）：

```bash
dsh plugin --profile desktop add dsh-zju-lecture-note
```

或直接从 GitHub 仓库安装（跟随最新提交）：

```bash
dsh plugin --profile desktop add github:chenqianyu486-sys/dsh-zju-lecture-note
```

- `desktop` profile 请用 **dsh 自带的 dsh 命令**（`resources/runtime/cli/bin/dsh.cmd`），
  不要用 npm 全局安装的 `dsh`。
- **装完 / 更新后完全重启 DeepSeek Harness**（不是刷新页面）：设置页的
  「浙大智云课堂讲义」一栏与左栏入口要重启后才会出现。
- 不要只解压 zip 让 dsh 加载；请用 npm 包名、`github:` 或 `file:` 方式安装。

装好后直接说：

> 帮我把这节课整理成讲义：https://classroom.zju.edu.cn/livingroom?course_id=58133&sub_id=123456

### 2. 支持 Agent Plugins 1.0 的通用 agent 客户端

仓库根本身就是一个合法的 Agent Plugins 1.0 包：根 `plugin.json` + 根 `mcp.json` + `skills/`。
把客户端的插件目录指向仓库根（或解包后的 npm 包目录），Skill 与 MCP Server 会被自动发现，
不用手工拼配置。依赖只有 PATH 上的 `node` 与 Python 3.9+。

- **输出路径**：支持 MCP `roots` 的客户端会自动对齐当前工作区；未上报 `roots` 的客户端请在根
  `mcp.json` 的 `env` 里设置 `ZJU_WORKSPACE` 指向笔记目录（工作区边界会拒绝目录外的绝对路径，
  未设置时输出会落进安装目录）。dsh 原生入口不受影响，它按会话工作区传 `ZJU_WORKSPACE`。
- **可选模块**：自动排版 PDF 默认开启（`ZJU_RENDER_PDF=1`），投影截图、填空笔记与登录辅助默认关闭，
  改根 `mcp.json` 的 `env` 按需开关（`ZJU_ENABLE_SLIDES` / `ZJU_ENABLE_STUDY_NOTES` /
  `ZJU_ENABLE_LOGIN_TOOLS` / `ZJU_RENDER_PDF`）。字幕鉴权与 `zju_login` 不受最后一个开关影响。
- **只认裸 MCP 的宿主**：直接抄根 `mcp.json` 的 `mcpServers` 段，把 `./server.mjs` 换成绝对路径即可：

```json
{
  "mcpServers": {
    "zju-lecture": {
      "type": "stdio",
      "command": "node",
      "args": ["/绝对路径/dsh-zju-lecture-note/server.mjs"],
      "timeout": 600000
    }
  }
}
```

### 3. 维护者命令

```bash
# 历史打包脚本的 staged 产物（通用客户端请走上面第 2 节）
python tools/build_plugin.py --install --zip

# 命令行
python -m zju_lecture.cli login "<回放链接>"
python -m zju_lecture.cli courses --days 14 --course 大学物理
python -m zju_lecture.cli parse "<回放链接>"
python -m zju_lecture.cli fetch 123456 --format min -o 字幕.txt
python -m zju_lecture.cli courseware ./课件.pptx
python -m zju_lecture.cli slides "<回放链接>" --download
```

## 怎么用

对 Agent 说一句话就够了：

> 帮我把这节课整理成讲义：<回放链接>，重点讲后半节的样条插值。

> 总结这两周大学物理的课程内容。

> 刚才那份讲义，把第 3 节的公式再推导一遍，并出 3 道自测题。

互动式课堂的回放地址（浏览器地址栏里带 `#/replay?course_id=...&sub_id=...` 的那种）
也可以直接粘贴，不需要手动改成 `classroom.zju.edu.cn` 链接。不给链接时，Agent 可先用 `zju_list_courses` 查个人正式课表与授课日期。

- 讲义默认写在工作区根目录，文件名由 Agent 按「上课日期 + 本节内容」起名
  （`知识总结-2026-10-28-复变函数-保角映射.md`），PDF 同名同目录。
- 同名讲义默认拒绝覆盖，要覆盖请明确说「覆盖」。
- 讲义不进 Git：`.gitignore` 已挡掉任意层级的 `知识总结*.md` 与 `/notes/`。
- 字幕先匿名；401/403 时自动用本机登录态重试一次。多节课汇总时默认每节课独立出讲义，单次最多自动处理 4 节（超出先列清单供筛选）。

### 阅读版 PDF

讲义写完会自动在同目录生成同名 PDF，不需要额外操作。PDF 失败不影响 Markdown，
只少这一份文件；也可以关闭自动排版，只交付 Markdown。需要给旧讲义补 PDF 时，
让 Agent 重新检查并排版即可。

### 填空式学习笔记（可选）

打开「填空式学习笔记」后，可以直接让 Agent 出一版填空笔记：把已完成的讲义变成
一份可动手填写的复习 PDF（另附逐页图片）。它基于 Typst scholia 模板排版；
配色与段落规范由本项目定义。哪里挖空、哪些内容进方框属于内容判断，
插件只负责搬运与排版。

### 投影截图（可选，默认关闭）

打开「抓取投影截图」后，可把课堂投影作为讲义的补充材料（需要浙大登录态）。
投影接口只返回截图，没有文字层或 OCR；需要幻灯片原文请提供原始 `.pptx`。

- **依据投影截图写讲义**：写讲义前抓取并下载一次投影，把幻灯片上的定义、公式、图例与例题
  同字幕对照写进正文；模型看不到本地图片时不会臆造幻灯片文字，只在文末列出截图索引。
- **把截图引用进讲义**：只挑 3–8 张关键页插入 Markdown；不改变「投影是否作为内容来源」。
- 截图索引带**页时间轴**（相对第一页）；模型按字幕关键节点抽查 15–25 页，长 deck 不会逐页通读。
- 两个子开关都关闭时，写讲义前只调用一次清单接口核对页数，不下载、不插图。

「投影讲义」预设会把「抓取投影截图 + 依据投影截图写讲义 + 引用关键页」一起打开，
并保持填空笔记关闭，适合只要阅读版 PDF / Markdown 的课程。

## 设置

设置有两个入口，内容与配置完全一致：

- **设置 → 左侧导航「浙大智云课堂讲义」**；
- **主界面左栏「智云讲义」**，点开在主区域显示同一页。

设置按「核心链路 → 阅读输出 → 环境 → 主动回忆 → 课堂投影 → 登录辅助 → 高级」分组，
并提供四枚预设：**省 Token / 复习模式 / 投影讲义 / 全功能**。预设只是批量写入同一组开关：
点预设和手动把同样的开关拨到同样位置，行为与高亮完全一致；当前配置与某个预设完全吻合时，
该预设会高亮。

| 设置 | 作用 | 默认 |
| :--- | :--- | :--- |
| 自动排版 PDF 讲义 | 写完讲义后自动生成同名 PDF | 开 |
| 自动安装 Typst | 缺少排版引擎时自动准备（约 20 MB） | 开 |
| Typst 可执行文件 | 留空自动查找；填写绝对路径可固定版本 | 留空 |
| Typst 下载镜像 | 自动安装时的 GitHub 镜像前缀 | 留空 |
| 填空式学习笔记 | 额外提供填空笔记 PDF | 关 |
| 抓取 PPT 投影截图 | 获取课堂投影截图（需登录态） | 关 |
| 依据投影截图写讲义 | 把投影内容作为讲义来源，写前抓取并下载一次 | 关 |
| 把截图引用进讲义 | 只挑 3–8 张关键页插入，需先开启投影抓取 | 关 |
| 视频直链与登录态工具 | 额外的登录辅助工具；不影响字幕与一键登录 | 关 |
| Python 解释器 | 留空优先用 dsh 自带 Python；可指定绝对路径 | 留空 |
| 工具超时（毫秒） | 普通工具的超时；PDF / 登录等有更高下限 | 120000 |
| 注册随包 Skill | 关闭后不注册讲义工作流与用户命令，工具仍可用 | 开 |

保存后**立即生效**：插件会重新同步工具、Skill、系统提示词与 Python 子进程，Agent 在下一轮就能读到新配置，不需要重启。
只有首次安装或更新插件本身才需要完全重启 DeepSeek Harness。环境变量与开关分层见
[技术细节](docs/technical.md#3-工具与开关分层)。

## 常见问题

**设置里找不到「浙大智云课堂讲义」一栏？**
完全重启 DeepSeek Harness；刷新页面或只重装插件都不够。

**返回 `PDF 跳过: …`？**
Markdown 已经正常写入，只是 PDF 没排出来。让 Agent 跑一次 `zju_doctor` 查看缺什么；
缺少 Typst 时可让 Agent 安装，或打开设置里的「自动安装 Typst」。

**看不到投影或登录辅助工具？**
它们默认关闭，到设置里打开即可立即生效（Agent 下一轮会读到新工具）；如果刚安装或更新过插件，
仍需完全重启 dsh。一键登录 `zju_login` 始终可用，字幕鉴权也不依赖登录辅助开关。

**打开了投影开关，Agent 还是不抓投影？**
只开「抓取投影截图」时，写讲义前只会调用一次清单接口核对页数，不下载、不读图；
要让它把投影写进讲义，请选「投影讲义」预设（会同时打开「依据投影截图写讲义」），
或手动打开这一项。保存后下一轮生效；刚更新过插件仍需完全重启 dsh。

**只解压 zip 启用报错？**
请用 npm 包名、`github:` 或 `file:` 方式安装，不要直接让 dsh 加载解压目录。

**市场安装报 `connection to github.com timed out after 5000ms`？**
这是安装前的网络连通性检查超时。优先改用上面的 npm 命令安装；必须走 GitHub 源时，
先确认 git 能正常访问 GitHub。

**字幕抓取失败（401/403 / 证书 / 代理）？**
让 Agent 调用 `zju_login`（或输入 `/zju-lecture-summarizer-login`）打开独立登录窗口，
正常登录后会自动重试一次。不要输入开发者工具复制的 Cookie，也不要反复重试。
只有无图形界面的服务器才需要本地 Cookie 文件兜底；证书校验不会降级，
更多说明见 [SECURITY.md](SECURITY.md)。

## 隐私与安全

> **当前安全状态（2026-11-08）**：2026-11-06 安全审查发现的 9 项问题已全部修复，
> 包括多会话工作区隔离、截图重定向/SSRF、工作区外回写、镜像 URL 脱敏、隐私扫描器输出、
> POSIX 临时文件与备份权限、参数白名单、封面注入与资源上限。2.2.8 复核又把登录态改成
> 全平台加密存储（不再有任何明文落盘路径），并补齐扫描器的 `_token` 规则、PDF 原子写与
> typst 子进程环境收敛。逐条修复与边界见 [SECURITY.md](SECURITY.md) 第 7 / 9 / 10 节。

- **登录态不是正常工具参数**：字幕 / 投影 / 视频直链 / 读 Cookie 工具不要求 Cookie；
  登录态只能由 `zju_login`、本地配置或本机 Edge 提供。工具调用入口会拒绝任何
  未在 schema 中声明的字段，不要把凭据粘进工具调用。
- **登录态落盘、不回显**：`zju_login` 只保存 Cookie（不保存账号密码），并且只写平台凭据库——
  Windows DPAPI、macOS 登录钥匙串、Linux 密钥环（Secret Service），都是静态加密；
  没有可用凭据库时**不落盘**，只在本次进程内保留。2.2.7 及更早版本的明文 `session.bin`
  会在升级后首次读取时迁移并删除。`zju_login(clear=true, confirm=true)` 会清除凭据项、
  旧文件与独立浏览器配置。Cookie / Bearer 输出脱敏，镜像 URL 等诊断也会去掉 userinfo 与签名 query。
- **网络边界**：正常请求只到 `classroom.zju.edu.cn`、`interactivemeta.cmc.zju.edu.cn`
  （互动式课堂后端）、`https://*.zju.edu.cn` 与官方图片 CDN 截图主机、Typst 官方下载地址；
  每个课堂请求只允许同 origin 重定向。投影截图的每一跳都校验白名单域、HTTPS 与私网地址，
  白名单外目标不跟随；证书校验不降级。
- **本地文件有边界**：课件 / 讲义工具只接受指定扩展名，拒绝凭据、私钥与浏览器数据；
  所有回写（含 `fix=true` 与填空 `mode=patch`）都限制在工作区内；读取工作区外课件
  必须显式传 `allow_outside_workspace=true`，且结果首行会标注。

完整威胁模型与边界见 [SECURITY.md](SECURITY.md)。

## 许可与致谢

本插件以 MIT 许可证发布，改编自 [`nzw806/zju-lecture-summerizer-`](https://github.com/nzw806/zju-lecture-summerizer-)（MIT），
原项目的版权声明保留在 [LICENSE](LICENSE)。

**PDF 排版的上游模板**（特别感谢）：

- [`@preview/scholia`](https://typst.app/universe/package/scholia) **0.1.0**（MIT，© Eric Yang / 杨星宇，
  仓库 [`Eryc123Y/scholia`](https://github.com/Eryc123Y/scholia)）：填空式学习笔记的排版引擎。
  该包及其依赖已随本仓库分发（vendored），逐包保留上游许可；版本与修改记录见
  [`VENDORED.md`](zju_lecture/typst-packages/VENDORED.md)。阅读版讲义使用本项目自研模板，
  视觉上参考其浅色主题，未拷贝源码。
- 其他传递依赖（frame-it / marginalia / theoretic / showybox / noteworthy）同样随包分发。
- 上游 scholia 声明自己是受 [`loom-notes`](https://github.com/Polaris-Aeterna/loom-notes)
  设计启发的独立重写；本仓库未分发它。
- 「scholia」一词仅用于指代所依赖的 Typst 包；本插件与 Eric Yang 无隶属关系，
  也未获其背书。逐条归属见 [ATTRIBUTION.md](ATTRIBUTION.md) 与
  [THIRD_PARTY_NOTICES.md](skills/scholia-notes/THIRD_PARTY_NOTICES.md)。

**随包中文字体**：`Notes Kai SC` 与 `Notes Serif SC` 是霞鹜文楷 / Noto Serif SC 的
GB2312 子集，均为 SIL OFL 1.1，已改名以避免与本机字体冲突；许可文件随字体一起分发。

其他项目：

- [`PeiPei233/zju-learning-assistant`](https://github.com/PeiPei233/zju-learning-assistant)（ZLA，MIT）：
  智云课堂 / 学在浙大 API 流程的原始实现，本插件与参考 CLI 的共同上游。
- [`8eoyw/zju-learning-cli`](https://github.com/8eoyw/zju-learning-cli)（MIT）：投影 PPT 管线的参考，
  本仓库按零第三方依赖重新实现，未拷贝代码。
- [Typst](https://typst.app)（Apache-2.0）：PDF 排版编译器；插件不分发 Typst 二进制，
  缺少时从官方 Release 下载并按固定 SHA256 校验。
- [`certifi`](https://github.com/certifi/python-certifi) 与 Mozilla CA 证书库：随包 `cacert.pem` 的来源。
- 以及为本插件提交 issue、做实地运行反馈、审查代码与文档的同学。

## 文档

| 文档 | 内容 |
| :--- | :--- |
| [docs/technical.md](docs/technical.md) | 技术细节：目录结构、隐私实现、PDF 排版、标记语法、开发测试、发布流程 |
| [CHANGELOG.md](CHANGELOG.md) | 版本历史 |
| [SECURITY.md](SECURITY.md) | 威胁模型、Cookie 生命周期、已知边界 |
| [ATTRIBUTION.md](ATTRIBUTION.md) | 逐文件来源、第三方许可、参考实现边界 |

仅供个人学习使用：只抓取本人有权限访问的回放，Cookie 属个人凭证，不要外传。
