"""宏观政策对 A 股到底有没有用：货币、信用、财政（数据能到哪算到哪）

用户 2026-11-21（接在「加息周期」之后）：「宏观政策对股市影响呢」。

上一轮 `_fed_cycle.py` 的教训是：**事件窗口信噪比太低，状态量才有信息**。
这个脚本对国内政策沿用同一套方法论：

1. **事件法**（只用来报告信噪比，不下结论）：降准 / 提准 / 降息 / 加息之后
   T+1、T+5、T+20、T+60、T+120 的沪深 300 表现，附标准差和胜率。
2. **状态法**（结论靠这个）：
   - M1−M2 剪刀差（经典 A 股领先指标）
   - 社融存量同比（信用脉冲）
   - 实际利率（1 年期 LPR/贷款基准 − CPI 同比）
   - M2 同比
   每个状态量分档看未来 6 / 12 个月收益。
3. **货币 × 信用四象限**：宽货币宽信用 / 宽货币紧信用 / 紧货币宽信用 / 紧货币紧信用。
4. **政策底与市场底**：降准降息密集期之后，市场还要跌多久、跌多深。
5. **能不能择时**：拿最好的状态信号做回测，和买入持有比。

数据（缓存在本目录，可离线重跑）：
- 沪深 300：`data/hs300_pe.csv`（2005-04 起日频）
- 存款准备金率调整 58 次：akshare `macro_china_reserve_requirement_ratio`（2007-01 起）
- 1 年期 LPR / 贷款基准利率：akshare `macro_china_lpr`
- 社融增量：akshare `macro_china_shrzgm`（2015-01 起）
- M0/M1/M2：akshare `macro_china_money_supply`（2008-01 起）
- CPI 同比：akshare `macro_china_cpi`（2008-01 起）

**财政拿不到**：akshare 没有财政部月度支出序列（`macro_china_fiscal_revenue` 不存在，
`macro_china_bond_public` 接口报 KeyError）。所以财政这块只能定性，或者用信用里的
政府债券部分近似——社融表没有政府债券分项。这是本次分析的明确缺口。

跑法：./myenv/bin/python experiments/_policy_signal.py

结论：

**1. 单次政策动作，测不出东西。**

| 事件 | 次数 | T+1 均值 | T+1 标准差 | T+5 胜率 | T+120 中位 |
|---|---|---|---|---|---|
| 降准 | 27 | +0.2% | 2.3% | 67% | +2.0% |
| 提准 | 28 | −0.5% | 2.8% | 43% | **−13.2%** |
| 降息 | 34 | −0.2% | 2.3% | 38% | +2.4% |
| 加息 | 19 | **+1.1%** | 1.5% | 84% | −2.8% |

降准次日均值 +0.2%、标准差 2.3% —— 信噪比 1:10，方向对但没法用。原因是**政策早被预期**：
国常会先吹风、MLF 先放量，等到降准落地时已经 price in。
「加息后次日涨」胜率 84% 也不奇怪：中国的加息是**滞后确认**（2006-07、2010 都是经济过热、
股市在涨的时候加），不是紧缩的起点。

**2. 状态法有信息，但要分清「水平」和「变化」。**

| 状态量 | 未来 12 月 rho | 最好一档 | 最差一档 |
|---|---|---|---|
| **信用脉冲**（社融同比 12 月变化） | **+0.221** (p=0.02) | +6.5%（胜率 63%） | −4.1%（48%） |
| 社融存量同比（水平） | −0.108 (p=0.24) | — 非单调，**无预测力** — | — |
| **M1−M2 剪刀差** | **−0.270** (p=0.00) | **+9.5%（70%）** | −3.1%（41%） |
| M2 同比 | −0.166 (p=0.01) | +10.6%（67%） | −3.7%（43%） |
| 实际利率（1Y − CPI） | +0.094 (p=0.17) | — 不显著 — | — |

**社融的「水平」没用，「变化」才有用**。存量同比高说明过去一年一直在放水，市场早反应完了；
真正有信息的是它**转向的斜率**（信用脉冲）。这条修正掉了「社融同比越高越好」的直觉。

**注意重叠**：未来 12 个月收益逐月滚动，相邻观测重叠 11 个月，有效独立样本约等于
行数 ÷ 12（215 个月 ≈ 18 个独立观测）。所以上面的 p 值偏乐观，**rho 方向可看，强度要打折**。

**四象限（实际利率 × 社融存量同比，按中位切）**：

| | 宽信用 | 紧信用 |
|---|---|---|
| **宽货币** | **+15.6%**（胜率 74%，n=38） | −0.3%（45%，n=20） |
| **紧货币** | **−8.9%**（胜率 29%，n=21） | +9.4%（68%，n=40） |

- **宽货币 + 宽信用 = +15.6%、胜率 74%**，是唯一明显好的格子。
- **紧货币 + 宽信用 = −8.9%、胜率 29%**，最差。信用还在扩但货币已经收了，
  通常是通胀压力下的政策转向（2010-11、2017），这个组合最危险。
- 宽货币 + 紧信用 = −0.3%：钱放出来了但没人借（2018、2022），流动性陷阱。
- 紧货币 + 紧信用 = +9.4%：双紧往往出现在市场底部，是反向指标。

「宽货币 + 紧信用」是最容易被误判的组合：只看降准降息就进去，会亏。

M1−M2 剪刀差是**反向指标**不是正向指标：对当月收益 rho 只有 −0.004（几乎无关），
对未来 12 月 −0.270。剪刀差极低（钱都躺在定期、企业不活跃）时买入，
未来一年中位 +9.5%、胜率 70%；剪刀差极高（活钱泛滥、经济已热）时，未来 −3.1%。
**它是均值回归的刻度，不是趋势信号。**

**3. 政策底 ≠ 市场底，这是最有用的一条。**

- 降准之后 120 个交易日内：最大回撤中位 **−8.0%**，见底中位 **52 个交易日**，41% 回撤超 10%
- 降息之后：回撤中位 **−10.2%**，见底中位 **42 个交易日**，53% 回撤超 10%
- **政策密集期**（60 个交易日内 ≥3 次降准或降息，共 10 次：
  2008-10、2012-07、2014-11、2015-04、2015-08、2019-09、2020-02、2022-01、2023-09、2024-10）：

| 窗口 | 中位 | 胜率 | 最差 |
|---|---|---|---|
| T+20 | **−2.9%** | **30%** | −17.3% |
| T+60 | **−5.3%** | 30% | −20.9% |
| T+120 | −3.6% | 40% | −24.1% |
| T+250 | **+12.5%** | **60%** | −31.2% |

**政策密集出手后的头 3 个月，70% 的概率还在跌，中位 −5.3%；一年后中位 +12.5%。**
这就是「政策底」和「市场底」之间的 3~6 个月时滞——政策要经过信用扩张、盈利改善才传导到股价。

**4. 能不能照着做。**

沪深 300 2005-04→2026-11（价格指数，不含分红）买入持有年化 **−0.1%**、回撤 −64.4%。

| 规则 | 年化 | 回撤 | 夏普 |
|---|---|---|---|
| 买入持有 | −0.1% | −64.4% | 0.00 |
| M1−M2 > 0 才持股 | +3.1% | −28.6% | 0.28 |
| 社融同比高于中位才持股 | **+6.4%** | −24.9% | **0.77** |

社融那条看着最好，但**样本只有 119 个月（2016-12 起）**，避开了 2005-07 大牛和 2008 大熊，
是典型的样本偏差，不能外推。M1−M2 覆盖 215 个月，把回撤砍一半但年化只有 +3.1%——
**这些信号的价值在控回撤，不在提高收益。**

**5. 财政这块是缺口。** akshare 没有财政部月度支出序列，社融表也没有政府债券分项，
所以没法做「财政脉冲」（广义财政支出增速 − 名义 GDP 增速）这个标准口径。
定性上，财政发力通常先体现在基建投资和 PMI，再传导到周期股盈利，
时滞比货币更长（6~12 个月），但本次没有数据验证，不做结论。

**6. 当前（2026-11）落在哪个格子**（分位在各指标自己的样本内算）：

| 指标 | 最新值 | 历史分位 | 含义 |
|---|---|---|---|
| M1−M2 剪刀差 | −2.7pp | 66% | 中间偏上，不是最佳买点 |
| 社融存量同比 | 8.6% | **0%** | 2016 年以来最低 |
| 信用脉冲 | −1.16pp | 34% | 仍在收缩 |
| 实际利率 | 2.30% | 35% | 偏松 |
| M2 同比 | 7.1% | **4%** | 历史极低 |

**宽货币（实际利率偏低、M2 增速历史 4% 分位）+ 紧信用（社融增速历史最低、脉冲为负）**，
正好落在四象限里 −0.3%、胜率 45% 那一格。M2 已经很松但信用没起来，
这就是典型的「宽货币紧信用」——水放出来了，还没流到实体。
按历史规律，要等信用脉冲转正（社融同比见底回升）才是指数级的机会；
在那之前，政策底已经出现但市场底通常还要磨 3~6 个月。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from allweather.config import DATA_DIR

HERE = Path(__file__).resolve().parent


# ---------------------------------------------------------------- 取数

def _cache(name: str, fn) -> pd.DataFrame:
    p = HERE / name
    if p.exists():
        return pd.read_csv(p)
    df = fn()
    df.to_csv(p, index=False, encoding="utf-8-sig")
    return df


def load_hs300() -> pd.Series:
    pe = pd.read_csv(DATA_DIR / "hs300_pe.csv")
    s = pd.Series(pd.to_numeric(pe["指数"], errors="coerce").values,
                  index=pd.to_datetime(pe["日期"])).dropna().sort_index()
    return s[~s.index.duplicated(keep="last")]


def _month_end(s) -> pd.Timestamp | None:
    s = str(s).strip()
    try:
        if "年" in s:
            y = int(s.split("年")[0])
            m = int(re.search(r"年(\d+)月", s).group(1))
        elif re.fullmatch(r"\d{6}", s):
            y, m = int(s[:4]), int(s[4:6])
        else:
            return None
        return pd.Timestamp(year=y, month=m, day=1) + pd.offsets.MonthEnd(0)
    except (AttributeError, ValueError):
        return None


def load_rrr() -> pd.DataFrame:
    import akshare as ak

    df = _cache("_policy_rrr.csv", ak.macro_china_reserve_requirement_ratio)
    out = pd.DataFrame({
        "pub": pd.to_datetime(df["公布时间"].astype(str).str.replace("年", "-")
                             .str.replace("月", "-").str.replace("日", ""),
                             errors="coerce"),
        "chg": pd.to_numeric(df["大型金融机构-调整幅度"], errors="coerce"),
    }).dropna()
    return out.sort_values("pub").reset_index(drop=True)


def load_rate() -> pd.Series:
    """1 年期政策利率：2019-08 前用贷款基准利率，之后用 LPR1Y。"""
    import akshare as ak

    df = _cache("_policy_lpr.csv", ak.macro_china_lpr)
    d = pd.to_datetime(df["TRADE_DATE"], errors="coerce")
    lpr = pd.to_numeric(df["LPR1Y"], errors="coerce")
    base = pd.to_numeric(df["RATE_1"], errors="coerce")
    s = pd.Series(lpr.fillna(base).values, index=d).dropna().sort_index()
    return s[~s.index.duplicated(keep="last")]


def load_money() -> pd.DataFrame:
    import akshare as ak

    df = _cache("_policy_money.csv", ak.macro_china_money_supply)
    out = pd.DataFrame({
        "m2_yoy": pd.to_numeric(df["货币和准货币(M2)-同比增长"], errors="coerce"),
        "m1_yoy": pd.to_numeric(df["货币(M1)-同比增长"], errors="coerce"),
    })
    out.index = [_month_end(x) for x in df["月份"]]
    out = out[out.index.notna()]
    return out.sort_index()


def load_cpi() -> pd.Series:
    import akshare as ak

    df = _cache("_policy_cpi.csv", ak.macro_china_cpi)
    s = pd.Series(pd.to_numeric(df["全国-同比增长"], errors="coerce").values,
                  index=[_month_end(x) for x in df["月份"]]).dropna()
    s = s[s.index.notna()]
    return s.sort_index()


def load_shrzgm() -> pd.Series:
    """社融存量同比（%）。

    人行的社融**存量**序列拿不到，但 2014-12 存量有公布值 122.86 万亿元，
    用「基准存量 + 此后月度增量累计」还原存量，再算同比。这样和官方口径一致
    （直接拿 12 个月增量算同比，波动会大得离谱，不是存量同比）。
    """
    import akshare as ak

    BASE = 122.86 * 10000  # 2014-12 社融存量，亿元
    df = _cache("_policy_shrzgm.csv", ak.macro_china_shrzgm)
    v = pd.Series(pd.to_numeric(df["社会融资规模增量"], errors="coerce").values,
                  index=[_month_end(x) for x in df["月份"]]).dropna()
    v = v[v.index.notna()].sort_index()
    v = v[~v.index.duplicated(keep="last")]
    stock = BASE + v.cumsum()
    return stock.pct_change(12) * 100


# ---------------------------------------------------------------- 工具

def event_windows(px: pd.Series, dates, windows=(1, 5, 20, 60, 120)) -> dict:
    out: dict[int, list[float]] = {w: [] for w in windows}
    for d in dates:
        i = px.index.searchsorted(d, side="right") - 1
        if i < 0:
            continue
        for w in windows:
            if i + w < len(px):
                out[w].append(float(px.iloc[i + w] / px.iloc[i] - 1))
    return {w: np.array(v) for w, v in out.items()}


def print_events(title: str, px: pd.Series, dates, windows=(1, 5, 20, 60, 120)) -> None:
    res = event_windows(px, dates, windows)
    print(f"\n  {title}（{len(res.get(windows[0], []))} 次）")
    print(f"    {'窗口':<7}{'均值':>9}{'中位':>9}{'胜率':>8}{'标准差':>9}{'最差':>9}{'最好':>9}")
    for w in windows:
        v = res[w]
        if len(v) < 3:
            continue
        print(f"    T+{w:<5} {v.mean() * 100:>+8.1f}% {np.median(v) * 100:>+8.1f}%"
              f"{(v > 0).mean() * 100:>7.0f}% {v.std() * 100:>8.1f}%"
              f"{v.min() * 100:>+8.1f}% {v.max() * 100:>+8.1f}%")


def bucket_table(df: pd.DataFrame, col: str, target: str, bins=None,
                 labels=None, name: str = "") -> None:
    d = df.dropna(subset=[col, target]).copy()
    if bins is not None:
        d["_b"] = pd.cut(d[col], bins=bins, labels=labels)
    else:
        q = d[col].quantile([0.25, 0.5, 0.75]).values
        d["_b"] = pd.cut(d[col], bins=[-np.inf, *q, np.inf],
                         labels=["最低 25%", "25-50%", "50-75%", "最高 25%"])
    rho, p = spearmanr(d[col], d[target])
    print(f"\n  {name or col}  vs  未来 {target}（样本 {len(d)}，rho={rho:+.3f}, p={p:.2f}）")
    g = d.groupby("_b", observed=True)[target]
    for k, v in g:
        if len(v) >= 5:
            print(f"    {str(k):<10} n={len(v):>3}  中位 {v.median() * 100:>+7.1f}%  "
                  f"均值 {v.mean() * 100:>+7.1f}%  胜率 {(v > 0).mean() * 100:>3.0f}%")


# ---------------------------------------------------------------- 主流程

def main() -> None:
    px = load_hs300()
    mpx = px.resample("ME").last()
    mret = mpx.pct_change()

    rrr = load_rrr()
    rate = load_rate()
    money = load_money()
    cpi = load_cpi()
    shrzgm = load_shrzgm()

    print("=" * 80)
    print(f"沪深 300：{px.index[0]:%Y-%m-%d} → {px.index[-1]:%Y-%m-%d}，{len(px)} 个交易日")
    print(f"降准/提准 {len(rrr)} 次（{rrr['pub'].min():%Y-%m} → {rrr['pub'].max():%Y-%m}）")
    print(f"利率序列 {rate.index[0]:%Y-%m} → {rate.index[-1]:%Y-%m}，变动 {int((rate.diff() != 0).sum())} 次")
    print(f"M1/M2 {money.index[0]:%Y-%m} → {money.index[-1]:%Y-%m}")
    print(f"社融同比 {shrzgm.dropna().index[0]:%Y-%m} → {shrzgm.dropna().index[-1]:%Y-%m}")
    print("=" * 80)

    # ---- 一、事件法
    print("\n" + "=" * 80)
    print("【一】政策事件之后（先看信噪比：标准差比均值大就有问题）")
    print("=" * 80)
    cut = rrr[rrr["chg"] < 0]["pub"]
    hike = rrr[rrr["chg"] > 0]["pub"]
    print_events("降准", px, cut)
    print_events("提准", px, hike)

    rate_chg = rate.diff()
    down = rate.index[(rate_chg < 0)]
    up = rate.index[(rate_chg > 0)]
    print_events("降息（1Y LPR / 贷款基准）", px, down)
    print_events("加息", px, up)

    # ---- 二、状态法
    print("\n" + "=" * 80)
    print("【二】状态法：宏观状态 vs 未来 6 / 12 个月")
    print("=" * 80)
    df = pd.DataFrame({"px": mpx}).join(money, how="left").join(
        cpi.rename("cpi"), how="left").join(shrzgm.rename("shrzgm"), how="left")
    rate_m = rate.resample("ME").last().reindex(df.index).ffill()
    df["rate"] = rate_m
    df["real"] = df["rate"] - df["cpi"]
    df["m1m2"] = df["m1_yoy"] - df["m2_yoy"]
    for k in (6, 12):
        df[f"fwd{k}"] = mpx.shift(-k) / mpx - 1

    bucket_table(df, "m1m2", "fwd12", name="M1−M2 剪刀差(pp)")
    bucket_table(df, "shrzgm", "fwd12", name="社融存量同比(%)")
    bucket_table(df, "real", "fwd12", name="实际利率 = 1Y利率 − CPI(%)")
    bucket_table(df, "m2_yoy", "fwd12", name="M2 同比(%)")

    # 信用脉冲：社融同比的 12 个月变化
    df["credit_imp"] = df["shrzgm"].diff(12)
    bucket_table(df, "credit_imp", "fwd12", name="信用脉冲（社融同比 12 月变化, pp）")

    # 同期对照：同一个指标对「当月」和「未来 12 月」的方向
    print("\n  同期 vs 未来（同一个指标，方向可能相反）：")
    now = mpx.pct_change()
    for col, name in (("m1m2", "M1−M2 剪刀差"), ("shrzgm", "社融同比"), ("m2_yoy", "M2 同比")):
        d0 = pd.DataFrame({"x": df[col], "now": now, "fwd": df["fwd12"]}).dropna()
        if len(d0) < 24:
            continue
        r0, _ = spearmanr(d0["x"], d0["now"])
        r1, _ = spearmanr(d0["x"], d0["fwd"])
        tag = ("同步为主" if abs(r0) > abs(r1)
               else ("领先，但反向" if r1 < 0 else "领先，同向"))
        print(f"    {name:<14} vs 当月 {r0:>+6.3f}   vs 未来 12 月 {r1:>+6.3f}   {tag}")

    # ---- 三、四象限
    print("\n" + "=" * 80)
    print("【三】宽货币 × 宽信用：四个格子里的未来 12 个月")
    print("=" * 80)
    d = df.dropna(subset=["real", "shrzgm", "fwd12"]).copy()
    d["easy_m"] = d["real"] < d["real"].median()      # 实际利率低于中位 = 货币偏松
    d["easy_c"] = d["shrzgm"] > d["shrzgm"].median()  # 社融同比高于中位 = 信用偏宽
    print(f"  （按样本中位切：实际利率中位 {d['real'].median():.2f}%，"
          f"社融同比中位 {d['shrzgm'].median():.2f}%）")
    for em, ec, label in ((True, True, "宽货币 + 宽信用"), (True, False, "宽货币 + 紧信用"),
                          (False, True, "紧货币 + 宽信用"), (False, False, "紧货币 + 紧信用")):
        g = d[(d["easy_m"] == em) & (d["easy_c"] == ec)]["fwd12"]
        if len(g) >= 5:
            print(f"  {label:<14} n={len(g):>3}  中位 {g.median() * 100:>+7.1f}%  "
                  f"均值 {g.mean() * 100:>+7.1f}%  胜率 {(g > 0).mean() * 100:>3.0f}%")

    # ---- 四、政策底与市场底
    print("\n" + "=" * 80)
    print("【四】政策底 → 市场底：降准降息之后还要跌多久")
    print("=" * 80)
    for name, dates in (("降准", cut), ("降息", pd.Series(down))):
        fwd_dd, days_to_low = [], []
        for dt in dates:
            i = px.index.searchsorted(dt, side="right") - 1
            if i < 0 or i + 120 >= len(px):
                continue
            seg = px.iloc[i:i + 121]
            fwd_dd.append((seg.min() / seg.iloc[0] - 1) * 100)
            days_to_low.append(int(seg.values.argmin()))
        if fwd_dd:
            a = np.array(fwd_dd)
            b = np.array(days_to_low)
            print(f"  {name}：{len(a)} 次，之后 120 个交易日内最大回撤中位 {np.median(a):+.1f}%，"
                  f"见底中位 {np.median(b):.0f} 个交易日，"
                  f"回撤超 10% 的占 {(a < -10).mean() * 100:.0f}%")
    print("  （若「政策底」立刻见底，见底天数应集中在 0~10 天；实际不是）")

    # 政策密集期：60 个交易日内 ≥3 次宽松动作
    ev = sorted({px.index.searchsorted(d, side="right") - 1
                 for d in list(cut) + list(pd.Series(down))})
    ev = [i for i in ev if i >= 0]
    dense: list[int] = []
    for i in ev:
        if sum(1 for x in ev if i - 60 <= x <= i) >= 3 and (not dense or i - dense[-1] > 60):
            dense.append(i)
    print(f"\n  政策密集期（60 个交易日内 ≥3 次降准或降息）：{len(dense)} 次")
    print(f"    {'窗口':<7}{'均值':>9}{'中位':>9}{'胜率':>8}{'最差':>9}")
    for w in (20, 60, 120, 250):
        v = np.array([float(px.iloc[i + w] / px.iloc[i] - 1)
                      for i in dense if i + w < len(px)])
        if len(v) >= 3:
            print(f"    T+{w:<5} {v.mean() * 100:>+8.1f}% {np.median(v) * 100:>+8.1f}%"
                  f"{(v > 0).mean() * 100:>7.0f}% {v.min() * 100:>+8.1f}%")
    if dense:
        print("    时点：" + "、".join(f"{px.index[i]:%Y-%m}" for i in dense))

    # ---- 五、择时
    print("\n" + "=" * 80)
    print("【五】能不能照着做（月末调仓，无成本）")
    print("=" * 80)
    d2 = df.dropna(subset=["m1m2", "fwd12"]).copy()
    ret = d2["px"].pct_change().shift(-1)  # 当月状态 → 下月收益
    cash = d2["rate"] / 100 / 12

    def perf(r: pd.Series, name: str) -> None:
        r = r.dropna()
        if len(r) < 24:
            return
        cum = (1 + r).cumprod()
        cagr = cum.iloc[-1] ** (12 / len(r)) - 1
        dd = (cum / cum.cummax() - 1).min()
        vol = r.std() * np.sqrt(12)
        print(f"  {name:<26} 年化 {cagr * 100:>+6.1f}%  波动 {vol * 100:>5.1f}%  "
              f"回撤 {dd * 100:>+6.1f}%  夏普 {cagr / vol:>+5.2f}")

    perf(ret, "买入持有")
    for k in (0.0, -1.0):
        pos = (d2["m1m2"] > k).astype(float)
        r = ret * pos + cash * (1 - pos)
        perf(r, f"M1−M2 > {k:+.0f}pp 才持股")
    pos = (d2["shrzgm"] > d2["shrzgm"].median()).astype(float)
    perf(ret * pos + cash * (1 - pos), "社融同比高于中位才持股")

    # ---- 六、当前状态
    print("\n" + "=" * 80)
    print("【六】当前状态（最新可得数据）")
    print("=" * 80)

    def _rank(x: float, s: pd.Series) -> float:
        s = s.dropna()
        return float((s < x).mean() * 100)

    def _show(col: str, label: str, fmt: str) -> None:
        s = df[col].dropna()
        if not len(s):
            return
        x = float(s.iloc[-1])
        print(f"  {label:<16} {fmt.format(x)}   历史分位 {_rank(x, df[col]):>3.0f}%"
              f"   （{s.index[-1]:%Y-%m}）")

    _show("m1m2", "M1−M2 剪刀差", "{:+.1f}pp")
    _show("shrzgm", "社融存量同比", "{:.1f}%")
    _show("credit_imp", "信用脉冲", "{:+.2f}pp")
    _show("real", "实际利率", "{:.2f}%")
    _show("m2_yoy", "M2 同比", "{:.1f}%")
    print("\n  对照：M1−M2 最低 25% → 未来 12 月中位 +9.5%（胜率 70%）；"
          "最高 25% → −3.1%（41%）")
    print("        信用脉冲最低 25% → −4.1%（48%）；最高 25% → +6.5%（63%）")


if __name__ == "__main__":
    main()
