"""场景 Profile 加载、校验与解析。

设计见 ``开发文档/场景Profile设计.md``。本模块只负责“读配置、合并继承、校验、给默认值”，
不依赖 graph/reporting，避免循环导入；各节点通过 ``get()`` 拿到一份深拷贝快照。

用法::

    profile = profiles.get()                      # 请求 > AGENT_PROFILE > default_profile
    profile = profiles.get("tech")                # 指定场景（未知会抛 ProfileNotFound）
    profile = profiles.get(request_profile)       # web 层；非法返回 400

优先级（见设计文档）：
- profile 选择：显式 id > 环境变量 AGENT_PROFILE > 文件里的 default_profile。
- profile 内的数值：调用方再用环境变量做一次覆盖（显式 env > profile > 内建默认），
  这样现有 ``AGENT_REPORT_MAX_CHARS`` 等消融开关继续生效。
"""

from __future__ import annotations

import copy
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

# config/profiles.json 与仓库根目录同级；测试可用 AGENT_PROFILES_PATH 覆盖
DEFAULT_PATH = Path(__file__).resolve().parent / "config" / "profiles.json"

PROFILE_ID_RE = re.compile(r"^[a-z][a-z0-9_\-]{1,31}$")
TABLE_MODES = {"none", "comparison", "market", "matrix"}
EXTRACTION_SCHEMAS = {"default", "tech", "market", "invest", "academic"}
EXPORT_FORMATS = {"md", "docx", "pdf"}

# 内建默认 = 当前版本行为（auto）。文件里的 auto 会覆盖到这份默认之上。
DEFAULT_PROFILE: dict[str, Any] = {
    "label": "自动（现状行为）",
    "description": "不改变现有逻辑：技术/对比/市场/争议由既有规则判定",
    "extends": None,
    "match": [],
    "plan": {
        "sub_questions": 3,
        "max_queries": 3,
        "query_intents": [],
        "ensure_official_site_query": False,
        "ensure_github_query": False,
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
        "search_concurrency": 1,
    },
    "evidence": {
        "max_cards": 20,
        "extraction_schema": "default",
        "snippet_fallback": True,
    },
    "report": {
        "max_chars": 1000,
        "max_sections": 3,
        "section_chars": 250,
        "required_sections": ["摘要", "关键发现", "分析与推演", "局限与未证实"],
        "table_mode": "none",
        "keep_code_blocks": False,
        "instructions": "",
    },
    "sources": {
        "official_host_hints": [],
        "research_host_hints": [],
        "media_host_hints": [],
        "domain_blacklist": [],
        "date_strict": False,
    },
    "tools": {
        "enabled": ["search_web", "fetch_page", "summarize_sources", "send_email", "save_to_notion"]
    },
    "eval": {"dataset": "evaluation/dataset.jsonl"},
    "export": {"formats": ["md", "docx"]},
}


class ProfileError(Exception):
    """profiles.json 不可用（文件缺失、JSON 非法、字段校验失败）。"""


class ProfileNotFound(ProfileError):
    """显式请求的 profile id 不存在。"""

    def __init__(self, profile_id: str) -> None:
        super().__init__(f"未知的 profile：{profile_id}")
        self.profile_id = profile_id


_CACHE: dict[str, Any] = {"key": None, "data": None}
_WARNED: set[str] = set()


def profile_path() -> Path:
    """当前使用的配置文件路径（AGENT_PROFILES_PATH 优先）。"""
    override = (os.getenv("AGENT_PROFILES_PATH") or "").strip()
    return Path(override) if override else DEFAULT_PATH


def reset_cache() -> None:
    """测试用：清空缓存与去重告警。"""
    _CACHE["key"] = None
    _CACHE["data"] = None
    _WARNED.clear()


def _warn_once(message: str) -> None:
    if message in _WARNED:
        return
    _WARNED.add(message)
    print(f"[研究助手] {message}", file=sys.stderr, flush=True)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _expect_list(value: Any, path: str, errors: list[str]) -> None:
    if value is None:
        return
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        errors.append(f"{path} 必须是字符串数组")


def _expect_number(
    value: Any,
    path: str,
    errors: list[str],
    *,
    lo: float | None = None,
    hi: float | None = None,
    integer: bool = False,
) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append(f"{path} 必须是数字")
        return
    if integer and int(value) != value:
        errors.append(f"{path} 必须是整数")
        return
    if lo is not None and value < lo:
        errors.append(f"{path} 不能小于 {lo}")
    if hi is not None and value > hi:
        errors.append(f"{path} 不能大于 {hi}")


def _expect_bool(value: Any, path: str, errors: list[str]) -> None:
    if not isinstance(value, bool):
        errors.append(f"{path} 必须是布尔值")


