"""A/B 实验（westock-data 数据源）：三策略加入六只跨境 QDII 前后对比。

与 _intl_broad_ab.py 的区别
--------------------------
上一版用的是腾讯分片（指数×汇率拼长历史 + QDII 前复权价），覆盖 2005/2013 起。
本版改用 **westock-data（腾讯自选股行情接口）** 作为独立数据源复核结论，
但该接口的日线/净值历史硬性只回 **最近 5 年**（kline 无论传 2000 还是 5000 都只回
2021-12-06 起，etf-nav 同样），指数 market 接口也截到同一天。
所以本版只能覆盖 **2021-12 → 2026-12 的 5 年窗口**。

这段窗口的价值：2022 全年港股/美股双杀 + 2023-2024 港股二次探底，
对「恒生能不能提高收益」是最不利、也最能证伪的样本。

标的
----
sz159920 恒生ETF华夏      → ws_hsi      跟踪恒生指数
sh513180 恒生科技ETF华夏  → ws_hstech   跟踪恒生科技
sh513100 纳指ETF国泰      → ws_ndx      跟踪纳斯达克100
sh513030 德国ETF华安      → ws_dax      跟踪德国DAX
sh513880 日经225ETF华安   → ws_jpn      跟踪日经225
sz164824 印度基金LOF      → ws_india    跟踪印度市场

口径
----
QDII 前复权交易价（人民币），已含汇率与基金费用，但也含折溢价与 QDII 额度溢价，
因此「加海外」的收益结论是**乐观上界**。

用法：`./myenv/bin/python experiments/_ws_funds_ab.py`

结论（2026-12-05 实测，5 年窗口 2021-12-07 → 2026-12-04，数据源 westock-data）
-----------------------------------------------------------------------------
0. 数据可信度：westock 与上一版腾讯通道日收益相关 0.87~0.98（六个标的），可交叉复核。
   但 westock 日线硬性只回 5 年（kline 传 2000/5000 都只回 1211~1212 根，etf-nav、
   指数 market 同一天起），因此无法覆盖 2008/2015，改用 _intl_broad_ab.py 的长样本。
1. 单资产 5 年（人民币，QDII 前复权价）：纳指 16.17%、日经 10.75%、德国 8.46%、
   恒生 0.99%、印度 2.32%、恒生科技 -10.41%；同期沪深300 -1.97%。
2. **只有纳指稳定提高收益**：V3-B RP 8.90% → 9.55%（+0.65pp），V3c 8.15% → 8.85%
   （+0.70pp），保守增强 6.89% → 7.35%（+0.46pp）。与前版 20 年长样本的 +0.36pp 同向，
   幅度更大是因为这 5 年纳指本身年化 16.17% —— 属样本红利，不宜按 +0.65pp 外推。
3. 日经是这 5 年的第二优解：RP 9.32%、Calmar 2.89（基线 2.63），但收益增量仍小于纳指。
4. 恒生 / 恒生科技不提高收益：恒生 RP 8.71%（低于基线 8.90%）、V3c 7.52%（低于 8.15%）；
   恒生科技 V3c 6.65%、MDD 恶化到 -6.14%。恒生配 75 日过滤能挽回一点（RP 8.98%，
   MDD -3.12%），本质是降波动资产。
5. **六个全加是明确的负贡献**：V3c 8.15% → 7.01%（MDD -3.45% → -7.58%），
   保守增强 6.89% → 6.37%；只有 RP 勉强持平（8.84% vs 8.90%）。多铺国家不提高收益。
6. 口径警告：面板 us_sp500 与境内 QDII 存在 1 个交易日错位（同日相关 0.14、错开 1 日 0.64），
   会让风险平价**低估相关性、高估分散**，因此上面「加纳指/日经」的增益应按偏乐观理解。
"""
from __future__ import annotations

import subprocess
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
DATA = EXP / "_ws_data"
CLI = Path.home() / ".workbuddy/skills/westock-data/scripts/index.js"

FUNDS = {
    "ws_hsi": "sz159920",
    "ws_hstech": "sh513180",
    "ws_ndx": "sh513100",
    "ws_dax": "sh513030",
    "ws_jpn": "sh513880",
    "ws_india": "sz164824",
}

