# 场景 Profile 设计与技术选型改造清单

- 版本：v1.2（已实现 + 检索/抓取加固）
- 日期：2026-12-10（2026-12-19 增补）
- 状态：P0 共同底座 + `tech` profile 已落地；`pytest -q` → **380 passed**（新增 71 例）；本文件保留设计依据，实现如有差异以代码为准
- 关联：[质量与可靠性设计.md](质量与可靠性设计.md)、[接口文档.md](接口文档.md)、[测试与验收.md](测试与验收.md)、[检索与抓取加固.md](检索与抓取加固.md)

## 1. 背景与目标

上一轮结论：5 个场景（技术选型 / 市场调研 / 投资尽调 / 学术综述 / 定时简报）可以共用同一套 14 节点流程，差异集中在 5 个变量：检索策略、数据源、抽取 schema、报告模板、评测集。

本设计只做第 0 步：**把"场景差异"从 `graph.py` 的正则分支里抽出来，变成可配置的 Profile**，并为技术选型场景定义第一个真实 profile。

**目标**

1. 场景可插拔：新增场景 = 加一段 JSON + 一个评测集，不改编排拓扑。
2. 零配置兼容：不传 profile、不设 `AGENT_PROFILE`、不开自动路由时，行为与当前版本完全一致（原 309 个测试一个不改，现共 380 个全绿）。
3. 可按请求选择：`/api/research` 可带 `profile` 字段；CLI 支持 `--profile`。
4. 参数可调：页数、轮次、报告字数、必需小节、官方源白名单等只改配置，不改代码。

**非目标（本期不做）**

- 不做 PDF 解析、任务调度、冲突检测（后续共享能力）。
- 不做多实体矩阵渲染（市场调研的增量）。
- 不做按问题自动路由到 profile（`auto_route`，留开关，默认关）。
- 不做 UI 可视化编辑 profile（文件 + git 管理）。

## 2. 设计原则

1. **流程通用、场景配置、能力插件**：节点只读"参数"，不读"行业词"。
2. **auto 即现状**：`auto` profile 精确复刻当前行为，作为回归基线。
3. **配置只描述数值/文案，不描述代码**：profile 里不出现 Python 表达式、不出现函数名。
4. **显式优先、逐级兜底**：请求 > 环境变量 > profile 文件 > 内建默认。
5. **失败可预期**：profile 文件坏了启动即报错（fail fast）；请求里的 profile 非法返回 400；不静默吞。

## 3. 关键决策

| 决策 | 选择 | 理由 |
|---|---|---|
| 配置格式 | **JSON**（`config/profiles.json`） | 无新依赖；便于 `/api/config` 读写；Python 3.11+ 都有 |
| 默认 profile | `auto` | 行为与现状逐字节一致，回归风险最低 |
| 解析优先级 | 请求 profile > `AGENT_PROFILE` > `AGENT_PROFILE_AUTO_ROUTE=1` 时的 `match` 自动路由 > `default_profile` | 请求与运维显式选择永远优先；自动路由只作为兜底 |
| 数值优先级 | **显式 env（与内建默认不同）> profile > 内建默认** | 现有测试大量 monkeypatch env（如 `AGENT_REPORT_MAX_CHARS=400`），env 必须能压过 profile；`.env` 里等于默认值的配置（如 `AGENT_MAX_PAGES=3`）忽略，避免 profile 永远不生效 |
| 自动路由 | 默认关闭；开启后按 `profiles.<id>.match` 正则匹配，命中第一个非 auto 场景 | 不让现有 40 题技术题行为在默认配置下改变 |
| 扩展方式 | `extends` 深合并 | 5 个 profile 有 80% 相同字段，避免复制粘贴 |
| 状态传递 | profile 快照写进 LangGraph state | 中断恢复（checkpoint）后仍知道用哪个 profile |
| 自动路由 | 本期关闭 | 改路由会改现有 40 题的技术题行为，先不动 |

## 4. `config/profiles.json` 规范

### 4.1 顶层结构