def validate(raw: Any) -> list[str]:
    """校验原始配置（合并继承前/后都可用），返回错误列表；空列表=通过。"""
    errors: list[str] = []
    if not isinstance(raw, dict):
        return ["配置顶层必须是 JSON 对象"]
    if not isinstance(raw.get("version"), int) or raw.get("version") < 1:
        errors.append("version 必须是 >=1 的整数")
    default = raw.get("default_profile")
    if not isinstance(default, str) or not default.strip():
        errors.append("default_profile 必须是非空字符串")
    profiles = raw.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        return errors + ["profiles 必须是非空对象"]
    if isinstance(default, str) and default not in profiles:
        errors.append(f"default_profile 指向不存在的 profile：{default}")
    for pid, spec in profiles.items():
        prefix = f"profiles.{pid}"
        if not PROFILE_ID_RE.match(str(pid)):
            errors.append(f"{prefix}：id 必须匹配 {PROFILE_ID_RE.pattern}")
        if not isinstance(spec, dict):
            errors.append(f"{prefix} 必须是对象")
            continue
        if not isinstance(spec.get("label"), str) or not spec.get("label").strip():
            errors.append(f"{prefix}.label 必须是非空字符串")
        extends = spec.get("extends")
        if extends is not None and (not isinstance(extends, str) or extends not in profiles):
            errors.append(f"{prefix}.extends 指向不存在的 profile：{extends}")
        _expect_list(spec.get("match"), f"{prefix}.match", errors)
        for pattern in spec.get("match") or []:
            try:
                re.compile(pattern)
            except re.error as exc:
                errors.append(f"{prefix}.match 含非法正则：{exc}")

        plan = spec.get("plan") or {}
        if not isinstance(plan, dict):
            errors.append(f"{prefix}.plan 必须是对象")
        else:
            for key, lo, hi in (
                ("sub_questions", 3, 6),
                ("max_queries", 1, 12),
            ):
                if key in plan:
                    _expect_number(plan[key], f"{prefix}.plan.{key}", errors, lo=lo, hi=hi, integer=True)
            _expect_list(plan.get("query_intents"), f"{prefix}.plan.query_intents", errors)
            for key in ("ensure_official_site_query", "ensure_github_query"):
                if key in plan:
                    _expect_bool(plan[key], f"{prefix}.plan.{key}", errors)

        retrieval = spec.get("retrieval") or {}
        if not isinstance(retrieval, dict):
            errors.append(f"{prefix}.retrieval 必须是对象")
        else:
            for key, lo, hi, integer in (
                ("max_pages", 1, 30, True),
                ("max_pages_hard", 1, 30, True),
                ("max_retrieval_rounds", 1, 3, True),
                ("max_gap_queries", 1, 5, True),
                ("fetch_concurrency", 1, 8, True),
                ("search_concurrency", 1, 6, True),
                ("coverage_min", 0, 1, False),
                ("coverage_threshold", 0, 1, False),
            ):
                if key in retrieval:
                    _expect_number(
                        retrieval[key], f"{prefix}.retrieval.{key}", errors, lo=lo, hi=hi, integer=integer
                    )
            if (
                isinstance(retrieval.get("max_pages"), int)
                and isinstance(retrieval.get("max_pages_hard"), int)
                and retrieval["max_pages_hard"] < retrieval["max_pages"]
            ):
                errors.append(f"{prefix}.retrieval.max_pages_hard 不能小于 max_pages")
            bonus = retrieval.get("page_bonus")
            if bonus is not None:
                if not isinstance(bonus, dict):
                    errors.append(f"{prefix}.retrieval.page_bonus 必须是对象")
                else:
                    for key in ("comparison", "multihop", "round"):
                        if key in bonus:
                            _expect_number(
                                bonus[key], f"{prefix}.retrieval.page_bonus.{key}", errors, lo=0, hi=5, integer=True
                            )

        evidence = spec.get("evidence") or {}
        if not isinstance(evidence, dict):
            errors.append(f"{prefix}.evidence 必须是对象")
        else:
            if "max_cards" in evidence:
                _expect_number(evidence["max_cards"], f"{prefix}.evidence.max_cards", errors, lo=8, hi=30, integer=True)
            schema = evidence.get("extraction_schema")
            if schema is not None and schema not in EXTRACTION_SCHEMAS:
                errors.append(f"{prefix}.evidence.extraction_schema 必须是 {sorted(EXTRACTION_SCHEMAS)} 之一")
            if "snippet_fallback" in evidence:
                _expect_bool(evidence["snippet_fallback"], f"{prefix}.evidence.snippet_fallback", errors)

        report = spec.get("report") or {}
        if not isinstance(report, dict):
            errors.append(f"{prefix}.report 必须是对象")
        else:
            if "max_chars" in report:
                _expect_number(report["max_chars"], f"{prefix}.report.max_chars", errors, lo=200, hi=20000, integer=True)
            if "max_sections" in report:
                _expect_number(report["max_sections"], f"{prefix}.report.max_sections", errors, lo=1, hi=5, integer=True)
            if "section_chars" in report:
                _expect_number(report["section_chars"], f"{prefix}.report.section_chars", errors, lo=80, hi=2000, integer=True)
            required = report.get("required_sections")
            _expect_list(required, f"{prefix}.report.required_sections", errors)
            if isinstance(required, list):
                for must in ("摘要", "局限与未证实"):
                    if must not in required:
                        errors.append(f"{prefix}.report.required_sections 必须包含「{must}」")
            mode = report.get("table_mode")
            if mode is not None and mode not in TABLE_MODES:
                errors.append(f"{prefix}.report.table_mode 必须是 {sorted(TABLE_MODES)} 之一")
            if "keep_code_blocks" in report:
                _expect_bool(report["keep_code_blocks"], f"{prefix}.report.keep_code_blocks", errors)
            if "instructions" in report and not isinstance(report["instructions"], str):
                errors.append(f"{prefix}.report.instructions 必须是字符串")

        sources = spec.get("sources") or {}
        if not isinstance(sources, dict):
            errors.append(f"{prefix}.sources 必须是对象")
        else:
            for key in ("official_host_hints", "research_host_hints", "media_host_hints", "domain_blacklist"):
                _expect_list(sources.get(key), f"{prefix}.sources.{key}", errors)
            if "date_strict" in sources:
                _expect_bool(sources["date_strict"], f"{prefix}.sources.date_strict", errors)

        tools = spec.get("tools") or {}
        if not isinstance(tools, dict):
            errors.append(f"{prefix}.tools 必须是对象")
        else:
            _expect_list(tools.get("enabled"), f"{prefix}.tools.enabled", errors)

        export = spec.get("export") or {}
        if not isinstance(export, dict):
            errors.append(f"{prefix}.export 必须是对象")
        else:
            formats = export.get("formats")
            _expect_list(formats, f"{prefix}.export.formats", errors)
            for fmt in formats or []:
                if fmt not in EXPORT_FORMATS:
                    errors.append(f"{prefix}.export.formats 含不支持的格式：{fmt}")

        evaluation = spec.get("eval") or {}
        if not isinstance(evaluation, dict):
            errors.append(f"{prefix}.eval 必须是对象")
        elif "dataset" in evaluation and not isinstance(evaluation["dataset"], str):
            errors.append(f"{prefix}.eval.dataset 必须是字符串")

    # 继承环检测
    if isinstance(profiles, dict):
        for pid in profiles:
            seen: set[str] = set()
            cursor = pid
            while isinstance(cursor, str) and cursor in profiles:
                if cursor in seen:
                    errors.append(f"profiles.{pid}.extends 存在循环继承")
                    break
                seen.add(cursor)
                parent = (profiles.get(cursor) or {}).get("extends") if isinstance(profiles.get(cursor), dict) else None
                cursor = parent if isinstance(parent, str) else None
    return errors


