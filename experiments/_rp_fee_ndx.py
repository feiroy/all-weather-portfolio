"""风险平价-模拟（s1794201271532）加纳指：把手续费算准。

为什么单独做这一版
------------------
之前的「+纳指」实验跑在内置策略上，用的是引擎默认费率 1.5bp（万 1.5，场内 ETF 佣金）。
但用户后面要用的是 **data/strategies.json 里的 s1794201271532「V3-B 风险平价-模拟」**：
8 个位置里 4 个场内 ETF、1 个场外 LOF A 类、3 个场外 C 类联接。三类真实费率差几十倍，
同一个 1.5bp 算出来的数字不能直接当结论。

真实费率（akshare fund_fee_em 实查，2026-12）
---------------------------------------------
| 资产 | 载体 | 申购 | 赎回 | 本脚本单边费率 |
|---|---|---|---|---|
| us_sp500 | 513500 场内 QDII | 佣金 1.5bp | 1.5bp | **1.5bp** |
| bond_30y / nonferr / ene | 场内 ETF | 1.5bp | 1.5bp | **1.5bp** |
| ndx（新增） | 513100 场内 | 1.5bp | 1.5bp | **1.5bp** |
| 006131 | 场外 C | 0 | <7天1.5%，≥7天 **0** | **0** |
| 007467 | 场外 C | 0 | <30天0.1%，≥30天 **0** | **0** |
| 000217 | 场外 C | 0 | <30天0.1%，≥30天 **0** | **0** |
| 161119 | 场外 LOF A | 约 8bp（1折 0.08%） | <7天1.5% / 7天~1年 **0.1%** / 1~2年0.05% / ≥2年0 | **9bp** |

C 类的销售服务费（0.2%~0.4%/年）已经含在基金净值里，不另收，所以交易成本真的是 0。
161119 是唯一被赎回费咬住的资产：月度调仓持有期多在 1 年以内 → 每次卖出 10bp。

引擎只支持一个全局 fee_rate（backtest.py:280），无法按资产分别收。因为
成本 = Σ_a |Δw_a| × f_a，而全局费率 F 的成本 = Σ_a |Δw_a| × F，
所以令 F = Σ(|Δw_a|f_a) / Σ|Δw_a|（= 按换手加权的平均费率）即可精确等价。
脚本先把逐资产年换手算出来，再用这个等价费率跑引擎。

数据
----
纳指用 experiments/_intl_data/ndx.csv（腾讯分片，2004 起）× data/usdcny.csv 折人民币，
与项目 us_sp500 的拼接方式一致（指数代理、不含基金管理费），和现有标普位置同口径。

结论（2026-12-06 实测）
----------------------
- 真实费率（中性口径 3.64bp 等价单边）下：基线 CAGR **8.79%**、MDD -3.61%、Sharpe 1.71；
  +纳指 **9.58%**、MDD -4.09%、Sharpe 1.83。**超额 +0.79pp，三档费率下都稳定在 +0.79~+0.80pp**。
- 引擎默认 1.5bp 会报 8.90% / 9.68%，**高估约 11bp/年**（把场外基金也按场内佣金收）。
  差额 0.11pp 只影响绝对值，不影响结论方向。
- 成本 88% 集中在 161119：年换手 1.57x × 9bp ≈ 14.2bp/年，其余七个位置合计不到 2bp。
  但把它换成场内债 ETF 最多只值 +0.13pp/年 —— 远小于纳指的 +0.79pp，别把优化顺序搞反。
- 三档：乐观（161119 持有满 2 年）8.81% / 中性 8.79% / 保守 8.69%，区间宽度 12bp。
- 纳指这一位置本身年换手仅 0.15x、成本 0.2bp/年，费率几乎不侵蚀它的超额。

用法：./myenv/bin/python experiments/_rp_fee_ndx.py
"""

from __future__ import annotations

import copy
import json
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "streamlit_app"))

import pandas as pd  # noqa: E402

from allweather.custom_backtest import build_engine_kwargs, prepare_funds  # noqa: E402
from allweather.data import load_panel  # noqa: E402
from allweather.stats import perf_metrics  # noqa: E402

STRAT_ID = "s1794201271532"

