"""每天推给用户的收益简报：**按账户分段**，各自报今天多少、每只多少、累计多少。

用户 2026-11-19 两次下单：

    workbuddy 每天给我发的消息改成当天的收益，每一个基金的收益和总收益，
    以及累计收益都给推过来，不要说更新了数据
    分账号展示，不要混在一块展示，并且能优化下展示吗，不好看

所以这里守四件事：
- 一个账户一段（`▍账户名 · 策略名`），段内「今日 → 累计 → 明细」，**绝不把两个账户的持仓揉在一起**；
- 涨跌用 ▲ / ▼ / ·（纯文本没有颜色，只能靠箭头）；
- 净值没出就说没出，不许拿昨天的数字顶今天（同一天已纠正过两次）；
- 输出里不许出现「更新 / 快照 / 覆盖」这类运维词。
"""
from __future__ import annotations

import importlib.util
import pathlib
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("aw_brief", ROOT / "scripts" / "brief.py")
BRIEF = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BRIEF)

NOW = pd.Timestamp("2026-11-19 21:50")     # 净值公布之后、播报时刻
TODAY, YDAY = "2026-11-19", "2026-11-18"

ACCTS = [{"id": "main", "name": "我的账户", "strategy": "B-Con"},
         {"id": "sim", "name": "模拟实操", "strategy": "V3c"}]

# hold / hold_pct 是 Portfolio.holding() 给的「这只自己的累计」（市值 − 成本、现价 / 成本 − 1），
# 2026-12-01 用户要求明细里每只都带累计，缺了这两格就只显示「—」。
MAIN_ROWS = [
    {"code": "513500", "name": "标普500ETF", "held": True, "day": 43.45, "day_pct": 0.30, "day_state": "",
     "hold": 120.00, "hold_pct": 1.20},
    {"code": "000961", "name": "沪深300联接", "held": True, "day": 80.00, "day_pct": 0.50, "day_state": "",
     "hold": 336.78, "hold_pct": 3.10},
]
SIM_ROWS = [
    {"code": "511130", "name": "30年国债ETF", "held": True, "day": -12.00, "day_pct": -0.10, "day_state": "",
     "hold": 88.00, "hold_pct": 0.88},
]


def _summ(asof=TODAY, today=123.45, pct=0.11, state="", pending=0, pnl=456.78, pnl_pct=0.42):
    return {"asof": asof, "today": today, "today_pct": pct, "today_state": state,
            "today_pending": pending, "pnl": pnl, "pnl_pct": pnl_pct}


class FakeP:
    def __init__(self, summ, rows):
        self._s, self._rows = summ, rows

    def summary(self):
        return self._s

    def items(self):
        return [{"code": r["code"], "dup": r.get("dup")} for r in self._rows]

    def holding(self, it):
        return next(r for r in self._rows if r["code"] == it["code"])


def _name(aid):
    return next(a["name"] for a in ACCTS if a["id"] == aid)


def _stg(aid):
    return next(a["strategy"] for a in ACCTS if a["id"] == aid)


def build(main=None, sim=None, main_rows=None, sim_rows=None, now=NOW, accts=None) -> str:
    """main/sim 传 summary 覆盖；不传就用默认（两个账户都「今天已出」）。"""
    data = {
        "main": (main or _summ(), MAIN_ROWS if main_rows is None else main_rows),
        "sim": (sim or _summ(today=-12.0, pct=-0.10, pnl=88.0, pnl_pct=0.30),
                SIM_ROWS if sim_rows is None else sim_rows),
    }
    fake = SimpleNamespace(
        _portfolio=lambda aid: (FakeP(*data[aid]), {"name": _name(aid), "strategy": _stg(aid)}),
        _strategy_name=lambda k: {"B-Con": "V3-B 保守增强", "V3c": "V3c 多元"}.get(k, k),
    )
    with patch.object(BRIEF, "AC", SimpleNamespace(list_accounts=lambda: ACCTS if accts is None else accts)), \
         patch.object(BRIEF, "_server", lambda: fake), \
         patch.object(BRIEF, "_reminder_lines", lambda P, aid, scope="": []), \
         patch.object(BRIEF, "reminder_html", lambda P, aid, **kw: ""):
        return BRIEF.build(now)


