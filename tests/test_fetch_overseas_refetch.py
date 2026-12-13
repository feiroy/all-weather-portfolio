"""拉数据的三处回归（2026-11-26「检查一下现在拉数据还有啥 bug」排查出来的）。

1. 外盘（伦敦金 / WTI / 标普）北京时间白天拉到的最后一根 K 线没收盘，增量只追加新日期，
   盘中价被永久留下：实测 7/14 起伦敦金 20 天、WTI 24 天与源头差 0.6%~9.7%。
   → 外盘每次回看最近 REFETCH_DAYS 天，以源头覆盖。
2. 指数点位 / 估值历史按「文件今天写过没有」节流：0 点那趟一写，收盘后整天不再拉。
   → 改成按文件里的最后一天判断。
3. 定时线程直接调 _do_update：接口不回包时整条定时线程卡死，之后每个整点都不跑。
   → 子线程 + UPD_TIMEOUT。
"""
from __future__ import annotations

import threading
import time

import pandas as pd
import pytest

from allweather import fetch as F


@pytest.fixture
def tmpdata(monkeypatch):
    import shutil, tempfile
    from pathlib import Path
    d = Path(tempfile.mkdtemp(prefix="awfetch-"))
    monkeypatch.setattr(F, "DATA_DIR", d)
    monkeypatch.setattr(F, "TARGETS", {"london_gold": ("foreign_fut", "XAU"), "hs300": ("etf_nav", "510300")})
    monkeypatch.setattr(F, "HISTORY_ONLY", {})
    # 只对 cgb_yields 那个分支说「已覆盖」，测试里不联网（否则会真去打中债网，等 4 分钟）
    monkeypatch.setattr(F, "_history_covered", lambda path, *a, **k: "cgb_yields" in str(path))
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _src(dates, closes):
    return pd.DataFrame({"date": pd.to_datetime(dates), "close": closes})


def test_overseas_last_bar_is_overwritten(tmpdata, monkeypatch):
    """本地 11/24 存的是盘中价 3626.82，源头收盘 3555.83 —— 下一次拉必须覆盖掉。"""
    pd.DataFrame({"date": ["2026-11-20", "2026-11-23", "2026-11-24"],
                  "close": [3559.42, 3613.29, 3626.82]}).to_csv(tmpdata / "london_gold.csv", index=False)
    pd.DataFrame({"date": ["2026-11-24"], "close": [4.0]}).to_csv(tmpdata / "hs300.csv", index=False)
    calls = []

    def fake(name, kind, sym, start, end):
        calls.append((name, start))
        if name == "london_gold":
            return _src(["2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25"], [3534.64, 3635.23, 3555.83, 3504.44])
        return _src([], [])
    monkeypatch.setattr(F, "fetch_one", fake)
    F.fetch_all(force=False, end="20261125")
    out = pd.read_csv(tmpdata / "london_gold.csv", parse_dates=["date"]).set_index("date")["close"]
    assert out[pd.Timestamp("2026-11-24")] == pytest.approx(3555.83), "盘中价要被收盘价覆盖"
    assert out[pd.Timestamp("2026-11-20")] == pytest.approx(3534.64)
    assert out[pd.Timestamp("2026-11-25")] == pytest.approx(3504.44)
    assert out.index.is_unique
    lg_start = [s for n, s in calls if n == "london_gold"][0]
    assert lg_start < "20261125", f"外盘要回看最近几天重拉，不能只从 11/25 起（实际 {lg_start}）"


def test_domestic_still_incremental(tmpdata, monkeypatch):
    """境内序列照旧：只从已有最后一天的下一天起拉，不回看。"""
    pd.DataFrame({"date": ["2026-11-24"], "close": [3600.0]}).to_csv(tmpdata / "london_gold.csv", index=False)
    pd.DataFrame({"date": ["2026-11-20", "2026-11-24"], "close": [4.0, 4.1]}).to_csv(tmpdata / "hs300.csv", index=False)
    calls = []
    monkeypatch.setattr(F, "fetch_one", lambda n, k, s, start, end: (calls.append((n, start)), _src([], []))[1])
    F.fetch_all(force=False, end="20261125")
    assert ("hs300", "20261125") in calls


