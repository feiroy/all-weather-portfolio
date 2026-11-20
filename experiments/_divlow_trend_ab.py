"""A/B：红利低波（divlow）加不加趋势过滤 —— 对 V3-B 风险平价的影响。

现状：RP 的趋势线只有 us_sp500(75d) / hs300(30d) / gold(75d) / nonferr(75d) / ene(wti 75d)，
divlow 没有任何趋势线，跌破均线也不会减仓。这个脚本回答「该不该给它加一条」。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from allweather.data import load_panel
from allweather.pipeline import panel_returns, run_strategy_backtest
from allweather.stats import perf_metrics

ST = "V3-B 风险平价"

VARIANTS = [
    ("无（现状）", None),
    ("SMA30", 30),
    ("SMA60", 60),
    ("SMA75", 75),
    ("SMA120", 120),
    ("SMA200", 200),
]


def main() -> None:
    panel = load_panel(end="2026-11-20")
    rets = panel_returns(panel)
    print(f"样本：{rets.index[0]:%Y-%m-%d} → {rets.index[-1]:%Y-%m-%d}（{len(rets)/252:.1f} 年）\n")

    rows = []
    nvs = {}
    for name, w in VARIANTS:
        extra = {}
        if w:
            extra = dict(
                equity_trend_assets=["us_sp500", "hs300", "divlow"],
                equity_trend_windows={"us_sp500": 75, "hs300": 30, "divlow": w},
            )
        r = run_strategy_backtest(rets, ST, track_weights=True, **extra)
        nv = r.nv
        nvs[name] = nv
        m = perf_metrics(nv, rets=nv.pct_change().dropna())
        yr = nv.resample("YE").last().pct_change().dropna()
        rows.append([name, m["cagr"], m["mdd"], m["vol"], m["sharpe"], m["calmar"],
                     yr.min(), (yr > 0).mean(), nv.iloc[-1]])
        # divlow 被清仓的天数占比
        wdf = r.weight_df
        if "divlow" in wdf:
            zero = (wdf["divlow"] < 1e-9).mean()
            rows[-1].append(zero)

    df = pd.DataFrame(rows, columns=["divlow 过滤", "年化", "最大回撤", "波动", "夏普", "卡玛",
                                     "最差单年", "正收益年", "期末净值", "空仓天数占比"])
    fmt = {"年化": "{:.2%}", "最大回撤": "{:.2%}", "波动": "{:.2%}", "夏普": "{:.2f}",
           "卡玛": "{:.2f}", "最差单年": "{:.2%}", "正收益年": "{:.0%}",
           "期末净值": "{:.2f}", "空仓天数占比": "{:.0%}"}
    print(df.to_string(index=False, formatters={k: v.format for k, v in fmt.items()}))

    base = nvs["无（现状）"]
    print("\n差值（相对现状）：")
    for name, _ in VARIANTS[1:]:
        d = nvs[name].resample("YE").last().pct_change() - base.resample("YE").last().pct_change()
        d = d.dropna()
        print(f"  {name:8s} 年化 {(nvs[name].iloc[-1] / base.iloc[-1]) ** (252 / len(rets)) - 1:+.2%}"
              f"  逐年差均值 {d.mean():+.2%}  胜 {int((d > 0).sum())}/{len(d)} 年")


if __name__ == "__main__":
    main()
