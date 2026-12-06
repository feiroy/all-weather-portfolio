"""A/B 实验：三策略加入海外宽基（恒生 / 恒生科技 / 纳指100 / 德国DAX / 日经225 / 印度）前后对比。

不改任何生产配置（config / targets），只用回测引擎按不同资产列表重跑。

三组区间，各有原因
------------------
1. 长区间（2005-04 起）：只有恒生指数、纳指100 有 2005 前的指数历史（腾讯 2003/2004 起），
   这是唯一能覆盖 2008 GFC 与 2015 股灾的样本。
2. 中区间（2014-09 起）：德国30ETF 513030 的行情起点，加上恒生/纳指，看欧洲分散有没有用。
3. 短区间（2019-06 起）：六个标的全部有人民币可交易价格，是「六个全上」的唯一样本；
   但只有 7 年，且这段海外（纳指/日经/德国）恰好是历史级的强窗口 —— 结论要打折看。

口径
----
- 港股：恒生指数（港币）× HKDCNY，HKDCNY 取 USDCNY × 7.78（港元联系汇率 7.75~7.85，
  用常数近似，年化误差 < 0.1pp）。
- 纳指：纳指点位（美元）× USDCNY，与项目现有 us_sp500 的拼接方式一致。
- 日经 / 德国 / 印度 / 短区间的港股：直接用境内 QDII 的**前复权交易价**（人民币），
  已含汇率与基金费用，但也含折溢价 —— 结论是「乐观上界」。

结论（2026-12-05 实测，本地数据 2026-12-04）
-------------------------------------------
1. **纳指是唯一在长短样本都提高收益的**。剔掉 divlow 的 20.3 年长样本（覆盖 2008）：
   V3-B RP 6.97%/-7.97% → +纳指(过滤) 7.33%/-6.94%（CAGR +0.36pp，MDD 改善 1.03pp）；
   V3c 7.00%/-9.72% → 7.22%/-8.78%。但纳指与 us_sp500 日收益相关 0.93，
   本质是「提高美股科技暴露」，不是新增分散。
2. **恒生是降波动资产、不是收益资产**。20 年维度 6.97% → 6.85%（持平），MDD 改善 1.02pp；
   切到生产口径的 12.6 年（2013-12 起，港股熊市段）就变成 8.56% → 8.07%（-0.49pp）。
   恒生自身 2013-12→2026 年化 0.54%、MDD -49.99%；恒生科技 ETF 2019 起年化 -14.64%。
3. **日经 / 德国 / 印度不提高收益，但配 75 日趋势过滤后明显降回撤**：
   RP 2019-06 起 9.01%/-3.39% → +日经(过滤) 9.01%/-3.16%、+德国(过滤) 8.91%/-3.33%、
   +印度(过滤) 8.97%/-3.25%。
4. **六个全加不会提高收益**。同区间 2021-05 起：RP 8.31%/-3.39% → 8.06%/-5.26%（不加过滤，
   更差）→ 8.21%/-3.06%（加过滤，Calmar 2.45→2.69）。收益没有增量，只是把风险摊给更多资产。
5. **海外权益不设趋势过滤是纯伤害**：恒生科技无过滤 -8.05% vs 有过滤 -3.81%（V3c 2021 起）。

局限：2013-12→2026 是美股历史最强的一段，任何「加美股」的结论都有明显样本偏差；
短样本（日经/德国/印度）只有 7 年，且恰好落在海外强窗口。

用法：`./myenv/bin/python experiments/_intl_broad_ab.py`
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
DATA = EXP / "_intl_data"

STRATEGIES = ("V3c 多元", "V3-B 风险平价", "V3-B 保守增强")
BASE_ASSETS = {"V3c 多元": V3C_ASSETS, "V3-B 风险平价": V3B_RP_ASSETS, "V3-B 保守增强": V3B_CON_ASSETS}


def _series(name: str) -> pd.Series:
    d = pd.read_csv(DATA / f"{name}.csv", parse_dates=["date"])
    return d.set_index("date")["close"].sort_index().astype(float)


def _fx(name: str) -> pd.Series:
    d = pd.read_csv(ROOT / "data" / f"{name}.csv", parse_dates=["date"])
    return d.set_index("date")["close"].sort_index().astype(float)


def _align(s: pd.Series, idx: pd.DatetimeIndex) -> pd.Series:
    """对齐到 A 股交易日历（不同市场日历不同，ffill 到下一个 A 股交易日）。"""
    return s.reindex(s.index.union(idx)).ffill().reindex(idx)


def build_panel() -> pd.DataFrame:
    """现有净值面板 + 海外宽基列（价格/点位原样，回测只用 pct_change）。"""
    panel = load_panel()
    idx = panel.index
    usdcny = _fx("usdcny")
    hkd = usdcny * 7.78
    cols = {
        # 指数 × 汇率 → 人民币
        "hsi": _align(_series("hsi") * _align(hkd, _series("hsi").index), idx),
        "ndx": _align(_series("ndx") * _align(usdcny, _series("ndx").index), idx),
        # QDII 前复权价（已是人民币）
        "etf_hsi": _align(_series("etf_hsi"), idx),
        "etf_hstech": _align(_series("etf_hstech"), idx),
        "etf_ndx": _align(_series("etf_ndx"), idx),
        "etf_dax": _align(_series("etf_dax"), idx),
        "etf_jpn": _align(_series("etf_jpn"), idx),
        "etf_india": _align(_series("etf_india"), idx),
    }
    return pd.concat([panel, pd.DataFrame(cols, index=idx)], axis=1)


def with_extra(assets: list[str], extra: list[str]) -> list[str]:
    return list(assets) + [a for a in extra if a not in assets]


def rp_buckets_extra(extra: list[str], new_bucket: bool = False) -> dict:
    """把海外权益放进风险平价的权益桶（默认并入「增长↑」；new_bucket 则单开一桶）。"""
    b = {k: list(v) for k, v in V3B_RP_BUCKETS.items()}
    if not extra:
        return b
    if new_bucket:
        b["增长↑海外"] = list(extra)
    else:
        b["增长↑"] = with_extra(b["增长↑"], extra)
    return b


def run(rets: pd.DataFrame, strategy: str, assets: list[str], buckets: dict | None = None,
        trend_extra: list[str] | None = None):
    kw = strategy_backtest_kwargs(strategy)
    kw.pop("assets", None)
    kw.pop("rp_buckets", None)
    kw["track_weights"] = True
    if buckets is not None:
        kw["rp_buckets"] = buckets
    # 公平对比：新海外权益与现有 us_sp500 用同一套趋势过滤（75 日，跌破转 credit）
    if trend_extra:
        kw["equity_trend_assets"] = list(kw.get("equity_trend_assets") or []) + list(trend_extra)
        kw["equity_trend_windows"] = {**(kw.get("equity_trend_windows") or {}),
                                      **{a: 75 for a in trend_extra}}

    sub = rets[assets]
    ok = sub.notna().all(axis=1)
    r = sub.loc[ok.idxmax():]
    if strategy == "V3c 多元":
        kw["assets"] = assets
        res = backtest_iv(r, **kw)
    else:
        res = backtest_b(r, **kw)
    return res, r.index[0]


def metrics(res, start) -> dict:
    m = perf_metrics(res.nv)
    nv = res.nv
    yr = nv.resample("YE").last()
    first = pd.Series([nv.iloc[0]], index=[nv.index[0]])
    yret = pd.concat([first, yr]).pct_change().dropna()
    return {
        "起点": str(pd.Timestamp(start).date()),
        "年数": round(m["n_years"], 1),
        "CAGR": m["cagr"],
        "MDD": m["mdd"],
        "Sharpe": m["sharpe"],
        "Calmar": m["calmar"],
        "波动": m["vol"],
        "最差年": yret.min(),
        "正年%": (yret > 0).mean(),
    }


def fmt(df: pd.DataFrame) -> str:
    out = df.copy()
    for c in ("CAGR", "MDD", "波动", "最差年", "正年%"):
        out[c] = (out[c] * 100).map(lambda v: f"{v:.2f}%")
    out["Sharpe"] = out["Sharpe"].map(lambda v: f"{v:.2f}")
    out["Calmar"] = out["Calmar"].map(lambda v: f"{v:.2f}")
    return out.to_string()


def avg_weight(res, assets: list[str]) -> str:
    w = res.weight_df
    if w is None or not len(w):
        return ""
    a = w.mean().reindex(assets).dropna()
    return " ".join(f"{k}={v:.1%}" for k, v in a.items() if v > 0.005)


def group(title: str, cutoff: str | None, variants: list[tuple[str, list[str]]],
          buckets_mode: str = "join", trend_modes: bool = False) -> None:
    print(f"\n{'=' * 96}\n{title}\n{'=' * 96}")
    rets_all = PANEL.pct_change()
    rets = rets_all.loc[pd.Timestamp(cutoff):] if cutoff else rets_all

    for strat in STRATEGIES:
        rows, weights = [], {}
        for label, extra in variants:
            assets = with_extra(BASE_ASSETS[strat], extra)
            buckets = rp_buckets_extra(extra, new_bucket=(buckets_mode == "new"))
            # 保守增强本来就不做权益趋势过滤；V3c / 风险平价做，所以给两版
            modes = [("", None), (" (含过滤)", extra)] if (trend_modes and strat != "V3-B 保守增强") else [("", None)]
            for tag, te in modes:
                res, start = run(rets, strat, assets,
                                 buckets if strat == "V3-B 风险平价" else None, trend_extra=te)
                rows.append({"方案": label + tag, **metrics(res, start)})
                weights[label + tag] = avg_weight(res, assets)
        df = pd.DataFrame(rows).set_index("方案")
        print(f"\n--- {strat} ---")
        print(fmt(df))
        if strat == "V3-B 风险平价" and not trend_modes:
            for k, v in weights.items():
                print(f"  平均权重 {k}: {v}")


if __name__ == "__main__":
    PANEL = build_panel()
    print(f"面板: {PANEL.index[0].date()} → {PANEL.index[-1].date()}, {len(PANEL)} 行")
    for c in ("hsi", "ndx", "etf_hsi", "etf_ndx", "etf_dax", "etf_jpn", "etf_india", "etf_hstech"):
        s = PANEL[c].dropna()
        print(f"  {c:10s} {s.index[0].date()} → {s.index[-1].date()}  ({len(s)} 行)")

    # 相关性：新资产 vs 现有权益
    r = PANEL.pct_change()
    print("\n相关性（日收益，2005 起）:")
    print(r[["hs300", "us_sp500", "divlow", "hsi", "ndx"]].corr().round(2).to_string())
    r2 = r.loc["2019-06-25":]
    print("\n相关性（日收益，2019-06 起）:")
    print(r2[["hs300", "us_sp500", "etf_hsi", "etf_hstech", "etf_ndx", "etf_dax", "etf_jpn",
              "etf_india"]].corr().round(2).to_string())

    # 单资产自身表现：解释「为什么加 A 有用、加 B 没用」
    for start, cols in [
        ("2013-12-20", ["hs300", "us_sp500", "divlow", "hsi", "ndx"]),
        ("2019-06-25", ["hs300", "us_sp500", "etf_hsi", "etf_hstech", "etf_ndx", "etf_dax",
                        "etf_jpn", "etf_india"]),
    ]:
        print(f"\n单资产表现（{start} 起，人民币口径）:")
        for c in cols:
            s = PANEL[c].dropna().loc[start:]
            if len(s) < 250:
                continue
            m = perf_metrics(s / s.iloc[0])
            print(f"  {c:11s} 年化 {m['cagr']:7.2%}   MDD {m['mdd']:7.2%}   波动 {m['vol']:6.2%}")

    group("实验 A｜三策略共同区间 2013-12 起：+恒生指数 / +纳指100（含/不含趋势过滤）", None, [
        ("基线", []),
        ("+恒生", ["hsi"]),
        ("+纳指", ["ndx"]),
        ("+恒生+纳指", ["hsi", "ndx"]),
    ], trend_modes=True)

    group("实验 B｜2014-09 起：+恒生 / +纳指 / +德国（人民币可交易价）", "2014-09-05", [
        ("基线", []),
        ("+恒生", ["etf_hsi"]),
        ("+纳指", ["etf_ndx"]),
        ("+德国", ["etf_dax"]),
        ("+恒生+纳指+德国", ["etf_hsi", "etf_ndx", "etf_dax"]),
    ], trend_modes=True)

    group("实验 C｜2019-06 起：逐个加（恒生科技单独，区间更短）", "2019-06-25", [
        ("基线", []),
        ("+恒生科技", ["etf_hstech"]),
        ("+日经", ["etf_jpn"]),
        ("+德国", ["etf_dax"]),
        ("+印度", ["etf_india"]),
    ], trend_modes=True)

    group("实验 C2｜同区间 2021-05 起：基线 vs 六个全加（唯一可比口径）", "2021-05-26", [
        ("基线(同区间)", []),
        ("+六个全加", ["etf_hsi", "etf_hstech", "etf_ndx", "etf_dax", "etf_jpn", "etf_india"]),
    ], trend_modes=True)

    # 实验 D：divlow 的指数代理只到 2013-12，把三策略拽到 2013-12 起，
    # 覆盖不到 2008 GFC。剔掉 divlow 才能从面板起点 2006-12 跑 —— 这一段才是「海外权益会不会救命/要命」的关键。
    print(f"\n{'=' * 96}\n实验 D｜剔除 divlow 的长样本 2006-12 起（覆盖 2008 GFC，仅验证性质，非生产配置）\n{'=' * 96}")
    rets = PANEL.pct_change()
    nodiv_v3c = [a for a in V3C_ASSETS if a != "divlow"]
    nodiv_rp = [a for a in V3B_RP_ASSETS if a != "divlow"]
    nodiv_buckets = {k: [x for x in v if x != "divlow"] for k, v in V3B_RP_BUCKETS.items()}
    for strat, base, buckets in [("V3c 多元", nodiv_v3c, None),
                                 ("V3-B 风险平价", nodiv_rp, nodiv_buckets)]:
        rows = []
        for label, extra, te in [
            ("基线(无divlow)", [], None),
            ("+恒生(过滤)", ["hsi"], ["hsi"]),
            ("+纳指(过滤)", ["ndx"], ["ndx"]),
            ("+恒生+纳指(过滤)", ["hsi", "ndx"], ["hsi", "ndx"]),
        ]:
            assets = with_extra(base, extra)
            b = None
            if buckets is not None:
                b = {k: list(v) for k, v in buckets.items()}
                if extra:
                    b["增长↑"] = with_extra(b["增长↑"], extra)
            res, start = run(rets, strat, assets, b, trend_extra=te)
            rows.append({"方案": label, **metrics(res, start)})
        print(f"\n--- {strat} ---")
        print(fmt(pd.DataFrame(rows).set_index("方案")))
