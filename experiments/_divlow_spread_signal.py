"""红利低波股债利差信号回放：股息率(TTM, TR/PR近似) - 10Y国债 >= 3% 作为买入信号。

数据：
- H30269 价格指数 / H20269 全收益指数：中证官网 index-perf（experiments/_divlow_spread_{pr,tr}.csv）
- 10Y 国债：akshare bond_zh_us_rate（experiments/_divlow_spread_y10.csv）
- 官方估值近20天：experiments/_divlow_spread_csi_val_h30269.csv（校准用）

校准：TR/PR 比值法得到的"分红再投资贡献率"系统性高于官方股息率（含再投资增值效应），
用近20天官方股息率2（过去12个月实际分红口径）均值差做常数校准。
"""
import pandas as pd
import numpy as np

Y10_CSV = "experiments/_divlow_spread_y10.csv"
PR_CSV = "experiments/_divlow_spread_pr.csv"
TR_CSV = "experiments/_divlow_spread_tr.csv"
VAL_CSV = "experiments/_divlow_spread_csi_val_h30269.csv"

SPREAD_TH = 3.0       # 视频口径：利差 >= 3% 看多
CASH_RATE = 1.5       # 信号关时货币基金年化


def load():
    pr = pd.read_csv(PR_CSV, parse_dates=["date"], index_col="date")["close"]
    tr = pd.read_csv(TR_CSV, parse_dates=["date"], index_col="date")["close"]
    y10 = pd.read_csv(Y10_CSV, parse_dates=["日期"], index_col="日期")["中国国债收益率10年"]
    df = pd.DataFrame({"pr": pr, "tr": tr}).join(y10.rename("y10"), how="inner")
    df = df.dropna()
    # TTM 分红贡献（TR/PR 比值法）
    raw = (df["tr"] / df["tr"].shift(252)) / (df["pr"] / df["pr"].shift(252)) - 1
    # 校准：对齐官方股息率2口径
    val = pd.read_csv(VAL_CSV)
    val["date"] = pd.to_datetime(val["日期"])
    val = val.set_index("date")
    chk = pd.DataFrame({"raw": raw, "off": val["股息率2"] / 100}).dropna()
    offset = (chk["raw"] - chk["off"]).mean()
    df["dyr"] = raw - offset
    df["spread"] = (df["dyr"] - df["y10"] / 100) * 100  # pct
    return df, offset


def forward_ret(s, days=252):
    """后续 days 个交易日全收益。"""
    return s.shift(-days) / s - 1


def regime_stats(df):
    tr = df["tr"]
    df = df.copy()
    df["fwd1y"] = forward_ret(tr) * 100
    bins = [-np.inf, 0, 2, 3, np.inf]
    labels = ["<0", "0~2", "2~3", ">=3"]
    df["bucket"] = pd.cut(df["spread"], bins=bins, labels=labels)
    g = df.dropna(subset=["fwd1y"]).groupby("bucket", observed=True)["fwd1y"]
    out = g.agg(样本数="count", 后续1年均值="mean", 中位数="median",
                胜率=lambda x: (x > 0).mean() * 100, 年均波动=lambda x: x.std())
    print("== 利差分桶 -> 后续1年全收益(%) ==")
    print(out.round(2).to_string())
    return df


def simulate(df, th=SPREAD_TH, label=""):
    tr = df["tr"].pct_change().fillna(0)
    on = (df["spread"] >= th).reindex(df.index).fillna(False)
    ret = np.where(on, tr, CASH_RATE / 100 / 252)
    nav = pd.Series(ret, index=df.index).add(1).cumprod()
    bh = (df["tr"] / df["tr"].iloc[0])
    years = (df.index[-1] - df.index[0]).days / 365.25

    def stats(nav):
        cagr = nav.iloc[-1] ** (1 / years) - 1
        dd = (nav / nav.cummax() - 1).min()
        vol = pd.Series(ret, index=df.index).std() * np.sqrt(252)
        return cagr * 100, dd * 100, vol * 100

    s1, s2, s3 = stats(nav)
    b1, b2, b3 = stats(bh)
    on_pct = on.mean() * 100
    print(f"[{label}] 阈值={th}% 开启占比={on_pct:.0f}% | "
          f"CAGR {s1:.2f}% vs 买入持有 {b1:.2f}% | 最大回撤 {s2:.2f}% vs {b2:.2f}% | "
          f"年化波动 {s3:.2f}% vs {b3:.2f}%")
    return nav


def checkpoints(df):
    print("\n== 视频提到的关键时点当日利差 ==")
    pts = [
        ("2018-01-26", "卖点(2018.1 顶)"),
        ("2018-10-18", "2018 熊底"),
        ("2020-09-30", "买点(2020.9 起)"),
        ("2024-01-02", "红利占优期"),
        ("2025-05-30", "买点(2025.5)"),
        ("2026-07-31", "买点(2026.7)"),
        ("2026-11-20", "当前"),
    ]
    for d, note in pts:
        ts = pd.Timestamp(d)
        # 取 <= d 的最近交易日
        sub = df[df.index <= ts]
        if not len(sub):
            print(d, "无数据"); continue
        row = sub.iloc[-1]
        print(f"{sub.index[-1].date()} {note:16s} 股息率 {row['dyr']*100:.2f}%  "
              f"10Y {row['y10']:.2f}%  利差 {row['spread']:.2f}%")


def main():
    df, offset = load()
    print(f"区间: {df.index[0].date()} ~ {df.index[-1].date()}  共 {len(df)} 个交易日")
    print(f"TR/PR 法校准偏移: -{offset*100:.2f}pct (对齐官方股息率2)")
    df_out = df[["dyr", "y10", "spread"]].copy()
    df_out["dyr"] = df_out["dyr"] * 100
    df_out.to_csv("experiments/_divlow_spread_signal.csv")

    df2 = regime_stats(df)
    print("\n== 策略回放（信号开=持指数, 关=货币1.5%）==")
    for th in [2.0, 2.5, 3.0]:
        simulate(df, th, label=f"利差>={th}")
    # 股息率绝对阈值对照（视频第一层）
    tr = df["tr"].pct_change().fillna(0)
    on = (df["dyr"] * 100 >= 5.0).reindex(df.index).fillna(False)
    ret = np.where(on, tr, CASH_RATE / 100 / 252)
    nav = pd.Series(ret, index=df.index).add(1).cumprod()
    years = (df.index[-1] - df.index[0]).days / 365.25
    cagr = (nav.iloc[-1] ** (1 / years) - 1) * 100
    print(f"[股息率>=5%] 开启占比={on.mean()*100:.0f}% CAGR={cagr:.2f}%")
    checkpoints(df)

    print("\n== 分年利差中枢（验证视频：2020 前≈0，2020 后抬升至 3%）==")
    yr = df_out.groupby(df_out.index.year)["spread"].agg(["mean", "min", "max"])
    print(yr.round(2).to_string())


if __name__ == "__main__":
    main()
