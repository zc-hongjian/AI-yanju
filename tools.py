"""5 个 Function Calling 工具。

- search_web / fetch_page / summarize_sources 是读操作；
- send_email / save_to_notion 是写操作，必须 human_approved=True 才会执行。

每个工具都有：
1) JSON Schema 描述（TOOL_SCHEMAS，可直接喂给 OpenAI tools 参数）；
2) 参数校验（ToolValidationError）；
3) 超时（requests timeout / smtplib timeout）；
4) 指数退避重试（最多 3 次，可用 AGENT_TOOL_MAX_ATTEMPTS 覆盖）；
5) 失败后返回结构化 ToolResult，由节点记录日志并进入降级/人工处理，不静默失败。
"""

from __future__ import annotations

import base64
import ipaddress
import os
import re
import smtplib
import socket
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

import cache
from llm_client import LLMError, get_llm
from text_clean import clean_text, clean_text_blocks, decode_body, is_garbled, sanitize_invisible

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BASE_DELAY = 0.5
HTTP_TIMEOUT = float(os.getenv("AGENT_HTTP_TIMEOUT", "10"))
SEARCH_TIMEOUT = (4.0, 8.0)  # 搜索提供方：连接 4s / 读取 8s，避免一个站点拖住整条链路
MAX_BYTES = 2_000_000
MAX_PAGE_CHARS = int(os.getenv("AGENT_MAX_PAGE_CHARS", "12000"))
USER_AGENT = "ResearchAssistantMVP/1.0 (educational demo; +https://example.invalid)"
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
# 360 对桌面 UA 的异常访问会返回“访问异常页面”；移动 UA 仍能拿到结果（结构不同，见 _search_so360）
BROWSER_USER_AGENT_MOBILE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1"
)
WRITE_TOOLS = {"send_email", "save_to_notion"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DEFAULT_PROVIDER_FAILURE_LIMIT = 2
# 广告/弹窗/订阅等噪声容器：按 class/id/role 等属性识别后整块删除
_AD_ATTR_RE = re.compile(
    r"(?:^|[\s_\-])(?:ad|ads|advert|advertisement|banner|promo|sponsor|cookie|popup|"
    r"modal|subscribe|newsletter|share|social|comment|广告|推广)(?:$|[\s_\-])",
    re.IGNORECASE,
)


def _is_ad_node(tag: Any) -> bool:
    attrs = " ".join(
        str(tag.get(attr) or "") for attr in ("class", "id", "role", "data-testid", "aria-label")
    )
    return bool(_AD_ATTR_RE.search(attrs))


# --------------------------------------------------------------------------- 异常
class ToolError(RuntimeError):
    """工具层的所有错误基类。"""


class ToolValidationError(ToolError):
    """参数不合法，重试没有意义。"""


class NonRetryableToolError(ToolError):
    """确定性失败（404、证书错误、JS 空页面等），重试没有意义，直接降级。"""


class WriteActionNotApproved(ToolError):
    """写操作未经人工确认。"""

    def __init__(self, tool: str) -> None:
        super().__init__(f"{tool} 是写操作，必须先获得人工确认（human_approved=True）")
        self.tool = tool


class ToolExecutionError(ToolError):
    """重试耗尽后的执行失败。"""

    def __init__(self, message: str, *, attempts: int = 0, last_error: str = "") -> None:
        super().__init__(message)
        self.attempts = attempts
        self.last_error = last_error


@dataclass
class ToolResult:
    tool: str
    ok: bool
    data: Any = None
    error: str | None = None
    attempts: int = 0
    latency_ms: int = 0
    rejected: bool = False
    retry_events: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def summary(self) -> str:
        if self.ok:
            return f"成功（attempts={self.attempts}, {self.latency_ms}ms）"
        if self.rejected:
            return "已拒绝：需要人工确认"
        return f"失败（attempts={self.attempts}）：{self.error}"


# --------------------------------------------------------------------------- 重试
def _max_attempts() -> int:
    try:
        return max(1, int(os.getenv("AGENT_TOOL_MAX_ATTEMPTS", str(DEFAULT_MAX_ATTEMPTS))))
    except ValueError:
        return DEFAULT_MAX_ATTEMPTS


def _base_delay() -> float:
    try:
        return max(0.0, float(os.getenv("AGENT_RETRY_BASE_DELAY", str(DEFAULT_BASE_DELAY))))
    except ValueError:
        return DEFAULT_BASE_DELAY


def _tool_timeout(name: str) -> float | None:
    """单次工具调用的总时间预算（秒）。可用环境变量覆盖。"""
    raw = {
        "search_web": os.getenv("AGENT_SEARCH_TIMEOUT", "20"),
        "fetch_page": os.getenv("AGENT_FETCH_TIMEOUT", "15"),
        # 证据提取是一次长输出 LLM 调用（实测 glm-4-flash ~750 token 需 27~33s），
        # 预算给 25s 只会必然超时；这里与 llm_client 的 summarize 超时共用同一个变量。
        "summarize_sources": os.getenv("AGENT_SUMMARIZE_TIMEOUT", "75"),
    }.get(name)
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def retry_call(
    fn: Callable[[], Any],
    *,
    attempts: int | None = None,
    base_delay: float | None = None,
    sleep: Callable[[float], None] | None = None,
    on_retry: Callable[[int, float, Exception], None] | None = None,
    label: str | None = None,
    deadline: float | None = None,
) -> tuple[Any, int]:
    """执行 fn，异常时按指数退避重试。返回 (结果, 实际尝试次数)。

    参数错误、写操作拒绝、确定性失败不重试。退避时间：base, base*2, base*4 ...
    deadline 是 time.monotonic() 时间戳；超过预算就停止重试并抛 ToolExecutionError。
    """
    max_attempts = attempts or _max_attempts()
    delay_base = _base_delay() if base_delay is None else base_delay
    sleeper = sleep or time.sleep
    last_error: Exception | None = None
    deadline_hit = False
    attempt = 0
    for attempt in range(1, max_attempts + 1):
        try:
            return fn(), attempt
        except (ToolValidationError, WriteActionNotApproved, NonRetryableToolError):
            raise
        except Exception as exc:  # noqa: BLE001 - 工具层统一兜底后重试
            last_error = exc
            if attempt >= max_attempts:
                break
            if deadline is not None and time.monotonic() >= deadline:
                deadline_hit = True
                break
            delay = delay_base * (2 ** (attempt - 1))
            if on_retry is not None:
                on_retry(attempt, delay, exc)
            sleeper(delay)
    name = label or getattr(fn, "__name__", "tool")
    if deadline_hit:
        raise ToolExecutionError(
            f"{name} 超过时间预算，已停止重试：{last_error}",
            attempts=attempt,
            last_error=str(last_error),
        ) from last_error
    raise ToolExecutionError(
        f"{name} 重试 {max_attempts} 次后仍失败：{last_error}",
        attempts=max_attempts,
        last_error=str(last_error),
    ) from last_error


# --------------------------------------------------------------------------- 校验
def _require_text(value: Any, field_name: str, *, max_len: int = 10_000, min_len: int = 1) -> str:
    if not isinstance(value, str):
        raise ToolValidationError(f"{field_name} 必须是字符串")
    text = value.strip()
    if len(text) < min_len:
        raise ToolValidationError(f"{field_name} 不能为空")
    if len(text) > max_len:
        text = text[:max_len]
    return text


def _coerce_int(value: Any, field_name: str, *, default: int, lo: int, hi: int) -> int:
    if value is None:
        return default
    try:
        num = int(value)
    except (TypeError, ValueError) as exc:
        raise ToolValidationError(f"{field_name} 必须是整数") from exc
    return max(lo, min(hi, num))


def _assert_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    ):
        raise ToolValidationError(f"拒绝访问内网/保留地址：{ip}")