def section(out: str, name: str) -> str:
    """切出某个账户那一段（到下一个 ▍ 或结尾），用来验证「不混在一起」。"""
    start = out.index(f"▍{name}")
    nxt = out.find("\n\n▍", start)
    return out[start:] if nxt < 0 else out[start:nxt]


class TestPerAccount(unittest.TestCase):
    def test_two_accounts_two_blocks(self):
        out = build()
        self.assertIn("▍我的账户 · V3-B 保守增强", out)
        self.assertIn("▍模拟实操 · V3c 多元", out)
        self.assertEqual(out.count("▍"), 2, "一个账户一段，不能多也不能少")

    def test_holdings_never_mixed(self):
        """核心诉求：A 账户的基金不能出现在 B 账户那段里。"""
        out = build()
        m, s = section(out, "我的账户"), section(out, "模拟实操")
        self.assertIn("沪深300联接", m)
        self.assertIn("标普500ETF", m)
        self.assertNotIn("沪深300联接", s)
        self.assertNotIn("标普500ETF", s)
        self.assertIn("30年国债ETF", s)
        self.assertNotIn("30年国债ETF", m)

    def test_each_block_has_own_totals(self):
        out = build()
        m, s = section(out, "我的账户"), section(out, "模拟实操")
        self.assertIn("今日 +123.45（+0.11%）", m)
        self.assertIn("累计 +456.78（+0.42%）", m)
        self.assertIn("今日 -12.00（-0.10%）", s)
        self.assertIn("累计 +88.00（+0.30%）", s)

    def test_single_account(self):
        out = build(accts=[ACCTS[0]])
        self.assertIn("▍我的账户", out)
        self.assertNotIn("模拟实操", out)

    def test_no_account(self):
        self.assertIn("还没有账户", build(accts=[]))


class TestPending(unittest.TestCase):
    def test_one_account_missing_does_not_affect_other(self):
        out = build(main=_summ(asof=YDAY))
        m, s = section(out, "我的账户"), section(out, "模拟实操")
        self.assertIn("今天的净值还没出来", m)
        self.assertNotIn("今日 +", m)
        self.assertNotIn("沪深300联接", m, "净值没出时连明细都不该给")
        self.assertIn("今日 -12.00", s, "另一个账户不受影响")

    def test_all_missing(self):
        out = build(main=_summ(asof=YDAY), sim=_summ(asof=YDAY))
        self.assertEqual(out.count("今天的净值还没出来"), 2)

    def test_single_fund_pending(self):
        rows = [MAIN_ROWS[0], {**MAIN_ROWS[1], "day": 0.0, "day_state": "待更新"}]
        m = section(build(main_rows=rows), "我的账户")
        self.assertIn("　· 沪深300联接 待公布", m)
        self.assertIn("1 只未出", m)
        self.assertNotIn("沪深300联接 +0.00", m)

    def test_state_pending_but_amount_present_is_shown(self):
        """状态说没出、金额却已算出来（场内实时价跨日）→ 金额计入总数，必须照样展示，
        否则用户把明细加起来会跟「今日」对不上。"""
        rows = [MAIN_ROWS[0], {**MAIN_ROWS[1], "day": -624.45, "day_pct": -0.31, "day_state": "待更新"}]
        m = section(build(main_rows=rows), "我的账户")
        self.assertIn("-624.45", m)
        self.assertNotIn("1 只未出", m)


class TestLayout(unittest.TestCase):
    def test_arrows_and_flat(self):
        rows = [MAIN_ROWS[0], MAIN_ROWS[1],
                {"code": "000005", "name": "信用债", "held": True, "day": 0.0, "day_pct": 0.0, "day_state": ""}]
        m = section(build(main_rows=rows), "我的账户")
        self.assertIn("　▲ 沪深300联接 +80.00（+0.50%）", m)
        self.assertIn("　▲ 标普500ETF +43.45（+0.30%）", m)
        self.assertIn("　· 信用债 +0.00（+0.00%）", m)

    def test_sorted_by_pnl(self):
        m = section(build(), "我的账户")
        self.assertLess(m.index("沪深300联接"), m.index("标普500ETF"))

    def test_dup_and_not_held_skipped(self):
        rows = MAIN_ROWS + [
            {"code": "000961", "name": "沪深300联接", "held": True, "day": 80.0, "day_pct": 0.5,
             "day_state": "", "dup": True},
            {"code": "511130", "name": "30年国债ETF", "held": False, "day": 9.9, "day_pct": 0.9, "day_state": ""},
        ]
        m = section(build(main_rows=rows), "我的账户")
        self.assertEqual(m.count("沪深300联接"), 1, "同一只基金挂两个位置时不能报两遍")
        self.assertNotIn("30年国债ETF", m, "没持有的不报")


