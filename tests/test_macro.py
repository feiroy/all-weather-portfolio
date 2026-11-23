"""宏观政策状态：派生列算得对、页面没数据时不炸且不联网。

2026-11-23 第一次跑就踩了一个坑：akshare 的社融接口返回 `datetime64[us]`，
M1/M2 是 `datetime64[ns]`，join 时精度不同对不上，**社融整列变成 NaN 但四个源都报成功**。
所以这里除了业务口径，还单独守一条索引精度。
"""
from __future__ import annotations

import pandas as pd

from allweather import macro as M


def test_month_end_parses_two_formats_and_rejects_junk():
    assert M._month_end("2026年04月") == pd.Timestamp("2026-04-30")
    assert M._month_end("202604") == pd.Timestamp("2026-04-30")
    assert M._month_end("2026年13月") is None
    assert M._month_end("合计") is None
    assert M._month_end(None) is None


def test_derive_computes_m1m2_real_rate_and_credit_impulse():
    idx = pd.date_range("2024-01-31", periods=13, freq="ME")
    df = pd.DataFrame({
        "m2_yoy": [8.0] * 13,
        "m1_yoy": [5.0] * 13,
        "cpi_yoy": [1.0] * 13,
        "rate_1y": [3.0] * 13,
        "shrzgm_yoy": [10.0] * 12 + [12.0],
    }, index=idx)
    out = M._derive(df)
    assert list(out.columns) == M.COLS
    assert (out["m1m2"] == -3.0).all(), "剪刀差 = M1 − M2"
    assert (out["real_rate"] == 2.0).all(), "实际利率 = 1Y 利率 − CPI"
    # 信用脉冲是 12 个月变化：第 13 个月 12.0 − 第 1 个月 10.0
    assert abs(out["credit_imp"].iloc[-1] - 2.0) < 1e-9


def test_derive_fills_missing_source_columns():
    """某一路没抓到（列不存在）也要能算，派生列给 NaN 而不是 KeyError。"""
    idx = pd.date_range("2025-01-31", periods=3, freq="ME")
    out = M._derive(pd.DataFrame({"m2_yoy": [8.0, 8.1, 8.2]}, index=idx))
    assert out["m1m2"].isna().all()
    assert out["credit_imp"].isna().all()


def test_norm_index_unifies_datetime_unit():
    a = pd.DataFrame({"x": [1.0]}, index=pd.DatetimeIndex(["2026-04-30"]).astype("datetime64[us]"))
    b = pd.DataFrame({"y": [2.0]}, index=pd.DatetimeIndex(["2026-04-30"]))
    j = M._norm_index(a).join(M._norm_index(b))
    assert len(j) == 1 and j.iloc[0]["y"] == 2.0, "精度不统一时 join 会对不上，整列变 NaN"


def _write(path, n=60):
    """前 30 个月宽货币 + 紧信用，后 30 个月紧货币 + 宽信用（中位切分下正好四格各占一半的两格）。"""
    idx = pd.date_range("2020-01-31", periods=n, freq="ME")
    half = n // 2
    df = pd.DataFrame({
        "m2_yoy": 8.0,
        "m1_yoy": 6.0,
        "cpi_yoy": 1.0,
        "rate_1y": [2.0] * half + [5.0] * half,
        "shrzgm_yoy": [8.0] * half + [12.0] * half,
    }, index=idx)
    df.index.name = "date"
    M._derive(df).round(4).to_csv(path, encoding="utf-8-sig")


def test_state_picks_current_quadrant(tmp_path, monkeypatch):
    p = tmp_path / "policy.csv"
    _write(p)
    monkeypatch.setattr(M, "POLICY_CSV", p)

    s = M.state()
    assert s["empty"] is False
    assert s["now"]["label"] == "紧货币 + 宽信用", "最后一个月实际利率高、社融同比高"
    assert s["now"]["money"] == "紧" and s["now"]["credit"] == "宽"

    quads = {q["label"]: q for q in s["quads"]}
    assert len(quads) == 4, "四格必须都在（没有样本的格子 n=0，不能省）"
    assert quads["宽货币 + 紧信用"]["n"] == 30
    assert quads["紧货币 + 宽信用"]["n"] == 30
    assert quads["宽货币 + 宽信用"]["n"] == 0
    assert quads["宽货币 + 宽信用"]["fwd12"] is None, "没有样本不给收益，不能显示 0"
    assert sum(q["n"] for q in s["quads"]) == 60
    assert sum(1 for q in s["quads"] if q["now"]) == 1


def test_state_empty_without_file(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "POLICY_CSV", tmp_path / "missing.csv")
    s = M.state()
    assert s["empty"] is True and s["rows"] == [] and s["now"] is None


def test_pct_needs_enough_history():
    assert M._pct(pd.Series([1.0, 2.0, 3.0])) is None, "不足 12 个月不给分位"
    s = pd.Series(list(range(20)))
    assert M._pct(s) == 95, "最新值在 20 个点里排第 20 高 → 95%"


def test_rows_skip_months_without_statistics(tmp_path, monkeypatch):
    """利率是日频折出来的，可能先出一个「只有利率」的月份，不能让它当 asof。"""
    p = tmp_path / "policy.csv"
    _write(p)
    df = pd.read_csv(p, index_col=0, parse_dates=True)
    df.loc[pd.Timestamp("2026-06-30")] = [None, None, None, 3.0, None, None, None, None]
    df.index.name = "date"
    df.to_csv(p, encoding="utf-8-sig")
    monkeypatch.setattr(M, "POLICY_CSV", p)

    s = M.state()
    assert s["asof"] == "2024-12-31", "只有利率的月份不算数"
    assert all(r["m1m2"] is not None or r["shrzgm"] is not None for r in s["rows"])
