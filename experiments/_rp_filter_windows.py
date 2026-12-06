"""六只海外宽基：趋势过滤窗口长度扫描（无 / 30 / 60 / 75 / 120 日）。

问题
----
`_rp_nofilter_check.py` 只比了「无过滤 vs 75 日」，是两点比较。但窗口长度本身是自由参数：
用户策略记录里 hs300 与 006131 用的是 **30 日**，us_sp500 用 75 日，divlow 用 200 日。
所以「30 日」不是一个可以默认忽略的档位，必须实测，否则又会在同一类问题上给错结论。

本脚本把过滤窗口当参数扫描，看胜率是否随长度单调变化、是否有内部最优：
- 单调下降 → 该资产不该过滤（过滤只是延迟上涨）
- 有内部峰值 → 存在合适窗口
- 全段都低 → 资产本身不带来超额，与过滤无关

两口径都跑：生产 `config.V3B_RP_ASSETS`（120/111/64/54/41 窗口）与用户 `s1794201271532`（53/41）。

结论（2026-12-06 实测）
----
**30 日不是更好的选择，它几乎是所有候选里最差的一档。** 胜率（%）：

| 候选 | 无 | 30日 | 60日 | 75日 | 120日 |
|---|---|---|---|---|---|
| 恒生(生产) | 32.5 | **13.3** | 36.7 | 29.2 | 30.8 |
| 纳指(生产) | **97.5** | 68.3 | 69.2 | 84.2 | 88.3 |
| 恒生科技(生产) | 48.8 | **65.9** | 46.3 | 12.2 | 22.0 |
| 德国(生产) | 28.8 | **6.3** | 20.7 | 25.2 | 40.5 |
| 日经(生产) | **59.3** | 35.2 | 33.3 | 33.3 | 50.0 |
| 印度(生产) | 50.0 | 60.9 | 71.9 | **73.4** | 65.6 |
| 恒生(用户) | 41.5 | **24.5** | 49.1 | 45.3 | 41.5 |
| 纳指(用户) | **100.0** | 67.9 | 73.6 | 98.1 | 100.0 |
| 恒生科技(用户) | 51.2 | **68.3** | 53.7 | 22.0 | 29.3 |
| 德国(用户) | 64.2 | **5.7** | 62.3 | 67.9 | **83.0** |
| 日经(用户) | **79.2** | 60.4 | 43.4 | 45.3 | 75.5 |
| 印度(用户) | 62.3 | 73.6 | 75.5 | **75.5** | 69.8 |

三点结论：
1. **德国 30 日在两个口径同时崩到 5.7%/6.3%** —— 不是偶然，30 日均线在 DAX 这种高波动序列上被反复穿越，
   过滤退化成频繁进出。这是我见过最极端的「快线伤害」案例。
2. **没有统一最优窗口**：纳指偏好无过滤或 120 日（长线），恒生科技偏好 30 日（快线），
   印度偏好 60-75 日。所以「给所有海外权益设同一条均线」这个做法本身不成立。
3. **稳健判据不是挑峰值，而是「全档位都 >50%」**：
   - 纳指 4/4 档全过（且两口径一致）
   - 印度 4/4 档全过（两口径一致）——除纳指外唯一一只
   - 日经 2/4、恒生科技 2/4、德国 3/4（含 5.7%）、恒生 0/4
   按这个判据，印度是除纳指外唯一站得住的；但印度只有 53/64 窗口、覆盖 2022 一段，
   它的「稳健」是短样本内的稳健，不能外推。

用法：`./myenv/bin/python experiments/_rp_filter_windows.py`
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
import _rp_other_intl as O
from allweather.config import V3B_RP_ASSETS
from allweather.custom_backtest import build_engine_kwargs, prepare_funds, run_engine
from allweather.pipeline import strategy_backtest_kwargs
from allweather.strategy_b import backtest_b

DAYS = [None, 30, 60, 75, 120]


def prod_run(rets: pd.DataFrame, add: list[str], days: int | None):
    assets = V3B_RP_ASSETS + list(add)
    kw = strategy_backtest_kwargs("V3-B 风险平价")
    kw.pop("assets", None)
    kw.pop("rp_buckets", None)
    kw["rp_buckets"] = M.buckets_with(list(add))
    if days and add:
        kw["equity_trend_assets"] = list(kw.get("equity_trend_assets") or []) + list(add)
        kw["equity_trend_windows"] = {**(kw.get("equity_trend_windows") or {}),
                                     **{a: days for a in add}}
    return backtest_b(rets[assets], **kw).nv


def user_run(rets: pd.DataFrame, add: list[str], days: int | None):
    rec = [r for r in json.load(open(ROOT / "data" / "strategies.json"))["strategies"]
           if r["id"] == "s1794201271532"][0]
    tm = {str(k): int(v) for k, v in (rec.get("trend_map") or {}).items() if int(v or 0) > 0}
    buckets = {k: list(v) for k, v in (rec.get("rp_buckets") or {}).items()}
    for a in add:
        buckets["增长↑"] = buckets["增长↑"] + [a]
        if days:
            tm[a] = days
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


def scan(rets: pd.DataFrame, base_cols: list[str], start: str, runner, title: str) -> pd.DataFrame:
    last = rets.index[-1]
    starts = pd.date_range(start, last - pd.DateOffset(years=3), freq="ME")

    base_nv: dict = {}
    for s in starts:
        e = s + pd.DateOffset(years=3)
        sub = rets.loc[s:e, base_cols]
        if len(sub) < 500 or sub.isna().any().any():
            continue
        base_nv[s] = M.cagr(runner(rets.loc[s:e], [], None))

    print(f"\n{title}\n基线可用窗口 {len(base_nv)} 个")
    rows = []
    for col, name, _ in O.CANDIDATES:
        use = rets[base_cols + [col]]
        for d in DAYS:
            ex = []
            for s, b in base_nv.items():
                e = s + pd.DateOffset(years=3)
                if use.loc[s:e].isna().any().any():
                    continue
                ex.append(M.cagr(runner(rets.loc[s:e], [col], d)) - b)
            if not ex:
                continue
            x = pd.Series(ex)
            rows.append({"候选": name, "窗口": d if d else 0,
                         "n": len(x), "胜率": (x > 0).mean(),
                         "中位": x.median(), "最差": x.min()})
    df = pd.DataFrame(rows)
    o = df.copy()
    o["窗口"] = o["窗口"].map(lambda v: "无" if v == 0 else f"{v}日")
    for c in ("胜率", "中位", "最差"):
        o[c] = o[c].map(lambda v: f"{v * 100:6.2f}%")
    print(o.to_string(index=False))
    return df


if __name__ == "__main__":
    M.PANEL = M.build_panel()
    prod = M.PANEL.pct_change()

    print("=" * 100)
    print("B1 生产口径（config.V3B_RP_ASSETS，2013-12 起）")
    print("=" * 100)
    b1 = scan(prod, V3B_RP_ASSETS, "2013-12-31", prod_run, "B1")

    user, base_cols = O.build_user_panel()
    print("\n" + "=" * 100)
    print("A 用户口径（s1794201271532 场外基金，2019-07 起）")
    print("=" * 100)
    a = scan(user, base_cols, "2019-07-31", user_run, "A")

    print("\n" + "=" * 100)
    print("汇总：每个候选的胜率随窗口长度的走势（% ）")
    print("=" * 100)
    for src, tag in [(b1, "B1 生产"), (a, "A 用户")]:
        print(f"\n{tag}")
        print(f"  {'候选':10s}" + "".join(f"{('无' if d is None else str(d) + '日'):>9}" for d in DAYS))
        for name in ["恒生指数", "纳指100", "恒生科技", "德国DAX", "日经225", "印度"]:
            cells = []
            for d in DAYS:
                v = src[(src["候选"] == name) & (src["窗口"] == (d if d else 0))]
                cells.append(f"{v.iloc[0]['胜率'] * 100:8.1f}%" if len(v) else f"{'-':>9}")
            print(f"  {name:10s}" + "".join(cells))
