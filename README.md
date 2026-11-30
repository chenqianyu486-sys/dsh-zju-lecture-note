# 浙大智云课堂讲义插件（ZJU Lecture Agent Plugin）

<a href="https://github.com/deepseek-ai/deepseek-harness"><img src="https://img.shields.io/badge/powered_by-dsh-4D6BFE?style=flat-square&logo=deepseek&logoColor=white" alt="powered by dsh" /></a>

把浙大智云课堂（`classroom.zju.edu.cn`）回放一键整理为**结构化 Markdown、阅读版 PDF 与可选填空复习笔记**。  
由 [`nzw806/zju-lecture-summerizer-`](https://github.com/nzw806/zju-lecture-summerizer-) 改编，面向 **DeepSeek Harness（dsh）** 及兼容 MCP / Skill 的 Agent 客户端。

> 非官方工具，与浙江大学及其「智云课堂」平台无隶属或背书关系；仅供个人学习使用。

<img width="3284" height="1312" alt="zju-lecture-note" src="https://github.com/user-attachments/assets/1a580b81-40bd-467b-963a-b56598f199f7" />


## 快速开始

> 直接向 Agent 发送：
>   ```text
>   帮我给你安装插件 https://github.com/chenqianyu486-sys/dsh-zju-lecture-note ，并在安装完成后给出使用引导。
>   ```
> 此安装方式适用于任意 Agent （dsh，codex，claude code，antigravity，opencode，minimax code，hermes，workbuddy，qoder ……）

### 1. 安装 (Deepseek Harness)

- **桌面端**：进入「插件 → 添加插件」，填入 npm 包名 `dsh-zju-lecture-note` 或仓库地址 `https://github.com/chenqianyu486-sys/dsh-zju-lecture-note`，安装并启用插件。

- **命令行**：
  ```bash
  dsh plugin --profile desktop add dsh-zju-lecture-note
  # 或跟随 GitHub 最新提交：
  # dsh plugin --profile desktop add github:chenqianyu486-sys/dsh-zju-lecture-note
  ```

### 2. 开始使用

新会话直接输入斜杠命令或自然语言即可：

```text
/zju-lecture-summarizer 帮我总结 https://classroom.zju.edu.cn/livingroom?course_id=87517&sub_id=1988617&tenant_code=112
```
```text
/zju-lecture-summarizer 总结这两周大学物理的课程内容
```
```text
/zju-lecture-summarizer-login    # 管理登录态
```
```text
/zju-lecture-summarizer-help     # 排查 401/403 与依赖问题
```

- **无需手动配置 Cookie**：字幕默认先匿名拉取；遇到 401/403 时自动用本机登录态重试，仍不可用则弹出独立登录窗口，登录后加密保存在系统凭据库（Windows DPAPI / macOS 钥匙串 / Linux 密钥环）。

## 功能特色

- 支持普通课堂链接、互动式课堂链接（`interactivemeta.cmc.zju.edu.cn/#/replay?...`）、`sub_id`，或按课程名与时间段自动查课（单次最多自动处理 4 节）。
- 写完 Markdown 后由本机脚本按模板使用 typst 自动生成阅读版 PDF ，无额外 Token 消耗。
- 填空式学习笔记（可选）：基于 [`@preview/scholia`](https://typst.app/universe/package/scholia) 模板生成可动手填写的复习 PDF 及逐页图片，支持离线编译。
- 课堂投影截图（可选，默认关闭）：可抓取投影截图，与字幕对照撰写讲义，或精选 3–8 张关键页插入讲义。
- 隐私与边界优先：不保存账号密码、不回显凭据、输出自动脱敏、TLS 永不降级，所有文件回写严格限制在工作区内。完整安全模型见 [SECURITY.md](SECURITY.md)。

### PDF 预览

<img width="1543" height="1590" alt="image" src="https://github.com/user-attachments/assets/4df26654-f60e-4328-994b-ae43669ba6fa" />

<img width="1098" height="1472" alt="image" src="https://github.com/user-attachments/assets/fc304f15-820c-4ef4-82e3-fe981321c779" />


## 设置与预设

从 **「设置 → 浙大智云课堂讲义」** 或 **主界面左栏「智云讲义」** 进入，提供四档一键预设：

| 预设 | 适用场景 |
| :--- | :--- |
| **省 Token** | 仅抓字幕并生成 Markdown + 阅读版 PDF，关闭所有附加模块 |
| **复习模式** | 开启填空式学习笔记，适合考前主动回忆 |
| **投影讲义** | 开启投影抓取、对照写作与关键页插图 |
| **全功能** | 开启全部扩展能力与登录辅助工具 |

保存后**立即生效**（Agent 下一轮即可读取新配置，无需重启 dsh）。各开关与环境变量说明见 [docs/technical.md](https://www.google.com/search?q=docs/technical.md)。

## 常见问题

- **设置里找不到插件入口？** 完全重启 DeepSeek Harness；不要通过解压 zip 目录加载插件。
- **市场安装报 GitHub 超时（5000ms）？** 优先改用 npm 包名 `dsh-zju-lecture-note` 安装。
- **字幕抓取报 401/403？** 运行 `/zju-lecture-summarizer-login`（或让 Agent 调用 `zju_login`）在独立窗口登录。
- **提示 `PDF 跳过`？** Markdown 已正常保存；让 Agent 运行 `zju_doctor` 检查依赖，或在设置中开启「自动安装 Typst」。
- **开了投影开关但没写进讲义？** 仅开「抓取投影截图」只会核对页数；请直接选用「投影讲义」预设，或同时开启「依据投影截图写讲义」。

### Agent Plugins 1.0 通用客户端

仓库根目录即为标准 Agent Plugins 1.0 包（`plugin.json` + `mcp.json` + `skills/`），仅依赖 PATH 上的 `node` 与 Python 3.9+。

- 未上报 MCP `roots` 的客户端请在根 `mcp.json` 的 `env` 中设置 `ZJU_WORKSPACE` 指向笔记目录。
- 可选模块通过 `env` 开关：`ZJU_RENDER_PDF`（默认 `1`）、`ZJU_ENABLE_SLIDES`、`ZJU_ENABLE_STUDY_NOTES`、`ZJU_ENABLE_LOGIN_TOOLS`。
- **裸 MCP 宿主配置**：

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

### 维护者与命令行工具

```bash
python tools/build_plugin.py --install --zip

python -m zju_lecture.cli login "<回放链接>"
python -m zju_lecture.cli courses --days 14 --course 大学物理
python -m zju_lecture.cli parse "<回放链接>"
python -m zju_lecture.cli fetch 123456 --format min -o 字幕.txt
python -m zju_lecture.cli courseware ./课件.pptx
python -m zju_lecture.cli slides "<回放链接>" --download
```

## 文档与许可

| 文档 | 说明 |
| :--- | :--- |
| [docs/technical.md](https://www.google.com/search?q=docs/technical.md) | 目录结构、开关分层、PDF 排版、开发测试与发布流程 |
| [CHANGELOG.md](CHANGELOG.md) | 版本变更记录 |
| [SECURITY.md](SECURITY.md) | 威胁模型、Cookie 生命周期与安全边界 |
| [ATTRIBUTION.md](ATTRIBUTION.md) | 逐文件归属、第三方许可与参考实现说明 |

## 致谢

本插件以 MIT 许可证发布，改编自 [`nzw806/zju-lecture-summerizer-`](https://github.com/nzw806/zju-lecture-summerizer-)（MIT），特别感谢原作者为便利校园学习生活做出的贡献！

原项目的版权声明保留在 [LICENSE](LICENSE)。

本项目还受益于以下项目，特在此致谢：

- [`PeiPei233/zju-learning-assistant`](https://github.com/PeiPei233/zju-learning-assistant)（ZLA，MIT）：智云课堂 / 学在浙大 API 流程的原始实现，本插件与参考 CLI 的共同上游。
- [`8eoyw/zju-learning-cli`](https://github.com/8eoyw/zju-learning-cli)（MIT）：投影 PPT 管线的参考，本仓库按零第三方依赖重新实现，未拷贝代码。

- [`@preview/scholia`](https://typst.app/universe/package/scholia) 0.1.0（MIT，© Eric Yang / 杨星宇，仓库 [`Eryc123Y/scholia`](https://github.com/Eryc123Y/scholia)）：填空式学习笔记的排版引擎。
  - 该包及其依赖已随本仓库分发（vendored），逐包保留上游许可；版本与修改记录见 [`VENDORED.md`](zju_lecture/typst-packages/VENDORED.md)。阅读版讲义使用本项目自研模板，视觉上参考其浅色主题，未拷贝源码。
  - 其他传递依赖（frame-it / marginalia / theoretic / showybox / noteworthy）同样随包分发。
  - 上游 scholia 声明自己是受 [`loom-notes`](https://github.com/Polaris-Aeterna/loom-notes) 设计启发的独立重写；本仓库未分发它。
  - 「scholia」一词仅用于指代所依赖的 Typst 包；本插件与 Eric Yang 无隶属关系，也未获其背书。逐条归属见 [ATTRIBUTION.md](ATTRIBUTION.md) 与 [THIRD_PARTY_NOTICES.md](skills/scholia-notes/THIRD_PARTY_NOTICES.md)。

- 随包中文字体：`Notes Kai SC` 与 `Notes Serif SC` 是霞鹜文楷 / Noto Serif SC 的 GB2312 子集，均为 SIL OFL 1.1，已改名以避免与本机字体冲突；许可文件随字体一起分发。

- [Typst](https://typst.app)（Apache-2.0）：PDF 排版编译器；插件不分发 Typst 二进制，缺少时从官方 Release 下载并按固定 SHA256 校验。
- [`certifi`](https://github.com/certifi/python-certifi) 与 Mozilla CA 证书库：随包 `cacert.pem` 的来源。

最后，向所有关注本项目、分享使用体验、反馈问题的同学表示感谢。
