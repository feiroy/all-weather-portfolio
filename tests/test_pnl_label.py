"""今日收益：没跑出今天的数，就显示「待更新」，不许拿昨天的顶上（2026-11-19 用户）。

用户先说「过 0 点以后点开不应该还展示昨天的结果，尤其是这份今日收益很容易误导人」，
看到「11/18 收益」这种带日期的改法后又明确一次：

    今天是 11 月 19 号，如果收益还是昨天的，在没有跑出来真正收益之前，
    需要展示当天收益还没有，不能展示昨天的。

所以口径不是「改标签日期」，而是**数据日不是今天就一律 `待更新`** ——
场外净值 21:00 后才公布，白天和 0 点后本来就拿不到今天的收益。昨天的数字在收益日历、
曲线里都还在，只是不许占「今日收益」这一格。

这里守两件事：
- 前端唯一判据 `utils/asof.js::isToday`（本地时区，禁止 toISOString）
- 首页和基金详情都必须用它把数字换成「待更新」，不许直接渲染 `summary.today`
"""
from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB = ROOT / "web" / "src"


def test_export_report_hides_yesterday_pnl():
    """导出报告同理：数据不是今天的，汇总表里写「待更新」，不写一个混算出来的数。"""
    src = (ROOT / "api" / "server.py").read_text(encoding="utf-8")
    assert 'today_ok = summ["asof"]' in src
    assert "待更新 | 待更新" in src


def test_frontend_has_single_today_helper():
    src = (WEB / "utils" / "asof.js").read_text(encoding="utf-8")
    assert "export function isToday" in src
    # 用本地时区拼日期：toISOString 在 UTC+8 的 0 点后会退一天（series.js 踩过）
    code = "\n".join(l for l in src.splitlines() if not l.strip().startswith("//"))
    assert "toISOString" not in code, "别用 toISOString 算今天，UTC+8 下会整体差一天"


def test_home_hides_yesterday_pnl():
    src = (WEB / "views" / "Home.vue").read_text(encoding="utf-8")
    assert "import { isToday }" in src
    assert "const todayPending" in src, "首页要有「今天到底有没有数」这一个判据"
    assert "{{ todayPending ? '待更新' : signed(d.summary.today) }}" in src, \
        "今日收益这一格必须由 todayPending 决定，直接渲染 summary.today 就会把昨天当成今天"
    assert 'v-if="!isToday(d.summary.asof)"' in src, "不是今天时副行要说明净值几点公布"


def test_fund_hides_yesterday_pnl():
    src = (WEB / "views" / "Fund.vue").read_text(encoding="utf-8")
    assert "import { isToday }" in src
    assert "const dayPending" in src
    assert "{{ dayPending ? '待更新' : signed(showDay) }}" in src
    assert "{{ dayPending ? '待更新' : pct(showDayPct) }}" in src
