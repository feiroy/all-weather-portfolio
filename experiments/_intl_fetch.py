"""抓取海外宽基指数的长历史（腾讯），缓存到 experiments/_intl_data/。

为什么不用 akshare
------------------
- 新浪 `stock_hk_index_daily_sina` 恒生只到 2013-08、`index_us_stock_sina('.NDX')` 只到 2014-02，
  覆盖不到 2005 起的回测面板；
- 东财 push2his 在当前网络整站断连（`stock_zh_index_daily_em` 连 A 股也失败）；
- 央行中间价 `currency_boc_sina` 分年翻页，4 个币种 2 分钟跑不完。
- 腾讯 `web.ifzq.gtimg.cn` 分片（640 根/次往前翻）能拿到 2003/2004 起，是唯一跑通的通道。

口径
----
腾讯返回**前复权收盘价**（qfqday）。对指数是点位，对 ETF 是含分红再投资的可交易价格 ——
注意 ETF 价格含折溢价（QDII 尤其），实验结论要按"乐观上界"理解。
"""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import requests

OUT = Path(__file__).resolve().parent / "_intl_data"
S = requests.Session()
S.headers.update({"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})

# name -> (腾讯代码, 市场路径)
TARGETS = {
    "hsi":      ("hkHSI",    "hkfqkline"),   # 恒生指数（港币）
    "hstech":   ("hkHSTECH", "hkfqkline"),   # 恒生科技（港币，2020-07 发布）
    "ndx":      ("usNDX",    "usfqkline"),   # 纳指100（美元）
    "etf_hsi":  ("sz159920", "fqkline"),     # 恒生ETF（人民币，2012-08）
    "etf_hstech": ("sh513180", "fqkline"),   # 恒生科技ETF（人民币，2021-05）
    "etf_ndx":  ("sh513100", "fqkline"),     # 纳指ETF（人民币，2013-05）
    "etf_dax":  ("sh513030", "fqkline"),     # 德国30ETF（人民币，2019-08）
    "etf_jpn":  ("sh513520", "fqkline"),     # 日经ETF（人民币，2019-06）
    "etf_india": ("sz164824", "fqkline"),    # 印度基金LOF（人民币，2018-06）
}


def fetch_tx(code: str, market: str, end: str = "2026-12-05") -> pd.DataFrame:
    """分片回溯抓全历史，返回 date/close。"""
    url = f"https://web.ifzq.gtimg.cn/appstock/app/{market}/get"
    rows: dict[str, float] = {}
    cur = end
    for _ in range(30):
        r = S.get(url, params={"param": f"{code},day,,{cur},640,qfq"}, timeout=25)
        node = (r.json().get("data") or {}).get(code) or {}
        arr = node.get("qfqday") or node.get("day") or []
        if not arr:
            break
        for it in arr:
            rows[str(it[0])] = float(it[2])       # [date, open, close, high, low, ...]
        first = str(arr[0][0])
        if first <= "2004-12-31" or first >= cur:
            break
        cur = first
        time.sleep(0.2)
    if not rows:
        raise RuntimeError(f"{code}: 无数据")
    df = pd.DataFrame(sorted(rows.items()), columns=["date", "close"])
    df["date"] = pd.to_datetime(df["date"])
    return df


def main(force: bool = False) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (code, market) in TARGETS.items():
        p = OUT / f"{name}.csv"
        if p.exists() and not force:
            d = pd.read_csv(p)
            print(f"{name:12s} 缓存 {len(d):5d} 行 {d['date'].iloc[0]} → {d['date'].iloc[-1]}")
            continue
        df = fetch_tx(code, market)
        df.to_csv(p, index=False)
        print(f"{name:12s} 抓取 {len(df):5d} 行 {df['date'].iloc[0].date()} → {df['date'].iloc[-1].date()}"
              f"  ({code})")


if __name__ == "__main__":
    main(force="--force" in __import__("sys").argv)
