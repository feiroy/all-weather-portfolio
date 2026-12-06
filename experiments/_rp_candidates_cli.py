"""纳指加仓的交叉验证：把基线换成用户实盘在用的「V3-B 风险平价-模拟」口径。

问题
----
`_rp_candidates.py` 的 204/120 窗口用的是 `config.V3B_RP_ASSETS`（项目默认 8 只 ETF）。
用户实盘看到的是 `data/strategies.json` 里 `s1794201271532`「V3-B 风险平价-模拟」：
四个位置换成了场外基金（hs300→006131、divlow→007467、credit→161119、gold→000217），
divlow 的过滤窗口是 200 日而非默认，起点 2019-07-16。
两套基线同区间差 0.47pp。本脚本验证：换成用户的基线后，「纳指能提高收益」的胜率结论是否还成立。

方法
----
- 组 A（你的口径）：场外基金收益面板，起点 2019-07-16，窗口 3 年，起点按月滚 → 约 53 个。
- 组 B（生产口径）：项目默认 8 只 ETF，起点 2013-12，同方法 → 120 个（用于确认之前的 84.2%）。
- 每个窗口跑三遍：基线 / +纳指(75 日过滤) / +纳指(无过滤)，比较年化收益差。
- 引擎参数完全沿用策略记录与 `strategy_backtest_kwargs`，不另写规则。

结论（2026-12-06 实测）
----
两组同向，用户口径的胜率更高，但**不能当作更强的证据**：

| 方案 | 你的口径 53 窗口 | 生产口径 120 窗口 |
|---|---|---|
| +纳指(75日过滤) | 98.1% / 中位 +0.37pp / t 12.0 | 84.2% / +0.49pp / t 9.7 |
| +纳指(无过滤)   | 100.0% / +0.83pp / t 27.5 | 97.5% / +0.76pp / t 25.4 |

- 方向完全一致，中位超额同量级（+0.37~0.83pp），「纳指提收益、无过滤更优」在用户口径下依然成立。
- 你的口径 98%/100% 偏高，来自样本期：53 个窗口全落在 2019-07 之后，只覆盖 2020 疫情与 2022 加息，
  **没有 2008、2015、2018**。而生产口径最差窗口 -0.76pp 正出自这些更凶的年份。
- **相邻窗口高度重叠**（相邻起点共享 35/36 个月），53 个不构成 53 个独立观测；
  t 值 12~27 被自相关显著高估，只能看符号与量级，不要当显著性检验读。
- 结论：用户口径不需要推翻之前的长口径判断，两个口径互为印证。

用法：`./myenv/bin/python experiments/_rp_candidates_cli.py`
"""
from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd

import _rp_candidates as M
from allweather.custom_backtest import build_engine_kwargs, prepare_funds, run_engine
from allweather.pipeline import strategy_backtest_kwargs
from allweather.strategy_b import backtest_b

EXP = Path(__file__).resolve().parent
ROOT = EXP.parent
REC_ID = "s1794201271532"


def load_rec() -> dict:
    recs = json.load(open(ROOT / "data" / "strategies.json"))["strategies"]
    return [r for r in recs if r["id"] == REC_ID][0]


def user_panel() -> pd.DataFrame:
    """用户模拟策略的收益面板（场外基金序列）+ 纳指列。"""
    p = M.build_panel()
    rec = load_rec()
    prep = prepare_funds(rec.get("funds") or [], p, str(rec.get("start") or "2015-01-01"))
    rets = prep["fund_rets"][prep["keys"]].copy()
    rets["ndx"] = p["ndx"].pct_change().reindex(rets.index)
    return rets


def user_run(rets: pd.DataFrame, add_ndx: bool, trend_75: bool):
    """按策略记录跑回测。add_ndx=False 就是基线。"""
    rec = load_rec()
    tm = {str(k): int(v) for k, v in (rec.get("trend_map") or {}).items() if int(v or 0) > 0}
    buckets = {k: list(v) for k, v in (rec.get("rp_buckets") or {}).items()}
    if add_ndx:
        buckets["增长↑"] = buckets["增长↑"] + ["ndx"]
        if trend_75:
            tm["ndx"] = 75
    cols = [c for c in rets.columns if c in set(sum(buckets.values(), [])) or c in ("bond_30y",)]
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


def prod_run(rets: pd.DataFrame, add_ndx: bool, trend_75: bool):
    """生产口径（项目默认 8 只 ETF），与 _rp_candidates.rp_run 同参数。"""
    assets = M.V3B_RP_ASSETS + (["ndx"] if add_ndx else [])
    return M.rp_run(rets[assets], assets, M.buckets_with(["ndx"] if add_ndx else []),
                    trend_extra=["ndx"] if (add_ndx and trend_75) else None)


