"""纳指100（NDX）vs 纳斯达克综合（IXIC）：加哪个、挂多长的趋势过滤。

背景
----
前面所有「加纳指」的结论用的都是 `usNDX`（纳指100）。用户问的是「加纳斯达克100 还是纳斯达克」，
而国内可买的 QDII/ETF 全部跟踪 NDX，综合指数（IXIC）人民币口径没有产品 —— 但**结论不能靠
产品现实推**，得先看两个指数的收益/波动结构差别，再看 RP 给出的权重差别。

本脚本
------
1. 抓 IXIC 长历史（腾讯 usfqkline，与 ndx 同通道同口径：指数点位×USDCNY）。
2. 两指数正面对比：共同区间 CAGR / 波动 / MDD / 相关，最近 5 年与 10 年分段。
3. 两口径各跑一遍滚动 3 年窗口 A/B：基线 / +NDX / +IXIC，各自 无/30/60/75/120 日过滤。
   报胜率、中位超额、最差窗口 —— 判断「加哪个」和「挂多长」都用同一张表。
4. 点估计：同起点全期的 CAGR / MDD / Calmar / 平均权重。

判据（沿用前几轮）：稳健 = 该候选在**所有过滤档位**都 >50% 胜率；挑峰值即过拟合。

用法：./myenv/bin/python experiments/_rp_ndx_vs_ixic.py
"""
from __future__ import annotations

import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "streamlit_app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd

import _intl_fetch as IF
import _rp_candidates as M
import _rp_other_intl as O
from allweather.config import V3B_RP_ASSETS

INTL = ROOT / "experiments" / "_intl_data"
DAYS = [None, 30, 60, 75, 120]
CANDS = [("ndx", "纳指100"), ("ixic", "纳指综合")]


def ensure_ixic() -> None:
    p = INTL / "ixic.csv"
    if p.exists():
        return
    df = IF.fetch_tx("usIXIC", "usfqkline")
    df.to_csv(p, index=False)
    print(f"抓取 ixic: {len(df)} 行 {df['date'].iloc[0].date()} ~ {df['date'].iloc[-1].date()}")


def panel_with_ixic() -> pd.DataFrame:
    """在 M.build_panel() 上加 ixic（口径同 ndx：点位×USDCNY，再对齐 A 股面板日历）。"""
    p = M.build_panel()
    usdcny = M._csv("usdcny", ROOT / "data")
    raw = M._csv("ixic", INTL)
    col = M._align(raw * M._align(usdcny, raw.index), p.index)
    p["ixic"] = col
    return p


# ---------------------------------------------------------------- 两指数正面对比
def index_stats(panel: pd.DataFrame) -> None:
    px = panel[["ndx", "ixic"]].dropna()
    print("\n" + "=" * 96)
    print("一、两指数本身（人民币口径，含汇率；均为价格指数，不含分红）")
    print("=" * 96)
    print(f"共同区间 {px.index[0].date()} ~ {px.index[-1].date()}，{len(px)} 个交易日 "
          f"（{len(px) / 252:.1f} 年）")
    r = px.pct_change().dropna()
    rows = []
    for tag, sub in [("全区间", r),
                     ("近 10 年", r.loc["2016-12-06":]),
                     ("近 5 年", r.loc["2021-12-06":])]:
        for c, name in zip(["ndx", "ixic"], ["纳指100", "纳指综合"]):
            x = sub[c]
            nv = (1 + x).cumprod()
            cagr = nv.iloc[-1] ** (252 / len(x)) - 1
            mdd = (nv / nv.cummax() - 1).min()
            rows.append({"区间": tag, "指数": name, "年化": cagr,
                         "波动": x.std() * 252 ** 0.5, "MDD": mdd,
                         "Calmar": cagr / abs(mdd)})
    df = pd.DataFrame(rows)
    o = df.copy()
    for c in ("年化", "波动", "MDD"):
        o[c] = o[c].map(lambda v: f"{v * 100:7.2f}%")
    o["Calmar"] = o["Calmar"].map(lambda v: f"{v:5.2f}")
    print(o.to_string(index=False))
    print(f"\n两指数日收益相关（全区间）：{r['ndx'].corr(r['ixic']):.4f}；"
          f"近 5 年：{r.loc['2021-12-06':]['ndx'].corr(r.loc['2021-12-06':]['ixic']):.4f}")


