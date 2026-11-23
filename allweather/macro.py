"""宏观政策状态（货币 × 信用），月度。

为什么单独一个模块
------------------
`experiments/_policy_signal.py` 已经证明：单次降准/降息对次日涨跌几乎没有信息
（次日均值 +0.2%、标准差 2.3%，信噪比 1:10），真正有内容的是**状态**——货币松不松、
信用扩不扩。那份脚本是研究用的，数据缓存在 `experiments/_policy_*.csv`；页面不能读
实验目录，所以把取数和状态计算搬到这里，与 `holders.py` 同一套写法：

    update()  由「更新数据」按钮调，是**唯一联网**的地方
    load()    页面走这里，只读 `data/macro/policy.csv`

四个源（akshare，都是公开月度数据）：

- `macro_china_money_supply` → M2 / M1 同比，剪刀差 = M1 − M2
- `macro_china_cpi`          → CPI 同比，用来算实际利率
- `macro_china_lpr`          → 1Y LPR（2019-08 之前是贷款基准利率）
- `macro_china_shrzgm`       → 社融月度增量，还原存量后算同比，再取 12 个月变化

**社融存量不能用「12 个月增量滚动和的同比」算**：那样会得到 −3.2% 这种量级错误。
人行的存量序列拿不到，但 2014-12 有公布值 122.86 万亿，用它当基准累加月度增量，
同比才和官方口径一致。

状态怎么判（与实验口径一致，中位数切分）：

- 货币：实际利率（1Y 利率 − CPI）**低于**历史中位 → 宽
- 信用：社融存量同比 **高于**历史中位 → 宽

注意这是**相对历史中位**的松紧，不是绝对水平。所以「宽货币 + 紧信用」这个最容易
误判的组合（钱放出来但没人借，2018、2022 都在这格）才有可能被识别出来。
"""
from __future__ import annotations

import re
import time

import numpy as np
import pandas as pd

from .config import DATA_DIR

MACRO_DIR = DATA_DIR / "macro"
POLICY_CSV = MACRO_DIR / "policy.csv"

# 原始列（从三个源拼出来）+ 派生列，落盘顺序固定，接口按这个顺序读
BASE = ["m2_yoy", "m1_yoy", "cpi_yoy", "rate_1y", "shrzgm_yoy"]
COLS = BASE + ["m1m2", "real_rate", "credit_imp"]

# 月度数据：CPI / 社融每月 9~15 日公布，3 天抓一次足够；接口挂了也不会天天拖慢更新
STALE_DAYS = 3
SDII_BASE = 122.86 * 10000      # 2014-12 社融存量（亿元），还原存量序列的基准


def _month_end(v) -> pd.Timestamp | None:
    """akshare 的「月份」列 → 月末时间戳。

    见过两种格式：`2026年04月` / `202604`。解析不出来就返回 None（上游偶尔有脚注行）。
    """
    s = str(v).strip()
    try:
        if "年" in s:
            y = int(s.split("年")[0])
            m = int(re.search(r"年(\d{1,2})月", s).group(1))
        elif re.fullmatch(r"\d{6}", s):
            y, m = int(s[:4]), int(s[4:6])
        else:
            return None
        if not 1 <= m <= 12:
            return None
        return pd.Timestamp(year=y, month=m, day=1) + pd.offsets.MonthEnd(0)
    except (AttributeError, TypeError, ValueError):
        return None


# ---------------------------------------------------------------- 单源取数
# 每个函数只负责「akshare 原始表 → 本项目的 Series（月末索引）」，不落盘、不抛业务错。

def _f_money() -> pd.DataFrame:
    import akshare as ak

    df = ak.macro_china_money_supply()
    out = pd.DataFrame({
        "m2_yoy": pd.to_numeric(df["货币和准货币(M2)-同比增长"], errors="coerce"),
        "m1_yoy": pd.to_numeric(df["货币(M1)-同比增长"], errors="coerce"),
    })
    out.index = [_month_end(x) for x in df["月份"]]
    out = out[out.index.notna()]
    return out[~out.index.duplicated(keep="last")]


def _f_cpi() -> pd.DataFrame:
    import akshare as ak

    df = ak.macro_china_cpi()
    out = pd.DataFrame({"cpi_yoy": pd.to_numeric(df["全国-同比增长"], errors="coerce")})
    out.index = [_month_end(x) for x in df["月份"]]
    out = out[out.index.notna()]
    return out[~out.index.duplicated(keep="last")]


def _f_rate() -> pd.DataFrame:
    """1 年期政策利率：2019-08 之后用 LPR1Y，之前用贷款基准利率（同一列能一路填下来）。"""
    import akshare as ak

    df = ak.macro_china_lpr()
    d = pd.to_datetime(df["TRADE_DATE"], errors="coerce")
    lpr = pd.to_numeric(df["LPR1Y"], errors="coerce")
    base = pd.to_numeric(df["RATE_1"], errors="coerce")
    s = pd.Series(lpr.fillna(base).values, index=d).dropna()
    s = s[~s.index.duplicated(keep="last")].sort_index()
    # 日频 → 月末（取当月最后一次）
    return pd.DataFrame({"rate_1y": s.resample("ME").last()})


