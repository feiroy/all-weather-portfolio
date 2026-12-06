"""取中证官网指数历史（科创50 / 自由现金流 / REITs 全收益），缓存到 _csi_data/。

为什么用中证官网而不是腾讯
--------------------------
腾讯只有科创50（sh000688）与个股价格，没有 932365 / 932047；且 REITs 必须用**全收益**版本，
只用收盘指数会把 5~8% 的年度分红全部丢掉，属于口径错误而不是保守。

口径校验
--------
顺带拉 H30269（中证红利低波）与现有 `divlow`（512890 前复权）比对相关性，
确认接口返回的确实是价格序列、复权/对齐没走偏。

用法：`./myenv/bin/python experiments/_csi_fetch.py`
"""
from __future__ import annotations

import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd
import requests

OUT = Path(__file__).resolve().parent / "_csi_data"
OUT.mkdir(exist_ok=True)

S = requests.Session()
S.headers.update({
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://www.csindex.com.cn/",
})

TARGETS = {
    "kc50": ("000688", "科创50"),
    "fcf": ("932365", "中证全指自由现金流"),
    "reits_tr": ("932047", "中证REITs全收益"),
    "divlow_idx": ("H30269", "中证红利低波（校验用）"),
}


def fetch(code: str) -> pd.DataFrame:
    r = S.get("https://www.csindex.com.cn/csindex-home/perf/index-perf",
              params={"indexCode": code, "startDate": "20130101", "endDate": "20261231"},
              timeout=30)
    rows = r.json().get("data") or []
    df = pd.DataFrame(rows)
    if not len(df):
        return df
    df = df[["tradeDate", "close", "changePct"]].copy()
    df["date"] = pd.to_datetime(df["tradeDate"], format="%Y%m%d")
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["close"]).set_index("date").sort_index()
    # 基日的 close=1000 是占位值，剔除
    return df[df["close"] != 1000.0][["close"]]


if __name__ == "__main__":
    for key, (code, name) in TARGETS.items():
        df = fetch(code)
        if not len(df):
            print(f"{key:12s} {code} EMPTY")
            continue
        df.to_csv(OUT / f"{key}.csv")
        print(f"{key:12s} {code:8s} {name:22s} {len(df):5d} 行  "
              f"{df.index[0].date()} → {df.index[-1].date()}")
