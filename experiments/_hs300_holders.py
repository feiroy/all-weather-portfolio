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
    nav = HG.nav_series(CODE)
    d["nav"] = [nav_on(nav, x) for x in d["日期"]]
    d["净流入"] = d["申购"] - d["赎回"]
    d["净流入pct"] = d["净流入"] / d["份额"].shift(1) * 100      # 占期初份额 %
    d["份额变化"] = d["份额"].pct_change() * 100
    d["季收益"] = d["nav"].pct_change() * 100
    d["下季"] = d["季收益"].shift(-1)
    d["后两季"] = (d["nav"].shift(-2) / d["nav"] - 1) * 100
    return d.dropna(subset=["季收益"])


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


if __name__ == "__main__":
    main()