STRATEGIES = ("V3c 多元", "V3-B 风险平价", "V3-B 保守增强")
BASE_ASSETS = {"V3c 多元": V3C_ASSETS, "V3-B 风险平价": V3B_RP_ASSETS, "V3-B 保守增强": V3B_CON_ASSETS}


# ---------------------------------------------------------------- 取数（带缓存）

def _parse_md(text: str) -> pd.DataFrame:
    """把 CLI 输出的 markdown 表解析成 DataFrame。"""
    rows = [ln for ln in text.splitlines() if ln.startswith("|") and not ln.startswith("| ---")]
    if len(rows) < 2:
        return pd.DataFrame()
    head = [c.strip() for c in rows[0].strip("|").split("|")]
    body = [[c.strip() for c in ln.strip("|").split("|")] for ln in rows[1:]]
    return pd.DataFrame(body, columns=head)


def fetch(code: str) -> pd.Series:
    out = subprocess.run(
        ["node", str(CLI), "kline", code, "day", "2000", "qfq"],
        capture_output=True, text=True, timeout=180,
    ).stdout
    df = _parse_md(out)
    if df.empty:
        raise RuntimeError(f"{code} 取数失败: {out[:200]}")
    df["date"] = pd.to_datetime(df["date"])
    s = df.set_index("date")["last"].astype(float).sort_index()
    return s[~s.index.duplicated(keep="last")]


def series(name: str) -> pd.Series:
    DATA.mkdir(exist_ok=True)
    f = DATA / f"{name}.csv"
    if not f.exists():
        code = FUNDS[name]
        s = fetch(code)
        s.rename("close").to_frame().reset_index().to_csv(f, index=False)
        print(f"  拉取 {name} ({code}): {s.index[0].date()} → {s.index[-1].date()}  {len(s)} 行")
    d = pd.read_csv(f, parse_dates=["date"])
    return d.set_index("date")["close"].astype(float).sort_index()


def _align(s: pd.Series, idx: pd.DatetimeIndex) -> pd.Series:
    return s.reindex(s.index.union(idx)).ffill().reindex(idx)


def build_panel() -> pd.DataFrame:
    panel = load_panel()
    idx = panel.index
    cols = {name: _align(series(name), idx) for name in FUNDS}
    return pd.concat([panel, pd.DataFrame(cols, index=idx)], axis=1)


# ---------------------------------------------------------------- 回测

def with_extra(assets: list[str], extra: list[str]) -> list[str]:
    return list(assets) + [a for a in extra if a not in assets]


def rp_buckets_extra(extra: list[str]) -> dict:
    b = {k: list(v) for k, v in V3B_RP_BUCKETS.items()}
    if extra:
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
    }


def fmt(df: pd.DataFrame) -> str:
    out = df.copy()
    for c in ("CAGR", "MDD", "波动", "最差年"):
        out[c] = (out[c] * 100).map(lambda v: f"{v:.2f}%")
    out["Sharpe"] = out["Sharpe"].map(lambda v: f"{v:.2f}")
    out["Calmar"] = out["Calmar"].map(lambda v: f"{v:.2f}")
    return out.to_string()


def group(title: str, variants: list[tuple[str, list[str]]], trend_modes: bool = True) -> None:
    print(f"\n{'=' * 100}\n{title}\n{'=' * 100}")
    # 关键：所有方案（含基线）强制同一起点，否则基线跑 12.6 年、加入变体跑 4.8 年，数字不可比
    rets = PANEL.pct_change().loc[START:]
    for strat in STRATEGIES:
        rows = []
        for label, extra in variants:
            assets = with_extra(BASE_ASSETS[strat], extra)
            buckets = rp_buckets_extra(extra) if strat == "V3-B 风险平价" else None
            modes = [("", None), ("(含过滤)", extra)] if (trend_modes and strat != "V3-B 保守增强") \
                else [("", None)]
            for tag, te in modes:
                res, start = run(rets, strat, assets, buckets, trend_extra=te)
                rows.append({"方案": label + tag, **metrics(res, start)})
        print(f"\n--- {strat} ---")
        print(fmt(pd.DataFrame(rows).set_index("方案")))


