"""数据拉取 - 调用 akshare 拉取 ETF / 指数日频，写入 data/。

仅在数据不齐全时调用；正常回测从已有 CSV 读取。
"""
import time
import math
from datetime import date
import requests
import pandas as pd
from .config import DATA_DIR, BACKTEST_END

RETRY_TIMES = 3
RETRY_DELAY = 5  # 秒

# akshare 里大量 requests.get / post 不带 timeout：对方不回包时会在 SSL read 上永久阻塞，
# 「更新数据」按钮跟着一直转圈（2026-11-15 实测卡在中债网 bond_treasury_index_cbond）。
# 这里给**没指定超时**的请求统一兜一个 (连接 10s, 读 40s)，超时就走 fetch_one 的重试 / 记失败，
# 已经自己传了 timeout 的调用不受影响。
DEFAULT_HTTP_TIMEOUT = (10, 40)
# 同一台服务器超时一次后，这段时间内直接判失败、不再等：中债网整站不回包时，
# treasury_idx 的 3 次重试 + cgb_yields 各等满 40 秒，一轮更新被拖到 3 分钟（2026-11-15 实测 176s）
HOST_COOLDOWN = 600
_DEAD_HOSTS: dict[str, float] = {}


def _install_default_timeout():
    from urllib.parse import urlparse
    from requests.adapters import HTTPAdapter
    from requests.exceptions import ConnectTimeout, Timeout
    if getattr(HTTPAdapter.send, "_aw_default_timeout", False):
        return
    _orig = HTTPAdapter.send

    def send(self, request, *args, **kwargs):
        host = urlparse(request.url).hostname or ""
        if _DEAD_HOSTS.get(host, 0) > time.time():
            raise ConnectTimeout(f"{host} 刚才超时没响应，{HOST_COOLDOWN // 60} 分钟内先跳过")
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = DEFAULT_HTTP_TIMEOUT
        try:
            return _orig(self, request, *args, **kwargs)
        except Timeout:
            _DEAD_HOSTS[host] = time.time() + HOST_COOLDOWN
            raise

    send._aw_default_timeout = True
    HTTPAdapter.send = send


_install_default_timeout()

# 只用来补「ETF 上市前」那段历史的代理序列 → 对应的 ETF 文件（2026-11-15 用户：
# 「怎么用到了这种不经常用的网站」）。拼接见 data.py：treasury_idx 只用在 511260 上市（2017-08-04）之前，
# cgb_yields 只用在 511130 上市（2024-03-20）之前；之后全用 ETF 自己的净值。
# 两个都来自中债网，那边一抽风就拖住整个「更新数据」，而新拉的日子回测里一天都用不上。
HISTORY_ONLY = {"treasury_idx": "bond_10y_etf"}


def _history_covered(path, etf_name: str, date_col=0) -> bool:
    """代理序列本地文件已覆盖到对应 ETF 的上市首日（= 拼接日）→ True，不必再更新。读不了一律 False（照旧去拉）。"""
    try:
        etf = DATA_DIR / f"{etf_name}.csv"
        if not (path.exists() and etf.exists()):
            return False
        first = pd.to_datetime(pd.read_csv(etf, usecols=[0]).iloc[:, 0]).min()
        last = pd.to_datetime(pd.read_csv(path, usecols=[date_col]).iloc[:, 0]).max()
        return bool(pd.notna(first) and pd.notna(last) and last >= first)
    except Exception:  # noqa: BLE001
        return False

DEFAULT_START = "20050101"
# 抓取默认拉到今天：写死 BACKTEST_END 会让数据停在旧日期（2026-11-08 实测停在 10-16）
DEFAULT_END   = date.today().strftime("%Y%m%d")

