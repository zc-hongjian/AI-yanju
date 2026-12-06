# 研究助手项目总结（PROJECT_SUMMARY.md）

> 快照时间：2026-12-06
> 代码位置：`D:\Build\AI-hy`
> 当前状态：P0「研究质量闭环」、网页「模型设置」、P0-1「会话持久化与多轮」、P0-2「Trace + 成本归因」、P0-3「混合检索 RAG」、**报告质量闭环（证据卡片化 → 大纲 → 分节写作 → 引用硬校验）**、**体验闭环（多轮追问 / 取消运行 / 知识库面板）**、**性能与可靠性（缓存 / 并发抓取 / 写操作幂等）**、**交付物（Word 导出 / 历史检索 / 成本看板 / 报告 diff）**、**运行时性能修复（超时放大 / 分节并发 / 耗时归因）**、**抓取失败降级（搜索摘要级证据 / 垃圾结果过滤）**、**Prompt 护栏（知识库防污染 / 对比矩阵与冲突消解 / ≤1000 字与重复事实约束）**、**How 类检索 P0（代码块保留 / 首页降权 / 官方站查询自动回退）**、**防幻觉 P0（数字 grounding / 无引用表格清理 / 来源过滤 / 知识库标题门）**、**争议与市场模板 P1（正反观点 / 数据表 / 证据结构化 / 意图查询）**、**覆盖率与证据召回 P2（主题+方面双层判定 / 局限对齐 / 启发式兜底）**、**视觉重做（Paper Studio 浅色版 / 方案 A 只换样式）**、**来源侧边预览（右侧抽屉 / 可调宽 / 横向滚动 / 不跳新标签页）**均已落地，并通过 **309 个测试**、9 项功能验收、6/6 知识库验收；工作区与远端一致（最新提交见 `git log -1`）。

---

## 1. 项目一句话

一个**只做研究助手窄场景**的 Agent：接收研究问题 → 拆解检索计划 → 联网搜索 → 抓取正文 →
提取证据 → 生成带引用报告 → **三处人工确认** → 发送邮件 / 保存 Notion → 输出最终结果。

设计目标是「可运行的 MVP」，不是通用 Agent 框架：工具固定 5 个，写操作必须人工确认，
没有来源时宁可写「未找到可靠来源」也不编造。

## 2. 技术栈与规模

| 项目 | 内容 |
| --- | --- |
| 语言 / 运行环境 | Python 3.14.5，项目虚拟环境 `D:\Build\AI-hy\.venv` |
| 工作流 | LangGraph（`StateGraph` + `interrupt` + `SqliteSaver` checkpointer，14 节点） |
| 大模型 | OpenAI / 兼容 OpenAI 的接口（`.env` 或网页「模型设置」均可配置，网页配置只存进程内存） |
| 工具调用 | OpenAI SDK Function Calling；网关不支持 tools 时回退 JSON 输出 |
| 检索 | 联网搜索 + 本地知识库混合检索（BM25 + 可选向量 + RRF，`rag.py`） |
| 可观测性 | 节点 Span（`tracing.py`）+ 模型价目表成本归因 + Web 调用链瀑布 |
| Web | FastAPI + Uvicorn + 深色主题单页 `index.html`（NDJSON 流式日志；右上角可填 Key/Base/模型） |
| 网页处理 | requests + BeautifulSoup + charset-normalizer |
| 评测 | 自研 40 题数据集 + mock/真实联网/真实 LLM 三种模式 |
| 代码规模 | `graph.py` ~1633 行、`tools.py` ~1007 行、`llm_client.py` ~916 行、`web.py` ~732 行、`reporting.py` ~582 行、`persistence.py` ~336 行、`quality.py` ~296 行、`tracing.py` ~232 行、`docx_export.py` ~214 行、`rag.py` ~389 行、`cache.py` ~113 行、`index.html` ~3782 行 |
| 质量状态 | 309 个 pytest 用例通过；9 项功能闭环验收 9/9；6/6 知识库验收；40 题真实联网评测完成；会话可跨进程恢复；报告有引用硬校验与回退保护；写操作有审计与幂等；搜索/抓取有 TTL 缓存与并发抓取；LLM 长输出超时分档、分节写作并发、总耗时拆分为计算/人工等待；正文抓取全失败时降级为搜索摘要并显式标注；对比问题强制表格、知识库不污染外部产品结论；How 类保留代码块并补齐官方站/代码示例查询；数字 grounding 与无引用表格/断言清理；争议/市场专用模板；覆盖率按主题+方面判定且与“局限”对齐；证据召回有启发式兜底；来源链接在右侧抽屉预览（可调宽、横向滚动）、不跳新标签页 |

## 3. 目录结构

```text
AI-hy/
├── 原型图/               # 页面原型/界面截图（22 张，浅色版已重拍，原 docs/）
├── 开发文档/             # 接口文档、数据库设计、OPTIMIZATION、验收/评测报告
├── frontend/             # 前端代码索引（代码仍在根目录）
├── backend/              # 后端代码索引（代码仍在根目录）
├── docs/                 # 已迁移，仅保留指向 原型图/ 的索引
│
├── graph.py              # LangGraph 图：14 个节点 + 条件边 + 3 处 interrupt + checkpointer
├── state.py              # ResearchState TypedDict、初始状态、质量闭环字段
├── quality.py            # 子问题覆盖度 + claim→quote 支持性校验
├── reporting.py          # 证据卡片化 + 大纲 + 引用硬校验/程序修复
├── rag.py                # 知识库分块 + BM25 + 可选向量 + RRF + 索引缓存
├── tracing.py            # 节点 Span + 模型价目表成本归因
├── tools.py              # 5 个工具、JSON Schema、重试/退避/熔断、SSRF、写操作门禁
├── llm_client.py         # OpenAI Function Calling 客户端 + 离线启发式回退
├── prompts.py            # 规划 / 证据 / 报告提示词
├── text_clean.py         # 网页编码探测 + 乱码清洗
├── logging_utils.py      # 结构化日志（state + JSONL）与实时日志订阅
├── human_review.py       # 命令行人工确认（草稿 / 写操作参数）
├── main.py               # CLI 入口（interrupt → resume 循环）
├── web.py                # Web 入口（FastAPI，复用同一张图与门禁）
├── cancel.py             # 协作式取消登记表（节点边界生效，不强杀线程）
├── cache.py              # 搜索/抓取 TTL 缓存（SQLite，默认 24h）
├── docx_export.py        # 报告 Markdown → Word(.docx) 导出
├── persistence.py        # SQLite checkpointer + 会话索引表 + 写操作审计/幂等表
├── index.html            # 单页前端：双击演示，或由 web.py 托管连真实后端
├── launch.html           # 一键启用启动页（探活 → 进主界面并弹模型设置）
├── start.bat             # Windows 一键启动：起 web.py + 自动打开启动页
├── check_llm.py          # 真实 LLM 配置自检
├── evaluation/           # 40 题评测集、跑分、验收脚本、mock fixture
├── knowledge/            # 本地知识库（3 篇 md）
├── config/pricing.json   # 模型价目表
├── data/ logs/ outbox/   # 运行期产物（gitignore）
├── tests/                # 47 个测试文件 / 309 个用例
├── README.md             # 使用与验收文档
├── PROJECT_SUMMARY.md    # 本文
├── requirements.txt
├── pytest.ini
└── .env.example          # 环境变量模板（真实 Key 只在被忽略的 .env）
```

：14 个节点 + 3 次人工暂停

