"""「主力资金」在 ETF 上能不能用？（用户 2026-11-21：「能获取主力买入卖出的数据吗，这个是不是更直观一些」）

能拿到，但对 ETF 恰恰是最不该用的一类数据。这个脚本把三件事对齐验证：

1. **口径**：东方财富「主力净流入」= 大单（20~100 万）+ 超大单（>100 万）净额，
   按**单笔成交金额**分档反推，不是知道买卖方是谁。小单 <4 万、中单 4~20 万。
2. **预测力**：主力净流入 vs 当日 / 次日 / 未来 5 日 / 未来 10 日收益。
3. **和份额对照**：ETF 的真实大资金进出是**一级市场申赎**（份额变动），
   和二级市场「大单」不是一回事 —— 有套利机制时两者会反向。

数据：`_hs300_moneyflow.csv`（东财 push2his `fflow/kline/get`，只有最近 120 个交易日，
日频资金流本身不提供长历史）；净值用 holdings.nav_series。

跑法：./myenv/bin/python experiments/_hs300_moneyflow.py

结论（2026-05-28 → 2026-11-20，120 个交易日）：
- 和**当日**涨跌 rho=+0.707 —— 这不是预测，是同义反复：大单买入本身就推动价格。
- 和**未来**都是负的：次日 −0.130、未来 5 日 −0.265、未来 10 日 −0.155。
  净流入前 20% 的 24 天，之后 5 日平均 −1.06%（下跌占 71%）；净流出后 20% 反而 +0.20%。
  控制当日涨跌后仍有 −0.178，是「涨完短期回落」的均值回复，不是资金流的信息。
- 大单与超大单 **81.7% 的交易日方向相反**（rho=−0.851）—— 做市商 / 套利盘拆单对冲的直接痕迹，
  所以「主力 = 大单 + 超大单」这个加总在 ETF 上自己就把信号抵消了。
- 最硬的反证：2026Q3 份额净申购 **+52.05 亿份**（约 +245 亿元真金白银），
  同期主力资金却显示净流出 **−120.5 亿**。份额增加意味着有人在一级市场申购、
  同时在二级市场卖 ETF 对冲，这些卖单被统计成「超大单流出」。
  方向都反了，谈不上更直观。
- 想每天看资金进出，正确口径是**每日份额**（基金公司 / 交易所每日披露，可核对），
  不是主力资金。份额才是「真数据」，主力资金是「按单笔金额猜的数据」。
"""
from __future__ import annotations

import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from allweather import holdings as HG

CODE = "510300"
SECID = "1.510300"
CACHE = Path(__file__).resolve().parent / "_hs300_moneyflow.csv"
URL = "https://push2his.eastmoney.com/api/qt/stock/fflow/kline/get"
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
COLS = ["date", "main", "small", "mid", "large", "xlarge"]


def fetch_flow(tries: int = 8) -> None:
    """日频资金流只有最近 120 个交易日（再往前东财不提供），取一次就缓存。"""
    import requests

    params = {"lmt": "0", "klt": "101", "fields1": "f1,f2,f3,f7",
              "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65",
              "secid": SECID}
    for _ in range(tries):
        try:
            d = requests.get(URL, params=params, headers=HEADERS, timeout=20).json()
            if d.get("data"):
                # 这个路径每条只回 6 个字段：日期 + 主力/小单/中单/大单/超大单（单位：元）
                rows = [[f[0]] + [round(float(x) / 1e8, 3) for x in f[1:6]]
                        for f in (line.split(",") for line in d["data"]["klines"])]
                with CACHE.open("w", newline="", encoding="utf-8") as fp:
                    w = csv.writer(fp)
                    w.writerow(COLS)
                    w.writerows(rows)
                return
        except Exception:  # noqa: BLE001  代理抖动，重试
            pass
        time.sleep(1.5)
    raise RuntimeError("资金流接口取不到（只有 120 天，取到过一次就够）")


def load() -> pd.DataFrame:
    if not CACHE.exists():
        fetch_flow()
    m = pd.read_csv(CACHE, parse_dates=["date"]).sort_values("date").set_index("date")
    nav = HG.nav_series(CODE)
    m["nav"] = [float(nav[nav.index <= d].iloc[-1]) for d in m.index]
    m["ret"] = m["nav"].pct_change() * 100
    m["ret_next"] = m["ret"].shift(-1)
    m["ret5"] = (m["nav"].shift(-5) / m["nav"] - 1) * 100
    m["ret10"] = (m["nav"].shift(-10) / m["nav"] - 1) * 100
    return m


def partial(s: pd.DataFrame, a: str, b: str, c: str) -> float:
    """秩偏相关：控制 c 之后 a 与 b 的相关。"""
    r = s.rank()
    rab, rac, rbc = r[a].corr(r[b]), r[a].corr(r[c]), r[b].corr(r[c])
    return (rab - rac * rbc) / np.sqrt((1 - rac ** 2) * (1 - rbc ** 2))


def main() -> None:
    m = load()
    pd.set_option("display.width", 200)
    print(f"=== {CODE} 主力资金 vs 收益（{len(m)} 个交易日，"
          f"{m.index.min():%Y-%m-%d} → {m.index.max():%Y-%m-%d}）")

    print("\n=== 相关性（Spearman）")
    for c, lab in [("ret", "当日涨跌"), ("ret_next", "次日"), ("ret5", "未来 5 日"), ("ret10", "未来 10 日")]:
        s = m[["main", c]].dropna()
        print(f"  {lab:8s} rho={s['main'].corr(s[c], method='spearman'):+.3f}  n={len(s)}")
    s = m[["main", "ret", "ret5"]].dropna()
    print(f"  控制当日涨跌后 main vs 未来5日：{partial(s, 'main', 'ret5', 'ret'):+.3f}")

    print("\n=== 分档：主力净流入前 / 后 20% 的日子，之后 5 日")
    q = m["main"].quantile([0.2, 0.8])
    for lab, mask in [("净流入前 20%", m["main"] >= q[0.8]), ("净流出后 20%", m["main"] <= q[0.2])]:
        s = m[mask]
        print(f"  {lab}: {len(s)} 天，均 {s['main'].mean():+.2f} 亿 → 未来 5 日 "
              f"{s['ret5'].mean():+.2f}%（下跌占 {(s['ret5'] < 0).mean() * 100:.0f}%）")

    print("\n=== 大单 vs 超大单：是不是在互相抵消")
    m["big"] = m["main"] - m["xlarge"]
    print(f"  相关系数 {m['big'].corr(m['xlarge']):+.3f}，"
          f"方向相反的交易日占 {(m['big'] * m['xlarge'] < 0).mean() * 100:.1f}%")

    print("\n=== 分段累计（亿元），和份额对照")
    for a, b, lab in [("2026-05-28", "2026-06-30", "Q2 尾"),
                      ("2026-07-01", "2026-09-30", "Q3"),
                      ("2026-10-01", "2026-11-20", "Q4 至今")]:
        s = m.loc[a:b]
        print(f"  {lab:8s} {len(s):3d} 天  主力 {s['main'].sum():+8.1f}  超大单 "
              f"{s['xlarge'].sum():+8.1f}  同期涨跌 {(s['nav'].iloc[-1] / s['nav'].iloc[0] - 1) * 100:+.1f}%")
    print("  参照 Q3 份额：189.15 → 241.20 亿份（净申购 +52.05 亿份 ≈ +245 亿元），"
          "主力资金却是净流出 —— 方向相反")


if __name__ == "__main__":
    main()