class TestWording(unittest.TestCase):
    def test_no_ops_words(self):
        """用户明确「不要说更新了数据」：运维词一个都不许出现。"""
        for out in (build(), build(main=_summ(asof=YDAY))):
            for w in ("更新", "快照", "覆盖", "自动"):
                self.assertNotIn(w, out, f"收益简报里不该出现「{w}」")


if __name__ == "__main__":
    unittest.main()


class TestMail(unittest.TestCase):
    """邮件版（`--mail`）：同一份数据换成 Markdown 表格，账户仍然分开。"""

    def test_mail_has_tables_per_account(self):
        # build_mail 直接调 _server()，复用 build 的假 server
        p_main, p_sim = FakeP(_summ(), MAIN_ROWS), FakeP(_summ(today=-12.0, pct=-0.10), SIM_ROWS)
        fake = SimpleNamespace(
            _portfolio=lambda aid: (p_main if aid == "main" else p_sim,
                                    {"name": _name(aid), "strategy": _stg(aid)}),
            _strategy_name=lambda k: {"B-Con": "V3-B 保守增强", "V3c": "V3c 多元"}.get(k, k),
        )
        with patch.object(BRIEF, "AC", SimpleNamespace(list_accounts=lambda: ACCTS)), \
             patch.object(BRIEF, "_server", lambda: fake), \
         patch.object(BRIEF, "_reminder_lines", lambda P, aid, scope="": []), \
         patch.object(BRIEF, "reminder_html", lambda P, aid, **kw: ""):
            md = BRIEF.build_mail(NOW)
        self.assertIn("# 收益简报 · 2026年11月19日", md)
        self.assertIn("## 我的账户 · V3-B 保守增强", md)
        self.assertIn("## 模拟实操 · V3c 多元", md)
        self.assertIn("| 今日收益 | 累计收益 |", md)
        self.assertIn("| 基金 | 今日 | 累计 |", md)
        self.assertIn("| 沪深300联接 | +80.00（+0.50%） | +336.78（+3.10%） |", md)
        self.assertIn("| 30年国债ETF | -12.00（-0.10%） | +88.00（+0.88%） |", md)

    def test_mail_missing_nav_gives_no_table(self):
        p = FakeP(_summ(asof=YDAY), MAIN_ROWS)
        fake = SimpleNamespace(
            _portfolio=lambda aid: (p, {"name": _name(aid), "strategy": _stg(aid)}),
            _strategy_name=lambda k: k,
        )
        with patch.object(BRIEF, "AC", SimpleNamespace(list_accounts=lambda: ACCTS)), \
             patch.object(BRIEF, "_server", lambda: fake), \
         patch.object(BRIEF, "_reminder_lines", lambda P, aid, scope="": []), \
         patch.object(BRIEF, "reminder_html", lambda P, aid, **kw: ""):
            md = BRIEF.build_mail(NOW)
        self.assertIn("今天的净值还没出来", md)
        self.assertNotIn("| 基金 |", md, "净值没出时不该摆一张全是旧数的表")


def html_of(main=None, main_rows=None, accts=None, now=NOW) -> str:
    """渲染 HTML 版（假 server，和 build() 同一套假数据）。"""
    p_main = FakeP(main or _summ(), MAIN_ROWS if main_rows is None else main_rows)
    p_sim = FakeP(_summ(today=-12.0, pct=-0.10, pnl=88.0, pnl_pct=0.30), SIM_ROWS)
    fake = SimpleNamespace(
        _portfolio=lambda aid: (p_main if aid == "main" else p_sim,
                                {"name": _name(aid), "strategy": _stg(aid)}),
        _strategy_name=lambda k: {"B-Con": "V3-B 保守增强", "V3c": "V3c 多元"}.get(k, k),
    )
    with patch.object(BRIEF, "AC", SimpleNamespace(list_accounts=lambda: ACCTS if accts is None else accts)), \
         patch.object(BRIEF, "_server", lambda: fake), \
         patch.object(BRIEF, "_reminder_lines", lambda P, aid, scope="": []), \
         patch.object(BRIEF, "reminder_html", lambda P, aid, **kw: ""):
        return BRIEF.build_mail_html(now)


