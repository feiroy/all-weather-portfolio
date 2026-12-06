"""A/B：黄金择时该用哪些指标 —— 回答「XAUUSD 分析报告用的那套指标，值不值得嵌进本项目」。

背景：2026-11-24 的黄金研判报告（outputs/gold/XAUUSD-analysis-20261124.html）用了
8 个指标：MA5/10/20 排列、RSI14、MACD、ATR、布林带分位、CFTC 持仓、ETF/央行购金、美元+实际利率。
本项目黄金 leg 当前只有 SMA75 一条二值开关（backtest.py:_apply_trend_dip，gold_trend）。
本脚本在 leg 层面做三组实证：

  组 1  信号质量：各指标"触发后 N 日"的收益 / 下跌占比 / 期间 MDD（对照全样本基准）
  组 2  开关模拟：把指标落到"黄金 ↔ credit"的开关上，看组合 CAGR/MDD/Sharpe/换手
  组 3  仓位缩放：SMA75 叠加波动率目标，验证 vol 该做开关还是做缩放

结论（2026-11-24 实测）见文件末尾 COMMENTS。

跑法：./myenv/bin/python experiments/_gold_signal_ab.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from allweather.data import load_panel

TRADING_DAYS = 252


def load_leg():
    panel = load_panel(end="2026-11-23")
    df = panel[["gold", "credit"]].dropna()
    return df["gold"].astype(float), df["credit"].astype(float)


def indicators(p: pd.Series) -> dict:
    rg = p.pct_change()
    d = p.diff()
    up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    # gold.csv 只有 close，ATR 用 |日收益| 的 14 日均值折算成价格单位（记为 ATR_c）
    atr14 = rg.abs().rolling(14).mean() * p
    return {
        "sma5": p.rolling(5).mean(),
        "sma10": p.rolling(10).mean(),
        "sma20": p.rolling(20).mean(),
        "sma75": p.rolling(75).mean(),
        "atr14": atr14,
        "rsi14": 100 - 100 / (1 + up / dn.replace(0, np.nan)),
        "sig20": rg.rolling(20).std() * np.sqrt(TRADING_DAYS),
    }


def crossings(cond: pd.Series) -> list[int]:
    """由 False 转 True 的位置索引（事件首次进入）"""
    b = cond.fillna(False).values.astype(bool)
    return (np.where(b[1:] & ~b[:-1])[0] + 1).tolist()


def fwd(p: pd.Series, ids: list[int], h: int) -> tuple[float, float, float]:
    rets, mdds = [], []
    for i in ids:
        seg = p.iloc[i:i + h + 1]
        if len(seg) > 1:
            rets.append(seg.iloc[-1] / seg.iloc[0] - 1)
            mdds.append((seg / seg.iloc[0] - 1).min())
    if not rets:
        return np.nan, np.nan, np.nan
    return float(np.mean(rets)), float(np.mean(np.array(rets) < 0)), float(np.mean(mdds))


def group1_signal_quality(p: pd.Series, ind: dict) -> None:
    print("=" * 104)
    print("组 1：信号质量（触发后 60 日，对照≈全样本基准）")
    print("=" * 104)
    base_m, base_hit, base_mdd = fwd(p, list(range(75, len(p) - 60)), 60)
    print(f"  基准 全样本任意日入场          n={len(p)-135:4d}  均值 {base_m:+7.2%}  "
          f"下跌占比 {base_hit:5.0%}  期间MDD {base_mdd:+7.2%}")
    print()

    cases = [
        ("SMA75 跌破", crossings(p < ind["sma75"])),
        ("MA5<MA10<MA20 空头排列", crossings((ind["sma5"] < ind["sma10"]) & (ind["sma10"] < ind["sma20"]))),
        ("MA5>MA10>MA20 多头排列", crossings((ind["sma5"] > ind["sma10"]) & (ind["sma10"] > ind["sma20"]))),
        ("RSI14 < 30 超卖", crossings(ind["rsi14"] < 30)),
        ("RSI14 > 70 超买", crossings(ind["rsi14"] > 70)),
        ("σ20 > 70 分位 高波", crossings(ind["sig20"].rank(pct=True) > 0.7)),
    ]
    for label, ids in cases:
        ids = [i for i in ids if i > 75]
        m, hit, mdd = fwd(p, ids, 60)
        print(f"  {label:24s} n={len(ids):4d}  均值 {m:+7.2%}  "
              f"下跌占比 {hit:5.0%}  期间MDD {mdd:+7.2%}   "
              f"vs基准 {m-base_m:+.2%} / {hit-base_hit:+.0%}pp")
    print()
    print("  读法：后验收益本身不构成 alpha，必须减去基准。全样本看，没有一个指标")
    print("  的『触发后 60 日收益』显著优于基准 —— 指标的价值不在预测方向。\n")


def _switch(p, c, ind, mode, k=0.5, rsi_floor=35) -> pd.Series:
    """返回 1=持 credit（已离场）, 0=持黄金"""
    sma75, atr, rsi = ind["sma75"], ind["atr14"], ind["rsi14"]
    state, hold = 0, np.zeros(len(p))
    for i in range(75, len(p)):
        px, s, a, r = p.iloc[i], sma75.iloc[i], atr.iloc[i], rsi.iloc[i]
        if mode == "sma75":
            state = 1 if px < s else 0
        elif mode == "hys":
            if state == 0 and px < s - k * a:
                state = 1
            elif state == 1 and px > s + k * a:
                state = 0
        elif mode == "sma_rsi":
            if px < s and (np.isnan(r) or r >= rsi_floor):
                state = 1
            elif px >= s:
                state = 0
        elif mode == "rsi_only":
            if state == 0 and r < 30:
                state = 1
            elif state == 1 and r > 55:
                state = 0
        hold[i] = state
    return pd.Series(hold, index=p.index)


def _stats(w_risk: pd.Series, rg, rc, label) -> dict:
    """w_risk = 黄金权重（0~1）。换手用年化双边权重变化 Σ|Δw|。"""
    w = w_risk.shift(1).fillna(0)
    ret = w * rg.fillna(0) + (1 - w) * rc.fillna(0)
    nv = (1 + ret).cumprod()
    yrs = len(nv) / TRADING_DAYS
    cagr = nv.iloc[-1] ** (1 / yrs) - 1
    mdd = (nv / nv.cummax() - 1).min()
    sh = ret.mean() / ret.std() * np.sqrt(TRADING_DAYS) if ret.std() > 0 else 0
    turn = float((w_risk.diff().abs().sum() / yrs))     # 年化双边换手
    print(f"  {label:30s} CAGR {cagr:6.2%}   MDD {mdd:7.2%}   Sharpe {sh:5.2f}   "
          f"年换手 {turn:5.1f}   黄金暴露 {w.mean():5.1%}")
    return {"label": label, "cagr": cagr, "mdd": mdd, "sharpe": sh, "turn": turn}


def group2_switch(p, c, ind) -> list[dict]:
    print("=" * 104)
    print(f"组 2：开关模拟（{p.index[0].date()} ~ {p.index[-1].date()}，避风港 = credit）")
    print("=" * 104)
    rg, rc = p.pct_change(), c.pct_change()
    _stats(pd.Series(1.0, index=p.index), rg, rc, "纯持黄金（不择时）")
    _stats(pd.Series(0.0, index=p.index), rg, rc, "纯持信用债")
    print()
    rows = [
        _stats(1 - _switch(p, c, ind, "sma75"), rg, rc, "① SMA75（项目现状）"),
        _stats(1 - _switch(p, c, ind, "hys", 0.5), rg, rc, "② SMA75±0.5ATR 滞回"),
        _stats(1 - _switch(p, c, ind, "sma_rsi", rsi_floor=35), rg, rc, "③ SMA75+RSI≥35 过滤"),
        _stats(1 - _switch(p, c, ind, "rsi_only"), rg, rc, "④ 纯 RSI 30/55"),
    ]
    print("\n  相对①的增量：")
    b = rows[0]
    for r in rows[1:]:
        print(f"    {r['label']:28s} ΔCAGR {r['cagr']-b['cagr']:+6.2%}   "
              f"ΔMDD {r['mdd']-b['mdd']:+6.2%}   ΔSharpe {r['sharpe']-b['sharpe']:+5.2f}")
    print("\n  滞回 k 值敏感性：")
    for k in (0.25, 0.5, 1.0, 1.5):
        _stats(1 - _switch(p, c, ind, "hys", k), rg, rc, f"滞回 k={k}")
    print()
    return rows


def group3_vol_target(p, c, ind) -> None:
    print("=" * 104)
    print("组 3：SMA75 + 波动率目标缩放（vol 该做开关还是做缩放）")
    print("=" * 104)
    rg, rc = p.pct_change(), c.pct_change()
    base = _switch(p, c, ind, "sma75").values
    sig = ind["sig20"]
    print(f"  当前 σ20(年化) = {sig.iloc[-1]:.1%}，历史分位 {sig.rank(pct=True).iloc[-1]:.0%}")
    for target in (None, 0.15, 0.18, 0.22):
        w = np.zeros(len(p))
        for i in range(75, len(p)):
            if base[i] == 0:
                if target is None:
                    w[i] = 1.0
                else:
                    s = sig.iloc[i]
                    w[i] = min(max(target / s if s else 1.0, 0.2), 1.0)
        _stats(pd.Series(w, index=p.index), rg, rc,
               "SMA75 开关（现状）" if target is None else f"+ vol target {target:.0%}")
    print()


COMMENTS = """
===================== 2026-11-24 实测结论（双区间） =====================
区间 A = 2006-12 ~ 2026-11（20 年，含 2008 危机）
区间 B = 2014-11 ~ 2026-11（12 年，避开 2013-15 金价熊市）

