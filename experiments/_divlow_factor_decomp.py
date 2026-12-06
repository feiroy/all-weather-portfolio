"""利差是不是"唯一核心因子"？——因子分解与增量检验（2026-11-23）。

回应："你还是认为利差是核心，其他都不影响吧？"

设计原则：
1. 所有信号统一用**扩张窗口分位数**映射到同一档位（0.3/0.5/0.8/1.0），
   只用当日及以前信息（expanding，min_periods=252），无未来函数；
   顺带解决固定阈值 (0/2/3) 在利率中枢漂移下失效的问题。
2. 单因子各跑一遍：利差 / 股息率 / 国债利率(反向) / 科创相对强弱 / 红利动量。
   若利差只是"股息率"或"利率"的伪装，单因子表会直接暴露。
3. 增量检验：利差与每个因子做权重平均，看夏普是否提升（而非各自跑赢基准）。
4. 债券腿用 panel 真实 bond_10y（年化 4.26%），不用久期近似。

输出：experiments/_divlow_factor_decomp.csv
"""
import sys
import numpy as np
import pandas as pd

sys.path.insert(0, ".")
from allweather.data import load_panel

HALF = 252
TIERS = [0.3, 0.5, 0.8, 1.0]


def expanding_rank(s: pd.Series) -> pd.Series:
    """扩张窗口分位（0~1），只用历史信息。"""
    return s.expanding(min_periods=HALF).apply(lambda x: (x[-1] > x[:-1]).mean(), raw=True)


def to_weight(rank: pd.Series) -> pd.Series:
    w = pd.Series(TIERS[0], index=rank.index)
    w[rank >= 0.25] = TIERS[1]
    w[rank >= 0.50] = TIERS[2]
    w[rank >= 0.75] = TIERS[3]
    return w.where(rank.notna())


def metrics(r: pd.Series):
    r = r.dropna()
    years = (r.index[-1] - r.index[0]).days / 365.25
    nav = (1 + r).cumprod()
    cagr = (nav.iloc[-1] ** (1 / years) - 1) * 100
    mdd = ((nav / nav.cummax() - 1).min()) * 100
    vol = r.std() * np.sqrt(252) * 100
    sharpe = (r.mean() * 252 - 0.015) / (r.std() * np.sqrt(252))
    return {"CAGR": cagr, "MDD": mdd, "vol": vol, "sharpe": sharpe, "calmar": cagr / abs(mdd)}


