"""页面读价的口径：只读磁盘快照，请求路径上不联网（2026-11-19 用户定）。

用户原话：「拉数据不是更新数据按钮里做吗，为啥在里面的网页里还做呢」。
于是页面侧（`stored` / `spots_now` / `premium_of` / `quote_checks`）全部改为读
`data/quote_snapshot.json`，只有 `save_snapshot` 联网，且只在按钮里调用。

这个文件守住三件事，任何一条被改坏，页面就会重新偷偷联网或价格口径翻车：
1. 读价函数**不发任何请求**（把 `requests.get` 打成必炸，仍然要能返回）；
2. 没有快照时给出 ok=False / 空，不抛异常 —— 页面照常打开，退回净值；
3. 快照写盘后立刻可读，且溢价 = 现价 ÷ 净值 − 1 算对。
"""
from __future__ import annotations

import json

import pytest

import allweather.quote as Q


@pytest.fixture
def store(tmp_path, monkeypatch):
    """把快照文件指到临时目录，并清掉内存缓存（否则上一个用例的 mtime 会串味）。"""
    p = tmp_path / "quote_snapshot.json"
    monkeypatch.setattr(Q, "STORE", p)
    monkeypatch.setattr(Q, "_store", {"mtime": -1.0, "data": {}})
    return p


@pytest.fixture
def offline(monkeypatch):
    """任何形式的联网都直接失败 —— 页面侧不该碰一下。"""
    def boom(*a, **kw):
        raise AssertionError("页面读价不该发网络请求")

    monkeypatch.setattr(Q.requests, "get", boom)
    return boom


def _write(store, spots, navs, at_ts=1_700_000_000.0):
    store.write_text(json.dumps({"at": "2026-11-19 14:30:00", "at_ts": at_ts,
                                 "spots": spots, "navs": navs}, ensure_ascii=False),
                     encoding="utf-8")


def test_no_snapshot_is_empty_not_error(store, offline):
    """从没点过「更新数据」时，页面要能正常打开：给占位，不要抛。"""
    assert Q.stored(["513500"])["513500"]["ok"] is False
    assert Q.spots_now(["513500"]) == {}
    assert Q.premium_of("513500") is None
    assert Q.snapshot_at() == 0.0
    assert Q.snapshot_age() is None


def test_read_path_never_touches_network(store, offline):
    _write(store, {"513500": {"name": "标普500ETF", "price": 2.145, "chg": 0.003, "prev": 2.138}},
           {"513500": {"nav": 2.13, "nav_date": "2026-11-18"}})

    row = Q.stored(["513500"])["513500"]
    assert row["ok"] and row["price"] == 2.145 and row["nav"] == 2.13
    assert row["premium"] == round(2.145 / 2.13 - 1, 5), "溢价 = 现价 ÷ 净值 − 1"
    assert Q.spots_now(["513500"])["513500"]["price"] == 2.145
    assert Q.premium_of("513500")["level_text"]


def test_snapshot_timestamp_is_reported(store, offline):
    import time

    _write(store, {"513500": {"price": 2.1}}, {"513500": {"nav": 2.0}})
    at = Q.snapshot_at()
    assert at > 0
    # age 用 at_ts 算（1_700_000_000 是 2023 年，所以一定很大）
    assert Q.snapshot_age() > 3600
    assert Q.spots_now(["513500"])["513500"]["at"] == at, "页面要能标出这个价是什么时候的"
    assert at < time.time()


def test_save_snapshot_writes_and_is_readable(store, monkeypatch):
    monkeypatch.setattr(Q, "_spots", lambda codes: {c: {"price": 2.2, "chg": 0.01} for c in codes})
    monkeypatch.setattr(Q, "_navs", lambda codes: {c: {"nav": 2.0, "nav_date": "2026-11-18"} for c in codes})

    out = Q.save_snapshot(["513500", "511130"])
    assert out["spots"] == 2 and out["missing"] == []
    assert store.exists(), "快照必须落盘 —— 页面只认这个文件"
    assert not store.with_suffix(".json.tmp").exists(), "临时文件要换掉，不能留在 data/ 里"

    row = Q.spots_now(["513500"])["513500"]
    assert row["price"] == 2.2 and row["nav"] == 2.0
    assert Q.stored(["513500"])["513500"]["premium"] == pytest.approx(0.1)


def test_save_snapshot_reports_missing(store, monkeypatch):
    """取不到的代码要报出来：页面不再联网，漏掉的代码没有任何自动补的机会。"""
    monkeypatch.setattr(Q, "_spots", lambda codes: {"513500": {"price": 2.2}})
    monkeypatch.setattr(Q, "_navs", lambda codes: {c: {"nav": 2.0} for c in codes})

    out = Q.save_snapshot(["513500", "511130"])
    assert out["missing"] == ["511130"]
    assert Q.stored(["511130"])["511130"]["ok"] is False


def test_corrupt_file_is_treated_as_empty(store, offline):
    store.write_text("{半个 json", encoding="utf-8")
    assert Q.spots_now(["513500"]) == {}, "手改坏 / 写了一半的文件不能把页面打 500"


def test_quote_checks_is_offline(store, offline):
    """体检也不再打行情接口（原来它会顺手拉三家）。"""
    from allweather import selfcheck as SC

    _write(store, {"513500": {"price": 2.1}}, {"513500": {"nav": 2.0}})
    acct = {"trades": [{"code": "513500", "shares": 1, "nav": 2.0}], "holdings": {}}
    checks = SC.quote_checks(acct)
    assert checks and all(c["level"] in ("ok", "warn", "bad") for c in checks)