# 资产清单：name -> (kind, symbol)
TARGETS = {
    # A 股权益 ETF NAV（含分红，不用价格指数）
    "hs300":      ("etf_nav", "510300"),
    # 债券指数
    # ETF 净值（避开折溢价）
    "bond_30y_etf": ("etf_nav", "511130"),
    "bond_10y_etf": ("etf_nav", "511260"),
    "bond_credit":  ("etf_nav", "511220"),
    "bond_short_etf": ("etf_nav", "511360"),
    "shortbond_idx":  ("idx_csindex", "H11014"),  # 中证短融指数（511360 上市前 proxy）
    "gold":         ("etf_nav", "518850"),
    "nonferr":      ("etf_nav", "159980"),
    # QDII
    "us_sp500":     ("etf_nav", "513500"),
    # 短债/货币
    # 缝合用替代数据
    "nonferr_idx":  ("idx", "sh000823"),   # 中证有色金属指数
    # 2008+ 延长回测数据源
    "hs300_idx":    ("idx", "sh000300"),   # CSI 300 指数 (2008+)
    "credit_idx":   ("idx", "sh000013"),   # 上证企债指数 (2008+)
    "treasury_idx": ("treasury", None),    # 国债总指数 (2008+)
    "london_gold":  ("foreign_fut", "XAU"),  # 伦敦金 USD/oz (2006+)
    "shfe_copper":  ("sina_fut", "CU0"),   # 沪铜连续 (2005+)
    "usdcny":       ("fx_boc", "USDCNY"),  # 美元人民币汇率 (2008+)
    "sp500_idx":    ("sp500", None),       # S&P500 指数 USD (2008+)
    "ene":          ("etf_nav", "159981"), # 能源化工期货 ETF (2019-12+)
    "divlow":       ("etf_nav", "512890"), # 红利低波 ETF (2018-12+)
    "wti_usd":      ("foreign_fut", "CL"), # WTI 原油连续 USD (1996+) — SC0前历史proxy
}


def _fetch_idx(sym):
    import akshare as ak
    df = ak.stock_zh_index_daily(symbol=sym)
    df["date"] = pd.to_datetime(df["date"])
    return df[["date", "close"]].sort_values("date")

def _fetch_idx_tx(sym):
    """腾讯证券指数接口，作为备用。"""
    import akshare as ak
    df = ak.stock_zh_index_daily_tx(symbol=sym)
    df["date"] = pd.to_datetime(df["date"])
    return df[["date", "close"]].sort_values("date")


def _fetch_idx_em(sym):
    import akshare as ak
    df = ak.stock_zh_index_daily_em(symbol=sym)
    df["date"] = pd.to_datetime(df["date"])
    return df[["date", "close"]].sort_values("date")


def _fetch_etf_nav(code, start, end):
    """策略用：累计净值（LJJZ）序列，列 date/close。口径沿用历史回测，不在此改动。

    例外见 `_NAV_FIELD`：个别基金的 LJJZ 不能当收益序列用，改取单位净值。
    """
    df = _fetch_etf_nav_full(code, start, end)
    if df.empty:
        return pd.DataFrame(columns=["date", "close"])
    field = _NAV_FIELD.get(str(code))
    if field:
        df = df.loc[df["date"] >= pd.Timestamp(field[1])].copy()
        df["close"] = df[field[0]]
    return df[["date", "close"]]


# 个别基金不能用 LJJZ 当收益序列：代码 -> (改用的列, 从哪天起)
#
# 511360 短融ETF：2020-08-28 上市前做过 1:100 份额折算 —— 单位净值从 1.0008 跳到 100.0832，
# 东财的 LJJZ 却停在折算前的 1.x 口径、只给 4 位小数（1.1412）。精度 0.009%，
# 比它一天的波动（0.001%–0.003%）还粗，一多半日子会变成 0、再隔几天跳一格。
# 折算之后从没分过红（单位净值 / LJJZ 恒为 100），单位净值就是全收益，从折算日起用它。
# 也正是这个口径差，让增量拉取撞上「偏离 -99%」被拒（老数据是 ~114 的场内收盘价）。
_NAV_FIELD = {
    "511360": ("unit_nav", "2020-08-28"),
}


