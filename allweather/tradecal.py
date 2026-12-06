"""A 股交易日历：哪天开市、哪天休市（周末 + 法定节假日）。

2026-11-26 用户：「可以改成每小时定时拉数据吗，除了节假日不拉数据之外，其他每小时定时拉数据」。
原来全项目只认周末（`weekday() >= 5`），国庆 / 春节照样当交易日 —— 定时白跑、
「应已公布到哪天」也会算成一个根本不开市的日子。

数据源：新浪 `akshare.tool_trade_date_hist_sina`（1990 至今年年底，一次约 0.4s），
缓存在 `data/trade_cal.csv`。

- **读**（`is_trading_day` / `prev_trading_day`）只读缓存，不联网 —— 定时线程和页面都会调；
- **写**（`refresh`）挂在「更新数据」里，缓存已覆盖到 30 天后就不请求；
- 缓存没有 / 日期超出缓存范围（比如交易所还没公布明年的日历）→ 退回「周一到周五」，
  宁可节假日白跑一次，也不能把交易日漏掉。
"""
from __future__ import annotations

import pandas as pd

from .config import DATA_DIR

CAL_CSV = DATA_DIR / "trade_cal.csv"
_CACHE: tuple[float, set, pd.Timestamp | None] | None = None   # (mtime, 交易日集合, 覆盖到哪天)


def _load() -> tuple[set, pd.Timestamp | None]:
    global _CACHE
    try:
        mt = CAL_CSV.stat().st_mtime
    except OSError:
        return set(), None
    if _CACHE and _CACHE[0] == mt:
        return _CACHE[1], _CACHE[2]
    try:
        d = pd.to_datetime(pd.read_csv(CAL_CSV)["date"]).dt.normalize()
        days, end = set(d), d.max()
    except Exception:  # noqa: BLE001  文件坏了当没有，退回周末规则
        days, end = set(), None
    _CACHE = (mt, days, end)
    return days, end


def is_trading_day(day) -> bool:
    """这一天开不开市。缓存覆盖不到时按「周一到周五」。"""
    d = pd.Timestamp(day).normalize()
    days, end = _load()
    if end is None or d > end:
        return d.weekday() < 5
    return d in days


def prev_trading_day(day) -> pd.Timestamp:
    """严格早于 `day` 的最近一个交易日。"""
    d = pd.Timestamp(day).normalize() - pd.Timedelta(days=1)
    for _ in range(40):                     # 最长假期也就 9 天，40 是保险
        if is_trading_day(d):
            return d
        d -= pd.Timedelta(days=1)
    return d


def last_trading_day(day) -> pd.Timestamp:
    """`day` 当天（若开市）或之前最近的交易日。"""
    d = pd.Timestamp(day).normalize()
    return d if is_trading_day(d) else prev_trading_day(d)


def refresh(force: bool = False) -> list[str]:
    """补交易日历。缓存已覆盖到 30 天后就跳过（一年只需要真正请求一两次）。返回错误列表。"""
    _days, end = _load()
    if not force and end is not None and end >= pd.Timestamp.today().normalize() + pd.Timedelta(days=30):
        return []
    try:
        import akshare as ak
        d = ak.tool_trade_date_hist_sina()
        s = pd.to_datetime(d.iloc[:, 0]).dt.strftime("%Y-%m-%d")
        if len(s) < 1000:                   # 接口返回异常短的表，别覆盖好的缓存
            return [f"交易日历只返回 {len(s)} 条，没有覆盖本地"]
        CAL_CSV.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame({"date": s}).to_csv(CAL_CSV, index=False)
        return []
    except Exception as e:  # noqa: BLE001
        return [f"交易日历没更新上：{str(e)[:100]}（沿用本地 / 周末规则）"]
