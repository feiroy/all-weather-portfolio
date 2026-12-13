"""Test fixtures — synthetic market data for backtest engine tests."""
import numpy as np
import pandas as pd
import pytest

ASSETS_8 = ["hs300", "us_sp500", "credit", "bond_10y", "bond_30y",
            "gold", "nonferr", "ene"]


@pytest.fixture(scope="session")
def synthetic_prices():
    """生成 500 × 9 合成价格数据（含 ene 能化、divlow 红利低波）。

    结构：
    - 多数资产以温和漂移 + 噪声向上
    - hs300: 第 300-370 天 -35% 回撤（触发 HS300 抄底阈值 25%）
    - gold:  第 200-240 天 -22% 回撤（触发 gold dip 阈值 15%）
    - nonferr: 第 100-140 天 -18% 回撤后反弹（测试 trend filter）
    - us_sp500: 第 400-430 天 -12% 小回撤（测试 sp500 trend filter）
    """
    np.random.seed(42)
    n = 500

    params = {
        "hs300":     {"drift": 0.0004, "vol": 0.012},
        "us_sp500":  {"drift": 0.0005, "vol": 0.010},
        "credit":    {"drift": 0.0002, "vol": 0.003},
        "bond_10y":  {"drift": 0.0002, "vol": 0.004},
        "bond_30y":  {"drift": 0.0003, "vol": 0.007},
        "gold":      {"drift": 0.0003, "vol": 0.008},
        "nonferr":   {"drift": 0.0003, "vol": 0.010},
        "ene":       {"drift": 0.0002, "vol": 0.015},
    # divlow 用独立 drift/vol；真实数据里它与 hs300 相关 0.47，合成数据独立生成即可
        "divlow":    {"drift": 0.0004, "vol": 0.011},
    }

    data = {}
    for asset, p in params.items():
        noise = np.random.normal(p["drift"], p["vol"], n)
        price = np.ones(n)
        for i in range(1, n):
            price[i] = price[i-1] * (1 + noise[i])
        data[asset] = price

    dates = pd.date_range("2022-01-01", periods=n, freq="B")
    df = pd.DataFrame(data, index=dates)
    df.index.name = "date"

    # hs300 -35% drawdown (day 300→370)
    _inject_dd(df, "hs300", 300, 370, 0.35)
    # gold -22% drawdown (day 200→240)
    _inject_dd(df, "gold", 200, 240, 0.22)
    # nonferr -18% drawdown then recovery (day 100→140)
    _inject_dd(df, "nonferr", 100, 140, 0.18)
    # us_sp500 -12% (day 400→430)
    _inject_dd(df, "us_sp500", 400, 430, 0.12)

    return df


def _inject_dd(df, col, peak_day, trough_day, depth):
    """Override price with a linear drawdown from peak_day to trough_day."""
    peak = df.iloc[peak_day][col]
    col_idx = df.columns.get_loc(col)
    for i in range(peak_day + 1, trough_day + 1):
        t = (i - peak_day) / (trough_day - peak_day)
        df.iloc[i, col_idx] = peak * (1 - t * depth)


@pytest.fixture(scope="session")
def synthetic_rets(synthetic_prices):
    """Returns DataFrame derived from synthetic prices."""
    return synthetic_prices.pct_change().dropna()


@pytest.fixture(scope="session")
def synthetic_pb_pe(synthetic_prices):
    """Synthetic PB/PE percentile series matching price index."""
    idx = synthetic_prices.index
    n = len(idx)
    np.random.seed(7)
    pb = pd.Series(np.random.uniform(10, 60, n), index=idx, name="pb")
    pe = pd.Series(np.random.uniform(10, 80, n), index=idx, name="pe")
    return pb, pe


@pytest.fixture(scope="session")
def synthetic_pct(synthetic_prices):
    """Pre-computed PB/PE percentiles (simple rank-based)."""
    idx = synthetic_prices.index
    n = len(idx)
    np.random.seed(13)
    pb_pct = pd.Series(np.random.uniform(0, 100, n), index=idx)
    pe_pct = pd.Series(np.random.uniform(0, 100, n), index=idx)
    return pb_pct, pe_pct


def pytest_configure(config):
    """给 pytest 的临时目录换一个自己造的位置。

    当前沙箱的文件系统 shim 对「已存在的目录」做 `mkdir(exist_ok=True)` 会抛 FileExistsError，
    而 pytest 默认的 `/var/folders/.../pytest-of-root` 一旦存在过就再也建不出来 ——
    13 个用例会直接 error，跑全量永远带一片红。用唯一路径绕开，别的机器上等价于默认行为。
    """
    if not getattr(config.option, "basetemp", None):
        import os
        import tempfile
        config.option.basetemp = os.path.join(tempfile.gettempdir(), f"awpytest-{os.getpid()}")

# ---------------------------------------------------------------- 真实账户 fixture
# 仓库里有哪些真实账户是随用户决定的（main 可以被删掉，以后还会新增），
# 测试一律不要硬编码账户 id：用这些 fixture 取「当前存在的账户」，没有就 skip。
# 需要「某类账户」时按字段筛（kind/strategy），不要按 id 猜。


def _account_ids() -> list:
    """仓库里当前存在的全部账户 id（按 index 顺序）。

    注意：tests/ 不在 import 路径上，别的测试文件不能 `from conftest import` 它；
    模块级要用账户 id 的，就地写 `[a["id"] for a in AC.list_accounts()]`。
    """
    from allweather import accounts as AC

    return [a["id"] for a in AC.list_accounts()]


@pytest.fixture(scope="session")
def account_ids():
    """全部真实账户 id；一个都没有时跳过依赖它的用例。"""
    ids = _account_ids()
    if not ids:
        pytest.skip("仓库里没有任何账户数据（data/accounts/*.json）")
    return ids


@pytest.fixture(scope="session")
def any_account(account_ids):
    """任取一个真实账户，返回 (id, 账户 dict)。"""
    from allweather import accounts as AC

    for aid in account_ids:
        a = AC.load(aid)
        if a:
            return aid, a
    pytest.skip("账户文件都读不出来")