```mermaid
flowchart TD
    A[receive_question] --> B[plan_research]
    B --> C[search_web]
    C --> D[fetch_pages]
    D --> K[retrieve_knowledge]
    K --> E[summarize_sources<br/>证据卡片化]
    E --> Q{check_coverage}
    Q -- 覆盖不足 --> C
    Q -- 覆盖达标/无补检预算 --> O[plan_outline<br/>按子问题分节]
    O --> F[draft_report<br/>分节写作]
    F --> R[draft_review<br/>引用硬校验]
    R --> G{human_review_draft<br/>interrupt ①}
    G -- 通过 --> H{human_confirm_actions<br/>interrupt ② 发邮件<br/>interrupt ③ 存 Notion}
    G -- 修改意见 --> O
    G -- 终止 --> J[finalize]
    H --> I[execute_actions<br/>human_approved=True]
    I --> J
```

| # | 节点 | 作用 |
| --- | --- | --- |
| 1 | `receive_question` | 校验问题、记录 LLM 模式、初始化 token 基线 |
| 2 | `plan_research` | Function Calling/JSON/启发式生成 2~3 条 query + 3~5 个子问题 |
| 3 | `search_web` | 多提供方搜索、URL 去重、多轮合并；第二轮只跑缺口 query |
| 4 | `fetch_pages` | 自适应页数、候选重排、编码/正文清洗、URL + 内容指纹去重 |
| 5 | `retrieve_knowledge` | 知识库混合检索；按问题词面过滤无关片段 |
| 6 | `summarize_sources` | 提取证据 → claim→quote 校验 → **证据卡片化**（子问题/类型/去重/营销标记） |
| 7 | `check_coverage` | 计算子问题覆盖度；不足时生成 gap query，最多补 1 轮 |
| 8 | `plan_outline` | **新增**：LLM/规则大纲，按子问题分节并分配 `[S#]`；修改意见先改大纲 |
| 9 | `draft_report` | **分节写作**：摘要「结论→依据→边界」、关键发现程序生成、推演单独成节 |
| 10 | `draft_review` | **新增**：引用/结构硬校验 → 模型最小改动重写（更差则丢弃）→ 程序剪枝/补节 |
| 11 | `human_review_draft` | **interrupt ①**：通过 / 修改 / 终止；支持人工改稿（API 层） |
| 12 | `human_confirm_actions` | **interrupt ②③**：发邮件前、存 Notion 前分别确认 |
| 13 | `execute_actions` | 只对已确认动作调用写工具，`human_approved=True` 只在这里出现 |
| 14 | `finalize` | 状态、报告、来源、证据、覆盖率、支持率、草稿校验、token/成本/耗时、日志摘要 |

### 三处人工暂停

| 暂停点 | 决策 | 结果 |
| --- | --- | --- |
| 草稿审核 | `approve` / `revise` / `terminate` | 通过 → 写操作确认；修改 → 重新生成（最多 2 轮）；终止 → 直接 finalize |
| 发邮件前 | `send: true/false` | 同意且有收件人才执行；否则跳过 |
| 存 Notion 前 | `save: true/false` | 同意且标题非空才执行；否则跳过 |

图编译时挂 checkpointer，`invoke` 返回 `__interrupt__`，用 `Command(resume=...)` 恢复。
当前挂的是 **`SqliteSaver`**（`data/checkpoints.sqlite`）：服务重启后仍能从同一个人工审批中断处继续。

## 5. 五个工具

| 工具 | 类型 | 实现要点 |
| --- | --- | --- |
| `search_web` | 读 | Bing / 360 / DuckDuckGo / Wikipedia 回退；中文宽泛问题优先 360；提供方熔断、重试 |
| `fetch_page` | 读 | SSRF 防护（内网 IP/重定向复检）、编码探测、正文抽取、广告/导航/脚本清理 |
| `summarize_sources` | 读 | LLM 证据提取；不可验证引用丢弃；无 Key 时离线逐句抽取 |
| `send_email` | 写 | 配置 SMTP 时真实发送；否则 dry-run 落盘 `.eml`；必须 `human_approved=True` |
| `save_to_notion` | 写 | 配置 Notion API 时真实写入；否则 dry-run 落盘 Markdown；必须 `human_approved=True` |

写操作门禁在 `tools.call_tool()` 统一执行：未确认直接 `WriteActionNotApproved`；
参数里伪造 `human_approved` 无效；确认前 outbox 必须为空（测试断言）。

## 6. 关键机制

### 6.1 结构化状态与日志

`ResearchState` 覆盖：问题、计划、搜索结果、抓取页面、证据、草稿、人工反馈、已批准动作、
邮件/Notion 载荷、日志、错误、重试计数、最终输出，以及 P0 字段：
`coverage / coverage_summary / verification / retrieval_round / gap_queries`。

每条日志固定字段：

```text
step_id, node_name, tool_name, input_summary, output_summary,
status, retry_count, latency_ms, error, timestamp, trace_id
```

日志同时写入 `state.logs` 和 `logs/research-<trace_id>.jsonl`；Web 端通过日志 sink
以 NDJSON 实时推给浏览器。

### 6.2 引用完整性（防编造）

1. `filter_evidence`：URL 必须在抓取集合、quote 必须逐字命中正文、拒绝半截句子；
2. P0 `verify_evidence`：claim 必须能被 quote 支持（逐字/重叠/数字/实体/否定一致性），
   明显无关的“证据”会被过滤并记录；
3. `_sanitize_report`：删除模型自写来源章节、未抓取 URL 降级/移除、按证据重建来源清单；
4. 无证据时强制写入「未找到可靠来源」。

### 6.3 LLM 双模式

- `openai`：真实 chat completions；规划优先 Function Calling，失败回退 JSON，再失败降级启发式；
- `offline`：无 Key 时启发式规划、逐句证据、模板报告，保证完整流程可跑；
- `AGENT_LLM_MODE=auto`（默认）：有 Key 用 openai，否则 offline。

### 6.4 网页清洗与编码

`text_clean.py` 按 BOM → UTF-8 → 声明编码 → charset_normalizer → gb18030 → gbk(ignore)
顺序解码；`mojibake_ratio` 识别乱码块；`clean_text_blocks` 去广告/导航/脚本/重复段落。
整页乱码会确定性失败，不“猜”内容。

### 6.5 P0 研究质量闭环（本轮新增）

| 能力 | 实现 | 作用 |
| --- | --- | --- |
| 子问题覆盖度 | `quality.compute_coverage()` | 英文实体 + 中文语义块，逐子问题判断 evidence 是否覆盖 |
| 缺口补检 | `check_coverage` 节点 | 覆盖率 < 75% 时用未覆盖子问题生成 query，最多补 1 轮 |
| 抓取自适应 | `_page_target()` / `_rank_bonus()` | 对比/多跳扩页；按问题词 + 官方站点先验重排 |
| 内容去重 | `_content_fingerprint()` | 拦截转载/镜像正文，避免重复证据 |
| 断言校验 | `quality.verify_evidence()` | claim→quote 支持性判定：supported / partial / unsupported |
| 质量指标 | `final_output` + `run_eval` | 覆盖率、支持率、检索轮次进入结果与评测报告 |

### 6.6 会话持久化与多轮（P0-1，2026-11-09）

| 能力 | 实现 | 作用 |
| --- | --- | --- |
| 断点恢复 | `persistence.build_checkpointer()` → `SqliteSaver` | 服务重启后从草稿/邮件/Notion 中断处 `resume` |
| 会话索引 | `SessionStore`（`data/sessions.sqlite`） | 历史会话列表、状态、父会话、更新时间 |
| 历史 API | `GET /api/sessions`、`GET /api/sessions/{thread_id}`、`DELETE /api/sessions/{thread_id}` | 页面「历史会话」抽屉，中断态点击「继续审批」；单条删除会连 checkpoint 一起清 |
| 执行中断 | 流首行 `start` 事件带 `thread_id`；断流 → 进度冻结标红 + 「会话未完成」卡片；`POST /api/sessions/{id}/interrupt` 落库；启动时把遗留 `running` 标 `interrupted` | 后端被杀/断网不再伪装成「完成」或一直「进行中」 |
| 多轮追问 | `POST /api/research {"parent_thread_id": ...}` | 父会话结论摘要注入 `history_context`（≤1200 字符），规划时避免重复检索 |
| 前端 | 右上角「历史会话」+ `?history=1` / `?session=<id>` 深链 | 演示与排障可直接打开指定会话 |