def rolling(rets: pd.DataFrame, start: str, runner, label: str,
            cols: list[str] | None = None) -> pd.DataFrame:
    last = rets.index[-1]
    starts = pd.date_range(start, last - pd.DateOffset(years=3), freq="ME")
    # 只在用到的列上判空：面板里还有 hstech(2021)/jpn(2019) 等候选列，
    # 拿全表判 isna 会把起点拉到最短的那只（实测把 120 窗口压成 41 个）。
    use = rets[cols] if cols else rets

    base: dict = {}
    for s in starts:
        sub = use.loc[s:s + pd.DateOffset(years=3)]
        if len(sub) < 500 or sub.isna().any().any():
            continue
        base[s] = M.cagr(runner(rets.loc[s:s + pd.DateOffset(years=3)], False, False))
    print(f"  {label} 基线可用窗口 {len(base)} 个")

    rows = []
    for tag, add_ndx, t75 in [("+纳指(75日)", True, True), ("+纳指(无过滤)", True, False)]:
        excess = []
        for s, b in base.items():
            sub = rets.loc[s:s + pd.DateOffset(years=3)]
            excess.append(M.cagr(runner(sub, add_ndx, t75)) - b)
        x = pd.Series(excess)
        rows.append({
            "方案": tag, "窗口": len(x), "胜率": (x > 0).mean(),
            "中位超额": x.median(), "均值超额": x.mean(),
            "最差": x.min(), "最好": x.max(),
            "t值": x.mean() / (x.std(ddof=1) / len(x) ** 0.5) if len(x) > 2 else float("nan"),
        })
    return pd.DataFrame(rows).set_index("方案")


def fmt(df: pd.DataFrame) -> str:
    o = df.copy()
    for c in ("胜率", "中位超额", "均值超额", "最差", "最好"):
        o[c] = o[c].map(lambda v: f"{v * 100:6.2f}%" if pd.notna(v) else "   -  ")
    o["t值"] = o["t值"].map(lambda v: f"{v:5.2f}" if pd.notna(v) else "  -  ")
    return o.to_string()


def yearly_table(rets: pd.DataFrame, start: str, runner, label: str,
                 cols: list[str] | None = None) -> pd.DataFrame:
    """逐年收益：同一段连续回测切成自然年，看超额是集中在哪一年还是分散。

    首年是"起点→当年末"的部分年度，不是完整年，读的时候要记住。
    """
    use = rets[cols] if cols else rets
    ok = use.loc[start:].notna().all(axis=1)
    r = rets.loc[ok.loc[start:].idxmax():]

    nvs = {"基线": runner(r, False, False), "+纳指": runner(r, True, False),
           "+纳指(75日)": runner(r, True, True)}

    def yearly(nv: pd.Series) -> pd.Series:
        y = nv.resample("YE").last()
        return pd.concat([pd.Series([nv.iloc[0]], index=[nv.index[0]]), y]).pct_change().dropna()

    ys = {k: yearly(v) for k, v in nvs.items()}
    print(f"\n--- {label}（起点 {r.index[0].date()}，首年为部分年度）---")
    print(f"  {'年份':<6}{'基线':>9}{'+纳指':>9}{'差':>8}{'+纳指(75日)':>13}{'差':>8}")
    for d in ys["基线"].index:
        b = ys["基线"].get(d, float("nan"))
        n = ys["+纳指"].get(d, float("nan"))
        f = ys["+纳指(75日)"].get(d, float("nan"))
        print(f"  {d.year:<6}{b:>8.1%}{n:>9.1%}{(n - b) * 100:>+7.1f}{f:>13.1%}{(f - b) * 100:>+7.1f}")
    pos = int(((ys["+纳指"] - ys["基线"]) > 0).sum())
    print(f"  {'正数年':<6}{'':>27}{pos}/{len(ys['基线'])}")
    return pd.DataFrame(ys)


if __name__ == "__main__":
    print("=" * 92)
    print("A 组：你的口径（V3-B 风险平价-模拟，场外基金，2019-07 起）")
    print("=" * 92)
    up = user_panel()
    print(f"  面板 {up.index[0].date()} → {up.index[-1].date()}，{up.shape[1]} 列")
    a = rolling(up, "2019-07-31", user_run, "A")
    print(fmt(a))

    print()
    print("=" * 92)
    print("B 组：生产口径（项目默认 8 只 ETF，2013-12 起）—— 复核之前的 84.2%")
    print("=" * 92)
    pp = M.build_panel().pct_change()
    b = rolling(pp, "2013-12-31", prod_run, "B", cols=M.V3B_RP_ASSETS + ["ndx"])
    print(fmt(b))

    print()
    print("=" * 92)
    print("对照：两组胜率是否同向")
    print("=" * 92)
    for tag in a.index:
        wa, wb = a.loc[tag, "胜率"], b.loc[tag, "胜率"]
        ma, mb = a.loc[tag, "中位超额"], b.loc[tag, "中位超额"]
        same = (wa - 0.5) * (wb - 0.5) > 0
        print(f"  {tag:14s} 你的口径 {wa:6.1%} / {ma * 100:+5.2f}pp   "
              f"生产口径 {wb:6.1%} / {mb * 100:+5.2f}pp   {'同向' if same else '反向'}")

    print()
    print("=" * 92)
    print("逐年收益（%）：加纳指后每一年多赚多少")
    print("=" * 92)
    yearly_table(up, "2019-07-16", user_run, "A 你的口径")
    yearly_table(pp, "2013-12-19", prod_run, "B 生产口径", cols=M.V3B_RP_ASSETS + ["ndx"])
