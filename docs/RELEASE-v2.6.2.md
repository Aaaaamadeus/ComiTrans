# ComiTrans v2.6.2

ComiTrans v2.6.2 现已发布。本次更新重塑了桌面主工作区与可折叠右侧检查器，推出圣诞季节限定皮肤 **「雪夜特刊」**，全面优化 60 FPS 画面动效流畅度，在更新提醒弹窗中支持直接查看 Release 更新内容，并新增精修气泡缩放/格式刷工具栏、翻译模型温度与思考等级以及末页水印与汉化署名设置。

[更新内容](#更新内容) · [Windows 安装与升级](#windows-安装与升级) · [English](#english) · [v2.6.2 发布页](https://github.com/Aaaaamadeus/ComiTrans/releases/tag/v2.6.2)

<!-- release-notes:zh:start -->
## 更新内容

| 模块 | 主要更新 |
| --- | --- |
| **桌面工作区与检查器重构** | 全新顶栏品牌导航、右侧可折叠参数检查器、精简底部操作栏与可收起日志抽屉；主操作栏支持单页一键「试译」，任务菜单保留 1–3 页独立「多页试译…」，完善暂停/继续状态管理。 |
| **圣诞限定皮肤「雪夜特刊」** | 支持「跟随季节（12 月 20 日–30 日自动生效）/ 始终开启 / 关闭」三种模式，完整适配纸白与夜墨双主题；带来松枝花环、彩灯流水线、圣诞帽徽章、结晶飘雪、完工彩带与专属图标插画。 |
| **60 FPS 画面动效流畅度优化** | 为飘雪与花环引入增量脏区域（`QRegion`）重绘、静态背景/松枝/SVG 光栅缓存与 6 对称雪花精灵缓存，全局 16 ms 动效启用 `Qt.PreciseTimer` 并精简事件过滤器热路径，大幅降低 CPU 占用并恢复满帧体验。 |
| **精修气泡缩放、格式刷与去闪烁** | 选中气泡支持画布拖拽手柄缩放；工具栏新增格式刷分组按需复制/应用排版样式；修复实时预览更新时的气泡闪烁问题。 |
| **模型温度、思考等级与署名** | 设置页新增模型 `temperature`（`0.0–2.0`）与思考等级（`关闭 / 模型默认 / 低 / 中 / 高`）选项；新增仅末页添加 `@ComiTrans` 水印开关与左对齐三行汉化署名实时预览。 |
| **更新弹窗内联查看更新内容** | 点击顶栏「有更新」提醒时，弹窗自动拉取并滚动展示对应 GitHub Release 的更新内容摘要（按当前界面语言自动匹配中/英段落）。 |

### 1. 桌面工作区、折叠检查器与更新内容预览

- **清晰的三栏布局与折叠检查器**：重构「自动处理」主界面，顶部引入全新品牌导航栏，右侧参数整合进可随时收起/展开的折叠检查器（语言与输出、字体与排版、翻译上下文），为漫画队列与画布留出更宽敞的视野。
- **底部操作栏与日志抽屉**：统一底部状态指示、可收起日志抽屉与操作区；主按钮「试译」支持对当前选中页一键试译，任务菜单中保留「多页试译…」入口（1–3 页独立隔离试译与整本费用预估），并优化运行中的暂停/继续状态切换。
- **更新提醒直接查看更新日志**：点击「有更新」打开更新提示小窗口时，直接拉取并渲染最新 GitHub Release 的更新内容部分，无需跳转浏览器即可快速了解版本变化。

### 2. 圣诞季节限定皮肤「雪夜特刊」与 60 FPS 渲染优化

- **自动季节触发与随时切换**：在「设置 → 翻译服务 → 季节皮肤」中支持「跟随季节」「始终开启」「关闭」切换。在默认「跟随季节」模式下，系统会在 **12 月 20 日至 12 月 30 日** 自动呈现「雪夜特刊」，也可随时手动开启体验或一键关闭；皮肤仅装饰客户端界面，不影响漫画原图与导出结果。
- **重绘性能全面优化**：将飘雪改为增量脏区域重绘与雪花精灵缓存，将花环松枝、空状态插画背景、画布外边距装饰与皮肤 SVG 图标缓存为 DPR 适配光栅图层，全界面 16 ms 动效升级为 `Qt.PreciseTimer` 并修复组件销毁时的 `theme_changed` 信号残留监听，消除高分辨率及圣诞模式下的掉帧现象。

### 3. 精修画布交互升级

- **气泡手柄拖拽缩放**：在「嵌字精修」画布上选中文字块后，可直接通过边框与四角缩放手柄实时调整气泡范围，并同步更新属性栏坐标尺寸。
- **格式刷分组工具栏**：工具栏提供可勾选的格式刷样式分组，可按需只同步字体、颜色、描边或排版对齐等选定属性，跨气泡批量统一风格更高效。
- **去闪烁实时预览**：优化编辑与预览重绘路径，消除调节文字、样式或选区时的气泡画面闪烁，保持修图工具、格式刷与水印/署名叠加稳定显示。

### 4. 翻译模型温度、思考等级与末页水印署名

- **模型温度与思考等级**：在「设置 → 翻译服务」新增 `temperature`（`0.0–2.0` 或留空沿用模型默认）与 **思考等级**（`关闭（省 token，默认） / 模型默认 / 低 / 中 / 高`），自动适配 `reasoning_effort`（OpenAI / Gemini / OpenRouter）与 `thinking` 参数，完整覆盖中/英/日三语界面。
- **末页水印与左对齐汉化署名**：支持选择仅在整本/批次最后一页添加 `@ComiTrans` 水印，并可在水印旁启用左对齐三行署名（`翻译 / 嵌字 / 校对`），默认翻译署名读取当前模型名、嵌字格式化为 `ComiTrans` 或 `ComiTrans+自定义名`，支持设置页实时预览。
<!-- release-notes:zh:end -->

| 常规纸白主题 · 重构工作台与折叠检查器 | 圣诞「雪夜特刊」夜墨主题 · 节日工作台 |
| --- | --- |
| ![v2.6.2 纸白主题工作台](https://raw.githubusercontent.com/Aaaaamadeus/ComiTrans/v2.6.2/docs/ui-review/release-262-light.png) | ![v2.6.2 圣诞雪夜特刊夜墨主题](https://raw.githubusercontent.com/Aaaaamadeus/ComiTrans/v2.6.2/docs/ui-review/release-262-christmas-dark.png) |

---

## Windows 安装与升级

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

<!-- release-notes:en:start -->
### What's New

- **Redesigned Workspace & Collapsible Inspector:** Introduces a cleaner brand top bar, a collapsible right-hand `settingsInspector` (Language & Output, Font & Layout, Translation Context), a streamlined bottom action bar with a collapsible log drawer, one-click single-page **Trial** on the main bar (with **Multi-page trial…** in the Task menu), and pause/resume button state management.
- **Christmas Seasonal Skin ("Snowy Night Special"):** Configurable in Settings as **Follow season** (auto-active **Dec 20 – Dec 30**), **Always on**, or **Off**, crafted for both Paper (light) and Night Ink (dark) themes with pine garlands, festive Fork-Join pipeline lights, Santa hats, crystalline snowfall, completion confetti, and custom holiday icons and illustrations. Exported manga images stay untouched.
- **60 FPS Animation & Rendering Optimization:** Uses incremental `QRegion` dirty-rect updates for snowfall and breathing garland bulbs, caches static pine garlands, empty-stage backdrops, canvas margin decor, snowflake sprites, and skin SVGs into DPR-aware pixmaps, upgrades active 16 ms animations to `Qt.PreciseTimer`, and cleans up `theme_changed` listeners on widget destruction.
- **In-Dialog Release Notes Viewer:** Clicking the **Update** reminder now fetches and displays the localized **What's New** section from the GitHub Release notes directly inside the update dialog.
- **Speech Bubble Resizing, Format Painter & Flicker-Free Preview:** Drag canvas handles to resize selected speech bubbles, apply selected style groups from the format painter toolbar, and enjoy flicker-free live preview updates.
- **Model Temperature, Thinking Level & Watermark Signatures:** Configure translation `temperature` (`0.0–2.0` or model default) and thinking level (**Off** [default, saves tokens], **Model default**, **Low**, **Medium**, **High**) with automatic `reasoning_effort` / `thinking` adaptation; optionally restrict the `@ComiTrans` watermark to the last page and preview a 3-line left-aligned credit signature.
<!-- release-notes:en:end -->

### Windows Installation and Upgrade

Download `ComiTrans-v2.6.2-x64-Setup.exe` and `SHA256SUMS.txt` from the [v2.6.2 Release Page](https://github.com/Aaaaamadeus/ComiTrans/releases/tag/v2.6.2). The all-in-one solid-LZMA installer bundles the desktop app, Chinese fonts, and default ONNX detection, OCR, and inpainting models for out-of-the-box CPU inference.

```powershell
Get-FileHash -Algorithm SHA256 .\ComiTrans-v2.6.2-x64-Setup.exe
Get-Content .\SHA256SUMS.txt
```

Verify the SHA-256 hash matches, close ComiTrans, and run Setup. Because this installer is unsigned, Windows may display an "Unknown publisher" warning.

- **From v2.6.1, v2.6.0, or v2.6.0-pre.1 NSIS installs:** Run the new Setup directly to upgrade in place; settings, fonts, logs, and default output stay in `%LOCALAPPDATA%\ComiTrans`.
- **From legacy MSI / WiX installs:** Uninstall the older entry from Windows *Installed Apps* before running Setup.
- **From portable ZIP installs:** Copy `config.yaml` and `user_fonts` into `%LOCALAPPDATA%\ComiTrans`, keeping comic files, `.comitrans` indexes, and editing folders together.