### 6.7 调用链 Trace 与成本归因（P0-2，2026-11-09）

| 能力 | 实现 | 作用 |
| --- | --- | --- |
| 节点 Span | `graph._instrument` 包住全部 12 个节点 → `logs/<trace_id>.trace.jsonl` | 节点耗时 / token / 成本 / 错误 |
| 成本归因 | `tracing.estimate_cost` + `config/pricing.json`（最长前缀匹配） | `cost_by_node`、`cost_estimated`、`cost_price_source` 进 `final_output` |
| 查询 API | `GET /api/trace/{trace_id}`、`GET /api/cost/summary?days=7` | 前端瀑布图；按天/按模型聚合 |
| 前端 | 结果页「调用链 Trace」卡片（耗时条 + 每节点 token/成本） | 排障从翻日志变成看瀑布 |

### 6.8 本地知识库混合检索（P0-3，2026-11-09）

| 能力 | 实现 | 作用 |
| --- | --- | --- |
| 分块 | 按标题切段 + 800 字 / 120 重叠，保留 heading | 中文语义块完整，引用可定位到小节 |
| 召回 | BM25（中文 bigram + 英文词） | 无 embedding 也可用 |
| 向量 | OpenAI 兼容 `/embeddings`（默认 `text-embedding-3-small`，智谱 `embedding-3`） | 语义召回 |
| 融合 | RRF（`Σ 1/(60+rank)`） | 两路排名合并，无需调权重 |
| 降级 | 无 Key / 调用失败 → 纯 BM25；无文档 → 节点 skipped | 不阻塞研究主流程 |
| 接入 | `retrieve_knowledge` 节点把命中片段转成 `kb://` 来源追加进 `fetched_pages` | 复用证据抽取 / 引用 / 校验 |
| 验收 | `evaluation/kb_check.py`：只给 `knowledge/`、不联网 | **6/6 passed** |

### 6.9 报告质量闭环：证据卡片 → 大纲 → 分节写作 → 引用校验（2026-11-09）

实测四个问题：**摘要太水 / 逻辑割裂 / 引用堆叠错误 / 缺乏推演**。对应四层改造（新增 `reporting.py`）：

| 能力 | 实现 | 治什么 |
| --- | --- | --- |
| 证据卡片化 | `summarize_sources` → `reporting.enrich_evidence`：`sub_question` / `kind` / `promo` / 同义合并（`merged_count`、`merged_urls`） | 引用堆叠：同页同义证据不再反复出现，营销话术不再当主要依据 |
| 大纲规划 | 新增 `plan_outline` 节点：LLM 输出 `{sections:[{title,goal,evidence_ids}]}`，失败回落规则大纲；`uncovered` 只保留真没证据的子问题 | 逻辑割裂：一节只写一个子问题，不再“一个来源一段” |
| 分节写作 | `draft_report` 按节调用，每节只喂本节证据（编号仍是全局 `[S#]`）；摘要独立提示词（结论→依据→边界）；「关键发现」由程序按证据生成；推演单独成节、每条【推断】 | 摘要太水 / 缺乏推演 |
| 引用硬校验 | 新增 `draft_review` 节点：编号越界、单句 >2 角标、引用与句子无词面关联、关键发现无引用、摘要空判断、小节缺失；不达标让模型最小改动重写一次，**问题更多就丢弃**，再程序剪枝/补节 | 引用堆叠错误；防止“修引用”把报告改坏 |

结果写入 `final_output.draft_review`（`status / issues / rewrites / rejected_rewrites / remaining_issues`）与
`final_output.outline`；两个消融开关 `AGENT_EVIDENCE_CARDS`、`AGENT_DRAFT_REVIEW`。
另外 `retrieve_knowledge` 增加问题词面相关性门槛：与问题无交集的 KB 片段不再进入证据链
（实测会把本项目自己的 RAG 设计文档混进“LangGraph vs AutoGen”报告）。

### 6.10 体验闭环：多轮追问 / 取消运行 / 知识库面板（2026-11-17）

| 能力 | 实现 | 解决的问题 |
| --- | --- | --- |
| 多轮追问入口 | 终稿卡与报告页「继续追问」→ 前端把 `parent_thread_id` 随 `/api/research` 发出；支持 `/app?follow=<tid>` 深链；历史列表显示「↳ 追问自」 | 后端早已支持多轮，但页面上没有入口，宣称的能力点不到 |
| 取消运行 | `cancel.py`（`threading.Event` 登记表）+ `graph._instrument` 节点入口检查并抛 `ResearchCancelled`（不写 error span）；`POST /api/sessions/{tid}/cancel` + 流式 `cancelled` 终态 + 会话状态 `cancelled`；前端 AbortController | 15~30s 的运行原来只能等或杀后端；取消后界面显示「已取消 · N%」而不是误报断网 |
| 知识库面板 | `rag.knowledge_documents()` + `GET /api/kb`、`POST /api/kb/reindex`；设置弹层列出文档/分块/向量状态并可一键重建索引 | RAG 原来只有接口没有可见入口，改了 `knowledge/` 也不知道是否生效 |

取消的语义取舍写在 `cancel.py` 头部：**不杀线程**，只在节点边界生效，
避免半写 checkpoint / 半落 outbox；最坏延迟受节点 HTTP 预算约束（约 15~20s）。

### 6.11 性能与可靠性：缓存 / 并发抓取 / 写操作幂等（2026-11-17）

| 能力 | 实现 | 效果 |
| --- | --- | --- |
| 搜索/抓取 TTL 缓存 | `cache.py`：SQLite `cache(kind, key_hash, value, created_at)`；只缓存成功结果；`AGENT_CACHE_ENABLED` / `AGENT_CACHE_TTL` | 同一问题二次运行实测 **23.8s → 3.4s**（4 个页面全部命中缓存） |
| 并发抓取 | `graph._fetch_batch()` + `ThreadPoolExecutor`，按排名分批（默认 3，`AGENT_FETCH_CONCURRENCY` 夹取 1~6），结果按提交顺序归并 | 最终页面集合与串行版一致；并发度 1 完全退回旧行为（可回归对比） |
| 写操作审计 + 幂等 | `persistence.WriteAuditStore`：`write_actions(run_key, action, payload_hash, status, mode, detail, …)` + 唯一索引；`execute_actions` 执行前查询同参数是否已成功 | 修复“写成功后进程被杀、恢复时节点重跑导致重复发邮件/重复写 Notion”的真实风险；参数改过仍会正常执行 |
| 控制台编码兜底 | `logging_utils.ensure_utf8_stdout()`，`web.py` / `main.py` 启动时调用 | 修复 GBK 控制台打印 `¥` 触发 `UnicodeEncodeError`、把一次正常运行标成 failed |

### 6.12 交付物：Word 导出 / 历史检索 / 成本看板 / 报告 diff（2026-11-17）

- **Word 导出**：`docx_export.py`（Markdown → docx：标题/段落/列表/引用/粗体/行内代码/
  `[S#]` 上标/超链接/表格 + 证据表附录），`GET /api/sessions/{tid}/export.docx`；
  依赖 `python-docx`，懒加载，未安装返回 503 而不是让服务起不来。
