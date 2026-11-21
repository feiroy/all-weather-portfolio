"""沪深300ETF（场内 510300）的份额 / 申购赎回有没有规律？（用户 2026-11-21 提问）

为什么单独做：上一份 `_holders_signal.py` 用的是半年报的「机构比例」，而 510300
是场内 ETF，机构常年占 85~90%，比例几乎没有信息量；真正有信息的是**份额的申赎**
—— 天天基金 F10「规模变动」（`type=gmbd`）给的是**逐季度**的申购 / 赎回 / 期末份额，
比半年报更细，也不用等两个月的披露滞后。

数据：
- 510300 季度申购 / 赎回 / 期末份额 / 期末净资产：F10 gmbd，72 期（2008-09 → 2026-09）
- 复权净值：holdings.nav_series（场内）

看三件事：
1. 净流入（份额变动）与**同期**涨跌的关系 —— 是追涨还是越跌越买
2. 净流入与**下一季度 / 后两季度**涨跌的关系 —— 能不能当信号
3. 极端情形的分组（大额净申购 / 大额净赎回 之后怎么走）

跑法：./myenv/bin/python experiments/_hs300_holders.py

结论（2026-11-21 实测，60 季，2008-09 → 2026-09）：
- **份额是逆势的**：净流入 vs 同期收益 Spearman rho = −0.305（p=0.021，n=57）。
  跌的 26 个季度平均净流入 +7.2%（占期初份额），涨的 31 个季度只有 +2.4%。
- **对未来没有预测力**：净流入 vs 下一季 rho = −0.009（p=0.949）；
  后两季 +0.207（p=0.129，不显著）。分五档看，之后两季收益都在 +2% 上下，没有梯度。
- 大额净申购（前 10%，6 季）之后下一季 −1.02%、下跌占 67%；大额净赎回之后 +2.04%
  —— 方向是反的，但样本只有 6 季，只能当趣闻。
- 机构比例对 300ETF 没信息量：常年 85~90%（2018 年起 73% 起、2024 年回到 83%+），
  因为持有人本来就是机构。真正有故事的是 2026 上半年：机构赎回 685 亿份（−85.5%）、
  个人只减 17 亿份（−21.9%），比例从 90.27% 掉到 61.65%，Q3 又申购回 201 亿份。
- 所以份额能回答「谁在护盘 / 谁在撤」，不能回答「接下来涨还是跌」。

补充：和 PE / PB 的关系（用户 2026-11-21 追问「这个和 pe pb 是不是正相关的」）——
**不是正相关，是负相关**，但只在弱到中等：PE 近 5 年分位 rho=−0.266、PB 绝对水平
−0.285、PE 同期变化 −0.257（n=57，60 季）。按分位分组两端很清楚：PE 分位 <20% 的 16 季
平均净流入 +12.6%（中位 +12.3%），>80% 的 13 季平均 −9.5%（中位 −2.2%）。
**但这个负相关大半不是「看估值」，而是「看涨跌」**：PE 分位与同期收益 rho=+0.456，
控制同期收益后偏相关只剩 −0.175（PE，p≈0.20）和 −0.081（PB）—— 都不显著。
换句话说，申购高峰落在低估值区，是因为低估值区就是刚跌过的区。
机构比例和估值几乎无关（rho=+0.02）；大额申购季的中位 PE 分位是 35%，
但 2014-12 / 2016-03 / 2024-09 / 2026-09 都在 68~74% 分位照样大额申购，
那是配置行为不是估值行为。
"""
from __future__ import annotations

import io
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from allweather import holdings as HG
from allweather.config import DATA_DIR

CODE = "510300"
CACHE = Path(__file__).resolve().parent / "_hs300_flow.csv"
HTTP_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://fundf10.eastmoney.com/"}


def fetch_flow(code: str = CODE) -> pd.DataFrame:
    """F10 规模变动：季度申购 / 赎回 / 期末份额 / 期末净资产。"""
    if CACHE.exists():
        return pd.read_csv(CACHE, parse_dates=["日期"])
    import requests

    r = requests.get("https://fundf10.eastmoney.com/FundArchivesDatas.aspx",
                     params={"type": "gmbd", "code": code, "rt": "0.1"},
                     headers=HTTP_HEADERS, timeout=25)
    r.raise_for_status()
    # `var gmbd_apidata={ content:"<table…>", … }` —— 字段后面可能跟 arryear / record，
    # 也可能直接收尾（`"};`），所以只认「引号 + 逗号或右括号」
    m = re.search(r'content:"(.*?)"\s*[,}]', r.text, re.S)
    html = m.group(1).replace('\\"', '"')
    raw = pd.read_html(io.StringIO(html))[0]
    out = pd.DataFrame({
        "日期": pd.to_datetime(raw["日期"], errors="coerce"),
        "申购": pd.to_numeric(raw["期间申购（亿份）"], errors="coerce"),
        "赎回": pd.to_numeric(raw["期间赎回（亿份）"], errors="coerce"),
        "份额": pd.to_numeric(raw["期末总份额（亿份）"], errors="coerce"),
        "净资产": pd.to_numeric(raw["期末净资产（亿元）"], errors="coerce"),
    }).dropna(subset=["日期", "份额"]).sort_values("日期").reset_index(drop=True)
    out.to_csv(CACHE, index=False)
    return out


