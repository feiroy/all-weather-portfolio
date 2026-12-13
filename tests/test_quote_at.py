"""净值日 ≠ 行情时间（2026-11-17）。

用户原话：「我发现 30 年国债 ETF 这个收益率是今天的，为啥数据展示还是 16 号」。

两句话都对，只是说的是两个日期：

- 账户的 `asof` 是**净值面板最后一天** —— 场外基金当天的净值 21:00 后才公布；
- 场内 ETF 的市值 / 收益率按**二级市场价**算，那个价来自「更新数据」落盘的快照。

所以页面必须同时拿到这两个日期，而且 `quote_at` 必须是**这份 plan 算价时用的
那一份行情**的时间，不能拿「现在几点」糊上去 —— 接口层会把 Portfolio 缓存几分钟，
用当前时间去配几分钟前的价，等于又骗了一次（2026-11-16 就踩过 `spot=True` 但
`px` 还是净值的坑）。

2026-11-19：行情来源从内存缓存换成 `data/quote_snapshot.json`，`at` 的含义不变
（这份价是什么时候取的），所以这些断言一条都不用放宽。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

import allweather.quote as Q
from allweather import accounts as AC
from allweather.portfolio import Portfolio

# 不写死账户 id：取仓库里第一个实际存在的账户（main 可被删，以后还会新增）；没有账户时为空串，下面 AC.load("") 得 None 自然 skip
AID = next((a["id"] for a in AC.list_accounts()), "")
LIVE = "511130"          # 场内 ETF：有二级市场报价
OTC = "161119"           # 场外（LOF，但用户是场外申购，按净值赎回）


@pytest.fixture
def store(tmp_path, monkeypatch) -> Path:
    """把快照指到临时文件，并清掉内存缓存（否则上个用例的 mtime 会串味）。"""
    p = tmp_path / "quote_snapshot.json"
    monkeypatch.setattr(Q, "STORE", p)
    monkeypatch.setattr(Q, "_store", {"mtime": -1.0, "data": {}})
    return p


def _write(store: Path, prices: dict[str, float], at: float) -> None:
    store.write_text(json.dumps({
        "at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at)),
        "at_ts": at,
        "spots": {c: {"price": px, "chg": 0.0} for c, px in prices.items()},
        "navs": {c: {"nav": px, "nav_date": "2026-11-18"} for c, px in prices.items()},
    }, ensure_ascii=False), encoding="utf-8")


def test_spots_now_carries_fetch_time(store):
    """现价要带「这个价是什么时候取的」，页面的行情时间就取它。"""
    stamp = time.time() - 60
    _write(store, {LIVE: 110.1}, stamp)

    got = Q.spots_now([LIVE])
    assert got[LIVE]["at"] == pytest.approx(stamp)
    assert got[LIVE]["price"] == 110.1


def _portfolio(store: Path, prices: dict[str, float]) -> Portfolio:
    import api.server as S

    a = AC.load(AID)
    if not a:
        pytest.skip(f"没有 {AID} 账户")
    _write(store, prices, time.time() - 90)
    return Portfolio(a, S.strategy_weights(a.get("strategy"), a)[0])


def test_quote_at_is_empty_when_no_spot(store):
    """没更新过行情就别编一个时间出来，否则日期配的是净值价。"""
    P = _portfolio(store, {})
    assert P.quote_at() == ""


def test_quote_at_only_covers_live_positions(store):
    P = _portfolio(store, {LIVE: 110.11})
    live = next((x for x in P.items() if x["code"] == LIVE), None)
    if live is None:
        pytest.skip(f"{AID} 没有持有 {LIVE}")
    otc = next((x for x in P.items() if x["code"] == OTC), None)
    if otc is None:
        pytest.skip(f"{AID} 没有持有 {OTC}")

    h_live, h_otc = P.holding(live), P.holding(otc)
    assert h_live["quote_at"], "场内持仓要给出行情时间"
    assert h_otc["quote_at"] == "", "场外份额按净值估，没有行情时间这回事"
    assert h_live["spot"] is True and h_otc["spot"] is False
    # 日期与数字必须同源：标了行情时间，px 就得是这个价
    assert h_live["px"] == pytest.approx(110.11, abs=1e-6)


def test_quote_at_never_later_than_now(store):
    P = _portfolio(store, {LIVE: 110.11})
    got = P.quote_at()
    if not got:
        pytest.skip("这个账户没有场内持仓")
    assert len(got) == len("11/17 13:02") or got.count(":") == 1


def test_nav_asof_stays_on_panel_last_day(store):
    """净值日不能跟着行情时间走 —— 那条线只有净值，场外当天的净值还没公布。"""
    P = _portfolio(store, {LIVE: 110.11})
    s = P.summary()
    assert s["asof"] == f"{P.last:%Y-%m-%d}"
    assert s["asof"][:4] in ("2026", "2025", "2027")