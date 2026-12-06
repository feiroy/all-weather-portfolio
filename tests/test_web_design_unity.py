"""界面「只许有一份实现」的硬检查（2026-11-19 用户：表格、曲线必须统一）。

背景：收益日历在三个页面各写过一遍 —— 市场 · 基金详情（`Funds.vue`）、收益明细（`Period.vue`）、
账户 · 基金详情（`Fund.vue`）。第三次（`Fund.vue`）不但没复用，还另起了一套
`.grid7 / .pgrid / .pcell` 样式，同一个日历在三处长得不一样。用户当时的话是
「这个表格为啥没和其他页面里用成一个呢……有办法写成单测吗，加进测试流程里，违反就重新实现」。

所以这里不测业务，测**结构**：格子只能由 `components/ReturnCal.vue` 画，曲线只能由
`components/` 里的图表组件画。谁再在 views 里手写一遍，这个文件立刻挂。
"""
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web/src"
VIEWS = WEB / "views"
CAL = WEB / "components/ReturnCal.vue"

# 日历专属的标记：出现在 views 里就说明又手写了一份。
# 不收 `.grid3`：首页那张资产卡的三列 KPI 也叫 grid3，它不是日历，别误伤。
CAL_MARKERS = [
    'class="wk"',                        # 星期行
    'class="grid7"',                     # 7 列网格
    'class="cell big"',                  # 月/年的格子
    "repeat(7,1fr)",                     # 7 列网格的样式
    '"一二三四五六日"',                   # 星期文字
    ".grid7{", ".cell{", ".wk{",           # 格子样式本身
]

# 这两个页面以前就有日历，必须继续走组件（防止「改成别的写法」绕过上面的标记检查）
CAL_PAGES = ["Fund.vue", "Funds.vue", "Period.vue"]


def _views():
    return sorted(VIEWS.glob("*.vue"))


def _read(p):
    return p.read_text(encoding="utf-8")


def test_calendar_component_exists():
    assert CAL.is_file(), "收益日历必须在 web/src/components/ReturnCal.vue 里"
    src = _read(CAL)
    for cls in ['class="wk"', 'class="cell"', "grid.g7"]:
        assert cls in src, f"ReturnCal.vue 里少了日历本体：{cls}"


@pytest.mark.parametrize("bad", CAL_MARKERS)
def test_views_do_not_reimplement_calendar(bad):
    """views 里不许再出现日历的网格/星期/格子样式 —— 用 ReturnCal。"""
    hits = [p.name for p in _views() if bad in _read(p)]
    assert not hits, (
        f"{hits} 里又手写了收益日历（命中 {bad!r}）。"
        "格子只能有 components/ReturnCal.vue 一份：把数据按 "
        "{ key, d | label, v, p, state?, act? } 传进去，格式用 :fmt / :sub-fmt 决定。"
    )


@pytest.mark.parametrize("page", CAL_PAGES)
def test_pages_use_calendar_component(page):
    src = _read(VIEWS / page)
    assert "ReturnCal" in src, f"{page} 展示了收益日历却没引用 ReturnCal.vue"


# ---- 周/月/年格子槽位只能有一份（2026-12-06 用户「又开始另外造页面了」）----
GRID = WEB / "utils/periodGrid.js"


def test_period_slots_single_module():
    """「第 N 周 / N 月 / 某年」这套槽位只许有 utils/periodGrid.js 一份。"""
    assert GRID.is_file(), "期间槽位必须放在 web/src/utils/periodGrid.js"
    src = _read(GRID)
    for fn in ("weekSlots", "monthSlots", "yearSlots"):
        assert f"export const {fn}" in src, f"periodGrid.js 少了 {fn}"


def test_calendar_pages_use_period_slots():
    """三个日历页面的周/月/年格子必须来自 periodGrid.js。

    起因（2026-12-06 用户）：「为啥不能做的类似这个页面的，又开始不遵守规范了，
    又开始另外造页面了」—— 账户基金详情的周/月/年另写了一套「只列有数据的期再倒序」，
    而收益明细早就有一份按整年铺的。谁再在页面里手写 12 个月 / 52 周的循环，这个文件立刻挂。
    """
    assert "periodGrid" in _read(VIEWS / "Fund.vue"), "Fund.vue 的格子槽位要走 periodGrid.js"
    assert "periodGrid" in _read(VIEWS / "Period.vue"), "Period.vue 的格子槽位要走 periodGrid.js"
    assert "periodGrid" in _read(WEB / "utils/fundSeries.js"), "Funds.vue 经 fundSeries 取槽位"
    bad = [p.name for p in _views() if "Array.from({ length: 12" in _read(p)]
    assert not bad, f"{bad} 又自己铺 12 个月了：用 periodGrid.js 的 monthSlots()"


def test_views_do_not_import_echarts():
    """曲线只能由 components 里的图表组件画（LineChart / MultiLine / Heatmap），
    页面直接 import echarts 就是又一份实现。"""
    bad = [p.name for p in _views() if "from 'echarts" in _read(p)]
    assert not bad, f"{bad} 直接引了 echarts；请用 components/ 里的图表组件"


def test_calendar_source_of_truth_is_single_file():
    """全站只有 ReturnCal.vue 能写 7 列网格的 CSS。"""
    hits = [p.name for p in WEB.rglob("*.vue")
            if "repeat(7" in _read(p) and p.name != "ReturnCal.vue"]
    assert not hits, f"{hits} 里还有 7 列网格的样式定义；日历只在 ReturnCal.vue 里实现"


# ---- 横铺行必须在内容列里（2026-11-23 用户「页面都是乱的」） ----
def _wrap_stacks(src):
    """逐行给出「这行开始时还在哪些 .wrap 里」。只看 div 的开合，够定位这种结构问题。"""
    import re
    depth, wraps, out = 0, [], []
    for line in src.splitlines():
        out.append((line, depth, list(wraps)))
        for m in re.finditer(r"<(/?)div\b([^>]*)>", line):
            if m.group(1):
                depth -= 1
                while wraps and depth < wraps[-1]:
                    wraps.pop()
            else:
                depth += 1
                if 'class="wrap"' in m.group(2):
                    wraps.append(depth)
    return out


def test_chips_rows_stay_inside_wrap():
    """横铺的 chip 行必须放在 .wrap 里。

    起因：`Holders.vue` 的基金 chip 行写在 `.wrap` 外面。手机端看不出问题，
    电脑端 1727 宽下它贴着视口左边缘横铺一整屏、右边被窗口裁掉，和居中的
    936 内容列（返回栏、卡片）左边界差 380px —— 用户截图里三处左边界对不上。
    """
    bad = []
    for p in _views():
        for line, _depth, wraps in _wrap_stacks(_read(p)):
            if '<div class="chips' in line and not wraps:
                bad.append(p.name)
                break
    assert not bad, (
        f"{bad} 把 chip 行放在了 .wrap 外面：电脑端会横铺满整屏，和卡片左边界对不上。"
        "挪进 .wrap 里（chip 的 12px 内边距正好对上卡片的 12px 外边距）。"
    )


def test_holders_fund_picker_is_a_select():
    """持有人结构「看哪只」是下拉，不是 chip 行（2026-11-23 用户「不能做成下拉选择框吗」）。

    十几只基金铺成 chip：手机要横滑、电脑换四行，占掉半屏还看不出选中的是哪只。
    退回 chip 就红。
    """
    src = _read(VIEWS / "Holders.vue")
    assert "<select" in src, "持有人结构页的基金选择应该是一个下拉"
    assert 'class="chip' not in src, "持有人结构页又出现了 chip：基金选择只保留下拉"
