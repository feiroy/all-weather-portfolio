"""全市场公募基金的持有人结构（机构 / 个人 / 总份额），半年报口径。

用户 2026-11-21：「把机构持仓、持仓比例、个人持仓、总的持仓做成曲线，放研究里」。
数据来自天天基金「持有人结构」榜（akshare `fund_hold_structure_em`）：每个报告期
（6/30、12/31）一行，给定机构 / 个人 / 内部持有比例和期末总份额。

三条曲线都由这一张表算出来，不再单独存：
    机构份额 = 总份额 × 机构比例
    个人份额 = 总份额 × 个人比例
比例是披露值，**加起来不等于 100%**（内部持有单独列、港股通/QDII 有尾差），
所以两个比例各自画，不拿 100 减去对方。

**只在这里联网**：`update_market()` 由「更新数据」按钮调；页面走 `load_market()`，
只读 `data/holders/market.csv`。半年才变一次，30 天内不重复抓。
"""
from __future__ import annotations

import time

import pandas as pd

from .config import DATA_DIR

HOLD_DIR = DATA_DIR / "holders"
MARKET_CSV = HOLD_DIR / "market.csv"

COLS = ["日期", "基金家数", "机构比例", "个人比例", "内部比例", "总份额", "机构份额", "个人份额"]
STALE_DAYS = 30          # 报告期半年一更，一个月抓一次足够；接口挂了也不会天天拖慢更新


def _norm(df: pd.DataFrame) -> pd.DataFrame:
    """akshare 的原始表 → 本项目的列名与单位（比例给百分数，份额给亿份）。"""
    out = pd.DataFrame({
        "日期": pd.to_datetime(df["截止日期"]).dt.strftime("%Y-%m-%d"),
        "基金家数": pd.to_numeric(df["基金家数"], errors="coerce"),
        # 上游列名就是「比列」（错别字），按位置取更稳
        "机构比例": pd.to_numeric(df.iloc[:, 3], errors="coerce"),
        "个人比例": pd.to_numeric(df.iloc[:, 4], errors="coerce"),
        "内部比例": pd.to_numeric(df.iloc[:, 5], errors="coerce"),
        # 总份额可能带千分位逗号（akshare 有的版本不洗），这里自己洗一遍
        "总份额": pd.to_numeric(df.iloc[:, 6].astype(str).str.replace(",", "", regex=False),
                            errors="coerce"),
    })
    out = out.dropna(subset=["日期", "总份额"]).drop_duplicates(subset=["日期"], keep="last")
    out = out.sort_values("日期").reset_index(drop=True)
    out["机构份额"] = (out["总份额"] * out["机构比例"] / 100).round(2)
    out["个人份额"] = (out["总份额"] * out["个人比例"] / 100).round(2)
    return out[COLS]


def update_market(force: bool = False) -> tuple[list[str], list[str]]:
    """抓一次全市场持有人结构并落盘。返回 (说明, 错误)，与其它 update_* 同签名。

    份额单位沿用上游的「亿份」（33 万 ≈ 33 万亿份），页面上再换算成万亿显示。
    """
    if not force and MARKET_CSV.exists() and (time.time() - MARKET_CSV.stat().st_mtime) < STALE_DAYS * 86400:
        return [], []
    try:
        import akshare as ak
        df = _norm(ak.fund_hold_structure_em())
    except Exception as e:  # noqa: BLE001  抓不到就保留旧文件，不影响其它更新
        return [], [f"持有人结构没更新上：{str(e)[:120]}（页面沿用上一次的数据）"]
    if df.empty:
        return [], ["持有人结构抓回来是空的（接口改了？页面沿用上一次的数据）"]
    HOLD_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(MARKET_CSV, index=False, encoding="utf-8-sig")
    latest = df.iloc[-1]
    return [f"持有人结构：{latest['日期']}，总份额 {latest['总份额'] / 1e4:,.2f} 万亿份"], []


def load_market() -> pd.DataFrame:
    """读本地 CSV（不联网）；没有文件返回空表。"""
    if not MARKET_CSV.exists():
        return pd.DataFrame(columns=COLS)
    df = pd.read_csv(MARKET_CSV, dtype={"日期": str})
    for c in ("基金家数", "机构比例", "个人比例", "内部比例", "总份额", "机构份额", "个人份额"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.sort_values("日期").reset_index(drop=True)