def main():
    panel = load_panel()
    sig = pd.read_csv("experiments/_divlow_spread_signal.csv", parse_dates=["date"], index_col="date")
    tr = pd.read_csv("experiments/_divlow_spread_tr.csv", parse_dates=["date"], index_col="date")["close"]

    df = pd.DataFrame({
        "divlow": panel["divlow"], "bond10": panel["bond_10y"],
        "spread": sig["spread"], "y10": sig["y10"],
    }).dropna()
    df["dy"] = df["spread"] + df["y10"]
    df["r_div"] = df["divlow"].pct_change().fillna(0)
    df["r_bond"] = df["bond10"].pct_change().fillna(0)
    df["mom252"] = df["divlow"] / df["divlow"].shift(252) - 1

    # 科创50（2020 起）
    try:
        kb = pd.read_csv("experiments/_idx_000688.csv", parse_dates=["date"], index_col="date")["close"]
    except Exception:
        kb = pd.Series(dtype=float)
    if len(kb) > 100:
        df["kb"] = kb.reindex(df.index).ffill()
        df["rs"] = (df["kb"] / df["divlow"])
        df["rs_mom60"] = df["rs"] / df["rs"].shift(60) - 1      # 高 = 科创强 = 应减红利
        df["rs_mom20"] = df["rs"] / df["rs"].shift(20) - 1

    sigs = {
        "利差(高→多红利)": df["spread"],
        "股息率(高→多红利)": df["dy"],
        "国债利率(低→多红利)": -df["y10"],
        "红利动量252(高→多红利)": df["mom252"],
        "科创相对强弱60(低→多红利)": -df.get("rs_mom60", pd.Series(np.nan, index=df.index)),
    }

    print("== 单因子（扩张分位→0.3/0.5/0.8/1.0 档位，债券腿=bond_10y 真实收益）==")
    rows, weights = [], {}
    bh = df["r_div"]
    half = 0.5 * df["r_div"] + 0.5 * df["r_bond"]
    rows.append({"因子": "买入持有红利", **metrics(bh)})
    rows.append({"因子": "静态50/50", **metrics(half)})
    for name, s in sigs.items():
        s = s.dropna()
        if len(s) < HALF * 2:
            print(f"  [skip] {name} 有效样本 {len(s)} 不足")
            continue
        rank = expanding_rank(s)
        w = to_weight(rank)
        if w.notna().sum() < HALF:
            print(f"  [skip] {name} 权重序列为空")
            continue
        weights[name] = w
        r = (w.shift(1) * df["r_div"] + (1 - w.shift(1)) * df["r_bond"]).dropna()
        rows.append({"因子": name, **metrics(r)})
    tbl = pd.DataFrame(rows).set_index("因子")
    print(tbl.round(2).to_string())

    # 固定阈值版（原策略）作对照
    k = pd.Series(np.select([df["spread"] < 0, df["spread"] < 2, df["spread"] < 3], [0.3, 0.5, 0.8], default=1.0),
                  index=df.index).shift(1).fillna(0.3)
    r_fix = (k * df["r_div"] + (1 - k) * df["r_bond"]).dropna()
    print(f"\n对照·利差固定阈值版(0/2/3): {metrics(r_fix)}")

    # 信号相关性
    print("\n== 信号（权重序列）相关性 ==")
    wdf = pd.DataFrame(weights).dropna(how="all")
    print(wdf.corr().round(2).to_string())

    # 增量检验
    print("\n== 增量检验：利差 + X 权重平均 vs 利差单独 ==")
    base_w = weights["利差(高→多红利)"]
    r_base = (base_w.shift(1) * df["r_div"] + (1 - base_w.shift(1)) * df["r_bond"]).dropna()
    b = metrics(r_base)
    print(f"{'利差单独':28s} CAGR {b['CAGR']:6.2f}%  MDD {b['MDD']:7.2f}%  夏普 {b['sharpe']:.2f}")
    inc = []
    for name in ["股息率(高→多红利)", "国债利率(低→多红利)", "红利动量252(高→多红利)", "科创相对强弱60(低→多红利)"]:
        w2 = weights[name]
        common = base_w.dropna().index.intersection(w2.dropna().index)
        if len(common) < HALF:
            print(f"{'+'+name:28s} 样本不足，跳过")
            continue
        wmix = (base_w.reindex(common) + w2.reindex(common)) / 2
        r = (wmix.shift(1) * df["r_div"] + (1 - wmix.shift(1)) * df["r_bond"]).dropna()
        m = metrics(r)
        rb = metrics((base_w.reindex(common).shift(1) * df["r_div"] +
                      (1 - base_w.reindex(common).shift(1)) * df["r_bond"]).dropna())
        inc.append({"组合": "+" + name, **m, "Δ夏普": m["sharpe"] - rb["sharpe"],
                    "区间": f"{common[0].date()}~{common[-1].date()}"})
        print(f"{'+'+name:28s} CAGR {m['CAGR']:6.2f}%  MDD {m['MDD']:7.2f}%  夏普 {m['sharpe']:.2f} "
              f"(同期利差单独 {rb['sharpe']:.2f}, Δ{m['sharpe']-rb['sharpe']:+.2f})")

    pd.concat([tbl.reset_index().rename(columns={"因子": "项目"}),
               pd.DataFrame(inc).rename(columns={"组合": "项目"})]).to_csv(
        "experiments/_divlow_factor_decomp.csv", index=False)
    print("\nsaved experiments/_divlow_factor_decomp.csv")


if __name__ == "__main__":
    main()
