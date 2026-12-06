"""利差轮动策略的严格验证（2026-11-23）。

回应"瞎测"质疑，三组检验：
1. 参数敏感性：利差边界 b1<b2<b3 与档位权重 w1<w2<w3 邻域扫描，
   验证 (0,2,3)+(0.3,0.5,0.8) 是稳定平台而非孤立幸运点。
2. Walk-forward：训练段粗网格选参 → 测试段评估，双向（14-19→20-26 / 20-26→14-19）。
3. Bootstrap：轮动 vs 买入持有 / vs 50/50 的日收益夏普差置信区间；久期近似敏感性。

数据：experiments/_divlow_spread_signal.csv（spread/y10）+ _divlow_spread_tr.csv（H20269）。
"""
import itertools
import numpy as np
import pandas as pd

SIG = "experiments/_divlow_spread_signal.csv"
TR = "experiments/_divlow_spread_tr.csv"
DURATION = 7.5
RF = 0.015


def load(duration=DURATION):
    tr = pd.read_csv(TR, parse_dates=["date"], index_col="date")["close"]
    df = pd.read_csv(SIG, parse_dates=["date"], index_col="date").join(tr.rename("divlow"), how="inner").dropna()
    y10 = df["y10"] / 100.0
    df["bond10"] = y10 / 252 - duration * y10.diff().fillna(0)
    df["r_div"] = df["divlow"].pct_change().fillna(0)
    return df


def ladder_weights(spread, bounds, ws):
    """bounds=(b1,b2,b3), ws=(w1,w2,w3)：<b1→w1, b1~b2→w2, b2~b3→w3, ≥b3→1.0"""
    b1, b2, b3 = bounds
    w1, w2, w3 = ws
    return pd.Series(np.select(
        [spread < b1, spread < b2, spread < b3], [w1, w2, w3], default=1.0), index=spread.index)


def sharpe(r):
    return (r.mean() * 252 - RF) / (r.std() * np.sqrt(252) + 1e-12)


def perf(r, years):
    nav = (1 + r).cumprod()
    mdd = ((nav / nav.cummax() - 1).min()) * 100
    cagr = (nav.iloc[-1] ** (1 / years) - 1) * 100
    return cagr, mdd, r.std() * np.sqrt(252) * 100, sharpe(r)


def strat_ret(df, bounds, ws, delay=True):
    k = ladder_weights(df["spread"], bounds, ws)
    if delay:
        k = k.shift(1).fillna(k.iloc[0])
    return k * df["r_div"] + (1 - k) * df["bond10"]


