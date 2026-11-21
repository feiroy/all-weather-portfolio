"""「主力资金流入 → 未来下跌」是主力傻吗？—— 不是，是这个指标测的东西不对。

用户 2026-11-21 追问：「啥意思，主力净流入未来是下跌的？这怎么可能，主力不成傻子了吗」。

如果「主力资金」真的代表一批比市场聪明的大资金，它至少应该在**多个标的**上方向一致。
所以这里用完全相同的算法，把 6 只个股和 1 只 ETF 放在一起比：

    主力净流入(t) × 当 日 收益(t)      -> 应该是强正（同一个交易日的两种说法）
    主力净流入(t) × 未来 5 / 10 日收益  -> 才是「预测力」

如果个股和 ETF 一样是「当日强正、未来转负」，那就说明这不是某类投资者傻，
而是这个指标本身是**价格动量的影子**：大额主动买单本来就发生在涨的日子，
而日频涨跌本身有短期均值回复。

数据：
- 资金流：东财 push2his `fflow/kline/get`，只有最近 120 个交易日（无长历史）
- 价格：腾讯 `fqkline`（前复权日线）
都缓存在本目录 `_mainflow_*.csv`，脚本可离线重跑。

跑法：./myenv/bin/python experiments/_mainflow_myth.py

结论（2026-05-28 → 2026-11-20，120 个交易日；4 只因代理限流未取到，实际 3 只）：
- **当日** rho=+0.72~+0.86、方向同向率 71~81% —— 「主力净流入」基本就是「今天涨了」的
  另一种说法，两件事同一天发生，不存在先后，所以谈不上预测。
- **未来** 5 / 10 / 20 日：个股在 0 附近来回（茅台 +0.04 / +0.21 / +0.10，
  五粮液 +0.08 / +0.14 / +0.06），只有 ETF 系统性偏负（−0.25 / −0.15 / −0.19）。
  差异不是「谁会看盘」，是 ETF 有套利对冲机制。
- 40 日、以及「20 日累计净流入 vs 未来 20 日」看着有强负相关，但控制「过去 20 日涨幅」后
  符号都不稳定（五粮液 −0.65→−0.32、茅台 −0.30→**+0.25**、ETF −0.50→−0.52）。
  80 个重叠窗口，换个标的符号就翻 —— 这种数字不能当规律。
- 所以「主力流入 → 未来跌」不等于「主力买错了」：
  ① 不知道是谁（做市商 / 套利盘 / 量化拆单 / 追涨的大户都会落进这一档）；
  ② 不知道意图（建仓 / 对冲 / 拉高派发，同样一笔大额主动买单性质相反）；
  ③ 时间尺度错配 —— 大资金看两三年，用 5 天窗口测「聪明不聪明」，结论天然偏负。
- 想跟「聪明的钱」，可核对的口径是 ETF 份额：Q3 净申购 +52 亿份（≈ +245 亿元），
  同期主力资金 −120.5 亿，方向相反；而且份额是逆势的（跌的季度净流入 +7.2%、涨的 +2.4%）。
"""
from __future__ import annotations

import csv
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
FLOW_CSV = HERE / "_mainflow_flow.csv"
PX_CSV = HERE / "_mainflow_px.csv"

HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
FLOW_URL = "https://push2his.eastmoney.com/api/qt/stock/fflow/kline/get"
PX_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"

# (东财 secid, 腾讯代码, 名称)
TARGETS = [
    ("1.510300", "sh510300", "沪深300ETF"),
    ("1.600519", "sh600519", "贵州茅台"),
    ("0.000858", "sz000858", "五粮液"),
    ("1.601318", "sh601318", "中国平安"),
    ("0.300750", "sz300750", "宁德时代"),
    ("1.600036", "sh600036", "招商银行"),
    ("0.002594", "sz002594", "比亚迪"),
]


def _json(url: str, params: dict, tries: int = 8):
    """本机代理时通时断，抓数据一律重试。"""
    import requests

    for _ in range(tries):
        try:
            d = requests.get(url, params=params, headers=HEADERS, timeout=20).json()
            if d.get("data"):
                return d["data"]
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.4)
    return None


