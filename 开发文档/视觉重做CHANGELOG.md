# Changelog — 视觉重做（Paper Studio · 方案 A）

> 基线：2026-11-25，`pytest -q` 300 passed。本次按**方案 A**交付：只重写视觉层，DOM 骨架 / 全部 126 个 DOM id / 95 个 JS 函数 / 契约文案零改动。

## 一、设计语言（新）

**方向 A「专业研究工具」· 浅色简约 · 1920×1080 桌面优先**

选择理由：研究报告工具的核心诉求是长时阅读 + 高信息密度，浅色中性底 + 单一靛蓝强调色比深色玻璃拟态对比度更稳（正文 ≥ WCAG AA 4.5:1），也更耐看、更简约。

### Token（全部集中在 `:root`，六类）

| 类别 | 内容 |
| --- | --- |
| 色彩 | 背景 `#f4f6fa` / 表面 `#fff` / 边框 3 档 `#e4e8f0 → #cdd5e3` / 文字 3 级 `#17202f · #3f4c63 · #78829a` / 主色 `#2563eb`（hover `#1d4ed8`）/ 语义色 ok 绿 · warn 琥珀 · error 红 · demo/info 蓝，均配 soft 底 + line 边框双 token |
| 字体 | 中文系统字体栈（PingFang SC / Microsoft YaHei UI / Segoe UI / system-ui）；阶梯 11/12/12.5/13/13.5/14/15/16/18/20/21/24/30；行高 1.7 |
| 间距 | 8px 基准（卡片 20×24、弹层 22×26、行 9-12） |
| 圆角 | 三档 `--radius-s 8 / m 12 / l 16`，按钮/胶囊 9/999 |
| 阴影 | 三档 `--shadow-s/m/l`，卡片静止 s、hover m、弹层 l |
| 动效 | `--dur .18s` / `--dur-slow .24s` + `--ease cubic-bezier(.3,.7,.4,1)`；`prefers-reduced-motion` 全量降级 |

## 二、改动区块

### index.html（4049 → 约 3700 行，仅替换 `<style id="theme-dark">` 内容）

- **顶栏**：深蓝渐变横幅 → 白底毛玻璃 sticky 头部 + 发丝分隔线；状态灯（online 绿脉冲 / offline 琥珀 / demo 蓝）改为彩色软底胶囊。
- **首页 landing**：hero 居中排版，主标题关键词渐变色 + 入场错峰浮现（0/.06/.12/.18s，≤450ms）；4 张能力卡 hover 抬升 2px；搜索台放大为视觉重心（44px 主按钮、放大镜图标内嵌、示例 chips）。
- **执行进度**：14 段节点格改为圆角胶囊条——done 实心靛蓝、active 流光扫过（1.4s 循环）、interrupted 红色闪烁；阶段表情保留轻微浮动；日志表粘性表头 + 斑马 hover。
- **三次确认卡 / 终稿卡**：指标网格化（`meta` 自动填充网格）、状态徽章带圆点语义色、证据卡 hover/active/flash 三态（角标 ↔ 证据联动高亮）。
- **报告页**：三栏 `248px / 1fr / 316px`；目录 active 左侧竖线 + 软底、H3 二级缩进；正文排版 1.85 行高、`[S#]` 角标胶囊化（hover 反色、is-active 外环、flash 动画）；引用校验/覆盖度 chips 语义色。
- **弹层**：backdrop 深色模糊 + 白色圆角面板 18ms 淡入上浮；Toast 深色胶囊底部滑入。
- **响应式**：1280（报告页两栏，证据区转横排网格）→ 1024 → 900/768 单栏；工作区小屏确认卡纵向。
- **打印**：`@media print` 白底单栏，隐藏目录/侧栏/工具条/顶栏/弹层。

### launch.html（仅替换 `<style>` 内容）