def main():
    df = load()
    years = (df.index[-1] - df.index[0]).days / 365.25
    base = df["r_div"]
    half = 0.5 * base + 0.5 * df["bond10"]
    chosen = ((0, 2, 3), (0.3, 0.5, 0.8))

    c, m, v, s = perf(base, years)
    print(f"基准 买入持有     CAGR {c:6.2f}%  MDD {m:7.2f}%  波动 {v:5.2f}%  夏普 {s:.2f}")
    c, m, v, s = perf(half, years)
    print(f"基准 50/50        CAGR {c:6.2f}%  MDD {m:7.2f}%  波动 {v:5.2f}%  夏普 {s:.2f}")
    c, m, v, s = perf(strat_ret(df, *chosen), years)
    print(f"策略 现行参数     CAGR {c:6.2f}%  MDD {m:7.2f}%  波动 {v:5.2f}%  夏普 {s:.2f}")

    # ---------- 1. 参数敏感性 ----------
    print("\n== 1a. 利差边界扫描（权重固定 0.3/0.5/0.8） ==")
    rows = []
    for b1, b2, b3 in itertools.product([-1, 0, 1], [1, 2, 3], [2, 3, 4]):
        if not (b1 < b2 < b3):
            continue
        r = strat_ret(df, (b1, b2, b3), (0.3, 0.5, 0.8))
        rows.append({"b1": b1, "b2": b2, "b3": b3, **dict(zip(["CAGR", "MDD", "vol", "sharpe"], perf(r, years)))})
    grid = pd.DataFrame(rows)
    print(grid.round(2).sort_values("sharpe", ascending=False).head(8).to_string(index=False))
    n_beat_bh = (grid["sharpe"] > sharpe(base)).sum()
    n_beat_50 = (grid["sharpe"] > sharpe(half)).sum()
    print(f"27 组边界中：夏普>买入持有 {n_beat_bh}/{len(grid)}，夏普>50/50 {n_beat_50}/{len(grid)}；"
          f"夏普区间 [{grid['sharpe'].min():.2f}, {grid['sharpe'].max():.2f}]")

    print("\n== 1b. 档位权重扫描（边界固定 0/2/3） ==")
    rows = []
    for w1, w2, w3 in itertools.product([0.0, 0.2, 0.3, 0.5], [0.3, 0.5, 0.7], [0.6, 0.8, 1.0]):
        if not (w1 < w2 < w3):
            continue
        r = strat_ret(df, (0, 2, 3), (w1, w2, w3))
        rows.append({"w1": w1, "w2": w2, "w3": w3, **dict(zip(["CAGR", "MDD", "vol", "sharpe"], perf(r, years)))})
    wgrid = pd.DataFrame(rows)
    print(wgrid.round(2).sort_values("sharpe", ascending=False).head(6).to_string(index=False))
    n_beat = (wgrid["sharpe"] > sharpe(half)).sum()
    print(f"{len(wgrid)} 组权重中：夏普>50/50 {n_beat}/{len(wgrid)}；夏普区间 [{wgrid['sharpe'].min():.2f}, {wgrid['sharpe'].max():.2f}]")
    cur = wgrid[(wgrid.w1 == 0.3) & (wgrid.w2 == 0.5) & (wgrid.w3 == 0.8)]
    print(f"现行 (0.3,0.5,0.8) 的夏普排名：{int((wgrid['sharpe'] > cur['sharpe'].iloc[0]).sum()) + 1} / {len(wgrid)}")

    # ---------- 2. Walk-forward ----------
    print("\n== 2. Walk-forward 样本外检验 ==")
    coarse_b = [b for b in itertools.product([-1, 0, 1], [1, 2, 3], [2, 3, 4]) if b[0] < b[1] < b[2]]
    coarse_w = [(0.3, 0.5, 0.8), (0.5, 0.7, 0.9), (0.2, 0.5, 1.0), (0.5, 0.8, 1.0), (0.0, 0.4, 0.8)]
    splits = [("train 2014-2019 → test 2020-2026", "2014-01-01", "2019-12-31", "2020-01-01", "2026-11-20"),
              ("train 2020-2026 → test 2014-2019", "2020-01-01", "2026-11-20", "2014-01-22", "2019-12-31")]
    for label, ta, tb, sa, sb in splits:
        tr_df, te_df = df.loc[ta:tb], df.loc[sa:sb]
        ytr = (tr_df.index[-1] - tr_df.index[0]).days / 365.25
        yte = (te_df.index[-1] - te_df.index[0]).days / 365.25
        best, best_s = None, -9
        for b, w in itertools.product(coarse_b, coarse_w):
            s_ = sharpe(strat_ret(tr_df, b, w))
            if s_ > best_s:
                best_s, best = s_, (b, w)
        r_te = strat_ret(te_df, *best)
        c0, m0, v0, s0 = perf(te_df["r_div"], yte)
        c5, m5, v5, s5 = perf(0.5 * te_df["r_div"] + 0.5 * te_df["bond10"], yte)
        c1, m1, v1, s1 = perf(r_te, yte)
        print(f"{label}")
        print(f"  训练段最优: 边界{best[0]} 权重{best[1]} (训练夏普 {best_s:.2f})")
        print(f"  测试段: 策略 CAGR {c1:6.2f}% MDD {m1:7.2f}% 夏普 {s1:.2f} | "
              f"买入持有 {c0:6.2f}%/{s0:.2f} | 50/50 {c5:6.2f}%/{s5:.2f}"
              f"  -> 样本外{'✓跑赢两个基准' if s1 > max(s0, s5) else '✗ 未跑赢'}")

    # ---------- 3. Bootstrap + 久期 ----------
    print("\n== 3. Bootstrap 显著性（1000 次，块大小 21 日） ==")
    rng = np.random.default_rng(42)
    r_rot = strat_ret(df, *chosen)
    pairs = {"vs 买入持有": r_rot - base, "vs 50/50": r_rot - half}
    for label, diff in pairs.items():
        n = len(diff)
        means = []
        for _ in range(1000):
            idx = rng.integers(0, n - 21, size=n // 21)
            blocks = [diff.iloc[i:i + 21].values for i in idx]
            means.append(np.concatenate(blocks).mean())
        lo, hi = np.percentile(means, [2.5, 97.5])
        print(f"  年均超额收益 {label}: {diff.mean()*252*100:+.2f}pct  95%CI [{lo*252*100:+.2f}, {hi*252*100:+.2f}]"
              f"{' ✓ 显著' if lo > 0 else ' ✗ 不显著'}")

    print("\n== 3b. 久期近似敏感性（D=6 / 7.5 / 8.5） ==")
    for d in (6.0, 7.5, 8.5):
        dfd = load(d)
        yd = (dfd.index[-1] - dfd.index[0]).days / 365.25
        r = strat_ret(dfd, *chosen)
        c, m, v, s = perf(r, yd)
        c0, _, v0, s0 = perf(dfd["r_div"], yd)
        c5, _, v5, s5 = perf(0.5 * dfd["r_div"] + 0.5 * dfd["bond10"], yd)
        print(f"  D={d:4.1f}: 策略夏普 {s:.2f} | 买入持有 {s0:.2f} | 50/50 {s5:.2f}  (策略CAGR {c:.2f}%)")
    return grid, wgrid


if __name__ == "__main__":
    main()