def _f_shrzgm() -> pd.DataFrame:
    """社融存量同比（%）：基准存量 + 月度增量累计，再取 12 个月同比。"""
    import akshare as ak

    df = ak.macro_china_shrzgm()
    v = pd.Series(pd.to_numeric(df["社会融资规模增量"], errors="coerce").values,
                  index=[_month_end(x) for x in df["月份"]]).dropna()
    v = v[v.index.notna()].sort_index()
    v = v[~v.index.duplicated(keep="last")]
    stock = SDII_BASE + v.cumsum()
    yoy = stock.pct_change(12) * 100
    return pd.DataFrame({"shrzgm_yoy": yoy})


_SOURCES = (("M1/M2", _f_money), ("CPI", _f_cpi), ("利率", _f_rate), ("社融", _f_shrzgm))


def _norm_index(df: pd.DataFrame) -> pd.DataFrame:
    """索引统一到 datetime64[ns]。

    akshare 不同接口返回的时间精度不一样（社融是 us、M1/M2 是 ns），直接 join 时
    精度不同的索引对不上，社融整列会变成 NaN —— 2026-11-23 第一次跑就是这样，
    `shrzgm_yoy` 全空但四个源都「抓到了」，不看 dtype 根本查不出来。
    """
    out = df.copy()
    out.index = pd.to_datetime(out.index).astype("datetime64[ns]")
    return out


# ---------------------------------------------------------------- 读写

def _read() -> pd.DataFrame:
    if not POLICY_CSV.exists():
        return pd.DataFrame(columns=COLS)
    try:
        df = pd.read_csv(POLICY_CSV, index_col=0, parse_dates=True)
    except Exception:  # noqa: BLE001  文件坏了当没有，下次点更新重写
        return pd.DataFrame(columns=COLS)
    return df.sort_index()


def _derive(df: pd.DataFrame) -> pd.DataFrame:
    """补齐缺失列并重算派生列。合并新旧数据后统一走这里，避免旧行派生列是空的。"""
    out = df.copy()
    for c in BASE:
        if c not in out:
            out[c] = np.nan
        out[c] = pd.to_numeric(out[c], errors="coerce")
    out = out[BASE]
    out["m1m2"] = out["m1_yoy"] - out["m2_yoy"]
    out["real_rate"] = out["rate_1y"] - out["cpi_yoy"]
    out["credit_imp"] = out["shrzgm_yoy"].diff(12)
    return out[COLS].sort_index()


def load() -> pd.DataFrame:
    """页面用：只读 CSV，不联网。没数据返回空表（前端显示「点更新数据」）。"""
    df = _read()
    if df.empty:
        return df
    return _derive(df)


def update(force: bool = False) -> tuple[list[str], list[str]]:
    """抓四个源、合并、落盘。返回 (说明, 错误)，与其它 update_* 同签名。

    单个源失败**不清空**它已有的历史：合并时新数据优先、旧数据补空缺。
    四个全挂就直接返回错误，不写文件。
    """
    if not force and POLICY_CSV.exists() and (time.time() - POLICY_CSV.stat().st_mtime) < STALE_DAYS * 86400:
        return [], []

    frames: list[pd.DataFrame] = []
    errs: list[str] = []
    for name, fn in _SOURCES:
        try:
            f = fn()
            if f is None or f.empty:
                errs.append(f"{name}没有数据")
            else:
                frames.append(_norm_index(f))
        except Exception as e:  # noqa: BLE001  一个源挂了不影响另外三个
            errs.append(f"{name}没抓到：{type(e).__name__} {str(e)[:70]}")

    if not frames:
        return [], errs or ["宏观数据一个源都没抓到"]

    new = frames[0]
    for f in frames[1:]:
        new = new.join(f, how="outer")

    old = _read()
    if not old.empty:
        # 新值优先（上游会修正历史值），旧值只用来补「这次没抓到的月份」
        new = new.combine_first(old)

    df = _derive(new)
    df.index.name = "date"
    MACRO_DIR.mkdir(parents=True, exist_ok=True)
    df.round(4).to_csv(POLICY_CSV, encoding="utf-8-sig")

    last = df.dropna(subset=["shrzgm_yoy"]).index.max()
    notes = [f"宏观：更新到 {last:%Y年%m月}" if pd.notna(last) else "宏观：已更新"]
    return notes, errs


# ---------------------------------------------------------------- 状态计算

def hs300_monthly() -> pd.Series:
    """沪深300 月末点位（本地 `data/hs300_pe.csv`，页面不联网）。"""
    p = DATA_DIR / "hs300_pe.csv"
    if not p.exists():
        return pd.Series(dtype="float64")
    pe = pd.read_csv(p)
    s = pd.Series(pd.to_numeric(pe["指数"], errors="coerce").values,
                  index=pd.to_datetime(pe["日期"])).dropna().sort_index()
    s = s[~s.index.duplicated(keep="last")]
    return s.resample("ME").last()


def _v(x, nd: int = 4):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return None
    try:
        if pd.isna(x):
            return None
    except (TypeError, ValueError):
        pass
    return round(float(x), nd)


