"""图片里「值得终身持有的 10 只基金」中，尚未进池的 3 只：科创50 / 自由现金流 / REITs。

哪 7 只不用测
-------------
沪深300、标普500、红利低波、国债（credit + bond_30y）、黄金 —— 已在 `config.ASSETS`；
纳指100 —— 已单独验证（`_rp_candidates*.py`，生产口径 97.5%、用户口径 100% 胜率）；
恒生科技 —— 已验证为负（无过滤 48.8%、75 日 12.2%），不再重复。
所以真正要评的只有 3 只。

数据口径（务必分开读）
----
- `kc50` = 中证 000688 科创50 **价格指数**（2020-01 起）。科创50 股息率 <1%，
  价格口径与全收益口径差 <0.5pp/年，可近似当全收益用。
- `fcf` = 中证 932365 中证全指自由现金流 **价格指数**（2014-01 起，13 年）。
  **注意**：该指数股息率约 3~4%，价格口径会低估它自己的收益，本表的超额是偏保守的一侧。
  更关键的是它与现有 `divlow` 日收益相关 **0.87**，本质是同一风格。
- `reits` = 中证 932047 中证REITs **全收益**指数（2021-10 起）。用全收益版本，
  否则 5~8% 的年度分红会全部丢失（用收盘指数 932006 会得出完全错误的结论）。
  可交易标的是 508000 等公募 REITs（2021-06 上市），指数起点与可交易起点基本重合。

方法同 `_rp_filter_windows.py`：滚动 3 年窗口、起点按月，比较同窗口基线与加仓版年化差。
两口径：生产 `config.V3B_RP_ASSETS`（2013-12 起）与用户 `s1794201271532`（2019-07 起）。

结论（2026-12-06 实测）
----
胜率 / 中位超额（无过滤档；REITs 26 窗口、科创50 47、自由现金流 119/53）：

| 候选 | 生产口径 | 用户口径 | 判定 |
|---|---|---|---|
| 自由现金流 | 85.7% / +0.43pp | 100% / +0.68pp | **可加，但要认清它是「加重红利」** |
| 科创50 | 36.2% / -0.53pp | 38.3% / -0.36pp | 不加 |
| REITs 全收益 | **0.00% / -1.49pp** | **0.00% / -1.27pp** | 不加（26 窗口全负） |

三点必须一起读：

1. **自由现金流的超额不是近年红利风格的红利**。按窗口起点分段：2014-2019 胜率 76.4%（中位 +0.36pp），
   2020-2026 胜率 100%（+0.53pp）。唯一塌陷是 2017 年（8.3%，-0.22pp，A 股蓝筹牛年）。
   与纳指的 97.5%（生产/120 窗口）同量级，且覆盖 2015 股灾与 2018 熊市。
2. **但它是加重 `divlow`，不是新分散**：与现有 `divlow` 日收益相关 **0.87**（与 hs300 0.81）。
   实测它拿 6.14% 权重（最大 9.53%），红利合计权重从 9.4% → **13.6%**，
   挤掉的是标普（7.6%→6.1%）和沪深300（4.2%→3.3%）——这是一次风格押注，不是风险分散。
3. **分红口径是保守的**：932365 是价格指数，股息率约 3~4% 未计入。补分红 0/2/4/6% 后
   生产口径胜率 85.7/90.8/95.0/100%，中位 +0.43/+0.56/+0.69/+0.83pp，单调改善。
   所以真实值落在 90~95% 一侧，上表是下界。

**REITs 的 0% 要看清机制，不是"资产差"这么简单**：它与股/债相关性只有 0.04~0.17，是真正的分散来源，
但波动仅 10.46% → 风险平价给到 **11.1% 权重（最大 19.0%）**，而它在 2021-10 以来年化 **-1.52%**，
低于债券，于是「低波动 → 大权重 → 拉低收益」。这是风险平价的结构性陷阱：低波动不等于低机会成本。
另需标注：26 个窗口全部落在 REITs 的历史熊市段，样本期对它极不友好，不能据此断言它永远不行。

**科创50**：年化 4.43%、MDD -62.66%、波动 35.0%，与 hs300 相关 0.71（不是新分散）。
75 日过滤后胜率掉到 2.13%——30/60/75 日全崩，属"快线伤害"。

用法：`./myenv/bin/python experiments/_rp_new_candidates.py`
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

import _rp_candidates as M
import _rp_filter_windows as F
import _rp_other_intl as O
from allweather.config import V3B_RP_ASSETS
from allweather.stats import perf_metrics

CSI = Path(__file__).resolve().parent / "_csi_data"

NEW = [
    ("kc50", "科创50", "000688 价格指数"),
    ("fcf", "自由现金流", "932365 价格指数"),
    ("reits_tr", "REITs全收益", "932047 全收益指数"),
]

DAYS = [None, 30, 60, 75, 120]


def _series(name: str) -> pd.Series:
    d = pd.read_csv(CSI / f"{name}.csv", parse_dates=["date"])
    return d.set_index("date")["close"].astype(float).sort_index()


def ret_col(name: str, idx: pd.DatetimeIndex) -> pd.Series:
    """把指数价格对齐到目标日历后再算收益。

    必须"先 ffill 价格、再 pct_change"，不能"先 pct_change、再 reindex"：
    中证官网序列在个别 A 股交易日缺行（实测 fcf 有 3 天），直接 reindex 会留下 NaN，
    而 `scan()` 用 `isna().any()` 判窗口 → 一个窗口只要有一天缺失就整段作废，
    实测会把 53 个窗口压成 5 个（这是一次真实的误判，不是理论风险）。
    """
    px = _series(name)
    px = px.reindex(px.index.union(idx)).ffill().reindex(idx)
    return px.pct_change()


def add_cols(panel: pd.DataFrame) -> pd.DataFrame:
    out = panel.copy()
    for key, _, _ in NEW:
        s = _series(key)
        out[key] = s.reindex(s.index.union(panel.index)).ffill().reindex(panel.index)
    return out


def scan(rets, base_cols, start, runner, title, extra_note=""):
    last = rets.index[-1]
    starts = pd.date_range(start, last - pd.DateOffset(years=3), freq="ME")

    base_nv = {}
    for s in starts:
        e = s + pd.DateOffset(years=3)
        sub = rets.loc[s:e, base_cols]
        if len(sub) < 500 or sub.isna().any().any():
            continue
        base_nv[s] = M.cagr(runner(rets.loc[s:e], [], None))

    print(f"\n{title}{extra_note}\n基线可用窗口 {len(base_nv)} 个")
    rows = []
    for col, name, q in NEW:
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
            rows.append({"候选": name, "窗口": "无" if d is None else f"{d}日",
                         "n": len(x), "胜率": (x > 0).mean(),
                         "中位": x.median(), "最差": x.min(), "最好": x.max()})
    df = pd.DataFrame(rows)
    o = df.copy()
    for c in ("胜率", "中位", "最差", "最好"):
        o[c] = o[c].map(lambda v: f"{v * 100:6.2f}%")
    print(o.to_string(index=False))
    return df


def point(rets, base_cols, start, runner, title):
    print(f"\n{title}")
    ok = rets[base_cols].notna().all(axis=1)
    st = pd.Timestamp(start) if ok.loc[start:].all() else ok.loc[start:].idxmax()
    m = perf_metrics(runner(rets.loc[st:], [], None))
    print(f"  基线          起{st.date()}  CAGR {m['cagr']:6.2%}  MDD {m['mdd']:7.2%}  "
          f"vol {m['vol']:5.2%}  Sharpe {m['sharpe']:5.2f}  Calmar {m['calmar']:5.2f}")
    for col, name, _ in NEW:
        use = rets[base_cols + [col]]
        ok2 = use.notna().all(axis=1)
        st2 = pd.Timestamp(start) if ok2.loc[start:].all() else ok2.loc[start:].idxmax()
        mm = perf_metrics(runner(rets.loc[st2:], [col], None))
        print(f"  +{name:12s} 起{st2.date()}  CAGR {mm['cagr']:6.2%}  MDD {mm['mdd']:7.2%}  "
              f"vol {mm['vol']:5.2%}  Sharpe {mm['sharpe']:5.2f}  Calmar {mm['calmar']:5.2f}")


if __name__ == "__main__":
    M.PANEL = add_cols(M.build_panel())
    prod = M.PANEL.pct_change()

    print("=" * 100)
    print("B 生产口径（config.V3B_RP_ASSETS，2013-12 起）")
    print("=" * 100)
    b = scan(prod, V3B_RP_ASSETS, "2013-12-31", F.prod_run, "B 滚动 3 年窗口")
    point(prod, V3B_RP_ASSETS, "2013-12-19", F.prod_run, "B 同起点全期")

    # build_user_panel 返回的已经是「收益率」面板，不能再走 add_cols（那是价格面板）
    user, base_cols = O.build_user_panel()
    for key, _, _ in NEW:
        user[key] = ret_col(key, user.index)

    print("\n" + "=" * 100)
    print("A 用户口径（s1794201271532 场外基金，2019-07 起）")
    print("=" * 100)
    a = scan(user, base_cols, "2019-07-31", F.user_run, "A 滚动 3 年窗口")
    point(user, base_cols, "2019-07-31", F.user_run, "A 同起点全期")