def nav_on(s: pd.Series, day) -> float:
    sub = s[s.index <= pd.Timestamp(day)]
    return float(sub.iloc[-1]) if len(sub) else np.nan


def build() -> pd.DataFrame:
    d = fetch_flow()
    d["日期"] = pd.to_datetime(d["日期"])
    nav = HG.nav_series(CODE)
    d["nav"] = [nav_on(nav, x) for x in d["日期"]]
    d["净流入"] = d["申购"] - d["赎回"]
    d["净流入pct"] = d["净流入"] / d["份额"].shift(1) * 100      # 占期初份额 %
    d["份额变化"] = d["份额"].pct_change() * 100
    d["季收益"] = d["nav"].pct_change() * 100
    d["下季"] = d["季收益"].shift(-1)
    d["后两季"] = (d["nav"].shift(-2) / d["nav"] - 1) * 100
    return d.dropna(subset=["季收益"])


PE_CSV = DATA_DIR / "hs300_pe.csv"
PB_CSV = DATA_DIR / "hs300_pb.csv"
WIN = pd.Timedelta(days=1825)       # 5 年滚动窗口，算估值分位


def load_val() -> tuple[pd.Series, pd.Series]:
    """沪深300 日频 PE（滚动市盈率）/ PB，2005 年起，本地已有。"""
    pe = pd.read_csv(PE_CSV)
    pe["d"] = pd.to_datetime(pe.get("日期", pe.get("date")))
    pb = pd.read_csv(PB_CSV)
    pb["d"] = pd.to_datetime(pb.get("date", pb.get("日期")))
    pev = pd.to_numeric(pe.set_index("d")["滚动市盈率"], errors="coerce").dropna().sort_index()
    pbv = pd.to_numeric(pb.set_index("d")["pb"], errors="coerce").dropna().sort_index()
    return pev, pbv


def val_on(s: pd.Series, day) -> tuple[float, float]:
    """某一日的（水平, 近 5 年分位 %）。分位比水平干净：PE 从 2007 年 30 倍降到现在 12 倍，
    直接拿原始水平做相关，量到的大半是这二十年的估值中枢下移，不是申赎行为。"""
    day = pd.Timestamp(day)
    sub = s[s.index <= day]
    if not len(sub):
        return np.nan, np.nan
    win = s[(s.index <= day) & (s.index > day - WIN)]
    pct = float(win.rank(pct=True).iloc[-1]) * 100 if len(win) > 250 else np.nan
    return float(sub.iloc[-1]), pct


def with_val(d: pd.DataFrame) -> pd.DataFrame:
    pev, pbv = load_val()
    d = d.copy()
    d["PE"], d["PE分位"] = zip(*[val_on(pev, x) for x in d["日期"]])
    d["PB"], d["PB分位"] = zip(*[val_on(pbv, x) for x in d["日期"]])
    d["PE变化"] = d["PE"].pct_change() * 100
    return d


