"""六只海外宽基：把「强制 75 日过滤」这一错误设定拆开重测。

发现的问题
----------
`_rp_candidates.py` 的 `block()` 第 127 行写死 `trend_extra=[col]`，
**六只候选全部被强制加 75 日趋势过滤，从未测过「无过滤」这一档**。
而后续单独验证过：纳指无过滤 97.5% / 有过滤 84.2%（生产口径），
说明「强制过滤」本身就是一个会改变结论的设定。

在用户策略口径上重测时暴露了更大的矛盾（`_rp_other_intl.py`）：

| 候选 | 生产口径（强制 75 日） | 用户口径 75 日 | 用户口径 无过滤 |
|---|---|---|---|
| 日经 | 33.3% | 45.3% | **79.3%** |
| 德国 | 25.2% | 67.9% | 64.2% |
| 恒生科技 | 12.2% | 22.0% | 51.2% |

本脚本在生产口径（`config.V3B_RP_ASSETS`）上补上「无过滤」一档，给出两口径 × 两档的完整矩阵，
判断到底是「资产不行」还是「过滤把它压死了」。

结论（2026-12-06 实测）
----
胜率 / 中位超额（pp）：

| 候选 | 生产·无过滤 | 生产·75日 | 用户·无过滤 | 用户·75日 | 判定 |
|---|---|---|---|---|---|
| 纳指 | 97.5 / +0.76 | 84.2 / +0.49 | 100.0 / +0.83 | 98.1 / +0.37 | 确定，过滤反而减分 |
| 印度 | 50.0 / -0.01 | 73.4 / +0.29 | 62.3 / +0.33 | 75.5 / +0.48 | 有条件：**必须过滤** |
| 日经 | 59.3 / +0.05 | 33.3 / -0.29 | 79.2 / +0.29 | 45.3 / -0.05 | 不稳定，随基线摆动 |
| 德国 | 28.8 / -0.31 | 25.2 / -0.19 | 64.2 / +0.15 | 67.9 / +0.12 | 两口径矛盾，不能定论 |
| 恒生科技 | 48.8 / -0.00 | 12.2 / -0.46 | 51.2 / +0.11 | 22.0 / -0.34 | 至多持平，多数格为负 |
| 恒生 | 32.5 / -0.48 | 29.2 / -0.44 | 41.5 / -0.27 | 45.3 / -0.18 | 确定不行 |

长口径（2006-12 起 204 窗口，覆盖 2008/2015/2018）：纳指 94.6% / +1.00pp，
恒生 22.1% / -0.49pp —— 恒生的「不行」是最硬的一格。

两处必须记住：
1. **原 `_rp_candidates.py` 强制给所有候选加 75 日过滤**（第 127 行 `trend_extra=[col]`），
   导致日经 33%、德国 25%、恒生科技 12% 被显著低估；补上无过滤后分别变成 59%、29%、49%。
   「其余五只确定不行」的旧表述不成立。
2. **日经 59% vs 79% 的差异来自基线构成，不是窗口期**：生产基线换 2019 起点仍是 60.4%。
   德国则窗口期 +16pp、基线 +19pp，两者各占一半，所以德国不能下结论。

用法：`./myenv/bin/python experiments/_rp_nofilter_check.py`
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd

import _rp_candidates as M
from allweather.config import V3B_RP_ASSETS


def block(title: str, base_assets: list[str], drop: list[str], start: str,
          cands: list[tuple[str, str]]) -> pd.DataFrame:
    rets = M.PANEL.pct_change()
    last = rets.index[-1]
    starts = pd.date_range(start, last - pd.DateOffset(years=3), freq="ME")

    base_nv = {}
    for s in starts:
        e = s + pd.DateOffset(years=3)
        sub = rets.loc[s:e, base_assets]
        if sub.isna().any().any() or len(sub) < 500:
            continue
        base_nv[s] = M.cagr(M.rp_run(sub, base_assets, M.buckets_with([], drop)))
    print(f"\n{title}\n基线可用窗口 {len(base_nv)} 个")

    rows = []
    for label, col in cands:
        assets = base_assets + [col]
        for tag, te in [("无过滤", None), ("75日过滤", [col])]:
            ex = []
            for s, nb in base_nv.items():
                e = s + pd.DateOffset(years=3)
                sub = rets.loc[s:e, assets]
                if sub.isna().any().any():
                    continue
                nc = M.rp_run(sub, assets, M.buckets_with([col], drop), trend_extra=te)
                ex.append(M.cagr(nc) - nb)
            if not ex:
                continue
            x = pd.Series(ex)
            rows.append({
                "候选": label, "过滤": tag, "窗口": len(x),
                "胜率": (x > 0).mean(), "中位": x.median(),
                "最差": x.min(), "最好": x.max(),
                "t": x.mean() / (x.std(ddof=1) / len(x) ** 0.5) if len(x) > 2 else float("nan"),
            })
    df = pd.DataFrame(rows)
    o = df.copy()
    for c in ("胜率", "中位", "最差", "最好"):
        o[c] = o[c].map(lambda v: f"{v * 100:6.2f}%")
    o["t"] = o["t"].map(lambda v: f"{v:5.2f}")
    print(o.to_string(index=False))
    return df


if __name__ == "__main__":
    M.PANEL = M.build_panel()  # 原脚本在 __main__ 里才赋值，import 时不存在
    print("=" * 100)
    print("生产口径（config.V3B_RP_ASSETS，含 divlow，2013-12 起）")
    print("=" * 100)
    df = block("B1", V3B_RP_ASSETS, [], "2013-12-31", M.CANDIDATES)

    print("\n" + "=" * 100)
    print("长口径（剔除 divlow，2006-12 起，只测恒生/纳指，覆盖 2008-2012）")
    print("=" * 100)
    nd = [a for a in V3B_RP_ASSETS if a != "divlow"]
    df2 = block("B2", nd, ["divlow"], "2006-12-31",
                [c for c in M.CANDIDATES if c[1] in ("ndx", "hsi")])

    print("\n" + "=" * 100)
    print("过滤的影响：同一候选两档之差（负值 = 过滤削掉收益）")
    print("=" * 100)
    for src, name in [(df, "B1 生产口径"), (df2, "B2 长口径")]:
        print(f"\n{name}")
        for cand in src["候选"].unique():
            a = src[(src["候选"] == cand) & (src["过滤"] == "无过滤")]
            b = src[(src["候选"] == cand) & (src["过滤"] == "75日过滤")]
            if len(a) and len(b):
                print(f"  {cand:8s} 胜率 {a.iloc[0]['胜率']:6.1%} vs {b.iloc[0]['胜率']:6.1%}"
                      f"  中位 {a.iloc[0]['中位'] * 100:+6.2f}pp vs {b.iloc[0]['中位'] * 100:+6.2f}pp")
