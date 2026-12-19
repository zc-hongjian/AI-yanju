"""搜索相关性门、Bing 跳转解码、GitHub 官方源与 Reader 抓取降级的测试。"""

from __future__ import annotations

import pytest

import tools


# ---------------------------------------------------------------- 搜索相关性门
def test_docs_site_provider_matches_official_index(monkeypatch):
    monkeypatch.setattr(
        tools,
        "_docs_index",
        lambda host: [
            ("Interrupts", "https://docs.langchain.com/oss/python/langgraph/interrupts"),
            ("Overview", "https://docs.langchain.com/oss/python/langgraph/overview"),
            ("Streaming", "https://docs.langchain.com/oss/python/langgraph/streaming"),
        ],
    )

    hits = tools._search_docs_site("LangGraph interrupt", 5)

    assert hits[0]["url"] == "https://docs.langchain.com/oss/python/langgraph/interrupts"
    assert "官方文档索引命中" in hits[0]["snippet"]


def test_docs_provider_allows_multi_entity_partial_match():
    query = "如何把 Flask 项目迁移到 FastAPI？"
    hits = [
        {"title": "FastAPI lifespan", "snippet": "FastAPI events", "url": "https://fastapi.tiangolo.com/advanced/lifespan/"}
    ]

    # 文档索引只覆盖 FastAPI 站：不能因为没命中 Flask 就把 FastAPI 官方页丢掉
    assert tools._search_hits_relevant(query, hits, "docs") is True


def test_provider_order_prefers_docs_for_known_frameworks(monkeypatch):
    monkeypatch.setenv("AGENT_SEARCH_PROVIDERS", "bing,so360,duckduckgo,wikipedia")

    assert tools._provider_order("FastAPI lifespan 事件")[0].__name__ == "_search_docs_site"
    # 显式要 GitHub 的查询仍优先 GitHub
    assert tools._provider_order("pydantic GitHub release")[0].__name__ == "_search_github"


def test_llms_links_strip_markdown_suffix():
    links = tools._parse_llms_links(
        "- [useOptimistic](https://react.dev/reference/react/useOptimistic.md)",
        "react.dev",
    )

    assert links == [("useOptimistic", "https://react.dev/reference/react/useOptimistic")]


def test_relevance_gate_rejects_poisoned_bing_results():
    query = "Chroma 和 Milvus 怎么选型"
    poisoned = [
        {"title": "Google 翻译", "snippet": "在线翻译"},
        {"title": "致茂电子 Chroma ATE Inc.", "snippet": "电子测试设备"},
    ]

    assert tools._search_hits_relevant(query, poisoned, "bing") is False


def test_relevance_gate_accepts_topical_results():
    query = "Chroma 和 Milvus 怎么选型"
    topical = [
        {"title": "向量数据库选型：从 Chroma 到 Milvus 的落地对比", "snippet": "Chroma 与 Milvus 的差异"},
        {"title": "Chroma vs Milvus", "snippet": "向量检索选型"},
    ]

    assert tools._search_hits_relevant(query, topical, "so360") is True


def test_relevance_gate_is_lenient_for_github_repo_search():
    query = "Chroma Milvus 向量检索 选型 GitHub release changelog"
    repo = [{"title": "chroma-core/chroma — Search infrastructure", "snippet": "stars=29000"}]

    assert tools._search_hits_relevant(query, repo, "bing") is False
    assert tools._search_hits_relevant(query, repo, "github") is True


def test_chinese_question_uses_latin_entities_not_noise_bigrams():
    query = "Pydantic v1 到 v2 的主要不兼容变化概述"
    hits = [
        {"title": "Pydantic 版本兼容性陷阱：从 V1 到 V2 的迁移实战", "snippet": "升级 Pydantic 后报错"},
    ]

    entities, kind = tools._query_entities(query)
    assert kind == "latin"
    assert entities == ["pydantic"]
    assert tools._search_hits_relevant(query, hits, "so360") is True


def test_so360_falls_back_to_mobile_when_desktop_blocked(monkeypatch):
    monkeypatch.setattr(tools, "_SO360_DESKTOP_BLOCKED_UNTIL", 0.0)
    mobile_html = (
        '<html><body>'
        '<div class="g-card res-list" data-pcurl="https://react.dev/reference/react/useOptimistic">'
        '<h3 class="res-title">React useOptimistic – React</h3>'
        '<p class="g-main summary">useOptimistic 让你在异步操作完成前先更新界面。</p>'
        '</div>'
        '</body></html>'
    )

    class _Resp:
        status_code = 200
        headers = {"content-type": "text/html; charset=utf-8"}

        def __init__(self, text):
            self.content = text.encode("utf-8")

    def fake_get(url, **kwargs):
        ua = str((kwargs.get("headers") or {}).get("User-Agent") or "")
        if "iPhone" in ua:
            return _Resp(mobile_html)
        return _Resp("<html><head><title>访问异常页面</title></head><body></body></html>")

    monkeypatch.setattr(tools.requests, "get", fake_get)

    hits = tools._search_so360("React 19 useOptimistic 作用", 5)

    assert hits[0]["url"] == "https://react.dev/reference/react/useOptimistic"
    assert "useOptimistic" in hits[0]["title"]
    assert tools._SO360_DESKTOP_BLOCKED_UNTIL > 0


