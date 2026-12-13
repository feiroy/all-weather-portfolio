"""价格序列技术指标：均线 / MACD / RSI / BOLL / BIAS / 神奇九转（纯函数）。

为什么单独一个模块
------------------
原来全项目只有一条 SMA，而且有两份实现：`rebalance._sma_filter`（算策略目标权重）
和 `chart_html.trend_sma`（画信号线）。MACD、RSI、BOLL、九转一条都没有 —— 基金详情页
`MultiLine` 的 `panels` 早就把扩展位留好了（docs/rules/h5-charts.md「扩展位」），
缺的就是「在 close 序列上算出来」这一层。

这里只收**基于收盘价一条线**的指标。K 线、ATR、KDJ 需要开高低收：
本项目所有行情在 `fetch.py` 里都被归一成 `date, close`（场外基金只有单位净值，
本来就没有 OHLC），要加得先改取数层和全部缓存口径，不在这个模块里假装有。

口径（改任何一条都要同步改测试，别在页面里另写一份）
--------------------------------------------------
* `sma` = **含当日** 的常规均线，终端上看到的 MA20 就是它。
  策略信号线**不是它**：`trend_sma` / `backtest` 用 `shift(1)`（截至前一交易日），
  避免当日价格进自己的比较基准。两者差一天，都对，用途不同，不许互相替换。
* `macd` 的柱 `hist = 2 × (DIF − DEA)`，国内（通达信 / 同花顺）口径，不是 DIF−DEA。
* `rsi` 用 Wilder 平滑（等价通达信 `SMA(X,1,N)`），不是简单均值。
* `boll` 的标准差用总体口径（`ddof=0`，通达信 `STD` 同此）。
* 数据不足一律给 NaN，不给 0 —— 前端靠 null 断线，填 0 会在图上画一条假线。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# 页面要用的默认参数，与 index 名一一对应：改这里就等于改前端看到的列
MA_WINDOWS = (20, 60)
MACD_PARAMS = (12, 26, 9)
RSI_N = 14
BOLL_N = 20
BOLL_K = 2.0


def _clean(series) -> pd.Series:
    """统一成 float Series，索引原样保留（不排序、不去重、不丢行）。"""
    s = pd.Series(series, copy=False)
    return pd.to_numeric(s, errors="coerce").astype(float)


def sma(series, window: int) -> pd.Series:
    """含当日的 N 期简单均线；不足 N 个观测的位置是 NaN。"""
    s = _clean(series)
    window = int(window)
    if window <= 0:
        raise ValueError("均线窗口必须是正整数")
    return s.rolling(window=window, min_periods=window).mean()


def ema(series, span: int) -> pd.Series:
    """指数均线（adjust=False 的递推式，等价通达信 EMA）；前 span-1 个点 NaN。

    不用 min_periods=1：那样前几天的值几乎等于种子价，会画出一段「假均线」，
    图上又看不出来它是假的。
    """
    s = _clean(series)
    span = int(span)
    if span <= 0:
        raise ValueError("EMA 周期必须是正整数")
    return s.ewm(span=span, adjust=False, min_periods=span).mean()


def macd(series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    """MACD：列 dif / dea / hist，柱 = 2 × (DIF − DEA)。

    DIF 要等慢线 EMA 有值（前 slow-1 个点 NaN），DEA 再等 signal 个点。
    """
    s = _clean(series)
    dif = ema(s, fast) - ema(s, slow)
    dea = ema(dif, signal)
    hist = 2.0 * (dif - dea)
    return pd.DataFrame({"dif": dif, "dea": dea, "hist": hist}, index=s.index)


def rsi(series, window: int = RSI_N) -> pd.Series:
    """RSI（Wilder 平滑）。全涨给 100，全跌给 0，完全不动给 NaN（无定义）。"""
    s = _clean(series)
    window = int(window)
    delta = s.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1.0 / window, adjust=False, min_periods=window).mean()
    avg_loss = loss.ewm(alpha=1.0 / window, adjust=False, min_periods=window).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    out = 100.0 - 100.0 / (1.0 + rs)
    out = out.mask((avg_loss == 0) & (avg_gain > 0), 100.0)
    out = out.mask((avg_loss == 0) & (avg_gain == 0), np.nan)
    return out.where(avg_gain.notna() & avg_loss.notna())


def boll(series, window: int = BOLL_N, k: float = BOLL_K) -> pd.DataFrame:
    """布林带：mid / upper / lower（mid 就是同周期 SMA，std 用 ddof=0）。"""
    s = _clean(series)
    mid = sma(s, window)
    std = s.rolling(window=int(window), min_periods=int(window)).std(ddof=0)
    return pd.DataFrame({"mid": mid, "upper": mid + k * std, "lower": mid - k * std}, index=s.index)


def bias(series, window: int = 6) -> pd.Series:
    """乖离率（%）：(收盘 / N 日均线 − 1) × 100。"""
    s = _clean(series)
    m = sma(s, window)
    return (s / m - 1.0) * 100.0


def td_sequential(series) -> pd.Series:
    """神奇九转（TD Setup）：收盘连续高于/低于 4 天前收盘的计数。

    涨计数为正（1…9），跌计数为负（-1…-9），中断归零、给 NaN（那一行不画数）。
    计到 9 就停在那里，等新的连续段重新从 1 起算 —— 与同花顺「九转序列」一致。
    """
    s = _clean(series)
    sign = np.sign(s - s.shift(4))
    up = down = 0
    out: list[float] = []
    for v in sign.tolist():
        if v != v or v == 0:          # NaN 或平盘：两边的计数都中断
            up = down = 0
            out.append(np.nan)
        elif v > 0:
            up += 1
            down = 0
            out.append(float(min(up, 9)))
        else:
            down += 1
            up = 0
            out.append(-float(min(down, 9)))
    return pd.Series(out, index=s.index, dtype=float)


def compute_all(close, ma=MA_WINDOWS) -> pd.DataFrame:
    """一次性算全（ma20 / ma60 / dif / dea / hist / rsi14 / boll / bias6 / td），列名固定。

    给报表、邮件摘要这类一次要多个指标的地方用；H5 只需要 `payload` 里那几个。
    """
    s = _clean(close)
    out = pd.DataFrame(index=s.index)
    for n in ma:
        out[f"ma{int(n)}"] = sma(s, n)
    m = macd(s, *MACD_PARAMS)
    out["dif"], out["dea"], out["hist"] = m["dif"], m["dea"], m["hist"]
    out[f"rsi{RSI_N}"] = rsi(s, RSI_N)
    b = boll(s)
    out["boll_mid"], out["boll_up"], out["boll_low"] = b["mid"], b["upper"], b["lower"]
    out["bias6"] = bias(s, 6)
    out["td"] = td_sequential(s)
    return out


def payload(close, ndigits: int = 4) -> dict:
    """H5 基金详情页的指标包：与传入 close 的行一一对齐的 JSON 数组，NaN → None。

    只给页面真正画的列（均线 + MACD）。RSI / BOLL / 九转先留在库里，
    等页面真要挂的时候再加列，不要让接口提前变胖。
    """
    s = _clean(close)
    cols: dict[str, pd.Series] = {f"ma{int(n)}": sma(s, n) for n in MA_WINDOWS}
    m = macd(s)
    cols.update({"dif": m["dif"], "dea": m["dea"], "hist": m["hist"]})
    out: dict[str, list] = {}
    for key, series in cols.items():
        out[key] = [None if pd.isna(v) else round(float(v), ndigits) for v in series.tolist()]
    return out