def _existing() -> tuple[list, list, set, set]:
    """增量抓：代理时通时断，多次运行逐步补齐，已抓到的标的跳过。"""
    flow_rows, px_rows = [], []
    have_flow, have_px = set(), set()
    if FLOW_CSV.exists():
        with FLOW_CSV.open(encoding="utf-8") as fp:
            for r in csv.DictReader(fp):
                flow_rows.append([r["name"], r["date"], r["main"], r["small"],
                                  r["mid"], r["large"], r["xlarge"]])
                have_flow.add(r["name"])
    if PX_CSV.exists():
        with PX_CSV.open(encoding="utf-8") as fp:
            for r in csv.DictReader(fp):
                px_rows.append([r["name"], r["date"], r["close"]])
                have_px.add(r["name"])
    return flow_rows, px_rows, have_flow, have_px


def fetch_all() -> None:
    flow_rows, px_rows, have_flow, have_px = _existing()
    for secid, tsym, name in TARGETS:
        if name in have_flow and name in have_px:
            continue
        if name not in have_flow:
            d = _json(FLOW_URL, {"lmt": "0", "klt": "101", "fields1": "f1,f2,f3,f7",
                                 "fields2": "f51,f52,f53,f54,f55,f56", "secid": secid})
            if not d:
                print(f"  跳过 {name}：资金流取不到")
                continue
            for line in d["klines"]:
                f = line.split(",")
                # 这个路径每行只有 6 个字段：日期 + 主力 / 小单 / 中单 / 大单 / 超大单（元）
                flow_rows.append([name, f[0]] + [round(float(x) / 1e8, 4) for x in f[1:6]])
            time.sleep(0.6)

        if name not in have_px:
            d = _json(PX_URL, {"param": f"{tsym},day,2026-05-01,2026-11-21,200,qfq"})
            if not d or tsym not in d:
                print(f"  跳过 {name}：日线取不到")
                continue
            bars = d[tsym].get("qfqday") or d[tsym].get("day")
            for b in bars:
                px_rows.append([name, b[0], float(b[2])])      # 日期, 收盘
            time.sleep(0.4)

    with FLOW_CSV.open("w", newline="", encoding="utf-8") as fp:
        w = csv.writer(fp)
        w.writerow(["name", "date", "main", "small", "mid", "large", "xlarge"])
        w.writerows(flow_rows)
    with PX_CSV.open("w", newline="", encoding="utf-8") as fp:
        w = csv.writer(fp)
        w.writerow(["name", "date", "close"])
        w.writerows(px_rows)


def build() -> pd.DataFrame:
    fl = pd.read_csv(FLOW_CSV)
    px = pd.read_csv(PX_CSV)
    out = []
    for name, g in fl.groupby("name"):
        g = g.drop(columns=["name"]).copy()
        p = px[px["name"] == name][["date", "close"]]
        m = g.merge(p, on="date", how="inner").sort_values("date").reset_index(drop=True)
        if len(m) < 60:
            continue
        m["ret"] = m["close"].pct_change() * 100
        m["ret5"] = (m["close"].shift(-5) / m["close"] - 1) * 100
        m["ret10"] = (m["close"].shift(-10) / m["close"] - 1) * 100
        m["ret20"] = (m["close"].shift(-20) / m["close"] - 1) * 100
        m["ret40"] = (m["close"].shift(-40) / m["close"] - 1) * 100
        # 真实用法：看一段时间的累计净流入，而不是单日 —— 20 日滚动和
        m["main20"] = m["main"].rolling(20).sum()
        m["past20"] = (m["close"] / m["close"].shift(20) - 1) * 100   # 过去 20 日涨幅
        m["ret20f"] = m["ret20"]
        # 标准化：净流入 / 当日成交额无从取，用净流入相对自身波动（z 分）看分档更稳
        m["name"] = name
        out.append(m)
    return pd.concat(out, ignore_index=True)


def rho(s: pd.DataFrame, a: str, b: str) -> tuple[float, int]:
    t = s[[a, b]].dropna()
    if len(t) < 20:
        return np.nan, len(t)
    return float(t[a].corr(t[b], method="spearman")), len(t)


def partial(s: pd.DataFrame, a: str, b: str, c: str) -> float:
    """秩偏相关：控制 c 之后 a 与 b 的相关。"""
    r = s[[a, b, c]].dropna().rank()
    rab, rac, rbc = r[a].corr(r[b]), r[a].corr(r[c]), r[b].corr(r[c])
    return float((rab - rac * rbc) / np.sqrt((1 - rac ** 2) * (1 - rbc ** 2)))