def _fetch_etf_nav_full(code, start, end):
    """直接调 eastmoney API 获取 ETF 历史净值，避免 akshare 列数硬编码 bug。

    返回 date / close(累计净值) / unit_nav(单位净值) / daily_chg(官方日增长率%)。
    注意：累计净值 = 单位净值 + 历年分红（分红不再投资），其涨跌幅会被分红稀释，
    与支付宝/天天基金显示的「日涨幅」（按单位净值、分红日复权）不同。
    """
    url = "https://api.fund.eastmoney.com/f10/lsjz"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/80.0.3987.149 Safari/537.36",
        "Referer": f"https://fundf10.eastmoney.com/jjjz_{code}.html",
    }
    params = {
        "fundCode": code,
        "pageIndex": "1",
        "pageSize": "20",
        "startDate": "-".join([start[:4], start[4:6], start[6:]]),
        "endDate": "-".join([end[:4], end[4:6], end[6:]]),
        "_": round(time.time() * 1000),
    }
    r = requests.get(url, params=params, headers=headers, timeout=30)
    data_json = r.json()
    total_page = math.ceil(data_json["TotalCount"] / 20)
    df_list = []
    for page in range(1, total_page + 1):
        if page > 1:
            params["pageIndex"] = str(page)
            params["_"] = round(time.time() * 1000)
            r = requests.get(url, params=params, headers=headers, timeout=30)
            data_json = r.json()
        temp_df = pd.DataFrame(data_json["Data"]["LSJZList"])
        df_list.append(temp_df)
    if not df_list:
        # 区间内无数据（周末/节假日/无新净值）：返回空表，
        # 让上层 fetch_one 降级到 _fetch_etf_hist 或标记"已最新"，
        # 避免 pd.concat([]) 抛 "No objects to concatenate"
        return pd.DataFrame(columns=["date", "close", "unit_nav", "daily_chg"])
    big_df = pd.concat(df_list, ignore_index=True)
    col_map = {
        "FSRQ": "date", "DWJZ": "unit_nav", "LJJZ": "close",
        "JZZZL": "daily_chg", "SGZT": "buy", "SHZT": "sell",
    }
    big_df = big_df[list(col_map.keys())].rename(columns=col_map)
    big_df["date"] = pd.to_datetime(big_df["date"], errors="coerce")
    for col in ["close", "unit_nav", "daily_chg"]:
        big_df[col] = pd.to_numeric(big_df[col], errors="coerce")
    close_mid = big_df["close"].median()
    unit_mid = big_df["unit_nav"].median()
    if not (0.1 <= close_mid <= 5000):
        raise ValueError(f"{code}: close 中位数={close_mid}，超出预期")
    if not (0.1 <= unit_mid <= 5000):
        raise ValueError(f"{code}: unit_nav 中位数={unit_mid}，超出预期")
    big_df = big_df.dropna(subset=["date", "close"])
    return big_df[["date", "close", "unit_nav", "daily_chg"]].sort_values("date").reset_index(drop=True)


def _fetch_etf_hist(code, start, end):
    """ETF 行情兜底：改用新浪接口（东财行情域名 push2his 常无法连接）。"""
    import akshare as ak
    prefix = "sh" if str(code).startswith("5") else "sz"
    df = ak.fund_etf_hist_sina(symbol=f"{prefix}{code}")
    df["date"] = pd.to_datetime(df["date"])
    df = df[["date", "close"]]
    s = pd.to_datetime(start, format="%Y%m%d")
    e = pd.to_datetime(end, format="%Y%m%d")
    df = df[(df["date"] >= s) & (df["date"] <= e)]
    return df.sort_values("date").reset_index(drop=True)


