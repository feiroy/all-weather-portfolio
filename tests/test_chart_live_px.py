"""市价走势图不能少今天那一点（2026-11-18 用户：「图怎么没画出来」）。

头上「场内市价 110.65（11/18 21:05）」已经显示了，市价走势却停在 11/17 —— 折线到
11/17 就断了，右端空一格。原因和「待更新」同源：图的序列直接读 `data/price_*.csv`，
而这份 CSV 由行情任务批量写，比实时行情晚一步。

`Portfolio.price_series_live()` 把当天的实时价接在后面（CSV 已有就不重复加）。
"""
from __future__ import annotations

import asyncio
import json
import re
import time

import pandas as pd
import pytest

from allweather import accounts as AC
from allweather import holdings as HG

# 不写死账户 id：取仓库里第一个实际存在的账户（main 可被删，以后还会新增）；没有账户时为空串，下面 AC.load("") 得 None 自然 skip
AID = next((a["id"] for a in AC.list_accounts()), "")
ETF = "511130"          # 30 年国债 ETF，场内
OTC = "007467"          # 场外，没有市价序列


def _portfolio():
    import api.server as S

    if not AC.load(AID):
        pytest.skip(f"没有 {AID} 账户")
    if not len(HG.price_series(ETF)):
        pytest.skip(f"{ETF} 没有收盘价序列")
    return S._portfolio(AID)[0]


def _pin_spot(P, spot: dict) -> None:
    """塞一份行情进去，并顶住 2 秒节流，防止马上被真行情覆盖。"""
    P._spot = spot
    P._spot_at = time.time()


def _quote_at(day: pd.Timestamp, price: float) -> dict:
    return {ETF: {"price": price, "chg": 0.0034, "at": day.timestamp() + 21 * 3600}}


def test_live_price_appended_when_csv_is_behind():
    """CSV 停在昨天、今天有实时价 → 序列补上今天这一点。"""
    P, base = _portfolio(), HG.price_series(ETF)
    day = base.index[-1] + pd.Timedelta(days=1)
    _pin_spot(P, _quote_at(day, 110.65))
    s = P.price_series_live(ETF)
    assert s.index[-1] == day, f"最后一个点应该是 {day:%Y/%m/%d}"
    assert float(s.iloc[-1]) == pytest.approx(110.65)
    assert len(s) == len(base) + 1


def test_no_duplicate_when_csv_already_has_today():
    """CSV 已经有今天了 → 不能再加一个同一天的点。"""
    P, base = _portfolio(), HG.price_series(ETF)
    last = base.index[-1]
    _pin_spot(P, _quote_at(last, 110.65))
    s = P.price_series_live(ETF)
    assert len(s) == len(base)
    assert s.index[-1] == last


def test_stale_quote_is_ignored():
    """行情是昨天的 → 不是今天的价，不接。"""
    P, base = _portfolio(), HG.price_series(ETF)
    _pin_spot(P, {ETF: {"price": 110.65, "chg": 0.0,
                        "at": base.index[-1].timestamp() - 86400}})
    assert len(P.price_series_live(ETF)) == len(base)


def test_otc_has_no_price_series():
    """场外没有二级市场价，别给它编一条。"""
    P = _portfolio()
    base = HG.price_series(OTC)
    _pin_spot(P, {OTC: {"price": 1.0, "chg": 0.0, "at": P.last.timestamp() + 21 * 3600}})
    assert len(P.price_series_live(OTC)) == len(base)


def test_chart_html_contains_today():
    """接口出的 HTML 里必须有点：头上显示的价格和图上最后一个点得是同一根。"""
    from api import server as S

    P, base = _portfolio(), HG.price_series(ETF)
    # 「今天」不能死写成末行+1：收盘补完数据后末行就是今天，+1 成了未来点，
    # 图表按规矩裁掉未来点，这条用例每晚必挂。取 min(末行+1, 今天) 才是真今天。
    today = pd.Timestamp.now().normalize()
    day = min(base.index[-1] + pd.Timedelta(days=1), today)
    _pin_spot(P, _quote_at(day, 110.65))

    class _Req:
        path_params = {"aid": AID, "code": ETF}
        query_params = {"view": "price"}

    orig = S._portfolio
    S._portfolio = lambda aid: (P, AC.load(AID))
    try:
        resp = asyncio.run(S.holding_chart(_Req()))
    finally:
        S._portfolio = orig

    html = resp.body.decode()
    assert f"{day:%Y/%m/%d}" in html, "图里没有今天这一点"
    if day > base.index[-1]:
        # CSV 还差今天时，图上最后一点必须是接上去的实时价。
        # CSV 已经有今天（收盘后补完数据）时，按设计不重复加点，这时的价来自 CSV，
        # 校验 110.65 没有意义 —— 那是 test_no_duplicate_when_csv_already_has_today 的事。
        assert "110.65" in html


# ------------------------------------------------------------------ 策略均线叠加

def _account(strategy, code="006131", slot="hs300"):
    return {"strategy": strategy,
            "holdings": {slot: {"on": True, "funds": [{"code": code, "share": 1.0}]}}}


def test_trend_window_comes_from_builtin_strategy_definition():
    from allweather.pipeline import holding_trend_window

    assert holding_trend_window(_account("B-RP"), "006131") == 30
    assert holding_trend_window(_account("B-Con"), "006131") == 0
    assert holding_trend_window(_account("V3c"), "006131") == 0
    assert holding_trend_window(_account("B-Con", "159980", "nonferr"), "159980") == 75
    assert holding_trend_window(_account("B-Con", "501018", "wti"), "501018") == 75
    assert holding_trend_window(_account("B-Con", "518850", "gold"), "518850") == 0