class TestMailHtml(unittest.TestCase):
    """HTML 版邮件（2026-11-19 用户：「美化一下邮件排版，好看一些」）。

    排版本身靠人眼看，这里只钉死会在邮件客户端里翻车的几条：
    - 日期按全站规则写 `2026/11/19`；
    - 涨跌是**颜色**（不是箭头），且色值取自同一套 token；
    - 一个账户一张卡，持仓不许串门；
    - 正文里仍然不许出现运维词。
    """

    def test_date_format(self):
        h = html_of()
        self.assertIn("2026/11/19", h)
        self.assertNotIn("2026-11-19", h, "日期用 2026/11/19，不要连字符")
        self.assertNotIn("2026年11月", h)

    def test_one_card_per_account(self):
        h = html_of()
        self.assertEqual(h.count("我的账户"), 1)
        self.assertEqual(h.count("模拟实操"), 1)
        # 我的账户那张卡里不该出现模拟实操的持仓
        first_card = h.split("模拟实操")[0]
        self.assertIn("沪深300联接", first_card)
        self.assertNotIn("30年国债ETF", first_card)

    def test_up_down_use_tokens(self):
        h = html_of()
        self.assertIn(f"color:{BRIEF.UP}", h, "涨要用 --up 那个红")
        self.assertIn(f"color:{BRIEF.DOWN}", h, "跌要用 --down 那个绿")
        self.assertEqual(BRIEF.UP, "#C52828")
        self.assertEqual(BRIEF.DOWN, "#16703B")

    def test_colors_match_style_css(self):
        """brief.py 是这几个色值的第三处落脚点，和 style.css 漂了同一个屏就有两个红。"""
        import re
        css = (ROOT / "web" / "src" / "style.css").read_text(encoding="utf-8")
        up = re.search(r"--up\s*:\s*(#[0-9A-Fa-f]{6})", css).group(1)
        down = re.search(r"--down\s*:\s*(#[0-9A-Fa-f]{6})", css).group(1)
        self.assertEqual(up.upper(), BRIEF.UP)
        self.assertEqual(down.upper(), BRIEF.DOWN)

    def test_pending_fund_row(self):
        rows = [MAIN_ROWS[0], {**MAIN_ROWS[1], "day": 0.0, "day_state": "待更新"}]
        h = html_of(main_rows=rows)
        self.assertIn("待公布", h)
        self.assertIn("1 只未出", h)
        # 今日没出不影响累计：那一只看不到今天的涨跌，但累计照样要给
        row = h.split("沪深300联接")[1].split("</tr>")[0]
        self.assertIn("+336.78", row, "待公布的基金也要显示它自己的累计")

    def test_fund_rows_carry_cumulative(self):
        """2026-12-01 用户：「明细表每只基金加累计」—— 每只都要有累计金额和累计收益率。

        这两个数取 `Portfolio.holding()` 的 hold / hold_pct（页面「持有收益」同一口径），
        不是拿今日去凑；明细里所有基金的累计相加正好等于卡片上的账户累计。
        """
        h = html_of()
        first_card = h.split("模拟实操")[0]
        self.assertIn(">累计</td>", first_card, "明细表要有累计列")
        for name, amt, pct in (("标普500ETF", "+120.00", "+1.20%"),
                               ("沪深300联接", "+336.78", "+3.10%")):
            row = first_card.split(name)[1].split("</tr>")[0]
            self.assertIn(amt, row, f"{name} 的累计金额")
            self.assertIn(pct, row, f"{name} 的累计收益率")
        self.assertEqual(first_card.count("+120.00"), 1, "累计不能重复出现")

    def test_shows_fund_code(self):
        """2026-11-19 用户：「把基金的号码也显示出来」—— 名字下头挂一行小字代码。"""
        h = html_of()
        for code in ("513500", "000961", "511130"):
            self.assertIn(code, h, f"明细里要能看到 {code}")
        # 代码在名字之后、金额之前（同一行的单元格内）
        row = h.split("标普500ETF")[1][:200]
        self.assertIn("513500", row, "代码要挨着那只基金，不能串到别的行")

    def test_both_totals_above_details(self):
        """2026-11-19 最终定稿：「今日是主角，累计是次角，都很重要，都需要放前面」。

        两个总数并排摆在卡片顶部，都要排在明细之前；今日字号大于累计（主次靠字号分）。
        """
        h = html_of()
        first_card = h.split("模拟实操")[0]
        self.assertLess(first_card.index("今日收益"), first_card.index("沪深300联接"))
        self.assertLess(first_card.index("累计收益"), first_card.index("沪深300联接"),
                        "累计也在明细之前")
        # 今日 30px、累计 19px：字号分出主次
        self.assertIn("font-size:30px", first_card, "今日是主角，字号最大")
        self.assertIn("font-size:19px", first_card, "累计是次角，小今日一档")

    def test_big_numbers_do_not_collide(self):
        """2026-11-19 用户：「收益大的时候会不会今日和累计的数字重在一起」。

        实测百万级并排会把累计顶出卡片右边缘（手机上直接看不见），所以按长度缩字号，
        缩到底就改成上下两行；两个数都必须完整出现。
        """
        big = _summ(today=1_234_567.89, pct=12.34, pnl=12_345_678.90, pnl_pct=123.45)
        card = html_of(main=big).split("模拟实操")[0]
        self.assertIn("+1,234,567.89", card)
        self.assertIn("+12,345,678.90", card)
        self.assertIn("累计收益", card)
        self.assertEqual(card.count('valign="top"'), 0, "大额时改上下两行，不能再并排挤")

    def test_fit_totals_scales_then_stacks(self):
        f = BRIEF._fit_totals
        self.assertEqual(f("+123.45", "+456.78"), (30, 19, False), "小额保持 30/19 并排")
        self.assertEqual(f("-1,234.56", "-9,143.98"), (24, 15, False), "中等就缩字号，仍并排")
        st, sp, stack = f("+1,234,567.89", "+12,345,678.90")
        self.assertTrue(stack, "再大就换行，不许缩到看不见")
        for s, size in (("+1,234,567.89", st), ("+12,345,678.90", sp)):
            self.assertLessEqual(BRIEF._text_w(s, size), BRIEF.NARROW,
                                 "换行后每行都得装得进手机宽度")

    def test_small_text_contrast(self):
        """11px 的标签 / 基金代码也得看得清：MUTED 对白底至少 4.5:1。

        2026-11-19 量过：原来的 #9CA3AF 只有 2.54:1，11px 下糊成一片；
        换成 #6B7280 后 4.83:1。以后谁把 MUTED 调浅，这条会红。
        """
        def lum(h):
            h = h.lstrip("#")
            c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            f = lambda v: v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
            return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2])

        ratio = 1.05 / (lum(BRIEF.MUTED) + 0.05)
        self.assertGreaterEqual(ratio, 4.5, f"小字对比度只有 {ratio:.2f}:1")

    def test_narrow_screen_fallback(self):
        """窄屏兜底：≤320 两个总数换上下两行，≤250 再缩字号并把明细摊开。"""
        h = html_of()
        self.assertIn("max-width:320px", h)
        self.assertIn('class="aw-totals"', h)
        self.assertIn("max-width:250px", h)
        self.assertIn('class="aw-funds"', h)
        self.assertIn('class="aw-thead"', h)

    def test_missing_nav_no_detail_table(self):
        h = html_of(main=_summ(asof=YDAY))
        self.assertIn("今天的净值还没出来", h)
        self.assertIn("11/18", h)
        self.assertNotIn("沪深300联接", h, "净值没出时不给明细，免得拿旧数顶今天")

    def test_no_ops_words(self):
        for h in (html_of(), html_of(main=_summ(asof=YDAY))):
            for w in ("更新", "快照", "覆盖", "自动"):
                self.assertNotIn(w, h, f"正文里不该出现「{w}」")

    def test_escapes_special_chars(self):
        rows = [{"code": "1", "name": "A&B<债>", "held": True, "day": 1.0, "day_pct": 0.1, "day_state": ""}]
        h = html_of(main_rows=rows)
        self.assertIn("A&amp;B&lt;债&gt;", h)
        self.assertNotIn("<债>", h)

    def test_no_account(self):
        h = html_of(accts=[])
        self.assertIn("还没有账户", h)