def test_search_web_skips_irrelevant_provider(monkeypatch):
    monkeypatch.setenv("AGENT_SEARCH_RELEVANCE_GATE", "1")

    def _search_poisoned(query, limit):
        return [{"title": "Google 翻译", "snippet": "在线翻译", "url": "https://translate.example/x"}]

    def _search_good(query, limit):
        return [{"title": "Chroma 与 Milvus 向量检索选型", "snippet": "Chroma 和 Milvus 的差异", "url": "https://good.example/a"}]

    monkeypatch.setattr(tools, "_provider_order", lambda query: [_search_poisoned, _search_good])

    hits = tools._search_web_impl("Chroma 和 Milvus 怎么选型", 3)

    assert [hit["url"] for hit in hits] == ["https://good.example/a"]
    assert hits[0]["provider"] == "good"


def test_search_gate_can_be_disabled(monkeypatch):
    monkeypatch.setenv("AGENT_SEARCH_RELEVANCE_GATE", "0")

    def _search_poisoned(query, limit):
        return [{"title": "Google 翻译", "snippet": "在线翻译", "url": "https://translate.example/x"}]

    monkeypatch.setattr(tools, "_provider_order", lambda query: [_search_poisoned])

    hits = tools._search_web_impl("Chroma 和 Milvus 怎么选型", 3)

    assert hits[0]["url"] == "https://translate.example/x"


# ---------------------------------------------------------------- Bing 跳转解码
def test_unwrap_bing_redirect_url():
    raw = (
        "https://www.bing.com/ck/a?!&&p=abc&u=a1aHR0cHM6Ly9kb2NzLmxhbmdjaGFpbi5jb20vb3NzL3B5dGhvbi9sYW5nZ3JhcGgv&ntb=1"
    )

    assert tools._unwrap_bing_url(raw) == "https://docs.langchain.com/oss/python/langgraph/"


def test_unwrap_non_bing_url_unchanged():
    url = "https://docs.langchain.com/oss/python/langgraph/overview"

    assert tools._unwrap_bing_url(url) == url


def test_bing_provider_uses_cn_endpoint_and_unwraps(monkeypatch):
    html = (
        "<html><body><ol>"
        '<li class="b_algo"><h2><a href="https://www.bing.com/ck/a?u=a1aHR0cHM6Ly9leGFtcGxlLm9yZy9kb2Nz">LangGraph docs</a></h2>'
        '<div class="b_caption"><p>LangGraph interrupt guide</p></div></li>'
        "</ol></body></html>"
    )

    class _Resp:
        status_code = 200
        headers = {"content-type": "text/html; charset=utf-8"}
        content = html.encode("utf-8")

    seen = {}

    def fake_get(url, **kwargs):
        seen["url"] = url
        seen["params"] = kwargs.get("params")
        return _Resp()

    monkeypatch.setattr(tools.requests, "get", fake_get)
    monkeypatch.delenv("AGENT_BING_URL", raising=False)

    hits = tools._search_bing("LangGraph interrupt docs", 3)

    assert seen["url"] == "https://cn.bing.com/search"
    assert hits[0]["url"] == "https://example.org/docs"


# ---------------------------------------------------------------- GitHub 官方源
def test_github_query_terms_strip_boilerplate():
    assert (
        tools._github_query_terms("Pydantic v1 to v2 不兼容变化 GitHub release changelog")
        == "pydantic"
    )
    assert (
        tools._github_query_terms("Chroma Milvus 向量检索 选型 GitHub release changelog")
        == "chroma milvus"
    )


def test_site_query_requires_site_keyword_in_results():
    query = "site:fastapi.tiangolo.com lifespan"
    poisoned = [{"title": "lifespan 词典释义", "snippet": "lifespan 是什么意思"}]
    good = [{"title": "生命周期事件 - FastAPI", "snippet": "lifespan 启动与关闭事件"}]

    assert tools._search_hits_relevant(query, poisoned, "bing") is False
    assert tools._search_hits_relevant(query, good, "so360") is True


def test_provider_order_prefers_github_for_github_queries(monkeypatch):
    monkeypatch.setenv("AGENT_SEARCH_PROVIDERS", "bing,so360,duckduckgo,wikipedia")

    ordered = tools._provider_order("LangGraph interrupt site:github.com")

    assert ordered[0].__name__ == "_search_github"