- 深色科技风 → 与主界面同源的浅色卡片：顶部渐变饰条、品牌胶囊、四步说明胶囊行、状态灯语义色、帮助面板 0fr→1fr 平滑展开。
- **JS 零改动**：一键启用 / 探活 / `file://` 降级 / 入场序列 / 深链（`?settings=1`、`?history=1`、`DEMO_URL`）全部保持原行为。

## 三、新设计组件

状态徽章（`.state.*` 六色）、分段进度（done/active/interrupted 三态 + 流光/闪烁动画）、语义 chips（覆盖度/引用校验）、引用角标（cite 三态）、证据卡（ev-*）、指标网格、diff 红绿行、trace 耗时条、成本条形、Toast、弹层入场动画、打印样式。

## 四、已知取舍

1. **`theme-dark` id 保留**：测试断言该字符串，新浅色主题仍沿用此 style id（仅语义名不匹配，无功能影响）。
2. 背景装饰（bars/glow-3/spill）在浅色下简化为两团极淡光斑，原 DOM 节点保留未删。
3. 方案 A 未动 DOM 骨架，故 hero 文案换行位置由文字自然换行，未做逐行排版控制。
4. 演示截图为 `file://` 静态演示；设置/成本弹层的接口数据需后端在线才有内容（弹层外观已验证）。
5. `pytest -q` 需在项目根目录（含 `tests/`、`web.py`）执行，本交付环境无测试工程，已用等价校验替代（见下）。

## 五、自检记录

| 检查项 | 结果 |
| --- | --- |
| 前端契约 §5/§6 全部 133 个 DOM id / 函数 / 文案字符串 | ✅ 逐条 grep 通过 |
| launch.html 14 个契约字符串（`launch-btn`/`一键启用`/`api/health`/`DEMO_URL` 等） | ✅ 通过 |
| 报告页脚本段只读（不含 `/api/research`、`/api/resume`、`/api/config`） | ✅ 通过 |
| 单 `<style id="theme-dark">` + 唯一内联 `<script>`、无 CDN/外链/构建 | ✅ 通过 |
| `node --check` 整段脚本 | ✅ 通过 |
| `renderMarkdown` 畸形表格 `"\| a \| b\nnext line"` 不死循环 | ✅ node 实测通过 |
| CSS 花括号平衡（index 467/467，launch 67/67）、HTML 标签平衡 | ✅ 通过 |
| 169 个 class 全覆盖（markup + JS 运行时注入） | ✅ 通过 |
| 浏览器实测（1920×993 视口，Chrome）：`file://` 首页 → 深链 `?q=&autostart=1` 自动开始 → 14 段进度 → 草稿通过 → 邮件确认 → Notion 确认 → 终稿卡 → 报告页三栏（角标/证据/字号/chips）→ 设置/成本弹层 → launch 页探活降级与帮助折叠 | ✅ 全流程可用，控制台无 JS 报错（仅 file:// 探活 CORS 预期报错，属原有行为） |

> （注：部分内容由豆包 AI 生成）

## 六、仓库集成验证（2026-12-06）

已把 `index.html` / `launch.html` 替换进仓库并做结构与回归核对：

- **改动范围核实**：与替换前逐字节比对，只有 `<style>` 内容变化（index 64,630 → 52,567 字符；
  launch 10,254 → 9,185 字符）；`<script>` 段与 `<body>` 标记**逐字节一致**；136 个 DOM id 不变。
- **测试**：`pytest -q` → **300 passed**；`evaluation/acceptance_check.py` → **9/9**；
  `evaluation/kb_check.py` → **6/6**；`node --check` 由测试覆盖。
- **页面冒烟**（离线后端 `web.py`，`/`、`/launch`、`/index.html`、`/app`、`/report/<id>` 均 200）；
  Chrome headless 截图复核首页、启动页、执行进度、模型设置、历史、报告阅读页，渲染正常，
  控制台无 JS 报错（仅一条既有的 “password not in form” DOM 提示）。