0) 最重要的发现：组 1 里所有指标的"触发后 60 日收益"都≈或优于基准
   （SMA75 跌破后 +3.37% vs 基准 +2.25%）。这意味着这些指标在"预测方向"上
   没有 alpha。SMA75 开关之所以有效（A: CAGR 8.64% vs 纯持金 7.80%；
   MDD -20.93% vs -46.42%），价值来自**截断尾部回撤 + 复利**，不是判涨跌。
   推论：不要指望拿 RSI/MACD/均线排列去"抓买卖点"，它们只能当风控开关。

1) SMA75 现状（不要推翻）：区间 A 收益 +0.84pp / 回撤改善 25.5pp；
   区间 B 收益 +1.24pp / 回撤改善 18.6pp。两个区间方向一致，是真正的稳健项。

2) 滞回 k=0.5（省换手，但回撤不稳）：
   区间 A  ΔCAGR +0.07%  ΔMDD -3.91%（变差）  年换手 12.1→8.3
   区间 B  ΔCAGR +0.06%  ΔMDD  0.00%（不变）  年换手 11.0→7.9
   收益增量≈0，回撤在一个区间里变差。k=1.0 起 CAGR 明显下滑（A -0.22pp / B -0.51pp），
   k=1.5 崩到 7.03%/9.42%。→ 只作为"降低交易频次"的可选开关，需先用 cost_bp 算净收益。

