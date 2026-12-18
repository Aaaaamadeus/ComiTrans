# AGENTS.md

本文件约束 ComiTrans 仓库内的开发协作、README / Release Notes 写作格式、验证门禁与发布操作，适用于所有在本仓库工作的 Agent 与协作者。

---

## 1. README 与 Release Notes 写作规范

本节同时约束以下四类文档，保证面向用户的文案风格统一，并确保客户端更新提醒弹窗（`UpdateOfferDialog`）能精确提取每次发布的「更新内容」部分：

- 项目中文主页：`README.md`
- 项目英文主页：`README_en.md`
- 版本发布说明：`docs/RELEASE-vX.Y.Z.md`（**单一事实源**，打包时自动嵌入安装包为 `README-release.md`，发布时直接作为 GitHub Release 正文，禁止在 GitHub 页面另写一份导致内容漂移）
- 历史演进记录：`CHANGELOG.md`

### 1.1 文风与视觉一致性

- **克制的黑白漫画编辑部风格**：正文使用清晰、平实的工程语言，**不使用无意义 Emoji 堆砌**，不夸大或虚构未实现特性。
- **事实核验**：文档中涉及的菜单路径、快捷键、参数范围、版本号、文件名与默认行为必须与源码一致。
- **中英文对称**：`README.md` 与 `README_en.md` 保持章节顺序、概览条目与发布链接一一对应；`docs/RELEASE-vX.Y.Z.md` 同文件内提供简体中文与 `## English` 双语说明。
- **避免硬编码过时版本号**：除「vX.Y.Z 更新概览」「快速开始下载命令」「近期版本摘要」与 `docs/RELEASE-vX.Y.Z.md` 外，正文中（如 FAQ、核心特性）统一称作「Windows Setup」或「安装向导」，避免跨版本残留旧版本号。

### 1.2 Release README（`docs/RELEASE-vX.Y.Z.md`）标准模板与机器解析标记

客户端 `comic_translate_core.release_update.extract_release_notes(body, language)` 会在用户点击「有更新」小窗口时，从 GitHub Release 正文中提取「更新内容」区块展示。

**必须严格使用以下 HTML 注释起止标记包裹更新内容**（GitHub 页面渲染完全不可见，但客户端解析 100% 稳定）：

- 中文更新内容：`<!-- release-notes:zh:start -->` … `<!-- release-notes:zh:end -->`
- 英文更新内容：`<!-- release-notes:en:start -->` … `<!-- release-notes:en:end -->`
- 可选日文更新内容：`<!-- release-notes:ja:start -->` … `<!-- release-notes:ja:end -->`（若未提供，日文界面自动回退英文）

**标准结构模板：**

```markdown
# ComiTrans vX.Y.Z

一句话概括本版本最重要的 2–4 项变化。

[更新内容](#更新内容) · [Windows 安装与升级](#windows-安装与升级) · [English](#english) · [vX.Y.Z 发布页](https://github.com/Aaaaamadeus/ComiTrans/releases/tag/vX.Y.Z)

<!-- release-notes:zh:start -->
## 更新内容

| 模块 | 主要更新 |
| --- | --- |
| **模块名** | 1–2 句精炼说明，突出用户可感知的变化 |

### 1. 重点特性分组标题

- **特性小标题**：具体交互入口、行为与边界说明。
<!-- release-notes:zh:end -->

| 纸白主题预览 | 夜墨 / 专题预览 |
| --- | --- |
| ![说明](https://raw.githubusercontent.com/Aaaaamadeus/ComiTrans/vX.Y.Z/docs/ui-review/release-XYZ-light.png) | ![说明](https://raw.githubusercontent.com/Aaaaamadeus/ComiTrans/vX.Y.Z/docs/ui-review/release-XYZ-dark.png) |

---

## Windows 安装与升级

### 下载与校验
（包含 `ComiTrans-vX.Y.Z-x64-Setup.exe`、`SHA256SUMS.txt` 与 PowerShell `Get-FileHash` 校验命令，说明未签名提示）

### 静默安装与用户数据
（`%LOCALAPPDATA%\ComiTrans` 与 `/S /LOG=... /D=...` 示例）

### 从历史版本升级 / 迁移
（表格列出从前版 NSIS / 旧 MSI·WiX / 历史 ZIP 的升级方式）

---

## English

<!-- release-notes:en:start -->
### What's New

- **Feature title:** Concise English summary mirroring the Chinese highlights.
<!-- release-notes:en:end -->

### Windows Installation and Upgrade
（简明英文下载、SHA-256 校验与升级说明）
```

**强约束：**