def test_auto_run_survives_hung_update(monkeypatch, tmp_path):
    """_do_update 卡死时，定时线程要能放弃这一趟、标记失败并返回。"""
    import api.server as S
    monkeypatch.setattr(S, "AUTO_LOG", tmp_path / "auto_update.json")
    monkeypatch.setattr(S, "AUTO_HIST", tmp_path / "auto_update.log")   # 别往真实 data/auto_update.log 追加
    monkeypatch.setattr(S, "UPD_TIMEOUT", 1)
    monkeypatch.setattr(S, "_nav_gap", lambda now=None: [])
    ev = threading.Event()
    monkeypatch.setattr(S, "_do_update", lambda: ev.wait(10))
    S._UPD["running"] = False
    t0 = time.time()
    S._auto_run(pd.Timestamp("2026-11-26 21:00"))
    ev.set()
    assert time.time() - t0 < 5, "不能跟着卡住"
    import json
    rec = json.loads((tmp_path / "auto_update.json").read_text(encoding="utf-8"))
    assert rec["state"] == "failed" and "没结束" in rec["errors"][0]
    assert S._UPD["running"] is False, "要复位，下个整点才能跑"


def test_index_price_throttle_by_last_day(monkeypatch, tmp_path):
    """指数点位：文件今天写过但最后一天是昨天 → 收盘后仍要拉。"""
    from allweather import valuation as V
    monkeypatch.setattr(V, "PRICE_DIR", tmp_path)
    monkeypatch.setattr(V, "_want_close_day", lambda: pd.Timestamp("2026-11-26"))
    pd.DataFrame({"date": ["2026-11-25"], "close": [1.0]}).to_csv(tmp_path / "A.csv", index=False)   # mtime=今天
    pd.DataFrame({"date": ["2026-11-26"], "close": [1.0]}).to_csv(tmp_path / "B.csv", index=False)
    pulled = []

    def fake(code):
        pulled.append(code)
        return pd.DataFrame({"date": pd.to_datetime(["2026-11-25", "2026-11-26", "2026-11-27"]), "close": [1, 2, 3]})
    monkeypatch.setattr(V, "_fetch_index_price", fake)
    V.update_index_prices(["A", "B"], workers=1)
    assert pulled == ["A"], "B 已到 11/26 不该拉；A 停在 11/25 要拉"
    last = pd.read_csv(tmp_path / "A.csv")["date"].max()
    assert last == "2026-11-26", "盘中那根（11/27）不许写进去"


def test_monday_night_one_trading_day_behind_uses_short_grace(monkeypatch):
    """周一 22:00：缓存到上周五、21:00 那趟刚写过文件（59 分钟前）——必须判落后去拉。

    日历差 3 天曾落进 1 小时宽限，22 / 23 点两趟都被跳过。
    """
    import os, shutil, tempfile
    from pathlib import Path
    import fund_lookup as FL
    d = Path(tempfile.mkdtemp(prefix="awgrace-"))
    try:
        monkeypatch.setattr(FL, "NAV_DIR", d)
        monkeypatch.setattr(FL, "nav_target", lambda code, now=None: pd.Timestamp("2026-11-30"))   # 周一
        p = d / "000090.csv"
        pd.DataFrame({"date": pd.bdate_range("2026-11-02", "2026-11-27"), "nav": 1.0, "chg": 0.0}).to_csv(p, index=False)
        t = time.time() - 59 * 60
        os.utime(p, (t, t))
        assert FL.is_stale("000090") is True
    finally:
        shutil.rmtree(d, ignore_errors=True)

