"""V3-B 风险平价组合层面：divlow 腿加利差分级调制的 A/B。

方法：跑现行 RP 配置（track_weights）拿到 divlow 腿日权重 w(t)，
调制组合收益 = rp_ret + (1-k)·w_prev·(r_credit − r_divlow)，
等价于把 divlow 腿权重 k·w 的差额转投 credit（差额按前一日权重生效，无未来函数）。
k 档位：<0→0.3 / 0~2→0.5 / 2~3→0.8 / >=3→1.0。
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from allweather.data import load_panel
from allweather.pipeline import strategy_backtest_kwargs
from allweather.strategy_b import backtest_b
from allweather.stats import perf_metrics
from allweather.config import V3B_RP_ASSETS

SPREAD_CSV = "experiments/_divlow_spread_signal.csv"


def ladder(spread):
    return pd.Series(np.select([spread < 0, spread < 2, spread < 3],
                               [0.3, 0.5, 0.8], default=1.0),
                     index=spread.index)


def main():
    panel = load_panel()
    kw = strategy_backtest_kwargs("V3-B 风险平价")
    rets = panel.pct_change().dropna()
    res = backtest_b(rets[V3B_RP_ASSETS], track_weights=True, **kw)
    nv = res.nv
    rp_ret = nv.pct_change().dropna()
    weights = res.weight_df  # DataFrame: date × asset
    print("权重序列列:", list(weights.columns))

    # 利差档位（信号 csv 为日频利差 pct）
    sig = pd.read_csv(SPREAD_CSV, parse_dates=["date"], index_col="date")["spread"]
    k = ladder(sig)
    k = k.reindex(rp_ret.index).ffill()  # 调仓日之外沿用最近档位
    w_div = weights["divlow"].reindex(rp_ret.index).ffill()
    w_prev = w_div.shift(1).fillna(w_div.iloc[0])
    k_prev = k.shift(1).fillna(k.iloc[0])  # 前一日档位决定今日差额，无未来函数
    k_sig = sig.reindex(rp_ret.index).ffill().shift(1).fillna(sig.iloc[0])

    r_div = rets["divlow"].reindex(rp_ret.index).fillna(0)
    r_credit = rets["credit"].reindex(rp_ret.index).fillna(0)

    mod_ret = rp_ret + (1 - k_prev) * w_prev * (r_credit - r_div)
    mod_nv = (1 + mod_ret).cumprod()

    m1 = perf_metrics(nv.reindex(rp_ret.index), rets=rp_ret)
    m2 = perf_metrics(mod_nv, rets=mod_ret)
    keys = ["cagr", "mdd", "sharpe", "calmar"]
    out = pd.DataFrame([
        {"方案": "V3-B RP 基线", **{kk: round(m1[kk], 4) for kk in keys}},
        {"方案": "RP + divlow利差分级(转credit)", **{kk: round(m2[kk], 4) for kk in keys}},
    ]).set_index("方案")
    print(out.to_string())
    out.to_csv("experiments/_rp_divlow_ladder_result.csv")

    # 危机分段
    print("\n== 危机分段 ==")
    for name, a, b in [("2015 股灾", "2015-06-12", "2016-01-28"),
                       ("2016 熔断", "2016-01-04", "2016-02-25"),
                       ("2018 大熊市", "2018-01-26", "2018-12-25"),
                       ("2020 疫情", "2020-02-20", "2020-03-23")]:
        seg_r = (1 + rp_ret.loc[a:b]).prod() - 1
        seg_m = (1 + mod_ret.loc[a:b]).prod() - 1
        print(f"{name}: 基线 {seg_r*100:+.1f}%  分级调制 {seg_m*100:+.1f}%")

    # 档位占用统计
    print("\n== divlow 腿档位与平均权重 ==")
    print(f"divlow 腿平均权重: {w_div.mean()*100:.1f}%  (占组合)")
    for lo, hi, kk in [(-99, 0, 0.3), (0, 2, 0.5), (2, 3, 0.8), (3, 99, 1.0)]:
        mask = (k_sig > lo) & (k_sig <= hi) if hi < 99 else k_sig >= 3
        print(f"利差 {lo}~{hi}: 占比 {mask.mean()*100:.0f}%  腿内系数 {kk}")


if __name__ == "__main__":
    main()
