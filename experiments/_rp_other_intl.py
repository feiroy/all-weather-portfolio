"""其余五只海外宽基：在「用户模拟策略口径」上重测，确认是否真的都不行。

问题
----
`_rp_candidates.py` 的滚动胜率检验（204/120 窗口）跑在 `config.V3B_RP_ASSETS`（项目默认 8 只 ETF）上，
`_rp_candidates_cli.py` 只把**纳指**搬到用户策略 `s1794201271532`（场外基金）口径上做了交叉验证。
其余五只（恒生 / 恒生科技 / 德国 / 日经 / 印度）从未在用户口径上测过，
所以「只有纳指行」这个结论对那五只仍是「生产口径证据」，不是「用户口径证据」。

本脚本补这个缺口：同一策略记录、同一引擎参数、同一滚动窗口方法，把六只候选逐个加进「增长↑」桶。

口径（必须分开读）
----
- `hsi`、`ndx` = 指数 × 汇率，**不含基金管理费、不含 QDII 溢价**，是偏乐观的价格序列。
- `etf_dax` / `etf_jpn` / `etf_india` / `etf_hstech` = 境内 QDII 前复权交易价，
  已含汇率与基金费用，**但也含折溢价**，同样是偏乐观（2021-2026 溢价扩张）。
- 两种口径都缺「买入时溢价」，所以任何正的超额都应视为上界。

结论（2026-12-06 实测，53 窗口 / 恒生科技 41 窗口）
----
| 候选 | 无过滤 | 75 日过滤 |
|---|---|---|
| 纳指 | 100.0% / +0.83pp | 98.1% / +0.37pp |
| 日经 | 79.2% / +0.29pp | 45.3% / -0.05pp |
| 印度 | 62.3% / +0.33pp | 75.5% / +0.48pp |
| 德国 | 64.2% / +0.15pp | 67.9% / +0.12pp |
| 恒生科技 | 51.2% / +0.11pp | 22.0% / -0.34pp |
| 恒生 | 41.5% / -0.27pp | 45.3% / -0.18pp |

同起点全期（2019-07-31，恒生科技 2020-07-28）：基线 9.03%/-3.60%，+纳指 9.80%/-4.08%，
+日经 9.26%/-5.24%，+德国 8.92%/-5.68%，+印度 8.92%/-4.78%，+恒生 8.52%/-3.94%，+恒生科技 8.78%/-3.88%。

**日经 79% 不能采信为「日经行」**：同样窗口的生产基线只给 60.4%（`_rp_nofilter_check.py`），
差异来自基线构成。德国同理（生产 2013 起 28.8% vs 用户 64.2%），窗口期与基线各贡献一半。
所以本表只能读「在你这套场外基金基线上」的表现，不能当普适结论。

用法：`./myenv/bin/python experiments/_rp_other_intl.py`
"""
from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "streamlit_app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd

import _rp_candidates as M
from allweather.custom_backtest import build_engine_kwargs, prepare_funds, run_engine
from allweather.stats import perf_metrics

REC_ID = "s1794201271532"
START = "2019-07-31"

CANDIDATES = [
    ("hsi", "恒生指数", "指数×HKDCNY"),
    ("ndx", "纳指100", "指数×USDCNY"),
    ("etf_hstech", "恒生科技", "QDII 前复权"),
    ("etf_dax", "德国DAX", "QDII 前复权"),
    ("etf_jpn", "日经225", "QDII 前复权"),
    ("etf_india", "印度", "QDII 前复权"),
]


def load_rec() -> dict:
    recs = json.load(open(ROOT / "data" / "strategies.json"))["strategies"]
    return [r for r in recs if r["id"] == REC_ID][0]


def build_user_panel() -> tuple[pd.DataFrame, list[str]]:
    """用户策略的场外基金收益 + 六只候选的收益列。返回 (面板, 基线列名)。"""
    p = M.build_panel()
    rec = load_rec()
    prep = prepare_funds(rec.get("funds") or [], p, str(rec.get("start") or "2015-01-01"))
    base = prep["fund_rets"][prep["keys"]].copy()
    base_cols = list(base.columns)
    rets = base.copy()
    for c, _, _ in CANDIDATES:
        rets[c] = p[c].pct_change().reindex(rets.index)
    return rets, base_cols


def run(rets: pd.DataFrame, add: list[str], trend_days: int | None):
    """在用户策略记录上跑回测。add 为空即基线。"""
    rec = load_rec()
    tm = {str(k): int(v) for k, v in (rec.get("trend_map") or {}).items() if int(v or 0) > 0}
    buckets = {k: list(v) for k, v in (rec.get("rp_buckets") or {}).items()}
    for a in add:
        buckets["增长↑"] = buckets["增长↑"] + [a]
        if trend_days:
            tm[a] = trend_days
    cols = [c for c in rets.columns
            if c in set(sum(buckets.values(), [])) or c in ("bond_30y",)]
    sub = rets[cols]
    kw = build_engine_kwargs(
        sub, method="risk_parity", rebal=str(rec.get("freq") or "M"),
        window=int(rec.get("window") or 20), max_w=float(rec.get("max_w") or 0.2),
        min_w=float(rec.get("min_w") or 0.02), cash_ratio=0.0,
        trend_map=tm, safe_asset=str(rec.get("safe_asset") or "161119"),
        target_vol=rec.get("target_vol"), rp_buckets=buckets,
    )
    kw.pop("_buckets_fallback", None)
    return run_engine(sub, kw).nv


