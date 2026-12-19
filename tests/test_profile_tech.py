"""场景二（tech）profile 的检索、报告与压缩行为测试。"""

from __future__ import annotations

import pytest

import graph
import profiles
import prompts
import reporting
from state import new_state


@pytest.fixture()
def tech():
    profiles.reset_cache()
    yield profiles.get("tech")
    profiles.reset_cache()


def test_tech_profile_report_limit_and_auto_baseline(monkeypatch):
    monkeypatch.delenv("AGENT_REPORT_MAX_CHARS", raising=False)
    tech = profiles.get("tech")
    auto = profiles.get("auto")

    assert reporting.report_char_limit(tech) == 1600
    assert reporting.report_char_limit(auto) == 1000
    assert reporting.report_char_limit() == 1000


def test_env_limit_overrides_profile(monkeypatch, tech):
    monkeypatch.setenv("AGENT_REPORT_MAX_CHARS", "400")

    assert reporting.report_char_limit(tech) == 400


def test_compaction_keeps_code_block(tech):
    filler = "这是一段很长的解释，用来把报告撑到字数上限以上。" * 80
    draft = (
        "## 摘要\n\n先给结论[S1]。\n\n"
        "## 实现步骤\n\n按官方文档配置。\n\n"
        "```python\nfrom langgraph.types import interrupt\n\ndef node(state):\n    return interrupt({'type': 'review'})\n```\n\n"
        f"## 补充说明\n\n{filler}\n\n"
        "## 关键发现\n\n"
        "- 结论一[S1]\n- 结论二[S1]\n- 结论三[S1]\n- 结论四[S1]\n- 结论五[S1]\n- 结论六[S1]\n\n"
        "## 分析与推演\n\n【推断】依据 S1 可推知该配置生效[S1]。\n\n"
        "## 局限与未证实\n\n- 仅单一来源。\n"
    )

    compacted, fixes = reporting.compact_report(draft, profile=tech)

    assert "```python" in compacted
    assert "interrupt" in compacted
    assert reporting.report_chars(compacted) <= 1600
    assert fixes


def test_comparison_table_required_for_tech(tech):
    evidence = [{"claim": "Claude 支持长上下文。", "quote": "Claude 支持长上下文。", "source_url": "https://example.org/a"}]
    draft = (
        "## 摘要\n\nClaude 支持长上下文[S1]。\n\n"
        "## 关键发现\n\n- Claude 支持长上下文[S1]\n\n"
        "## 分析与推演\n\n【推断】长上下文适合文档分析[S1]。\n\n"
        "## 局限与未证实\n\n- 单一来源。\n"
    )

    result = reporting.validate_draft(
        draft,
        evidence,
        question="Claude 和 GPT 有什么区别？",
        comparison=True,
        profile=tech,
    )

    assert any(issue["code"] == "missing_comparison_table" for issue in result["issues"])


def test_ensure_profile_queries_adds_site_and_github(tech):
    queries = [{"query": "LangGraph 和 CrewAI 有什么区别", "max_results": 5}]

    ensured = graph._ensure_profile_queries("LangGraph 和 CrewAI 有什么区别？", queries, tech)
    text = " ".join(item["query"] for item in ensured)

    assert "site:" in text
    assert "github" in text.lower()


def test_auto_profile_keeps_queries_unchanged():
    auto = profiles.get("auto")
    queries = [{"query": "LangGraph 是什么", "max_results": 5}]

    ensured = graph._ensure_profile_queries("LangGraph 是什么？", queries, auto)

    assert ensured == queries


def test_tech_page_target_uses_profile_base(tech):
    state = new_state("LangGraph 是什么？", profile=tech)
    state["plan"] = {"sub_questions": ["子问题"]}

    # base 6；问题含“什么”不触发对比/多跳加页
    assert graph._page_target(state) == 6


def test_tech_official_host_ranked_higher(tech):
    official = {"title": "LangGraph docs", "snippet": "", "url": "https://docs.langchain.com/oss/python/langgraph/overview"}
    blog = {"title": "LangGraph 教程", "snippet": "", "url": "https://example.com/blog/langgraph"}

    assert graph._rank_bonus(official, [], profile=tech) > graph._rank_bonus(blog, [], profile=tech)


def test_prompts_baseline_unchanged_for_auto():
    auto = profiles.get("auto")

    assert prompts.plan_system(auto) == prompts.PLAN_SYSTEM
    assert prompts.draft_system(auto) == prompts.DRAFT_SYSTEM
    assert prompts.outline_system(auto) == prompts.OUTLINE_SYSTEM