def _pct(s: pd.Series):
    """最新值在历史中的分位（0~100）。历史不足 12 个月不给分位，免得一上来就是 100%。"""
    s = pd.to_numeric(s, errors="coerce").dropna()
    if len(s) < 12:
        return None
    return round(float((s < s.iloc[-1]).mean() * 100))


def state() -> dict:
    """给页面用的一份状态快照：最近 60 个月序列 + 当前象限 + 四象限历史表现。

    不做任何网络访问。没数据时返回 `{"empty": True}`，前端提示点「更新数据」。
    """
    df = load()
    if df.empty:
        return {"empty": True, "rows": [], "quads": [], "now": None}

    # 只保留有实数的月份：利率是日频折出来的，可能比统计数据早一个月出「只有利率」的空行
    live = df.dropna(subset=["m1m2", "shrzgm_yoy"], how="all")
    rows = [{
        "d": f"{d:%Y-%m-%d}",
        "m1m2": _v(r.get("m1m2")), "shrzgm": _v(r.get("shrzgm_yoy")),
        "imp": _v(r.get("credit_imp")), "real": _v(r.get("real_rate")),
        "m2": _v(r.get("m2_yoy")), "rate": _v(r.get("rate_1y")), "cpi": _v(r.get("cpi_yoy")),
    } for d, r in live.iterrows()]

    # 象限判定需要两个指标都在；实际利率要 CPI，社融要 12 个月历史
    m = df.dropna(subset=["real_rate", "shrzgm_yoy"]).copy()
    quads: list[dict] = []
    now = None
    if len(m) >= 24:
        r_med = float(m["real_rate"].median())
        c_med = float(m["shrzgm_yoy"].median())
        m["money"] = np.where(m["real_rate"] <= r_med, "宽", "紧")
        m["credit"] = np.where(m["shrzgm_yoy"] >= c_med, "宽", "紧")

        px = hs300_monthly()
        if not px.empty:
            fwd = (px.shift(-12) / px - 1) * 100
            m["fwd"] = fwd.reindex(m.index)
        else:
            m["fwd"] = np.nan

        for mo in ("宽", "紧"):
            for cr in ("宽", "紧"):
                g = m[(m["money"] == mo) & (m["credit"] == cr)]
                f = g["fwd"].dropna()
                quads.append({
                    "label": f"{mo}货币 + {cr}信用",
                    "money": mo, "credit": cr,
                    "n": int(len(g)),
                    "fwd12": _v(f.median(), 1) if len(f) else None,
                    "win": round(float((f > 0).mean() * 100)) if len(f) else None,
                    "now": False,
                })

        cur = m.iloc[-1]
        label = f"{cur['money']}货币 + {cur['credit']}信用"
        for q in quads:
            q["now"] = q["label"] == label
        hit = next((q for q in quads if q["now"]), None)
        now = {
            "d": f"{m.index[-1]:%Y-%m-%d}",
            "label": label, "money": cur["money"], "credit": cur["credit"],
            "fwd12": hit["fwd12"] if hit else None,
            "win": hit["win"] if hit else None,
            "n": hit["n"] if hit else None,
            "r_med": _v(r_med), "c_med": _v(c_med),
            "real": _v(cur["real_rate"]), "shrzgm": _v(cur["shrzgm_yoy"]),
        }

    last = live.index.max()
    metrics = [
        {"k": "M1−M2", "v": _v(df["m1m2"].dropna().iloc[-1] if df["m1m2"].notna().any() else None),
         "u": "pp", "pct": _pct(df["m1m2"]), "hint": "剪刀差低=钱躺在定期，反向刻度"},
        {"k": "社融存量同比", "v": _v(df["shrzgm_yoy"].dropna().iloc[-1] if df["shrzgm_yoy"].notna().any() else None),
         "u": "%", "pct": _pct(df["shrzgm_yoy"]), "hint": "水平被 price in，看变化"},
        {"k": "信用脉冲", "v": _v(df["credit_imp"].dropna().iloc[-1] if df["credit_imp"].notna().any() else None),
         "u": "pp", "pct": _pct(df["credit_imp"]), "hint": "社融同比的 12 个月变化"},
        {"k": "实际利率", "v": _v(df["real_rate"].dropna().iloc[-1] if df["real_rate"].notna().any() else None),
         "u": "%", "pct": _pct(df["real_rate"]), "hint": "1Y 利率 − CPI，低于中位算宽"},
        {"k": "M2 同比", "v": _v(df["m2_yoy"].dropna().iloc[-1] if df["m2_yoy"].notna().any() else None),
         "u": "%", "pct": _pct(df["m2_yoy"]), "hint": "量的水位"},
    ]

    return {
        "empty": False,
        "asof": f"{last:%Y-%m-%d}" if pd.notna(last) else None,
        "rows": rows,
        "metrics": metrics,
        "now": now,
        "quads": quads,
        "sample": {"from": f"{m.index[0]:%Y-%m}" if len(m) else None,
                   "to": f"{m.index[-1]:%Y-%m}" if len(m) else None, "n": int(len(m))},
    }