class TestReminder(unittest.TestCase):
    """提醒 / 调仓清单的位置与内容（2026-12-02 用户）。

    「每日邮件需要显示那个调仓通知，类似每月月末那个…提醒和调仓方式需要在每个账户前面显示，
    而不是统一显示在最上面，每月的提醒也需要改一下显示位置的策略」。
    """

    def _html(self, with_rem):
        fake = SimpleNamespace(
            _portfolio=lambda aid: (FakeP(_summ(), MAIN_ROWS if aid == "main" else SIM_ROWS),
                                    {"name": _name(aid), "strategy": _stg(aid)}),
            _strategy_name=lambda k: k,
        )
        with patch.object(BRIEF, "AC", SimpleNamespace(list_accounts=lambda: ACCTS)), \
             patch.object(BRIEF, "_server", lambda: fake), \
             patch.object(BRIEF, "reminder_html",
                          lambda P, aid, **kw: f"<tr><td>REM-{aid}</td></tr>" if aid in with_rem else ""):
            return BRIEF.build_mail_html(NOW)

    def test_inside_each_card_before_totals(self):
        h = self._html({"main", "sim"})
        self.assertEqual(h.count("REM-"), 2, "每个账户各一份，不是整封信开头一张总卡")
        first = h.split("我的账户")[1].split("模拟实操")[0]
        self.assertIn("REM-main", first)
        self.assertLess(first.index("REM-main"), first.index("今日收益"), "提醒要排在收益数字之前")
        second = h.split("模拟实操")[1]
        self.assertIn("REM-sim", second)
        self.assertLess(second.index("REM-sim"), second.index("今日收益"))

    def test_daily_silent_when_nothing(self):
        h = self._html(set())
        self.assertNotIn("REM-", h)
        self.assertNotIn("提醒", h, "每日没有提醒时不占版面")


