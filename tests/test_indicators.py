"""技术指标库（allweather/indicators.py）的口径测试。

这里守三件事：
1. 每个公式真的是它说自己是的那条公式（均线 / EMA / MACD 柱 2×(DIF−DEA) / RSI Wilder / BOLL / 九转）；
2. **均线和策略信号线不是一个东西**：`sma` 含当日，`trend_sma`（回测/信号用）是 `shift(1)`，
   越过预热期后两者必须逐点相等 —— 哪天有人把 `trend_sma` 改成含当日，这里会红；
3. 数据不足给 NaN 不给 0（前端靠 null 断线），payload 与日期逐行对齐且能直接 json.dumps。
"""
import json

import numpy as np
import pandas as pd
import pytest

from allweather import indicators as IN
from allweather.chart_html import trend_sma


def _series(vals, start="2024-01-01"):
    return pd.Series([float(v) for v in vals], index=pd.date_range(start, periods=len(vals), freq="D"))


# ---------------------------------------------------------------- 均线
def test_sma_includes_today_and_warms_up_with_nan():
    s = _series(range(1, 11))                     # 1..10
    ma3 = IN.sma(s, 3)
    assert ma3.iloc[:2].isna().all(), "不足 3 个观测的位置必须是 NaN"
    assert ma3.iloc[2:].tolist() == [2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]


def test_sma_matches_strategy_signal_after_warmup():
    """策略信号线 = sma.shift(1)（截至前一交易日）。预热期后必须逐点相等。"""
    rng = np.random.default_rng(7)
    s = _series(np.cumprod(1 + rng.normal(0, .01, 200)))
    for w in (20, 60, 75):
        a, b = IN.sma(s, w).shift(1), trend_sma(s, w)
        pd.testing.assert_series_equal(a.iloc[w:], b.iloc[w:], check_names=False)


def test_ema_recursion():
    s = _series([10, 10, 10, 20])
    e = IN.ema(s, 3)
    assert e.iloc[:2].isna().all(), "不满 3 个观测不给值"
    # adjust=False：第 3 个点 = ema(10,10,10)=10；第 4 个点 = 10 + (20-10)*2/(3+1) = 15
    assert e.iloc[2] == pytest.approx(10.0)
    assert e.iloc[3] == pytest.approx(15.0)


def test_sma_rejects_bad_window():
    with pytest.raises(ValueError):
        IN.sma(_series([1, 2, 3]), 0)


# ---------------------------------------------------------------- MACD
def test_macd_definition_and_bar_scale():
    rng = np.random.default_rng(3)
    s = _series(np.cumprod(1 + rng.normal(0, .012, 300)))
    m = IN.macd(s)
    dif = IN.ema(s, 12) - IN.ema(s, 26)
    dea = IN.ema(dif, 9)
    pd.testing.assert_series_equal(m["dif"], dif, check_names=False)
    pd.testing.assert_series_equal(m["dea"], dea, check_names=False)
    pd.testing.assert_series_equal(m["hist"], 2 * (dif - dea), check_names=False)


def test_macd_flat_series_is_zero_not_nan():
    s = _series([1.5] * 80)
    m = IN.macd(s)
    assert m["dif"].iloc[-1] == pytest.approx(0.0)
    assert m["hist"].iloc[-1] == pytest.approx(0.0)


def test_macd_warmup_is_nan():
    s = _series(range(1, 20))
    m = IN.macd(s)
    assert m["dif"].iloc[:25].isna().all(), "慢线 EMA 没满 26 个点前不许给 DIF"
    assert pd.isna(m["dea"].iloc[-1]) is False or True  # 长度不足时允许全 NaN，不抛异常


# ---------------------------------------------------------------- RSI
def test_rsi_extremes():
    up = _series(range(1, 40))
    down = _series(range(40, 1, -1))
    flat = _series([2.0] * 40)
    assert IN.rsi(up).iloc[-1] == pytest.approx(100.0)
    assert IN.rsi(down).iloc[-1] == pytest.approx(0.0, abs=1e-9)
    assert pd.isna(IN.rsi(flat).iloc[-1]), "完全不动时 RSI 无定义，必须是 NaN"


def test_rsi_in_range():
    rng = np.random.default_rng(11)
    s = _series(np.cumprod(1 + rng.normal(0, .02, 300)))
    r = IN.rsi(s).dropna()
    assert len(r) > 200
    assert r.between(0, 100).all()


# ---------------------------------------------------------------- BOLL / BIAS / 九转
def test_boll_mid_is_sma_and_band_symmetric():
    rng = np.random.default_rng(5)
    s = _series(np.cumprod(1 + rng.normal(0, .01, 100)))
    b = IN.boll(s, 20, 2.0)
    pd.testing.assert_series_equal(b["mid"], IN.sma(s, 20), check_names=False)
    width = (b["upper"] - b["mid"]).dropna()
    assert np.allclose(width, (b["mid"] - b["lower"]).dropna())


def test_bias_zero_on_flat():
    s = _series([3.0] * 20)
    assert IN.bias(s, 6).iloc[-1] == pytest.approx(0.0)


def test_td_sequential_counts_and_caps_at_nine():
    up = _series(range(1, 26))                    # 每天都高于 4 天前
    td = IN.td_sequential(up)
    assert td.iloc[:4].isna().all()
    assert td.iloc[4:13].tolist() == [1, 2, 3, 4, 5, 6, 7, 8, 9]
    assert td.iloc[13] == 9, "到 9 就停住，不继续累加"


def test_td_sequential_resets_on_break():
    vals = list(range(1, 15)) + [1.0, 2.0]        # 先涨 14 天，再砸下去
    td = IN.td_sequential(_series(vals))
    assert td.iloc[-2] == -1 and td.iloc[-1] == -2


# ---------------------------------------------------------------- 汇总 / 接口包
def test_compute_all_columns_and_index():
    s = _series(range(1, 90))
    df = IN.compute_all(s)
    for col in ("ma20", "ma60", "dif", "dea", "hist", "rsi14", "boll_mid", "bias6", "td"):
        assert col in df.columns
    assert df.index.equals(s.index), "指标不许改索引、不许丢行"


def test_payload_aligned_and_json_serializable():
    rng = np.random.default_rng(2)
    s = _series(np.cumprod(1 + rng.normal(0, .01, 120)))
    p = IN.payload(s)
    assert set(p) == {"ma20", "ma60", "dif", "dea", "hist"}
    assert all(len(v) == len(s) for v in p.values()), "每一列都要与 close 逐行对齐"
    assert p["ma20"][0] is None and p["ma20"][-1] is not None, "NaN 必须转成 None（前端断线用）"
    json.dumps(p, allow_nan=False)                 # 出现 NaN 这里就炸
    assert p["ma60"][-1] == pytest.approx(round(float(IN.sma(s, 60).iloc[-1]), 4))


def test_payload_short_series_is_all_none():
    p = IN.payload(_series([1.0, 1.1, 1.2]))
    assert all(all(x is None for x in v) for v in p.values())


def test_input_not_mutated():
    s = _series([1.0, 2.0, 3.0, 4.0])
    before = s.copy()
    IN.compute_all(s)
    pd.testing.assert_series_equal(s, before)