def _resolve_ips(host: str) -> set[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ToolError(f"域名解析失败：{host}") from exc
    ips: set[ipaddress.IPv4Address | ipaddress.IPv6Address] = set()
    for info in infos:
        try:
            ips.add(ipaddress.ip_address(str(info[4][0])))
        except ValueError:
            continue
    return ips


def _assert_safe_url(url: str) -> None:
    """阻止抓取内网/保留地址（字面 IP + DNS 解析结果 + 重定向目标都检查）。"""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ToolValidationError("url 只支持 http/https")
    host = (parsed.hostname or "").lower()
    if not host:
        raise ToolValidationError("url 缺少主机名")
    if host == "localhost" or host.endswith(".local") or host.endswith(".internal"):
        raise ToolValidationError("拒绝访问内网主机")
    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        resolved = _resolve_ips(host)
        if not resolved:
            raise ToolValidationError(f"无法解析主机：{host}") from None
        for ip in resolved:
            _assert_public_ip(ip)
        return
    _assert_public_ip(literal_ip)


def _elapsed_ms(start: float) -> int:
    return int(round((time.perf_counter() - start) * 1000))


# ============================================================================ 读取类工具
_PROVIDER_FAILURES: dict[str, int] = {}
_PROVIDER_LOCK = threading.Lock()


def _provider_failure_limit() -> int:
    try:
        return max(1, int(os.getenv("AGENT_PROVIDER_FAILURE_LIMIT", str(DEFAULT_PROVIDER_FAILURE_LIMIT))))
    except ValueError:
        return DEFAULT_PROVIDER_FAILURE_LIMIT


def _provider_tripped(name: str) -> bool:
    with _PROVIDER_LOCK:
        return _PROVIDER_FAILURES.get(name, 0) >= _provider_failure_limit()


def _mark_provider_failure(name: str) -> None:
    with _PROVIDER_LOCK:
        _PROVIDER_FAILURES[name] = _PROVIDER_FAILURES.get(name, 0) + 1


def _reset_provider_failure(name: str) -> None:
    with _PROVIDER_LOCK:
        _PROVIDER_FAILURES.pop(name, None)


def reset_provider_breakers() -> None:
    """清空搜索提供方熔断状态（批量评测时每个任务重新开始，避免前一个任务的失败拖累后续）。"""
    with _PROVIDER_LOCK:
        _PROVIDER_FAILURES.clear()


_SEARCH_THROTTLE_LOCK = threading.Lock()
_LAST_SEARCH_AT = 0.0


def _throttle_search() -> None:
    """可选搜索节流：AGENT_SEARCH_MIN_INTERVAL>0 时，两次提供方请求至少间隔 N 秒。

    正常单次研究（几秒钟 5-7 条查询）不需要；批量评测时用来避免触发 360/Bing 的频率限制。
    """
    global _LAST_SEARCH_AT
    try:
        interval = float(os.getenv("AGENT_SEARCH_MIN_INTERVAL", "0") or 0)
    except ValueError:
        interval = 0.0
    if interval <= 0:
        return
    with _SEARCH_THROTTLE_LOCK:
        wait = _LAST_SEARCH_AT + interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _LAST_SEARCH_AT = time.monotonic()


def _search_web_impl(query: Any, max_results: Any = 5) -> list[dict[str, Any]]:
    query = _require_text(query, "query", max_len=300)
    limit = _coerce_int(max_results, "max_results", default=5, lo=1, hi=10)
    cache_key = f"v2|{limit}|{' '.join(query.split())}"
    cached = cache.get_value("search", cache_key)
    if isinstance(cached, list) and cached:
        return cached
    budget = float(os.getenv("AGENT_SEARCH_TIMEOUT", "20"))
    deadline = time.monotonic() + budget
    failures: list[str] = []
    relevance_gate = os.getenv("AGENT_SEARCH_RELEVANCE_GATE", "1").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }
    for provider in _provider_order(query):
        name = provider.__name__
        short_name = name.removeprefix("_search_")
        if _provider_tripped(name):
            failures.append(f"{name}: 连续失败，已跳过")
            continue
        if time.monotonic() >= deadline:
            failures.append(f"搜索时间预算 {budget}s 已用完")
            break
        try:
            _throttle_search()
            hits = provider(query, limit)
        except Exception as exc:  # noqa: BLE001 - 换下一个提供方
            _mark_provider_failure(name)
            failures.append(f"{name}: {exc}")
            continue
        if hits:
            if relevance_gate and not _search_hits_relevant(query, hits, short_name):
                failures.append(f"{name}: 结果与查询不相关，已跳过")
                continue
            _reset_provider_failure(name)
            for idx, hit in enumerate(hits):
                hit.setdefault("score", round(max(0.5, 0.95 - idx * 0.05), 2))
                hit.setdefault("provider", short_name)
            results = hits[:limit]
            cache.put_value("search", cache_key, results)
            return results
        failures.append(f"{name}: 无结果")
    raise ToolExecutionError("所有搜索提供方均失败：" + "；".join(failures))


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_SPECIFIC_TECH_RE = re.compile(
    r"langgraph|langchain|llamaindex|llama_index|crewai|autogen|dify|fastapi|django|react|vue|"
    r"bm25|milvus|chroma|qdrant|weaviate|pgvector|pinecone|pydantic|openai|anthropic|claude|"
    r"llama|qwen|deepseek|ollama|langsmith|nodejs|node\.js|vite|next\.js|typescript|"
    r"interrupt|checkpointer|mcp|gpt",
    re.IGNORECASE,
)


def _provider_order(query: str = "") -> list[Callable[[str, int], list[dict[str, Any]]]]:
    """搜索提供方顺序，可用 AGENT_SEARCH_PROVIDERS 覆盖。

    中文宽泛问题（如「2025 年 AI Agent 企业落地挑战」）Bing 常返回不相关结果，优先 360；
    命中具体框架/技术词的查询仍优先 Bing（官方文档、GitHub 更全）。
    """
    raw = os.getenv("AGENT_SEARCH_PROVIDERS", "bing,so360,duckduckgo,wikipedia")
    names = [part.strip().lower() for part in raw.split(",") if part.strip()]
    if _docs_hosts(query):
        # 命中已知技术框架时先查官方文档索引（llms.txt / sitemap），不依赖第三方搜索
        names = [name for name in names if name != "docs"]
        names.insert(0, "docs")
    if (query or "").lower().find("github") >= 0:
        # GitHub 站内搜索是计划器为技术题生成的官方源查询；通用搜索引擎要么忽略 site:，
        # 要么返回无关页，这里交给 GitHub API 直接找仓库。
        names = [name for name in names if name != "github"]
        names.insert(0, "github")
    if (
        _CJK_RE.search(query or "")
        and not _SPECIFIC_TECH_RE.search(query or "")
        and "so360" in names
    ):
        names.remove("so360")
        names.insert(0, "so360")
    ordered: list[Callable[[str, int], list[dict[str, Any]]]] = []
    for name in names:
        provider = SEARCH_PROVIDERS.get(name)
        if provider is not None and provider not in ordered:
            ordered.append(provider)
    return ordered or list(SEARCH_PROVIDERS.values())


SEARCH_PROVIDERS: dict[str, Callable[[str, int], list[dict[str, Any]]]] = {}


def _response_html(resp: requests.Response) -> str:
    """搜索页也用原始字节 + 探测编码解析，避免 resp.text 依赖服务器错误声明。"""
    text, _ = decode_body(resp.content, resp.headers.get("content-type", ""))
    return text


def _clean_hit_text(text: str) -> str:
    """标题/摘要先去掉不可见字符；乱码摘要直接置空，乱码标题由调用方丢弃整条结果。"""
    text = sanitize_invisible(text or "").strip()
    return "" if is_garbled(text) else text