def _resolve_profiles(profiles: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """按 extends 解析并合并到内建默认之上；返回深拷贝。"""
    resolved: dict[str, dict[str, Any]] = {}

    def resolve(pid: str, stack: tuple[str, ...]) -> dict[str, Any]:
        if pid in resolved:
            return resolved[pid]
        if pid in stack:
            raise ProfileError("profile 继承存在循环：" + " -> ".join([*stack, pid]))
        spec = profiles.get(pid)
        if not isinstance(spec, dict):
            raise ProfileError(f"profile 不存在或不是对象：{pid}")
        parent = spec.get("extends")
        base = DEFAULT_PROFILE
        if isinstance(parent, str) and parent:
            base = resolve(parent, (*stack, pid))
        body = {key: value for key, value in spec.items() if key != "extends"}
        merged = _deep_merge(base, body)
        merged["id"] = pid
        merged["extends"] = parent if isinstance(parent, str) else None
        resolved[pid] = merged
        return merged

    for pid in profiles:
        resolve(pid, ())
    return resolved


def _build(raw: dict[str, Any]) -> dict[str, Any]:
    profiles = _resolve_profiles(raw["profiles"])
    # 对合并后的最终配置再校验一次（能抓到“继承后 max_pages_hard < max_pages”这类错误）
    errors = validate(raw)
    if not errors:
        for pid, profile in profiles.items():
            flat = copy.deepcopy(profile)
            flat["extends"] = None
            probe = {"version": 1, "default_profile": pid, "profiles": {pid: flat}}
            errors.extend(f"profiles.{pid}（合并后）：{item}" for item in validate(probe) if not item.startswith("default_profile"))
    if errors:
        raise ProfileError("profiles.json 校验失败：" + "；".join(errors[:10]))
    default = raw.get("default_profile")
    if default not in profiles:
        raise ProfileError(f"default_profile 指向不存在的 profile：{default}")
    return {"version": int(raw.get("version") or 1), "default_profile": default, "profiles": profiles}


def load(path: str | Path | None = None, *, force: bool = False) -> dict[str, Any]:
    """加载并校验配置；按 mtime/size 缓存。失败抛 ProfileError。"""
    target = Path(path) if path else profile_path()
    try:
        stat = target.stat()
    except OSError as exc:
        raise ProfileError(f"找不到 profile 配置：{target}（{exc}）") from exc
    key = (str(target), stat.st_mtime_ns, stat.st_size)
    if not force and _CACHE.get("key") == key and _CACHE.get("data") is not None:
        return _CACHE["data"]
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProfileError(f"profile 配置读取失败：{target}（{exc}）") from exc
    try:
        data = _build(raw)
    except ProfileError as exc:
        strict = (os.getenv("AGENT_PROFILES_STRICT", "1") or "1").strip().lower()
        if strict not in {"0", "false", "no", "off"}:
            raise
        _warn_once(f"{exc}；AGENT_PROFILES_STRICT=0，已回退内建 auto")
        fallback = copy.deepcopy(DEFAULT_PROFILE)
        fallback["id"] = "auto"
        data = {"version": 1, "default_profile": "auto", "profiles": {"auto": fallback}}
    _CACHE["key"] = key
    _CACHE["data"] = data
    return data


def _snapshot(profile: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(profile)


def _auto_route_enabled() -> bool:
    """AGENT_PROFILE_AUTO_ROUTE=1 时，未显式指定 profile 的问题按 match 正则路由。"""
    return (os.getenv("AGENT_PROFILE_AUTO_ROUTE", "0") or "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _route_by_question(question: str, profiles_map: dict[str, dict[str, Any]]) -> str:
    """按各 profile 的 match 正则匹配问题；按配置顺序返回第一个命中的非 auto 场景。"""
    text = str(question or "")
    if not text:
        return ""
    for pid, profile in profiles_map.items():
        if pid == "auto":
            continue
        for pattern in profile.get("match") or []:
            try:
                if re.search(str(pattern), text, re.I):
                    return pid
            except re.error:
                continue
    return ""


def get(profile_id: str | None = None, *, question: str = "") -> dict[str, Any]:
    """解析并返回 profile 快照。

    - ``profile_id`` 为空：AGENT_PROFILE > default_profile；
    - 上述都没有且 `AGENT_PROFILE_AUTO_ROUTE=1`：按问题匹配 profile.match 自动路由；
    - 显式 id 不存在：抛 ProfileNotFound（web 层转 400）；
    - 配置文件坏了：打印一次告警并退回内建 auto（服务不中断）。
    """
    explicit = (profile_id or "").strip()
    try:
        data = load()
    except ProfileError as exc:
        _warn_once(f"{exc}；已回退到内建 auto profile")
        fallback = copy.deepcopy(DEFAULT_PROFILE)
        fallback["id"] = "auto"
        return fallback
    pid = explicit
    requested = explicit
    env_profile = (os.getenv("AGENT_PROFILE") or "").strip()
    if not pid and env_profile:
        pid = env_profile
        requested = ""  # 环境变量写错时回退默认，而不是让每次请求都 400
    if not pid and _auto_route_enabled() and question:
        routed = _route_by_question(question, data["profiles"])
        if routed:
            pid = routed
    if not pid:
        pid = str(data["default_profile"])
    profiles_map = data["profiles"]
    if pid not in profiles_map:
        if requested:
            raise ProfileNotFound(pid)
        _warn_once(f"AGENT_PROFILE={pid} 不存在，已回退到 {data['default_profile']}")
        pid = str(data["default_profile"])
    return _snapshot(profiles_map[pid])


def get_or_raise(profile_id: str) -> dict[str, Any]:
    """显式按 id 取（未知抛 ProfileNotFound）。"""
    return get(profile_id)


def list_profiles() -> list[dict[str, Any]]:
    """给 /api/profiles 与前端下拉用的摘要列表。"""
    data = load()
    default = str(data["default_profile"])
    return [
        {
            "id": pid,
            "label": str(profile.get("label") or pid),
            "description": str(profile.get("description") or ""),
            "is_default": pid == default,
        }
        for pid, profile in data["profiles"].items()
    ]


def default_profile_id() -> str:
    return str(load()["default_profile"])
