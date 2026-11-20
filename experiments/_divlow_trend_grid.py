"""红利低波（divlow）趋势线窗口网格 —— 回答「加哪条最好」。

口径：V3-B 风险平价（模拟账号 s1794201271532 就是这套的复刻），
把 divlow 加进 equity_trend_assets，破线权重转给 safe_asset=credit。
基线不带任何 divlow 过滤。样本从 divlow 有数据起（2013-12）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from allweather.config import STRESS_EVENTS
from allweather.data import load_panel
from allweather.pipeline import panel_returns, run_strategy_backtest
from allweather.stats import perf_metrics

ST = "V3-B 风险平价"
WINDOWS = [20, 30, 40, 50, 60, 75, 90, 100, 120, 150, 180, 200, 250]
EVENTS = ["2015 股灾", "2016 熔断", "2018 大熊市", "2020 疫情",
          "2021-2 白马回撤", "2022 股债双杀", "2024 雪球危机", "2025-9 关税"]


def seg(nv: pd.Series, a: str, b: str) -> float:
    s = nv.loc[a:b]
    return float(s.iloc[-1] / s.iloc[0] - 1) if len(s) > 1 else float("nan")


def run(rets, w):
    extra = {}
    if w:
        extra = dict(
            equity_trend_assets=["us_sp500", "hs300", "divlow"],
            equity_trend_windows={"us_sp500": 75, "hs300": 30, "divlow": w},
        )
    r = run_strategy_backtest(rets, ST, track_weights=True, **extra)
    return r.nv, r.weight_df


def main() -> None:
    panel = load_panel(end="2026-11-20")
    rets = panel_returns(panel)
    base_nv, base_w = run(rets, None)
    print(f"样本：{base_nv.index[0]:%Y-%m-%d} → {base_nv.index[-1]:%Y-%m-%d}"
          f"（{len(base_nv)/252:.1f} 年）\n")

    rows = []
    for w in [None] + WINDOWS:
        nv, wdf = run(rets, w)
        m = perf_metrics(nv, rets=nv.pct_change().dropna())
        yr = nv.resample("YE").last().pct_change().dropna()
        zero = float((wdf["divlow"] < 1e-9).mean()) if "divlow" in wdf else 0.0
        # divlow 权重被清零的「段」数（连续区间）
        flag = (wdf["divlow"] < 1e-9).astype(int)
        segs = int(((flag.diff() == 1) & (flag == 1)).sum()) if len(flag) else 0
        row = [f"SMA{w}" if w else "无（现状）", m["cagr"], m["mdd"], m["vol"],
               m["sharpe"], m["calmar"], yr.min(), zero, segs]
        row += [seg(nv, a, b) for a, b in
                [(a, b) for nm, a, b in STRESS_EVENTS if nm in EVENTS]]
        rows.append(row)

    cols = (["窗口", "年化", "最大回撤", "波动", "夏普", "卡玛", "最差单年",
             "清仓天数", "清仓段数"] + EVENTS)
    df = pd.DataFrame(rows, columns=cols)
    fmt = {"年化": "{:.2%}", "最大回撤": "{:.2%}", "波动": "{:.2%}", "夏普": "{:.2f}",
           "卡玛": "{:.2f}", "最差单年": "{:.2%}", "清仓天数": "{:.0%}",
           **{e: "{:+.1%}" for e in EVENTS}}
    print(df.to_string(index=False, formatters={k: v.format for k, v in fmt.items()}))

    print("\n相对现状：")
    b = df.iloc[0]
    for i in range(1, len(df)):
        r = df.iloc[i]
        print(f"  {r['窗口']:8s} 年化 {r['年化']-b['年化']:+.2%}  回撤 {r['最大回撤']-b['最大回撤']:+.2%}"
              f"  夏普 {r['夏普']-b['夏普']:+.2f}  卡玛 {r['卡玛']-b['卡玛']:+.2f}"
              f"  最差单年 {r['最差单年']-b['最差单年']:+.2%}")


if __name__ == "__main__":
    main()