def rolling(rets: pd.DataFrame, base_cols: list[str]) -> pd.DataFrame:
    """每个候选各自按「基线列 + 该候选列」判空，窗口内严格与自己的基线对比。"""
    last = rets.index[-1]
    starts = pd.date_range(START, last - pd.DateOffset(years=3), freq="ME")

    base_nv: dict = {}
    for s in starts:
        e = s + pd.DateOffset(years=3)
        sub = rets.loc[s:e, base_cols]
        if len(sub) < 500 or sub.isna().any().any():
            continue
        base_nv[s] = M.cagr(run(rets.loc[s:e], [], None))

    print(f"  基线可用窗口 {len(base_nv)} 个（{len(starts)} 个候选起点）")
    rows = []
    for col, name, q in CANDIDATES:
        use = rets[base_cols + [col]]
        for tag, td in [("无过滤", None), ("75日过滤", 75)]:
            ex, used = [], 0
            for s, b in base_nv.items():
                e = s + pd.DateOffset(years=3)
                sub_use = use.loc[s:e]
                if sub_use.isna().any().any():
                    continue
                used += 1
                ex.append(M.cagr(run(rets.loc[s:e], [col], td)) - b)
            x = pd.Series(ex) if ex else pd.Series(dtype=float)
            if not len(x):
                rows.append({"候选": f"{name}", "过滤": tag, "窗口": 0,
                             "胜率": float("nan"), "中位": float("nan"),
                             "最差": float("nan"), "最好": float("nan"), "t": float("nan")})
                continue
            rows.append({
                "候选": name, "过滤": tag, "窗口": len(x), "胜率": (x > 0).mean(),
                "中位": x.median(), "最差": x.min(), "最好": x.max(),
                "t": x.mean() / (x.std(ddof=1) / len(x) ** 0.5) if len(x) > 2 else float("nan"),
            })
    return pd.DataFrame(rows)


def point_table(rets: pd.DataFrame, base_cols: list[str]) -> pd.DataFrame:
    """同起点全期：每个候选从自己可用起点跑到最新。"""
    rows = []
    b_ok = rets[base_cols].notna().all(axis=1)
    b_start = pd.Timestamp(START) if b_ok.loc[START:].all() else b_ok.loc[START:].idxmax()
    b_nv = run(rets.loc[b_start:], [], None)
    m = perf_metrics(b_nv)
    rows.append({"方案": "基线", "起点": str(b_start.date()), **{
        k: m[k] for k in ("cagr", "mdd", "vol", "sharpe", "calmar")}})

    for col, name, q in CANDIDATES:
        use = rets[base_cols + [col]]
        ok = use.notna().all(axis=1)
        st = pd.Timestamp(START) if ok.loc[START:].all() else ok.loc[START:].idxmax()
        nv = run(rets.loc[st:], [col], None)
        mm = perf_metrics(nv)
        rows.append({"方案": f"+{name}", "起点": str(st.date()), **{
            k: mm[k] for k in ("cagr", "mdd", "vol", "sharpe", "calmar")}})
    return pd.DataFrame(rows)


def fmt(df: pd.DataFrame) -> str:
    o = df.copy()
    for c in ("胜率", "中位", "最差", "最好"):
        o[c] = o[c].map(lambda v: f"{v * 100:6.2f}%" if pd.notna(v) else "   -  ")
    o["t"] = o["t"].map(lambda v: f"{v:5.2f}" if pd.notna(v) else "  -  ")
    return o.to_string(index=False)


if __name__ == "__main__":
    rets, base_cols = build_user_panel()
    print("=" * 96)
    print(f"用户策略口径 {REC_ID}（场外基金）｜面板 {rets.index[0].date()} → {rets.index[-1].date()}")
    print(f"基线位置：{base_cols}")
    print("=" * 96)

    print("\n一、同起点全期（各自可用起点）")
    pt = point_table(rets, base_cols)
    for _, r in pt.iterrows():
        print(f"  {r['方案']:12s} 起{r['起点']}  CAGR {r['cagr']:6.2%}  MDD {r['mdd']:7.2%}  "
              f"vol {r['vol']:5.2%}  Sharpe {r['sharpe']:5.2f}  Calmar {r['calmar']:5.2f}")

    print("\n二、滚动 3 年窗口（起点按月，与自己窗口内的基线比）")
    rb = rolling(rets, base_cols)
    print(fmt(rb))
