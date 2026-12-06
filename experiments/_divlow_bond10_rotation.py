"""红利低波 × 10Y国债 两资产利差轮动回放（2026-11-23）。

规则：利差档位决定红利低波仓位，剩余全部持有 10 年国债。
  利差 <0 → 30% / 0~2 → 50% / 2~3 → 80% / ≥3 → 100%
10Y 国债总收益用收益率序列近似：日收益 = y10/252 − 7.5 × Δy10（久期 7.5 年）。
输入：experiments/_divlow_spread_signal.csv（含 spread/y10）、_divlow_spread_tr.csv（H20269 全收益）。
结果（2014-01~2026-11，1日延迟无未来函数）：
  红利持有      CAGR 12.69%  MDD −42.49%  波动 19.62%  夏普 0.65
  10Y国债持有   CAGR  4.59%  MDD −6.27%   波动 2.78%   夏普 1.15
  静态 50/50    CAGR  9.10%  MDD −21.30%  波动 9.76%   夏普 0.82
  分级轮动(日)  CAGR 11.26%  MDD −16.41%  波动 11.21%  夏普 0.91  卡玛 0.69
  分级轮动(月档) CAGR 10.65%  MDD −17.80%  波动 11.13%  夏普 0.87
"""
import pandas as pd
import numpy as np

SIG = "experiments/_divlow_spread_signal.csv"
TR = "experiments/_divlow_spread_tr.csv"
OUT = "experiments/_divlow_bond10_rotation.csv"

DURATION = 7.5


def ladder(s: pd.Series) -> pd.Series:
    return pd.Series(np.select([s < 0, s < 2, s < 3], [0.3, 0.5, 0.8], default=1.0), index=s.index)


def main():
    tr = pd.read_csv(TR, parse_dates=["date"], index_col="date")["close"]
    df = pd.read_csv(SIG, parse_dates=["date"], index_col="date").join(tr.rename("divlow"), how="inner").dropna()

    y10 = df["y10"] / 100.0
    df["bond10"] = y10 / 252 - DURATION * y10.diff().fillna(0)
    r_div = df["divlow"].pct_change().fillna(0)

    for monthly in (False, True):
        k = ladder(df["spread"])
        if monthly:
            k = k.resample("ME").last().reindex(df.index, method="ffill")
        k_prev = k.shift(1).fillna(k.iloc[0])
        df[f"weight_div_{ 'm' if monthly else 'd' }"] = k_prev
        df[f"ret_{ 'm' if monthly else 'd' }"] = k_prev * r_div + (1 - k_prev) * df["bond10"]

    df[["spread", "y10", "divlow", "bond10", "weight_div_d", "ret_d", "weight_div_m", "ret_m"]].to_csv(OUT)
    print("saved", OUT)


if __name__ == "__main__":
    main()