# ---------------------------------------------------------------- 滚动窗口 A/B
def scan2(rets: pd.DataFrame, base_cols: list[str], start: str, runner, title: str) -> pd.DataFrame:
    last = rets.index[-1]
    starts = pd.date_range(start, last - pd.DateOffset(years=3), freq="ME")

    base_nv: dict = {}
    for s in starts:
        e = s + pd.DateOffset(years=3)
        sub = rets.loc[s:e, base_cols]
        if len(sub) < 500 or sub.isna().any().any():
            continue
        base_nv[s] = M.cagr(runner(rets.loc[s:e], [], None))
    print(f"\n{title}：基线可用窗口 {len(base_nv)} 个")

    rows = []
    for col, name in CANDS:
        use = rets[base_cols + [col]]
        for d in DAYS:
            ex, nskip = [], 0
            for s, b in base_nv.items():
                e = s + pd.DateOffset(years=3)
                if use.loc[s:e].isna().any().any():
                    nskip += 1
                    continue
                ex.append(M.cagr(runner(rets.loc[s:e], [col], d)) - b)
            if not ex:
                continue
            x = pd.Series(ex)
            rows.append({"候选": name, "窗口": "无" if d is None else f"{d}日",
                         "n": len(x), "胜率": (x > 0).mean(),
                         "中位": x.median(), "最差": x.min(), "跳过": nskip})
    df = pd.DataFrame(rows)
    o = df.copy()
    for c in ("胜率", "中位", "最差"):
        o[c] = o[c].map(lambda v: f"{v * 100:7.2f}%")
    print(o.to_string(index=False))
    return df


# ---------------------------------------------------------------- 点估计
def point(rets: pd.DataFrame, cols: list[str], runner, start: str, title: str) -> None:
    print(f"\n--- {title}（同起点 {start}，点估计）---")
    for tag, add, d in [("基线", [], None),
                        ("+纳指100", ["ndx"], None), ("+纳指100 75日", ["ndx"], 75),
                        ("+纳指100 120日", ["ndx"], 120),
                        ("+纳指综合", ["ixic"], None), ("+纳指综合 75日", ["ixic"], 75),
                        ("+纳指综合 120日", ["ixic"], 120)]:
        sub = rets.loc[start:]
        need = cols + [a for a in add]
        if sub[need].isna().any().any():
            print(f"  {tag:14s} 数据不全，跳过")
            continue
        nv = runner(sub, add, d)
        x = nv.pct_change().dropna()
        c = M.cagr(nv)
        mdd = (nv / nv.cummax() - 1).min()
        print(f"  {tag:14s} 年化 {c * 100:6.2f}%  MDD {mdd * 100:7.2f}%  "
              f"波动 {x.std() * 252 ** 0.5 * 100:5.2f}%  Calmar {c / abs(mdd):5.2f}")


def main() -> None:
    ensure_ixic()
    panel = panel_with_ixic()
    M.PANEL = panel
    index_stats(panel)
    rets_all = panel.pct_change()

    # 生产口径
    print("\n" + "=" * 96)
    print("二、生产口径（config.V3B_RP_ASSETS，2013-12 起）")
    print("=" * 96)
    import _rp_filter_windows as F
    scan2(rets_all, V3B_RP_ASSETS, "2013-12-31", F.prod_run, "B1 生产")
    point(rets_all, V3B_RP_ASSETS, F.prod_run, "2013-12-20", "B1 生产")

    # 用户口径
    user, base_cols = O.build_user_panel()
    for col, _ in CANDS:
        user[col] = rets_all[col].reindex(user.index)
    print("\n" + "=" * 96)
    print("三、用户口径（s1794201271532 场外基金，2019-07 起）")
    print("=" * 96)
    scan2(user, base_cols, "2019-07-31", F.user_run, "A 用户")
    point(user, base_cols, F.user_run, "2019-07-31", "A 用户")


if __name__ == "__main__":
    main()
