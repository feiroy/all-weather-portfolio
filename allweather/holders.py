"""持有人结构（机构 / 个人 / 总份额），半年报口径，两套：

- **全市场**：天天基金「持有人结构」榜（akshare `fund_hold_structure_em`），一个报告期一行。
- **单只基金**：天天基金 F10 的 `cyrjg` 表（`FundArchivesDatas.aspx?type=cyrjg`），按代码抓。
  用户 2026-11-21：「是各个基金的，不是整体的」，所以持仓的每只基金各一条曲线。

两套表口径一致：每个报告期（6/30、12/31）给定机构 / 个人 / 内部持有比例和期末总份额，
三条曲线都由比例 × 总份额算出来，不再单独存：

    机构份额 = 总份额 × 机构比例
    个人份额 = 总份额 × 个人比例

比例是披露值，**加起来不等于 100%**（内部持有单独列、港股通/QDII 有尾差），
所以两个比例各自画，不拿 100 减去对方。

**只在这里联网**：`update_market()` / `update_funds()` 由「更新数据」按钮调；页面走
`load_market()` / `load_funds()`，只读 CSV。报告期半年一更，所以按「最新一期抓没抓过」
判断要不要再抓（`_expected_period`），不按天数——否则一个月才抓一次，新披露要等很久。
"""
from __future__ import annotations

import io
import re
import time

import pandas as pd

from .config import DATA_DIR

HOLD_DIR = DATA_DIR / "holders"
MARKET_CSV = HOLD_DIR / "market.csv"
FUND_CSV = HOLD_DIR / "funds.csv"

COLS = ["日期", "基金家数", "机构比例", "个人比例", "内部比例", "总份额", "机构份额", "个人份额"]
FUND_COLS = ["代码", "名称", "日期", "机构比例", "个人比例", "内部比例", "总份额", "机构份额", "个人份额"]
STALE_DAYS = 30          # 全市场表：报告期半年一更，一个月抓一次足够；接口挂了也不会天天拖慢更新
REPORT_GRACE = 100       # 报告期结束后多少天算「该披露了」：半年报 60 天、年报 90 天，再留点余量
F10_URL = "https://fundf10.eastmoney.com/FundArchivesDatas.aspx"
HTTP_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://fundf10.eastmoney.com/"}


def _norm(df: pd.DataFrame) -> pd.DataFrame:
    """akshare 的原始表 → 本项目的列名与单位（比例给百分数，份额给亿份）。"""
    out = pd.DataFrame({
        "日期": pd.to_datetime(df["截止日期"]).dt.strftime("%Y-%m-%d"),
        "基金家数": pd.to_numeric(df["基金家数"], errors="coerce"),
        # 上游列名就是「比列」（错别字），按位置取更稳
        "机构比例": pd.to_numeric(df.iloc[:, 3], errors="coerce"),
        "个人比例": pd.to_numeric(df.iloc[:, 4], errors="coerce"),
        "内部比例": pd.to_numeric(df.iloc[:, 5], errors="coerce"),
        # 总份额可能带千分位逗号（akshare 有的版本不洗），这里自己洗一遍
        "总份额": pd.to_numeric(df.iloc[:, 6].astype(str).str.replace(",", "", regex=False),
                            errors="coerce"),
    })
    out = out.dropna(subset=["日期", "总份额"]).drop_duplicates(subset=["日期"], keep="last")
    out = out.sort_values("日期").reset_index(drop=True)
    out["机构份额"] = (out["总份额"] * out["机构比例"] / 100).round(2)
    out["个人份额"] = (out["总份额"] * out["个人比例"] / 100).round(2)
    return out[COLS]


def update_market(force: bool = False) -> tuple[list[str], list[str]]:
    """抓一次全市场持有人结构并落盘。返回 (说明, 错误)，与其它 update_* 同签名。

    份额单位沿用上游的「亿份」（33 万 ≈ 33 万亿份），页面上再换算成万亿显示。
    """
    if not force and MARKET_CSV.exists() and (time.time() - MARKET_CSV.stat().st_mtime) < STALE_DAYS * 86400:
        return [], []
    try:
        import akshare as ak
        df = _norm(ak.fund_hold_structure_em())
    except Exception as e:  # noqa: BLE001  抓不到就保留旧文件，不影响其它更新
        return [], [f"持有人结构没更新上：{str(e)[:120]}（页面沿用上一次的数据）"]
    if df.empty:
        return [], ["持有人结构抓回来是空的（接口改了？页面沿用上一次的数据）"]
    HOLD_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(MARKET_CSV, index=False, encoding="utf-8-sig")
    latest = df.iloc[-1]
    return [f"持有人结构：{latest['日期']}，总份额 {latest['总份额'] / 1e4:,.2f} 万亿份"], []


