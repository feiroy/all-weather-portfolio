"""多熊市验证：三策略在六段熊市里，「加不加海外宽基」分别是什么表现。

为什么单独写这个脚本
--------------------
1. 基金本身太年轻：恒生ETF 2012-08、纳指ETF 2013-04、德国ETF 2014-08、
   印度LOF 2018-06、日经ETF 2019-06、恒生科技ETF 2021-05；
   westock-data 的日线更短，硬性只回 5 年（2021-12 起），连月度都只有 61 根。
2. 要覆盖多轮熊市，只能用**指数**而非基金。可及的长历史只有两条：
   恒生指数 2003-08（腾讯分片）、纳指 2004-01（腾讯分片），乘汇率折人民币。
   日经 / 德国 / 印度 的长历史指数目前拿不到：东财 push2his 全线断连、
   新浪 index_global_hist_sina 只回 1000 根（≈4 年）、Yahoo/Stooq 限流、
   本机 akshare 已移除 index_investing_global。恒生科技指数 2020-07 才发布，
   物理上不存在更长历史。
3. 所以本脚本分两个口径，各自只在自己数据够得着的窗口里下结论：
   - A 长口径（剔除 divlow，2006-12 起）：恒生/纳指可测 2008、2011、2015、2018、2020、2022。
   - B 生产口径（含 divlow，2013-12 起）：加德国/印度/日经/恒生科技，可测前后 4 段。

方法：策略从起点连续跑到终点（趋势过滤、权重状态都是真的），
     再把净值切到熊市窗口内统计「区间收益 / 区间最大回撤」，
     而不是在每个窗口重新起跑（那会丢掉状态、也不是实盘行为）。

用法：`./myenv/bin/python experiments/_intl_bear_cycles.py`

结论（2026-12-05 实测）
---------------------
1. 数据上限：能覆盖六段熊市的只有恒生（2003-08 起）和纳指（2004-01 起）的**指数**，
   基金本身最早 2012-08（恒生ETF），且 westock-data 只回 5 年。
   德国 QDII 2014-09 起 → 只能覆盖后四段；印度 2018-08、日经 2019-06、恒生科技 2020-07
   更短。日经/德国/印度的长历史指数在所有可及通道都拿不到（见文件头）。
2. **熊市里加不加海外宽基，差别都在 2pp 以内**。V3c 在 2020 疫情、2022 加息段加纳指
   反而更差（-1.2% → -1.5%、6.9% → 5.8%）；风险平价在 2008 段加纳指明显更好
   （1.6% → 4.3%）、2011 段更差（-1.5% → -2.0%）。正负相抵，没有稳定的方向。
3. 熊市抗跌靠的是债券/黄金，不是国家数量：2008 沪深300 -71%、恒生 -60%，而三策略
   基线只有 +1.9%/+1.6%/+2.3%（V3c/RP/B-Con）。
4. 收益增量只在牛市兑现：全期看 +纳指 V3c 7.00→7.22%、RP 6.97→7.33%；
   恒生 V3c 7.00→6.79%（更差）。恒生科技是纯拖累：2022 段 7.7%→5.0%，全期 8.36%→7.56%。
5. 2022 段纳指人民币只跌 7.0%（美元 -16.3%、美元兑人民币 6.45→7.18 升值 11% 对冲），
   说明「买海外」在人民币口径下自带一层汇率缓冲 —— 方向不保证，2015-2016 人民币贬值时
   是顺风，升值时是逆风。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from allweather.backtest import backtest_iv
from allweather.config import V3B_CON_ASSETS, V3B_RP_ASSETS, V3B_RP_BUCKETS, V3C_ASSETS
from allweather.data import load_panel
from allweather.pipeline import strategy_backtest_kwargs
from allweather.stats import perf_metrics
from allweather.strategy_b import backtest_b

EXP = Path(__file__).resolve().parent
ROOT = EXP.parent
INTL = EXP / "_intl_data"

STRATEGIES = ("V3c 多元", "V3-B 风险平价", "V3-B 保守增强")
BASE_ASSETS = {"V3c 多元": V3C_ASSETS, "V3-B 风险平价": V3B_RP_ASSETS, "V3-B 保守增强": V3B_CON_ASSETS}

# 六段熊市：A股/港股为主，兼顾美股。区间取实际顶→底，宁短勿滥。
WINDOWS = [
    ("2008 金融危机", "2007-10-16", "2008-10-28"),
    ("2011 欧债", "2011-04-18", "2011-12-19"),
    ("2015 股灾", "2015-06-12", "2016-02-29"),
    ("2018 贸易战", "2018-01-24", "2019-01-03"),
    ("2020 疫情", "2020-01-20", "2020-03-23"),
    ("2022 加息+港股熊", "2021-02-18", "2022-10-31"),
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
        "etf_jpn": _align(_csv("etf_jpn", INTL), idx),
        "etf_india": _align(_csv("etf_india", INTL), idx),
        "etf_hstech": _align(_csv("hstech", INTL), idx),
    }
    return pd.concat([panel, pd.DataFrame(cols, index=idx)], axis=1)


def add(base: list[str], extra: list[str]) -> list[str]:
    return list(base) + [a for a in extra if a not in base]


def rp_buckets(extra: list[str], drop: list[str] = ()) -> dict:
    b = {k: [x for x in v if x not in drop] for k, v in V3B_RP_BUCKETS.items()}
    if extra:
        b["增长↑"] = add(b["增长↑"], extra)
    return b


def run(rets: pd.DataFrame, strategy: str, assets: list[str], buckets: dict | None,
        trend_extra: list[str] | None = None):
    kw = strategy_backtest_kwargs(strategy)
    kw.pop("assets", None)
    kw.pop("rp_buckets", None)
    if buckets is not None:
        kw["rp_buckets"] = buckets
    if trend_extra:
        kw["equity_trend_assets"] = list(kw.get("equity_trend_assets") or []) + list(trend_extra)
        kw["equity_trend_windows"] = {**(kw.get("equity_trend_windows") or {}),
                                      **{a: 75 for a in trend_extra}}
    sub = rets[assets]
    ok = sub.notna().all(axis=1)
    r = sub.loc[ok.idxmax():]
    if strategy == "V3c 多元":
        kw["assets"] = assets
        return backtest_iv(r, **kw)
    return backtest_b(r, **kw)


def win_stat(nv: pd.Series, a: str, b: str):
    s = nv.loc[a:b]
    if len(s) < 5:
        return None
    return s.iloc[-1] / s.iloc[0] - 1, (s / s.cummax() - 1).min()


def table(title: str, variants: list[tuple[str, list[str]]], drop: list[str] = ()) -> None:
    print(f"\n{'=' * 104}\n{title}\n{'=' * 104}")
    rets = PANEL.pct_change()

    for strat in STRATEGIES:
        base = [a for a in BASE_ASSETS[strat] if a not in drop]
        print(f"\n【{strat}】")
        head = f"{'区间':<16}" + "".join(f"{lb:>18}" for lb, _ in variants)
        print(head)
        results = {}
        for label, extra in variants:
            assets = add(base, extra)
            b = rp_buckets(extra, drop) if strat == "V3-B 风险平价" else None
            te = extra or None
            if strat == "V3-B 保守增强":
                te = None   # 保守增强不做权益趋势过滤，保持一致
            results[label] = run(rets, strat, assets, b, trend_extra=te).nv

        for wname, a, b in WINDOWS:
            cells = []
            for label, _ in variants:
                st = win_stat(results[label], a, b)
                cells.append(f"{st[0]:7.1%}/{st[1]:7.1%}" if st else f"{'-':>16}")
            if all(c.strip() == "-" for c in cells):
                continue
            print(f"{wname:<16}" + "".join(f"{c:>18}" for c in cells))

        # 全期必须同起点：各变体自己的起点不同（+日经只能从 2019 起），
        # 直接各算各的 CAGR 会拿 12.6 年比 7.5 年，必须截到共同可比的起点。
        common = max(nv.index[0] for nv in results.values())
        cells = []
        for label, _ in variants:
            m = perf_metrics(results[label].loc[common:])
            cells.append(f"{m['cagr']:7.2%}/{m['mdd']:7.2%}")
        print(f"{'全期(同起点 ' + str(common.date()) + ')':<16}" + "".join(f"{c:>18}" for c in cells))


if __name__ == "__main__":
    PANEL = build_panel()
    print(f"面板: {PANEL.index[0].date()} → {PANEL.index[-1].date()}, {len(PANEL)} 行")
    for c in ("hsi", "ndx", "etf_dax", "etf_india", "etf_jpn", "etf_hstech"):
        s = PANEL[c].dropna()
        print(f"  {c:10s} {s.index[0].date()} → {s.index[-1].date()}  ({len(s)} 行)")

    # 单资产在每段熊市里跌多少：解释「谁在熊市里真的抗跌」
    print(f"\n单资产区间收益（人民币口径）:")
    print(f"  {'区间':<16}{'沪深300':>12}{'恒生':>12}{'纳指':>12}{'德国':>12}{'日经':>12}{'印度':>12}")
    for wname, a, b in WINDOWS:
        cells = []
        for c in ("hs300", "hsi", "ndx", "etf_dax", "etf_jpn", "etf_india"):
            st = win_stat(PANEL[c].ffill(), a, b)
            ok = st is not None and pd.notna(st[0])
            cells.append(f"{st[0]:12.1%}" if ok else f"{'-':>12}")
        print(f"  {wname:<16}" + "".join(cells))

    table("口径 A｜长样本（剔除 divlow，2006-12 起）：恒生 / 纳指 —— 能覆盖全部六段熊市", [
        ("基线", []),
        ("+恒生", ["hsi"]),
        ("+纳指", ["ndx"]),
        ("+恒生+纳指", ["hsi", "ndx"]),
    ], drop=["divlow"])

    table("口径 B｜生产口径（含 divlow，2013-12 起）：加德国 / 印度 / 日经 / 恒生科技", [
        ("基线", []),
        ("+德国", ["etf_dax"]),
        ("+印度", ["etf_india"]),
        ("+日经", ["etf_jpn"]),
        ("+恒生科技", ["etf_hstech"]),
    ])
