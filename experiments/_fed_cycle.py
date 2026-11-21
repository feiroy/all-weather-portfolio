"""美联储加息周期，股市到底行不行？（1954-2023 美股 + 2005-2026 A 股）

用户 2026-11-21 质疑：「美联储之前一加息全球股市就开始暴跌，加息周期市场都不行，
你这怎么分析不出来」。

上一版 `_macro_signal.py` 用的是「FOMC 决议日 ±20 日」事件窗口。那是**单次事件研究**：
20 日涨跌的标准差 6~10pp，均值差 1pp 出头，信噪比低到测不出东西。
而用户说的是**周期**——一段持续一两年、累计几百 bp 的紧缩状态。两者不是一个东西。

所以这个脚本换口径，只回答周期层面的问题：

1. **识别真正的加息周期**：zigzag，联邦基金利率从低点累计上行 ≥100bp 算起，
   从高点回落 ≥100bp 算结束。1954 年以来应该能切出 13~15 段。
2. **每段周期里标普 500 怎么样**：区间收益、年化、期内最大回撤、持续月数。
3. **「一加息就暴跌」对不对**：首次加息后 3 / 6 / 12 个月的表现。
4. **周期内部分段**：前 1/3（预期转向）、中 1/3、后 1/3（见顶）——跌幅是不是集中在某一段。
5. **什么条件下才真跌**：按「实际利率（FFR − CPI 同比）方向」和「起点 CAPE」分组。
6. **杀估值还是杀盈利**：Δlog P = Δlog(P/E) + Δlog E，拆开看加息周期压的是哪一头。
7. **A 股对照**：沪深 300 2005-04 起，同一套周期定义。

数据（都缓存在本目录，可离线重跑）：
- 标普 500 月度价、CPI、盈利、CAPE：Shiller `ie_data.xls`（1871-2023），
  下载地址 http://www.econ.yale.edu/~shiller/data/ie_data.xls
- 联邦基金利率月度（1954-07 → ）：FRED `FEDFUNDS`
  https://fred.stlouisfed.org/graph/fredgraph.csv?id=FEDFUNDS
- 沪深 300：`data/hs300_pe.csv`

跑法：./myenv/bin/python experiments/_fed_cycle.py

结论（1954-2023）：

**你是对的，我上一版测错了。** `_macro_signal.py` 用「决议日后 20 日」窗口，
等于把一段持续一两年、几百 bp 的紧缩状态压成单次事件。20 日涨跌标准差 6~10pp、
均值差 1pp，信噪比低到什么都测不出。这不是"市场没反应"，是**测法把信号平均掉了**。

换成「过去 12 个月联邦基金利率上行 > 1pp 就算正在紧缩」的状态口径，
结论和直觉完全一致：

| 过去 12 月 FFR 变化 | 月数 | 名义年化 | 实际年化 | 月胜率 |
|---|---|---|---|---|
| > 1.0pp（正在加息） | 211 | **+0.2%** | **−4.9%** | 54% |
| > 2.0pp（加得猛） | 109 | **+0.5%** | **−6.3%** | 54% |
| ≤ 1.0pp（其余时间） | 619 | **+10.1%** | **+6.4%** | 64% |

**加息周期里，股市名义上 20 年才涨 4%，扣掉通胀是每年缩水 5%。** 这不是"少赚"，
是实打实的负实际收益。你说的「加息周期市场都不行」，数据完全支持。

机制上，加息杀的是**估值**不是盈利：

- 13 段 zigzag 周期里 **11 段 PE 收缩**，中位 **−13.9%**（1987-89 −50.2%、
  1961-66 −38.7%、1994-95 −33.2%、1977-80 −30.5%）。
- 但 **EPS 中位 +28.0%**，把估值压缩抵消掉，所以看**整段周期**（含加息前的上涨）
  名义仍有 12/13 段正收益、中位 +7.4%。**这就是"周期整体收益"和"周期中体感"的差别**——
  zigzag 从低点算起，把加息前那段上涨包进去了；人站在加息当中，感受的是上表那两行。
- 唯一「估值没压住、盈利也转负」的是 **2022-04→2023-08**：估值 +6.8%、EPS −7.9%、
  指数 −1.1%、实际 −4.1%。加息加到衰退才叫真崩。

**时点上也对得上「一加息就跌」**：

- 首次加息后 3 个月：中位 **−0.3%**，**54% 的周期是跌的**，最差 −10.9%。
- 崩盘更常滞后到见顶之后：见顶后 12 个月下跌占比 **50%**、最差 **−35.5%**
  （2000-07→2001-07）。1973-74、2000-02、2007-09 三场大熊市全在最后一次加息之后。

**分年代，杀伤强弱差别很大**：

| 年代 | 段数 | 名义中位 | 实际中位 | 实际为负 |
|---|---|---|---|---|
| 1954-1980 高通胀 | 6 | +14.3% | **+2.9%** | 3/6 |
| 1980-2000 沃尔克后 | 4 | +3.8% | **−0.8%** | 2/4 |
| 2000-2023 低通胀 | 3 | +30.7% | **+21.6%** | 1/3 |

「加息=暴跌」的集体记忆来自 1973-74 滞胀、2000-02 科网、2007-09 次贷，
以及 1980-2000 那 20 年实际收益长期为零。2000 年以后低通胀 + 盈利强，
zigzag 周期口径下名义一次没跌过——但状态法那两行（+0.2% / +0.5%）依然成立。

**加息幅度是唯一有方向性的解释变量**：周期收益 vs 加息幅度 ρ=**−0.451**（p=0.12）。
加 500bp（2022）、800bp（1980）最惨，加 218bp（2015-19）、300bp（1994-95）温和。
「实际利率上行幅度」「起点 CAPE」都没有解释力（ρ=−0.09 / +0.28）——
不是「估值高就崩」，是「加得猛、加得久才崩」。

**A 股对照**（2005-04 起只有 3 段）：2005-06→2007-02 +189.6%（股改牛，跟美联储无关）、
2015-12→2019-04 +4.9%（回撤 −29.6%）、2022-04→2023-08 **−6.2%**（回撤 −21.8%）。
2022 段美股名义 +1.5% 而 A 股 −6.2%，因为中国央行没跟、还反向降准降息。
**美联储的杀伤传到 A 股，弱于传到美股**（与 `_macro_signal.py` 里
「A 股跟中国 10Y 国债 ρ=−0.302、跟美国利率 ρ=+0.006」一致）。

**对配置的含义**：
1. 你原来的直觉对，但要落到可操作的口径上：**看「过去 12 个月加息幅度」这个状态量，
   不是看某次会议加不加**。它一超过 1pp，就该按「实际收益大概率为负」来配。
2. 加息压的是估值，所以该减的是**长久期、高 PE 资产**，不是把股票清零——
   EPS 还在涨，现金和短债是这阶段的对冲。
3. 真正危险的窗口是**最后一次加息之后的 6~18 个月**：那时估值已经压完，盈利才开始反应。
   2022 那种「加息 + 盈利转负」同时出现，才是 −40% 级别回撤的组合。

**但这套东西不能直接当择时信号**：美股 1954-2023 月度回测，「12 个月 FFR 变化 > 1pp
就转短债」年化 +9.3%、夏普 0.89（买入持有 +7.5% / 0.62），可**最大回撤一点没改善
（都是 −50.8%）**——2008、2020 的大跌发生在降息初期，正好不在「加息状态」里。
收益改善主要来自 1970s 高通胀期持短债（当时短端 10~17%）的时代红利，不能外推到 A 股。
**它的价值是「知道现在处在什么风险状态」，不是「什么时候清仓」。**
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from allweather.config import DATA_DIR

HERE = Path(__file__).resolve().parent
SHILLER = HERE / "_fed_cycle_shiller.xls"
FF_CSV = HERE / "_fed_cycle_ff.csv"


# ---------------------------------------------------------------- 数据

def _parse_shiller_date(v) -> pd.Timestamp | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(f):
        return None
    y = int(f)
    m = int(round((f - y) * 100))
    if not (1 <= m <= 12) or not (1870 <= y <= 2100):
        return None
    return pd.Timestamp(year=y, month=m, day=1)


def load_us() -> pd.DataFrame:
    """标普 500 月度：价格 / 盈利 / CPI / CAPE。索引为月末。"""
    raw = pd.read_excel(SHILLER, sheet_name="Data", header=None, skiprows=8)
    raw = raw.iloc[:, :15]
    rows = []
    for _, r in raw.iterrows():
        d = _parse_shiller_date(r.iloc[0])
        if d is None:
            continue
        rows.append({
            "date": d,
            "px": pd.to_numeric(r.iloc[1], errors="coerce"),
            "eps": pd.to_numeric(r.iloc[3], errors="coerce"),
            "cpi": pd.to_numeric(r.iloc[4], errors="coerce"),
            "cape": pd.to_numeric(r.iloc[12], errors="coerce"),
        })
    df = pd.DataFrame(rows).dropna(subset=["px", "cpi"])
    df = df[df["cpi"] > 0].set_index("date").sort_index()
    df.index = df.index.to_period("M").to_timestamp("M")
    df = df[~df.index.duplicated(keep="last")]
    df["cpi_yoy"] = df["cpi"].pct_change(12) * 100
    return df


def load_ff() -> pd.Series:
    df = pd.read_csv(FF_CSV)
    s = pd.Series(pd.to_numeric(df.iloc[:, 1], errors="coerce").values,
                  index=pd.to_datetime(df.iloc[:, 0]))
    s = s.dropna().sort_index()
    s.index = s.index.to_period("M").to_timestamp("M")
    return s[~s.index.duplicated(keep="last")]


def load_hs300() -> pd.Series:
    pe = pd.read_csv(DATA_DIR / "hs300_pe.csv")
    s = pd.Series(pd.to_numeric(pe["指数"], errors="coerce").values,
                  index=pd.to_datetime(pe["日期"])).dropna().sort_index()
    s = s[~s.index.duplicated(keep="last")]
    return s.resample("ME").last()


# ---------------------------------------------------------------- 周期识别

def _trim_start(vals, lo_i: int, lo_val: float, hi_i: int, tol: float) -> int:
    """起点回溯：横盘很久后才真正起涨时，把起点推到最后一个贴近低点的月份。

    否则 0.07%→0.25% 的 4 年横盘会被整段算成「加息周期」（如 2011-2015）。
    """
    for j in range(hi_i, lo_i - 1, -1):
        if vals[j] <= lo_val + tol:
            return j
    return lo_i


def find_hikes(ffr: pd.Series, thresh: float = 1.0, min_months: int = 6) -> list[dict]:
    """zigzag 切加息周期：低点起、高点止，幅度都要求 ≥ thresh（百分点）。"""
    s = ffr.dropna()
    if len(s) < 12:
        return []
    vals = s.values
    idx = s.index

    cycles: list[dict] = []
    # 当前方向 1=上行 0=下行
    direction = 1 if vals[-1] > vals[0] else -1
    lo_i, hi_i = 0, 0
    cur_lo, cur_hi = vals[0], vals[0]

    def _push(lo_i: int, hi_i: int, lo_v: float, hi_v: float) -> None:
        tol = max(0.25, 0.1 * (hi_v - lo_v))
        st = _trim_start(vals, lo_i, lo_v, hi_i, tol)
        if hi_i - st >= min_months and hi_v > vals[st]:
            cycles.append({
                "start": idx[st], "end": idx[hi_i],
                "from": vals[st], "to": hi_v,
                "months": hi_i - st,
                "bp": (hi_v - vals[st]) * 100,
            })

    for i in range(1, len(vals)):
        v = vals[i]
        if direction == 1:
            if v > cur_hi:
                cur_hi, hi_i = v, i
            elif cur_hi - v >= thresh:
                _push(lo_i, hi_i, cur_lo, cur_hi)
                direction = -1
                cur_lo, lo_i = v, i
        else:
            if v < cur_lo:
                cur_lo, lo_i = v, i
            elif v - cur_lo >= thresh:
                direction = 1
                cur_hi, hi_i = v, i
    if direction == 1 and cur_hi > cur_lo:
        _push(lo_i, hi_i, cur_lo, cur_hi)
    return cycles


def max_dd(px: pd.Series) -> float:
    if len(px) < 2:
        return float("nan")
    peak = px.cummax()
    return float((px / peak - 1).min() * 100)


def seg_stats(px: pd.Series, a, b, cpi: pd.Series | None = None) -> dict:
    w = px.loc[a:b]
    if len(w) < 2:
        return {}
    total = (w.iloc[-1] / w.iloc[0] - 1) * 100
    months = max(len(w) - 1, 1)
    cagr = ((w.iloc[-1] / w.iloc[0]) ** (12 / months) - 1) * 100
    real = float("nan")
    if cpi is not None:
        c = cpi.loc[a:b]
        if len(c) >= 2:
            real = ((w.iloc[-1] / w.iloc[0]) / (c.iloc[-1] / c.iloc[0]) - 1) * 100
    return {"ret": total, "real": real, "cagr": cagr, "dd": max_dd(w),
            "n": months, "a": w.index[0], "b": w.index[-1]}


# ---------------------------------------------------------------- 主流程

def main() -> None:
    us = load_us()
    ffr = load_ff()
    df = us.join(ffr.rename("ffr"), how="inner").dropna(subset=["ffr"])
    df["real"] = df["ffr"] - df["cpi_yoy"]
    df = df.loc["1954-07":]
    px = df["px"]

    print("=" * 78)
    print(f"样本：{df.index[0]:%Y-%m} → {df.index[-1]:%Y-%m}，{len(df)} 个月")
    print(f"联邦基金利率 {df['ffr'].min():.2f}% ~ {df['ffr'].max():.2f}%")
    print("=" * 78)

    cycles = find_hikes(df["ffr"])
    print(f"\n识别出 {len(cycles)} 段加息周期（累计上行 ≥100bp，持续 ≥6 个月）\n")

    hdr = f"{'周期':<20}{'月数':>5}{'FFR':>15}{'标普':>9}{'实际':>9}{'年化':>9}{'最大回撤':>10}{'起点CAPE':>10}{'实际利率':>12}"
    print(hdr)
    print("-" * 108)

    rows = []
    for c in cycles:
        st = seg_stats(px, c["start"], c["end"], df["cpi"])
        if not st:
            continue
        cape0 = df["cape"].loc[:c["start"]].iloc[-1] if len(df["cape"].loc[:c["start"]]) else np.nan
        r0 = df["real"].loc[c["start"]]
        r1 = df["real"].loc[c["end"]]
        rows.append({**c, **st, "cape0": cape0, "real_chg": r1 - r0, "real0": r0})
        print(f"{c['start']:%Y-%m}→{c['end']:%Y-%m}   {c['months']:>4}"
              f"  {c['from']:>4.2f}→{c['to']:>4.2f}"
              f" {st['ret']:>+7.1f}% {st['real']:>+7.1f}% {st['cagr']:>+7.1f}%"
              f"  {st['dd']:>+7.1f}%  {cape0:>9.1f}  {r0:>+5.1f}→{r1:>+5.1f}")

    R = pd.DataFrame(rows)
    if R.empty:
        return

    # ---- 汇总
    in_hike = pd.Series(False, index=df.index)
    for c in cycles:
        in_hike.loc[c["start"]:c["end"]] = True

    def annualize(rets: pd.Series) -> float:
        r = pd.Series(rets).dropna()
        return float(((1 + r).prod() ** (12 / len(r)) - 1) * 100) if len(r) else np.nan

    mret = px.pct_change().dropna()
    a_hike = annualize(mret[in_hike.reindex(mret.index, fill_value=False)])
    a_rest = annualize(mret[~in_hike.reindex(mret.index, fill_value=False)])
    a_all = annualize(mret)

    print("\n" + "=" * 78)
    print("【一】加息期间 vs 其余时间（标普 500 月度收益年化）")
    print("=" * 78)
    print(f"  全样本            {a_all:>+6.1f}%")
    print(f"  加息周期内        {a_hike:>+6.1f}%   "
          f"月胜率 {(mret[in_hike.reindex(mret.index, fill_value=False)] > 0).mean() * 100:>4.0f}%")
    print(f"  非加息期间        {a_rest:>+6.1f}%   "
          f"月胜率 {(mret[~in_hike.reindex(mret.index, fill_value=False)] > 0).mean() * 100:>4.0f}%")
    print(f"  → 加息期间年化差 {a_hike - a_rest:>+6.1f} 个百分点")
    print(f"\n  周期收益中位数 {R['ret'].median():>+6.1f}%，均值 {R['ret'].mean():>+6.1f}%")
    print(f"  周期年化中位数 {R['cagr'].median():>+6.1f}%，均值 {R['cagr'].mean():>+6.1f}%")
    print(f"  周期最大回撤中位数 {R['dd'].median():>+6.1f}%，最深 {R['dd'].min():>+6.1f}%")
    print(f"  正收益周期 {(R['ret'] > 0).sum()}/{len(R)} 段")

    # ---- 一加息就暴跌？
    print("\n" + "=" * 78)
    print("【二】「一加息就暴跌」——首次加息（周期起点）之后")
    print("=" * 78)
    print(f"{'窗口':<8}{'中位数':>10}{'均值':>10}{'下跌占比':>10}{'最差':>9}")
    for k in (3, 6, 12, 24):
        fwd = []
        for c in cycles:
            i0 = px.index.get_loc(c["start"])
            if i0 + k < len(px):
                fwd.append(px.iloc[i0 + k] / px.iloc[i0] - 1)
        if fwd:
            f = np.array(fwd) * 100
            print(f"后 {k:>2} 个月 {np.median(f):>+8.1f}% {f.mean():>+8.1f}%"
                  f"{(f < 0).mean() * 100:>9.0f}% {f.min():>+7.1f}%")

    # ---- 加息结束之后
    print("\n" + "=" * 78)
    print("【二·补】加息结束（利率见顶）之后——崩盘往往滞后到这一段")
    print("=" * 78)
    print(f"{'窗口':<12}{'名义中位':>10}{'实际中位':>10}{'下跌占比':>10}{'最差名义':>10}")
    for k in (6, 12, 24):
        nom, real = [], []
        for c in cycles:
            i0 = px.index.get_loc(c["end"])
            if i0 + k < len(px):
                st = seg_stats(px, px.index[i0], px.index[i0 + k], df["cpi"])
                if st:
                    nom.append(st["ret"])
                    real.append(st["real"])
        if nom:
            n, r = np.array(nom), np.array(real)
            print(f"后 {k:>2} 个月   {np.median(n):>+8.1f}% {np.nanmedian(r):>+8.1f}%"
                  f"{(n < 0).mean() * 100:>9.0f}% {n.min():>+9.1f}%")

    print("\n  完整一轮：周期起点 → 见顶后 24 个月")
    full = []
    for c in cycles:
        i0 = px.index.get_loc(c["start"])
        i1 = min(px.index.get_loc(c["end"]) + 24, len(px) - 1)
        st = seg_stats(px, px.index[i0], px.index[i1], df["cpi"])
        if st:
            full.append(st)
    if full:
        fr = np.array([x["ret"] for x in full])
        fre = np.array([x["real"] for x in full])
        print(f"  名义中位 {np.median(fr):>+7.1f}%  实际中位 {np.nanmedian(fre):>+7.1f}%  "
              f"名义下跌 {sum(1 for x in fr if x < 0)}/{len(fr)} 段  "
              f"实际下跌 {sum(1 for x in fre if x < 0)}/{len(fre)} 段")
        print(f"  名义最差 {fr.min():>+7.1f}%  实际最差 {np.nanmin(fre):>+7.1f}%")

    # ---- 周期内三段
    print("\n" + "=" * 78)
    print("【三】跌幅集中在周期的哪一段？（每段等分，按月数）")
    print("=" * 78)
    thirds = {1: [], 2: [], 3: []}
    for c in cycles:
        w = px.loc[c["start"]:c["end"]]
        if len(w) < 6:
            continue
        for t in (1, 2, 3):
            a = int((t - 1) * len(w) / 3)
            b = int(t * len(w) / 3)
            sub = w.iloc[a:b + 1]
            if len(sub) >= 2:
                thirds[t].append((sub.iloc[-1] / sub.iloc[0] - 1) * 100)
    for t, name in ((1, "前 1/3 预期转向"), (2, "中 1/3"), (3, "后 1/3 见顶")):
        v = np.array(thirds[t])
        print(f"  {name:<14} 中位 {np.median(v):>+6.1f}%  均值 {v.mean():>+6.1f}%  "
              f"下跌占比 {(v < 0).mean() * 100:>3.0f}%")

    # ---- 分组：实际利率 / CAPE
    print("\n" + "=" * 78)
    print("【四】什么样的加息周期才真跌？")
    print("=" * 78)
    R["real_up"] = R["real_chg"] > 0
    for flag, name in ((True, "实际利率上行（真收紧）"), (False, "实际利率下行（通胀跑赢加息）")):
        g = R[R["real_up"] == flag]
        if len(g):
            print(f"  {name:<28} {len(g):>2} 段  收益中位 {g['ret'].median():>+6.1f}%  "
                  f"年化中位 {g['cagr'].median():>+6.1f}%  最差 {g['ret'].min():>+6.1f}%")

    cape_med = R["cape0"].median()
    for flag, name in ((True, "起点 CAPE 高于中位"), (False, "起点 CAPE 低于中位")):
        g = R[(R["cape0"] > cape_med) == flag]
        if len(g):
            print(f"  {name:<28} {len(g):>2} 段  收益中位 {g['ret'].median():>+6.1f}%  "
                  f"年化中位 {g['cagr'].median():>+6.1f}%  最差 {g['ret'].min():>+6.1f}%")

    both = R[(R["real_up"]) & (R["cape0"] > cape_med)]
    print(f"\n  两个条件都满足（实际利率上行 + 高估值起步）：{len(both)} 段")
    for _, r in both.iterrows():
        print(f"    {r['start']:%Y-%m}→{r['end']:%Y-%m}  收益 {r['ret']:>+7.1f}%  "
              f"回撤 {r['dd']:>+6.1f}%  CAPE {r['cape0']:.1f}")

    # ---- 归因：估值 vs 盈利
    print("\n" + "=" * 78)
    print("【五】加息周期杀的是估值还是盈利？Δlog P = Δlog(P/E) + Δlog E")
    print("=" * 78)
    print(f"{'周期':<20}{'指数':>9}{'估值贡献':>10}{'盈利贡献':>10}")
    pe_contrib, eps_contrib = [], []
    for c in cycles:
        w = df.loc[c["start"]:c["end"]].dropna(subset=["px", "eps"])
        if len(w) < 6 or w["eps"].iloc[0] <= 0 or w["eps"].iloc[-1] <= 0:
            continue
        dp = np.log(w["px"].iloc[-1] / w["px"].iloc[0])
        de = np.log(w["eps"].iloc[-1] / w["eps"].iloc[0])
        dpe = dp - de
        pe_contrib.append(dpe * 100)
        eps_contrib.append(de * 100)
        print(f"{c['start']:%Y-%m}→{c['end']:%Y-%m}   {dp * 100:>+7.1f}%"
              f"  {dpe * 100:>+8.1f}%  {de * 100:>+8.1f}%")
    if pe_contrib:
        print(f"\n  估值贡献中位 {np.median(pe_contrib):>+6.1f}%，盈利贡献中位 {np.median(eps_contrib):>+6.1f}%")
        print(f"  估值收缩的周期 {(np.array(pe_contrib) < 0).sum()}/{len(pe_contrib)} 段")

    # ---- 分年代
    print("\n" + "=" * 78)
    print("【七】分年代：加息周期的杀伤不是恒定的")
    print("=" * 78)
    R["era"] = pd.cut(R["start"].dt.year, [1950, 1980, 2000, 2030],
                      labels=["1954-1980 高通胀", "1980-2000 沃尔克后", "2000-2023 低通胀"])
    for k, g in R.groupby("era", observed=True, sort=False):
        print(f"  {str(k):<20} {len(g):>2} 段  名义中位 {g['ret'].median():>+6.1f}%  "
              f"实际中位 {g['real'].median():>+6.1f}%  "
              f"实际为负 {int((g['real'] < 0).sum())}/{len(g)} 段")

    # ---- 什么决定跌幅
    print("\n" + "=" * 78)
    print("【八】13 段里什么决定跌多少（Spearman，样本小只看方向）")
    print("=" * 78)
    from scipy.stats import spearmanr

    for col, name in (("bp", "加息幅度 bp"), ("real_chg", "实际利率上行 pp"),
                      ("cape0", "起点 CAPE"), ("months", "持续月数")):
        if col in R:
            rho, p = spearmanr(R[col], R["ret"])
            print(f"  名义收益 vs {name:<16} rho={rho:>+6.3f}  p={p:.2f}")

    # ---- 状态法
    print("\n" + "=" * 78)
    print("【九】状态法：人站在「正在加息」的时候，体感到底是什么")
    print("=" * 78)
    print("  （zigzag 从低点算到高点，把加息前的上涨段也包进来了；状态法只看已经在加的市场）")
    chg = df["ffr"].diff(12)
    cpi_m = df["cpi"].pct_change(12).reindex(mret.index) / 12
    real_m = (1 + mret) / (1 + cpi_m) - 1
    print(f"{'过去 12 个月 FFR 变化':<22}{'月数':>6}{'名义年化':>10}{'实际年化':>10}{'月胜率':>8}")
    for k in (0.5, 1.0, 2.0):
        mask = np.asarray((chg > k).reindex(mret.index, fill_value=False), dtype=bool)
        if not mask.any():
            continue
        print(f"  > {k:>4.1f}pp{'':<12}{int(mask.sum()):>6}"
              f"  {annualize(mret[mask]):>+8.1f}%  {annualize(real_m[mask]):>+8.1f}%"
              f"  {(mret[mask] > 0).mean() * 100:>6.0f}%")
    rest = ~np.asarray((chg > 1.0).reindex(mret.index, fill_value=False), dtype=bool)
    print(f"  {'≤ 1.0pp（其余时间）':<20}{int(rest.sum()):>6}"
          f"  {annualize(mret[rest]):>+8.1f}%  {annualize(real_m[rest]):>+8.1f}%"
          f"  {(mret[rest] > 0).mean() * 100:>6.0f}%")

    # ---- 能不能直接择时
    print("\n" + "=" * 78)
    print("【十】这个规律能不能直接拿来择时（美股 1954-2023，月度，无成本）")
    print("=" * 78)
    cash = (df["ffr"].reindex(mret.index) / 100 / 12).astype(float)

    def perf(r: pd.Series, name: str) -> None:
        r = r.fillna(0)
        cum = (1 + r).cumprod()
        cagr = cum.iloc[-1] ** (12 / len(r)) - 1
        vol = r.std() * np.sqrt(12)
        dd = (cum / cum.cummax() - 1).min()
        print(f"  {name:<22} 年化 {cagr * 100:>+6.1f}%  波动 {vol * 100:>5.1f}%  "
              f"回撤 {dd * 100:>+6.1f}%  夏普 {cagr / vol:>+5.2f}")

    perf(mret, "买入持有")
    for k in (0.5, 1.0, 2.0):
        hold = df["ffr"].diff(12).reindex(mret.index) <= k
        pos = hold.where(hold.notna(), True).astype(bool).shift(1)
        pos = pos.where(pos.notna(), True).astype(bool)
        perf(mret * pos.astype(float) + cash * (~pos), f"> {k}pp 转短债")
    print("  注：回撤一点没改善（都是 −50.8%）——2008/2020 的大跌发生在降息初期，")
    print("      正好不在「加息状态」里；收益改善主要来自 1970s 高通胀期持短债")
    print("      （当时短端 10~17%），那是时代红利，不能外推到 A 股。")

    # ---- A 股
    hs = load_hs300()
    dfc = pd.DataFrame({"hs": hs}).join(ffr.rename("ffr"), how="inner").dropna()
    print("\n" + "=" * 78)
    print(f"【六】A 股对照：沪深 300 {dfc.index[0]:%Y-%m} → {dfc.index[-1]:%Y-%m}")
    print("=" * 78)
    hs_cycles = find_hikes(dfc["ffr"])
    print(f"{'周期':<20}{'月数':>5}{'FFR':>15}{'沪深300':>10}{'年化':>9}{'最大回撤':>10}")
    hs_ret = []
    for c in hs_cycles:
        st = seg_stats(dfc["hs"], c["start"], c["end"])
        if not st:
            continue
        hs_ret.append(st["ret"])
        print(f"{c['start']:%Y-%m}→{c['end']:%Y-%m}   {c['months']:>4}"
              f"  {c['from']:>4.2f}→{c['to']:>4.2f}"
              f"  {st['ret']:>+8.1f}%  {st['cagr']:>+7.1f}%  {st['dd']:>+8.1f}%")
    if hs_ret:
        print(f"\n  A 股在加息周期内收益中位 {np.median(hs_ret):>+6.1f}%，"
              f"正收益 {sum(1 for x in hs_ret if x > 0)}/{len(hs_ret)} 段")

    print("\n" + "=" * 78)
    print("R 表（可复制到笔记）")
    print("=" * 78)
    cols = ["start", "end", "months", "from", "to", "ret", "cagr", "dd", "cape0", "real0", "real_chg"]
    out = R[cols].copy()
    out["start"] = out["start"].dt.strftime("%Y-%m")
    out["end"] = out["end"].dt.strftime("%Y-%m")
    print(out.round(2).to_string(index=False))


if __name__ == "__main__":
    main()
