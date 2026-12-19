# LangGraph 研究助手（Research Assistant MVP）

> 一个只做**研究助手窄场景**的 Agent：研究问题 → 拆解检索 → 联网搜索/抓取 → 提取证据 →
> 生成带引用的报告 → **三处人工确认** → 发邮件 / 存 Notion → 输出最终结果。
>
> 14 节点 LangGraph 图 · 3 次 human-in-the-loop · 引用可回溯 · 断点恢复 · 可观测 Trace/成本 · 本地知识库 RAG

**当前状态**：380 个测试全绿 · 9 项功能验收 9/9 · 知识库验收 6/6 · 真实联网 40 题评测已完成

---

## 目录

- [这是什么](#这是什么)
- [3 分钟跑起来](#3-分钟跑起来)
- [界面与用法](#界面与用法)
- [核心能力](#核心能力)
- [架构与流程](#架构与流程)
- [评测数据](#评测数据)
- [环境变量](#环境变量)
- [接口](#接口)
- [测试与验收](#测试与验收)
- [目录与文档](#目录与文档)
- [已知限制](#已知限制)
- [常见问题](#常见问题)

## 这是什么

一个**可运行的 MVP，不是通用 Agent 框架**：工具固定 5 个，写操作必须人工确认，
没有来源时宁可写「未找到可靠来源」也不编造。同一个图有两个入口：

- 命令行：[`main.py`](main.py)
- 网页版：[`web.py`](web.py)（FastAPI）+ [`index.html`](index.html)（单页前端）

两者共用同一张图、同一套工具与写操作门禁。

**五个亮点**：

1. **Human-in-the-loop**：草稿、发邮件前、存 Notion 前共 3 次 `interrupt`，`Command(resume=...)` 恢复；
2. **引用闭环**：`[S#]` 角标 → 逐字校验证据 → 报告 URL 白名单清洗 → 无来源兜底，四重防编造；
3. **研究 + 报告双层质量闭环**：子问题覆盖率/缺口补检 + 证据卡片化/大纲/引用硬校验；
4. **可恢复、可观测**：SQLite checkpointer 断点恢复、节点级 Trace 与 token/成本归因；
5. **知识库 RAG**：BM25 + 可选向量 + RRF，命中片段以 `kb://` 来源进入同一套引用链路。

技术栈：Python 3.14 · LangGraph（`StateGraph` / `interrupt` / `SqliteSaver`）· Function Calling
（OpenAI / 兼容网关）· FastAPI · 原生 HTML/CSS/JS（无构建）· SQLite。

![一键启用启动页](原型图/web-ui-launch.png)

## 3 分钟跑起来

### 方式 A：网页版（推荐）

```bash
# 1) 装依赖（Python 3.11+）
python -m venv .venv
.venv\Scripts\activate            # Windows；macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 2) 一键启动（Windows：起后端 + 自动打开启动页）
start.bat
# 或者手动：
python web.py                     # 打开 http://127.0.0.1:8000
```

> `start.bat` 会在 8000 被其他服务占用时自动改用下一个空闲端口，并打印“本次端口”；
> 也可以手动指定：`set AGENT_WEB_PORT=8001` 后再运行。

浏览器会打开**一键启用启动页**：点「🚀 一键启用」→ 进入主界面并**自动弹出模型设置**，
填 Key（或点「跳过设置，直接进入」用离线模式）→ 输入问题 → 开始研究。

### 方式 B：命令行

```bash
python main.py "LangGraph 如何实现人工中断？"          # 交互式三次人工确认
python main.py "LangGraph 如何实现人工中断？" --auto   # 演示/CI：自动批准
```

### 没有 LLM Key 也能跑

不配置 Key 时自动进入 `offline` 模式：启发式规划 + 逐句摘录证据 + 模板报告，
仍会**真实联网**搜索/抓取，引用同样可回溯。适合先看流程。

### 接入真实模型

复制模板并填 Key（`.env` 已 gitignore；也可以完全跳过 `.env`，在网页右上角「模型设置」里填）：

```bash
copy .env.example .env            # macOS/Linux: cp .env.example .env
```

| 服务 | `OPENAI_BASE_URL` | `OPENAI_MODEL` 示例 |
| --- | --- | --- |
| OpenAI 官方 | 留空（默认 `https://api.openai.com/v1`） | `gpt-4o-mini` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| 通义千问 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| 智谱 GLM | `https://open.bigmodel.cn/api/paas/v4` | `glm-4-flash` |
| 本地 Ollama | `http://127.0.0.1:11434/v1` | `qwen2.5:7b` |

```bash
python check_llm.py               # 真实调用一次，确认 Key/Base URL/模型可用
```

> 改 `.env` 后必须重启 `web.py`；网页里填的 Key 只存后端进程内存，重启失效、不回传明文。

## 界面与用法

> 界面为 2026-12 视觉重做后的浅色 Paper Studio 版（见
> [开发文档/视觉重做CHANGELOG.md](开发文档/视觉重做CHANGELOG.md)）；下面截图已按新 UI 重拍
> （Chrome headless / CDP 驱动，来自真实运行页面）。

![首页：搜索式入口](原型图/web-ui.png)

页面分两种形态：**首页**是搜索式入口（居中大标题 + 玻璃搜索台 + 四张能力卡）；
点「开始研究」或打开历史会话后自动切到**工作区**——首页内容收起，只留一条问题输入 + 流水线卡片，
「开始新的研究」会回到首页。

网页端一次研究的流程：

1. 输入问题 → **开始研究**（实时日志 + 14 段进度条）；
2. **草稿确认**：通过并继续 / 填修改意见重新生成 / 终止；
3. **邮件确认**：就地改收件人、主题 → 发送 或 跳过；
4. **Notion 确认**：就地改标题、标签 → 保存 或 跳过；
5. **最终结果**：报告（可下载 Markdown）、来源、证据表、写操作结果、错误与降级、完整日志。

**执行进度**：14 段节点格子逐个点亮 + 阶段表情/文案 + 百分比；「收起日志 / 展开日志」只折叠日志表，
进度条始终可见。补检回环只增不减，不会倒退。

![执行进度](原型图/web-ui-progress.png)

**历史会话**：列表可「继续审批 / 查看 / 删除」；删除会同时清理该会话的 checkpoint。
执行中后端退出/断网时，进度**冻结标红**（`已中断 · 第 N/14 步`），并出现「会话未完成」卡片
（重新开始 / 删除），不会伪装成“完成”。

![历史会话：中断状态与删除](原型图/web-ui-history-delete.png)

![后端被杀后的中断态](原型图/web-ui-interrupted.png)

**报告阅读页**：终稿卡点「阅读报告页」或直接访问 `/report/<thread_id>`。三栏：目录 / 正文 / 证据。
正文里的 `[S#]` 可点，右侧高亮对应证据卡；点证据卡会反查正文并高亮引用处。左栏附带覆盖度、
引用校验与告警；支持字号 S/M/L（记住选择）、打印/导出 PDF（白底单栏）、复制链接、下载 Markdown。

![报告阅读页](原型图/web-ui-report.png)

**多轮追问**：终稿卡或报告页点「继续追问」，输入框上方会出现「基于上一轮结论追问」提示，
新一轮会把上一轮结论摘要作为上下文注入（后端 `parent_thread_id`），历史列表里也能看到追问链。

![多轮追问](原型图/web-ui-followup.png)

**取消运行**：15~30s 的研究过程中，进度卡右上角有「取消运行」。取消是协作式的——
只在**节点边界**生效（不会强杀线程、不会留下半写状态），界面会显示「已取消 · N%」而不是误报成连接中断。

![取消运行](原型图/web-ui-cancelled.png)

**历史检索**：历史会话支持按关键词（问题 / 会话号）搜索和按状态筛选。

![历史检索](原型图/web-ui-history-search.png)

**成本看板**：右上角「成本」打开近 7/30 天的运行数、模型调用、token 与成本聚合（按模型 / 按天）。

![成本看板](原型图/web-ui-cost.png)

**导出 Word**：终稿卡与报告页都能「下载 Word」，导出的 `.docx` 含标题、指标、正文、表格与证据表附录。

**报告对比**：多轮追问生成的报告，可在报告页点「与上一轮对比」看正文增删（红绿差异，不含来源列表）。

![报告对比](原型图/web-ui-report-diff.png)

**知识库面板**：模型设置弹层里能看到知识库文档数/分块数/是否启用向量，并一键「重建索引」。

![知识库面板](原型图/web-ui-kb.png)

**模型设置**：提供方预设、Key 掩码显示、测试连接、保存到进程内存、清除运行时配置。

![模型设置面板](原型图/web-ui-settings.png)

**深链参数**：`?settings=1` 打开设置、`?history=1` 打开历史、`?session=<thread_id>` 加载会话、
`?q=...&autostart=1` 自动开始；直接双击 `index.html`（`file://`）进入静态演示模式。

## 核心能力

| 能力 | 做了什么 |
| --- | --- |
| 研究质量闭环 | 子问题覆盖度 → 缺口补检（最多再 1 轮）→ 自适应抓取 → 内容指纹去重 → claim→quote 支持校验 |
| 抓取失败降级 | 剔除视频站/搜索引擎聚合页 → 正文全失败时用**搜索摘要**拼“摘要级证据”（标注未抓正文、需复核原文），不再直接交白卷 |
| 代码与内页优先 | 抓取保留 `<pre>` 代码块（``` 围栏）；How 问题自动补「代码示例」+「site: 官方文档」查询（site: 0 结果自动回退）；官方文档内页加权、站点首页降权 |
| Prompt 护栏 | 知识库防污染（外部产品问题不召回项目文档）、对比报告强制表格与冲突消解、正文 ≤1000 字且同一事实最多两次（超长确定性压缩） |
| 防幻觉 | 报告数字必须能在证据中找到（无证据数字/年份自动删除或纠正）；表格行必须有引用，否则删除；词典/翻译/搜索聚合页不进证据 |
| 争议/市场模板 | 争议类强制正反两方观点 + 证据强度 + 趋势判断；市场类强制数据表（指标/数值/年份/口径/来源）+ 玩家/驱动/风险；中文问题优先中文查询并补意图词 |
| 覆盖率与证据召回 | 覆盖率按「主题 + 方面」两层判定（数据要数值、玩家要竞争信号…），修掉 1 条证据 5/5 的假阳性；「局限」小节与未覆盖子问题强制对齐；LLM 漏提取的来源用启发式摘录兜底（语言对齐、≥2 个关键词命中、目录页过滤，最多 2 条） |
| 报告质量闭环 | 证据卡片化（子问题/类型/营销标记/去重）→ 大纲分节 → 分节写作（摘要三段式 + 推演）→ 引用硬校验（重写更差则丢弃） |
| 人工审批与写门禁 | 3 次 `interrupt`；`human_approved=True` 只出现在 `execute_actions`；未确认直接 `WriteActionNotApproved` |
| 会话持久化与多轮 | SQLite checkpointer 断点恢复 + 会话索引；`parent_thread_id` 注入上一轮结论（≤1200 字） |
| 可观测 | 节点 Span（耗时/token/成本）、价目表最长前缀匹配、未知模型标「估算」、`/api/trace` 与成本汇总 |
| 知识库 RAG | 标题分块（800/120 重叠）→ BM25（中文 bigram）→ 可选向量 → RRF；无 Key 自动降级 BM25 |
| 知识库防污染 | 外部产品/对比问题默认不召回本地项目文档（问题带“本项目/我们的方案”才保留）；证据标注「本地项目文档」，Prompt 禁止把它当外部产品的通用结论 |
| 对比报告 | 对比/选型类问题自动注入专属指令：强制 Markdown 对比表格（≥3 个维度）、禁止张冠李戴、冲突要官方与第三方两说、缺证据写「证据不足」；缺表格会被 `draft_review` 判不合格 |
| 篇幅与去重 | Prompt 约束正文 ≤1000 字、同一事实全文最多两次；`draft_review` 记 `report_too_long` / `repeated_fact` 并触发压缩重写 |
| 性能 | 搜索/抓取 TTL 缓存（默认 24h）+ 并发抓取（默认 3）：同一问题二次运行实测 23.8s → 3.4s；报告分节并发写作（默认 3）；LLM 长输出单独超时分档，超时不再被重试放大（一次 30s 曾被放大成 121s，证据提取因此从 121s 降到 33s）；总耗时拆成「计算」与「人工确认等待」展示；真实 LLM 端到端实测 48.4s（3 页、1 轮） |
| 写操作可靠性 | 写操作审计表 + 幂等键：同一运行里重复执行不会重复发邮件/重复写 Notion；失败允许重试 |
| 交付物 | Markdown / Word（`.docx`）/ 打印 PDF / 报告阅读页 / 多轮报告 diff / 历史检索 / 成本看板 |
| 来源侧边预览 | 点报告/证据/来源清单里的链接，从**右侧抽屉**打开来源网页（iframe），**不跳新标签页**；左边缘可拖动调宽并记住宽度（双击复位），页面按桌面宽度渲染、可横向滚动，也可一键「适应宽度」；支持 Esc / 遮罩 / 关闭按钮、复制链接；`kb://` 显示说明；站点禁止嵌入时提示复制链接；打印时隐藏 |

更细的实现记录见 [开发文档/OPTIMIZATION.md](开发文档/OPTIMIZATION.md)，
防编造/重试/编码/报告生成的细节见 [开发文档/质量与可靠性设计.md](开发文档/质量与可靠性设计.md)。

![调用链 Trace](原型图/web-ui-trace.png)

![知识库来源](原型图/web-ui-rag.png)

## 场景 Profile（技术选型）

同一张 14 节点图，通过 `config/profiles.json` 切换场景参数；**不传 profile 时行为与之前完全一致**。

| profile | 定位 | 关键差异 |
| --- | --- | --- |
| `auto` | 现状基线 | 沿用现有技术/对比/市场/争议判定，报告 ≤1000 字 |
| `tech` | 技术选型与开发指南 | 4 个子问题 / 5 条检索 / 6 页（硬上限 10）、官方文档索引（llms.txt/sitemap）优先、GitHub 官方仓库检索、官方站与 GitHub 查询兜底、相关性门（拒绝污染的 Bing 结果）、官方域名加权、证据带 `tech_kind/version/applies_to`、报告 ≤1600 字、压缩保留代码块、对比题强制表格、代码块/对比表兜底、Reader 抓取降级 |

用法：

```bash
# 网页：请求里带 profile（不传则 auto）
curl -X POST http://127.0.0.1:8000/api/research \
  -H "Content-Type: application/json" \
  -d '{"question":"Chroma 和 Milvus 怎么选型？","profile":"tech"}'

# 命令行
python main.py "Chroma 和 Milvus 怎么选型？" --profile tech

# 全局默认（也可以按次覆盖）
set AGENT_PROFILE=tech        # Windows
export AGENT_PROFILE=tech     # bash
```

- 配置校验失败时启动告警并回退 `auto`，不会让服务起不来；未知 profile 的请求返回 `400`；
- 网页版：问句下方新增「研究场景」下拉（默认“自动”），选项来自 `GET /api/profiles`，
  刷新后记住选择；报告详情页会显示本次使用的 `profile_id`；
- 自动路由：设置 `AGENT_PROFILE_AUTO_ROUTE=1` 后，未显式指定场景的问题会按 `match` 正则自动匹配
  （如含 LangChain/Chroma/选型 等技术词 → `tech`），命中不了仍走 `auto`；显式请求或 `AGENT_PROFILE`
  仍然优先（不会覆盖用户选择）；
- 数值优先级：显式环境变量（与内建默认不同）> profile > 内建默认。例如临时压测可设
  `AGENT_REPORT_MAX_CHARS=400`，会覆盖 tech 的 1600；
- 检索与抓取加固（2026-12-19）：Bing 默认 `cn.bing.com` + 跳转解码 + 结果相关性门；
  含 `github` 的查询走 GitHub 仓库检索拿官方仓库；直连失败（5xx/JS 空页/SSL）时用 Reader 代理降级；
  `meta refresh` 跳转壳页自动跟随；失败域名会扩大抓取尝试上限。详见
  [开发文档/检索与抓取加固.md](开发文档/检索与抓取加固.md)；
- 场景二评测集：`evaluation/datasets/tech_selection.jsonl`（20 题，官方域名/版本字段），
  跑法 `python evaluation/run_eval.py --mode mock --tag tech_mock --profile tech --dataset evaluation/datasets/tech_selection.jsonl`。

设计说明见 [开发文档/场景Profile设计.md](开发文档/场景Profile设计.md)。

## 架构与流程

```mermaid
flowchart TD
    A[receive_question] --> B[plan_research]
    B --> C[search_web]
    C --> D[fetch_pages]
    D --> K[retrieve_knowledge]
    K --> E[summarize_sources<br/>证据卡片化]
    E --> Q{check_coverage}
    Q -- 覆盖不足 --> C
    Q -- 覆盖达标 --> O[plan_outline]
    O --> F[draft_report<br/>分节写作]
    F --> R[draft_review<br/>引用硬校验]
    R --> G{human_review_draft<br/>interrupt ①}
    G -- 通过 --> H{human_confirm_actions<br/>interrupt ②③}
    G -- 修改意见 --> O
    G -- 终止 --> J[finalize]
    H --> I[execute_actions<br/>human_approved=True]
    I --> J
```

| # | 节点 | 作用 |
| --- | --- | --- |
| 1 | `receive_question` | 校验问题、记录 LLM 模式、token 基线 |
| 2 | `plan_research` | Function Calling/JSON/启发式生成 2~3 条 query + 3~5 个子问题 |
| 3 | `search_web` | 多提供方搜索（Bing/360/DDG/Wikipedia）、URL 去重、多轮合并 |
| 4 | `fetch_pages` | 自适应页数、候选重排、编码/正文清洗、URL + 内容指纹去重 |
| 5 | `retrieve_knowledge` | 知识库混合检索，命中转 `kb://` 来源 |
| 6 | `summarize_sources` | 提取证据 + claim 校验 + 证据卡片化 |
| 7 | `check_coverage` | 子问题覆盖度；不足时生成缺口 query（最多补 1 轮） |
| 8 | `plan_outline` | 按子问题排大纲并分配 `[S#]`；改稿先改大纲 |
| 9 | `draft_report` | 分节写作：摘要三段式、关键发现程序生成、推演带【推断】 |
| 10 | `draft_review` | 引用/结构硬校验 → 最小改动重写（更差则丢弃）→ 程序修复 |
| 11 | `human_review_draft` | **interrupt ①**：通过 / 修改 / 终止 |
| 12 | `human_confirm_actions` | **interrupt ②③**：发邮件前、存 Notion 前分别确认 |
| 13 | `execute_actions` | 只对已确认动作调用写工具 |
| 14 | `finalize` | 最终报告、来源、证据、覆盖率、token/成本/耗时、日志摘要 |

**关键机制**：

- 图编译时挂 `SqliteSaver`（`data/checkpoints.sqlite`），重启后同一 `thread_id` 可 `resume`；
- 两条条件回环：覆盖不足回搜索、草稿被修改回大纲；
- 写操作门禁统一在 `tools.call_tool()`，`execute_actions` 是唯一传 `human_approved=True` 的地方；
- 模型不可用时全链路降级（规划/证据/报告都有离线兜底），不会让图崩掉。

**目录结构**（细节见 [backend/README.md](backend/README.md)、[frontend/README.md](frontend/README.md)）：

```
.
├── graph.py / state.py / tools.py / llm_client.py / prompts.py …  # Agent 核心（14 节点）
├── web.py / index.html / launch.html / start.bat                  # 网页入口与启动
├── quality.py / reporting.py / rag.py / tracing.py / persistence.py
├── 原型图/ 开发文档/  frontend/ backend/ docs/                     # 截图 / 开发文档 / 代码索引
├── evaluation/ knowledge/ config/ data/ logs/ outbox/             # 评测 / 知识库 / 配置 / 运行产物
└── tests/                                                          # 23 文件 / 166 用例
```

## 评测数据

真实联网 40 题（`real_p0`，离线 LLM + 真实检索）：

| 指标 | 结果 |
| --- | --- |
| 任务成功率 | **85.0%**（多跳 70.0%、对比 70.0%） |
| 引用可追溯 / 可点击 | **100% / 100%** |
| 工具调用正确率 | 90.0% |
| 子问题证据覆盖率 | 51.2% |
| 证据断言支持率 | 99.4%（规则代理） |
| 平均检索轮次 | 1.68 |
| 平均 / P95 延迟 | 15.6s / 26.7s |

mock 流水线基线：成功率 100%、覆盖率 90%、支持率 100%、延迟 21ms。

> **口径说明**：以上是“离线启发式 LLM + 真实联网”的结果，token/成本为 0，不代表真实模型写作质量。
> 完整表格、失败案例、消融与指标定义见 [开发文档/评测方法.md](开发文档/评测方法.md) 与
> [开发文档/eval_report.md](开发文档/eval_report.md)。

## 环境变量

复制 `.env.example` 为 `.env` 后按需修改；网页「模型设置」可覆盖 Key/Base/模型（仅进程内存）。

| 常用变量 | 说明 |
| --- | --- |
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL` | 模型接入；Key 留空进入离线模式 |
| `AGENT_LLM_MODE` | `auto`（默认）/ `openai` / `offline` |
| `AGENT_WEB_PORT` | 网页端口，默认 `8000`；`start.bat` 在端口被占用时会自动顺延到下一个空闲端口 |
| `AGENT_CHECKPOINT_DB` / `AGENT_SESSIONS_DB` | 默认 `data/checkpoints.sqlite` / `data/sessions.sqlite` |
| `AGENT_KB_DIR` / `AGENT_KB_INDEX` | 知识库目录（默认 `knowledge/`）/ 索引缓存（`data/kb_index.json`） |
| `AGENT_LOG_DIR` / `AGENT_TRACE_DIR` | 日志与 trace 目录，默认 `logs` |
| `AGENT_OUTBOX_DIR` | dry-run 输出目录，默认 `outbox` |
| `AGENT_CACHE_ENABLED` / `AGENT_CACHE_TTL` | 搜索/抓取缓存开关（默认 1）/ TTL 秒数（默认 86400） |
| `AGENT_FETCH_CONCURRENCY` | 并发抓取数，默认 3；设 1 完全退回串行 |
| `AGENT_WRITE_IDEMPOTENT` / `AGENT_WRITE_AUDIT_DB` | 写操作幂等开关（默认 1）/ 审计库路径（默认 `data/write_audit.sqlite`） |

<details>
<summary>完整环境变量表（点击展开）</summary>

| 变量 | 说明 |
| --- | --- |
| `OPENAI_API_KEY` | OpenAI 或兼容服务 Key；留空自动离线 |
| `OPENAI_BASE_URL` | 兼容 OpenAI 的网关地址，可留空 |
| `OPENAI_MODEL` | 模型名，默认 `gpt-4o-mini` |
| `AGENT_LLM_MODE` | `auto` / `openai` / `offline` |
| `AGENT_MAX_PAGES` / `AGENT_MAX_PAGES_HARD` | 基础抓取页数 3 / 自适应硬上限 6 |
| `AGENT_MAX_RETRIEVAL_ROUNDS` | 总检索轮次上限，默认 2 |
| `AGENT_COVERAGE_MIN` / `AGENT_COVERAGE_THRESHOLD` | 触发补检 0.75 / 单子问题覆盖阈值 0.6 |
| `AGENT_MAX_GAP_QUERIES` | 一次补检最多几条 query，默认 2 |
| `AGENT_EVIDENCE_MAX` / `AGENT_EVIDENCE_PER_SOURCE` | 离线证据总条数/每来源条数，16 / 3 |
| `AGENT_TOOL_MAX_ATTEMPTS` / `AGENT_RETRY_BASE_DELAY` | 重试次数 3 / 退避基数 0.5s |
| `AGENT_SEARCH_PROVIDERS` | 搜索提供方顺序，默认 `bing,so360,duckduckgo,wikipedia` |
| `AGENT_SEARCH_TIMEOUT` / `AGENT_FETCH_TIMEOUT` / `AGENT_SUMMARIZE_TIMEOUT` | 单次工具预算 20 / 15 / 75s（证据提取是长输出 LLM 调用） |
| `AGENT_SEARCH_NODE_BUDGET` / `AGENT_FETCH_NODE_BUDGET` | 节点时间预算 40 / 45s |
| `AGENT_FETCH_MAX_ATTEMPTS` | 抓取阶段最多尝试 URL 数，默认 8（成功 3 个即止） |
| `AGENT_PROVIDER_FAILURE_LIMIT` | 提供方连续失败几次后跳过，默认 2 |
| `AGENT_MOJIBAKE_RATIO` | 乱码段落丢弃阈值，默认 0.3 |
| `AGENT_LLM_TIMEOUT` / `AGENT_LLM_TIMEOUT_LONG` | 单次 LLM 超时 30s / 长输出调用 75s（超时不再叠加格式回退重试） |
| `AGENT_DRAFT_CONCURRENCY` | 报告分节并发度，默认 3（夹取 1~4） |
| `AGENT_REPORT_MAX_CHARS` | 报告正文字数上限，默认 1000（超出记 `report_too_long` 并压缩） |
| `AGENT_DRAFT_REVIEW` | 草稿引用/结构校验开关，默认 1（含对比表格、篇幅、重复事实检查） |
| `AGENT_PRICE_INPUT_PER_MTOK` / `AGENT_PRICE_OUTPUT_PER_MTOK` | token 单价（元/百万），1.0 / 4.0 |
| `AGENT_LINK_CITATIONS` | `[S#]` 是否可点击，默认 1；0 用于消融 |
| `AGENT_PLAN_SUB_QUESTIONS` | 是否生成子问题，默认 1；0 用于消融 |
| `DEFAULT_EMAIL_TO` | 邮件默认收件人 |
| `SMTP_HOST/PORT/USER/PASSWORD/FROM` | 配置后真实发信，否则 dry-run 落盘 |
| `NOTION_TOKEN` + `NOTION_PAGE_ID`/`NOTION_DATABASE_ID` | 配置后真实写 Notion，否则 dry-run |
| `AGENT_OUTBOX_DIR` | dry-run 输出目录，默认 `outbox` |
| `AGENT_LOG_DIR` | JSONL 日志目录，默认 `logs` |
| `AGENT_AUTO_APPROVE` | `1` 时自动批准（仅演示/CI） |
| `AGENT_WEB_PORT` | 网页端口，默认 `8000`；`start.bat` 在端口被占用时会自动顺延到下一个空闲端口 |
| `AGENT_CHECKPOINT_DB` / `AGENT_SESSIONS_DB` | SQLite 路径（断点恢复 / 历史列表） |
| `AGENT_TRACE_DIR` | Span 落盘目录，默认跟随 `AGENT_LOG_DIR` |
| `AGENT_KB_DIR` / `AGENT_KB_INDEX` / `AGENT_KB_TOP_K` | 知识库目录 / 索引缓存 / 返回片段数 6 |
| `AGENT_KB_CHUNK_SIZE` / `AGENT_KB_OVERLAP` | 分块 800 / 重叠 120 |
| `AGENT_EMBEDDING_MODEL` | embedding 模型，默认 `text-embedding-3-small`；失败降级 BM25 |
| `AGENT_EVIDENCE_CARDS` / `AGENT_EVIDENCE_CARDS_MAX` | 证据卡片化开关 / 上限 20 |
| `AGENT_DRAFT_SECTIONS_MAX` / `AGENT_DRAFT_REVIEW` / `AGENT_DRAFT_MAX_REWRITE` | 分节数 3 / 校验开关 / 重写次数 1 |
| `AGENT_CACHE_ENABLED` / `AGENT_CACHE_TTL` / `AGENT_CACHE_DB` | 缓存开关 1 / TTL 86400s / `data/cache.sqlite` |
| `AGENT_FETCH_CONCURRENCY` | 并发抓取数，默认 3（夹取 1~6） |
| `AGENT_WRITE_IDEMPOTENT` / `AGENT_WRITE_AUDIT_DB` | 写操作幂等 1 / `data/write_audit.sqlite` |

</details>

密钥优先级：**网页「模型设置」（进程内存）→ `.env` → 离线模式**；代码里没有硬编码 Key。

## 接口

<details>
<summary>完整接口表（点击展开）</summary>

| 接口 | 说明 |
| --- | --- |
| `POST /api/research` | 启动一次研究，返回第一次中断或最终结果（可带 `parent_thread_id`） |
| `POST /api/resume` | 提交人工确认，返回下一次中断或最终结果 |
| `POST /api/research/stream` / `POST /api/resume/stream` | 同上，NDJSON 流式：`start` → `log`… → `result` / `error` / `cancelled` |
| `GET /api/sessions?limit=20&q=&status=` | 历史会话列表（关键词匹配问题/会话号，可按状态筛选） |
| `GET /api/sessions/{thread_id}` | 加载单个会话（含中断载荷、`parent_thread_id`） |
| `DELETE /api/sessions/{thread_id}` | 删除会话（索引 + 该 thread 的 checkpoint/writes） |
| `POST /api/sessions/{thread_id}/interrupt` | 把 `running` 会话标成 `interrupted` |
| `POST /api/sessions/{thread_id}/cancel` | 请求取消运行（协作式：下一个节点边界生效） |
| `GET /api/sessions/{thread_id}/diff` | 本轮报告与上一轮（parent）的正文差异 |
| `GET /api/sessions/{thread_id}/export.docx` | 导出 Word（未装 `python-docx` 时 503） |
| `GET /api/kb` / `POST /api/kb/reindex` | 知识库统计与文档列表 / 删除索引缓存并重建 |
| `GET /api/health` | 健康检查、LLM 模式/模型、持久化方式 |
| `GET /api/trace/{trace_id}` | 节点级调用链：耗时 / token / 成本 / 错误 |
| `GET /api/cost/summary?days=7` | 按天/按模型聚合成本 |
| `GET/POST/DELETE /api/config`、`POST /api/config/test` | 模型配置（掩码、测试连接、清除） |
| 页面路由 | `/` 启动页、`/launch` 启动页、`/index.html` 主界面、`/app` 主界面、`/report/<thread_id>` 报告阅读页 |

> 流式终态：正常完成推 `result`，后端异常推 `error`，用户取消推 `cancelled`（会话状态记为 `cancelled`）。

</details>

请求/响应字段、流式事件结构、人工确认载荷与错误码见 **[开发文档/接口文档.md](开发文档/接口文档.md)**；
数据库表结构见 [开发文档/数据库设计文档.md](开发文档/数据库设计文档.md)。

## 测试与验收

```bash
pytest -q                              # 380 passed
python evaluation/acceptance_check.py  # 9/9（生成 FUNCTIONAL_ACCEPTANCE.md）
python evaluation/kb_check.py          # 6/6（只给 knowledge/、不联网）
```

测试分层、验收对照表与夹具说明见 [开发文档/测试与验收.md](开发文档/测试与验收.md)。

## 目录与文档

| 位置 | 内容 |
| --- | --- |
| [原型图/](原型图/) | 22 张页面原型/界面截图（含索引） |
| [开发文档/](开发文档/) | 接口文档、前端契约、视觉重做需求、数据库设计、质量与可靠性设计、测试与验收、评测方法、优化记录、验收/评测报告 |
| [frontend/](frontend/) · [backend/](backend/) | 前端/后端代码索引（代码仍在根目录） |
| [tests/](tests/) | 51 个测试文件 / 380 用例 |
| [PROJECT_SUMMARY.md](PROJECT_SUMMARY.md) | 项目快照（架构、能力矩阵、限制） |
| [docs/](docs/) | 已迁移，仅指向 原型图/ |

## 已知限制

- **单机原型**：SQLite 单写者，多实例需换 `PostgresSaver`；无鉴权/限流，只监听 `127.0.0.1`。
- **写操作默认 dry-run**：未配置 SMTP/Notion 时只落盘 `.eml` / `.md`。
- **检索质量是瓶颈**：真实评测子问题覆盖率 51.2%，主要卡在对比题只抓到一方、站点 403/521/JS 空页。
  正文全抓不到时会降级用**搜索摘要**：证据标注「仅摘要、未抓正文、需复核原文」，
  报告中会写明来源数/摘要条数，不会把摘要当全文证据。
- **规则代理指标**：覆盖率/支持率是词面与规则判断，不是语义蕴含，不能替代人工抽检。
- **延迟**：首次单题约 15~30s（真实联网）；同一问题二次运行命中缓存可降到 ~3s。
- **取消是协作式的**：只在节点边界生效（当前节点若在 HTTP 预算内，最迟约 15~20s 停下），不强杀线程。
- **中断后只能重跑**：checkpoint 只保证人工审批点可恢复；进程在普通节点执行中被杀只能重跑或删除会话。
- **真实 LLM 未全量评测**：40 题仍是离线 LLM + 真实联网；`glm-4-flash` 等免费模型成本真实为 0。
- **知识库规模**：纯 Python 余弦，约 1 万 chunk 上限；embedding 需服务支持 `/embeddings`。
- **Word 导出依赖可选包**：需要 `python-docx`（已写进 `requirements.txt`）；未安装时导出接口返回 503，其它功能不受影响。
- **缓存/审计是运行产物**：`data/cache.sqlite`、`data/write_audit.sqlite` 会随使用增长，长期运行需要清理策略。
- **报告 diff 只看正文**：不比较来源清单，且最多返回 200 行差异（超出会标记截断）。
- **场景 profile**：`auto` 为现状基线；`tech` 已完成两轮 20 题真实联网评测（见
  [场景二评测结果.md](开发文档/场景二评测结果.md)）：v1 成功 20/20、官方源 5.7%、平均 139.5s；
  检索/抓取加固后 v6 成功 19/20（T18 根因已修复并重跑成功）、**官方源 48.4%**、对比表格 5/5、
  证据 67→103、平均 110.2s；v7 前 14 题 14/14 成功、抓取来源官方占比 76.2%（日志口径）。
  当前主要瓶颈转为**证据抽取条数**（T01/T05/T14 仅 1 条）与 OpenAI 官方文档缺失。
  报告字数、页数等参数仍可先用环境变量做消融，再回写 `config/profiles.json`。

完整清单见 [PROJECT_SUMMARY.md](PROJECT_SUMMARY.md) §9。

## 常见问题

**Q：双击 `start.bat` 后浏览器打不开 / 提示连接不到后端**
常见原因是 **8000 端口已被别的本地服务占用**（例如另一个 FastAPI 项目），`web.py` 绑定失败退出。
新版 `start.bat` 会自动从 8000 起找空闲端口，并在窗口里打印“本次端口”，按那个端口访问即可；
也可以手动指定：`set AGENT_WEB_PORT=8001` 后运行 `start.bat`。
若手动 `python web.py`，默认仍是 8000，需要先释放 8000 或自己设置环境变量。
可访问 `http://127.0.0.1:<端口>/api/health` 确认后端是否起来。

**Q：`ModuleNotFoundError: No module named 'fastapi'`**
运行 `web.py` 的解释器不是项目 `.venv`。`web.py` 会自动尝试切到 `.venv`；手动方式：
`.\.venv\Scripts\python.exe web.py`。

**Q：页面一直显示「正在检索、抓取并总结证据…」**
流式接口每完成一步就会出现一行日志。若 20 秒内一行都没有，检查终端里 uvicorn 是否还在、
端口是否被占用；可用 `AGENT_SEARCH_TIMEOUT` / `AGENT_FETCH_NODE_BUDGET` 收紧预算。

**Q：改了代码/配置但页面没变化**
`uvicorn` 不是热重载，改 `web.py` 或 `.env` 后要重启；浏览器再 `Ctrl+F5` 强刷。

**Q：模型设置里保存了 Key，重启后又没了**
设计如此：Key 只存后端进程内存，不写 `.env`、不存浏览器；需要持久化请写 `.env`。

**Q：Windows 终端中文乱码**
先执行 `chcp 65001` 再运行。

---

> 文档分工：本 README 面向“快速了解与上手”；开发细节在 [开发文档/](开发文档/)；
> 项目全貌在 [PROJECT_SUMMARY.md](PROJECT_SUMMARY.md)。