- **新基线**：`index.html` 3706 行 / 154,344 字符 / 165,163 字节；`launch.html` 486 行 /
  18,453 字符 / 19,829 字节。
- **截图**：`原型图/` 22 张已按新 UI 重拍（2026-12-06，见 §八）；
  `theme-dark` 这个 style id 名不副实，但为了测试断言保留。

## 七、后续功能增补：来源网页侧边抽屉（2026-12-06）

视觉重做后追加的一个交互改动（因此当前 `index.html` 不再是「只换样式」状态）：

- 新增 `<aside id="source-drawer">`：右侧滑出面板（标题 / URL / iframe / `kb://` 说明区 /
  复制链接 / 关闭按钮 / 拖拽手柄 / 横向滚动容器 / 「适应宽度」按钮），默认隐藏；
- 全局 click 委托拦截 `http(s)` / `kb://` 来源链接 → `preventDefault()` → 抽屉打开，
  **不跳转新标签页**；支持 Esc / 遮罩 / 关闭按钮；Ctrl/Cmd/Shift+点击仍交给浏览器；
- 站点禁止 iframe 嵌入时显示「复制链接到浏览器打开」提示；`kb://` 显示知识库片段说明；
- 打印时 `.src-drawer` 隐藏；来源链接保留真实 `href + target="_blank"` 作为无 JS 兜底；
- **可调宽 / 横向滚动（同日第二轮反馈）**：左边缘手柄拖动调宽（360px ~ 96vw，
  `localStorage["agent-source-drawer-width"]` 记住宽度，双击复位，键盘 ←/→ 可调）；
  iframe 按 1100px 桌面宽度渲染放在 `#source-drawer-scroll` 横向滚动容器里，页面显示不完整时
  可拖底部滚动条左右查看；「适应宽度 / 桌面宽度」一键切换（`agent-source-drawer-fit`）；
- 新增 `tests/test_source_drawer.py` 9 例；`pytest -q` → **309 passed**；
  CDP 实测：点链接后地址栏不变、抽屉打开、Esc 关闭、目录锚点不受影响；拖拽 210px 后
  640 → 847px 且写入 localStorage、滚动容器 clientWidth 846 < scrollWidth 1100 可横向滚动、
  「适应宽度」切换生效、双击复位 640px；
- 基线更新：`index.html` 4042 行 / 168,529 字符 / 150 个 id / 114 个函数。

## 八、原型图重拍（2026-12-06）

`原型图/` 22 张全部按新 UI（含来源抽屉）重拍，仍由 Chrome headless + CDP 驱动真实页面：

- **运行方式**：`web.py` 离线 LLM + 真实检索起本地服务；用 API 造出各状态的会话
  （已完成 / 待审批 / 中断 / 取消 / 终止 / 知识库证据 / 追问子会话），
  中断态用「开流后立即断开 → 服务端 finally 标 interrupted」，取消态用「运行中 POST cancel」；
  静态演示用 `file://index.html?q=…&autostart=1` 跑示例流程；
- **截图设置**：`Emulation.setEmulatedMedia` 强制 `prefers-reduced-motion: reduce`（避免入场动画半透明），
  toast 在截图前隐藏，整页截图前先滚回顶部（避免 sticky 顶栏出现在页面中间）；
- **文件变化**：新增 `web-ui-wide.png`（1920×1080 宽屏首页），删除 `web-ui-dark.png`
  （新设计没有深色主题），总数保持 22 张；`原型图/README.md` 同步更新；
- **覆盖状态**：首页（1440/1920）、启动页、启动页→设置、演示模式、执行进度（展开/收起）、
  历史/检索/删除确认、中断、取消、恢复、终稿元信息（终止态长状态）、追问、Trace、成本、
  模型设置、知识库面板、报告阅读页、报告 diff、知识库证据（RAG）；
- **检查**：逐张目检（顶栏/toast/sticky 遮挡/内容截断），`pytest -q` 仍 **309 passed**（截图不改代码）。


