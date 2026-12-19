"""场景 Profile 配置的加载、继承、校验与解析优先级测试。"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

import profiles


AUTO_SECTIONS = {
    "plan",
    "retrieval",
    "evidence",
    "report",
    "sources",
    "tools",
    "eval",
    "export",
}


@pytest.fixture(autouse=True)
def _reset_profile_cache():
    profiles.reset_cache()
    yield
    profiles.reset_cache()


def _minimal_raw() -> dict:
    return {
        "version": 1,
        "default_profile": "auto",
        "profiles": {
            "auto": {"label": "自动", "plan": {"sub_questions": 3}},
            "tech": {"extends": "auto", "label": "技术选型", "plan": {"sub_questions": 5}},
        },
    }


def test_default_config_loads_with_auto_and_tech():
    data = profiles.load()

    assert data["default_profile"] == "auto"
    assert {"auto", "tech"} <= set(data["profiles"])
    for name, profile in data["profiles"].items():
        assert profile["id"] == name
        assert AUTO_SECTIONS <= set(profile), f"{name} 缺少字段：{AUTO_SECTIONS - set(profile)}"


def test_get_defaults_to_auto_and_returns_snapshot_with_id(monkeypatch):
    monkeypatch.delenv("AGENT_PROFILE", raising=False)

    profile = profiles.get()

    assert profile["id"] == "auto"
    assert profile["report"]["max_chars"] == 1000
    assert profile["retrieval"]["max_pages"] == 3


def test_tech_extends_auto_and_overrides_selected_fields():
    tech = profiles.get("tech")

    assert tech["id"] == "tech"
    # 继承自 auto 的字段
    assert tech["retrieval"]["max_gap_queries"] == 2
    # tech 自己覆盖的字段
    assert tech["retrieval"]["coverage_min"] == 0.6
    assert tech["plan"]["sub_questions"] == 4
    assert tech["retrieval"]["max_pages"] == 6
    assert tech["report"]["max_chars"] == 1600
    assert tech["report"]["table_mode"] == "comparison"
    assert tech["report"]["keep_code_blocks"] is True
    assert tech["plan"]["ensure_official_site_query"] is True
    assert tech["plan"]["ensure_github_query"] is True


def test_env_profile_selects_profile(monkeypatch):
    monkeypatch.setenv("AGENT_PROFILE", "tech")

    assert profiles.get()["id"] == "tech"


def test_explicit_unknown_profile_raises(monkeypatch):
    monkeypatch.delenv("AGENT_PROFILE", raising=False)

    with pytest.raises(profiles.ProfileNotFound):
        profiles.get("does-not-exist")


def test_env_unknown_profile_falls_back_to_default(monkeypatch, capsys):
    monkeypatch.setenv("AGENT_PROFILE", "does-not-exist")

    profile = profiles.get()

    assert profile["id"] == "auto"
    assert "AGENT_PROFILE" in capsys.readouterr().err


def test_snapshot_is_deep_copy():
    first = profiles.get("tech")
    first["report"]["max_chars"] = 1
    first["plan"]["query_intents"].append("mutated")

    second = profiles.get("tech")

    assert second["report"]["max_chars"] == 1600
    assert "mutated" not in second["plan"]["query_intents"]


def test_validate_rejects_out_of_range_and_missing_sections():
    raw = _minimal_raw()
    raw["profiles"]["auto"]["retrieval"] = {"max_pages": 0, "max_pages_hard": 5}
    raw["profiles"]["auto"]["report"] = {"table_mode": "weird", "required_sections": ["摘要"]}
    raw["profiles"]["auto"]["label"] = ""

    errors = profiles.validate(raw)

    blob = "\n".join(errors)
    assert "max_pages" in blob
    assert "label" in blob
    assert "table_mode" in blob
    assert "局限与未证实" in blob


def test_validate_detects_extends_cycle():
    raw = _minimal_raw()
    raw["profiles"]["auto"]["extends"] = "tech"
    raw["profiles"]["tech"]["extends"] = "auto"

    errors = profiles.validate(raw)

    assert any("循环继承" in item for item in errors)


def test_validate_requires_default_profile_exists():
    raw = _minimal_raw()
    raw["default_profile"] = "missing"

    errors = profiles.validate(raw)

    assert any("default_profile" in item for item in errors)


def test_custom_path_reloads_when_file_changes(tmp_path, monkeypatch):
    config = tmp_path / "profiles.json"
    config.write_text(json.dumps(_minimal_raw(), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("AGENT_PROFILES_PATH", str(config))
    monkeypatch.delenv("AGENT_PROFILE", raising=False)

    first = profiles.load()
    assert first["profiles"]["tech"]["label"] == "技术选型"

    raw = _minimal_raw()
    raw["profiles"]["tech"]["label"] = "技术选型 v2"
    config.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    os.utime(config, (time.time() + 5, time.time() + 5))

    second = profiles.load()

    assert second["profiles"]["tech"]["label"] == "技术选型 v2"


def test_missing_file_load_raises_but_get_falls_back(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AGENT_PROFILES_PATH", str(tmp_path / "nope.json"))
    monkeypatch.delenv("AGENT_PROFILE", raising=False)

    with pytest.raises(profiles.ProfileError):
        profiles.load()

    profile = profiles.get()

    assert profile["id"] == "auto"
    assert "已回退" in capsys.readouterr().err


def test_invalid_field_in_file_makes_get_fall_back(tmp_path, monkeypatch, capsys):
    raw = _minimal_raw()
    raw["profiles"]["auto"]["retrieval"] = {"max_pages": 99, "max_pages_hard": 1}
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("AGENT_PROFILES_PATH", str(bad))
    monkeypatch.delenv("AGENT_PROFILE", raising=False)

    profile = profiles.get()

    assert profile["id"] == "auto"
    assert "校验失败" in capsys.readouterr().err


def test_non_strict_mode_falls_back_instead_of_raising(tmp_path, monkeypatch):
    raw = _minimal_raw()
    raw["profiles"]["auto"]["retrieval"] = {"max_pages": 99, "max_pages_hard": 1}
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("AGENT_PROFILES_PATH", str(bad))
    monkeypatch.setenv("AGENT_PROFILES_STRICT", "0")
    monkeypatch.delenv("AGENT_PROFILE", raising=False)

    data = profiles.load()

    assert data["default_profile"] == "auto"
    assert list(data["profiles"]) == ["auto"]


def test_auto_route_is_off_by_default(monkeypatch):
    monkeypatch.delenv("AGENT_PROFILE", raising=False)
    monkeypatch.delenv("AGENT_PROFILE_AUTO_ROUTE", raising=False)

    assert profiles.get(question="Chroma 和 Milvus 怎么选型？")["id"] == "auto"


def test_auto_route_matches_tech_when_enabled(monkeypatch):
    monkeypatch.delenv("AGENT_PROFILE", raising=False)
    monkeypatch.setenv("AGENT_PROFILE_AUTO_ROUTE", "1")

    profile = profiles.get(question="Chroma 和 Milvus 怎么选型？")

    assert profile["id"] == "tech"
    assert profiles.get(question="2025 年 AI Agent 落地挑战是什么？")["id"] == "auto"


def test_auto_route_does_not_override_explicit_choice(monkeypatch):
    monkeypatch.delenv("AGENT_PROFILE", raising=False)
    monkeypatch.setenv("AGENT_PROFILE_AUTO_ROUTE", "1")

    assert profiles.get("auto", question="Chroma 和 Milvus 怎么选型？")["id"] == "auto"
    assert profiles.get(question="Chroma 和 Milvus 怎么选型？")["id"] == "tech"


def test_explicit_env_profile_wins_over_auto_route(monkeypatch):
    monkeypatch.setenv("AGENT_PROFILE", "auto")
    monkeypatch.setenv("AGENT_PROFILE_AUTO_ROUTE", "1")

    assert profiles.get(question="Chroma 和 Milvus 怎么选型？")["id"] == "auto"


def test_list_profiles_marks_default(monkeypatch):
    monkeypatch.delenv("AGENT_PROFILE", raising=False)

    items = profiles.list_profiles()

    assert {item["id"] for item in items} == {"auto", "tech"}
    assert [item["id"] for item in items if item["is_default"]] == ["auto"]
    assert all(item["label"] for item in items)


def test_tech_eval_dataset_exists():
    tech = profiles.get("tech")

    dataset = Path(tech["eval"]["dataset"])
    assert dataset.name == "tech_selection.jsonl"


def test_tech_official_host_hints_are_domain_like():
    tech = profiles.get("tech")

    hints = tech["sources"]["official_host_hints"]
    assert "github.com" in hints
    assert all(" " not in hint for hint in hints)
