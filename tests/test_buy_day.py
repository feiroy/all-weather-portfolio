"""买入当天的两条口径（2026-12-01 起，起因是与东方财富对账差 95 / 182 元）。

1. **场外份额必须按成交日公布的净值算**。11/16 买入时那天的净值 21:00 才出，记账页
   只能拿到 ffill 出来的 11/13 旧值（161119 1.8157、007467 1.6528），份额从此永久偏：
   161119 少 52 份（少赚 95）、007467 多 110 份（把 −163.50 的亏损算成了 +18.99）。
   规则：金额不动，份额 = 金额 / 成交日净值；那天净值还没出就先用记录值，出来再纠正。

2. **场外建仓当天不算涨跌**：成交价就是当日净值（T 日净值），当天收益 = −手续费。

3. **场内建仓当天照样算涨跌**（2026-12-02 用户：「场内买的时候是当天的市价，当天就有
   收益，不要改错了」）：ETF 按盘中市价成交，当天收盘价与成交价的差就是真实盈亏。
   第 2 条只适用于场外 —— 早先把两条一起套到场内，建仓日的市价波动被吞掉了。
"""
import pandas as pd
import pytest

from allweather import holdings as HG
from allweather.portfolio import Portfolio


def _f(code, otc=True):
    return {"code": code, "name": code, "unit": "份额" if otc else "股", "lot": 1 if otc else 100}


def _acct(slot, code, otc, trades):
    return {"name": "t", "kind": "模拟", "capital": 0, "created": "2026-11-01",
            "trades": trades, "holdings": {slot: {"on": True, "funds": [_f(code, otc)]}}}


def _buy(day, code, shares, nav, fee=0.0):
    return {"date": str(day)[:10], "side": "买入", "slot": "credit", "code": code,
            "shares": shares, "nav": nav, "fee": fee}


def _navs(code):
    s = HG.nav_series(code).dropna()
    if len(s) < 6:
        pytest.skip(f"{code} 没有足够净值数据")
    return s


def test_otc_buy_uses_t_day_nav():
    """登记时用了上一交易日的旧净值 → 份额自动按成交日净值重算，金额不变。"""
    nav = _navs("161119")
    d = nav.index[-4]
    prev = float(nav[nav.index < d].iloc[-1])
    real = float(nav.loc[d])
    amt, fee = 10_000.0, 49.11
    sh = round(amt / prev, 4)          # 记账页当时能拿到的只有 prev
    P = Portfolio(_acct("credit", "161119", True,
                        [_buy(d, "161119", sh, prev, fee)]), {"credit": 1.0})
    assert P.pos["161119"] == pytest.approx(amt / real, rel=1e-6)
    # 含费成本不变：还是这笔钱摊到新份额上
    assert P.cost["161119"] == pytest.approx((amt + fee) / (amt / real), rel=1e-6)
    # 净额守恒：份额 × 净值 = 原金额（只是换了净值，没有凭空多钱）
    assert sh * prev == pytest.approx(P.pos["161119"] * real, rel=1e-6)


def test_otc_buy_day_has_no_pnl_except_fee():
    nav = _navs("161119")
    d = nav.index[-4]
    real = float(nav.loc[d])
    amt, fee = 10_000.0, 49.11
    P = Portfolio(_acct("credit", "161119", True,
                        [_buy(d, "161119", round(amt / real, 4), real, fee)]), {"credit": 1.0})
    pnl = P.by_day[d]["161119"][0]
    assert pnl == pytest.approx(-fee, abs=0.01), "建仓当天只承担手续费，不承担涨跌"


def test_etf_buy_day_counts_same_day_move():
    """场内按当天市价成交：收盘价 − 成交价 就是建仓当天的收益（2026-12-02 用户）。"""
    px = HG.price_series("511130").dropna()
    if len(px) < 6:
        pytest.skip("511130 没有收盘价")
    d = px.index[-4]
    close = float(px.loc[d])
    buy_px = close * 0.98                 # 盘中买在收盘价下方，当天就该有这笔涨
    fee = 22.0
    P = Portfolio(_acct("bond_30y", "511130", False,
                        [_buy(d, "511130", 200.0, buy_px, fee)]), {"bond_30y": 1.0})
    assert P.by_day[d]["511130"][0] == pytest.approx(200.0 * (close - buy_px) - fee, abs=0.05)
    # 第二天起按昨收算，不重复计算建仓那天的差价
    d2 = px.index[px.index.get_loc(d) + 1]
    assert P.by_day[d2]["511130"][0] == pytest.approx(200.0 * (float(px.loc[d2]) - close), abs=0.05)


def test_etf_add_on_marked_to_market():
    """场内加仓：新老份额当天都按收盘价估值（新份额从成交价起算，老份额从昨收起算）。"""
    px = HG.price_series("511130").dropna()
    if len(px) < 8:
        pytest.skip("511130 没有收盘价")
    d0, d1 = px.index[-6], px.index[-4]
    p0, p1 = float(px.loc[d0]), float(px.loc[d1])
    prev_close = float(px[px.index < d1].iloc[-1])       # 加仓前一天的收盘（老份额的基准）
    fee = 22.0
    P = Portfolio(_acct("bond_30y", "511130", False,
                        [_buy(d0, "511130", 100.0, p0, 0.0),
                         _buy(d1, "511130", 100.0, p0, fee)]), {"bond_30y": 1.0})
    assert P.by_day[d1]["511130"][0] == pytest.approx(
        100.0 * (p1 - prev_close) + 100.0 * (p1 - p0) - fee, abs=0.05)
