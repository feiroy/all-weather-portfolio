"""机构持仓变化能不能预示基金下跌？（用户 2026-11-21 提问）

用项目已有的两份数据对齐做事件研究，不引外部结论：
- 机构 / 个人持有比例与份额：data/holders/funds.csv（半年报，22 只，2004→2026-06）
- 复权净值：holdings.nav_series（场内走净值明细，场外走 fund_lookup 缓存）

每只基金每个报告期 t 算三件事，再看 t 之后的 6 / 12 个月收益：
    比例变化  Δinst_pct   = 机构比例(t) − 机构比例(t−1)
    份额变化  Δinst_share = 机构份额(t) / 机构份额(t−1) − 1     ← 真正「机构买还是卖」
    总份额    Δtotal      = 总份额(t) / 总份额(t−1) − 1         ← 分母被散户撑大就是稀释
另外算一遍「过去 6 个月涨跌 vs 本次比例变化」，看机构是提前卖还是跟着跌卖。

只打印结论需要的表，不出图；跑法：./myenv/bin/python experiments/_holders_signal.py

结论（2026-11-21 实测，404 个「基金 × 报告期」，22 只基金，2013-06 → 2026-06）：
- 全样本 Spearman：Δ机构比例 vs 未来 6 月收益 rho=+0.029（等于没有），
  vs 未来 12 月 +0.085（方向反而是「加仓的后面略好」）。
- 横截面 IC（同一报告期里排名，排除整体涨跌）：6 个月均值 −0.003、13/24 期为正；
  12 个月 +0.084、16/23 期为正 —— 都是噪声级别。
- 极端情形也不灵：机构份额腰斩（< −30%）的 78 个样本，未来 6 月平均 +3.87%，
  和「翻倍 > +30%」的 +4.70% 没区别，下跌概率都约 2 成。
- 原因之一是把「比例」当成了「份额」：机构比例下降的 208 个样本里，有 60 个
  机构份额其实在涨（个人申购把分母撑大，被动稀释）。
- 还有滞后：6/30 的报告 8 月底才出，看到时已经过去两个月。
所以这个指标只能当「结构性风险」看（清盘 / 大额赎回 / 单一机构占比过高），
不能当方向信号用。样本是本人组合的 22 只（债 / 黄金 / 宽基为主，且区间整体上涨），
不能外推到主动股基。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from allweather import holders as HD
from allweather import holdings as HG
from allweather.config import DATA_DIR

NAV_DIR = DATA_DIR / "fund_nav"


def nav_of(code: str) -> pd.Series:
    """复权净值。场内走 holdings.nav_series（已复权）；场外用 fund_nav 缓存的
    「单位净值 + 日增长率」自己 cumprod 出复权序列（单位净值遇分红会掉一截，直接用会低估收益）。"""
    s = HG.nav_series(code)
    if s is not None and len(s):
        return s
    fp = NAV_DIR / f"{code}.csv"
    if not fp.exists():
        return pd.Series(dtype=float)
    d = pd.read_csv(fp, parse_dates=["date"]).dropna(subset=["nav"]).set_index("date").sort_index()
    chg = pd.to_numeric(d["chg"], errors="coerce").fillna(0) / 100
    nav = pd.to_numeric(d["nav"], errors="coerce")
    return ((1 + chg).cumprod() * float(nav.iloc[0])).rename(code)


def nav_on(s: pd.Series, day: pd.Timestamp, tol_days: int = 20):
    """不晚于 day 的最近净值；离得太远（数据没到那里）就当没有，避免把半截区间当完整窗口。"""
    if s is None or not len(s):
        return np.nan
    sub = s[s.index <= day]
    if not len(sub):
        return np.nan
    if (day - sub.index[-1]).days > tol_days:
        return np.nan
    return float(sub.iloc[-1])


def build() -> pd.DataFrame:
    h = HD.load_funds()
    rows = []
    for code, g in h.groupby("代码"):
        g = g.sort_values("日期").reset_index(drop=True)
        s = nav_of(code)
        if s is None or not len(s):
            continue
        for i in range(1, len(g)):
            t, p = g.loc[i], g.loc[i - 1]
            d = pd.Timestamp(t["日期"])
            n0 = nav_on(s, d)
            n6 = nav_on(s, d + pd.Timedelta(days=182))
            n12 = nav_on(s, d + pd.Timedelta(days=365))
            np0 = nav_on(s, pd.Timestamp(p["日期"]))
            rows.append({
                "代码": code, "日期": d,
                "inst_pct": t["机构比例"], "d_pct": t["机构比例"] - p["机构比例"],
                "d_share": (t["机构份额"] / p["机构份额"] - 1) * 100 if p["机构份额"] else np.nan,
                "d_total": (t["总份额"] / p["总份额"] - 1) * 100 if p["总份额"] else np.nan,
                "past6": (n0 / np0 - 1) * 100 if np0 and not np.isnan(np0) else np.nan,
                "fwd6": (n6 / n0 - 1) * 100 if n0 and not np.isnan(n6) else np.nan,
                "fwd12": (n12 / n0 - 1) * 100 if n0 and not np.isnan(n12) else np.nan,
            })
    return pd.DataFrame(rows).dropna(subset=["d_pct"])


def bucket(df: pd.DataFrame, col: str, target: str) -> None:
    bins = [-1e9, -10, -2, 2, 10, 1e9]
    labels = ["< −10", "−10~−2", "−2~+2", "+2~+10", "> +10"]
    b = pd.cut(df[col], bins=bins, labels=labels)
    t = df.groupby(b, observed=False)[target].agg(["count", "mean", "median",
                                                  lambda s: (s > 0).mean() * 100])
    t.columns = ["样本", f"平均{target}", f"中位{target}", "上涨占比%"]
    print(f"\n按 {col} 分组 → {target}")
    print(t.round(2).to_string())


def main():
    df = build()
    print(f"样本：{len(df)} 个「基金 × 报告期」，{df['代码'].nunique()} 只基金，"
          f"{df['日期'].min():%Y-%m} → {df['日期'].max():%Y-%m}")

    print("\n== 相关性（Spearman，不假设线性）")
    for a, b in [("d_pct", "fwd6"), ("d_pct", "fwd12"), ("d_share", "fwd6"),
                 ("d_total", "fwd6"), ("d_pct", "past6")]:
        x = df[[a, b]].dropna()
        r, p = x[a].corr(x[b], method="spearman"), np.nan
        print(f"  {a:8s} vs {b:6s}  rho={r:+.3f}  n={len(x)}")

    # 横截面 IC：同一报告期里给基金排名，看「机构撤得多的」是不是后面跌得多。
    # 这个口径排除掉「整体在同一段时间一起涨」的干扰，比全样本相关性更接近实际用法。
    print("\n== 横截面 IC（同一报告期内 Δ机构比例 排名 vs 未来收益 排名）")
    for target in ("fwd6", "fwd12"):
        ics = []
        for d, g in df.dropna(subset=[target]).groupby("日期"):
            if len(g) < 5:
                continue
            r = g["d_pct"].corr(g[target], method="spearman")
            if not np.isnan(r):
                ics.append(r)
        if ics:
            print(f"  {target}: {len(ics)} 期，IC 均值 {np.mean(ics):+.3f}，"
                  f"为正 {sum(1 for x in ics if x > 0)}/{len(ics)} 期")

    # 极端情形：机构份额腰斩 / 翻倍，后面到底怎么走
    print("\n== 极端情形（机构份额变化，不是比例）")
    x = df.dropna(subset=["d_share", "fwd6"])
    for label, m in [("腰斩 < −30%", x["d_share"] < -30), ("−30%~0", (x["d_share"] >= -30) & (x["d_share"] < 0)),
                     ("0~+30%", (x["d_share"] >= 0) & (x["d_share"] <= 30)), ("翻倍 > +30%", x["d_share"] > 30)]:
        s = x[m]["fwd6"]
        print(f"  {label:12s} n={len(s):3d}  平均 {s.mean():+6.2f}%  中位 {s.median():+6.2f}%  "
              f"下跌占比 {(s < 0).mean() * 100:4.1f}%")

    bucket(df, "d_pct", "fwd6")
    bucket(df, "d_share", "fwd6")
    bucket(df, "d_pct", "fwd12")

    # 比例下降但机构份额上升 = 被散户稀释，不是机构在卖
    x = df.dropna(subset=["d_share"])
    dil = x[(x["d_pct"] < 0) & (x["d_share"] > 0)]
    sell = x[(x["d_pct"] < 0) & (x["d_share"] < 0)]
    print(f"\n比例下降的 {len(x[x['d_pct'] < 0])} 个样本里："
          f"机构份额其实在涨（被稀释）{len(dil)} 个，机构真的在卖 {len(sell)} 个")
    print(f"  稀释组 未来6月平均 {dil['fwd6'].mean():+.2f}%（中位 {dil['fwd6'].median():+.2f}%）")
    print(f"  真卖组 未来6月平均 {sell['fwd6'].mean():+.2f}%（中位 {sell['fwd6'].median():+.2f}%）")

    # 逐只：机构比例趋势 vs 同期净值，避免「平均」掩盖个股差异
    print("\n逐只：最近三期机构比例变化 与 同期净值变化")
    for code, g in df.groupby("代码"):
        g = g.sort_values("日期")
        last = g.iloc[-1]
        print(f"  {code}  {last['日期']:%Y-%m}  机构比例 {last['inst_pct']:.2f}% "
              f"({last['d_pct']:+.2f}pp)  机构份额 {last['d_share']:+.1f}%  "
              f"未来6月 {last['fwd6'] if not np.isnan(last['fwd6']) else float('nan'):+.2f}%")


if __name__ == "__main__":
    main()