- **历史检索**：`SessionStore.list(query, status)` + `GET /api/sessions?q=&status=`，
  前端历史卡加搜索框（300ms 防抖）与状态下拉。
- **成本看板**：复用 `/api/cost/summary`，前端弹窗展示近 7/30 天运行数 / 调用次数 /
  token / 成本，按模型表 + 按天条形图。
- **报告 diff**：`_diff_reports()` 纯函数（只比正文、去掉来源清单、上限 200 行），
  `GET /api/sessions/{tid}/diff`；报告页「与上一轮对比」展开红绿差异。

### 6.13 运行时性能修复：超时放大 / 串行写作 / 耗时归因（2026-11-23）

一次真实运行（`trace_id=7914d6b6`，glm-4-flash）总耗时 **419.3s**，逐节点拆账发现：
`summarize_sources` 两轮各 **121.3s / 121.6s**（占 58%）却都因超时降级成启发式；
`draft_report` 80.3s 为 6 次串行调用；另有 50.5s 是人工确认等待却被算进“总耗时”。

| 问题 | 根因 | 修复 | 效果 |
| --- | --- | --- | --- |
| 一次 30s 超时被放大成 121s | `max_retries=1`（×2）叠加 `_chat` 去掉 `response_format` 重试（×2）= 4×30s；而 glm-4-flash 输出 750 token 实测就要 27~33s | 超时只发一次请求、不再格式回退；**只有 400/422 才回退纯文本**；429/5xx/连接错误快速重试一次；SDK `max_retries=0`；长输出调用单独 `AGENT_LLM_TIMEOUT_LONG=75`（证据提取/大纲/写作/重写） | 同一证据提取调用：**121.3s + 降级 → 33.2s 成功**（mode=openai，6 条证据） |
| 工具预算形同虚设 | `call_tool` 的 deadline 只在重试之间检查，单次阻塞调用可任意超时 | `AGENT_SUMMARIZE_TIMEOUT` 与 LLM 超时共用（75s），预算与真实超时一致 | 不再出现“预算 25s、实际 121s” |
| 分节写作串行 80s | 摘要/分析/4 个自定义小节逐个调用 | `ThreadPoolExecutor` 并发（`AGENT_DRAFT_CONCURRENCY` 默认 3，夹取 1~4），按大纲顺序拼装，`previous_titles` 预计算保持提示词不变；token 累计加锁 | 6 次调用 80.3s → 约 20~30s；并发与串行输出逐字节一致（测试保证） |
| 419s 里混进 50s 人工等待 | `duration_ms` 直接取墙钟差 | `finalize` 用 span 耗时之和算 `compute_ms`，差值算 `hitl_wait_ms`；前端展示「总耗时 / 其中人工确认等待」，Word 导出同样拆分 | 计算 368.8s + 人工 50.5s 一眼看清 |
| trace 时间线错乱 | span `started_at` 写成了完成时刻 | 用「结束时刻 − 耗时」还原开始时间 | 时间线不再重叠/负间隔 |
| 写操作确认后失败 | 收件人格式只在执行时校验 | `human_confirm_actions` 在暂停点用 `EMAIL_RE` 校验，非法直接跳过并记 `invalid_email_to` | 不再出现“完成（写操作失败）”式收尾 |

修复后端到端实测（**真实 glm-4-flash + 本地固定 3 页面**，排除外网抓取波动；`trace_id=3f40a11e`）：
总耗时 **48.4s**（计算 48.4s / 人工等待 0.05s），`summarize_sources` **13.0s 且 mode=openai**，
`plan_outline` 14.3s，`draft_report` 6 次调用 **15.5s**，3 来源 / 3 证据 / 覆盖 5/5。

### 6.14 抓取失败降级：垃圾结果过滤 + 搜索摘要级证据（2026-11-23）

用户反馈“完成（无可靠来源）、内容太少”。排查一次真实运行（`trace_id=8742bda5`）：
8 个候选 URL 全部失败——CSDN 返回 **HTTP 521**、知乎 **403**、`tv.360kan.com`/`ai.so.com`
是视频/搜索聚合页（无正文）、DuckDuckGo 与 Wikipedia 在当前网络**连接超时**，
Bing 对“2027”这类问题返回节假日/百科噪声，只有 so360 可用但结果多为不可抓取站点。

| 问题 | 修复 | 效果 |
| --- | --- | --- |
| 搜索结果里有视频站/搜索引擎聚合页，浪费抓取预算 | `_is_junk_result_url()`：剔除 `*.360kan.com`、`*.so.com/search`、Bing/Baidu/Google 搜索页；抓取候选二次防御 | 每次检索少试 1~2 个必失败的 URL，日志显示“过滤 N 条视频/搜索聚合页” |
| 正文全失败时直接交白卷 | 零页时用搜索摘要拼“摘要级页面”（`snippet_only=True`，最多 6 条、同域最多 2 条、摘要 ≥40 字） | 不再出现“0 来源 0 证据”的空白报告 |
| 只抓到 1 页时内容仍然太薄 | 正文页数 < 目标页数时，用**未抓取 URL 的搜索摘要补齐**到目标页数 | 1 页正文 + 3 条摘要 → 报告有 5 条以上证据可写 |
| 摘要证据容易被误当全文 | 证据逐条带 `snippet_only`；`evidence_note` 与报告「局限」写明“仅来自搜索摘要、需复核原文”；UI 报告页显示警告 chip；`final_output` 新增 `snippet_only` / `snippet_evidence_count` | 降级可解释、可追溯，不冒充全文证据 |

**实测**：同一问题真实运行（`trace_id=bcc0e12a`）拿到 1 个正文页 + 补入搜索摘要后，
`summarize_sources` 33.3s、5 条证据、支持率 100%，状态从 `completed_no_sources` 变为 `completed`；
报告有摘要/关键发现/推演/局限四节，来源带链接。彻底 0 页时仅用摘要，报告明确标注需复核原文。

### 6.15 Prompt 护栏：知识库防污染 / 对比矩阵 / 篇幅与重复（2026-11-25）

针对三类“报告不可用”的反馈做 Prompt + 程序双重约束：

| 问题 | 修复 | 位置 |
| --- | --- | --- |
| 问外部产品（如 Chroma vs Milvus）时，本地项目文档（RAG 设计、评测指标）被当成产品结论 | 对比/外部问题**默认不召回本地知识库**；仅当问题带“本项目/我们的方案”等上下文才保留，并把 KB 片段标 `source_scope=project`、证据块注明「本地项目文档」；系统提示词新增「本地知识库使用规则」：项目文档不得当外部产品/框架的通用能力、性能参数或行业事实 | `graph.retrieve_knowledge`、`_kb_evidence_items`、`prompts.KB_SCOPE_RULE` |
| 对比分析写成一团散文：没有表格、把 A 的属性写到 B 上、冲突不解释 | 对比类问题注入【对比报告专属指令】：①强制 Markdown 表格（维度 × A × B，≥3 维度）②严禁身份混淆，做不到写「证据不足」③冲突消解（官方与第三方说法都要写清适用条件）④拒绝空评价；`plan_outline` 要求单开「对比矩阵」一节；`draft_review` 对对比报告缺表格判 `missing_comparison_table` 并触发重写 | `prompts.comparison_instructions`、`OUTLINE_SYSTEM`、`reporting.has_markdown_table` |
| 报告又长又重复（同一事实反复唠叨） | Prompt 硬约束：正文 ≤1000 字、同一事实全文最多两次；`draft_review` 记 `report_too_long` / `repeated_fact`；**确定性压缩** `compact_report()`：摘要 3 句、发现 ≤5 条、推演 ≤2 条、重复事实句最多两次、重复表格小节只留一个、超限再从尾部删非必需小节（必需小节与对比表格保留），不依赖模型配合 | `prompts.DRAFT_SYSTEM`、`reporting.compact_report`、`graph.draft_review` |