```json
{
  "version": 1,
  "default_profile": "auto",
  "profiles": {
    "auto": { "...": "..." },
    "tech": { "extends": "auto", "...": "..." }
  }
}
```

### 4.2 Profile 字段表

| 字段 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `label` | string | 必填 | 前端下拉显示名 |
| `description` | string | `""` | 一句话说明 |
| `extends` | string | 无 | 继承的 profile id，深合并（子覆盖父） |
| `match` | string[] | `[]` | 预留：自动路由用的正则；本期不生效 |
| `plan.sub_questions` | int 3..6 | 3 | 规划拆几个子问题 |
| `plan.max_queries` | int 1..12 | 3 | 首轮最多几条检索词 |
| `plan.query_intents` | string[] | `[]` | 追加到查询里的意图词（如"官方文档"） |
| `plan.ensure_official_site_query` | bool | `false` | 是否强制补一条 `site:` 官方站查询 |
| `plan.ensure_github_query` | bool | `false` | 是否补一条 GitHub/Release 查询 |
| `retrieval.max_pages` | int 1..30 | 3 | 首轮目标抓取页数 |
| `retrieval.max_pages_hard` | int | 6 | 抓取页数硬上限，必须 ≥ `max_pages` |
| `retrieval.page_bonus` | object | `{"comparison":1,"multihop":1,"round":1}` | 对比/多跳/补检轮的加页数 |
| `retrieval.max_retrieval_rounds` | int 1..3 | 2 | 最多检索轮次（含首轮） |
| `retrieval.max_gap_queries` | int 1..5 | 2 | 补检轮最多几条 query |
| `retrieval.coverage_min` | float 0..1 | 0.75 | 低于该覆盖率触发补检 |
| `retrieval.coverage_threshold` | float 0..1 | 0.6 | 单个子问题算"已覆盖"的阈值 |
| `retrieval.fetch_concurrency` | int 1..8 | 3 | 并发抓取数 |
| `retrieval.search_concurrency` | int 1..6 | 1 | 并发搜索数（1=现状串行） |
| `evidence.max_cards` | int 8..30 | 20 | 进写作提示词的证据卡片上限 |
| `evidence.extraction_schema` | enum | `default` | `default/tech/market/invest/academic`，决定抽取提示词补充字段 |
| `evidence.snippet_fallback` | bool | `true` | 抓不到正文时是否用搜索摘要兜底 |
| `report.max_chars` | int 200..20000 | 1000 | 报告正文上限（不含来源清单） |
| `report.max_sections` | int 1..5 | 3 | 按子问题最多分几节 |
| `report.section_chars` | int 80..2000 | 250 | 单节写作上限（提示词里的“本节 ≤N 字”） |
| `report.required_sections` | string[] | 摘要/关键发现/分析与推演/局限与未证实 | 缺一节即校验失败 |
| `report.table_mode` | enum | `none` | `none/comparison/market/matrix`；comparison=对比题必须有表 |
| `report.keep_code_blocks` | bool | `false` | 压缩报告时保留 ```` ``` ```` 代码块 |
| `report.instructions` | string | `""` | 追加到写作提示词的领域说明（纯文案） |
| `sources.official_host_hints` | string[] | 技术站列表 | 官方源加权域名片段 |
| `sources.research_host_hints` | string[] | `[]` | 研报/学术源加权 |
| `sources.media_host_hints` | string[] | `[]` | 媒体源加权 |
| `sources.domain_blacklist` | string[] | `[]` | 直接丢弃的域名 |
| `sources.date_strict` | bool | `false` | 是否强校验问题年份与证据年份 |
| `tools.enabled` | string[] | 5 个内置工具 | 本 profile 允许的工具 |
| `eval.dataset` | string | `evaluation/dataset.jsonl` | 该场景的评测集 |
| `export.formats` | string[] | `["md","docx"]` | 导出格式 |

### 4.3 完整示例

`auto`（现状基线，节选；完整字段按上表默认值补齐）：

```json
{
  "version": 1,
  "default_profile": "auto",
  "profiles": {
    "auto": {
      "label": "自动（现状行为）",
      "description": "不改变现有逻辑：技术/对比/市场/争议由既有正则判定",
      "match": [],
      "plan": {
        "sub_questions": 3,
        "max_queries": 3,
        "query_intents": [],
        "ensure_official_site_query": false,
        "ensure_github_query": false
      },
      "retrieval": {
        "max_pages": 3,
        "max_pages_hard": 6,
        "page_bonus": {"comparison": 1, "multihop": 1, "round": 1},
        "max_retrieval_rounds": 2,
        "max_gap_queries": 2,
        "coverage_min": 0.75,
        "coverage_threshold": 0.6,
        "fetch_concurrency": 3,
        "search_concurrency": 1
      },
      "evidence": {"max_cards": 20, "extraction_schema": "default", "snippet_fallback": true},
      "report": {
        "max_chars": 1000,
        "max_sections": 3,
        "section_chars": 250,
        "required_sections": ["摘要", "关键发现", "分析与推演", "局限与未证实"],
        "table_mode": "none",
        "keep_code_blocks": false,
        "instructions": ""
      },
      "sources": {
        "official_host_hints": [],
        "research_host_hints": [],
        "media_host_hints": [],
        "domain_blacklist": [],
        "date_strict": false
      },
      "tools": {"enabled": ["search_web", "fetch_page", "summarize_sources", "send_email", "save_to_notion"]},
      "eval": {"dataset": "evaluation/dataset.jsonl"},
      "export": {"formats": ["md", "docx"]}
    }
  }
}
```

> 注：`auto` 的 `official_host_hints` 留空表示沿用 `graph.py` 现有 `OFFICIAL_HOST_HINTS`；这是"现状兼容"的唯一特例，代码里写成 `profile.sources.official_host_hints or OFFICIAL_HOST_HINTS`。新 profile 建议显式写全。

`tech`（技术选型，完整）：

```json
{
  "extends": "auto",
  "label": "技术选型与开发指南",
  "description": "面向开发者的技术雷达：官方文档优先、版本/参数准确、A/B/C 对比矩阵",
  "match": ["LangChain", "LangGraph", "RAG", "向量数据库", "Chroma", "Milvus", "选型", "技术栈", "SDK", "API"],
  "plan": {
    "sub_questions": 5,
    "max_queries": 5,
    "query_intents": ["官方文档", "GitHub", "release notes", "benchmark"],
    "ensure_official_site_query": true,
    "ensure_github_query": true
  },
  "retrieval": {
    "max_pages": 6,
    "max_pages_hard": 10,
    "page_bonus": {"comparison": 2, "multihop": 1, "round": 1},
    "max_retrieval_rounds": 2,
    "fetch_concurrency": 3,
    "search_concurrency": 3
  },
  "evidence": {"max_cards": 24, "extraction_schema": "tech", "snippet_fallback": true},
  "report": {
    "max_chars": 1600,
    "max_sections": 3,
    "section_chars": 400,
    "required_sections": ["摘要", "关键发现", "分析与推演", "局限与未证实"],
    "table_mode": "comparison",
    "keep_code_blocks": true,
    "instructions": "读者是开发者。参数、配置、版本号、兼容性优先于评价；官方文档 > 官方博客 > 维护良好的社区文章 > 个人博客；代码片段保留语言标记；不确定的版本写「未注明」。"
  },
  "sources": {
    "official_host_hints": [
      "docs.langchain.com", "python.langchain.com", "langchain.com",
      "github.com", "raw.githubusercontent.com", "pypi.org", "npmjs.com",
      "huggingface.co", "modelcontextprotocol.io", "docs.anthropic.com",
      "platform.openai.com", "milvus.io", "docs.trychroma.com", "trychroma.com",
      "qdrant.tech", "weaviate.io", "docs.python.org", "developer.mozilla.org",
      "fastapi.tiangolo.com", "pydantic.dev", "readthedocs.io"
    ],
    "research_host_hints": ["arxiv.org", "wikipedia.org"],
    "media_host_hints": [],
    "domain_blacklist": [],
    "date_strict": false
  },
  "tools": {"enabled": ["search_web", "fetch_page", "summarize_sources", "send_email", "save_to_notion"]},
  "eval": {"dataset": "evaluation/datasets/tech_selection.jsonl"},
  "export": {"formats": ["md", "docx"]}
}
```

### 4.4 校验规则

加载时逐项校验，错误信息带字段路径（如 `profiles.tech.retrieval.max_pages_hard`）：

1. JSON 可解析、UTF-8、顶层有 `version/default_profile/profiles`。
2. `profiles` 非空，`default_profile` 必须存在。
3. id 匹配 `^[a-z][a-z0-9_\-]{1,31}$`。
4. 枚举字段取值合法（`extraction_schema/table_mode/export.formats`）。
5. 数值范围按 4.2 表；`max_pages_hard >= max_pages`；`coverage_min/threshold` 在 0..1。
6. `required_sections` 必须包含 `摘要` 与 `局限与未证实`。
7. `extends` 必须存在且无循环。
8. 未知字段：**不报错**，记一条 warning（便于向后兼容新增字段）。
9. `AGENT_PROFILES_STRICT=1`（默认）时启动失败；设 0 时回退 `auto` 并打印原因。

### 4.5 加载与解析 API（新增 `profiles.py`）

```python
DEFAULT_PATH = Path("config/profiles.json")