def test_prompts_include_tech_requirements(tech):
    assert "场景检索要求" in prompts.plan_system(tech)
    summarize = prompts.summarize_system("tech", tech)
    assert "kind" in summarize and "version" in summarize
    section_user = prompts.draft_section_user(
        "LangGraph 如何实现中断？",
        {"title": "实现步骤", "goal": "写清 API"},
        [{"claim": "interrupt 暂停", "quote": "interrupt 暂停", "source_url": "https://docs.langchain.com/x"}],
        profile=tech,
    )
    assert "≤400 字" in section_user


def test_tech_profile_state_snapshot():
    tech = profiles.get("tech")
    state = new_state("LangGraph 是什么", profile=tech)

    assert state["profile_id"] == "tech"
    assert state["profile"]["report"]["max_chars"] == 1600


def test_tech_dataset_is_loadable():
    import json

    path = profiles.get("tech")["eval"]["dataset"]
    entries = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]

    assert len(entries) == 20
    assert {entry["category"] for entry in entries} == {
        "api_usage",
        "comparison",
        "version_diff",
        "migration",
    }
    assert all(entry.get("official_domains") for entry in entries)


def test_comparison_table_fallback_inserted_when_missing():
    evidence = [
        {"claim": "LangGraph 用图编排状态。", "quote": "LangGraph 用图编排状态。", "source_url": "https://example.org/a"},
        {"claim": "CrewAI 用角色分工。", "quote": "CrewAI 用角色分工。", "source_url": "https://example.org/b"},
    ]
    draft = (
        "## 摘要\n\n两者定位不同[S1][S2]。\n\n"
        "## 关键发现\n\n- 一条[S1]\n\n"
        "## 分析与推演\n\n【推断】可推知[S1]。\n\n"
        "## 局限与未证实\n\n- 单一来源。\n"
    )

    fixed, fixes = reporting.ensure_comparison_table(draft, evidence)

    assert reporting.has_markdown_table(fixed)
    assert "[S1]" in fixed and "[S2]" in fixed
    assert any(item["code"] == "inserted_comparison_table" for item in fixes)


def test_code_block_fallback_uses_evidence_fence_only():
    evidence = [
        {
            "claim": "用 interrupt 暂停节点。",
            "quote": "Use it like this:\n```python\nfrom langgraph.types import interrupt\n\ndef node(state):\n    return interrupt({})\n```",
            "source_url": "https://example.org/code",
        },
        {"claim": "没有代码的证据。", "quote": "这是一段普通说明文字。", "source_url": "https://example.org/text"},
    ]
    draft = (
        "## 摘要\n\n先给结论[S1]。\n\n"
        "## 关键发现\n\n- 一条[S1]\n\n"
        "## 分析与推演\n\n【推断】可推知[S1]。\n\n"
        "## 局限与未证实\n\n- 单一来源。\n"
    )

    fixed, fixes = reporting.ensure_tech_code_block(draft, evidence)

    assert "```python" in fixed
    assert "interrupt({})" in fixed
    assert "## 代码与配置" in fixed
    assert any(item["code"] == "inserted_code_block" for item in fixes)


def test_code_block_fallback_can_use_cited_fetched_page():
    evidence = [{"claim": "按文档配置。", "quote": "按文档配置。", "source_url": "https://example.org/doc"}]
    pages = [
        {
            "url": "https://example.org/doc",
            "content": "Intro\n```python\nfrom fastapi import FastAPI\napp = FastAPI()\n```\nMore",
        }
    ]
    draft = "## 摘要\n\n按文档配置[S1]。\n"

    fixed, fixes = reporting.ensure_tech_code_block(draft, evidence, pages=pages)

    assert "```python" in fixed
    assert "FastAPI()" in fixed
    assert any(item["code"] == "inserted_code_block" for item in fixes)


def test_code_block_fallback_does_nothing_without_fence():
    evidence = [{"claim": "只有文字。", "quote": "只有文字。", "source_url": "https://example.org/text"}]
    draft = "## 摘要\n\n文字[S1]。\n"

    fixed, fixes = reporting.ensure_tech_code_block(draft, evidence)

    assert fixed == draft
    assert fixes == []