**实测（真实 glm-4-flash + 真实联网，`trace_id=58156c70`）**：
- 两轮检索都命中“对比/外部产品问题 → 跳过知识库”（`retrieve_knowledge` 日志）；
- 大纲 8 节，含「Chroma 和 Milvus 的区别 / 应用场景 / 中小团队选择 RAG 的考虑因素 / 对比矩阵」；
- 草稿 4627 字符（模型明显超字数）→ `draft_review` 5 个初检问题 → 重写 1 次 + 程序修复 8 处 → 通过；
  `compact_report` 删掉 3 个重复表格小节、压缩关键发现与推演，最终正文 **806 字**（引用链接 URL 不计入字数），
  保留 1 个对比表格，`status=passed`；
- 对照修复前同问题运行（`trace_id=7d70db4a`）：5342 字符、4 个重复表格、无字数控制。

### 6.16 How 类检索 P0：代码块保留 / 首页降权 / 官方站查询自动回退（2026-11-25）

用户提出四条改进（搜索词加站内/代码后缀、抓内页、提取宁缺毋滥、How 专用模板）。先做其中的 P0 前置：

| 改动 | 实现 | 效果 |
| --- | --- | --- |
| 代码块保留 | `tools._extract_article()` 在 h1/h2/h3/p/li 之外保留 `<pre>` 代码块（``` 围栏），`fetch` 缓存 namespace 升级为 `fetch:v2` | 实测 runoob 的 LangGraph 快速开始：旧抽取 3652 字、`pip/import/def/代码围栏` 全无；新抽取 **12000 字且四者都有** |
| 站点首页降权 | `_is_index_url()`：`/`、`/index.html` 等降权 -0.25；文档内页（`/docs`、`/api`、`/reference`、`/guide`、`/tutorial`）加权 +0.12 | 搜索引擎用 `site:` 查询时常直接返回首页，现在优先抓具体文档内页 |
| 官方域名加权 | `OFFICIAL_HOST_HINTS` 扩充常见文档站（python.org / fastapi.tiangolo.com / react.dev / nodejs.org / go.dev / pypi.org …）；How 问题官方站额外 +0.2 | How 问题优先官方文档 |
| How 查询兜底 | `plan_research` 对 How 问题强制补齐「宽泛 + 代码示例 + site:」共 3 条；`site:` 查询 0 结果时搜索节点自动回退无 site: 版本；修复“教程 site:xxx”被同时识别为代码查询导致的重复查询 | 单测覆盖 site 回退与重复查询；真实运行 plan 3 条查询唯一且含代码示例 |

**验证（真实运行 `trace_id=915c6b3a`，问题「LangGraph 如何实现人工中断？」）**：
3 条查询、抓到 3 个页面（3501 / 1830 / 12000 字符，其中 12000 字页面含完整代码块），
报告 966 字（≤1000）、`draft_review` 通过；但**报告里没有代码块**——原因是证据提取走了回退路径
（`mode=heuristic_fallback`）只抽句子、不抽代码，因此「核心代码示例」章节要等 P1
（代码感知的证据提取 + How 专用模板）才能真正产出，P0 只保证“代码已经抓进正文、不再被抽取器丢掉”。

### 6.17 防幻觉 P0 + 争议/市场模板 P1（2026-11-25）

用两道真实题（`trace_id=068c926d` 争议趋势、`63d95cac` 市场分析）做压力测试，暴露两类问题：
争议题抓回词典/产品首页做证据、市场题把“2030 年网络安全 593.5 亿”改写成“2027 年整体 500 亿”（编造数字）。

#### P0（防幻觉/防污染）

| 修复 | 实现 |
| --- | --- |
| 数字 grounding | `reporting.number_issues`：报告里带单位数字必须能在证据/问题中找到；证据里没有的年份、年份-数字错配都判 issue；`scrub_unsupported_numbers` 删除无证据数字句/表格行，`scrub_year_number_mismatches` 把错配年份改回证据年份 |
| 表格引用 | 表格数据行必须有 `[S#]`，否则 `missing_citation`/`table_row_without_citation` 并删除该行（`scrub_uncited_table_rows`） |
| 来源质量 | `graph._is_junk_result_url` 过滤词典/翻译/搜索聚合页（`iciba/cambridge/有道/Google 翻译…`），不再进入候选与证据 |
| 知识库召回门 | 外部/通用问题（行业、市场、争议、趋势）只保留**标题/小节名命中问题词**的项目文档片段；其余跳过（`retrieve_knowledge`） |
| 字数硬上限 | `compact_report` 后追加 `_fit_to_limit`：删可选小节、逐句压缩必需小节、限表格行，最后按字符硬截断，保证 ≤ `AGENT_REPORT_MAX_CHARS` |

#### P1（争议/市场模板）

| 修复 | 实现 |
| --- | --- |
| 争议模板 | Prompt 强制「争议焦点 / 支持方观点 / 反对方观点 / 证据强度 / 趋势判断」；`validate_draft(controversy=True)` 检查正反两方标记 |
| 市场模板 | Prompt 强制数据表（指标/数值/年份/口径/来源）+ 玩家/驱动/风险；`validate_draft(market=True)` 检查缺表、缺年份列、缺口径列 |
| 确定性补齐 | `scrub_uncited_claims`：市场/争议小节内无 `[S#]` 的断言直接删除（如“主要玩家是百度阿里腾讯”）；`ensure_market_table`：没有数据表时用证据里的数字生成最小表（带年份/口径/引用） |
| 证据结构化 | 提取 JSON 增加 `claim`（中文概括）/`stance`（支持/反对/中立）/`numbers`（数值|年份|口径）；`filter_evidence` 保留字段；`source_type`（official/research/media/project）随证据进入 Prompt |
| 查询规划 | 中文问题优先中文查询；争议补「争议 观点 分析 趋势」、市场补「市场规模 份额 行业报告 数据」；How 的代码/site: 查询保留 |

**验证**：全量测试 **290 passed**；市场题最终复测（`trace_id=9bfdf63c`）：500 亿编造数字消失、
593.5 亿保留且年份纠正为 2030、KB 证据 0、报告 765 字、`draft_review` 通过（0 剩余问题）、
自动数据表（指标/数值/年份/口径/来源）带引用；
争议题复测（`trace_id=f73aa8d8`）：词典/翻译页 0 条、KB 0、报告 678 字，
只找到支持方时明确写入「未找到另一方（反对方）公开观点，不伪造平衡」。

### 6.18 覆盖率与证据召回 P2（2026-11-25）

P1 复测留下的两个指标问题：① 覆盖率是词面代理，市场题只有 1 条证据却显示 **5/5**；
② LLM 抽取“宁缺毋滥”，凤凰网 1713 字页面抓到了却只提取 1 条，玩家/驱动几节没有素材。

#### P2-1 覆盖率按「主题 + 方面」两层判定

| 修复 | 实现 |
| --- | --- |
| 主题层 | `subquestion_core` 去掉模板后缀（正面观点分析/未来趋势比较/定义及区别/市场规模/参与者…）；英文实体必须全部命中；中文主题块要求 ≥3 个连续字或 2 字整块；年份（`2027年`）与通用词（市场/行业/函数/增长…）不计入主题 |
| 方面层 | 11 类方面（数据/趋势/挑战/参与者/驱动/权威来源/案例/原理/步骤/差异/观点立场），问题侧识别词与证据侧信号词都命中才算；「数据」必须有数值或结构化 `numbers`，「观点立场」可用 `stance` 兜底 |
| 判定 | `covered` 要求主题 OK 且**所有**方面命中；`coverage[]` 新增 `aspects` / `missing_aspects`；只有趋势词没有数值不再算覆盖「关键数据」 |
| 局限对齐 | `repair_draft` 新增 `inserted_uncovered_limits`：按 `coverage_summary.uncovered` 在「局限与未证实」首部补未覆盖条目，并删掉“子问题均已覆盖”的矛盾套话；`draft_review` 的未覆盖列表改为 `coverage.uncovered ∪ outline.uncovered` |

#### P2-2 证据召回兜底

`llm_client.supplement_evidence`：LLM 提取后，对“抓到了正文但零证据”的来源逐句摘录原句补入。

- 相关性门：正文 ≥200 字、非工具导航/榜单页、候选句必须**与问题语言一致**且命中 **≥2 个问题关键词**；
- 质量门：与原证据按归一化 claim 去重、单页 ≤2 条、总数 ≤2 条、置信度 ≤0.55，标注
  `extraction=heuristic_supplement`（报告与 note 都提示“需复核原文”）；开关 `AGENT_EVIDENCE_SUPPLEMENT=0`；
- 来源过滤：`_is_junk_result_url` 新增 `ai-bot.cn`（AI 工具导航站）。

**踩坑与修正**：第一版兜底没有语言/相关性门，中文争议题把 IBM/Google 英文定义页的
“AI agent is an autonomous program”“Gemini breaks new ground”摘进报告，覆盖率 0/5，报告 931 字全是英文定义句
（`trace_id=c0bb3656`）。加语言对齐 + ≥2 关键词 + 目录页过滤 + 上限 2 条后，只补中文实质段落。

**验证（最终复测）**：全量测试 **300 passed**；9 项功能验收 9/9；知识库验收 6/6。

| 题目 | 修复前 | 修复后 |
| --- | --- | --- |
| 市场题（2027 中国 AI Agent 市场规模 / 玩家 / 驱动） | 1 条证据却显示覆盖 5/5（假阳性），玩家/驱动无素材 | `dc9e5717`：3 子问题覆盖 **2/3（67%）**，缺「增长驱动因素」并在局限明确列出；证据 2 条来自凤凰网启发式兜底（LLM 漏提取 4 个来源）；报告 888 字、`draft_review` **0 剩余问题**；数据表列「口径/范围」，无 2027 / 500 亿编造数字 |
| 争议题（AI Agent 会取代 SaaS 吗） | 旧版曾把英文定义页当证据；覆盖率词面 0/5 与报告内容不一致 | `b352211f`：2 条中文证据，覆盖 **2/5（40%）**，定义/趋势/案例 3 项如实写入「局限」；报告 786 字，正反方观点分列，无英文定义页兜底（语言门拦住 IBM/Google 页） |

仍存在的口径问题：市场题用的是“2025 中国 AI 云 223 亿”而非“AI Agent 市场规模”，数据表已标注口径，
但理想做法是让模型用结构化 `numbers` 填口径列；How 类 P1（代码感知证据 + How 模板）仍待做。

### 6.19 前端视觉重做（Paper Studio · 方案 A，2026-12-06）

把网页层交给外部 AI 按「只重做视觉、不破契约」的方式改版，交付 `index.html` / `launch.html`：

- **设计语言**：浅色专业研究工具（背景 `#f4f6fa` / 表面 `#fff` / 靛蓝 `#2563eb`；三档圆角与阴影、
  8px 间距、中文系统字体栈、`prefers-reduced-motion` 降级）；token 全部集中在 `:root`；
- **改动范围**：逐字节核对只有 `<style>` 变化——`index.html` 4049 → 3706 行（CSS 64,630 → 52,567 字符），
  `launch.html` 481 → 486 行；`<script>` 与 `<body>` 标记**逐字节一致**，136 个 DOM id / 95 个函数未变；
- **覆盖页面**：首页/工作区、14 段进度（done/active/interrupted 三态）、三次确认卡、终稿卡、
  报告阅读页三栏（目录/正文/证据、角标联动、chips）、弹层（设置/KB/成本/确认）、历史抽屉、
  中断/未完成态、Toast、打印样式、响应式 1280/1024/900/768；
- **验证**：`pytest -q` **300 passed**（当次交付时；随后加入来源侧边抽屉及调宽/横向滚动后为 **309 passed**）、9 项验收 **9/9**、KB **6/6**；页面路由 `/`、`/launch`、
  `/index.html`、`/app`、`/report/<id>` 均 200；Chrome headless 复核首页/启动页/进度/设置/历史/报告页，
  控制台无 JS 报错；契约见 [开发文档/前端契约.md](开发文档/前端契约.md)，
  交付记录见 [开发文档/视觉重做CHANGELOG.md](开发文档/视觉重做CHANGELOG.md)；
- **截图**：`原型图/` 22 张已按新 UI 重拍（2026-12-06，Chrome headless / CDP 驱动），
  含 1920 宽屏首页、静态演示流程、中断/取消/恢复、报告页与 diff、来源抽屉调宽等；
  `theme-dark` style id 名不副实但为测试断言保留。

### 6.20 来源网页侧边预览（2026-12-06）

原来点报告/证据/来源清单里的链接会 `target="_blank"` 跳新标签页；现在统一改成**右侧抽屉预览**：

- **DOM**：页面末尾新增 `<aside id="source-drawer">`（面板 / 遮罩 / 标题 / URL / iframe / kb 兜底区 /
  复制链接 / 关闭按钮 / 拖拽手柄 / 横向滚动容器 / 「适应宽度」按钮，默认 `hidden`），
  `index.html` 4042 行 / 168,529 字符 / 150 个 id / 114 个函数；
- **行为**：全局 `click` 委托拦截 `http(s)` 与 `kb://` 来源链接 → `preventDefault()` → 抽屉滑入，
  iframe 加载来源网页；**地址栏不变、不打开新标签页**；Esc / 遮罩 / 关闭按钮关闭；
  Ctrl/Cmd/Shift+点击仍交给浏览器；站内链接与 `#` 锚点不拦截；
- **可调宽 / 横向滚动**（2026-12-06 第二轮）：左边缘手柄可拖动调宽（360px ~ 96vw，双击复位、
  键盘 ←/→ 调节），宽度存 `localStorage["agent-source-drawer-width"]`；iframe 按 1100px 桌面宽度渲染，
  抽屉内可用底部横向滚动条左右查看，不裁切页面；也可一键「适应宽度 / 桌面宽度」切换并记住选择；
- **降级**：站点用 `X-Frame-Options` / CSP 禁止嵌入时，抽屉提示“复制链接到浏览器打开”；
  `kb://` 本地知识库来源不加载 iframe，展示说明；打印时 `.src-drawer` 隐藏；
- **无 JS 兜底**：链接仍保留真实 `href + target="_blank"`（禁用 JS 时可直接打开，JS 正常时被抽屉接管）；
- **验证**：新增 [`tests/test_source_drawer.py`](tests/test_source_drawer.py) 9 例（共 **309 passed**）；
  CDP 实测报告页/终稿卡：点证据 URL → 抽屉打开、`location.href` 不变、Esc 关闭、目录锚点正常；
  拖拽 210px 后抽屉 640 → 847px 且写入 localStorage、滚动容器 `clientWidth 846 < scrollWidth 1100`
  可横向滚动、「适应宽度」切换生效、双击复位 640px；`kb://` 兜底与打印隐藏通过；`node --check` 通过。

## 7. 评测与验收结果

### 7.1 真实联网 40 题（离线 LLM + 真实检索，未调用付费 API）

| 指标 | P0 前（`real_after_360`） | P0 后（`real_p0`） |
| --- | --- | --- |
| 任务成功率 | 82.5% | **85.0%** |
| 多跳类成功率 | 60.0% | **70.0%** |
| 对比类成功率 | 70.0% | 70.0% |
| 引用可追溯率 | 100% | 100% |
| 关键结论可点击率 | 100% | 100% |
| 工具调用正确率 | 87.5% | **90.0%** |
| 事实覆盖（宽松代理） | 21.2% | **26.3%** |
| 子问题证据覆盖率 | 未统计 | **51.2%**（未达 75% 目标） |
| 证据断言支持率 | 未统计 | **99.4%**（规则代理） |
| 平均检索轮次 | 1.0 | **1.68** |
| 平均 / P95 延迟 | 9.8s / 19.8s | 15.6s / 26.7s |

来源：[开发文档/eval_report.md](开发文档/eval_report.md)；原始数据在 `evaluation/results/real_p0.*`。

### 7.2 mock 流水线评测（确定性 fixture）

| 指标 | 结果 |
| --- | --- |
| 任务成功率 | 100%（40/40） |
| 引用可追溯 / 可点击 | 100% / 100% |
| 子问题覆盖率 | 90.0% |
| 证据断言支持率 | 100% |
| 平均检索轮次 | 1.15 |
| 平均 / P95 延迟 | 21ms / 25ms |

mock 只验证流水线机制（搜索→抓取→证据→报告→引用→人工确认），不代表真实检索质量。

### 7.3 功能验收与测试

- `evaluation/acceptance_check.py`：**9/9 通过**，覆盖问题拆解、联网搜索、抓取清洗、证据表、
  结构化报告、引用校验、三处人工暂停 + 写门禁、重试降级、可观测；
- `pytest`：**309 passed**（含 P0 覆盖度/补检/断言校验、Web 模型配置、P0-1 持久化/多轮/删除、P0-2 Trace/成本、P0-3 RAG、报告质量 21 例、中断与会话删除、多轮追问、取消运行、知识库接口、缓存/并发/幂等、Word 导出、历史检索、成本看板、报告 diff、超时策略/分节并发/耗时拆分/trace 时间戳/邮箱预校验、抓取失败降级/摘要级证据、Prompt 护栏/对比表格/知识库防污染/字数与重复约束、How 类代码块保留/官方站查询回退/首页降权、数字 grounding/无引用表格清理/来源过滤/知识库标题门、争议与市场模板/意图查询/证据结构化、覆盖率主题+方面判定/局限对齐/证据召回兜底、来源侧边抽屉/可调宽/横向滚动）。

## 8. 运行方式

### 8.1 安装

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
copy .env.example .env           # 填入 OPENAI_API_KEY / BASE_URL / MODEL
```

### 8.2 配置自检

```bash
python check_llm.py             # 检查 .env、依赖、模式；会真实调用一次模型
python check_llm.py --dry-run    # 只做配置检查
```

启动 `web.py`/`check_llm.py` 时如果系统 Python 缺依赖，会自动切换到项目 `.venv`。

### 8.3 运行

```bash
# 网页版：启动后访问 http://127.0.0.1:8000，右上角「模型设置」可直接填 Key/Base/模型
# Key 只存后端进程内存，不写 .env、不回传明文，重启失效；页面只显示掩码。

# 命令行（人工确认）
python main.py "LangGraph 如何实现人工中断？"

# 命令行（演示/CI 自动批准）
python main.py "LangGraph 如何实现人工中断？" --auto

# 网页版
python web.py                    # 启动页 http://127.0.0.1:8000/
                                 # 主界面 http://127.0.0.1:8000/index.html（/app 同）
# 或
uvicorn web:app --host 127.0.0.1 --port 8000

# 一键启用（Windows）：起后端 + 自动打开启动页
start.bat
```

启动页 `launch.html` 探测 `/api/health` 后一键进入主界面并自动弹出模型设置；双击
`launch.html`（file://）时降级为「一键启用（静态演示）」。**根路径 `/` 就是启动页**，
主界面在 `/index.html`（`/app` 等价，供启动页相对深链与旧书签使用）。

`index.html` 也可直接双击作为静态演示（不连后端）。

### 8.4 测试与评测

```bash
# 全量测试
pytest -q

# mock 流水线评测
python evaluation/run_eval.py --mode mock --tag mock_p0

# 真实联网评测（40 题，约 10~15 分钟）
python evaluation/run_eval.py --mode real --tag real_p0

# 汇总报告
python evaluation/make_report.py

# 9 项功能验收
python evaluation/acceptance_check.py
```

### 8.5 主要环境变量

| 变量 | 说明 |
| --- | --- |
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL` | 模型接入；Key 留空进入离线模式 |
| `AGENT_LLM_MODE` | `auto` / `openai` / `offline` |
| `AGENT_MAX_PAGES` / `AGENT_MAX_PAGES_HARD` | 基础抓取页数（3）/ 自适应硬上限（6） |
| `AGENT_MAX_RETRIEVAL_ROUNDS` | 总检索轮次上限，默认 2 |
| `AGENT_COVERAGE_MIN` / `AGENT_COVERAGE_THRESHOLD` | 触发补检阈值 0.75 / 单子问题覆盖阈值 0.6 |
| `AGENT_MAX_GAP_QUERIES` | 一次补检 query 上限，默认 2 |
| `AGENT_EVIDENCE_MAX` / `AGENT_EVIDENCE_PER_SOURCE` | 离线证据总条数/每来源条数，默认 16 / 3 |
| `AGENT_TOOL_MAX_ATTEMPTS` / `AGENT_RETRY_BASE_DELAY` | 重试次数（3）/ 退避基数（0.5s） |
| `AGENT_SEARCH_TIMEOUT` / `AGENT_FETCH_TIMEOUT` | 单次工具超时预算 |
| `AGENT_OUTBOX_DIR` | dry-run 写操作落盘目录，默认 `outbox/` |

## 9. 已知限制与风险

1. **会话仍受单机限制**：SQLite checkpointer 只适合单进程；多 worker/多实例需换 `PostgresSaver`，且没有鉴权与限流。
2. **写操作默认 dry-run**：未配置 SMTP/Notion 时只落盘模拟，不会真实发送/同步。
3. **检索质量是瓶颈**：真实评测子问题覆盖率 51.2%，主要卡在对比题只抓到一方、站点 403/521/JS 空页。
4. **断言支持率是规则代理**：99.4% 不代表语义蕴含，不能替代人工审计；高抽象改写可能被误判。
5. **延迟**：首次单题平均 15.6s、P95 26.7s（离线 LLM 评测口径）；真实 LLM 慢在 token 生成
   （glm-4-flash 约 23 token/s），一次 2 轮运行实测 419s = 计算 369s + 人工等待 50s，
   其中 243s 曾被超时放大浪费；修复见 §6.13（证据提取 121s→33s、分节 80s→约 20~30s）。
   同一问题再次运行命中缓存可降到 ~3s。
6. **真实 LLM 未全量评测**：40 题仍是离线 LLM（token/成本为 0）；真实模型只做过 1 题 smoke
   （`llm_smoke`），接入后需重跑。
7. **单机单用户**：无登录、无多用户隔离；历史会话有列表/恢复/删除/检索，但没有独立报告库与权限。
8. **工程化仍不足**：依赖未锁定、无 CI、无 Docker；搜索/抓取已有缓存与并发（默认 3），但抓取仍受站点 403/JS 空页限制。
9. **安全**：`.env` 含真实 Key，已在 `.gitignore` 中；网页填写的 Key 只存进程内存、页面只显示掩码，不会写回 `.env`，但不要暴露到公网。
10. **SQLite 并发**：单写者模型，WAL 下小流量够用；不要用多个 uvicorn worker 同时跑。
11. **知识库规模**：向量用纯 Python 余弦，约 1 万 chunk 上限；embedding 需要服务提供 `/embeddings`（DeepSeek 不提供，可换智谱 `embedding-3` 或只用 BM25）。
12. **价目表需维护**：`config/pricing.json` 手写，模型调价后要更新；未录入模型按 env 单价估算并标记。`glm-4-flash` 等免费模型成本真实为 0。
13. **Trace 落盘**：`logs/<trace_id>.trace.jsonl` 与 JSONL 日志同目录，长期运行需要清理策略。
14. **报告质量仍依赖模型**：分节写作拆成 5~6 次调用（已并发，默认 3）仍受模型吐字速度限制，
   长输出调用 75s 超时后会降级；引用校验只能查“格式与词面相关”，查不出“结论对但因果说错”；
   重写被丢弃时仍会留下 1~10 个已知问题（写入 `draft_review`，不阻塞流程）。
15. **中断后只能重跑，不能续跑**：checkpoint 只保证“人工审批点可恢复”；如果进程在普通节点执行中
   被杀（还没到 interrupt），这次运行会被标成 `interrupted`，可以重新开始或删除会话，但不能从第 N 步接着跑。
16. **取消是协作式的**：只在节点边界生效（当前节点若在 HTTP 预算内，最迟约 15~20s 停下），
    不强杀线程；取消后会话标 `cancelled`，同样只能重跑。
17. **Word 导出依赖可选包**：需要 `python-docx`（已写进 `requirements.txt`）；未安装时接口 503，
    其它功能不受影响。
18. **缓存/审计库会增长**：`data/cache.sqlite` 按 TTL 过期（默认 24h），`data/write_audit.sqlite`
    是审计留痕默认不自动清理，长期运行需要归档策略。
19. **报告 diff 只看正文**：不比较来源列表，最多返回 200 行差异（超出标记 `truncated`）。

## 10. 优化路线（详见 [开发文档/OPTIMIZATION.md](开发文档/OPTIMIZATION.md)）

### 下一批 P0（收益最高）

1. **对比题按实体拆分检索**：A/B 分别检索、分别验收覆盖（当前覆盖率最大瓶颈）。
2. **长文选段**：按子问题切段打分，替代“每来源只喂前 1800 字符”。
3. **LLM verifier（可选开关）**：批量做 claim 语义支持校验，规则版保留为降级。
4. **结构化报告**：按子问题分节 + 对比表；自动列出未覆盖子问题。
5. **评测升级**：100 题 + LLM-as-judge（relevance / faithfulness / coverage）+ 30 条人工校准。

### P1 交互与可靠性

- ~~`SqliteSaver` 持久化会话、会话列表/续跑~~（P0-1 已完成）；
- ~~节点级 Trace、成本归因、价目表~~（P0-2 已完成）；
- ~~本地知识库混合检索（BM25 + 向量 + RRF）~~（P0-3 已完成）；
- ~~报告质量闭环：证据卡片化 / 大纲 / 分节写作 / 引用硬校验~~（已完成，见 §6.9）；
- ~~多轮追问入口、取消运行、知识库面板~~（已完成，见 §6.10）；
- ~~搜索/抓取缓存、并发抓取、写操作审计/幂等、GBK 控制台兜底~~（已完成，见 §6.11）；
- ~~Word 导出、历史检索、成本看板、多轮报告 diff~~（已完成，见 §6.12）；
- ~~运行时性能修复：超时放大 / 分节并发 / 耗时归因 / trace 时间戳~~（已完成，见 §6.13）；
- 仍待做：LLM token 流式、页面内改稿、断点续跑（普通节点中断后从第 N 步继续）；
- 真实模型 + LLM-as-judge 评测；提示注入防御。

### P1 工程化

- ~~搜索/抓取缓存、并发抓取（降低 P95）~~（已完成，见 §6.11）；
- PDF 解析、官方搜索 API（Tavily/Bocha/Serper）作为第一提供方；
- 依赖锁定、CI（pytest + mock eval + 前端语法检查）、Docker 部署。

### P2 产品化

- ~~报告导出 Word、历史检索、成本看板、多轮报告 diff~~（已完成，见 §6.12）；
- 服务端 PDF、分享链接（当前为只读报告页 + 打印/PDF）；
- ~~真实 SMTP/Notion 前的幂等键 + 写操作审计~~（已完成，见 §6.11）；
- 登录/多用户/配额、OpenTelemetry/LangSmith trace、指标面板。

## 11. 关键文件索引

| 文件 | 说明 |
| --- | --- |
| [README.md](README.md) | 安装、运行、验收、已知限制 |
| [开发文档/OPTIMIZATION.md](开发文档/OPTIMIZATION.md) | 优化路线图 + P0 实施记录/前后对比 |
| [开发文档/eval_report.md](开发文档/eval_report.md) | 40 题评测报告（指标、失败案例、消融、P0 对比） |
| [开发文档/FUNCTIONAL_ACCEPTANCE.md](开发文档/FUNCTIONAL_ACCEPTANCE.md) | 9 项功能闭环验收报告 |
| [graph.py](graph.py) | 12 节点图、interrupt、条件边、finalize |
| [quality.py](quality.py) | 子问题覆盖度 + claim 支持校验 |
| [reporting.py](reporting.py) | 证据卡片化 / 大纲 / 引用硬校验 / 程序修复 |
| [tools.py](tools.py) | 5 工具、重试/熔断、SSRF、写门禁 |
| [llm_client.py](llm_client.py) | LLM 客户端 + 离线回退 |
| [prompts.py](prompts.py) | 全部提示词 |
| [web.py](web.py) / [index.html](index.html) | Web 后端 / 单页前端 |
| [launch.html](launch.html) / [start.bat](start.bat) | 一键启用启动页 / Windows 启动脚本 |
| [cancel.py](cancel.py) | 协作式取消登记表（节点边界生效） |
| [cache.py](cache.py) | 搜索/抓取 TTL 缓存 |
| [docx_export.py](docx_export.py) | 报告 Markdown → Word 导出 |
| [persistence.py](persistence.py) | SQLite checkpointer + 会话索引（历史/多轮）+ 写操作审计/幂等 |
| [rag.py](rag.py) | 知识库分块 / BM25 / 向量 / RRF / 索引缓存 |
| [tracing.py](tracing.py) | 节点 Span + 模型价目表成本归因 |
| [knowledge/](knowledge/) | 本地知识库文档（3 篇，14 个片段） |
| [evaluation/run_eval.py](evaluation/run_eval.py) | 评测入口 |
| [tests/test_research_quality.py](tests/test_research_quality.py) | P0 覆盖度/补检/断言校验测试 |
| [tests/test_persistence.py](tests/test_persistence.py) | P0-1 重启恢复/历史 API/多轮上下文测试 |
| [tests/test_tracing.py](tests/test_tracing.py) | P0-2 价目表/Span/成本归因/API 测试 |
| [tests/test_rag.py](tests/test_rag.py) | P0-3 分块/BM25/降级/图级知识库来源测试 |
| [tests/test_reporting.py](tests/test_reporting.py) | 报告质量 21 例：卡片化/大纲/引用校验/修复/重写回归保护 |

## 12. 复现命令速查

```bash
# 配置与依赖
python check_llm.py

# 跑一次研究（交互）
python main.py "LangGraph 如何实现人工中断？"

# Web
python web.py

# 测试 / 验收 / 评测
pytest -q
python evaluation/acceptance_check.py
python evaluation/run_eval.py --mode mock --tag mock_p0
python evaluation/run_eval.py --mode real --tag real_p0
python evaluation/make_report.py
```

---

**说明**：本文是当前工作区快照，不替代 `README.md` 的详细说明；数字类结论以
`evaluation/results/real_p0.summary.json`、`mock_p0.summary.json` 与 `开发文档/FUNCTIONAL_ACCEPTANCE.md` 为准。
