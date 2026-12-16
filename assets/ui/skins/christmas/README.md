# ComiTrans 圣诞限定皮肤资产包 — 「雪夜特刊」

- **名称**：中「雪夜特刊」 / 英 *Snowy Night Special* / 日「聖夜特別号」
- **子款**：浅色「雪昼」 / 深色「圣夜」
- **视觉母题**：日本漫画杂志的 **巻頭カラー（卷首彩页）** —— 延续 ComiTrans 墨线、网点与清晰留白，以蔓越莓红、松针绿、烛光金与雪白点亮边缘装饰；作品画布与导出结果保持零改动。
- **设计计划**：详见 `docs/CHRISTMAS_SKIN_PLAN_2026-12-15.md`。
- **打包说明**：`ComiTrans.spec` 已将整个 `assets/ui` 目录纳入桌面端发布资源，本目录随安装包自动分发。

---

## 目录结构

```text
assets/ui/skins/christmas/
├── icons/
│   ├── light/                  # 雪昼（浅色）多色 SVG 图标，viewBox 0 0 24 24，线宽 1.75px
│   │   ├── star.svg            # 烛光金五角星（字标「i」点 / 树顶星）
│   │   ├── holly.svg           # 冬青枝（两片松针绿叶 + 三颗红果，分区标题侧翼）
│   │   ├── bulb.svg            # 圣诞彩灯灯泡（灯串 / 七节点工作流）
│   │   ├── bow.svg             # 蔓越莓红丝带蝴蝶结（导航/页签指示末端）
│   │   ├── snowflake.svg       # 六角雪花（飘雪开关与右键菜单）
│   │   ├── bauble-bubble.svg   # 气泡形玻璃挂饰（节日徽标）
│   │   ├── santa-hat.svg       # 小圣诞帽（应用图标与节日角饰）
│   │   └── tree.svg            # 矢量松树（换装通知卡片图标，替代 emoji）
│   └── dark/                   # 圣夜（深色）独立适配多色 SVG 图标，与 light 同名一一对应
│       ├── star.svg
│       ├── holly.svg
│       ├── bulb.svg
│       ├── bow.svg
│       ├── snowflake.svg
│       ├── bauble-bubble.svg
│       ├── santa-hat.svg
│       └── tree.svg
├── illustrations/
│   ├── xmas-import-v1.png      # 雪夜书桌（900×630 RGBA，自动处理空状态）
│   ├── xmas-editor-v1.png      # 放大镜与气泡挂饰（900×630 RGBA，精修空画布）
│   └── README.md               # 完整提示词、生成参数与抠边后处理记录
├── app-icon/
│   └── comitrans-xmas.ico      # 圣诞帽限定版应用图标（16/24/32/48/64/128/256 RGBA）
└── README.md                   # 本说明文档
```

---

## 色彩系统（严格对应计划 §2.1）

所有矢量图标严格仅使用以下令牌色值，不引入计划外硬编码颜色：

| 角色 | 名称 | 雪昼（Light） | 圣夜（Dark） | 说明 |
| --- | --- | --- | --- | --- |
| 主色 / 丝带 / 浆果 | 蔓越莓红 Cranberry | `#C21F32` | `#D62F3D` / `#F0525C` | 主操作、蝴蝶结、浆果、圣诞帽 |
| 绿叶 / 成功态 | 松针绿 Pine | `#1E6B47` | `#4DB37A` | 冬青叶、松树、灯座、成功态 |
| 星 / 高光 / 运行态 | 烛光金 Candle | `#9A6B12`（高光 `#F4C35A`） | `#F4C35A` | 五角星、灯泡、树顶星、高光点睛 |
| 墨线 / 正文 | 墨色 Ink | `#2A1F1A` | `#F5EFE3` | 浅色图标统一墨线轮廓，深色暖雪线稿 |
| 雪 / 冰霜 | 雪色 Snow | `#C9D6E2` | `#FFFFFF` | 雪花、霜影、玻璃反射 |
| 底面 / 纸白 | 纸面 Paper / Midnight | `#FFFDF9` | `#132036` | 浅色填充与高光、深色内部切割线 |

> 画布底色（`#EDEDED` / `#0E0F12`）与选区指示蓝（`#2C6E96`）刻意不随皮肤着色，确保漫画黑白层次校对准确。

---

## 图标规范与渲染约束

- **多色直出**：`icons/light/` 与 `icons/dark/` 均为完整多色 SVG，直接由 `QtSvg` 渲染，**不经过**基础主题的单色着色管线。
- **SVG 兼容性**：仅使用标准 SVG 1.2 Tiny 基本图元（`<path>` / `<circle>` / `<rect>` / `<polygon>`），显式声明 `width="24" height="24" viewBox="0 0 24 24"`、统一 `1.75px` 主线宽与圆角线帽/连接（`stroke-linecap="round" stroke-linejoin="round"`），已全部通过 `PySide6.QtSvg.QSvgRenderer` 加载与渲染校验。
- **零 Emoji 约束**：换装通知卡片统一使用 `tree.svg` 矢量图标，严禁在界面文本中混入彩色 emoji（见计划 §6.3）。

---

## 使用边界

- **允许落点**：顶栏装饰、分区标题侧翼、导航与页签指示、七节点工作流、空状态插画、完成庆祝层、换装通知卡片、窗口/任务栏限定图标（皮肤开启时通过 `setWindowIcon` 切换，关闭时还原 `assets/ComiTrans.ico`）。
- **严禁落点**：漫画原稿画布页面像素、译文输入框、日志正文、表单编辑区与最终导出图片均保持**零装饰**，本资产包不改变任何图像处理、排版或导出逻辑。

---

## 许可说明

- 本目录下的 SVG 矢量图标、圣诞帽合成图标及说明文档为 ComiTrans 项目原创界面资产，遵循本仓库根目录许可证（LICENSE）发布。
- `app-icon/comitrans-xmas.ico` 基于仓库原有 `assets/ComiTrans.ico` 叠加原创矢量圣诞帽合成，继承原应用图标的权利归属与仓库许可。
- `illustrations/` 下两张卷首插画为本皮肤专属生成的原创装饰素材，完整提示词与后处理记录见 [`illustrations/README.md`](./illustrations/README.md)，随 ComiTrans 仓库一并授权使用。