3) RSI 当"超卖豁免止损"= 有害，两个区间一致：
   区间 A  ΔCAGR +0.08%  ΔMDD -4.74%
   区间 B  ΔCAGR -0.19%  ΔMDD -5.97%
   回撤两区间都恶化。趋势策略里"超卖"不等于"止跌"，豁免止损等于多吃尾部。

4) 纯 RSI 择时 = 明确不可用：A: CAGR 6.76%（纯持金 7.80%）MDD -41.68%；
   B: CAGR 7.98%（纯持金 10.64%）MDD -28.79%。两个区间都跑输，且回撤更大。

5) vol target 是唯一双区间都为正的增量：
   区间 A 15%: CAGR 9.52%(+1.11pp)  MDD -15.05%(+5.88pp)  Sharpe 0.70→0.93
   区间 B 15%: CAGR 11.21%(+0.11pp) MDD -14.51%(+5.19pp)  Sharpe 0.92→1.10
   ⚠ 但项目的 V3-B 已在组合层做逆波动率/RP 权重，leg 层再缩放会**重复计量**，
   导致黄金实际仓位系统性低于目标。要用必须先在组合层跑完整 A/B，不能直接改 leg。

6) 无法自动化的指标（只能人工定性，不进回测）：
   CFTC 持仓（周频，需付费源）、央行购金（季度）、美元指数/实际利率/加息概率（无稳定 API）。
   这三类正是 11-24 那篇黄金报告里权重最高的判断依据，说明"报告结论"和
   "可回测信号"是两套东西：报告能做归因，回测只能做开关。
"""


def main() -> None:
    p_all, c_all = load_leg()
    ind_all = indicators(p_all)
    print(f"\n黄金 leg 全样本：{p_all.index[0].date()} ~ {p_all.index[-1].date()}，{len(p_all)} 个交易日")
    print(f"最新 close={p_all.iloc[-1]:.4f}  SMA75={ind_all['sma75'].iloc[-1]:.4f}  "
          f"偏离 {p_all.iloc[-1]/ind_all['sma75'].iloc[-1]-1:+.2%}  "
          f"RSI14={ind_all['rsi14'].iloc[-1]:.1f}\n")
    group1_signal_quality(p_all, ind_all)

    print("#" * 104)
    print("# 区间稳健性检验：同一套方案换两个起点，看结论会不会翻转")
    print("#" * 104)
    res = {}
    for tag, start in [("全样本 2006-12 起（含 2008 金融危机）", None),
                       ("近 12 年 2014-11 起（避开 2013-15 金价熊市）", "2014-11-13")]:
        print(f"\n>>> {tag}")
        p = p_all if start is None else p_all[p_all.index >= start]
        c = c_all if start is None else c_all[c_all.index >= start]
        ind = indicators(p)
        res[tag] = group2_switch(p, c, ind)
        group3_vol_target(p, c, ind)

    print("#" * 104)
    print("# 稳健性汇总（Δ vs ①现状）")
    print("#" * 104)
    tags = list(res)
    print(f"  {'方案':26s} " + "  ".join(f"{'ΔCAGR':>9s}/{'ΔMDD':>9s}（{t[:8]}）" for t in tags))
    for idx in range(1, 4):
        name = res[tags[0]][idx]["label"]
        cells = []
        for t in tags:
            r, b = res[t][idx], res[t][0]
            cells.append(f"{r['cagr']-b['cagr']:+9.2%}/{r['mdd']-b['mdd']:+9.2%}")
        print(f"  {name:26s} " + "  ".join(cells))
    print()
    print(COMMENTS)


if __name__ == "__main__":
    main()
