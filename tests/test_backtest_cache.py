"""回测页「我的策略」提速（2026-12-13 用户：保存一条策略后整页 6 条全部重算、要等 5.8 秒）。

三件事各守一条：
1. include_builtins=False 只算自定义那一条，结果与带内置三条时逐位一致 —— 提速不能改数；
2. 回测结果按 (请求参数, 数据版本) 缓存：同参数第二次直接命中，数据换代必须重算，出错不缓存；
   版本号不含策略库 —— 保存一条策略不连带作废其余几条（见 test_dataversion 的 skip 用例）；
3. 两个回测接口的计算在工作线程里跑，「我的操作日」（依赖账户交易，不在 data_ver 里）不缓存。
"""
import asyncio
import json

import pytest

from allweather.custom_backtest import custom_compare

FUNDS = [{"key": "hs300", "weight": 30}, {"key": "credit", "weight": 50}, {"key": "gold", "weight": 20}]
KW = dict(start="2020-01-01", name="缓存验证", method="inverse_vol", funds=FUNDS, trend_map={"gold": 75})
BUILTINS = ("V3-B 保守增强", "V3-B 风险平价", "V3c 多元")


# ---------------------------------------------------------------- 1. 不带内置三条，自定义结果不变
def test_without_builtins_custom_identical():
    full = custom_compare(**KW)
    solo = custom_compare(**KW, include_builtins=False)

    assert set(full["curves"]) == {*BUILTINS, "缓存验证"}
    assert set(solo["curves"]) == {"缓存验证"}, "关掉内置后不该再有内置三条曲线"
    assert [r["name"] for r in solo["rows"]] == ["缓存验证"]

    row_f = next(r for r in full["rows"] if r["name"] == "缓存验证")
    assert solo["rows"][0] == row_f, "自定义那一行必须逐位一致"
    assert solo["curves"]["缓存验证"] == full["curves"]["缓存验证"], "自定义曲线必须逐点一致"
    for k in ("label", "weights", "funds", "start_actual", "start_reason", "warmup_days", "bucket_info"):
        assert solo[k] == full[k], k


def test_default_still_includes_builtins():
    """不传参数保持旧行为：别的调用方（脚本 / 旧前端）照样拿到内置三条。"""
    d = custom_compare(**KW)
    assert all(n in d["curves"] for n in BUILTINS)


# ---------------------------------------------------------------- 2. 缓存：命中 / 数据换代 / 出错
@pytest.fixture()
def S(monkeypatch):
    from api import server as srv
    ver = {"v": 1.0}
    monkeypatch.setattr(srv, "_bt_ver", lambda: ver["v"])
    monkeypatch.setattr(srv, "_BT_CACHE", {"ver": None, "d": {}})
    srv._ver = ver
    return srv


def test_cache_hit_skips_recompute(S):
    calls = []

    def fn():
        calls.append(1)
        return {"x": len(calls)}

    assert S._bt_cached("k", fn) == {"x": 1}
    assert S._bt_cached("k", fn) == {"x": 1}
    assert len(calls) == 1, "同参数同数据版本第二次必须命中缓存"
    S._bt_cached("k2", fn)
    assert len(calls) == 2, "参数不同（改了某条策略）只重算那一条"


def test_data_version_change_invalidates(S):
    calls = []
    fn = lambda: calls.append(1) or len(calls)   # noqa: E731
    S._bt_cached("k", fn)
    S._ver["v"] = 2.0                            # 行情 / 净值 / 策略库任一文件更新
    assert S._bt_cached("k", fn) == 2 and len(calls) == 2, "数据换代后不能再给旧结果"


def test_errors_are_not_cached(S):
    n = {"c": 0}

    def bad():
        n["c"] += 1
        raise ValueError("缺数据")

    for _ in range(2):
        with pytest.raises(ValueError):
            S._bt_cached("bad", bad)
    assert n["c"] == 2


def test_cache_is_bounded(S):
    for i in range(S._BT_MAX + 10):
        S._bt_cached(("k", i), lambda i=i: i)
    assert len(S._BT_CACHE["d"]) == S._BT_MAX


# ---------------------------------------------------------------- 3. 接口
class _Post:
    def __init__(self, body):
        self._b = body

    async def json(self):
        return self._b


class _Get:
    def __init__(self, q):
        self.query_params = q


def test_custom_endpoint_builtins_false_and_cached(S):
    body = {**KW, "funds": FUNDS, "builtins": False}
    r1 = json.loads(asyncio.run(S.custom_backtest(_Post(body))).body)
    assert set(r1["curves"]) == {"缓存验证"}
    assert len(S._BT_CACHE["d"]) == 1
    r2 = json.loads(asyncio.run(S.custom_backtest(_Post(dict(body)))).body)
    assert r1 == r2 and len(S._BT_CACHE["d"]) == 1, "同一请求体第二次命中同一份缓存"
    # 不传 builtins：兼容旧行为，且和 builtins:false 是两个不同的缓存键
    r3 = json.loads(asyncio.run(S.custom_backtest(_Post({**KW, "funds": FUNDS}))).body)
    assert all(n in r3["curves"] for n in BUILTINS) and len(S._BT_CACHE["d"]) == 2


def test_custom_endpoint_error_is_400_not_cached(S):
    r = asyncio.run(S.custom_backtest(_Post({"funds": [], "builtins": False})))
    assert r.status_code == 400 and "error" in json.loads(r.body)
    assert not S._BT_CACHE["d"]


def test_builtin_endpoint_cached_but_mine_not(S, monkeypatch):
    q = {"start": "2020-01-01", "cadence": "monthly"}
    a = json.loads(asyncio.run(S.backtest(_Get(q))).body)
    assert {r["name"] for r in a["rows"]} >= set(BUILTINS)
    assert ("builtin", "2020-01-01", "monthly") in S._BT_CACHE["d"]

    # 「我的操作日」依赖账户交易记录（不在 data_ver 里），每次都要现算
    calls = []
    real = S._backtest_payload
    monkeypatch.setattr(S, "_backtest_payload", lambda *x: calls.append(x) or real(*x))
    for _ in range(2):
        asyncio.run(S.backtest(_Get({"start": "2020-01-01", "cadence": "mine", "acct": "__无此账户__"})))
    assert len(calls) == 2
    assert not any(k[0] == "builtin" and k[2] == "mine" for k in S._BT_CACHE["d"] if isinstance(k, tuple))
