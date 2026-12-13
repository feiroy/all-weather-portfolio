"""行情 CSV 的进程内缓存：数据更新后必须失效。

2026-11-24 的真实事故：`allweather/data.py::load_series` 带 `lru_cache`（键只有文件名），
uvicorn 从 11-23 13:45 启动后就再没重读过 CSV。`_live()` 虽然拿 `data_ver()` 判断要不要
重建面板，重建时调的仍是缓存的 `load_series`，于是顶栏一直写「11/20 行情」，而磁盘上的
行情已经是 11-24；页面上「净值 11/24 / 行情 11/20」自相矛盾。

这组测试锁三件事：
1. `clear_caches()` 真的能让 `load_series` 重新读盘；
2. `_live()` 重建面板**之前**会清缓存（只清上层 `_W` 不够，底层 Series 还是旧的）；
3. `_do_update()` 收尾会清缓存（回测等直接调 `load_panel` 的接口也靠这条）。
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "streamlit_app"))


@pytest.fixture()
def data_dir(monkeypatch):
    """指向一个空的数据目录（不用 pytest 的 tmp_path：沙箱里会 FileExistsError）。"""
    from allweather import data as D

    base = Path(tempfile.mkdtemp(prefix="awcache-"))
    monkeypatch.setattr(D, "DATA_DIR", base)
    D.clear_caches()
    yield base
    D.clear_caches()
    shutil.rmtree(base, ignore_errors=True)


def test_clear_caches_makes_load_series_reread(data_dir):
    from allweather import data as D

    p = data_dir / "probe.csv"
    p.write_text("date,close\n2026-11-20,1.0\n", encoding="utf-8")
    assert D.load_series("probe").index[-1] == pd.Timestamp("2026-11-20")

    # 文件变了但不给信号：缓存照旧返回，这正是事故的成因
    p.write_text("date,close\n2026-11-20,1.0\n2026-11-24,1.1\n", encoding="utf-8")
    assert len(D.load_series("probe")) == 1, "lru_cache 命中时应返回旧数据（不是 bug，是需要失效）"

    D.clear_caches()
    s = D.load_series("probe")
    assert len(s) == 2 and s.index[-1] == pd.Timestamp("2026-11-24"), "清缓存后必须重读磁盘"


def test_live_rebuild_clears_caches_first(monkeypatch):
    """`_live()` 判定数据变了一律先清缓存，再建面板。"""
    import api.server as S
    from allweather import data as D

    calls: list[int] = []
    monkeypatch.setattr(D, "clear_caches", lambda: calls.append(1))
    monkeypatch.setattr(D, "load_panel",
                        lambda end=None: pd.DataFrame({"hs300": [1.0]},
                                                      index=[pd.Timestamp("2026-11-24")]))
    monkeypatch.setattr("allweather.pipeline.live_target_weights", lambda k, p: ({}, {}))
    monkeypatch.setattr(S, "_data_ver", lambda *a, **k: 1.0)

    S._W.clear()
    live = S._live()
    assert calls, "重建面板前没清行情缓存 → 常驻进程会永远用启动那天的 Series"
    assert f"{live['panel'].index[-1]:%Y-%m-%d}" == "2026-11-24"


def test_do_update_clears_caches(monkeypatch):
    """更新收尾清缓存：绕过 `_live()`、直接 `load_panel` 的接口（回测等）也靠这条。"""
    import api.server as S
    from allweather import data as D
    from allweather import fees, fetch, holders, macro, quote, tradecal
    from allweather import valuation as V

    calls: list[int] = []
    monkeypatch.setattr(D, "clear_caches", lambda: calls.append(1))
    monkeypatch.setattr(fetch, "fetch_all", lambda **k: (True, [], None))
    monkeypatch.setattr(fetch, "fetch_prices", lambda **k: (True, []))
    monkeypatch.setattr(fetch, "update_nav_detail", lambda **k: (True, []))
    monkeypatch.setattr(V, "update_all", lambda **k: (True, []))
    monkeypatch.setattr(fees, "refresh_purchase_if_stale", lambda **k: None)
    monkeypatch.setattr(fees, "refresh", lambda **k: {})
    monkeypatch.setattr(S, "_refresh_fund_nav", lambda: [])
    monkeypatch.setattr(quote, "save_snapshot", lambda codes: {"missing": []})
    monkeypatch.setattr(holders, "update_market", lambda **k: (True, []))
    monkeypatch.setattr(holders, "update_funds", lambda codes: (True, []))
    monkeypatch.setattr(macro, "update", lambda **k: (True, []))
    # 交易日历也是联网写盘的一步：漏了它，本地日历覆盖不到「今天 + 30 天」时（如 12 月里只到 12-31）
    # 每跑一次测试就真去新浪拉一次、重写 data/trade_cal.csv —— 内容不变但 mtime 变，
    # 跑着的服务所有按数据版本的缓存全部作废（2026-12-13 实测）。这条测试只验「收尾清缓存」，不验拉数据。
    monkeypatch.setattr(tradecal, "refresh", lambda force=False: [])

    S._UPD.update(errors=[], running=True)
    S._do_update()
    assert not S._UPD["errors"], f"桩函数不该报错：{S._UPD['errors']}"
    assert calls, "更新跑完没清行情缓存 → 页面日期不动（顶栏停在旧日期）"


# ---------------------------------------------------------------- 运行态检查（scripts/runtime_check.py）
# 注意：这条**不属于体检**。doctor.py 查账户数字对不对，这条查常驻进程有没有跟上磁盘。
def _rt():
    """按路径导入 scripts/runtime_check.py（它不是包，只能这么拿）。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("aw_runtime_check",
                                                  ROOT / "scripts" / "runtime_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_runtime_flags_stale_process(monkeypatch):
    """服务里 11-20、磁盘 11-24 → 必须红（这就是 11-24 那晚的页面）。"""
    R = _rt()
    monkeypatch.setattr(R, "server_state", lambda port=None, timeout=2.5: {"asof": "2026-11-20", "running": False})
    monkeypatch.setattr(R, "disk_asof", lambda: "2026-11-24")

    rep = R.check()
    c = rep["checks"][-1]
    assert c["level"] == "bad", c
    assert "11-20" in c["title"] and "11-24" in c["title"]
    assert "重启" in c["fix"]
    assert rep["ok"] is False, "落后必须让 check.sh 失败"


def test_runtime_passes_when_process_matches_disk(monkeypatch):
    R = _rt()
    monkeypatch.setattr(R, "server_state", lambda port=None, timeout=2.5: {"asof": "2026-11-24", "running": False})
    monkeypatch.setattr(R, "disk_asof", lambda: "2026-11-24")

    rep = R.check()
    assert rep["checks"][-1]["level"] == "ok"
    assert rep["ok"] is True


def test_runtime_only_warns_when_server_down(monkeypatch):
    """服务没起不该算红（CI / 没开页面的机器上也跑得通）。"""
    R = _rt()
    monkeypatch.setattr(R, "server_state", lambda port=None, timeout=2.5: None)

    rep = R.check()
    assert rep["checks"][-1]["level"] == "warn"
    assert rep["ok"] is True and rep["warn"] == 1


def test_doctor_carries_no_runtime_checks():
    """边界：体检只管账户数字，不许再掺进程/缓存这类代码问题（2026-11-25 用户指出）。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("aw_doctor2", ROOT / "scripts" / "doctor.py")
    doc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(doc)
    for name in ("_add_live_check", "_server_state", "_disk_asof"):
        assert not hasattr(doc, name), f"doctor.py 不该有 {name}（那是 runtime_check 的事）"