def test_search_github_parses_repo_items(monkeypatch):
    class _Resp:
        status_code = 200

        def json(self):
            return {
                "items": [
                    {
                        "full_name": "langchain-ai/langgraph",
                        "html_url": "https://github.com/langchain-ai/langgraph",
                        "description": "Build resilient language agents as graphs",
                        "stargazers_count": 9000,
                    }
                ]
            }

    monkeypatch.setattr(tools.requests, "get", lambda *args, **kwargs: _Resp())

    hits = tools._search_github("LangGraph interrupt GitHub release changelog", 3)

    assert hits[0]["url"] == "https://github.com/langchain-ai/langgraph"
    assert "langchain-ai/langgraph" in hits[0]["title"]
    assert "stars=9000" in hits[0]["snippet"]


def test_meta_refresh_target_is_resolved():
    html = (
        '<html><head><meta http-equiv="refresh" content="0; url=/zh/advanced/lifespan/">'
        "<title>Redirecting...</title></head><body>Redirecting...</body></html>"
    )

    assert (
        tools._meta_refresh_target(html, "https://fastapi.tiangolo.com/zh/advanced/events/")
        == "https://fastapi.tiangolo.com/zh/advanced/lifespan/"
    )
    assert tools._meta_refresh_target("<html><body>normal</body></html>", "https://example.org/") is None


# ---------------------------------------------------------------- Reader 抓取降级
def test_fetch_uses_reader_when_direct_fails(monkeypatch):
    monkeypatch.setenv("AGENT_READER_FALLBACK", "1")
    monkeypatch.setattr(tools, "_READER_COOLDOWN_UNTIL", 0.0)
    monkeypatch.setattr(tools, "_assert_safe_url", lambda url: None)

    def _direct(url):
        raise tools.NonRetryableToolError("正文提取失败（内容过短，可能是 JS 渲染页面）")

    calls = {}

    def _reader(url):
        calls["url"] = url
        return {
            "url": url,
            "title": "Reader 标题",
            "content": "正文" * 100,
            "chars": 200,
            "encoding": "utf-8",
            "dropped_blocks": 0,
            "via_reader": True,
        }

    monkeypatch.setattr(tools, "_fetch_direct_page", _direct)
    monkeypatch.setattr(tools, "_fetch_via_reader", _reader)

    payload = tools._fetch_page_impl("https://example.org/article")

    assert payload["via_reader"] is True
    assert calls["url"] == "https://example.org/article"


def test_fetch_skips_reader_when_disabled(monkeypatch):
    monkeypatch.setenv("AGENT_READER_FALLBACK", "0")
    monkeypatch.setattr(tools, "_assert_safe_url", lambda url: None)

    def _direct(url):
        raise tools.NonRetryableToolError("HTTP 521")

    monkeypatch.setattr(tools, "_fetch_direct_page", _direct)
    monkeypatch.setattr(tools, "_fetch_via_reader", lambda url: pytest.fail("不应调用 Reader"))

    with pytest.raises(tools.NonRetryableToolError):
        tools._fetch_page_impl("https://example.org/article")


def test_fetch_does_not_reader_fallback_on_404(monkeypatch):
    monkeypatch.setenv("AGENT_READER_FALLBACK", "1")
    monkeypatch.setattr(tools, "_assert_safe_url", lambda url: None)

    def _direct(url):
        raise tools.NonRetryableToolError("HTTP 404（页面不可用）")

    monkeypatch.setattr(tools, "_fetch_direct_page", _direct)
    monkeypatch.setattr(tools, "_fetch_via_reader", lambda url: pytest.fail("404 不应调用 Reader"))

    with pytest.raises(tools.NonRetryableToolError):
        tools._fetch_page_impl("https://example.org/missing")


def test_fetch_via_reader_parses_jina_format(monkeypatch):
    text = (
        "Title: Interrupts - Docs by LangChain\n"
        "URL Source: https://docs.langchain.com/oss/python/langgraph/interrupts\n"
        "Markdown Content:\n"
        "# Interrupts\n\n"
        "Use interrupt to pause a graph.\n" + ("LangGraph 文档正文。" * 40)
    )

    class _Resp:
        status_code = 200
        content = text.encode("utf-8")

        def close(self):
            pass

    seen_headers: dict[str, str] = {}

    def fake_get(*args, **kwargs):
        seen_headers.update(kwargs.get("headers") or {})
        return _Resp()

    monkeypatch.setattr(tools.requests, "get", fake_get)

    payload = tools._fetch_via_reader("https://docs.langchain.com/oss/python/langgraph/interrupts")

    # Jina 对完整 Chrome UA 会 403；必须用精简 UA + no-cache
    assert seen_headers.get("User-Agent") == "Mozilla/5.0"
    assert seen_headers.get("X-No-Cache") == "true"
    assert payload["title"] == "Interrupts - Docs by LangChain"
    assert "interrupt to pause" in payload["content"]
    assert payload["via_reader"] is True
    assert "URL Source" not in payload["content"]
