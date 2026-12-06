"""来源网页侧边抽屉：来源链接从右侧拉出预览，不跳转新标签页。

页面契约（静态断言）：
- 抽屉 DOM / iframe / 关闭 / 复制链接按钮齐全，默认隐藏；
- JS 拦截 http(s) 与 kb:// 来源链接，preventDefault 后打开抽屉；
- 支持 Esc / 遮罩 / 关闭按钮关闭；报告页打印时隐藏抽屉。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def _drawer_block(html: str) -> str:
    """截出抽屉相关脚本段（从宽度常量到 setConfigMsg 之前）。"""
    start = html.index("const SOURCE_DRAWER_WIDTH_KEY")
    end = html.index("function setConfigMsg")
    return html[start:end]


def test_source_drawer_markup_is_hidden_by_default() -> None:
    html = _html()

    assert 'id="source-drawer"' in html
    assert 'id="source-drawer-panel"' in html
    assert 'id="source-drawer-mask"' in html
    assert 'id="source-drawer-title"' in html
    assert 'id="source-drawer-url"' in html
    assert 'id="source-drawer-hint"' in html
    assert 'id="source-drawer-frame"' in html
    assert 'id="source-drawer-fallback"' in html
    assert 'id="source-drawer-copy"' in html
    assert 'id="source-drawer-close"' in html

    drawer = html[html.index('id="source-drawer"'):html.index('id="source-drawer"') + 400]
    assert "hidden" in drawer, "打开前必须隐藏"
    assert 'aria-hidden="true"' in drawer


def test_source_frame_is_sandboxed_and_never_auto_opens_new_tab() -> None:
    html = _html()
    block = html[html.index('id="source-drawer-frame"'):html.index('id="source-drawer-frame"') + 500]

    assert "sandbox=" in block
    assert "referrerpolicy=" in block
    assert "loading=" in block


def test_source_links_are_intercepted_into_the_drawer() -> None:
    html = _html()
    block = _drawer_block(html)

    assert "function openSourceDrawer" in block
    assert "function closeSourceDrawer" in block
    assert "function copySourceUrl" in block
    assert "function bindSourceDrawer" in block
    assert 'document.addEventListener("click"' in block
    assert 'closest("a[href]")' in block
    assert "event.preventDefault()" in block
    assert "/^https?:\\/\\//i" in block
    assert "kb://" in block
    assert "window.open" not in block, "不得用 window.open 新开标签页"
    # Ctrl/Cmd/Shift 点击交给浏览器（用户显式要求新标签时可用）
    assert "event.metaKey" in block and "event.ctrlKey" in block
    # 抽屉必须绑定到 click 事件（否则拦截逻辑永远不会执行）
    assert "bindSourceDrawer();" in html


def test_source_drawer_closes_with_escape_and_button() -> None:
    html = _html()
    block = _drawer_block(html)

    assert 'event.key === "Escape"' in block
    assert '"source-drawer-close").addEventListener("click", closeSourceDrawer)' in block
    assert '"source-drawer-mask").addEventListener("click", closeSourceDrawer)' in block
    assert 'aria-hidden", "false"' in block


def test_source_drawer_keeps_kb_sources_as_fallback_text() -> None:
    html = _html()
    block = _drawer_block(html)

    assert "是本地知识库片段" in block
    assert 'frame.removeAttribute("src")' in block


def test_source_drawer_is_hidden_when_printing() -> None:
    html = _html()
    # 注释里也会出现 "@media print"，这里取最后一段（真实打印规则）
    print_css = html[html.rindex("@media print"):]
    assert ".src-drawer" in print_css[:2000], "打印时不能把来源抽屉排进 PDF"


def test_source_drawer_is_resizable_with_width_memory() -> None:
    """侧边栏可拖动调宽：拖拽手柄、键盘方向键、双击复位、记住上次宽度。"""
    html = _html()
    block = _drawer_block(html)

    assert 'id="source-drawer-resize"' in html
    assert 'role="separator"' in html and 'aria-orientation="vertical"' in html
    assert "cursor: col-resize" in html
    assert "SOURCE_DRAWER_WIDTH_KEY" in block
    assert "agent-source-drawer-width" in block
    assert "SOURCE_DRAWER_MIN_WIDTH" in block and "sourceDrawerMaxWidth" in block
    assert 'addEventListener("pointerdown", startSourceDrawerResize)' in block
    assert 'addEventListener("pointermove", moveSourceDrawerResize)' in block
    assert 'addEventListener("pointerup", endSourceDrawerResize)' in block
    assert 'addEventListener("dblclick", resetSourceDrawerWidth)' in block
    assert "resizeSourceDrawerByKeyboard" in block
    assert 'event.key !== "ArrowLeft"' in block and '"ArrowRight"' in block
    assert "localStorage.setItem(SOURCE_DRAWER_WIDTH_KEY" in block


def test_source_drawer_scrolls_horizontally_and_has_fit_toggle() -> None:
    """宽度不够时页面不被裁掉：桌面宽度渲染 + 横向滚动条，另有一键「适应宽度」。"""
    html = _html()
    block = _drawer_block(html)

    assert 'id="source-drawer-scroll"' in html
    assert 'id="source-drawer-stage"' in html
    assert 'id="source-drawer-width-toggle"' in html
    assert ".src-drawer-scroll" in html and "overflow: auto" in html
    assert ".src-drawer-stage { min-width: 1100px" in html
    assert ".src-drawer-stage.fit" in html
    assert "适应宽度" in html and "桌面宽度" in html
    assert "SOURCE_DRAWER_DESKTOP_WIDTH" in block and "1100" in block
    assert "toggleSourceDrawerFit" in block
    assert "sourceDrawerFit" in block
    # kb:// 来源没有网页可预览，滚动容器也要一起隐藏
    assert "if (scroll) scroll.hidden = true" in block


def test_source_links_still_carry_real_href_for_no_js_fallback() -> None:
    """JS 被禁用时链接仍可点（打开新标签）；JS 正常时由抽屉接管。"""
    html = _html()
    for token in (
        "'<a href=\"' + escapeHtml(url) + '\" target=\"_blank\" rel=\"noreferrer\">'",
        "'<a href=\"' + escapeHtml(url) + '\" target=\"_blank\" rel=\"noopener\">'",
    ):
        assert token in html
