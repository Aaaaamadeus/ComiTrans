# ComiTrans 圣诞限定皮肤「雪夜特刊」卷首插画

本目录存放圣诞限定皮肤 **「雪夜特刊」**（*Snowy Night Special* / 「聖夜特別号」）空状态使用的两张漫画卷首彩页（巻頭カラー）风格插画。

| 文件 | 尺寸与格式 | 主题 | 使用位置 |
| --- | --- | --- | --- |
| `xmas-import-v1.png` | 900 × 630，RGBA 透明 PNG | 雪夜书桌（Snowy Night Desk） | 自动处理页空预览 |
| `xmas-editor-v1.png` | 900 × 630，RGBA 透明 PNG | 放大镜与气泡挂饰（Magnifying Glass & Speech-Bubble Bauble） | 嵌字精修页空画布与译图等待区 |

## 使用规范

- 逻辑显示尺寸约 `240 × 168` 至 `300 × 210` 逻辑像素（`10:7` 比例），`900 × 630` 输出可覆盖 `100% / 150% / 200% / 300%` 高 DPI 清晰渲染。
- 两张插画均在浅色 **雪昼**（`#FFFDF9`）与深色 **圣夜**（`#132036`）背景上实测通过，深色模式下直接绘制在 `paper` 底色之上，不再额外衬托白纸卡片。
- 全图无文字、无水印、无 UI 控件，鼠标穿透，不覆盖用户漫画页面或导出图像。

## 生成记录与参数

- **生成方式**：Antigravity `image-generator` 图像生成模型，2026-12-15。
- **原始输出**：`1248 × 832`（3:2 横幅），纯白底（`#FFFFFF`），每张独立生成并人工目视验收（确认无文字、无错字、构图完整且边缘轮廓闭合）。

### `xmas-import-v1.png`（雪夜书桌）提示词

```text
Japanese manga magazine color frontispiece ("巻頭カラー" / kanto color) editorial vignette illustration with confident dark ink lineart (#2A1F1A), clean flat color fills, and subtle halftone screentone shading; warm/cool light contrast. Subject: a cozy wooden manga artist desk at night. In the foreground, a neat stack of cream-white manga manuscript pages tied like a holiday gift with a cranberry-red satin ribbon and bow, a sprig of pine tucked into the bow, and a completely blank comic speech-bubble shaped paper gift tag hanging from the knot. Beside the stack rest a wooden dip pen, an uncapped glass ink bottle with cap beside it, and a steaming cream ceramic mug of hot cocoa. Behind the desk is a warm wood-framed window looking out onto a midnight-blue snowy night sky with falling snow and snowflakes, framed by a curved strand of glowing golden fairy lights draped across the top. Organic self-contained floating vignette with a clean closed outer ink contour on a pure solid white background (#FFFFFF). Strictly no text, no letters, no numbers, no watermark, no UI elements, no people. Crisp and readable at 300x210 logical pixels.
```

### `xmas-editor-v1.png`（放大镜与气泡挂饰）提示词

```text
Japanese manga magazine color frontispiece ("巻頭カラー" / kanto color) editorial vignette illustration with confident dark ink lineart (#2A1F1A), clean flat color fills, and subtle halftone screentone shading; warm/cool light contrast. Subject: an arching branch of evergreen pine needles and glossy scalloped holly leaves with three bright cranberry-red berries and a small red satin ribbon bow. Hanging from the branch by a gold cord and ornate gold ornament cap is a translucent icy-glass Christmas bauble shaped like a classic comic speech bubble with a pointed tail at the bottom-right, completely blank inside with subtle halftone shading, curved glass highlights, and a tiny warm golden candlelight reflection. Hovering diagonally in front of the lower-right side of the bauble is a polished gold-rimmed magnifying glass with a clean glossy lens and dark wood handle. Accented with delicate pale ice-blue snow halftone dots and four-point sparkles near the corners. Self-contained floating composition on a pure solid white background (#FFFFFF). Strictly no text, no letters, no numbers, no watermark, no UI elements, no people. Crisp and readable at 300x210 logical pixels.
```

## 透明抠边与后处理流程

1. **边缘连通泛洪去底（Border-Seeded Flood Fill）**：从图像四边连通识别纯白背景（`xmas-import-v1` 欧氏距离阈值 `28.0`；`xmas-editor-v1` 阈值 `18.0`），避免全局阈值破坏原稿纸面、空白气泡卡片、雪花与玻璃挂饰内部高光。
2. **封闭镂空清理**：针对 `xmas-editor-v1` 中金色挂绳环内部及松针交叉缝隙处残留的纯白/微绿底色空隙，按色相判据（`min(R,G,B) >= 230` 且 `B - G <= 1.8`，严格避开玻璃挂饰、放大镜片与偏冰蓝 `B > G` 的雪花网点）清理 79 处封闭空气区域。
3. **边缘抗锯齿与白边去污（Color Decontamination）**：在前景外沿 3px 过渡带内，以最近实色前景锚点在 `(W - C_fg)` 方向投影估算平滑 Alpha，并对半透明边缘像素反乘去除白底串色，确保在 `#132036` 深蓝背景上无白边晕圈。
4. **预乘 Alpha 高质量缩放**：紧裁非透明包围盒并保留 4%–5% 平衡边距，采用预乘 Alpha 通道执行 Lanczos 缩放，最终输出 `900 × 630` 无损优化 RGBA PNG。
5. **双主题目视核验**：将最终 PNG 叠加至浅色 `#FFFDF9`、深色 `#132036` 及棋盘格背景，同时在 `240 × 168` 实际控件显示尺寸及 2× 局部放大视图下人工复核通过。