if __name__ == "__main__":
    print("取数（westock-data）...")
    PANEL = build_panel()
    START = "2021-12-07"   # 六只 QDII 日线的共同起点（westock 只回 5 年）
    print(f"\n面板: {PANEL.index[0].date()} → {PANEL.index[-1].date()}, {len(PANEL)} 行")
    for name in FUNDS:
        s = PANEL[name].dropna()
        print(f"  {name:10s} {s.index[0].date()} → {s.index[-1].date()}  ({len(s)} 行)")

    WS = list(FUNDS)

    # 单资产表现：为什么加 A 有用、加 B 没用（窗口内，同为人民币口径）
    print(f"\n单资产表现（{START} 起，QDII 前复权价 / 人民币）:")
    print(f"  {'资产':12s} {'年化':>9s} {'MDD':>9s} {'波动':>8s} {'Sharpe':>7s}")
    for c in ["hs300", "us_sp500", "divlow"] + WS:
        s = PANEL[c].dropna().loc[START:]
        if len(s) < 250:
            continue
        m = perf_metrics(s / s.iloc[0])
        print(f"  {c:12s} {m['cagr']:9.2%} {m['mdd']:9.2%} {m['vol']:8.2%} {m['sharpe']:7.2f}")

    # 相关性：跨境资产之间是否真分散
    print(f"\n相关性（日收益，{START} 起）:")
    cols = ["hs300", "us_sp500", "divlow"] + WS
    print((PANEL[cols].loc[START:].pct_change().corr()).round(2).to_string())

    # 时差检查：面板 us_sp500 与境内 QDII 存在 1 个交易日错位，同日相关会被系统性低估
    if "ws_ndx" in PANEL:
        r_us = PANEL["us_sp500"].loc[START:].pct_change()
        r_etf = PANEL["ws_ndx"].loc[START:].pct_change()
        same = r_us.corr(r_etf)
        lag1 = r_us.corr(r_etf.shift(-1))
        print(f"\n时差检查（us_sp500 vs 纳指ETF 日收益）: 同日 {same:.3f} / 错开 1 日 {lag1:.3f}"
              f"  → 同日相关被低估，真实分散度介于两者之间")

    # 与上一版腾讯数据的交叉校验（同源不同通道）
    old = EXP / "_intl_data"
    if old.exists():
        pairs = [("ws_hsi", "etf_hsi"), ("ws_hstech", "etf_hstech"), ("ws_ndx", "etf_ndx"),
                 ("ws_dax", "etf_dax"), ("ws_jpn", "etf_jpn"), ("ws_india", "etf_india")]
        print("\n数据源交叉校验（westock vs 上一版腾讯，日收益相关）:")
        for a, b in pairs:
            fb = old / f"{b}.csv"
            if not fb.exists():
                continue
            d = pd.read_csv(fb, parse_dates=["date"]).set_index("date")["close"].astype(float)
            ra, rb = PANEL[a].pct_change(), _align(d, PANEL.index).pct_change()
            both = pd.concat([ra, rb], axis=1).dropna()
            print(f"  {a:10s} vs {b:10s} 相关 {both.corr().iloc[0, 1]:.4f}  样本 {len(both)}")

    group("实验 1｜5 年窗口：基线 vs 逐个加入（VIP：同区间可比）", [
        ("基线", []),
        ("+恒生", ["ws_hsi"]),
        ("+恒生科技", ["ws_hstech"]),
        ("+纳指", ["ws_ndx"]),
        ("+德国", ["ws_dax"]),
        ("+日经", ["ws_jpn"]),
        ("+印度", ["ws_india"]),
    ])

    group("实验 2｜5 年窗口：组合叠加（检验分散是否线性见效）", [
        ("基线", []),
        ("+恒生+纳指", ["ws_hsi", "ws_ndx"]),
        ("+纳指+日经+德国", ["ws_ndx", "ws_jpn", "ws_dax"]),
        ("六个全加", WS),
    ])
