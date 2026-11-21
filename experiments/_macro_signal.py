"""美联储加息/降息、中国 GDP 增速，对 A 股到底有没有用？

用户 2026-11-21：「美国加息，降息，中国 gdp 增速，加息降息事件会影响股市吧」。

「会影响」和「能拿它赚钱」是两件事。这个脚本把后者拆成可验证的几层：

1. **美联储动作之后**：加息 / 降息 / 不动，A 股在 T+1、T+5、T+20、T+60 各窗口的表现
   （美联储决议在北京时间次日凌晨，A 股当天已收盘，所以基准取决议日当天或之前最后一个收盘）
2. **利率周期**：整段加息周期 vs 降息周期，沪深300 的年化
3. **滚动 6 个月利率变化 vs 未来 6 / 12 个月收益**：更像可操作的信号
4. **中国 GDP**：同比增速水平 / 变化量，与同期、未来 4 个季度的股市收益
5. **GDP 发布日超预期**：今值 − 预测值，发布后 5 日反应
6. **如果真的照做**：降息就满仓、加息就空仓，2005 年以来年化 vs 买入持有

数据（都缓存到本目录，可离线重跑）：
- 沪深300 指数：`data/hs300_pe.csv` 的「指数」列，2005-04 起 5157 个交易日
- 美联储利率决议：akshare `macro_bank_usa_interest_rate`，1982-09 → 2025-10，294 次
- 中国 GDP 季度：akshare `macro_china_gdp`（累计同比）
- 中国 GDP 发布：akshare `macro_china_gdp_yearly`（发布日 + 今值/预测值）

跑法：./myenv/bin/python experiments/_macro_signal.py

结论（沪深300 2005-04 → 2026-11，美联储决议 157 次）：
- **美联储动作之后 20 日**：加息 −0.89%、降息 −1.41%、不变 +1.30%。方向有，但单次 20 日
  涨跌的标准差是 6.0% / 9.8% / 6.7% —— 均值差 1 个百分点左右，信噪比低到没法用。
  而且**降息之后反而更差**：降息通常发生在危机里（2008、2015、2020），是坏消息的确认。
- **利率周期**：加息周期 3 段中位年化 +0.3%、降息周期 +4.2%、全区间 +6.5%。
  2005-2007 加息周期年化 **+112.9%**（大牛市），2007-2015 降息周期 **−4.4%**（含 2008）。
  「加息利空、降息利多」在这 21 年里不成立。
- **量化**：美国利率 6 个月变化 vs 未来 12 个月收益 rho=**+0.006**（月度采样 242 点）—— 等于 0。
  换成**中国 10 年期国债**同一套口径：rho=**−0.302**，分组单调（收益率大幅下行 → 未来 12 月
  中位 +9.0%；大幅上行 → −5.2%）。**A 股跟中国自己的利率，比跟美联储紧得多。**
- **中国 GDP**：同比 vs 同期季收益 rho=+0.022（几乎无关），vs 未来 4 季 −0.174（弱负）。
  「GDP 增速高 → 股市涨」在中国不成立：增速是单边下行的，股市走的是预期和估值。
  GDP 发布日超预期（今值−预测值）vs 后 5 日 rho=−0.111，58 次，同样接近噪声。
- **照做会怎样**：美联储降息后满仓、加息后空仓，2005-2026 年化 **−0.55%**（还不如一直持有的
  +6.55%），最大回撤 −72.3%；反着做 +7.14%。而且分段后方向翻转：前半段（2005-2015）
  照做 −4.02%、反向 +17.75%；后半段照做 +2.64%、反向 −1.39% —— 符号都不稳定。
- 根本原因：美联储是**对经济做反应**（内生），不是外生冲击。降息时往往已经在衰退里，
  加息时往往经济正热。把「政策动作」当信号，等于把「结果」当「原因」。
- 但对**资产配比**有信息：2022-03→2024-09 美联储激进加息那段，沪深300 **−10.6%**，
  同期中国 10 年国债 ETF **+4.8%**、黄金 **+16.3%** —— 因为中国央行没跟着加息。
  「美国加息」对中国债和金几乎没有负作用，它压的是 A 股的估值和外资流向。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from allweather.config import DATA_DIR

HERE = Path(__file__).resolve().parent
FED_CSV = HERE / "_macro_fed.csv"
GDPQ_CSV = HERE / "_macro_gdp_q.csv"
GDPR_CSV = HERE / "_macro_gdp_rel.csv"


def _cache(path: Path, fn) -> pd.DataFrame:
    if not path.exists():
        df = fn()
        df.to_csv(path, index=False, encoding="utf-8-sig")
    return pd.read_csv(path)


def load_hs300() -> pd.Series:
    pe = pd.read_csv(DATA_DIR / "hs300_pe.csv")
    s = pd.Series(pd.to_numeric(pe["指数"], errors="coerce").values,
                  index=pd.to_datetime(pe["日期"])).dropna().sort_index()
    return s[~s.index.duplicated(keep="last")]


def load_fed() -> pd.DataFrame:
    import akshare as ak

    df = _cache(FED_CSV, ak.macro_bank_usa_interest_rate)
    df["日期"] = pd.to_datetime(df["日期"])
    df["今值"] = pd.to_numeric(df["今值"], errors="coerce")
    df = df.dropna(subset=["今值"]).sort_values("日期").reset_index(drop=True)
    df["变化"] = df["今值"].diff().fillna(0.0)
    df["动作"] = np.select([df["变化"] > 1e-9, df["变化"] < -1e-9], ["加息", "降息"], "不变")
    return df


def load_gdp_q() -> pd.DataFrame:
    import akshare as ak

    df = _cache(GDPQ_CSV, ak.macro_china_gdp)
    df["year"] = df["季度"].str.extract(r"(\d{4})").astype(int)
    # 「2026年第1-3季度」是累计到 Q3，「2026年第1季度」只有 Q1
    q = df["季度"].str.extract(r"第1(?:-(\d))?季度")[0]
    df["q"] = pd.to_numeric(q, errors="coerce").fillna(1).astype(int)
    df["yoy"] = pd.to_numeric(df["国内生产总值-同比增长"], errors="coerce")
    # 累计同比 → 季末日期
    df["date"] = pd.to_datetime(dict(year=df["year"], month=df["q"] * 3, day=1)) + pd.offsets.MonthEnd(0)
    return df.sort_values("date").reset_index(drop=True)


def load_gdp_rel() -> pd.DataFrame:
    import akshare as ak

    df = _cache(GDPR_CSV, ak.macro_china_gdp_yearly)
    df["日期"] = pd.to_datetime(df["日期"])
    for c in ("今值", "预测值", "前值"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=["今值"]).sort_values("日期").reset_index(drop=True)


def fwd(idx: pd.Series, day: pd.Timestamp, n: int) -> float:
    """从「day 当天或之前最后一个收盘」到之后第 n 个交易日的收益（%）。"""
    p = int(idx.index.searchsorted(day, side="right"))
    if p < 1 or p - 1 + n >= len(idx):
        return np.nan
    return float(idx.iloc[p - 1 + n] / idx.iloc[p - 1] - 1) * 100


def back(idx: pd.Series, day: pd.Timestamp, n: int) -> float:
    """事件前 n 个交易日的收益（%），看「是不是已经提前反应」。"""
    p = int(idx.index.searchsorted(day, side="right"))
    if p - 1 - n < 0 or p < 1:
        return np.nan
    return float(idx.iloc[p - 1] / idx.iloc[p - 1 - n] - 1) * 100


def event_table(w: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for act in ("加息", "降息", "不变"):
        s = w[w["动作"] == act] if act != "不变" else w[w["动作"] == "不变"]
        r = {"动作": act, "次数": len(s)}
        for c, lab in [("pre20", "前20日"), ("f1", "T+1"), ("f5", "T+5"),
                       ("f20", "T+20"), ("f60", "T+60")]:
            r[lab] = round(s[c].mean(), 2) if s[c].notna().any() else np.nan
        if s["f20"].notna().any():
            r["T+20中位"] = round(s["f20"].median(), 2)
            # 单次 20 日涨跌本身的标准差，用来判断「均值差」是不是在噪声里
            r["T+20波动"] = round(s["f20"].std(), 1)
            r["T+20胜率"] = f"{(s['f20'] > 0).mean() * 100:.0f}%"
        rows.append(r)
    return pd.DataFrame(rows)


def ann(idx: pd.Series, a: str, b: str) -> float:
    s = idx.loc[a:b]
    if len(s) < 20:
        return np.nan
    yrs = (s.index[-1] - s.index[0]).days / 365.25
    return float((s.iloc[-1] / s.iloc[0]) ** (1 / yrs) - 1) * 100


def main() -> None:
    idx = load_hs300()
    fed = load_fed()
    gq = load_gdp_q()
    gr = load_gdp_rel()
    pd.set_option("display.width", 220)

    # ---------- 1. 美联储动作之后 ----------
    w = fed[(fed["日期"] >= idx.index[0]) & (fed["日期"] <= idx.index[-1])].copy()
    w["pre20"] = [back(idx, d, 20) for d in w["日期"]]
    for n in (1, 5, 20, 60):
        w[f"f{n}"] = [fwd(idx, d, n) for d in w["日期"]]

    print(f"=== 样本：沪深300 {idx.index[0]:%Y-%m-%d} → {idx.index[-1]:%Y-%m-%d}，"
          f"其中美联储决议 {len(w)} 次")
    print("\n=== 表 1：美联储动作之后，沪深300 平均涨跌（%）")
    t1 = event_table(w)
    print(t1.to_string(index=False))
    print("  注：决议在北京时间次日凌晨公布，A 股当天已收盘，所以 T+1 = 决议后第一个交易日。")

    print("\n=== 表 2：区分「超预期」吗（今值 vs 预测值）")
    print("  注意：2000 年前的决议没有预测值，能用的样本只有个位数 —— 这一栏只能看，不能当结论。")
    if "预测值" in w.columns:
        s = w.dropna(subset=["预测值"]).copy()
        s["意外"] = s["今值"] - s["预测值"]
        s = s[s["意外"].abs() > 1e-9]
        for lab, sub in [("加息且高于预期", s[(s["动作"] == "加息") & (s["意外"] > 0)]),
                         ("加息但符合预期", s[(s["动作"] == "加息") & (s["意外"] <= 0)]),
                         ("降息且低于预期", s[(s["动作"] == "降息") & (s["意外"] < 0)]),
                         ("降息但符合预期", s[(s["动作"] == "降息") & (s["意外"] >= 0)])]:
            if len(sub) >= 5:
                print(f"  {lab:<14} {len(sub):2d} 次  T+1 {sub['f1'].mean():+6.2f}%  "
                      f"T+20 {sub['f20'].mean():+6.2f}%  T+20 胜率 {(sub['f20'] > 0).mean() * 100:3.0f}%")
            elif len(sub):
                print(f"  {lab:<14} {len(sub):2d} 次  —— 样本不足 5 次，不作为结论")

    # ---------- 2. 利率周期 ----------
    print("\n=== 表 3：加息周期 vs 降息周期，沪深300 年化")
    cyc = []
    cur, start = None, None
    for _, r in w.iterrows():
        act = r["动作"]
        if act == "不变":
            continue
        if act != cur:
            if cur is not None and start is not None:
                cyc.append((cur, start, r["日期"]))
            cur, start = act, r["日期"]
    if cur and start:
        cyc.append((cur, start, w["日期"].iloc[-1]))
    rows = []
    for act, a, b in cyc:
        if (b - a).days < 120:
            continue
        rows.append({"周期": act, "起": f"{a:%Y-%m}", "止": f"{b:%Y-%m}",
                     "年化": round(ann(idx, a, b), 1)})
    cy = pd.DataFrame(rows)
    if len(cy):
        print(cy.to_string(index=False))
        for act in ("加息", "降息"):
            sub = cy[cy["周期"] == act]
            if len(sub):
                print(f"  {act}周期中位数年化：{sub['年化'].median():+.1f}%（{len(sub)} 段）")
    print(f"  参照：全区间年化 {ann(idx, idx.index[0], idx.index[-1]):+.1f}%")

    # ---------- 3. 滚动利率变化 vs 未来收益 ----------
    print("\n=== 表 4：滚动 6 个月利率变化 vs 未来 6 / 12 个月沪深300 收益")
    print("  用月度采样（日频里同一个 6 个月窗口会被重复计入 126 次，n 是虚的）")
    daily = idx.copy()
    rate = pd.Series(index=daily.index, dtype=float)
    for i, d in enumerate(fed["日期"]):
        rate.loc[rate.index >= d] = fed["今值"].iloc[i]
    rate = rate.ffill()
    mon = daily.resample("ME").last()
    rate_m = rate.resample("ME").last()
    df = pd.DataFrame({"chg": rate_m - rate_m.shift(6),
                       "r6": (mon.shift(-6) / mon - 1) * 100,
                       "r12": (mon.shift(-12) / mon - 1) * 100}).dropna()
    if len(df):
        print(f"  rho(6个月利率变化, 未来6个月收益)  = {df['chg'].corr(df['r6'], method='spearman'):+.3f}  n={len(df)}")
        print(f"  rho(6个月利率变化, 未来12个月收益) = {df['chg'].corr(df['r12'], method='spearman'):+.3f}")
        df["档"] = pd.cut(df["chg"], [-99, -0.75, -0.01, 0.01, 0.75, 99],
                          labels=["大幅降息", "小幅降息", "没变", "小幅加息", "大幅加息"])
        g = df.groupby("档", observed=True).agg(月数=("r6", "size"), 未来6月=("r6", "mean"),
                                               未来6月中位=("r6", "median"),
                                               未来12月=("r12", "mean"), 未来12月中位=("r12", "median"))
        print(g.round(2).to_string())

    print("\n=== 表 4b：换成中国自己的 10 年期国债收益率（同一套口径）")
    cgb = pd.read_csv(DATA_DIR / "cgb_yields.csv")
    cgb["日期"] = pd.to_datetime(cgb["日期"])
    y10 = cgb.set_index("日期")["10年"].astype(float).sort_index()
    y10 = y10[~y10.index.duplicated(keep="last")]
    y10m = y10.resample("ME").last()
    y10m = y10m.reindex(mon.index).ffill()
    df2 = pd.DataFrame({"chg": y10m - y10m.shift(6),
                        "r6": (mon.shift(-6) / mon - 1) * 100,
                        "r12": (mon.shift(-12) / mon - 1) * 100}).dropna()
    if len(df2):
        print(f"  rho(10Y国债6个月变化, 未来6个月收益)  = {df2['chg'].corr(df2['r6'], method='spearman'):+.3f}  n={len(df2)}")
        print(f"  rho(10Y国债6个月变化, 未来12个月收益) = {df2['chg'].corr(df2['r12'], method='spearman'):+.3f}")
        df2["档"] = pd.cut(df2["chg"], [-99, -0.3, -0.01, 0.01, 0.3, 99],
                           labels=["大幅下行", "小幅下行", "没变", "小幅上行", "大幅上行"])
        print(df2.groupby("档", observed=True).agg(
            月数=("r6", "size"), 未来6月=("r6", "mean"), 未来6月中位=("r6", "median"),
            未来12月=("r12", "mean"), 未来12月中位=("r12", "median")).round(2).to_string())

    # ---------- 4. 中国 GDP ----------
    print("\n=== 表 5：中国 GDP 同比与 A 股（季度，2006 起）")
    qs = idx.resample("QE").last().pct_change() * 100
    gq2 = gq.set_index("date")[["yoy"]].copy()
    gq2.index = gq2.index + pd.offsets.QuarterEnd(0)
    m = gq2.join(qs.rename("mkt_q"), how="inner").dropna()
    m["yoy_chg"] = m["yoy"].diff()
    m["mkt_f4"] = (1 + m["mkt_q"] / 100).rolling(4).apply(np.prod, raw=True).shift(-4) * 100 - 100
    if len(m) > 8:
        print(f"  同期：rho(GDP同比, 当季沪深300)   = {m['yoy'].corr(m['mkt_q'], method='spearman'):+.3f}  n={len(m)}")
        mm = m.dropna(subset=["mkt_f4"])
        print(f"  未来：rho(GDP同比, 未来4季收益)   = {mm['yoy'].corr(mm['mkt_f4'], method='spearman'):+.3f}  n={len(mm)}")
        print(f"  变化：rho(GDP同比变化, 未来4季收益) = {mm['yoy_chg'].corr(mm['mkt_f4'], method='spearman'):+.3f}")
        print("\n  按 GDP 同比变化分组（pp）：")
        mm = mm.copy()
        mm["档"] = pd.cut(mm["yoy_chg"], [-99, -0.5, -0.01, 0.01, 0.5, 99],
                          labels=["明显放缓", "小幅放缓", "持平", "小幅加快", "明显加快"])
        print(mm.groupby("档", observed=True).agg(季数=("mkt_f4", "size"),
                                                  未来4季=("mkt_f4", "mean")).round(2).to_string())

    # ---------- 5. GDP 发布日超预期 ----------
    print("\n=== 表 6：GDP 数据发布当天，市场是不是「超预期才涨」")
    g = gr[(gr["日期"] >= idx.index[0])].copy()
    g["意外"] = g["今值"] - g["预测值"]
    g["f1"] = [fwd(idx, d, 1) for d in g["日期"]]
    g["f5"] = [fwd(idx, d, 5) for d in g["日期"]]
    gg = g.dropna(subset=["意外"])
    if len(gg):
        print(f"  rho(超预期幅度, 发布后5日收益) = {gg['意外'].corr(gg['f5'], method='spearman'):+.3f}  n={len(gg)}")
        for lab, sub in [("超预期", gg[gg["意外"] > 0.05]), ("不及预期", gg[gg["意外"] < -0.05]),
                         ("基本符合", gg[gg["意外"].abs() <= 0.05])]:
            if len(sub):
                print(f"  {lab:<8} {len(sub):2d} 次  后5日 {sub['f5'].mean():+6.2f}%  "
                      f"胜率 {(sub['f5'] > 0).mean() * 100:3.0f}%")

    # ---------- 6. 照做会怎样 ----------
    def run(seg: pd.Series, sig: pd.Series) -> tuple[float, float, float]:
        ret = seg.pct_change().fillna(0)
        eq = (1 + ret * sig.reindex(seg.index).ffill().fillna(1.0)).cumprod()
        yrs = (seg.index[-1] - seg.index[0]).days / 365.25
        return (float(eq.iloc[-1] ** (1 / yrs) - 1) * 100,
                float(((eq / eq.cummax()) - 1).min() * 100), float(eq.iloc[-1]))

    print("\n=== 表 7：照做 —— 美联储降息后满仓、加息后空仓（T+1 执行，不计费用）")
    for seg_lab, a, b in [("全区间 2005-2026", idx.index[0], idx.index[-1]),
                          ("前半段 2005-2015", pd.Timestamp("2005-04-08"), pd.Timestamp("2015-12-31")),
                          ("后半段 2016-2026", pd.Timestamp("2016-01-01"), idx.index[-1])]:
        seg = idx.loc[a:b]
        sw = w[(w["日期"] >= a) & (w["日期"] <= b)]
        sig = pd.Series(index=seg.index, dtype=float)
        for _, r in sw.iterrows():
            if r["动作"] == "降息":
                sig.loc[sig.index > r["日期"]] = 1.0
            elif r["动作"] == "加息":
                sig.loc[sig.index > r["日期"]] = 0.0
        sig = sig.ffill().fillna(1.0)
        print(f"  [{seg_lab}]")
        for lab, s in [("降息持有 / 加息空仓", sig), ("反向（加息持有 / 降息空仓）", 1 - sig),
                       ("一直持有", pd.Series(1.0, index=seg.index))]:
            c, m, e = run(seg, s)
            print(f"    {lab:<24} 年化 {c:6.2f}%   最大回撤 {m:7.1f}%   期末 {e:.2f} 倍")

    print("\n=== 表 8：A 股对美联储的反应，是近年才变强的吗")
    for lab, a, b in [("2005-2014（沪港通前）", "2005-01-01", "2014-12-31"),
                      ("2015-2026（互联互通后）", "2015-01-01", "2026-11-20")]:
        sub = w[(w["日期"] >= a) & (w["日期"] <= b)]
        line = f"  {lab:<24}"
        for act in ("加息", "降息"):
            s = sub[sub["动作"] == act]["f20"].dropna()
            line += f" {act} n={len(s):2d} T+20 {s.mean():+6.2f}%" if len(s) else f" {act} 无样本"
        print(line)

    print("\n=== 表 9：加息 / 降息周期里，股、债、金各自的表现（年化 %）")
    print("  股票方向不确定，但债券对利率是直接反应 —— 宏观信号对「配比」比「择时」有用")
    def _px(name: str) -> pd.Series | None:
        p = DATA_DIR / f"{name}.csv"
        if not p.exists():
            return None
        d = pd.read_csv(p, parse_dates=["date"])
        s = d.set_index("date")["close"].astype(float).sort_index()
        return s[~s.index.duplicated(keep="last")]

    assets = {"沪深300": idx, "10年国债ETF": _px("bond_10y_etf"), "黄金": _px("gold")}
    print(f"  {'周期':<6}{'区间':<18}" + "".join(f"{k:>12}" for k in assets))
    for act, a, b in cyc:
        if (b - a).days < 120:
            continue
        line = f"  {act:<6}{f'{a:%Y-%m}→{b:%Y-%m}':<18}"
        for k, s in assets.items():
            if s is None:
                line += f"{'—':>12}"
                continue
            sub = s.loc[a:b]
            line += f"{ann(s, sub.index[0], sub.index[-1]):>12.1f}" if len(sub) > 20 else f"{'—':>12}"
        print(line)
    print("  （债券 ETF 数据 2017-08 起、黄金 2013-07 起，更早的周期显示为 —）")

    print("\n=== 结论")
    print("  「会影响」和「能靠它赚钱」是两件事，下面这张表就是两者之间的落差。")


if __name__ == "__main__":
    main()