def test_evidence_extraction_preserves_tech_fields():
    import llm_client

    quote = "LangGraph 0.3 uses interrupt to pause graph execution."
    sources = [{"url": "https://docs.langchain.com/x", "title": "Docs", "content": quote}]
    raw = [
        {
            "claim": "LangGraph 0.3 用 interrupt 暂停图执行。",
            "quote": quote,
            "source_url": "https://docs.langchain.com/x",
            "confidence": 0.9,
            "tech_kind": "api",
            "version": "0.3",
            "applies_to": "LangGraph 0.3+",
        }
    ]

    items, dropped = llm_client.filter_evidence(sources, raw)

    assert dropped == 0
    assert items[0]["tech_kind"] == "api"
    assert items[0]["version"] == "0.3"
    assert items[0]["applies_to"] == "LangGraph 0.3+"


def test_tech_plan_trims_sub_questions_to_profile_value(monkeypatch):
    tech = profiles.get("tech")

    class _PlannerLLM:
        mode = "offline"

        def plan_research(self, question, *, tools=None, context="", profile=None):
            return {
                "queries": [{"query": question, "max_results": 5}],
                "sub_questions": ["a", "b", "c", "d", "e"],
                "focus": question,
                "provider": "stub",
            }

    monkeypatch.setattr(graph, "get_llm", lambda: _PlannerLLM())
    state = new_state("LangGraph 如何实现人工中断？", profile=tech)
    updates = graph.plan_research(state)

    assert len(updates["plan"]["sub_questions"]) == 4


def test_fetch_attempt_cap_expands_after_failed_hosts(monkeypatch):
    import tools as tools_module

    tech = profiles.get("tech")
    urls = [f"https://host{i}.test/p" for i in range(9)]
    calls = []

    def fake_call(name, payload, human_approved=False):
        calls.append(payload["url"])
        index = urls.index(payload["url"])
        if index < 2:
            return tools_module.ToolResult(
                tool="fetch_page", ok=False, error="HTTP 521", attempts=1, latency_ms=1
            )
        return tools_module.ToolResult(
            tool="fetch_page",
            ok=True,
            data={
                "url": payload["url"],
                "title": "t",
                "content": f"第{index}页" + "正文" * 120,
                "chars": 240,
                "encoding": "utf-8",
                "dropped_blocks": 0,
            },
            attempts=1,
            latency_ms=1,
        )

    monkeypatch.setattr(tools_module, "call_tool", fake_call)
    monkeypatch.setenv("AGENT_FETCH_MAX_ATTEMPTS", "6")
    monkeypatch.setenv("AGENT_FETCH_ATTEMPTS_CAP", "10")
    monkeypatch.setenv("AGENT_FETCH_CONCURRENCY", "1")
    state = new_state("LangGraph 是什么？", profile=tech)
    state["search_results"] = [
        {"url": url, "title": "t", "snippet": "s", "score": 0.9} for url in urls
    ]
    result = graph.fetch_pages_node(state)

    # base 6：2 个失败域名 + 6 个成功页 = 8 次尝试；没有自适应上限会在 6 次时停
    assert len(result["fetched_pages"]) == 6
    assert len(calls) == 8


def test_cross_language_evidence_is_not_dropped():
    import quality

    evidence = [
        {
            "claim": "FastAPI 用 lifespan 管理启动和关闭事件。",
            "quote": "Use lifespan to handle startup and shutdown events in FastAPI.",
            "source_url": "https://fastapi.tiangolo.com/advanced/lifespan/",
        }
    ]

    kept, summary = quality.verify_evidence(evidence)

    assert len(kept) == 1
    assert summary["unsupported"] == 0


def test_api_profiles_endpoint_lists_profiles():
    from fastapi.testclient import TestClient

    import web

    client = TestClient(web.app)
    resp = client.get("/api/profiles")

    assert resp.status_code == 200
    data = resp.json()
    ids = {item["id"] for item in data["profiles"]}
    assert {"auto", "tech"} <= ids
    assert data["default_profile"] == "auto"


def test_web_resolve_profile_uses_auto_route(monkeypatch):
    monkeypatch.delenv("AGENT_PROFILE", raising=False)
    monkeypatch.setenv("AGENT_PROFILE_AUTO_ROUTE", "1")
    import web

    routed = web._resolve_profile("", "Chroma 和 Milvus 怎么选型？")
    plain = web._resolve_profile("", "2025 年 AI Agent 落地挑战是什么？")

    assert routed["id"] == "tech"
    assert plain["id"] == "auto"


def test_api_research_rejects_unknown_profile():
    from fastapi.testclient import TestClient

    import web

    client = TestClient(web.app)
    resp = client.post("/api/research", json={"question": "LangGraph 是什么？", "profile": "nope"})

    assert resp.status_code == 400
    assert "profile" in resp.json()["detail"].lower()