# 单边费率（买、卖各收一次；引擎口径 = Σ|Δw| × fee）
FEE_OPT = {  # 乐观：161119 持有满 2 年（赎回 0，只算申购 8bp）
    "161119": 0.8e-3, "006131": 0.0, "007467": 0.0, "000217": 0.0,
}
FEE_BASE = {  # 中性（真实）：161119 持有 <1 年，赎回 10bp + 申购 8bp
    "161119": 9e-4, "006131": 0.0, "007467": 0.0, "000217": 0.0,
}
FEE_CONS = {  # 保守：161119 场外全价申购 + 短持有
    "161119": 1.5e-3, "006131": 0.0, "007467": 0.0, "000217": 0.0,
}
ETF_FEE = 1.5e-4  # 场内 ETF / QDII 佣金万 1.5


def add_ndx(panel: pd.DataFrame) -> pd.DataFrame:
    ndx = pd.read_csv(ROOT / "experiments/_intl_data/ndx.csv", parse_dates=["date"])
    fx = pd.read_csv(ROOT / "data/usdcny.csv", parse_dates=["date"])
    n = ndx.set_index("date")["close"].astype(float)
    f = fx.set_index("date")["close"].astype(float)
    both = pd.concat([n, f], axis=1, join="inner").ffill()
    cny = (both.iloc[:, 0] * both.iloc[:, 1]).dropna()
    out = panel.copy()
    out["ndx"] = cny.reindex(panel.index).ffill()
    return out


def load_rec() -> dict:
    recs = json.load(open(ROOT / "data/strategies.json"))["strategies"]
    return copy.deepcopy([r for r in recs if r["id"] == STRAT_ID][0])


def with_ndx(rec: dict, trend: int = 0) -> dict:
    r = copy.deepcopy(rec)
    r["rp_buckets"]["增长↑"] = list(r["rp_buckets"]["增长↑"]) + ["ndx"]
    if trend:
        r["trend_map"]["ndx"] = trend
    else:
        r["trend_map"].pop("ndx", None)
    r["funds"] = list(r["funds"]) + [{
        "key": "ndx", "code": "513100", "name": "纳指ETF国泰",
        "weight": 12.5, "trend": trend, "bucket": "增长↑",
    }]
    return r


def run(rec: dict, panel: pd.DataFrame, fee: float):
    prep = prepare_funds(rec.get("funds") or [], panel, str(rec.get("start") or "2015-01-01"))
    keys = prep["keys"]
    rets = prep["fund_rets"][keys]
    tm = {str(k): int(v) for k, v in (rec.get("trend_map") or {}).items() if int(v or 0) > 0}
    kw = build_engine_kwargs(
        rets, method=str(rec.get("method") or "risk_parity"),
        rebal=str(rec.get("freq") or "M"),
        window=int(rec.get("window") or 20),
        max_w=float(rec.get("max_w") or 0.25),
        min_w=float(rec.get("min_w") if rec.get("min_w") is not None else 0.02),
        cash_ratio=float(rec.get("cash_ratio") or 0.0),
        trend_map=tm or None,
        safe_asset=str(rec.get("safe_asset") or "credit"),
        target_vol=rec.get("target_vol"),
        rp_buckets=rec.get("rp_buckets"),
    )
    kw.pop("_buckets_fallback", None)
    kw["fee_rate"] = float(fee)
    from allweather.backtest import backtest
    r = backtest(rets, **kw)
    return r.nv / float(r.nv.iloc[0]), r.weight_df


def turnover(wdf: pd.DataFrame) -> pd.Series:
    """逐资产年化单边换手 Σ|Δw| / 年（买卖合并计）。"""
    if wdf is None or not len(wdf):
        return pd.Series(dtype=float)
    dw = wdf.diff().abs().iloc[1:]
    yrs = max((wdf.index[-1] - wdf.index[0]).days / 365.25, 1e-9)
    return dw.sum() / yrs


def equiv_fee(per: pd.Series, table: dict) -> tuple[float, float]:
    """按换手加权的等价全局费率 + 年成本（bp）。"""
    total_cost = sum(float(v) * table.get(k, ETF_FEE) for k, v in per.items())
    tot_turn = float(per.sum())
    return (total_cost / tot_turn if tot_turn else 0.0), total_cost * 1e4


