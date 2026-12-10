"""前端场景下拉的静态契约：元素、脚本钩子与请求字段。"""

from __future__ import annotations

from pathlib import Path

HTML = Path(__file__).resolve().parents[1] / "index.html"


def _html() -> str:
    return HTML.read_text(encoding="utf-8")


def test_profile_selector_markup_present():
    html = _html()

    assert 'id="profile-select"' in html
    assert 'aria-label="研究场景"' in html
    assert '<option value="">默认（自动）</option>' in html
    assert 'id="profile-desc"' in html


def test_profile_selector_script_hooks():
    html = _html()

    assert "async function loadProfiles()" in html
    assert 'fetchJson("/api/profiles")' in html
    assert 'localStorage.setItem(PROFILE_KEY, currentProfile())' in html
    assert 'if (profile) body.profile = profile;' in html
    assert 'loadConfig(), loadProfiles()' in html


def test_profile_label_shown_in_report_details():
    html = _html()

    assert 'push("研究场景", profileLabel(final.profile_id));' in html
    assert 'return profileId === "auto" ? "通用（auto）" : profileId;' in html


def test_profile_selector_falls_back_in_demo_mode():
    html = _html()

    assert 'select.value = ""; select.disabled = true;' in html