def test_every_selected_fund_has_an_indicator_but_reference_sma_is_not_a_signal():
    from allweather.pipeline import holding_indicator

    assert holding_indicator(_account("B-RP"), "006131") == {
        "window": 30, "label": "SMA30", "signal": True}
    assert holding_indicator(_account("B-Con"), "006131") == {
        "window": 30, "label": "SMA30", "signal": False}
    assert holding_indicator(_account("B-Con", "511130", "bond_30y"), "511130") == {
        "window": 30, "label": "SMA30", "signal": False}
    assert holding_indicator(_account("B-Con", "501018", "wti"), "501018") == {
        "window": 75, "label": "SMA75", "signal": True}


def test_trend_window_supports_custom_asset_key_and_fund_code(monkeypatch):
    from allweather.pipeline import holding_trend_window

    rec = {"funds": [{"key": "006131", "code": "006131"},
                     {"key": "us_sp500", "code": "513500"}],
           "trend_map": {"006131": 30, "us_sp500": 75}}
    monkeypatch.setattr("allweather.strategies.get", lambda _sid: rec)
    assert holding_trend_window(_account("custom:test"), "006131") == 30
    assert holding_trend_window(_account("custom:test", "513500", "us_sp500"), "513500") == 75
    assert holding_trend_window(_account("custom:test", "511130", "bond_30y"), "511130") == 0


def test_sma_excludes_current_day_and_month_view_keeps_daily_window():
    from allweather.chart_html import trend_chart_data, trend_sma

    s = pd.Series([1., 2., 3., 4.], index=pd.bdate_range("2026-01-01", periods=4))
    ma = trend_sma(s, 3)
    assert pd.isna(ma.iloc[0])
    assert ma.iloc[1:].tolist() == [1., 1.5, 2.]  # 当天 4.0 不进自己的比较基准

    long = pd.Series(range(1, 121), index=pd.bdate_range("2026-01-01", periods=120), dtype=float)
    ma = trend_sma(long, 30)
    hist = trend_chart_data(long, indicator=ma, indicator_label="SMA30")
    # 月线每个点必须等于同一真实交易日的日线 SMA30，而不是对月度价格 rolling(30)。
    for i, day in enumerate(hist["月"]["dates"]):
        j = hist["日"]["dates"].index(day)
        assert hist["月"]["indicator"]["values"][i] == hist["日"]["indicator"]["values"][j]
    assert hist["日"]["indicator"]["values"][-1] == long.iloc[-31:-1].mean()


def _chart_payload(html):
    match = re.search(r"const D = (\{.*?\});", html, re.S)
    assert match, "图表缺少 JSON 数据"
    return json.loads(match.group(1))


def test_real_custom_holding_chart_draws_sma_for_every_selected_fund():
    """模拟账户 8 只启用基金逐只画线；没配趋势过滤的债券也用 SMA30 作参考。"""
    from api import server as S

    P = _portfolio()
    expected = {
        "006131": "SMA30", "513500": "SMA75", "161119": "SMA30",
        "511130": "SMA30", "000217": "SMA75", "159980": "SMA75",
        "159981": "SMA75", "007467": "SMA200",
    }

    class _Req:
        def __init__(self, code):
            self.path_params = {"aid": AID, "code": code}
            self.query_params = {"view": "trade"}

    orig = S._portfolio
    S._portfolio = lambda aid: (P, AC.load(AID))
    try:
        charts = {code: asyncio.run(S.holding_chart(_Req(code))).body.decode()
                  for code in expected}
    finally:
        S._portfolio = orig

    for code, label in expected.items():
        payload = _chart_payload(charts[code])
        assert payload["histories"]["日"]["indicator"]["label"] == label, code
        assert "data-indicator-line" in charts[code], code
        assert "data-indicator-index" in charts[code], code
        assert "较均线" in charts[code], code


def test_real_account_holding_chart_draws_sma_for_every_selected_fund(any_account):
    """任何真实账户：每只「持仓份额 > 0」的选基基金都要有均线标签，且详情图能画出来。

    原来写死 main 的 15 只和它们的均线天数（2026-11 那次实盘）。main 是可以被删掉的，
    以后还会新增账户，所以改成数据驱动：条数和窗口都从账户自己推出来，不再断言具体数字。
    """
    from api import server as S
    from allweather.pipeline import holding_indicator

    aid, account = any_account
    expected = {
        str(f["code"]): holding_indicator(account, str(f["code"]))["label"]
        for rec in (account.get("holdings") or {}).values() if rec.get("on")
        for f in rec.get("funds") or [] if float(f.get("share") or 0) > 0
    }
    if not expected:
        pytest.skip(f"账户 {aid} 没有已开启且份额 > 0 的选基基金")
    assert all(v and v.startswith("SMA") for v in expected.values()), expected

    P = S._portfolio(aid)[0]

    class _Req:
        def __init__(self, code):
            self.path_params = {"aid": aid, "code": code}
            self.query_params = {"view": "trade"}

    orig = S._portfolio
    S._portfolio = lambda _aid: (P, account)
    try:
        charts = {code: asyncio.run(S.holding_chart(_Req(code))).body.decode()
                  for code in expected}
    finally:
        S._portfolio = orig

    for code, label in expected.items():
        payload = _chart_payload(charts[code])
        assert payload["histories"]["日"]["indicator"]["label"] == label, code
        assert "data-indicator-line" in charts[code], code
        assert "data-indicator-index" in charts[code], code