def main() -> None:
    d = build()
    pd.set_option("display.width", 200)

    print(f"=== {CODE} 沪深300ETF 逐季：份额是申购赎回算出来的（{len(d)} 季）")
    cols = ["日期", "份额", "申购", "赎回", "净流入", "净流入pct", "季收益", "下季"]
    t = d[cols].copy()
    t["日期"] = t["日期"].dt.strftime("%Y-%m")
    for c in cols[1:]:
        t[c] = t[c].map(lambda x: "" if pd.isna(x) else f"{x:,.2f}")
    print(t.tail(16).to_string(index=False))

    print("\n=== 净流入 vs 涨跌（Spearman）")
    for a, b, lab in [("净流入pct", "季收益", "同期"), ("净流入pct", "下季", "下一季"),
                      ("净流入pct", "后两季", "后两季")]:
        s = d[[a, b]].dropna()
        rho = s[a].corr(s[b], method="spearman")
        print(f"  {lab:6s} rho={rho:+.3f}  n={len(s)}")

    print("\n=== 按净流入分组，之后的表现（%）")
    d2 = d.dropna(subset=["净流入pct"]).copy()
    q = d2["净流入pct"].quantile([0.2, 0.4, 0.6, 0.8]).tolist()
    d2["组"] = pd.cut(d2["净流入pct"], [-np.inf] + q + [np.inf],
                      labels=["赎回最多", "偏赎回", "中性", "偏申购", "申购最多"])
    g = d2.groupby("组", observed=True).agg(
        季数=("净流入pct", "size"), 平均净流入=("净流入pct", "mean"),
        同期收益=("季收益", "mean"), 下季收益=("下季", "mean"), 后两季收益=("后两季", "mean"))
    print(g.round(2).to_string())

    print("\n=== 大额申赎之后的行情")
    for lab, mask in [("大额净申购（前 10%）", d2["净流入pct"] >= d2["净流入pct"].quantile(0.9)),
                      ("大额净赎回（后 10%）", d2["净流入pct"] <= d2["净流入pct"].quantile(0.1))]:
        s = d2[mask]
        print(f"  {lab}: {len(s)} 季，下季 {s['下季'].mean():+.2f}%（下跌占比 "
              f"{(s['下季'] < 0).mean() * 100:.0f}%），后两季 {s['后两季'].mean():+.2f}%")

    print("\n=== 年度汇总（亿份 / 亿元）")
    y = d.set_index("日期").groupby(d.set_index("日期").index.year).agg(
        申购=("申购", "sum"), 赎回=("赎回", "sum"), 期末份额=("份额", "last"),
        年度收益=("季收益", lambda x: ((1 + x / 100).prod() - 1) * 100))
    y["净流入"] = y["申购"] - y["赎回"]
    print(y.round(1).to_string())

    # ---- 和估值的关系（用户 2026-11-21：「这个和 pe pb 是不是正相关的」）
    v = with_val(d.dropna(subset=["净流入pct"]))
    print("\n=== 净流入 vs 估值（Spearman，n=%d）" % len(v))
    for col, lab in [("PE", "PE 绝对水平"), ("PB", "PB 绝对水平"),
                     ("PE分位", "PE 近5年分位"), ("PB分位", "PB 近5年分位"),
                     ("PE变化", "PE 同期变化")]:
        s = v[["净流入pct", col]].dropna()
        rho = s["净流入pct"].corr(s[col], method="spearman")
        print(f"  {lab:12s} rho={rho:+.3f}  n={len(s)}")

    print("\n=== 分段看（净流入 vs PE 近5年分位）")
    for lab, m in [("2012-2019", v["日期"] < "2020-01-01"),
                   ("2020 起", v["日期"] >= "2020-01-01"),
                   ("剔除 2026 大额赎回", v["日期"] < "2026-01-01")]:
        s = v[m][["净流入pct", "PE分位"]].dropna()
        rho = s["净流入pct"].corr(s["PE分位"], method="spearman")
        print(f"  {lab:18s} rho={rho:+.3f}  n={len(s)}")

    # 关键：估值低 ≈ 刚跌过，所以「跟估值负相关」可能只是「跟涨跌负相关」的影子。
    # 控制同期收益后做偏相关，看估值还有没有独立解释力。
    print("\n=== 偏相关：控制「同期涨跌」之后，估值还剩多少解释力")
    s = v[["净流入pct", "PE分位", "PB分位", "季收益"]].dropna().rank()
    for col, lab in [("PE分位", "PE 近5年分位"), ("PB分位", "PB 近5年分位")]:
        r_xy = s["净流入pct"].corr(s[col])
        r_xz = s["净流入pct"].corr(s["季收益"])
        r_yz = s[col].corr(s["季收益"])
        r = (r_xy - r_xz * r_yz) / np.sqrt((1 - r_xz ** 2) * (1 - r_yz ** 2))
        print(f"  {lab}: 原始 rho={r_xy:+.3f} → 控制涨跌后 {r:+.3f}")
    print(f"  （PE分位 vs 同期收益 rho={s['PE分位'].corr(s['季收益']):+.3f} —— 估值和涨跌本来就是一件事）")

    print("\n=== 按 PE 分位分组，看净流入（%）")
    v["PE档"] = pd.cut(v["PE分位"], [0, 20, 40, 60, 80, 100],
                       labels=["0-20%", "20-40%", "40-60%", "60-80%", "80-100%"])
    gv = v.groupby("PE档", observed=True).agg(
        季数=("净流入pct", "size"), 平均净流入=("净流入pct", "mean"),
        中位净流入=("净流入pct", "median"), 同期收益=("季收益", "mean"), 平均PE=("PE", "mean"))
    print(gv.round(2).to_string())

    print("\n=== 大额申购季（净流入 > 20%）当时贵不贵")
    big = v[v["净流入pct"] > 20]
    print(big[["日期", "PE", "PE分位", "净流入pct"]]
          .assign(日期=lambda x: x["日期"].dt.strftime("%Y-%m")).round(1).to_string(index=False))
    print(f"  中位 PE 分位 {big['PE分位'].median():.0f}%")

    print("\n=== 机构比例 vs 估值（半年报，510300）")
    from allweather import holders as HD
    f = HD.load_funds()
    f = f[f["代码"] == CODE].copy()
    f["日期"] = pd.to_datetime(f["日期"])
    f = with_val(f)
    for col in ["PE", "PE分位"]:
        s = f[["机构比例", col]].dropna()
        print(f"  机构比例 vs {col}: rho={s['机构比例'].corr(s[col], method='spearman'):+.3f}  n={len(s)}")
    s = f[f["日期"] < "2026-01-01"][["机构比例", "PE分位"]].dropna()
    print(f"  剔除 2026-06: rho={s['机构比例'].corr(s['PE分位'], method='spearman'):+.3f}  n={len(s)}")


if __name__ == "__main__":
    main()