def load(path: str | Path | None = None, *, force: bool = False) -> dict
def validate(raw: dict) -> list[str]              # 返回错误列表，空=通过
def get(profile_id: str | None = None, *, question: str = "") -> dict
def get_or_raise(profile_id: str) -> dict         # web 层用，未知抛 ProfileNotFound
def list_profiles() -> list[dict]                 # [{id,label,description,is_default}]
def reset_cache() -> None                         # 测试用
```

- 缓存按 mtime 失效；`AGENT_PROFILES_PATH` 可覆盖路径。
- `get()` 解析顺序：显式 id（未知→抛错）→ `AGENT_PROFILE`（未知→告警+auto）→ `default_profile`。
- 返回的是合并后的深拷贝，调用方不得修改缓存。

## 5. 共同底座改造清单（P0）

> 原则：**保留现有模块常量**（`graph.MAX_PAGES` 等被测试直接引用），只新增 profile 感知的取值函数。

| 编号 | 文件 | 改动 | 验收 | 风险 |
|---|---|---|---|---|
| P0-1 | `profiles.py`（新增） | 4.5 的 API + 校验 + 深合并 + mtime 缓存 | 单测覆盖合法/非法/继承/循环/缓存 | 低 |
| P0-2 | `config/profiles.json`（新增） | `auto` + `tech` 两个 profile | `profiles.get()` 返回默认 auto | 低 |
| P0-3 | `state.py` | `ResearchState` 加 `profile_id: str`、`profile: dict`；`new_state(..., profile=None)` 快照写入 | 中断恢复后 state 仍有 profile | 中：checkpoint 旧数据无字段 → 节点兜底 `state.get("profile") or get()` |
| P0-4 | `graph.py` | 新增 `_profile(state)`、`_p(state, "retrieval.max_pages", "AGENT_MAX_PAGES", 3)`；改造点见 5.1 | 不传 profile 时行为不变 | 中 |
| P0-5 | `prompts.py` | 新增 `profile_report_instructions(profile)`、`plan_system(profile)`、`summarize_system(profile)`；现有函数加 `profile=None` 关键字 | 默认 None 输出与现在逐字一致 | 中：签名为关键字参数，默认值保证旧调用不变 |
| P0-6 | `reporting.py` | `report_char_limit(profile=None)`、`validate_draft(..., profile=None)`、`compact_report(..., profile=None)`；压缩时保护代码块（`keep_code_blocks`） | 默认调用结果不变 | 中 |
| P0-7 | `llm_client.py` | `plan_research(..., profile=None)`、`summarize_evidence(..., profile=None)`、`draft_report(..., profile=None)`、`rewrite_draft(..., profile=None)`，把 profile 拼进 system prompt | 默认 None 不改变提示词 | 中 |
| P0-8 | `quality.py` | 不改签名；`compute_coverage(..., threshold=...)` 与 `check_coverage` 的 `min_rate` 都由 graph 传 profile 值 | 覆盖率行为可配 | 低 |
| P0-9 | `web.py` | `ResearchRequest.profile: str = ""`；`GET /api/profiles`；`profile` 非法→400；session 详情带 `profile_id`；`GET /api/config` 返回 profiles | 接口文档同步 | 低 |
| P0-10 | `main.py` | `--profile` 参数 | CLI 可指定 | 低 |
| P0-11 | `tests/test_profiles.py`（新增） | 21 个用例 | 与 309 个旧测试一起全绿（共 380） | 低 |
| P0-12 | 文档 | 本文 + `接口文档.md` + `测试与验收.md` 的数量/接口更新 | 文档一致 | 低 |

### 5.1 `graph.py` 逐点改造

| 位置 | 现在 | 改成 |
|---|---|---|
| `plan_research` | 调 `llm.plan_research(question, tools, context)` | 加 `profile=state["profile"]`；`_ensure_how_queries` 受 `plan.ensure_official_site_query` 控制；新增 `_ensure_github_queries` 受 `plan.ensure_github_query` 控制 |
| `_ensure_intent_queries` | 硬编码市场/争议意图词 | 意图词移入 `plan.query_intents`；auto 用原硬编码保持行为 |
| `_page_target` | `MAX_PAGES` + 固定 +1/+1 | base/hard/bonus 全部取自 profile；auto 数值与现状一致 |
| `_rank_bonus` | 固定 `OFFICIAL_HOST_HINTS` | `profile.sources.official_host_hints or OFFICIAL_HOST_HINTS`；黑名单过滤 |
| `check_coverage` | `COVERAGE_MIN_RATE` | profile `retrieval.coverage_min`；auto 取 env |
| 证据抽取（`llm.summarize_evidence`） | 固定 schema 提示 | `evidence.extraction_schema` 传给 `summarize_evidence`，按场景追加字段说明 |
| `draft_review` | `report_char_limit()`、`validate_draft(...)` | 传 profile；`table_mode`/`required_sections` 取自 profile |
| `finalize` | 无 | `final_output["profile_id"]` |
| `build_graph` | 无 | 不变（profile 走 state，不改拓扑） |

### 5.2 兼容性验证

1. `AGENT_PROFILE` 未设置、请求不带 profile ⇒ `auto`：现有 309 个测试全部通过，断言不改。
2. 同一问题、`mock` 模式下，改造前后 `final_output.report` 逐字符对比（抽 5 题）。
3. 环境变量优先级：`AGENT_REPORT_MAX_CHARS=400` + `tech` profile（1600）⇒ 生效 400（现有测试依赖此行为）。
4. 旧 checkpoint（无 profile 字段）恢复：节点兜底 `auto`，不崩。
5. 非法 profile 文件：启动报错信息包含字段路径；`AGENT_PROFILES_STRICT=0` 时回退 auto。

## 6. 技术选型（tech）Profile 改造清单

profile 定义见 4.3。除配置外，还需要以下代码/资产改动：

| 编号 | 改动 | 文件 | 说明 | 验收 |
|---|---|---|---|---|
| T1 | 写入 `tech` profile | `config/profiles.json` | 4.3 的 JSON | `profiles.get("tech")` 合并后字段正确 |
| T2 | 官方站查询兜底 | `graph.py` 新增 `_ensure_tech_queries` | 复用 `llm_client.framework_site`：识别框架后补 `site:docs.xxx` 查询；已存在不重复 | 查询里至少 1 条 `site:` |
| T3 | GitHub/Release 查询 | `graph.py` `plan_research` | `ensure_github_query` 为真时补 `repo release/changelog` 查询 | 至少 1 条含 github/ release |
| T4 | 官方源加权 | `graph.py` `_rank_bonus` | 白名单来自 profile；`/docs /api /reference /guide` 路径继续加权 | tech profile 官方源占比提升 |
| T5 | 技术抽取 schema | `llm_client.summarize_evidence` + `prompts.SUMMARIZE_SYSTEM` | 追加字段：`kind ∈ api/config/version/benchmark/migration/opinion`、`version`、`applies_to` | 证据里能读到 `kind/version` |
| T6 | 报告模板 | `prompts.py` + `reporting.py` | 对比题强制表格（现有）；`keep_code_blocks=true`；正文上限 1600 | 报告含表格与代码块，不超 1600 字 |
| T7 | 压缩保留代码块 | `reporting.compact_report` | 与表格同级保护 ```` ``` ```` 块 | 压到 1600 字后代码块不丢 |
| T8 | 评测集 | `evaluation/datasets/tech_selection.jsonl`（新增） | 20 题：技术选型/API 用法/版本差异；字段 `expected_facts/official_domains/expected_version` | 文件可被评测脚本读取 |
| T9 | 评测脚本 | `evaluation/run_eval.py` | 加 `--profile`、`--dataset`；结果里记录 profile | `--profile tech` 可跑 |
| T10 | 单测 | `tests/test_profile_tech.py`（新增） | 见 6.2 | 全绿 |

