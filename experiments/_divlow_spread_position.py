"""红利低波「利差分级建减仓」回放：连续仓位函数 vs 买入持有 vs 全开关。

背景（_divlow_spread_signal.py 结论）：
- 利差≥3% 全开关跑输买入持有一半以上（错过 2013-2019 低利差行情）
- 分桶：2~3% 胜率 95.5%、波动 5.9%；>=3% 均值反降；<0 均值 20% 但波动 38.9%
- 本实验验证：阶梯/线性分级仓位（保留基础暴露）能否改善 Sharpe / Calmar
"""
import pandas as pd
import numpy as np

CASH = 1.5 / 100 / 252  # 货币日收益


def load():
    df = pd.read_csv("experiments/_divlow_spread_signal.csv", parse_dates=["date"], index_col="date")
    tr = pd.read_csv("experiments/_divlow_spread_tr.csv", parse_dates=["date"], index_col="date")["close"]
    df["tr"] = tr.reindex(df.index)
    return df.dropna()


def stats(nav, ret, years):
    cagr = nav.iloc[-1] ** (1 / years) - 1
    dd = (nav / nav.cummax() - 1).min()
    vol = ret.std() * np.sqrt(252)
    sharpe = (cagr - 0.015) / vol if vol > 0 else 0
    calmar = cagr / abs(dd) if dd < 0 else 0
    return dict(CAGR=f"{cagr*100:.2f}%", 最大回撤=f"{dd*100:.2f}%",
                年化波动=f"{vol*100:.2f}%", 夏普=f"{sharpe:.2f}", 卡玛=f"{calmar:.2f}")


def run(df, pos_fn, label, rows, lags=0):
    """pos_fn(spread_series) -> 目标仓位 0~1；lags=调仓延迟交易日。"""
    pos = pos_fn(df["spread"])
    if lags:
        pos = pos.shift(lags).fillna(pos.iloc[0])  # 用前一日利差决定今日仓位
    ret = df["tr"].pct_change().fillna(0)
    port_ret = pos * ret + (1 - pos) * CASH
    nav = (1 + port_ret).cumprod()
    years = (df.index[-1] - df.index[0]).days / 365.25
    s = stats(nav, port_ret, years)
    s["策略"] = label
    rows.append(s)
    return nav


def main():
    df = load()
    rows = []

    run(df, lambda s: pd.Series(1.0, index=df.index), "买入持有(基准)", rows)

    run(df, lambda s: (s >= 3.0).astype(float), "全开关: 利差>=3%满仓否则现金", rows)

    # 阶梯分级：<0 轻仓 / 0-2 半仓 / 2-3 高仓 / >=3 满仓
    def ladder(s):
        p = pd.Series(np.select(
            [s < 0, s < 2, s < 3], [0.3, 0.5, 0.8], default=1.0), index=s.index)
        return p
    run(df, ladder, "阶梯分级: <0→0.3 / 0~2→0.5 / 2~3→0.8 / >=3→1.0", rows)

    # 线性分级：利差 -1 → 0.2，利差 3.5 以上 → 1.0
    run(df, lambda s: ((s + 1) / 4.5).clip(0.2, 1.0), "线性分级: 利差-1→0.2 线性升到 3.5→1.0", rows)

    # 反直觉版：2~3 是甜蜜区，>=3 均值反降 → 利差极高反而降仓
    def sweet(s):
        p = pd.Series(np.select(
            [s < 0, s < 1, s < 2, s < 3], [0.5, 0.6, 0.7, 1.0], default=0.85), index=s.index)
        return p
    run(df, sweet, "甜蜜区版: >=3 降到 0.85，2~3 满仓", rows)

    # 阶梯 + 1 日延迟调仓（防未来函数）
    run(df, ladder, "阶梯分级+1日延迟", rows, lags=1)
    run(df, sweet, "甜蜜区版+1日延迟", rows, lags=1)

    out = pd.DataFrame(rows).set_index("策略")
    print(out.to_string())
    out.to_csv("experiments/_divlow_spread_position_result.csv")

    # 分段检验：阶梯分级在两个时代各自表现
    print("\n== 阶梯分级 vs 买入持有 分段 ==")
    nav_bh = (1 + df["tr"].pct_change().fillna(0)).cumprod()
    pos = ladder(df["spread"])
    ret = df["tr"].pct_change().fillna(0)
    nav_lv = (1 + (pos * ret + (1 - pos) * CASH)).cumprod()
    segs = [("2013-2019 利差低时代", "2013-01-01", "2019-12-31"),
            ("2020-2026 低利率时代", "2020-01-01", "2026-11-20"),
            ("2015 股灾", "2015-06-12", "2016-01-28"),
            ("2018 大熊市", "2018-01-26", "2018-12-25")]
    for name, a, b in segs:
        bh = nav_bh.loc[a:b].iloc[-1] / nav_bh.loc[a:b].iloc[0] - 1
        lv = nav_lv.loc[a:b].iloc[-1] / nav_lv.loc[a:b].iloc[0] - 1
        print(f"{name}: 买入持有 {bh*100:+.1f}%  阶梯分级 {lv*100:+.1f}%")


if __name__ == "__main__":
    main()
