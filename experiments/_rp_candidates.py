"""风险平价（V3-B RP）单基金加仓的稳健性检验：胜率，而不是点估计。

问题
----
只看全期 CAGR 差 0.x pp 不足以判断「确定性」：同一只基金在 12.6 年口径与 5 年口径
符号会翻（恒生科技 12.6 年 +0.62pp、5 年 -0.50pp），说明点估计受样本期支配。
本脚本改为滚动窗口重采样：在数百个不同起点上重跑基线 vs 加仓版，
统计超额收益的**胜率与分布**，这才是「确定性」的量化。

方法
----
- 窗口长度 3 年，起点按月滚动（月末），要求窗口内基线与候选资产都有数据。
- 每个窗口分别跑「基线」与「基线+候选」的风险平价回测，比较年化收益差。
- 两个口径：
  B1 生产口径（含 divlow，2013-12 起）—— 六只候选全部可比。
  B2 长口径（剔除 divlow，2006-12 起）—— 只有恒生/纳指有长历史，但能覆盖 2008-2012。
- 3 年窗口起点处趋势过滤需要 75 日预热，基线与候选同样受影响，不构成单边偏差。

用法：`./myenv/bin/python experiments/_rp_candidates.py`
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from allweather.backtest import backtest_iv
from allweather.config import V3B_RP_ASSETS, V3B_RP_BUCKETS
from allweather.data import load_panel
from allweather.pipeline import strategy_backtest_kwargs
from allweather.stats import perf_metrics
from allweather.strategy_b import backtest_b

EXP = Path(__file__).resolve().parent
ROOT = EXP.parent
INTL = EXP / "_intl_data"

CANDIDATES = [
    ("+纳指", "ndx"),
    ("+恒生", "hsi"),
    ("+德国", "etf_dax"),
    ("+印度", "etf_india"),
    ("+日经", "etf_jpn"),
    ("+恒生科技", "etf_hstech"),
]


def _csv(name: str, base: Path) -> pd.Series:
    d = pd.read_csv(base / f"{name}.csv", parse_dates=["date"])
    return d.set_index("date")["close"].astype(float).sort_index()


def _align(s: pd.Series, idx: pd.DatetimeIndex) -> pd.Series:
    return s.reindex(s.index.union(idx)).ffill().reindex(idx)


def build_panel() -> pd.DataFrame:
    panel = load_panel()
    idx = panel.index
    usdcny = _csv("usdcny", ROOT / "data")
    hkd = usdcny * 7.78
    hsi_raw, ndx_raw = _csv("hsi", INTL), _csv("ndx", INTL)
    cols = {
        "hsi": _align(hsi_raw * _align(hkd, hsi_raw.index), idx),
        "ndx": _align(ndx_raw * _align(usdcny, ndx_raw.index), idx),
        "etf_dax": _align(_csv("etf_dax", INTL), idx),
        "etf_india": _align(_csv("etf_india", INTL), idx),
        "etf_jpn": _align(_csv("etf_jpn", INTL), idx),
        "etf_hstech": _align(_csv("hstech", INTL), idx),
    }
    return pd.concat([panel, pd.DataFrame(cols, index=idx)], axis=1)


def rp_run(rets: pd.DataFrame, assets: list[str], buckets: dict, trend_extra: list[str] | None = None):
    kw = strategy_backtest_kwargs("V3-B 风险平价")
    kw.pop("assets", None)
    kw.pop("rp_buckets", None)
    kw["rp_buckets"] = buckets
    if trend_extra:
        kw["equity_trend_assets"] = list(kw.get("equity_trend_assets") or []) + list(trend_extra)
        kw["equity_trend_windows"] = {**(kw.get("equity_trend_windows") or {}),
                                      **{a: 75 for a in trend_extra}}
    return backtest_b(rets[assets], **kw).nv


def cagr(nv: pd.Series) -> float:
    if len(nv) < 60 or nv.iloc[0] <= 0:
        return float("nan")
    return (nv.iloc[-1] / nv.iloc[0]) ** (252 / len(nv)) - 1


def buckets_with(extra: list[str], drop: list[str] = ()) -> dict:
    b = {k: [x for x in v if x not in drop] for k, v in V3B_RP_BUCKETS.items()}
    if extra:
        b["增长↑"] = b["增长↑"] + [a for a in extra if a not in b["增长↑"]]
    return b


def block(title: str, base_assets: list[str], drop: list[str], start: str, cands: list[tuple[str, str]]):
    print(f"\n{'=' * 100}\n{title}\n{'=' * 100}")
    rets = PANEL.pct_change()
    last = rets.index[-1]
    starts = pd.date_range(start, last - pd.DateOffset(years=3), freq="ME")

    # 基线只跑一次/窗口
    base_nv = {}
    for s in starts:
        e = s + pd.DateOffset(years=3)
        sub = rets.loc[s:e, base_assets]
        if sub.isna().any().any() or len(sub) < 500:
            continue
        base_nv[s] = rp_run(sub, base_assets, buckets_with([], drop))
    print(f"可用基线窗口 {len(base_nv)} 个")

    rows = []
    for label, col in cands:
        assets = base_assets + [col]
        excess = []
        for s, nb in base_nv.items():
            e = s + pd.DateOffset(years=3)
            sub = rets.loc[s:e, assets]
            if sub.isna().any().any():
                continue
            nc = rp_run(sub, assets, buckets_with([col], drop), trend_extra=[col])
            excess.append(cagr(nc) - cagr(nb))
        if not excess:
            rows.append({"方案": label, "窗口": 0})
            continue
        x = pd.Series(excess)
        rows.append({
            "方案": label,
            "窗口": len(x),
            "胜率": (x > 0).mean(),
            "中位超额": x.median(),
            "均值超额": x.mean(),
            "最差": x.min(),
            "最好": x.max(),
            "t值": x.mean() / (x.std(ddof=1) / len(x) ** 0.5) if len(x) > 2 else float("nan"),
        })
    df = pd.DataFrame(rows).set_index("方案")
    out = df.copy()
    for c in ("胜率", "中位超额", "均值超额", "最差", "最好"):
        out[c] = out[c].map(lambda v: f"{v * 100:6.2f}%" if pd.notna(v) else "   -  ")
    out["t值"] = out["t值"].map(lambda v: f"{v:5.2f}" if pd.notna(v) else "  -  ")
    print(out.to_string())


def yearly(base_assets: list[str], drop: list[str], cands: list[list[str]]):
    """逐年超额：看收益增量是集中在某一年，还是分散在多数年份。"""
    print(f"\n{'=' * 100}\n逐年超额（生产口径，%）：收益增量是集中还是分散\n{'=' * 100}")
    rets = PANEL.pct_change()
    sub = rets.loc["2013-12-19":, base_assets]
    ok = sub.notna().all(axis=1)
    b = rp_run(rets.loc[ok.idxmax():, base_assets], base_assets, buckets_with([], drop))
    by = b.resample("YE").last()
    base_y = pd.concat([pd.Series([b.iloc[0]], index=[b.index[0]]), by]).pct_change().dropna()

    years = [d.year for d in base_y.index]
    print(f"{'年份':<8}" + "".join(f"{lb:>12}" for lb, _ in CANDIDATES))
    print(f"{'基线收益':<8}" + f"{base_y.iloc[0]:>12.1%}".rjust(0) + " " * 0)
    res = {}
    for lb, col in CANDIDATES:
        assets = base_assets + [col]
        sub2 = rets.loc[:, assets]
        ok2 = sub2.notna().all(axis=1)
        nv = rp_run(rets.loc[ok2.idxmax():, assets], assets, buckets_with([col], drop), trend_extra=[col])
        y = nv.resample("YE").last()
        ys = pd.concat([pd.Series([nv.iloc[0]], index=[nv.index[0]]), y]).pct_change().dropna()
        res[lb] = (ys - base_y.reindex(ys.index)).dropna()

    for yr in years:
        cells = []
        for lb, _ in CANDIDATES:
            v = res[lb].get(pd.Timestamp(f"{yr}-12-31"), float("nan"))
            cells.append(f"{v * 100:11.1f}%" if pd.notna(v) else f"{'-':>12}")
        print(f"{yr:<8}" + "".join(cells))
    print(f"{'正数年数':<8}" + "".join(
        f"{int((res[lb] > 0).sum()):>7}/{len(res[lb]):<4}" for lb, _ in CANDIDATES))


if __name__ == "__main__":
    PANEL = build_panel()
    print(f"面板: {PANEL.index[0].date()} → {PANEL.index[-1].date()}")
    for _, c in CANDIDATES:
        s = PANEL[c].dropna()
        print(f"  {c:10s} {s.index[0].date()} → {s.index[-1].date()}  ({len(s)} 行)")

    # 相关性（同日）：候选与现有海外权益是否重复
    print("\n相关性与波动（生产口径区间，日收益）:")
    win = PANEL.loc["2013-12-19":]
    cols = ["hs300", "us_sp500"] + [c for _, c in CANDIDATES]
    print(win[cols].pct_change().corr().round(2).to_string())

    block("B1 生产口径（含 divlow，2013-12 起）：滚动 3 年窗口的超额分布",
          V3B_RP_ASSETS, [], "2013-12-31", CANDIDATES)

    block("B2 长口径（剔除 divlow，2006-12 起）：只有恒生/纳指够长，但覆盖 2008-2012",
          [a for a in V3B_RP_ASSETS if a != "divlow"], ["divlow"], "2006-12-31",
          [c for c in CANDIDATES if c[1] in ("ndx", "hsi")])

    yearly(V3B_RP_ASSETS, [], [])