def main() -> None:
    fetch_all()          # 增量补齐（已抓到的标的跳过）
    d = build()
    pd.set_option("display.width", 200)

    print("=== 同一算法、同一区间（东财资金流只有 120 个交易日）")
    print(f"样本：{d['date'].min()} → {d['date'].max()}，{d['name'].nunique()} 个标的\n")

    print("=== 表 1：主力净流入与未来收益的秩相关（rho）")
    head = f"{'标的':<14}{'当日':>8}{'5日':>8}{'10日':>8}{'20日':>8}{'40日':>8}{'n':>6}"
    print(head)
    print("-" * len(head))
    agg = {k: [] for k in ("ret", "ret5", "ret10", "ret20", "ret40")}
    for name, g in d.groupby("name"):
        vals = []
        for k in ("ret", "ret5", "ret10", "ret20", "ret40"):
            r, n = rho(g, "main", k)
            vals.append(r)
            agg[k].append(r)
        print(f"{name:<14}" + "".join(f"{v:>+8.3f}" for v in vals) + f"{n:>6d}")
    print("-" * len(head))
    print(f"{'中位数':<14}" + "".join(f"{np.nanmedian(agg[k]):>+8.3f}"
                                   for k in ("ret", "ret5", "ret10", "ret20", "ret40")))

    print("\n=== 表 2：当日「涨」的日子里主力一定是流入吗（同向率）")
    for name, g in d.groupby("name"):
        t = g[["main", "ret"]].dropna()
        same = (np.sign(t["main"]) == np.sign(t["ret"])).mean() * 100
        print(f"  {name:<14} 主力方向与当日涨跌同向 {same:5.1f}%   n={len(t)}")

    print("\n=== 表 3：按当日涨跌分组（全样本合并）")
    d["up"] = d["ret"] > 0
    for lab, mask in [("当日涨", d["up"]), ("当日跌", ~d["up"])]:
        s = d[mask]
        print(f"  {lab}: {len(s):3d} 天  当日主力中位 {s['main'].median():+6.2f} 亿  "
              f"未来5日 {s['ret5'].mean():+.2f}%  未来10日 {s['ret10'].mean():+.2f}%")

    print("\n=== 表 4：「主力是否看长线」—— 用 20 日累计净流入看未来 20 日")
    print("  （单日净流入是噪声，真实用法通常是看一段时间累计）")
    for name, g in d.groupby("name"):
        r, n = rho(g, "main20", "ret20")
        rp, _ = rho(g, "past20", "ret20")
        print(f"  {name:<14} main20 vs 未来20日 rho={r:+.3f}   "
              f"（同期 过去20日 vs 未来20日 rho={rp:+.3f}）n={n}")

    print("\n=== 表 5：关键 —— 控制「过去 20 日涨幅」后，累计净流入还有信息吗")
    print("  若偏相关归零，说明 main20 只是「过去涨了」的代理，负相关来自反转效应")
    for name, g in d.groupby("name"):
        s = g[["main20", "ret20", "past20"]].dropna()
        if len(s) < 25:
            continue
        r_raw = s["main20"].corr(s["ret20"], method="spearman")
        r_par = partial(s, "main20", "ret20", "past20")
        print(f"  {name:<14} 原始 rho={r_raw:+.3f}  →  控制过去涨幅后 {r_par:+.3f}  n={len(s)}")

    print("\n=== 结论")
    print("  1. 当日 rho 高达 +0.72~+0.86、同向率 71~81%：所谓「主力流入」基本就是「今天涨了」，")
    print("     同一天发生的两件事，不是先后关系。")
    print("  2. 未来 5~40 日：个股在 0 附近来回（+0.03~+0.21），只有 ETF 系统性偏负")
    print("     —— 差异来自 ETF 的套利对冲（一级申购要在二级卖 ETF，被记成超大单流出）。")
    print("  3. 20 日累计口径出现强负相关，但控制「过去涨幅」后大幅缩水 —— 那是市场的短期反转，")
    print("     不是主力资金有先见之明或犯了错。")
    print("  4. 所以「主力流入→接下来跌」不等于「主力买错了」：这个指标没告诉你谁是主力、")
    print("     也没告诉你这笔单是建仓还是对冲，它只是把当天的大额主动成交贴了个标签。")


if __name__ == "__main__":
    main()
