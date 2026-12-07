# ComiTrans v2.6.1

v2.6.1 扩充了「嵌字精修」的画布工具。可以沿着文字或物体边缘选区，修补背景、取色补画或铺网点，并在同一页撤回文字、排版和背景改动。

## 精修编辑器更新

- **文字与选区工具**。启用「文字工具」后，双击画布上的文字框即可全屏编辑译文。用矩形框选规则区域，用套索沿边界自由勾选，或用魔棒按颜色容差选中相连区域。选区可用于修补或填色，矩形工具也可设为拉框后自动修补。
- **修复画笔与背景恢复**。用左键涂出要修补的区域，右键擦去多选的笔划，再点击「修补选区」。修补按原图分辨率处理，保留选区以外的像素。使用矩形工具右键拖拽，可恢复框内已有的背景改动。
- **彩色画笔、填色与漫画网点**。彩色画笔支持调整直径和不透明度，右键从画布取色，按住 `Shift` 起笔可画直线。填色菜单提供椭圆填充和色盘。网点工具可预览并调整点距、点径和颜色。
- **原图对照与操作历史**。在「视图 → 原图对照」叠看原图并调节透明度。用工具栏的「撤回修改」和「重做修改」按顺序调整当前页未保存的文字、位置和背景编辑。原图对照只用于预览。
- **导航显示修复**。纸白和夜墨主题在宽窗口下会完整显示选中的导航标签。

## Windows 安装与升级

从 GitHub Releases 下载 `ComiTrans-v2.6.1-x64-Setup.exe` 和 `SHA256SUMS.txt`。安装包内置桌面客户端、字体及默认 ONNX 检测、OCR 和修补模型。

```powershell
Get-FileHash -Algorithm SHA256 .\ComiTrans-v2.6.1-x64-Setup.exe
Get-Content .\SHA256SUMS.txt
```

核对哈希一致后关闭 ComiTrans，再运行 Setup。手动安装未签名的 Setup 时，Windows 可能显示「未知发布者」。[v2.6.1 发布页](https://github.com/Aaaaamadeus/ComiTrans/releases/tag/v2.6.1)

- **从 v2.6.0 或 v2.6.0-pre.1 升级**。直接运行新版 NSIS 安装程序，沿用原安装目录。配置、导入字体、日志和默认输出保留在 `%LOCALAPPDATA%\ComiTrans`。
- **从旧 MSI / WiX 版迁移**。先在 Windows「已安装的应用」卸载旧版，再运行 Setup。
- **从历史 ZIP 版迁移**。可将旧版的 `config.yaml` 和 `user_fonts` 复制到 `%LOCALAPPDATA%\ComiTrans`。保留漫画文件、项目索引和配套精修目录之间的相对位置。

## English

### Editor updates

- **Text and selection tools.** Enable the Text tool and double-click a text box to edit its translation full-screen. Select a region with the Rectangle, Lasso, or Magic Wand tool, then repair or fill it. Rectangle selections can also trigger repair when you release the mouse.
- **Repair brush and background restoration.** Paint a repair mask with the left mouse button, trim the mask with the right button, then click **Repair selection**. Repair works at the original image resolution and preserves pixels outside the selection. Right-drag with the Rectangle tool to restore background edits inside the box.
- **Paintbrush, fills, and halftone dots.** Adjust brush diameter and opacity, right-click to sample a color, and hold `Shift` when starting a stroke to draw a straight line. The Fill menu includes ellipse fills and a color wheel. The Halftone tool previews dot spacing, diameter, and color before applying them.
- **Original comparison and edit history.** Use **View → Compare original** to overlay the source image and adjust its opacity. Use **Undo edit** and **Redo edit** to step through unsaved text, geometry, and background edits on the current page. The overlay is for preview only.
- **Navigation labels.** Selected navigation labels display in full in wide windows in both Paper and Night Ink themes.

### Windows installation and upgrade

Download `ComiTrans-v2.6.1-x64-Setup.exe` and `SHA256SUMS.txt`. Compare the hashes using the PowerShell commands above, close ComiTrans, and run Setup. The Windows x64 installer includes the desktop app, fonts, and default ONNX detection, OCR, and repair models. Windows may display “Unknown publisher” when running an unsigned Setup. [v2.6.1 release](https://github.com/Aaaaamadeus/ComiTrans/releases/tag/v2.6.1)

- **Existing v2.6.0 or v2.6.0-pre.1 NSIS installs.** Upgrade in place. Settings, imported fonts, logs, and default output remain in `%LOCALAPPDATA%\ComiTrans`.
- **Older MSI / WiX installs.** Uninstall the old version from Windows Installed Apps before running Setup.
- **Portable ZIP installs.** Copy `config.yaml` and `user_fonts` into `%LOCALAPPDATA%\ComiTrans`. Keep comic files, project indexes, and their editing folders together.