# 搜索相关性门：Bing 在部分网络环境下会返回与查询毫不相干的页面（翻译/酒店/羽绒被），
# 只按“非空结果”判定会把垃圾结果当成命中，导致后续抓取全是无效 URL。
_QUERY_STOPWORDS = {
    "the", "and", "for", "with", "from", "how", "what", "why", "which", "when", "where",
    "to", "of", "in", "on", "at", "by", "is", "are", "or", "an", "as", "it", "be",
    "docs", "doc", "documentation", "official", "guide", "tutorial", "example", "examples",
    "code", "release", "releases", "notes", "github", "benchmark", "comparison", "compare",
    "versus", "vs", "site", "http", "https", "www", "com", "api", "using", "use",
}
# GitHub 仓库搜索只看项目名：把“迁移/中断/配置/版本号”等特征词也去掉，只留项目名
_GITHUB_STOPWORDS = _QUERY_STOPWORDS | {
    "agent", "agents", "migration", "migrate", "upgrade", "setup", "install",
    "configuration", "config", "interrupt", "interrupts",
}
_QUERY_STOP_BIGRAMS = {
    "如何", "怎么", "什么", "哪些", "主要", "原因", "实现", "使用", "方案", "问题", "方法", "步骤",
    "最新", "版本", "官方", "文档", "教程", "示例", "代码", "介绍", "分析", "是什", "有哪", "可以",
    "是否", "以及", "我们", "一个", "这个", "那个", "进行", "通过", "需要", "应该", "为什",
}


def _query_relevance_tokens(query: str) -> list[str]:
    """从查询里抽“可验证的主题词”：英文词 + 中文 bigram（去掉问句/文档类泛词）。"""
    text = re.sub(r"(?i)site:\S+", " ", str(query or ""))
    tokens: list[str] = []
    for word in re.findall(r"[a-zA-Z][a-zA-Z0-9_+#.-]{2,}", text.lower()):
        word = word.strip(".-")
        if len(word) >= 2 and word not in _QUERY_STOPWORDS:
            tokens.append(word)
    for chunk in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        for index in range(len(chunk) - 1):
            bigram = chunk[index : index + 2]
            if bigram not in _QUERY_STOP_BIGRAMS:
                tokens.append(bigram)
    return list(dict.fromkeys(tokens))[:12]


def _site_tokens(query: str) -> list[str]:
    """site: 查询的域名关键词（如 site:fastapi.tiangolo.com → fastapi/tiangolo）。"""
    match = re.search(r"(?i)site:([^\s]+)", str(query or ""))
    if not match:
        return []
    host = match.group(1).lower().strip("/")
    generic = {"www", "com", "org", "net", "cn", "io", "dev", "ai", "co", "docs", "doc"}
    return [part for part in host.split(".") if part and part not in generic]


def _query_entities(query: str) -> tuple[list[str], str]:
    """相关性判定用的“主体词”：

    - 查询里有英文/技术名（LangGraph、Pydantic、Chroma…）时，只用这些词，避免中文问句
      产生的“的主/要不/化概”这类噪声 bigram 把正确结果误杀；
    - 纯中文查询才退回中文 bigram；版本号（v1/v2/2.0）不作为主体词。
    """
    text = re.sub(r"(?i)site:\S+", " ", str(query or ""))
    latin: list[str] = []
    for word in re.findall(r"[a-zA-Z][a-zA-Z0-9_+#.-]{1,}", text.lower()):
        word = word.strip(".-")
        if (
            len(word) >= 2
            and word not in _QUERY_STOPWORDS
            and not re.fullmatch(r"v?\d+(?:\.\d+)*", word)
        ):
            latin.append(word)
    latin = list(dict.fromkeys(latin))[:6]
    if latin:
        return latin, "latin"
    return _query_relevance_tokens(text)[:8], "cjk"


