# ComiTrans v2.6.2

ComiTrans v2.6.2 现已发布。本次更新重塑了桌面主工作区与可折叠右侧检查器，推出圣诞季节限定皮肤 **「雪夜特刊」**，优化了精修画布的气泡拖拽缩放、快捷格式刷工具栏与去闪烁热预览，并新增翻译模型**温度与思考等级**配置以及**末页水印与左对齐汉化署名**控制。

[核心功能更新](#一核心功能更新) · [Windows 安装与升级](#二windows-安装校验与升级迁移) · [English Release Notes](#english) · [v2.6.2 发布页](https://github.com/Aaaaamadeus/ComiTrans/releases/tag/v2.6.2)

| 模块 | 主要更新 |
| --- | --- |
| **桌面工作区与检查器重构** | 全新顶栏品牌导航、右侧可折叠参数检查器、精简底部操作栏与可收起日志抽屉；主操作栏支持单页一键「试译」，任务菜单保留 1–3 页独立「多页试译…」，新增暂停/继续状态管理与组件销毁信号清理。 |
| **圣诞限定皮肤「雪夜特刊」** | 支持「跟随季节（12 月 20 日–30 日自动生效）/ 始终开启 / 关闭」三种模式，完整适配纸白与夜墨双主题；带来松枝花环、彩灯流水线、圣诞帽徽章、结晶飘雪、完工彩带、圣诞图标与扉页插画。 |
| **精修气泡缩放、格式刷与去闪烁** | 画布选中气泡支持拖拽缩放手柄调整框体尺寸；新增格式刷分组工具栏按需复制/应用排版样式；修复实时预览更新时的气泡闪烁问题。 |
| **模型温度与思考等级** | 设置页新增可配置的 `temperature`（`0.0–2.0` 或模型默认）与思考等级（`关闭 / 模型默认 / 低 / 中 / 高`），自动适配 `reasoning_effort` 与 `thinking` 接口参数。 |
| **末页水印与汉化署名** | 支持仅在末页添加 `@ComiTrans` 水印，并可在设置中启用左对齐三行汉化署名（翻译 / 嵌字 / 校对）及实时排版预览。 |

---

## 一、核心功能更新

### 1. 桌面工作区、折叠检查器与状态栏重构

- **清晰的三栏布局与折叠检查器**：重构「自动处理」主界面，顶部引入全新品牌导航栏，右侧参数统一整合进可随时收起/展开的折叠检查器（语言与输出、字体与排版、翻译上下文），为漫画队列与画布留出更宽敞的视野。
- **底部操作栏与日志抽屉**：统一底部状态指示、可收起日志抽屉与操作区；主按钮「试译」支持对当前选中页一键试译，任务菜单中保留「多页试译…」入口（1–3 页独立隔离试译与整本费用预估），并优化运行中的暂停/继续按钮状态切换。
- **稳定性改进**：为 `theme_changed` 主题切换事件引入弱引用与组件销毁自动解绑机制，避免窗口或子面板关闭后触发残留信号回调。

### 2. 圣诞季节限定皮肤「雪夜特刊」

- **自动季节触发与随时切换**：在「设置 → 翻译服务 → 季节皮肤」中支持「跟随季节」「始终开启」「关闭」切换。在默认「跟随季节」模式下，系统会在 **12 月 20 日至 12 月 30 日** 自动呈现「雪夜特刊」，也可随时手动开启体验或一键关闭。
- **纸白 / 夜墨双主题深度适配**：涵盖顶部松枝花环、带节日彩灯的 Fork-Join 流水线节点、侧栏雪景插画、结晶飘雪叠加、批处理完工彩带动画、专属圣诞 SVG 图标与圣诞应用图标；皮肤仅装饰客户端界面，不影响漫画原图与导出结果。

| 常规纸白主题 · 重构工作台与折叠检查器 | 圣诞「雪夜特刊」夜墨主题 · 节日工作台 |
| --- | --- |
| ![v2.6.2 纸白主题工作台](https://raw.githubusercontent.com/Aaaaamadeus/ComiTrans/v2.6.2/docs/ui-review/release-262-light.png) | ![v2.6.2 圣诞雪夜特刊夜墨主题](https://raw.githubusercontent.com/Aaaaamadeus/ComiTrans/v2.6.2/docs/ui-review/release-262-christmas-dark.png) |

### 3. 精修画布交互升级

- **气泡手柄拖拽缩放**：在「嵌字精修」画布上选中文字块后，可直接通过边框与四角缩放手柄实时调整气泡范围，并同步更新属性栏坐标尺寸。
- **格式刷分组工具栏**：工具栏提供可勾选的格式刷样式分组，可按需只同步字体、颜色、描边或排版对齐等选定属性，跨气泡批量统一风格更高效。
- **去闪烁实时预览**：优化编辑与预览重绘路径，消除调节文字、样式或选区时的气泡画面闪烁，保持修图工具、格式刷与水印/署名叠加稳定显示。

### 4. 翻译模型温度与思考等级

- **模型参数精细控制**：在「设置 → 翻译服务」新增 **模型温度（Temperature）** 与 **思考等级（Thinking Level）** 选项。
  - **温度**：支持留空沿用模型默认，或在 `0.0–2.0` 之间按需自定义，兼顾严谨直译与口语润色。
  - **思考等级**：支持 **关闭（省 token，默认）**、**模型默认（不传参数）**、**低**、**中**、**高** 五档，自动按服务商接口规范映射为 `reasoning_effort`（OpenAI / Gemini / OpenRouter）或 `thinking` 参数，完整覆盖中文 / English / 日本語三语界面。

### 5. 末页水印与左对齐汉化署名

- **末页水印选项**：支持选择仅在整本/批次最后一页添加 `@ComiTrans` 水印，减少正文字画遮挡。
- **自定义三行汉化署名**：支持在水印旁启用左对齐三行署名（`翻译 / 嵌字 / 校对`），翻译署名默认读取当前模型名称，嵌字自动格式化为 `ComiTrans` 或 `ComiTrans+自定义名`，并在设置页提供实时预览。

---

## 二、Windows 安装、校验与升级迁移

### 下载与校验

前往 [v2.6.2 发布页](https://github.com/Aaaaamadeus/ComiTrans/releases/tag/v2.6.2) 下载 `ComiTrans-v2.6.2-x64-Setup.exe` 与 `SHA256SUMS.txt`。单文件安装包采用固实 LZMA 压缩，**内置桌面客户端、全部中文字体以及默认 ONNX 检测、OCR 和背景修复模型**，无需安装 Python 或额外合并模型包。

运行安装程序前，在 PowerShell 中核对 SHA-256 哈希一致：

```powershell
Get-FileHash -Algorithm SHA256 .\ComiTrans-v2.6.2-x64-Setup.exe
Get-Content .\SHA256SUMS.txt
```

核对无误后关闭运行中的 ComiTrans，再双击 Setup 安装。当前安装包**未签名**，Windows 可能显示「未知发布者」，确认来自官方发布页且哈希一致后手动继续即可。

### 静默安装与用户数据

- 用户配置 `config.yaml`、导入/下载的字体 `user_fonts`、日志与默认输出保存在 `%LOCALAPPDATA%\ComiTrans`，升级或卸载均保留用户数据。
- 静默安装参数（`/S` 区分大小写，`/D=` 放命令末尾且不加引号）：

```powershell
.\ComiTrans-v2.6.2-x64-Setup.exe /S /LOG="D:\install.log" /D=D:\Apps\ComiTrans
```

### 从历史版本升级 / 迁移

| 原安装形态 | 升级 / 迁移方式 |
| --- | --- |
| **v2.6.1 / v2.6.0 / v2.6.0-pre.1 NSIS 版** | 关闭应用后直接运行新版 Setup 原位覆盖升级，自动沿用原安装目录与 `%LOCALAPPDATA%\ComiTrans` 用户数据 |
| **旧版 MSI / WiX 安装版** | 请先在 Windows「已安装的应用」中卸载旧版，再运行新版 Setup |
| **v2.5.2 及更早 ZIP 便携版** | 将旧目录中的 `config.yaml` 与 `user_fonts` 复制到 `%LOCALAPPDATA%\ComiTrans`，并保留漫画、`.comitrans` 索引与配套精修目录的相对位置 |

---

## English

ComiTrans v2.6.2 refreshes the main desktop workspace with a collapsible inspector, debuts the **Snowy Night Special** Christmas seasonal skin, upgrades editor bubble resizing, format painter controls, and flicker-free live preview, and adds translation **model temperature & thinking level** controls alongside **last-page watermark** and **left-aligned credit signature** settings.

### What's New

- **Redesigned Workspace, Collapsible Inspector & Status Bar:** Introduces a cleaner brand top bar, a collapsible right-hand `settingsInspector` (Language & Output, Font & Layout, Translation Context), a streamlined bottom action bar with a collapsible log drawer, one-click single-page **Trial** on the main bar (with **Multi-page trial…** preserved in the Task menu), pause/resume button state management, and automatic `theme_changed` signal cleanup on widget destruction.
- **Christmas Seasonal Skin ("Snowy Night Special"):** Configurable under Settings as **Follow season** (automatically active **Dec 20 – Dec 30**), **Always on**, or **Off**, crafted for both Paper (light) and Night Ink (dark) themes with pine garlands, festive Fork-Join pipeline lights, Santa hat badges, crystalline snowfall, completion confetti, and custom holiday icons and illustrations. Exported manga images remain completely unaffected.
- **Speech Bubble Resize Handles, Format Painter Toolbar & Flicker-Free Preview:** Resize selected speech bubbles directly via canvas handles, copy/apply selected typography groups from the format painter toolbar, and enjoy flicker-free live preview updates while preserving retouch tools, watermarks, and signatures.
- **Model Temperature & Thinking Level Options:** Configure `temperature` (`0.0–2.0` or model default) and thinking/reasoning level (**Off** [default, saves tokens], **Model default**, **Low**, **Medium**, **High**) in Settings, automatically adapting between `reasoning_effort` (OpenAI / Gemini / OpenRouter) and `thinking` payloads with full Chinese / English / Japanese UI localization.
- **Last-Page Watermark & Left-Aligned Signature:** Optionally limit the `@ComiTrans` watermark to the final page and add a customizable 3-line left-aligned credit signature (Translator / Typesetter / Proofreader) with a live preview in Settings.

### Windows Installation, Verification & Upgrade

Download `ComiTrans-v2.6.2-x64-Setup.exe` and `SHA256SUMS.txt` from the [v2.6.2 Release Page](https://github.com/Aaaaamadeus/ComiTrans/releases/tag/v2.6.2). The all-in-one solid-LZMA installer bundles the desktop app, Chinese fonts, and default ONNX detection, OCR, and inpainting models for out-of-the-box CPU inference.

```powershell
Get-FileHash -Algorithm SHA256 .\ComiTrans-v2.6.2-x64-Setup.exe
Get-Content .\SHA256SUMS.txt
```

Verify the SHA-256 hash matches, close ComiTrans, and run Setup. Because this installer is unsigned, Windows may display an "Unknown publisher" warning.

- **From v2.6.1, v2.6.0, or v2.6.0-pre.1 NSIS installs:** Run the new Setup directly to upgrade in place; settings, fonts, logs, and default output stay in `%LOCALAPPDATA%\ComiTrans`.
- **From legacy MSI / WiX installs:** Uninstall the older entry from Windows *Installed Apps* before running Setup.
- **From portable ZIP installs:** Copy `config.yaml` and `user_fonts` into `%LOCALAPPDATA%\ComiTrans`, keeping comic files, `.comitrans` indexes, and editing folders together.