def main() -> None:
    panel = add_ndx(load_panel())
    rec0, rec1 = load_rec(), with_ndx(load_rec(), trend=0)

    print("=" * 90)
    print("风险平价-模拟（s1794201271532）｜逐资产年换手 × 真实费率")
    print("=" * 90)

    rows = {}
    for tag, rec in [("基线", rec0), ("+纳指", rec1)]:
        nv, wdf = run(rec, panel, ETF_FEE)
        per = turnover(wdf)
        rows[tag] = per
        print(f"\n--- {tag} ---  年换手合计 Σ|Δw| = {per.sum():.2f}x   "
              f"区间 {nv.index[0].date()} → {nv.index[-1].date()}")
        print(f"   {'资产':10s} {'年换手':>8s} {'单边费率':>10s} {'年成本':>10s}")
        for k, v in per.sort_values(ascending=False).items():
            f = FEE_BASE.get(k, ETF_FEE)
            if v > 0.01:
                print(f"   {k:10s} {v:7.2f}x {f * 1e4:9.2f}bp {v * f * 1e4:9.1f}bp/年")
        for name, tab in [("乐观", FEE_OPT), ("中性", FEE_BASE), ("保守", FEE_CONS)]:
            F, cost = equiv_fee(per, tab)
            print(f"   {name}口径: 等价费率 {F * 1e4:5.2f}bp/单边 → 年成本 {cost:5.1f}bp"
                  f"（占净值 {cost / 100:.2f}%/年）")

    print("\n" + "=" * 90)
    print("三档费率下 基线 vs +纳指（同一策略、同一起点）")
    print("=" * 90)
    print(f"  {'口径':6s} {'费率':>9s}  {'基线 CAGR':>10s} {'+纳指 CAGR':>11s} {'超额':>8s}  "
          f"{'基线 MDD':>9s} {'+纳指 MDD':>10s} {'基线 Sharpe':>11s} {'+纳指 Sharpe':>12s}")
    for name, tab in [("乐观", FEE_OPT), ("中性", FEE_BASE), ("保守", FEE_CONS)]:
        f0, _ = equiv_fee(rows["基线"], tab)
        f1, _ = equiv_fee(rows["+纳指"], tab)
        m0 = perf_metrics(run(rec0, panel, f0)[0])
        m1 = perf_metrics(run(rec1, panel, f1)[0])
        print(f"  {name:6s} {f0 * 1e4:6.2f}bp  {m0['cagr']:9.2%} {m1['cagr']:10.2%} "
              f"{(m1['cagr'] - m0['cagr']) * 100:+7.2f}pp  {m0['mdd']:9.2%} {m1['mdd']:10.2%} "
              f"{m0['sharpe']:11.2f} {m1['sharpe']:12.2f}")

    print("\n参照：引擎默认 1.5bp（把场外基金也当场内 ETF 收）")
    for tag, rec in [("基线", rec0), ("+纳指", rec1)]:
        m = perf_metrics(run(rec, panel, ETF_FEE)[0])
        print(f"  {tag:6s} fee=1.5bp  CAGR {m['cagr']:6.2%}  MDD {m['mdd']:7.2%}  "
              f"Sharpe {m['sharpe']:5.2f}  Calmar {m['calmar']:5.2f}")

    print("\n" + "=" * 90)
    print("中性费率下逐年收益（扣费后，首年是 2019-07-16 起的部分年度）")
    print("=" * 90)
    f0, _ = equiv_fee(rows["基线"], FEE_BASE)
    f1, _ = equiv_fee(rows["+纳指"], FEE_BASE)
    nv0 = run(rec0, panel, f0)[0]
    nv1 = run(rec1, panel, f1)[0]

    def yearly(nv: pd.Series) -> pd.Series:
        y = nv.resample("YE").last()
        first = pd.Series([nv.iloc[0]], index=[nv.index[0]])
        return pd.concat([first, y]).pct_change().dropna()

    y0, y1 = yearly(nv0), yearly(nv1)
    print(f"  {'年份':>6s} {'基线':>9s} {'+纳指':>9s} {'差':>8s}")
    win = 0
    for d in y0.index:
        a, b = y0[d], y1.get(d, float("nan"))
        if b == b:
            win += int(b > a)
        print(f"  {d.year:6d} {a:8.2%} {b:8.2%} {(b - a) * 100:+7.2f}pp")
    print(f"  正年数 {win}/{len(y0)}")


if __name__ == "__main__":
    main()