### 6.1 评测指标（20 题 gold set）

| 指标 | 目标 | 测法 |
|---|---|---|
| 引用可追溯/可点击 | 100% | 沿用现有 `citation_trace_rate`/`clickable_rate` |
| 官方来源占比 | ≥60% | 证据 URL 命中 `official_host_hints` 的比例 |
| 对比表格出现率（对比题） | 100% | `has_markdown_table` + 表头维度数 ≥3 |
| 代码块保留率（有代码题） | 100% | 报告含 ```` ``` ```` |
| 版本/日期命中率 | ≥80% | gold 里 `expected_version` 出现在报告或引用中 |
| 平均耗时/成本 | ≤90s / ≤¥0.5 | 现有 `elapsed_ms/cost_cny` |

### 6.2 新增测试（`tests/test_profile_tech.py`）

1. `tech` 的 `max_chars=1600`：构造 2000 字草稿 → 压缩到 ≤1600 且代码块保留。
2. `table_mode=comparison`：对比题无表格 → 校验报 `missing_comparison_table`。
3. `ensure_official_site_query`：mock 规划无 `site:` → 自动补一条。
4. `ensure_github_query`：同上，补 GitHub 查询。
5. `official_host_hints`：官方 URL 排名高于普通博客。
6. `keep_code_blocks`：`compact_report` 不删代码块。
7. env 优先级：`AGENT_REPORT_MAX_CHARS=400` 压过 tech 的 1600。
8. `final_output.profile_id == "tech"`。

## 7. 实施顺序与工时

| 阶段 | 内容 | 工时 |
|---|---|---|
| ① | `profiles.py` + `config/profiles.json` + `tests/test_profiles.py` | 0.5d |
| ② | `state.py` + `graph.py` 逐点改造 + 回归 | 0.5–1d |
| ③ | `prompts.py`/`llm_client.py`/`reporting.py` 接 profile + 代码块保护 | 0.5d |
| ④ | `web.py`（`/api/profiles`、请求字段）+ `main.py --profile` | 0.25d |
| ⑤ | `tech` profile 细化 + 20 题评测集 + 评测脚本 `--profile` | 0.5–1d |
| ⑥ | 文档 + 全量回归 | 0.25d |
| 合计 | | **2–3d** |

每阶段独立可回滚：① 只加文件；②③ 默认 None/auto 不改变行为；④ 新接口向后兼容；⑤ 只加评测资产。

## 8. 风险与回滚

| 风险 | 影响 | 规避 |
|---|---|---|
| 模块常量被测试直接引用 | 测试红 | 保留常量；profile 只在节点运行时覆盖 |
| prompt 签名改动波及 15+ 调用点 | 运行时 TypeError | 统一 `profile=None` 关键字默认值；`grep` 全量核对 |
| profile 写入 checkpoint 后 schema 演进 | 旧会话恢复失败 | 节点 `.get()` 兜底；state 里只放 JSON-safe 快照 |
| 报告上限从 1000→1600 改变技术题产物 | 质量/长度回归 | tech 才生效；auto 仍 1000；评测集单看 |
| 并发搜索改变抓取顺序 | 结果不稳定 | `search_concurrency` 默认 1；先只对 tech 开 3 |
| 未知 profile 静默回退 | 用户以为生效 | 请求显式非法 → 400；env 非法 → 告警日志 |

回滚：删除 `config/profiles.json` 并把 `AGENT_PROFILE` 置空即可回到旧行为；代码上 `profiles.get()` 失败一律回退 auto。

## 9. 已确认与实现记录

按“推荐项”落地，最终决定：

1. **格式**：JSON（`config/profiles.json`），无新依赖；
2. **优先级**：显式 env（与内建默认不同）> profile > 内建默认；`.env` 中等于默认值的项被忽略；
3. **tech 报告上限**：1600 字（先用评测集看效果，再调配置，不改代码）；
4. **UI**：已加问句下方「研究场景」下拉（`index.html`，`GET /api/profiles` 填充、`localStorage` 记忆、随请求提交 `profile`）；
5. **auto 路由**：已实现，默认关闭；`AGENT_PROFILE_AUTO_ROUTE=1` 时按 `match` 正则匹配场景（显式选择仍优先）；
6. **技术选型评测集**：已建 `evaluation/datasets/tech_selection.jsonl`（20 题：API 用法 / 对比 / 版本差异 / 迁移各 5 题）。

实现清单（与设计略有调整，以代码为准）：

| 文件 | 状态 |
| --- | --- |
| `profiles.py`（新增） | 加载/校验/`extends` 合并/缓存/`get`/`list_profiles`/`ProfileNotFound`；`AGENT_PROFILE_AUTO_ROUTE` 自动路由 |
| `config/profiles.json`（新增） | `auto` + `tech` |
| `index.html` | 问句下方「研究场景」下拉（`#profile-select` / `#profile-desc`）、`loadProfiles`、`localStorage` 记忆、报告详情显示场景 |
| `state.py` | `profile_id` / `profile` 快照；`new_state(..., profile=)` |
| `graph.py` | 检索页数/轮次/阈值/证据卡片/报告上限/官方源白名单/场景查询全部走 profile；`final_output.profile_id`；重写后补市场表 |
| `prompts.py` | `plan_system` / `summarize_system` / `outline_system` / `draft_system` / `draft_section_system` / `rewrite_system`；auto 返回原常量 |
| `llm_client.py` | `plan_research` / `summarize_evidence` / `plan_outline` / `draft_report` / `rewrite_draft` 接受 `profile` |
| `reporting.py` | `report_char_limit(profile)` / `validate_draft(..., profile)` / `compact_report(..., profile)`；压缩保护代码块 |
| `tools.py` | `summarize_sources` 增加可选 `extraction_schema` |
| `web.py` | `ResearchRequest.profile`、`GET /api/profiles`、会话 `profile_id`、未知 profile 400 |
| `main.py` | `--profile` |
| `evaluation/run_eval.py` | `--profile` / `--dataset`；指标加 `official_source_rate` / `table_rate` / `code_block_rate` |
| `tests/test_profiles.py` / `tests/test_profile_tech.py` / `tests/test_profile_ui.py` / `tests/test_search_quality.py` | 21 + 23 + 4 + 23 例，全绿（总计 380） |

验收结果：`pytest -q` → **380 passed**；mock 跑 tech 评测集 3 题通过（profile_id/官方源/表格字段均已入库）；
**20 题真实联网评测**见 [场景二评测结果.md](场景二评测结果.md)：v1 成功 20/20，但官方源占比 5.7%、
表格率 80%（对比题）、代码块率 60%、平均 139.5s；**检索/抓取加固后 v6** 成功 19/20（T18 根因修复后重跑成功）、
官方源 48.4%、对比表格 5/5、证据 67→103、平均 110.2s；**v7（前 14 题，中途停止）** 14/14 成功、抓取来源官方占比 76.2%（日志口径）。
检索与抓取加固的设计与限制见 [检索与抓取加固.md](检索与抓取加固.md)。
