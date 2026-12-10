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