1. **安装/升级命令与外链截图必须放在 `release-notes:*:end` 之外**：小窗口空间有限且无需加载外链大图，标记内只放精炼的「更新内容」文本、要点列表与必要摘要表。
2. **禁止在标记内使用未闭合注释或原始 HTML 标签**，确保 Qt `QTextBrowser.setMarkdown()` 离线正确渲染。
3. **预览图链接使用对应版本 tag 的 raw URL**（`https://raw.githubusercontent.com/Aaaaamadeus/ComiTrans/vX.Y.Z/docs/ui-review/...`），保证在 GitHub Release 页面正常显示。

### 1.3 项目主页 README（`README.md` / `README_en.md`）标准结构

固定章节顺序（中 / 英一一对应）：

1. Hero 横幅图（`docs/images/comitrans-hero-v2.png`）
2. 居中标题、副标题、语言切换（`简体中文 ｜ English`）、Shields 徽章、页内导航锚点（首项指向 `#vXYZ-更新概览` / `#vXYZ-overview`）
3. 一段式产品定位简介
4. `## vX.Y.Z 更新概览` / `## vX.Y.Z Overview`：`[!NOTE]` 导语 + 3–5 行核心变化表 + 指向 `docs/RELEASE-vX.Y.Z.md`、GitHub Release 与 `CHANGELOG.md` 的链接
5. `## 界面预览` / `## Interface Preview`：首行放当前版本 `release-XYZ-*.png`（1280×800 或 1440×900），次要截图收进 `<details>`
6. `## 翻译前后对比` / `## Before / After`
7. `## 快速开始` / `## Quick Start`：Windows Setup 下载校验命令同步至最新 `vX.Y.Z`，源码运行收进 `<details>`
8. `## 核心特性` / `## Key Features`：按「视觉管线 / 翻译与全书工作流 / 嵌字精修 / 日志诊断与更新」4 大组维护
9. `## 翻译流水线` / `## Translation Pipeline`
10. `## 模型与文档` / `## Models & Documentation`：专题文档首项同步指向最新 `RELEASE-vX.Y.Z.md`
11. `## 进阶说明与开发` / `## Advanced Usage & Packaging`（折叠块，含 `<a id="changelog"></a>` 与近 4–5 个版本的「近期版本摘要」）
12. `## 常见问题` / `## FAQ`
13. `## 反馈与支持` / `## Feedback`
14. `## 开源协议` / `## License`

### 1.4 `CHANGELOG.md` 规范

- 按版本倒序排列，标题格式统一为 `## vX.Y.Z（YYYY-MM-DD）`。
- 每个版本 3–6 条精炼条目，采用 `- **主题**：具体说明。` 格式，最后一条末尾附 `[vX.Y.Z 发布说明](docs/RELEASE-vX.Y.Z.md)`。

### 1.5 发布前 README 核对清单

- [ ] `comic_translate_desktop/__init__.py`、`README.md`、`README_en.md`、`docs/RELEASE-vX.Y.Z.md`、`CHANGELOG.md`、`docs/WINDOWS_INSTALLER.md` 版本号全部一致。
- [ ] `docs/RELEASE-vX.Y.Z.md` 包含闭合的 `release-notes:zh` 与 `release-notes:en` 标记，且 `extract_release_notes()` 对中/英均返回非空、无安装命令、无残缺图片标签的干净 Markdown。
- [ ] `README.md` 与 `README_en.md` 中的所有本地相对路径（文档与 `docs/ui-review/*.png` 截图）真实存在。

---

## 2. 开发、提交与门禁

- **提交信息**：英文 `<type>(<scope>): <summary>`（type 取 `feat` / `fix` / `perf` / `docs` / `refactor` / `test` / `chore`）；显式 `git add <path>`，禁止 `git commit -a`。
- **禁止提交**：`dist/`、`build/`、`release/`、`output/`、`output_layout/`、`tmp/`、模型权重（`.onnx` / `.pt` / `.pth`）、本地 `config.yaml` 与日志文件。
- **验证门禁**：
  - 单元测试通过（`QT_QPA_PLATFORM=offscreen`，覆盖改动相关模块，发布前必跑 `tests.test_nsis_installer` 与 `tests.test_release_update`）。
  - UI 改动跑通 `scripts/review_ui.py`（`--theme light`、`--theme dark` 及必要时的 `--skin christmas`），保证字体验证与无文字裁切。
  - 新增界面文案同步更新 `assets/i18n/en.json` 与 `assets/i18n/ja.json`。
- **直连推送提示**：若本机 `~/.gitconfig` 配置了只读 `gh-proxy.com` 的 `insteadOf`，写操作（`git push`）需使用临时 `GIT_CONFIG_GLOBAL` 绕过 `insteadOf` 直连 `https://github.com/Aaaaamadeus/ComiTrans.git`。