def load_market() -> pd.DataFrame:
    """读本地 CSV（不联网）；没有文件返回空表。"""
    if not MARKET_CSV.exists():
        return pd.DataFrame(columns=COLS)
    df = pd.read_csv(MARKET_CSV, dtype={"日期": str})
    for c in ("基金家数", "机构比例", "个人比例", "内部比例", "总份额", "机构份额", "个人份额"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.sort_values("日期").reset_index(drop=True)


# ------------------------------------------------------------------ 单只基金（F10 cyrjg）
def expected_period(today: pd.Timestamp | None = None) -> str:
    """最近一个「该披露了」的报告期末（6/30 或 12/31）。

    半年报在期末后 60 天内、年报 90 天内出，这里按 100 天宽限：期末过后 100 天才认为
    新一期应该有了。用来判断某只基金要不要重抓——比按天数节流准，新披露当天就能拿到。
    """
    d = pd.Timestamp(today) if today is not None else pd.Timestamp.today()
    cands = []
    for y in (d.year, d.year - 1):
        cands += [pd.Timestamp(f"{y}-06-30"), pd.Timestamp(f"{y}-12-31")]
    ok = [c for c in cands if (d - c).days >= REPORT_GRACE]
    return (max(ok) if ok else min(cands)).strftime("%Y-%m-%d")


def _num(s: pd.Series) -> pd.Series:
    """「12.20%」「1,234.5」→ 数字。"""
    return pd.to_numeric(s.astype(str).str.replace("%", "", regex=False)
                         .str.replace(",", "", regex=False).str.strip(), errors="coerce")


def _parse_f10(text: str) -> pd.DataFrame:
    """F10 `cyrjg` 的返回文本 → FUND_COLS 里除代码/名称外的列。

    返回 `var apidata={ content:"<table>…</table>", …}`，先把 content 抠出来再解表；
    列按位置取（「公告日期 / 机构 / 个人 / 内部 / 总份额（亿份）」）。空表返回空 DataFrame。
    """
    m = re.search(r'content:"(.*?)",\s*(?:arryear|record|pages)', text, re.S) \
        or re.search(r'content:"(.*?)",', text, re.S)
    empty = pd.DataFrame(columns=FUND_COLS[2:])
    if not m or "<table" not in m.group(1):
        return empty
    try:
        raw = pd.read_html(io.StringIO(m.group(1).replace('\\"', '"')))[0]
    except ValueError:      # 只有表头（新基金还没披露过）
        return empty
    if raw.shape[1] < 5:
        return empty
    out = pd.DataFrame({
        "日期": pd.to_datetime(raw.iloc[:, 0], errors="coerce").dt.strftime("%Y-%m-%d"),
        "机构比例": _num(raw.iloc[:, 1]),
        "个人比例": _num(raw.iloc[:, 2]),
        "内部比例": _num(raw.iloc[:, 3]),
        "总份额": _num(raw.iloc[:, 4]),
    })
    out = out.dropna(subset=["日期", "总份额"]).drop_duplicates(subset=["日期"], keep="last")
    # F10 的第一行常是「基金成立 / 上市日」的初始披露（如 2019-12-17），不是报告期；
    # 留着会让多只基金共用一条时间轴时错位，只保留半年报 / 年报的 6-30、12-31
    out = out[out["日期"].str[5:].isin(["06-30", "12-31"])]
    out = out.sort_values("日期").reset_index(drop=True)
    out["机构份额"] = (out["总份额"] * out["机构比例"] / 100).round(4)
    out["个人份额"] = (out["总份额"] * out["个人比例"] / 100).round(4)
    return out


def _fetch_one(code: str) -> pd.DataFrame:
    """抓一只基金的持有人结构表（F10 cyrjg）。"""
    import requests

    r = requests.get(F10_URL, params={"type": "cyrjg", "code": code, "rt": "0.1"},
                     headers=HTTP_HEADERS, timeout=20)
    r.raise_for_status()
    return _parse_f10(r.text)


def update_funds(funds: list[tuple[str, str]], force: bool = False) -> tuple[list[str], list[str]]:
    """抓持仓基金的持有人结构，按 (代码, 日期) 合并进 `data/holders/funds.csv`。

    `funds` 是 [(代码, 名称)]，由调用方从账户 / 策略里收集。已经抓到最新报告期的基金跳过，
    所以日常点「更新数据」只在新披露后才会真联网。单只失败只记一条，不影响其它基金。
    """
    if not funds:
        return [], []
    old = load_funds()
    exp = expected_period()
    have = {} if old.empty else old.groupby("代码")["日期"].max().to_dict()
    todo: list[tuple[str, str]] = []
    for code, name in funds:
        if code and (force or str(have.get(code) or "") < exp):
            todo.append((code, name))
    if not todo:
        return [], []
    frames, errs = [], []
    for code, name in todo:
        try:
            df = _fetch_one(code)
        except Exception as e:  # noqa: BLE001  一只失败不影响其它
            errs.append(f"{code} 持有人结构没抓到：{str(e)[:60]}")
            continue
        if df.empty:
            errs.append(f"{code} 还没有持有人结构披露")
            continue
        df.insert(0, "名称", name)
        df.insert(0, "代码", code)
        frames.append(df[FUND_COLS])
        time.sleep(0.3)      # 十几只连着打，留点间隔，别被 F10 限流
    if not frames:
        return [], errs[:4]
    new = pd.concat([old] + frames) if not old.empty else pd.concat(frames)
    new = (new.drop_duplicates(subset=["代码", "日期"], keep="last")
              .sort_values(["代码", "日期"]).reset_index(drop=True))
    HOLD_DIR.mkdir(parents=True, exist_ok=True)
    # 名称以最新一次传入的为准（基金改过名时不会新旧两行并存）
    names = {c: n for c, n in funds if c}
    new["名称"] = new["代码"].map(lambda c: names.get(c, "")).fillna(new["名称"])
    new[FUND_COLS].to_csv(FUND_CSV, index=False, encoding="utf-8-sig")
    return [f"基金持有人结构：{len(frames)} 只（{exp} 期）"], errs[:4]


def load_funds() -> pd.DataFrame:
    """读本地单基金表（不联网）；没有文件返回空表。"""
    if not FUND_CSV.exists():
        return pd.DataFrame(columns=FUND_COLS)
    df = pd.read_csv(FUND_CSV, dtype={"代码": str, "日期": str})
    for c in ("机构比例", "个人比例", "内部比例", "总份额", "机构份额", "个人份额"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.sort_values(["代码", "日期"]).reset_index(drop=True)
