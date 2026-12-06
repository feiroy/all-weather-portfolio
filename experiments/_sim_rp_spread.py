"""模拟策略 s1794201271532（V3-B 风险平价-模拟）下：红利低波腿利差分级 A/B。

四种配置：
A. 现行基线（007467 腿已挂 200 日趋势过滤）
B. 去掉 007467 趋势过滤
C. B + 利差分级（差额转 161119）
D. A + 利差分级（在现行基础上叠加）

调制公式（无未来函数）：ret_mod = ret_base + (1-k_prev)·w_prev·(r_161119 − r_007467)。
"""
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from allweather.data import load_panel
from allweather.custom_backtest import strategy_curve, prepare_funds
from allweather.stats import perf_metrics

SID = "s1794201271532"
SPREAD_CSV = "experiments/_divlow_spread_signal.csv"


def ladder(s):
    return pd.Series(np.select([s < 0, s < 2, s < 3], [0.3, 0.5, 0.8], default=1.0),
                     index=s.index)


def metrics_row(label, nv, ret):
    m = perf_metrics(nv, rets=ret)
    vol = ret.std() * np.sqrt(252)
    return {"方案": label, "CAGR": f"{m['cagr']*100:.2f}%", "MDD": f"{m['mdd']*100:.2f}%",
            "波动": f"{vol*100:.2f}%", "夏普": f"{m['sharpe']:.2f}", "卡玛": f"{m['calmar']:.2f}"}


def run_variant(rec, panel, spread, drop_007467_trend=False):
    rec = json.loads(json.dumps(rec))
    if drop_007467_trend:
        rec["trend_map"] = {k: v for k, v in (rec.get("trend_map") or {}).items()
                            if k != "007467"}
    nv, wd = strategy_curve(rec, panel)
    nv = nv.dropna()
    ret = nv.pct_change().dropna()
    prep = prepare_funds(rec.get("funds") or [], panel, str(rec.get("start") or "2015-01-01"))
    r_div = prep["fund_rets"]["007467"].reindex(ret.index).fillna(0)
    r_safe = prep["fund_rets"]["161119"].reindex(ret.index).fillna(0)
    w_div = (wd["007467"].reindex(ret.index).ffill() if wd is not None and "007467" in wd
             else pd.Series(0.0, index=ret.index))
    return ret, r_div, r_safe, w_div


def modulate(ret_base, r_div, r_safe, w_div, k_series):
    k = k_series.reindex(ret_base.index).ffill()
    k_prev = k.shift(1).fillna(k.iloc[0])
    w_prev = w_div.shift(1).fillna(w_div.iloc[0])
    return ret_base + (1 - k_prev) * w_prev * (r_safe - r_div)


def main():
    panel = load_panel()
    rec = next(r for r in json.loads(Path("data/strategies.json").read_text())["strategies"]
               if r["id"] == SID)
    spread = pd.read_csv(SPREAD_CSV, parse_dates=["date"], index_col="date")["spread"]
    k = ladder(spread)

    rows, curves = [], {}
    # A: 现行基线（trend 200 on）
    retA, r_divA, r_safeA, w_divA = run_variant(rec, panel, spread, drop_007467_trend=False)
    rows.append(metrics_row("A 现行基线(红利低波200日趋势)", (1+retA).cumprod(), retA))
    curves["A"] = retA
    # B: 无趋势过滤
    retB, r_div, r_safe, w_div = run_variant(rec, panel, spread, drop_007467_trend=True)
    rows.append(metrics_row("B 无过滤(裸RP)", (1+retB).cumprod(), retB))
    curves["B"] = retB
    # C: 无过滤 + 利差分级
    retC = modulate(retB, r_div, r_safe, w_div, k)
    rows.append(metrics_row("C 无过滤+利差分级", (1+retC).cumprod(), retC))
    curves["C"] = retC
    # D: 现行(trend200) + 利差分级
    retD = modulate(retA, r_divA, r_safeA, w_divA, k)
    rows.append(metrics_row("D 现行+利差分级叠加", (1+retD).cumprod(), retD))
    curves["D"] = retD

    df = pd.DataFrame(rows).set_index("方案")
    print(df.to_string())
    df.to_csv("experiments/_sim_rp_spread_result.csv")

    print(f"\n回测区间: {retA.index[0].date()} ~ {retA.index[-1].date()}（007467 净值起点决定）")
    print(f"红利低波腿平均权重: {w_divA.mean()*100:.1f}%")

    print("\n== 危机分段 (A 现行 → D 叠加) ==")
    for name, a, b in [("2019Q4-2020疫前", "2019-07-15", "2020-01-20"),
                       ("2020 疫情", "2020-02-20", "2020-03-23"),
                       ("2021-2 白马回撤", "2021-02-10", "2021-03-25"),
                       ("2022 股债双杀", "2022-01-01", "2022-12-30"),
                       ("2024 雪球危机", "2024-01-01", "2024-02-20"),
                       ("2025-9 关税", "2025-09-01", "2025-10-31")]:
        if a in retA.index and b in retA.index:
            sa = ((1+retA.loc[a:b]).prod()-1)*100
            sd = ((1+retD.loc[a:b]).prod()-1)*100
            print(f"{name}: {sa:+.1f}% → {sd:+.1f}%")

    print("\n== 分年度 (A 现行 → D 叠加) ==")
    ya = ((1+retA).cumprod()).resample("YE").last()
    yd = ((1+retD).cumprod()).resample("YE").last()
    ya_ret = ya.pct_change() * 100
    yd_ret = yd.pct_change() * 100
    ya_ret.iloc[0] = (ya.iloc[0] - 1) * 100
    yd_ret.iloc[0] = (yd.iloc[0] - 1) * 100
    yret = pd.DataFrame({"A 现行": ya_ret, "D 叠加": yd_ret})
    print(yret.round(1).to_string())


if __name__ == "__main__":
    main()