class _OrderP:
    """只有 plan / items 的假账户：够 _orders_html 和 reminder_html 用。"""
    plan = {"orders": [{"code": "513500", "side": "卖出", "shares": 12600.0,
                        "nav": 2.544, "amount": 32054.4, "liq": True}]}

    def items(self):
        return [{"code": "513500", "otc": False, "f": {"name": "标普500ETF"}}]


class TestRebalanceOrders(unittest.TestCase):
    def test_order_line_has_side_qty_price_amount(self):
        h = "".join(BRIEF._orders_html(_OrderP()))
        for s in ("卖出", "标普500ETF", "513500", "12,600.00 股", "@ 2.544", "32,054.40", "清仓"):
            self.assertIn(s, h)

    def test_reminder_html_action_watch_and_orders(self):
        from allweather import reminders as RM
        rem = {"action": [{"level": "urgent", "text": "需要调仓 1 笔：买入 ¥0、卖出 ¥32,054"}],
               "watch": [{"level": "warn", "text": "「黄金」偏离 5.1 个百分点", "new": False}],
               "diff": {"first": True, "new": [], "gone": [], "moved": []}}
        seen = {}

        def fake_check(P, aid, **kw):
            seen.update(kw)
            return rem

        with patch.object(RM, "check", fake_check):
            h = BRIEF.reminder_html(_OrderP(), "main", scope="day", save_state=False)
        self.assertEqual(seen.get("save_state"), False, "每日简报不许写提醒快照（这封邮件是纯只读的）")
        self.assertIn("需要调仓 1 笔", h)
        self.assertIn("卖出", h)
        self.assertIn("32,054.40", h)
        self.assertIn("「黄金」偏离", h)

    def test_empty_text_only_when_asked(self):
        from allweather import reminders as RM
        rem = {"action": [], "watch": [], "diff": {"first": True, "new": [], "gone": [], "moved": []}}
        with patch.object(RM, "check", lambda P, aid, **kw: rem):
            self.assertEqual(BRIEF.reminder_html(_OrderP(), "main", scope="day"), "")
            h = BRIEF.reminder_html(_OrderP(), "main", scope="month",
                                    empty_text="这一期没有要处理的调仓，也没有指标跨越提醒线。")
        self.assertIn("没有要处理的调仓", h)