def _search_hits_relevant(query: str, hits: list[dict[str, Any]], provider_name: str = "") -> bool:
    """结果是否与查询相关：主体词命中足够多，且 site: 域名词必须出现。

    - 英文技术名主体词：1 个要求命中 1 个；2 个要求都命中（避免 Chroma 结果冒充 Chroma vs Milvus）；
      3 个及以上要求至少命中 2 个且 ≥50%；
    - 纯中文查询（bigram 噪声大）：≥2 个且覆盖率 ≥35%；
    - GitHub 仓库搜索只看项目名/描述，放宽为“至少命中 1 个主体词”。
    """
    entities, kind = _query_entities(query)
    corpus = " ".join(
        f"{hit.get('title', '')} {hit.get('snippet', '')}" for hit in hits
    ).lower()
    site_tokens = _site_tokens(query)
    if site_tokens and not any(token in corpus for token in site_tokens):
        return False
    if not entities:
        return True
    matched = [entity for entity in entities if entity in corpus]
    if provider_name in {"github", "docs"}:
        # GitHub 仓库搜索只看项目名/描述；官方文档索引按页面打分，
        # 多实体查询（如 Flask→FastAPI）往往只命中其中一个站，不能因此整批丢弃。
        return bool(matched)
    relevant_hits = sum(
        1
        for hit in hits
        if any(entity in f"{hit.get('title', '')} {hit.get('snippet', '')}".lower() for entity in entities)
    )
    if relevant_hits < 1:
        return False
    if kind == "cjk":
        return len(matched) >= 2 and len(matched) / len(entities) >= 0.35
    if len(entities) == 1:
        return len(matched) >= 1
    if len(entities) == 2:
        return len(matched) >= 2
    return len(matched) >= max(2, (len(entities) + 1) // 2)


def _unwrap_bing_url(url: str) -> str:
    """Bing 有时把结果包成 bing.com/ck/a?...&u=a1<base64>，解出真实 URL 再抓取。"""
    raw = str(url or "").strip()
    if "bing.com/ck/a" not in raw.lower():
        return raw
    try:
        params = parse_qs(urlparse(raw).query)
        value = (params.get("u") or [""])[0]
        if value.startswith("a1"):
            value = value[2:]
        value += "=" * (-len(value) % 4)
        decoded = base64.urlsafe_b64decode(value.encode("ascii")).decode("utf-8", "ignore")
        if decoded.startswith(("http://", "https://")):
            return decoded
    except Exception:  # noqa: BLE001 - 解不出来就保留原链接
        pass
    return raw


def _search_bing(query: str, limit: int) -> list[dict[str, Any]]:
    """Bing 网页搜索（HTML 解析）。

    默认用 cn.bing.com：实测 www.bing.com 在当前网络会返回与查询无关的页面；
    结果链接若是 bing.com/ck/a 跳转，先解码成真实 URL，避免后续抓取整批失败。
    """
    endpoint = (os.getenv("AGENT_BING_URL") or "https://cn.bing.com/search").strip()
    resp = requests.get(
        endpoint,
        params={"q": query, "setlang": "zh-CN"},
        headers={
            "User-Agent": BROWSER_USER_AGENT,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
        timeout=SEARCH_TIMEOUT,
    )
    if resp.status_code >= 400:
        raise ToolError(f"Bing HTTP {resp.status_code}")
    soup = BeautifulSoup(_response_html(resp), "html.parser")
    hits: list[dict[str, Any]] = []
    for block in soup.select("li.b_algo"):
        link = block.select_one("h2 a")
        if link is None:
            continue
        url = _unwrap_bing_url(str(link.get("href") or "").strip())
        if not url.startswith("http"):
            continue
        title = _clean_hit_text(link.get_text(" ", strip=True))
        if not title:
            continue
        snippet_el = block.select_one(".b_caption p") or block.select_one("p")
        snippet = _clean_hit_text(snippet_el.get_text(" ", strip=True)) if snippet_el else ""
        hits.append(
            {
                "title": title,
                "url": url,
                "snippet": snippet,
                "query": query,
            }
        )
        if len(hits) >= limit:
            break
    return hits


_SO360_DESKTOP_BLOCKED_UNTIL = 0.0


def _parse_so360_mobile(html: str, query: str, limit: int) -> list[dict[str, Any]]:
    """移动版 360 结果：div.res-list，真实 URL 在 data-pcurl / m.so.com/jump?u=。"""
    soup = BeautifulSoup(html, "html.parser")
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for block in soup.select("div.res-list"):
        title_el = block.select_one("h3.res-title") or block.select_one("h3")
        if title_el is None:
            continue
        url = str(block.get("data-pcurl") or "").strip()
        if not url.startswith("http"):
            link = block.select_one("a.alink") or title_el.find("a")
            href = str(link.get("href") if link else "")
            if "m.so.com/jump" in href:
                url = (parse_qs(urlparse(href).query).get("u") or [""])[0]
        if not url.startswith("http") or "so.com/jump" in url:
            continue
        if url in seen:
            continue
        title = _clean_hit_text(title_el.get_text(" ", strip=True))
        if not title:
            continue
        snippet_el = block.select_one(".summary") or block.select_one("p")
        snippet = _clean_hit_text(snippet_el.get_text(" ", strip=True)) if snippet_el else ""
        if not snippet:
            snippet = _clean_hit_text(block.get_text(" ", strip=True))[:180]
        seen.add(url)
        hits.append({"title": title, "url": url, "snippet": snippet, "query": query})
        if len(hits) >= limit:
            break
    return hits


def _search_so360_mobile(query: str, limit: int) -> list[dict[str, Any]]:
    resp = requests.get(
        "https://www.so.com/s",
        params={"q": query},
        headers={
            "User-Agent": BROWSER_USER_AGENT_MOBILE,
            "Accept-Language": "zh-CN,zh;q=0.9",
        },
        timeout=SEARCH_TIMEOUT,
    )
    if resp.status_code >= 400:
        raise ToolError(f"360 HTTP {resp.status_code}")
    html = _response_html(resp)
    if "访问异常" in html:
        # 移动入口也被限流：抛错让上层计入提供方失败并在本进程内跳过，而不是当成“无结果”
        raise ToolError("360 访问异常（限流）")
    return _parse_so360_mobile(html, query, limit)


_DOCS_HOSTS: dict[str, str] = {
    "langgraph": "docs.langchain.com",
    "langchain": "docs.langchain.com",
    "langsmith": "docs.langchain.com",
    "fastapi": "fastapi.tiangolo.com",
    "flask": "flask.palletsprojects.com",
    "pydantic": "docs.pydantic.dev",
    "react": "react.dev",
    "chroma": "docs.trychroma.com",
    "milvus": "milvus.io",
    "qdrant": "qdrant.tech",
    "weaviate": "weaviate.io",
    "llamaindex": "docs.llamaindex.ai",
    "llama_index": "docs.llamaindex.ai",
    "crewai": "docs.crewai.com",
    "vue": "vuejs.org",
    "nodejs": "nodejs.org",
    "node.js": "nodejs.org",
    "django": "docs.djangoproject.com",
    "pinecone": "docs.pinecone.io",
    "openai": "platform.openai.com",
}
_DOC_SYNONYMS: dict[str, str] = {
    "不兼容": "migration breaking",
    "迁移": "migration",
    "升级": "upgrade",
    "版本": "version",
    "对比": "comparison",
    "区别": "comparison",
    "差异": "comparison",
    "选型": "comparison",
    "安装": "install",
    "配置": "config",
    "中断": "interrupt",
    "流式": "streaming",
    "性能": "performance",
    "事件": "events",
    "启动": "startup",
    "关闭": "shutdown",
    "基准": "benchmark",
}
_DOCS_INDEX_CACHE: dict[str, tuple[float, list[tuple[str, str]]]] = {}


def _docs_hosts(query: str) -> list[str]:
    text = str(query or "").lower()
    hosts: list[str] = []
    for key in sorted(_DOCS_HOSTS, key=len, reverse=True):
        if key in text:
            host = _DOCS_HOSTS[key]
            if host not in hosts:
                hosts.append(host)
    return hosts


def _parse_llms_links(text: str, host: str) -> list[tuple[str, str]]:
    links: list[tuple[str, str]] = []
    for title, url in re.findall(r"\[([^\]]+)\]\(([^)\s]+)\)", str(text or "")):
        url = url.strip()
        if url.startswith("/"):
            url = f"https://{host}{url}"
        if not url.startswith("http"):
            continue
        if url.endswith(".md"):
            url = url[:-3]
        links.append((title.strip(), url))
    return links


def _docs_index(host: str) -> list[tuple[str, str]]:
    """官方文档索引：优先 llms.txt，链接太少再回退 sitemap.xml；进程内缓存 1 小时。"""
    now = time.monotonic()
    cached = _DOCS_INDEX_CACHE.get(host)
    if cached and cached[0] > now:
        return cached[1]
    links: list[tuple[str, str]] = []
    try:
        resp = requests.get(
            f"https://{host}/llms.txt",
            headers={"User-Agent": BROWSER_USER_AGENT},
            timeout=SEARCH_TIMEOUT,
        )
        ctype = str(resp.headers.get("content-type") or "").lower()
        if resp.status_code == 200 and "html" not in ctype:
            links = _parse_llms_links(_response_html(resp), host)
    except Exception:  # noqa: BLE001 - 没有 llms.txt 就走 sitemap
        links = []
    if len(links) < 200:
        # llms.txt 只有少数“分区索引”链接（如 docs.langchain.com 的 21 条）时，再拿 sitemap 补全页面列表
        try:
            resp = requests.get(
                f"https://{host}/sitemap.xml",
                headers={"User-Agent": BROWSER_USER_AGENT},
                timeout=SEARCH_TIMEOUT,
            )
            if resp.status_code == 200:
                for loc in re.findall(r"<loc>(.*?)</loc>", _response_html(resp)):
                    loc = loc.strip()
                    path = urlparse(loc).path or "/"
                    if path in ("", "/"):
                        continue
                    title = unquote(path.rstrip("/").split("/")[-1]).replace("-", " ").replace("_", " ")
                    links.append((title[:100], loc))
        except Exception:  # noqa: BLE001
            pass
    unique: list[tuple[str, str]] = []
    seen: set[str] = set()
    for title, url in links:
        if url in seen:
            continue
        seen.add(url)
        unique.append((title, url))
    _DOCS_INDEX_CACHE[host] = (now + 3600, unique)
    return unique


def _search_docs_site(query: str, limit: int) -> list[dict[str, Any]]:
    """官方文档站内检索：llms.txt / sitemap.xml 索引 + 关键词打分（不依赖第三方搜索）。"""
    hosts = _docs_hosts(query)
    if not hosts:
        return []
    tokens = _query_relevance_tokens(query)
    lowered = str(query or "")
    for zh, en in _DOC_SYNONYMS.items():
        if zh in lowered:
            tokens.extend(en.split())
    tokens = list(dict.fromkeys(tokens))
    if not tokens:
        return []
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    per_host = max(1, limit // max(1, min(len(hosts), 3)))
    for host in hosts[:3]:
        scored: list[tuple[int, str, str]] = []
        for title, url in _docs_index(host):
            haystack = f"{title} {url}".lower()
            score = sum(1 for token in tokens if token in haystack)
            if score:
                scored.append((score, title, url))
        scored.sort(key=lambda item: -item[0])
        for score, title, url in scored[:per_host]:
            if url in seen:
                continue
            seen.add(url)
            hits.append(
                {
                    "title": title or url,
                    "url": url,
                    "snippet": f"官方文档索引命中（{host}，匹配 {score} 个关键词）",
                    "query": query,
                }
            )
    return hits[:limit]


def _search_so360(query: str, limit: int) -> list[dict[str, Any]]:
    """360 搜索（so.com）。中文宽泛问题的结果通常比 Bing 更贴近主题。

    结果链接是 360 的跳转地址，但 <a data-mdurl="..."> 里保存了真实 URL，直接取用，
    避免每个结果都再发一次跳转请求。桌面 UA 被限流（“访问异常页面”）时自动切移动版，
    并在本进程内冷却 10 分钟，避免每个查询都重复撞桌面入口。
    """
    global _SO360_DESKTOP_BLOCKED_UNTIL
    if time.monotonic() < _SO360_DESKTOP_BLOCKED_UNTIL:
        return _search_so360_mobile(query, limit)
    resp = requests.get(
        "https://www.so.com/s",
        params={"q": query},
        headers={
            "User-Agent": BROWSER_USER_AGENT,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
        timeout=SEARCH_TIMEOUT,
    )
    if resp.status_code >= 400:
        raise ToolError(f"360 HTTP {resp.status_code}")
    html = _response_html(resp)
    if "访问异常页面" in html:
        _SO360_DESKTOP_BLOCKED_UNTIL = time.monotonic() + 600
        return _search_so360_mobile(query, limit)
    soup = BeautifulSoup(html, "html.parser")
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for block in soup.select("li.res-list"):
        link = block.select_one("h3 a")
        if link is None:
            continue
        url = str(link.get("data-mdurl") or "").strip()
        if not url.startswith("http"):
            url = str(link.get("href") or "").strip()
            if not url.startswith("http") or "so.com/link" in url:
                continue
        if url in seen:
            continue
        title = _clean_hit_text(link.get_text(" ", strip=True))
        if not title:
            continue
        snippet_el = block.select_one(".res-desc") or block.select_one(".res-list-summary") or block.select_one("p")
        snippet = _clean_hit_text(snippet_el.get_text(" ", strip=True)) if snippet_el else ""
        if not snippet:
            snippet = _clean_hit_text(block.get_text(" ", strip=True))[:180]
        seen.add(url)
        hits.append(
            {
                "title": title,
                "url": url,
                "snippet": snippet,
                "query": query,
            }
        )
        if len(hits) >= limit:
            break
    if hits:
        return hits
    return _search_so360_mobile(query, limit)


def _search_duckduckgo(query: str, limit: int) -> list[dict[str, Any]]:
    resp = requests.post(
        "https://html.duckduckgo.com/html/",
        data={"q": query},
        headers={"User-Agent": USER_AGENT},
        timeout=SEARCH_TIMEOUT,
    )
    if resp.status_code >= 400:
        raise ToolError(f"DuckDuckGo HTTP {resp.status_code}")
    soup = BeautifulSoup(_response_html(resp), "html.parser")
    hits: list[dict[str, Any]] = []
    for block in soup.select("div.result"):
        link = block.select_one("a.result__a")
        if link is None:
            continue
        url = _unwrap_ddg_url(link.get("href", ""))
        if not url:
            continue
        title = _clean_hit_text(link.get_text(" ", strip=True))
        if not title:
            continue
        snippet_el = block.select_one(".result__snippet")
        snippet = _clean_hit_text(snippet_el.get_text(" ", strip=True)) if snippet_el else ""
        hits.append(
            {
                "title": title,
                "url": url,
                "snippet": snippet,
                "query": query,
            }
        )
        if len(hits) >= limit:
            break
    return hits


def _unwrap_ddg_url(href: str) -> str:
    href = (href or "").strip()
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        target = parse_qs(parsed.query).get("uddg", [""])[0]
        return unquote(target) if target.startswith("http") else ""
    return href if href.startswith("http") else ""


def _search_wikipedia(query: str, limit: int) -> list[dict[str, Any]]:
    """备用搜索源：Wikipedia API，不需要 Key，结果 URL 真实可抓取。"""
    lang = "zh" if re.search(r"[\u4e00-\u9fff]", query) else "en"
    resp = requests.get(
        f"https://{lang}.wikipedia.org/w/api.php",
        params={
            "action": "query",
            "list": "search",
            "srsearch": query,
            "format": "json",
            "srlimit": limit,
        },
        headers={"User-Agent": USER_AGENT},
        timeout=SEARCH_TIMEOUT,
    )
    if resp.status_code >= 400:
        raise ToolError(f"Wikipedia HTTP {resp.status_code}")
    payload = resp.json()
    hits: list[dict[str, Any]] = []
    for item in payload.get("query", {}).get("search", []):
        title = str(item.get("title") or "")
        if not title:
            continue
        snippet = BeautifulSoup(str(item.get("snippet") or ""), "html.parser").get_text(" ", strip=True)
        hits.append(
            {
                "title": title,
                "url": f"https://{lang}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}",
                "snippet": snippet,
                "query": query,
            }
        )
    return hits


def _github_query_terms(query: str) -> str:
    """把“项目 release changelog site:github.com”之类的查询压成仓库搜索词。"""
    cleaned = re.sub(r"(?i)site:\S+", " ", str(query or ""))
    cleaned = re.sub(
        r"(?i)\b(github|release|releases|changelog|change\s*log|repo|repository)\b", " ", cleaned
    )
    cleaned = cleaned.replace("官方文档", " ").replace("release notes", " ")
    latin = [
        word.lower()
        for word in re.findall(r"[A-Za-z][A-Za-z0-9_.+#-]{1,}", cleaned)
        if word.lower() not in _GITHUB_STOPWORDS and not re.fullmatch(r"v?\d+(?:\.\d+)*", word.lower())
    ]
    if latin:
        return " ".join(latin[:2])
    return " ".join(_query_relevance_tokens(cleaned)[:2])


def _search_github(query: str, limit: int) -> list[dict[str, Any]]:
    """GitHub 仓库搜索（官方源）：按项目名精确找仓库，返回主页 URL 由 fetch_page 抓 README。

    每个主题词用 ``in:name`` 只取 stars 最高的 1 个仓库（避免仓库搜索把无关项目排到前面）。
    """
    terms = _github_query_terms(query).split()
    if not terms:
        return []
    headers = {
        "User-Agent": BROWSER_USER_AGENT,
        "Accept": "application/vnd.github+json",
    }
    token = (os.getenv("GITHUB_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    errors: list[str] = []
    for term in terms[:2]:
        if len(hits) >= limit:
            break
        try:
            resp = requests.get(
                "https://api.github.com/search/repositories",
                params={"q": f"{term} in:name", "per_page": 1, "sort": "stars"},
                headers=headers,
                timeout=(5, 12),
            )
        except Exception as exc:  # noqa: BLE001 - 单个词失败继续试下一个
            errors.append(f"{term}: {exc}")
            continue
        if resp.status_code in {403, 429}:
            errors.append(f"{term}: HTTP {resp.status_code}（限流）")
            continue
        if resp.status_code >= 400:
            errors.append(f"{term}: HTTP {resp.status_code}")
            continue
        try:
            data = resp.json()
        except ValueError:
            continue
        for item in (data.get("items") or [])[:1]:
            full_name = str(item.get("full_name") or "").strip()
            url = str(item.get("html_url") or "").strip()
            if not full_name or not url.startswith("https://github.com/") or url in seen:
                continue
            stars = int(item.get("stargazers_count") or 0)
            if stars < 30:
                continue
            seen.add(url)
            description = str(item.get("description") or "").strip()
            hits.append(
                {
                    "title": f"{full_name} — {description}"[:160],
                    "url": url,
                    "snippet": f"GitHub 仓库，stars={stars}；{description}"[:300],
                    "query": query,
                }
            )
    if not hits and errors:
        raise ToolError("GitHub 搜索失败：" + "；".join(errors[:2]))
    return hits


SEARCH_PROVIDERS.update(
    {
        "bing": _search_bing,
        "so360": _search_so360,
        "duckduckgo": _search_duckduckgo,
        "wikipedia": _search_wikipedia,
        "github": _search_github,
        "docs": _search_docs_site,
    }
)


def _fetch_with_safe_redirects(url: str, *, max_hops: int = 4) -> requests.Response:
    """手动跟随重定向：每一跳都先做 SSRF 校验再发起请求，避免请求先打到内网。"""
    current = url
    for _ in range(max_hops + 1):
        _assert_safe_url(current)
        resp = requests.get(
            current,
            headers={
                # 用浏览器 UA：CSDN 等站点对“ResearchAssistantMVP/1.0”这类自报家门 UA 直接返回 521
                "User-Agent": BROWSER_USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            },
            timeout=(5, HTTP_TIMEOUT),
            stream=True,
            allow_redirects=False,
        )
        location = resp.headers.get("location")
        if resp.is_redirect and location:
            resp.close()
            current = urljoin(current, location)
            continue
        return resp
    raise NonRetryableToolError(f"重定向次数过多（>{max_hops} 次）")


FETCH_CACHE_KIND = "fetch:v2"  # 抽取逻辑升级（保留代码块）后换 kind，避免命中旧的无代码缓存


def _extract_article(html: str) -> tuple[str, list[str], int]:
    """从 HTML 抽正文：保留标题/段落/列表，并把 <pre> 代码块转成 ``` 围栏。

    早期版本只抽 h1~h3/p/li，代码块被整个丢掉——How 类问题因此永远拿不到代码。
    这里把 <pre>（含其中的 <code>）按文档顺序保留为围栏代码块，供证据提取与
    “核心代码示例”章节使用；行内 <code> 不单独成块。
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg"]):
        tag.decompose()
    for tag in soup.find_all(_is_ad_node):
        tag.decompose()
    title = sanitize_invisible(soup.title.get_text(" ", strip=True)) if soup.title else ""
    if not title or is_garbled(title):
        title = ""
    root = soup.find("article") or soup.find("main") or soup.body or soup
    parts: list[str] = []
    seen: set[str] = set()
    for node in root.find_all(["h1", "h2", "h3", "p", "li", "pre"]):
        if node.name == "pre":
            code = sanitize_invisible(node.get_text("\n", strip=False)).strip("\n")
            code = re.sub(r"\n{3,}", "\n\n", code).strip()
            if len(code) < 8:
                continue
            key = code[:80]
            if key in seen:
                continue
            seen.add(key)
            parts.append(f"```\n{code}\n```")
            continue
        if node.find_parent("pre"):
            continue
        text = sanitize_invisible(node.get_text(" ", strip=True))
        if len(text) < 25:
            continue
        key = text[:80]
        if key in seen:
            continue
        seen.add(key)
        parts.append(text)
    return title, parts, len(parts)


_META_REFRESH_RE = re.compile(r"(?i)url\s*=\s*['\"]?([^'\"\s;>]+)")


def _meta_refresh_target(html: str, base_url: str) -> str | None:
    """识别 <meta http-equiv="refresh" content="0; url=..."> 型跳转页并返回目标 URL。

    部分文档站（如 fastapi.tiangolo.com 旧路径）返回 200 的跳转壳页：
    直接按正文提取会得到 <120 字而判失败，这里先跟到真实页面。
    """
    soup = BeautifulSoup(html or "", "html.parser")
    meta = soup.find("meta", attrs={"http-equiv": re.compile(r"refresh", re.I)})
    if not meta:
        return None
    match = _META_REFRESH_RE.search(str(meta.get("content") or ""))
    if not match:
        return None
    target = urljoin(base_url, match.group(1).strip())
    return target if target.startswith(("http://", "https://")) else None


def _fetch_direct_page(url: str, _meta_hops: int = 0) -> dict[str, Any]:
    """直连抓取并抽正文；失败抛 ToolError/NonRetryableToolError（由上层决定是否 Reader 降级）。"""
    try:
        resp = _fetch_with_safe_redirects(url)
    except requests.exceptions.SSLError as exc:
        raise NonRetryableToolError(f"SSL 证书校验失败：{exc}") from exc
    try:
        if resp.status_code >= 400:
            if resp.status_code in {408, 429} or resp.status_code >= 500:
                raise ToolError(f"HTTP {resp.status_code}")
            raise NonRetryableToolError(f"HTTP {resp.status_code}（页面不可用）")
        ctype = (resp.headers.get("content-type") or "").lower()
        content_type_header = str(resp.headers.get("content-type") or "")
        if ctype and not any(token in ctype for token in ("text/html", "application/xhtml", "text/plain")):
            raise NonRetryableToolError(f"不支持的内容类型：{ctype}")
        chunks: list[bytes] = []
        total = 0
        for chunk in resp.iter_content(65536):
            chunks.append(chunk)
            total += len(chunk)
            if total >= MAX_BYTES:
                break
        raw = b"".join(chunks)
    finally:
        resp.close()
    # 不用 resp.text：很多站点 charset 声明缺失或写错，统一从原始字节探测编码
    html, encoding = decode_body(raw, content_type_header)
    meta_target = _meta_refresh_target(html, url)
    if meta_target and meta_target != url and _meta_hops < 2:
        return _fetch_direct_page(meta_target, _meta_hops + 1)
    title, parts, _ = _extract_article(html)
    if not title:
        title = url
    # 入库前清洗：丢弃乱码段落，避免脏数据进入证据提取
    parts, dropped_blocks = clean_text_blocks(parts)
    content = "\n".join(parts)[:MAX_PAGE_CHARS].strip()
    if not parts and dropped_blocks:
        raise NonRetryableToolError(f"正文疑似乱码（已丢弃 {dropped_blocks} 个段落）")
    if len(content) < 120:
        raise NonRetryableToolError("正文提取失败（内容过短，可能是 JS 渲染页面或编码无法识别）")
    return {
        "url": url,
        "title": title[:200],
        "content": content,
        "chars": len(content),
        "encoding": encoding,
        "dropped_blocks": dropped_blocks,
    }


def _reader_fallback_enabled() -> bool:
    """直连失败后是否用 Reader 代理再取一次（默认开；设置 AGENT_READER_FALLBACK=0 关闭）。"""
    return os.getenv("AGENT_READER_FALLBACK", "1").strip().lower() not in {"0", "false", "no", "off"}


_READER_COOLDOWN_UNTIL = 0.0


def _reader_available() -> bool:
    """Reader 被限流后冷却一段时间，避免同一批页面连续撞 403。"""
    return time.monotonic() >= _READER_COOLDOWN_UNTIL


def _reader_mark_cooldown() -> None:
    global _READER_COOLDOWN_UNTIL
    try:
        seconds = float(os.getenv("AGENT_READER_COOLDOWN", "30"))
    except ValueError:
        seconds = 30.0
    _READER_COOLDOWN_UNTIL = time.monotonic() + max(0.0, seconds)


def _reader_endpoint(url: str) -> str:
    prefix = (os.getenv("AGENT_READER_URL") or "https://r.jina.ai/").strip()
    if not prefix.endswith("/"):
        prefix += "/"
    return prefix + url


def _reader_should_try(exc: Exception) -> bool:
    """404/410 是确定性不存在，不值得再走 Reader；其余（5xx/超时/SSL/JS 空页/非 HTML）都试。"""
    text = str(exc)
    return not any(code in text for code in ("HTTP 404", "HTTP 410"))


def _fetch_via_reader(url: str) -> dict[str, Any]:
    """用 Reader 代理（默认 r.jina.ai）绕过 JS 渲染/反爬/证书问题，返回纯文本正文。"""
    timeout = float(os.getenv("AGENT_READER_TIMEOUT", "12"))
    headers = {
        # Reader 对完整 Chrome UA 会返回 403；实测精简 UA 可用
        "User-Agent": "Mozilla/5.0",
        # Jina 会缓存“Redirecting...”快照；强制 no-cache 才能拿到跳转后的正文
        "X-No-Cache": "true",
    }
    key = (os.getenv("AGENT_READER_KEY") or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    resp = requests.get(_reader_endpoint(url), headers=headers, timeout=timeout)
    try:
        if resp.status_code in {403, 429}:
            _reader_mark_cooldown()
            raise NonRetryableToolError(
                f"reader HTTP {resp.status_code}（免费额度限流，已冷却 {os.getenv('AGENT_READER_COOLDOWN', '30')}s）"
            )
        if resp.status_code >= 400:
            raise ToolError(f"reader HTTP {resp.status_code}")
        raw = resp.content[:MAX_BYTES]
    finally:
        resp.close()
    text = raw.decode("utf-8", errors="replace")
    title = ""
    content_lines: list[str] = []
    after_marker = False
    for line in text.splitlines():
        if line.startswith("Title:"):
            title = line.split(":", 1)[1].strip()
            continue
        if line.startswith("URL Source:"):
            continue
        if line.startswith("Markdown Content:"):
            after_marker = True
            continue
        if after_marker:
            content_lines.append(line)
    body = "\n".join(content_lines).strip() if after_marker else text.strip()
    content = clean_text(body)[:MAX_PAGE_CHARS].strip()
    if len(content) < 120:
        raise NonRetryableToolError("reader 提取内容过短")
    return {
        "url": url,
        "title": (title or url)[:200],
        "content": content,
        "chars": len(content),
        "encoding": "utf-8",
        "dropped_blocks": 0,
        "via_reader": True,
    }


def _fetch_page_impl(url: Any) -> dict[str, Any]:
    url = _require_text(url, "url", max_len=2000)
    _assert_safe_url(url)
    cache_key = cache.normalize_url(url)
    cached = cache.get_value(FETCH_CACHE_KIND, cache_key)
    if isinstance(cached, dict) and cached.get("content"):
        hit = dict(cached)
        hit["cached"] = True
        return hit
    try:
        payload = _fetch_direct_page(url)
    except Exception as exc:  # noqa: BLE001 - 直连失败后尝试 Reader 降级
        if (
            not _reader_fallback_enabled()
            or not _reader_available()
            or not _reader_should_try(exc)
        ):
            raise
        try:
            payload = _fetch_via_reader(url)
        except Exception as reader_exc:  # noqa: BLE001 - Reader 也失败则保留原错误信息
            message = f"{exc}；Reader 降级失败：{reader_exc}"
            print(
                f"[研究助手] Reader 降级失败（{type(reader_exc).__name__}）：{url} -> {reader_exc}",
                flush=True,
            )
            if isinstance(exc, NonRetryableToolError):
                raise NonRetryableToolError(message) from exc
            raise ToolError(message) from exc
    cache.put_value(FETCH_CACHE_KIND, cache_key, payload)
    return payload


def _summarize_sources_impl(
    sources: Any,
    research_question: Any,
    extraction_schema: Any = "default",
) -> dict[str, Any]:
    question = _require_text(research_question, "research_question", max_len=500)
    schema = str(extraction_schema or "default").strip().lower()
    if schema not in {"default", "tech", "market", "invest", "academic"}:
        schema = "default"
    if not isinstance(sources, list) or not sources:
        raise ToolValidationError("sources 必须是非空数组")
    normalized: list[dict[str, str]] = []
    for idx, raw in enumerate(sources):
        if isinstance(raw, str):
            raw = {"url": raw}
        if not isinstance(raw, dict):
            raise ToolValidationError(f"sources[{idx}] 必须是对象")
        url = str(raw.get("url") or "").strip()
        if not url:
            raise ToolValidationError(f"sources[{idx}].url 不能为空")
        normalized.append(
            {
                "url": url,
                # 二次防线：source 也可能来自调用方直接传入，入库前再清洗一次乱码
                "title": sanitize_invisible(str(raw.get("title") or ""))[:300],
                "content": clean_text(str(raw.get("content") or ""))[:MAX_PAGE_CHARS],
            }
        )
    result = get_llm().summarize_evidence(
        question,
        normalized,
        **({"extraction_schema": schema} if schema != "default" else {}),
    )
    evidence = result.get("evidence") or []
    allowed = {item["url"].rstrip("/").lower() for item in normalized}
    verified: list[dict[str, Any]] = []
    for item in evidence:
        if str(item.get("source_url", "")).rstrip("/").lower() not in allowed:
            continue
        verified.append(item)
    note = str(result.get("note") or "")
    if not verified:
        note = (note + "；未找到可靠来源").strip("；")
    return {"evidence": verified, "note": note, "mode": result.get("mode", "")}


# ============================================================================ 写入类工具
def _send_email_impl(to: Any, subject: Any, body: Any, *, human_approved: bool = False) -> dict[str, Any]:
    if not human_approved:
        raise WriteActionNotApproved("send_email")
    to = _require_text(to, "to", max_len=320)
    subject = _require_text(subject, "subject", max_len=200)
    body = _require_text(body, "body", max_len=40_000)
    if not EMAIL_RE.match(to):
        raise ToolValidationError("收件人邮箱格式不合法")
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    if smtp_host:
        return _send_via_smtp(smtp_host, to, subject, body)
    return _save_outbox_email(to, subject, body)


def _send_via_smtp(smtp_host: str, to: str, subject: str, body: str) -> dict[str, Any]:
    port = _coerce_int(os.getenv("SMTP_PORT"), "SMTP_PORT", default=465, lo=1, hi=65535)
    use_ssl = os.getenv("SMTP_USE_SSL", "true").strip().lower() in {"1", "true", "yes", "on"}
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    sender = os.getenv("SMTP_FROM", "").strip() or user or "research-assistant@localhost"
    message = EmailMessage()
    message["From"] = sender
    message["To"] = to
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain="research-assistant.local")
    message.set_content(body)
    try:
        if use_ssl:
            server: smtplib.SMTP = smtplib.SMTP_SSL(smtp_host, port, timeout=HTTP_TIMEOUT)
        else:
            server = smtplib.SMTP(smtp_host, port, timeout=HTTP_TIMEOUT)
            server.starttls()
        with server:
            if user:
                server.login(user, password)
            server.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        raise ToolError(f"SMTP 发送失败：{exc}") from exc
    return {"mode": "smtp", "to": to, "subject": subject, "message_id": message["Message-ID"]}


def _save_outbox_email(to: str, subject: str, body: str) -> dict[str, Any]:
    outbox = _outbox_dir() / "emails"
    outbox.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_to = re.sub(r"[^A-Za-z0-9_.@+-]", "_", to)
    path = outbox / f"{stamp}-{uuid.uuid4().hex[:6]}-{safe_to}.eml"
    message = EmailMessage()
    message["To"] = to
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain="research-assistant.local")
    message["X-Delivery-Mode"] = "dry-run (SMTP_HOST 未配置)"
    message.set_content(body)
    path.write_text(message.as_string(), encoding="utf-8")
    return {
        "mode": "dry_run",
        "to": to,
        "subject": subject,
        "message_id": message["Message-ID"],
        "path": str(path),
        "note": "未配置 SMTP_HOST，邮件已写入 outbox，未真正发送",
    }


def _normalize_tags(tags: Any) -> list[str]:
    if tags is None:
        return []
    if isinstance(tags, str):
        raw_tags = [part.strip() for part in tags.split(",")]
    elif isinstance(tags, list):
        raw_tags = [str(part).strip() for part in tags]
    else:
        raise ToolValidationError("tags 必须是字符串数组")
    cleaned: list[str] = []
    for tag in raw_tags:
        if not tag:
            continue
        tag = tag[:50]
        if tag not in cleaned:
            cleaned.append(tag)
    return cleaned[:10]


def _save_to_notion_impl(
    title: Any,
    content: Any,
    tags: Any = None,
    *,
    human_approved: bool = False,
) -> dict[str, Any]:
    if not human_approved:
        raise WriteActionNotApproved("save_to_notion")
    title = _require_text(title, "title", max_len=200)
    content = _require_text(content, "content", max_len=100_000)
    normalized_tags = _normalize_tags(tags)
    token = os.getenv("NOTION_TOKEN", "").strip()
    page_id = os.getenv("NOTION_PAGE_ID", "").strip()
    database_id = os.getenv("NOTION_DATABASE_ID", "").strip()
    if token and (page_id or database_id):
        return _save_via_notion_api(token, page_id, database_id, title, content, normalized_tags)
    return _save_outbox_notion(title, content, normalized_tags)


def _save_via_notion_api(
    token: str,
    page_id: str,
    database_id: str,
    title: str,
    content: str,
    tags: list[str],
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Notion-Version": os.getenv("NOTION_VERSION", "2022-06-28"),
        "Content-Type": "application/json",
    }
    parent = {"database_id": database_id} if database_id else {"page_id": page_id}
    properties: dict[str, Any] = {}
    title_payload = [{"type": "text", "text": {"content": title}}]
    if database_id:
        properties[os.getenv("NOTION_TITLE_PROPERTY", "Name")] = {"title": title_payload}
    else:
        properties["title"] = {"title": title_payload}
    children = _markdown_to_blocks(content)
    if tags:
        children.insert(
            0,
            {
                "object": "block",
                "type": "callout",
                "callout": {
                    "rich_text": [{"type": "text", "text": {"content": "标签：" + "、".join(tags)}}],
                    "icon": {"emoji": "🏷️"},
                },
            },
        )
    payload = {"parent": parent, "properties": properties, "children": children[:100]}
    resp = requests.post(
        "https://api.notion.com/v1/pages",
        headers=headers,
        json=payload,
        timeout=(5, HTTP_TIMEOUT),
    )
    if resp.status_code >= 400:
        error_body, _ = decode_body(resp.content, resp.headers.get("content-type", ""))
        raise ToolError(f"Notion API {resp.status_code}: {error_body[:300]}")
    data = resp.json()
    return {"mode": "notion_api", "page_id": data.get("id"), "url": data.get("url"), "title": title}


def _markdown_to_blocks(content: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for line in content.splitlines():
        text = line.strip()
        if not text or text.startswith("```"):
            continue
        block_type = "paragraph"
        value = text
        if text.startswith("### "):
            block_type, value = "heading_3", text[4:]
        elif text.startswith("## "):
            block_type, value = "heading_2", text[3:]
        elif text.startswith("# "):
            block_type, value = "heading_1", text[2:]
        elif text.startswith(("- ", "* ")):
            block_type, value = "bulleted_list_item", text[2:]
        value = value.replace("**", "").replace("`", "")
        for start in range(0, max(1, len(value)), 1800):
            piece = value[start : start + 1800]
            if not piece:
                continue
            blocks.append(
                {
                    "object": "block",
                    "type": block_type,
                    block_type: {"rich_text": [{"type": "text", "text": {"content": piece}}]},
                }
            )
            if block_type.startswith("heading"):
                break
        if len(blocks) >= 95:
            break
    return blocks


def _save_outbox_notion(title: str, content: str, tags: list[str]) -> dict[str, Any]:
    outbox = _outbox_dir() / "notion"
    outbox.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    slug = re.sub(r'[\\/:*?"<>|\s]+', "-", title)[:60].strip("-") or "report"
    path = outbox / f"{stamp}-{uuid.uuid4().hex[:6]}-{slug}.md"
    header = (
        "---\n"
        f"title: {title}\n"
        f"tags: {tags}\n"
        f"saved_at: {datetime.now().astimezone().isoformat(timespec='seconds')}\n"
        "mode: dry-run (NOTION_TOKEN 未配置)\n"
        "---\n\n"
    )
    path.write_text(header + content, encoding="utf-8")
    return {
        "mode": "dry_run",
        "title": title,
        "tags": tags,
        "path": str(path),
        "note": "未配置 NOTION_TOKEN，内容已写入 outbox/notion，未真正同步",
    }


def _outbox_dir() -> Path:
    return Path(os.getenv("AGENT_OUTBOX_DIR", "outbox"))


# ============================================================================ 调度层
TOOL_IMPL_REGISTRY: dict[str, Callable[..., Any]] = {
    "search_web": _search_web_impl,
    "fetch_page": _fetch_page_impl,
    "summarize_sources": _summarize_sources_impl,
    "send_email": _send_email_impl,
    "save_to_notion": _save_to_notion_impl,
}


def call_tool(name: str, args: dict[str, Any] | None = None, *, human_approved: bool = False) -> ToolResult:
    """统一入口：校验 → 写操作门禁 → 重试 → 结构化结果。"""
    payload = dict(args or {})
    payload.pop("human_approved", None)
    impl = TOOL_IMPL_REGISTRY.get(name)
    if impl is None:
        return ToolResult(tool=name, ok=False, error=f"未知工具：{name}", attempts=0)
    if name in WRITE_TOOLS:
        if not human_approved:
            return ToolResult(
                tool=name,
                ok=False,
                rejected=True,
                error=f"{name} 是写操作，未获得人工确认，已拒绝执行",
                attempts=0,
            )
        payload["human_approved"] = True
    start = time.perf_counter()
    retry_events: list[dict[str, Any]] = []
    timeout = _tool_timeout(name)
    deadline = time.monotonic() + timeout if timeout else None
    try:
        data, attempts = retry_call(
            lambda: impl(**payload),
            label=name,
            deadline=deadline,
            on_retry=lambda attempt, delay, exc: retry_events.append(
                {"attempt": attempt, "delay": round(delay, 3), "error": str(exc)}
            ),
        )
    except WriteActionNotApproved as exc:
        return ToolResult(
            tool=name, ok=False, rejected=True, error=str(exc), attempts=0,
            latency_ms=_elapsed_ms(start),
        )
    except ToolValidationError as exc:
        return ToolResult(
            tool=name, ok=False, error=f"参数校验失败：{exc}", attempts=0,
            latency_ms=_elapsed_ms(start),
        )
    except NonRetryableToolError as exc:
        return ToolResult(
            tool=name, ok=False, error=f"不可重试失败：{exc}", attempts=1,
            latency_ms=_elapsed_ms(start), retry_events=retry_events,
        )
    except ToolExecutionError as exc:
        return ToolResult(
            tool=name, ok=False, error=str(exc), attempts=exc.attempts,
            latency_ms=_elapsed_ms(start), retry_events=retry_events,
        )
    except Exception as exc:  # noqa: BLE001 - 兜底，避免整个图崩掉
        return ToolResult(
            tool=name, ok=False, error=f"未预期错误：{exc}", attempts=1,
            latency_ms=_elapsed_ms(start), retry_events=retry_events,
        )
    return ToolResult(
        tool=name, ok=True, data=data, attempts=attempts,
        latency_ms=_elapsed_ms(start), retry_events=retry_events,
    )


# --------------------------------------------------------------- 供人直接调用的函数
def search_web(query: str, max_results: int = 5) -> ToolResult:
    return call_tool("search_web", {"query": query, "max_results": max_results})


def fetch_page(url: str) -> ToolResult:
    return call_tool("fetch_page", {"url": url})


def summarize_sources(sources: list[dict[str, Any]], research_question: str) -> ToolResult:
    return call_tool("summarize_sources", {"sources": sources, "research_question": research_question})


def send_email(to: str, subject: str, body: str, *, human_approved: bool = False) -> ToolResult:
    if not human_approved:
        raise WriteActionNotApproved("send_email")
    return call_tool("send_email", {"to": to, "subject": subject, "body": body}, human_approved=True)


def save_to_notion(
    title: str,
    content: str,
    tags: list[str] | None = None,
    *,
    human_approved: bool = False,
) -> ToolResult:
    if not human_approved:
        raise WriteActionNotApproved("save_to_notion")
    return call_tool(
        "save_to_notion",
        {"title": title, "content": content, "tags": tags or []},
        human_approved=True,
    )


# --------------------------------------------------------------------------- Schema
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": "搜索公开网页，返回标题、URL 和摘要。用于研究问题的初步检索。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "检索查询词，尽量具体，不要包含 URL。",
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "返回结果数量，1~10，默认 5。",
                        "minimum": 1,
                        "maximum": 10,
                        "default": 5,
                    },
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_page",
            "description": "抓取指定 URL 的网页正文并清洗为纯文本。只能抓取公开的 http/https 页面。",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "要抓取的网页 URL，必须是搜索结果中出现的真实 URL。",
                    }
                },
                "required": ["url"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "summarize_sources",
            "description": "从已抓取的网页正文中提取带来源标注的证据，返回证据列表和置信度。禁止引入来源之外的信息。",
            "parameters": {
                "type": "object",
                "properties": {
                    "sources": {
                        "type": "array",
                        "description": "已抓取的来源列表。",
                        "items": {
                            "type": "object",
                            "properties": {
                                "url": {"type": "string", "description": "来源 URL"},
                                "title": {"type": "string", "description": "来源标题"},
                                "content": {"type": "string", "description": "来源正文"},
                            },
                            "required": ["url", "content"],
                            "additionalProperties": False,
                        },
                    },
                    "research_question": {
                        "type": "string",
                        "description": "要回答的研究问题。",
                    },
                    "extraction_schema": {
                        "type": "string",
                        "enum": ["default", "tech", "market", "invest", "academic"],
                        "description": "场景抽取模板：决定额外输出的结构化字段（默认 default）。",
                    },
                },
                "required": ["sources", "research_question"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_email",
            "description": "把研究报告发送到指定邮箱。写操作，必须由人工确认后才能执行。",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {"type": "string", "description": "收件人邮箱地址"},
                    "subject": {"type": "string", "description": "邮件主题"},
                    "body": {"type": "string", "description": "邮件正文，通常是研究报告全文"},
                },
                "required": ["to", "subject", "body"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_to_notion",
            "description": "把研究报告保存到 Notion 页面或数据库。写操作，必须由人工确认后才能执行。",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "页面标题"},
                    "content": {"type": "string", "description": "页面正文，Markdown 格式"},
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "标签列表，最多 10 个",
                    },
                },
                "required": ["title", "content"],
                "additionalProperties": False,
            },
        },
    },
]


def tool_names() -> list[str]:
    return [schema["function"]["name"] for schema in TOOL_SCHEMAS]
