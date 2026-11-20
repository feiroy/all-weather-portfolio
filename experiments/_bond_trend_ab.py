"""A/B：给债券加趋势过滤有没有用 —— 回答「还有哪些资产缺趋势线，需不需要补」。

现状（V3-B 风险平价）：趋势线只有 us_sp500(75) / hs300(30) / gold(75) / nonferr(75) / ene(75)；
credit、bond_30y 两条债券没有任何趋势线。credit 同时是趋势破位后的「避风港」接收端
（_apply_trend_dip：破位权重全转给 safe_asset=credit），给自己加趋势线逻辑上自相矛盾。
本脚本只测 bond_30y。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from allweather.data import load_panel
from allweather.pipeline import panel_returns, run_strategy_backtest
from allweather.stats import perf_metrics

ST = "V3-B 风险平价"

VARIANTS = [("无（现状）", None), ("SMA75", 75), ("SMA120", 120), ("SMA200", 200)]


def main() -> None:
    panel = load_panel(end="2026-11-20")
    rets = panel_returns(panel)
    print(f"样本：{rets.index[0]:%Y-%m-%d} → {rets.index[-1]:%Y-%m-%d}（{len(rets)/252:.1f} 年）\n")

    rows, nvs = [], {}
    for name, w in VARIANTS:
        extra = {}
        if w:
            extra = dict(
                equity_trend_assets=["us_sp500", "hs300", "bond_30y"],
                equity_trend_windows={"us_sp500": 75, "hs300": 30, "bond_30y": w},
            )
        r = run_strategy_backtest(rets, ST, track_weights=True, **extra)
        nv = r.nv
        nvs[name] = nv
        m = perf_metrics(nv, rets=nv.pct_change().dropna())
        yr = nv.resample("YE").last().pct_change().dropna()
        rows.append([name, m["cagr"], m["mdd"], m["vol"], m["sharpe"], m["calmar"],
                     yr.min(), (yr > 0).mean()])
        wdf = r.weight_df
        if "bond_30y" in wdf:
            rows[-1].append((wdf["bond_30y"] < 1e-9).mean())

    df = pd.DataFrame(rows, columns=["bond_30y 过滤", "年化", "最大回撤", "波动", "夏普",
                                     "卡玛", "最差单年", "正收益年", "空仓天数占比"])
    fmt = {"年化": "{:.2%}", "最大回撤": "{:.2%}", "波动": "{:.2%}", "夏普": "{:.2f}",
           "卡玛": "{:.2f}", "最差单年": "{:.2%}", "正收益年": "{:.0%}", "空仓天数占比": "{:.0%}"}
    print(df.to_string(index=False, formatters={k: v.format for k, v in fmt.items()}))

    # bond_30y 自身：破线次数与破线后的前瞻表现
    px = panel["bond_30y"].dropna()
    for w in (75, 200):
        sma = px.rolling(w).mean()
        below = (px < sma)
        segs, start = [], None
        for d, b in below.items():
            if b and start is None:
                start = d
            if not b and start is not None:
                segs.append((start, d)); start = None
        if start is not None:
            segs.append((start, below.index[-1]))
        segs = [s for s in segs if s[1] > pd.Timestamp("2010-01-01")]
        print(f"\nbond_30y 破 SMA{w} 共 {len(segs)} 段，"
              f"最长 {max(((b - a).days for a, b in segs), default=0)} 天")


if __name__ == "__main__":
    main()