def _fetch_fut_dce(sym, start, end):
    """拉取 DCE 期货主力连续合约日频数据。"""
    import akshare as ak
    df = ak.futures_main_sina(symbol=sym)
    df = df.rename(columns={"日期": "date", "收盘价": "close"})
    df["date"] = pd.to_datetime(df["date"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["date", "close"])
    df = df[(df["date"] >= pd.to_datetime(start)) & (df["date"] <= pd.to_datetime(end))]
    return df[["date", "close"]].sort_values("date")


def fetch_one(name, kind, sym, start=DEFAULT_START, end=DEFAULT_END):
    last_err = None
    for attempt in range(1, RETRY_TIMES + 1):
        try:
            if kind == "idx":
                df = _fetch_idx(sym)
                # 新浪接口数据可能截止较早，不覆盖请求范围时降级到腾讯
                if df.empty or df["date"].max() < pd.to_datetime(end) - pd.Timedelta(days=30):
                    df = _fetch_idx_tx(sym)
            elif kind == "idx_em":
                try:
                    df = _fetch_idx_em(sym)
                    if df.empty or df["date"].max() < pd.to_datetime(end) - pd.Timedelta(days=30):
                        raise ValueError("数据不足，降级到腾讯")
                except Exception:
                    df = _fetch_idx_tx(sym)
            elif kind == "idx_csindex":
                df = _fetch_idx_csindex(sym, start, end)
            elif kind == "fut_dce":
                df = _fetch_fut_dce(sym, start, end)
            elif kind == "etf_nav":
                df = _fetch_etf_nav(sym, start, end)
                # 仅全量拉取才降级到收盘价；增量时空表=净值未发布（QDII 滞后 1~2 日），
                # 降级会把收盘价拼到累计净值序列上（513500 曾因此 -45% 跳变）
                if df.empty and start <= DEFAULT_START:
                    df = _fetch_etf_hist(sym, start, end)
            elif kind == "treasury":
                df = _fetch_treasury_idx(start, end)
            elif kind == "foreign_fut":
                df = _fetch_foreign_fut(sym, start, end)
            elif kind == "sina_fut":
                df = _fetch_sina_fut(sym, start, end)
            elif kind == "fx_boc":
                df = _fetch_fx_boc(start, end)
            elif kind == "sp500":
                df = _fetch_sp500_idx(start, end)
            else:
                raise ValueError(f"unknown kind: {kind}")
            df = df[(df["date"] >= pd.to_datetime(start)) & (df["date"] <= pd.to_datetime(end))]
            return df
        except ValueError:
            raise
        except Exception as e:
            last_err = e
            if attempt < RETRY_TIMES:
                print(f"    重试 {attempt}/{RETRY_TIMES - 1}，等待 {RETRY_DELAY}s... ({e})", flush=True)
                time.sleep(RETRY_DELAY)
    raise last_err


def _fetch_idx_csindex(sym, start, end):
    """中证指数官网历史行情（H11014 短融等），全量接口。

    区间里一条数据都没有时（已是最新、当天还没收盘），akshare 不返回空表，而是给空结果
    硬套 16 个列名，抛 ``ValueError: Length mismatch: Expected axis has 0 elements``。
    这不是失败，是「没有新数据」—— 当成空表返回，让上层按「已最新」处理。
    """
    import akshare as ak
    try:
        df = ak.stock_zh_index_hist_csindex(symbol=sym, start_date=start, end_date=end)
    except ValueError as e:
        if "Length mismatch" in str(e) and "0 elements" in str(e):
            return pd.DataFrame(columns=["date", "close"])
        raise
    df["date"] = pd.to_datetime(df["日期"])
    df["close"] = pd.to_numeric(df["收盘"], errors="coerce")
    df = df.dropna(subset=["date", "close"])
    return df[["date", "close"]].sort_values("date")


def _fetch_treasury_idx(start, end):
    """国债总指数 (bond_treasury_index_cbond)，2008+。"""
    import akshare as ak
    df = ak.bond_treasury_index_cbond()
    df["date"] = pd.to_datetime(df["date"])
    df = df.rename(columns={"value": "close"})
    df = df[(df["date"] >= pd.to_datetime(start)) & (df["date"] <= pd.to_datetime(end))]
    return df[["date", "close"]].sort_values("date")


def _fetch_foreign_fut(sym, start, end):
    """国际期货历史数据 (futures_foreign_hist)，例如 XAU 伦敦金。"""
    import akshare as ak
    df = ak.futures_foreign_hist(symbol=sym)
    df["date"] = pd.to_datetime(df["date"])
    df = df[(df["date"] >= pd.to_datetime(start)) & (df["date"] <= pd.to_datetime(end))]
    return df[["date", "close"]].sort_values("date")


def _fetch_sina_fut(sym, start, end):
    """新浪期货主力连续 (futures_main_sina)，如 CU0 沪铜。"""
    import akshare as ak
    df = ak.futures_main_sina(symbol=sym)
    df = df.rename(columns={"日期": "date", "收盘价": "close"})
    df["date"] = pd.to_datetime(df["date"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["date", "close"])
    df = df[(df["date"] >= pd.to_datetime(start)) & (df["date"] <= pd.to_datetime(end))]
    return df[["date", "close"]].sort_values("date")


def _fetch_fx_boc(start, end):
    """美元人民币汇率 (currency_boc_sina)，取央行中间价。"""
    import akshare as ak
    df = ak.currency_boc_sina(symbol="美元", start_date=start, end_date=end)
    if df is None or df.empty:
        return pd.DataFrame(columns=["date", "close"])
    df = df.rename(columns={"日期": "date", "央行中间价": "close"})
    df["date"] = pd.to_datetime(df["date"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce") / 100.0  # 分→元
    close_mid = df["close"].median()
    if pd.isna(close_mid):
        # 区间内无有效汇率（周末/节假日），返回空表，由上层标记"已最新"
        return pd.DataFrame(columns=["date", "close"])
    if not (5 < close_mid < 10):
        raise ValueError(f"USDCNY 中间价中位数={close_mid}，预期 ~7 元，可能单位已变更")
    df = df.dropna(subset=["date", "close"])
    return df[["date", "close"]].sort_values("date")


def _fetch_sp500_idx(start, end):
    """S&P500 指数 USD (index_us_stock_sina .INX)。"""
    import akshare as ak
    df = ak.index_us_stock_sina(symbol=".INX")
    df["date"] = pd.to_datetime(df["date"])
    df = df[(df["date"] >= pd.to_datetime(start)) & (df["date"] <= pd.to_datetime(end))]
    return df[["date", "close"]].sort_values("date")


CGB_YIELDS_START = 2006   # 中债 30Y 曲线最早 2006-03-01；30Y 重建要覆盖面板共同起点（2006-07 黄金真实数据起）


def fetch_cgb_yields(existing: pd.DataFrame | None = None):
    """拉取中债国债收益率曲线（全历史，按年分段）。失败返回 None。

    `ak.bond_china_yield()` 不传日期时默认只给 2020-01-01~2021-01-01 这一年（akshare 的默认参数），
    之前这里不传日期，文件里一直只有 2020 年 246 行 —— 30Y 利差法在 2021-01 之后利差被 ffill 成常数，
    实际退化成 10Y×3（2026-11-08 审计发现）。现在按自然年逐段拉，已有文件只重拉最后一年（增量）。
    """
    try:
        import akshare as ak
        first = CGB_YIELDS_START
        if existing is not None and len(existing):
            first = int(str(pd.to_datetime(existing.iloc[:, 1]).max().year))
        frames = [] if existing is None else [existing]
        today = pd.Timestamp.today()
        for y in range(first, today.year + 1):
            d = ak.bond_china_yield(start_date=f"{y}0101", end_date=min(f"{y}1231", today.strftime("%Y%m%d")))
            if d is None or d.empty:
                continue
            if "曲线名称" in d.columns:
                d = d[d["曲线名称"].str.contains("国债", na=False)]
            frames.append(d)
        if not frames:
            return None
        df = pd.concat(frames, ignore_index=True)
        date_col = df.columns[1]
        df[date_col] = pd.to_datetime(df[date_col]).dt.strftime("%Y-%m-%d")
        return df.drop_duplicates(subset=[df.columns[0], date_col], keep="last").sort_values(date_col)
    except Exception as e:
        print(f"    WARN  bond_china_yield 失败: {str(e)[:120]}")
        return None


# 按海外时间收盘的序列：最后几天可能是盘中价，增量时回看重拉（见 fetch_all）
OVERSEAS_KINDS = {"foreign_fut", "sp500"}
REFETCH_DAYS = 7


def _last_trading_day(end: str) -> str:
    """把结束日期回退到最近的工作日（周六/周日回退到周五）。

    作用：周末点击"拉取最新数据"时，数据本来就没有新净值，
    回退后 next_date >= end，可直接标记"已最新"，避免无谓网络请求。
    注意：只处理周末，不处理法定节假日（节假日仍会请求，但返回空会走"已最新"）。
    """
    d = pd.Timestamp(end)
    while d.weekday() >= 5:  # 5=周六, 6=周日
        d -= pd.Timedelta(days=1)
    return d.strftime("%Y%m%d")


def fetch_all(force: bool = False, start: str = DEFAULT_START, end: str = DEFAULT_END):
    """拉取所有目标资产。支持增量更新 —— 已有文件只补充缺失日期。

    Args:
        force: True 时覆盖已有文件
        start: 起始日期，格式 YYYYMMDD，默认 20050101
        end:   结束日期，格式 YYYYMMDD，默认 20260530
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _end_orig = end
    end = _last_trading_day(end)
    print(f"[fetch] 数据目录: {DATA_DIR}")
    if end != _end_orig:
        print(f"[fetch] 拉取区间: {start} ~ {end}（{_end_orig} 非交易日，已回退到最近工作日）")
    else:
        print(f"[fetch] 拉取区间: {start} ~ {end}")

    ok, errors, up_to_date = {}, [], []

    for name, (kind, sym) in TARGETS.items():
        path = DATA_DIR / f"{name}.csv"
        # 只用来拼 ETF 上市前历史的序列：本地已经覆盖到拼接日，新增的日子回测里一天都用不上，不再请求
        if (not force) and name in HISTORY_ONLY and _history_covered(path, HISTORY_ONLY[name]):
            up_to_date.append(name)
            print(f"  -- {name} 只用于 {HISTORY_ONLY[name]} 上市前的历史，本地已覆盖拼接日，不再更新", flush=True)
            continue
        # 全量接口（不支持增量）：treasury/sp500/fx 等每次调用都会下全量，
        # 若今天已经拉过（文件 mtime 是今天），直接跳过，避免重复下载。
        # sp500 不在这里：它是外盘，白天拉到的最后一根没收盘，必须允许当天再拉（见 OVERSEAS_KINDS）
        FULL_FETCH_KINDS = {"treasury"}
        if (not force) and kind in FULL_FETCH_KINDS and path.exists():
            import datetime as _dt
            mday = _dt.date.fromtimestamp(path.stat().st_mtime)
            if mday == _dt.date.today():
                up_to_date.append(name)
                print(f"  >> {name} 今日已更新，跳过（全量接口）", flush=True)
                continue
        if path.exists() and not force:
            # 增量模式 —— 跳过已有日期，只拉新数据
            existing = pd.read_csv(path, parse_dates=["date"])
            if existing.empty:
                # CSV 空文件，走全量拉取
                print(f"  >> {name} [空文件重拉]", flush=True)
                try:
                    df = fetch_one(name, kind, sym, start=start, end=end)
                    df.to_csv(path, index=False)
                    ok[name] = (df["date"].min(), df["date"].max(), len(df))
                    print(f"    ok  {df['date'].min().date()} → {df['date'].max().date()}  n={len(df)}")
                except Exception as e:
                    errors.append(f"{name}: {str(e)[:200]}")
                continue
            # 外盘（伦敦金 / WTI / 标普）按美国时间收盘：北京时间白天拉到的「最后一天」是
            # 还在交易的 K 线。增量只追加新日期 → 那根没收完的价被永久留在文件里。
            # 2026-11-26 实测 7/14 起伦敦金 20 天、WTI 24 天与源头差 0.6%~9.7%，都落在当天
            # 高低区间内 —— 就是盘中价。所以这几类每次回看最近 REFETCH_DAYS 天，用源头覆盖。
            if kind in OVERSEAS_KINDS:
                keep = existing[existing["date"] < existing["date"].max() - pd.Timedelta(days=REFETCH_DAYS)]
                # 本地不足 7 天时保留第一行当锚点（下面的 ±15% 口径闸要拿它比）
                existing = keep if len(keep) else existing.iloc[:1]
            last_date = existing["date"].max()
            next_date = last_date + pd.Timedelta(days=1)
            # 用 > 而不是 >=：已有至 10/22、最近交易日为 10/23 时 next_date == end，仍需请求 10/23
            if next_date > pd.Timestamp(end):
                up_to_date.append(name)
                print(f"  -- {name} 已最新（已有至 {last_date.date()}，无需请求）", flush=True)
                continue
            inc_start = next_date.strftime("%Y%m%d")
            print(f"  >> {name} 增量 {inc_start}~{end}（已有至 {last_date.date()}）", flush=True)
            try:
                df = fetch_one(name, kind, sym, start=inc_start, end=end)
                if df is None or df.empty:
                    up_to_date.append(name)
                    continue
                # 口径校验：新段首值与旧段末值偏离 >15% 视为口径混用，拒绝写入
                _jump = float(df["close"].iloc[0]) / float(existing["close"].iloc[-1]) - 1
                if abs(_jump) > 0.15:
                    errors.append(f"{name}: 增量首值与已有末值偏离 {_jump:+.1%}，疑似净值/收盘价口径混用，已拒绝写入")
                    continue
                combined = pd.concat([existing, df[["date", "close"]]], ignore_index=True)
                # keep="last"：回看重拉的那几天以源头为准（外盘没收盘的价要被收盘价覆盖）
                combined = combined.drop_duplicates(subset="date", keep="last").sort_values("date").reset_index(drop=True)
                combined.to_csv(path, index=False)
                new_rows = len(combined) - len(existing)
                ok[name] = (combined["date"].min(), combined["date"].max(), len(combined))
                print(f"    ok  {combined['date'].min().date()} → {combined['date'].max().date()}  +{new_rows} 行")
            except Exception as e:
                errors.append(f"{name}: {str(e)[:200]}")
        else:
            tag = "[强制覆盖]" if force else "[首次拉取]"
            print(f"  >> {name} {tag}", flush=True)
            try:
                df = fetch_one(name, kind, sym, start=start, end=end)
                df.to_csv(path, index=False)
                ok[name] = (df["date"].min(), df["date"].max(), len(df))
                print(f"    ok  {df['date'].min().date()} → {df['date'].max().date()}  n={len(df)}")
            except Exception as e:
                errors.append(f"{name}: {str(e)[:200]}")

    # 尝试拉取中债国债收益率曲线（bond_china_yield 不支持日期参数，全量接口）
    # 当日缓存：今天已经拉过就跳过，避免每次点击都重新下载
    import datetime as _dt
    yield_path = DATA_DIR / "cgb_yields.csv"
    _skip_yield = (
        (not force)
        and yield_path.exists()
        and _dt.date.fromtimestamp(yield_path.stat().st_mtime) == _dt.date.today()
    )
    if (not force) and _history_covered(yield_path, "bond_30y_etf", date_col=1):
        print("  -- cgb_yields 只用于 30 年国债 ETF 上市前的历史，本地已覆盖拼接日，不再更新", flush=True)
    elif _skip_yield:
        print(f"  >> cgb_yields 今日已更新，跳过（全量接口）", flush=True)
    else:
        print(f"  >> cgb_yields (bond_china_yield，按年增量)", flush=True)
        old = None
        if yield_path.exists() and not force:
            old = pd.read_csv(yield_path)
            # 旧文件不覆盖 2014 年（以前只有 2020 一年）→ 当作没有，全量重拉
            if pd.to_datetime(old.iloc[:, 1]).min().year > CGB_YIELDS_START:
                old = None
        yield_df = fetch_cgb_yields(old)
        if yield_df is not None and not yield_df.empty:
            yield_df.to_csv(yield_path, index=False, encoding="utf-8")
            print(f"    ok  n={len(yield_df)}  {yield_df.iloc[0, 1]} → {yield_df.iloc[-1, 1]}")
        else:
            print(f"    WARN  中债收益率曲线拉取失败，沿用本地 cgb_yields.csv")

    print(f"\n=== 拉取摘要 ===")
    print(f"  成功: {len(ok)}    已最新: {len(up_to_date)}    失败: {len(errors)}")
    if ok:
        for name, (mn, mx, n) in ok.items():
            print(f"    {name}: {mn.date()} → {mx.date()}  ({n} 行)")
    if up_to_date:
        print(f"  已最新（未发起请求）: {', '.join(up_to_date)}")
    if errors:
        print("  失败明细:")
        for e in errors:
            print(f"    {e}")
    return ok, errors, up_to_date


NAV_DETAIL_DIR = DATA_DIR / "nav_detail"


def update_nav_detail(force: bool = False, end: str | None = None):
    """维护 data/nav_detail/{name}.csv：date / unit_nav / acc_nav / daily_chg（官方日增长率%）。

    只供页面展示（与支付宝一致的单位净值和日涨幅），策略回测仍读 data/{name}.csv 的累计净值。
    首次全量（按页拉取，较慢），之后增量。返回 (更新说明, 错误)。
    """
    NAV_DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    end = _last_trading_day(end or pd.Timestamp.today().strftime("%Y%m%d"))
    msgs, errs = [], []
    for name, (kind, sym) in TARGETS.items():
        if kind != "etf_nav":
            continue
        path = NAV_DETAIL_DIR / f"{name}.csv"
        old = pd.read_csv(path, parse_dates=["date"]) if path.exists() and not force else None
        # 增量从「已有最后一天」起拉（含这一天），多出来的这一行用来对口径，见下
        start = DEFAULT_START if old is None or old.empty else old["date"].max().strftime("%Y%m%d")
        if old is not None and not old.empty and old["date"].max() >= pd.Timestamp(end):
            continue
        try:
            df = _fetch_etf_nav_full(sym, start, end)
            if df.empty:
                continue
            df = df.rename(columns={"close": "acc_nav"})[["date", "unit_nav", "acc_nav", "daily_chg"]]
            # 口径闸：接口给的「已有最后一天」必须和本地存的同一个数，否则老数据和新数据不是一个来源。
            # 不能像 fetch_all 那样看首值跳了多少 —— 单位净值碰上份额拆分 / 折算本来就会跳
            # （hs300 2012、gold 2020、us_sp500 2022 都跳过 >15%），按跳幅拦会把真拆分永远卡住。
            # 511360 就是反例：老数据是场内收盘价 114.124，接口那天的净值是 114.1075，一对就露馅。
            if old is not None and not old.empty:
                _d0 = old["date"].max()
                _mine = pd.to_numeric(old.loc[old["date"] == _d0, "unit_nav"], errors="coerce").iloc[-1]
                _api = df.loc[df["date"] == _d0, "unit_nav"]
                # 本地这行本来就是从同一个接口抄下来的，4 位小数应当一模一样，差半个末位就算不一致。
                # 别用相对阈值：511360 折溢价中位才 0.0073%，收盘价冒充净值的日子用 1e-4 也拦不住
                if len(_api) and _mine > 0 and abs(float(_api.iloc[0]) - float(_mine)) > 5e-5:
                    errs.append(f"{name} 净值明细: {_d0:%Y-%m-%d} 本地 {float(_mine):.4f} ≠ 接口 {float(_api.iloc[0]):.4f}，"
                                "老数据口径不一致，已拒绝写入（用 force=True 全量重建）")
                    continue
                df = df[df["date"] > _d0]
                if df.empty:
                    continue
            out = df if old is None or old.empty else pd.concat([old, df], ignore_index=True)
            out = out.drop_duplicates(subset="date", keep="last").sort_values("date")
            out["date"] = pd.to_datetime(out["date"]).dt.strftime("%Y-%m-%d")
            out.to_csv(path, index=False)
            msgs.append(f"{name} 净值明细 +{len(df)} 行")
        except Exception as e:  # noqa: BLE001
            errs.append(f"{name} 净值明细: {str(e)[:120]}")
    return msgs, errs


def check_data_complete() -> bool:
    """检查回测必需的 CSV 是否齐全。"""
    required = ["hs300", "bond_30y_etf",
                "bond_credit", "gold", "nonferr", "us_sp500"]
    missing = [n for n in required if not (DATA_DIR / f"{n}.csv").exists()]
    return len(missing) == 0, missing


# === 场内收盘价（与净值分离，供"基金走势"页看盘用）===
# 净值 CSV（data/{name}.csv）存累计净值 LJJZ，用于回测；这里的收盘价
# CSV（data/price_{name}.csv）存场内 ETF 交易价（open/high/low/close/volume），
# 用于"看股价"，两者口径不同、独立存放，互不污染。
_PRICE_SYMBOLS = {
    "hs300":     "510300",
    "us_sp500":  "513500",
    "bond_30y":  "511130",
    "bond_10y":  "511260",
    "credit":    "511220",
    "bond_short_etf": "511360",
    "gold":      "518850",
    "nonferr":   "159980",
    "ene":       "159981",
    "divlow":    "512890",
}


def _sina_symbol(code: str) -> str:
    """新浪 ETF 代码前缀：5 开头沪市 sh，其余深市 sz。"""
    return ("sh" if str(code).startswith("5") else "sz") + str(code)


def _fetch_etf_price(code: str):
    """拉取场内 ETF 日线（含 OHLC + 成交量），新浪接口。"""
    import akshare as ak
    df = ak.fund_etf_hist_sina(symbol=_sina_symbol(code))
    df["date"] = pd.to_datetime(df["date"])
    cols = ["date", "open", "high", "low", "close", "volume"]
    df = df[[c for c in cols if c in df.columns]]
    for c in ["open", "high", "low", "close"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.sort_values("date").reset_index(drop=True)


def fetch_prices(force: bool = False, end: str | None = None):
    """拉取所有资产的场内收盘价，写入 data/price_{name}.csv（独立于净值）。

    `end`（YYYYMMDD）：只写到这一天为止。盘中调用时传上一交易日 —— 新浪日线在交易时段
    会带着今天这根**没收完的** K 线，增量又只追加 `date > last`，一旦写进去，收盘后也不会
    被覆盖，「收盘价」就永远是上午某个时刻的价（2026-11-26 改成交易日每小时跑时补的闸）。
    """
    ok, errors = {}, []
    cap = pd.Timestamp(end) if end else None
    for name, code in _PRICE_SYMBOLS.items():
        path = DATA_DIR / f"price_{name}.csv"
        if path.exists() and not force:
            # 增量：只补缺失日期
            existing = pd.read_csv(path, parse_dates=["date"])
            last = existing["date"].max()
            try:
                df = _fetch_etf_price(code)
                if cap is not None:
                    df = df[df["date"] <= cap]
                new = df[df["date"] > last]
                if new.empty:
                    continue
                combined = pd.concat([existing, new], ignore_index=True)
                combined = combined.drop_duplicates(subset="date").sort_values("date")
                combined.to_csv(path, index=False)
                ok[name] = len(combined)
            except Exception as e:
                errors.append(f"{name}: {str(e)[:150]}")
        else:
            try:
                df = _fetch_etf_price(code)
                if cap is not None:
                    df = df[df["date"] <= cap]
                df.to_csv(path, index=False)
                ok[name] = len(df)
            except Exception as e:
                errors.append(f"{name}: {str(e)[:150]}")
    return ok, errors


if __name__ == "__main__":
    fetch_all()