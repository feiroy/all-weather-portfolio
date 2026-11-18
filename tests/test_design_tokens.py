"""颜色 token 的三条硬约束（2026-11-19）。

背景：规则早就写在 `CLAUDE.md`「颜色：一律 :root token，涨 --red #C52828 / 跌 --green #16703B」，
但实际状态是：

- `style.css` 的 `--up/--down` 是 `#E23B3B / #16A34A`
- `utils/chartTheme.js` 和 `allweather/chart_html.py` 是 `#C52828 / #16703B`
- 文档里的 token 名 `--red / --green` **在代码里根本不存在**

结果是基金详情页上半部分的字和下半部分的曲线是两个红，共存了很久没人发现。
所以这里不测业务，测三件可量化的事：同值、不许散落、不许引用不存在的变量。
"""
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "web" / "src"
STYLE = SRC / "style.css"
THEME = SRC / "utils" / "chartTheme.js"

# 涨跌 / 危险 / 稳健 这几个色值的唯一允许出处
BANNED = {"#C52828", "#16703B", "#E23B3B", "#16A34A"}
ALLOWED_FILES = {STYLE.resolve(), THEME.resolve()}


def _sources():
    return [p for p in SRC.rglob("*") if p.suffix in {".vue", ".css", ".js"}]


def _hexes(text):
    return {m.group(0).upper() for m in re.finditer(r"#[0-9A-Fa-f]{6}", text)}


def _token(name):
    m = re.search(rf"{name}\s*:\s*(#[0-9A-Fa-f]{{6}})", STYLE.read_text(encoding="utf-8"))
    assert m, f"style.css :root 里找不到 {name}"
    return m.group(1).upper()


def _chart(name):
    m = re.search(rf"\b{name}\s*:\s*'(#[0-9A-Fa-f]{{6}})'", THEME.read_text(encoding="utf-8"))
    assert m, f"chartTheme.js CHART 里找不到 {name}"
    return m.group(1).upper()


def test_up_down_same_value_everywhere():
    """CSS 的 --up/--down 与图表 CHART.up/down 必须同值。"""
    assert _token("--up") == _chart("up")
    assert _token("--down") == _chart("down")


def test_chart_html_py_agrees():
    """Python 侧 iframe 图表（chart_html.py）也要同值 —— 三处必须一套。"""
    py = (SRC.parent.parent / "allweather" / "chart_html.py").read_text(encoding="utf-8")
    up, down = _token("--up"), _token("--down")
    assert up in py.upper(), f"chart_html.py 里没有 {up}"
    assert down in py.upper(), f"chart_html.py 里没有 {down}"


def test_no_hardcoded_brand_colors():
    """除 style.css / chartTheme.js 外，不许出现这几个色值字面量。"""
    bad = []
    for p in _sources():
        if p.resolve() in ALLOWED_FILES:
            continue
        hits = _hexes(p.read_text(encoding="utf-8")) & BANNED
        if hits:
            bad.append(f"{p.relative_to(SRC.parent.parent)}: {sorted(hits)}")
    assert not bad, "改用 var(--up) / var(--down) / var(--danger) / var(--safe) 或 CHART.*：\n" + "\n".join(bad)


@pytest.mark.parametrize("css_var", ["--up", "--down", "--danger", "--safe"])
def test_semantic_tokens_not_empty(css_var):
    """换色只改 style.css 一处：这几个必须有值，且 --danger/--safe 是独立语义（可以为同值）。"""
    assert re.fullmatch(r"#[0-9A-F]{6}", _token(css_var))


def test_every_used_var_is_defined():
    """`var(--x)` 用的变量必须存在于 :root，或由组件 `:style` 局部注入。

    挡的是 `--red` 这种「文档写了、代码没有」的名字 —— 浏览器不会报错，只会静默失效。
    """
    css = STYLE.read_text(encoding="utf-8")
    root = re.search(r":root\{(.*?)\}", css, re.S)
    assert root, "style.css 里没有 :root 块"
    defined = set(re.findall(r"(--[\w-]+)\s*:", root.group(1)))

    used, local = set(), set()
    for p in _sources():
        text = p.read_text(encoding="utf-8")
        used |= set(re.findall(r"var\((--[\w-]+)", text))
        # 组件里 :style="{ '--qi': c }" 这种局部注入
        local |= set(re.findall(r"['\"](--[\w-]+)['\"]\s*:", text)) - defined

    missing = sorted(used - defined - local)
    assert not missing, f"这些变量没有定义：{missing}"
