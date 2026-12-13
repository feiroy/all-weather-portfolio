"""基金检索的「检索池」（allweather/fund_watch.py + 更新流程接线）。

守四件事：
1. 池子本身：去重、**查过的全部保留不淘汰**、连续失败到上限就不再自动试、同一天不重复写盘；
2. 进池子：打开基金详情就记（本地没缓存、返回 404 的也记 —— 下次更新就会拉下来）；
3. 拉取：只在「更新数据」→ `_refresh_fund_nav` 里，账户 + 池子一起补，同一只不重复拉；
4. 边界：池子**不参与** `_nav_gap` 的成败判定，缺几只只在 `_watch_note` 里展示；
   页面请求不联网、不起后台线程（另由 tests/test_pages_offline.py 守）。
"""
import sys
import types

import pandas as pd
import pytest

import api.server as S
from allweather import fund_watch as FW


@pytest.fixture()
def watch(tmp_path, monkeypatch):
    monkeypatch.setattr(FW, "PATH", tmp_path / "fund_watch.json")
    return FW


def test_touch_dedup_and_no_rewrite_same_day(watch):
    watch.touch("511220", "城投债ETF")
    mtime = watch.PATH.stat().st_mtime_ns
    watch.touch("511220")                      # 同一天重复打开：不重写文件
    rows = watch.load()
    assert len(rows) == 1 and rows[0]["code"] == "511220" and rows[0]["name"] == "城投债ETF"
    assert watch.PATH.stat().st_mtime_ns == mtime


def test_touch_rejects_bad_code(watch):
    watch.touch("abc")
    watch.touch("12345")
    assert watch.load() == []


def test_all_looked_up_codes_are_kept(watch):
    """用户 2026-12-13：「只要是查过的，就加入到自动更新的列表里」—— 不按数量淘汰。"""
    for i in range(120):
        watch.touch(f"{100000 + i}")
    codes = watch.codes()
    assert len(codes) == 120
    assert codes[0] == "100119", "最近打开的在最前"


def test_failed_codes_drop_out_until_reset(watch):
    watch.touch("000090")
    for _ in range(watch.MAX_FAIL):
        watch.mark("000090", False, "拉不到")
    assert watch.codes() == [], "连续失败到上限后不再自动重试"
    assert watch.codes(include_failed=True) == ["000090"], "记录本身保留（排查/手动看还在）"
    watch.mark("000090", True)
    assert watch.codes() == ["000090"], "成功一次就恢复"


def test_legacy_file_with_want_key_still_reads(watch):
    """撤回的「待补队列」在旧文件里留了 want 字段：读得出 codes，下次写盘自然去掉。"""
    watch.PATH.write_text('{"codes":[{"code":"050025"}],"want":["050025"]}', encoding="utf-8")
    assert watch.codes() == ["050025"]
    watch.mark("050025", True)
    assert "want" not in watch.PATH.read_text(encoding="utf-8")


class _FakeFL(types.ModuleType):
    def __init__(self, calls, cache=None):
        super().__init__("fund_lookup")
        self.calls = calls
        self.cache = cache or {}

    def ensure_fresh(self, code):
        self.calls.append(code)
        return (code != "999999"), ("" if code != "999999" else "拉不到")

    def load_cached(self, code):
        day = self.cache.get(code)
        return None if day is None else pd.DataFrame({"nav": [1.0]}, index=[pd.Timestamp(day)])

    def nav_target(self, code, now=None):
        return pd.Timestamp("2026-12-11")


def _install_fake_fl(monkeypatch, calls, cache=None):
    mod = _FakeFL(calls, cache)
    monkeypatch.setitem(sys.modules, "fund_lookup", mod)
    return mod


def test_refresh_includes_watch_codes_without_duplicating_account(watch, monkeypatch):
    watch.touch("999999")            # 只在检索里查过（拉不到）
    watch.touch("000001")            # 查过，同时也在账户里
    calls = []
    _install_fake_fl(monkeypatch, calls, {"000001": "2026-12-11"})
    monkeypatch.setattr(S, "_fund_codes", lambda: ["000001"])
    monkeypatch.setattr(S.HG, "nav_detail_series", lambda code: None)
    monkeypatch.setattr(S, "_UPD", dict(S._UPD))

    errs = S._refresh_fund_nav()
    assert sorted(calls) == ["000001", "999999"], "账户 + 池子各拉一次，同一只不重复"
    assert errs == [], "池子里失败不能算更新失败"
    assert S._UPD["watch"] == "检索池 2 只，缺 1 只（999999）"
    assert {r["code"]: r["fail"] for r in watch.load()}["999999"] == 1


def test_refresh_skips_codes_with_nav_detail(watch, monkeypatch):
    """策略 ETF 走 `nav_detail`（页面也读它），不再多拉一份 fund_lookup。"""
    watch.touch("511220")
    calls = []
    _install_fake_fl(monkeypatch, calls)
    monkeypatch.setattr(S, "_fund_codes", lambda: [])
    monkeypatch.setattr(S.HG, "nav_detail_series", lambda code: pd.Series([1.0]))
    monkeypatch.setattr(S, "_UPD", dict(S._UPD))
    S._refresh_fund_nav()
    assert calls == []


def test_watch_note_counts_by_date_not_fail_count(watch, monkeypatch):
    """「拉成功但净值还是旧的」fail 计数不会涨，汇总必须按日期数，不能只看 fail。"""
    for c in ("000002", "000003", "000004"):
        watch.touch(c)
    for _ in range(watch.MAX_FAIL):
        watch.mark("000004", False, "清盘")
    _install_fake_fl(monkeypatch, [], {"000002": "2026-12-11", "000003": "2026-12-01"})
    monkeypatch.setattr(S.HG, "nav_detail_series", lambda code: None)
    note = S._watch_note()
    assert note.startswith("检索池 3 只，缺 1 只（000003）")
    assert "1 只连续拉不到、已停止自动拉（000004）" in note


def test_nav_gap_ignores_watch_list(watch, monkeypatch):
    """成败判据只看账户；池子里缺几只不影响 ok / incomplete。"""
    watch.touch("999999")
    _install_fake_fl(monkeypatch, [], {})            # 999999 本地没有 → 若进判据必算缺
    monkeypatch.setattr(S, "_fund_codes", lambda: [])
    monkeypatch.setattr(S.HG, "nav_detail_series", lambda code: None)
    assert S._nav_gap() == []


def test_fund_detail_uses_shared_nav_series(watch, monkeypatch):
    """检索页净值必须和持仓页同源（`holdings.nav_series`），不再自己读 fund_lookup。"""
    s = pd.Series([10.0, 10.43, 10.4358],
                  index=pd.to_datetime(["2026-12-09", "2026-12-10", "2026-12-11"]))
    monkeypatch.setattr(S.HG, "nav_series", lambda code: s)
    monkeypatch.setattr(S.HG, "nav_freshness", lambda code: ("2026-12-11", False))

    body, status = S._fund_detail("511220", False)
    assert status == 200
    assert body["values"] == [10.0, 10.43, 10.4358]
    assert body["nav_last"] == "2026-12-11"
    assert body["stale"] is False
    assert len(body["ind"]["ma20"]) == 3, "指标仍按同一份序列算"


def test_fund_detail_stale_does_not_pull(watch, monkeypatch):
    """落后时页面请求只报状态、只记进池子，**不联网**（fresh=0 时 ensure_fresh 一次都不能调）。"""
    s = pd.Series([1.0, 1.1], index=pd.to_datetime(["2026-12-01", "2026-12-02"]))
    monkeypatch.setattr(S.HG, "nav_series", lambda code: s)
    monkeypatch.setattr(S.HG, "nav_freshness", lambda code: ("2026-12-02", True))
    calls = []
    monkeypatch.setattr(S.FL, "ensure_fresh", lambda code: calls.append(code) or (True, ""))
    body, status = S._fund_detail("050025", False)
    assert status == 200 and body["stale"] is True
    assert calls == [], "页面请求里联网了"
    assert "want" not in body
    assert watch.codes() == ["050025"], "落后的也进池子，下次更新会补"


def test_fund_detail_records_never_cached_code(watch, monkeypatch):
    """本地一条净值都没有（404）的也要进池子 —— 否则第一次查的基金永远不会被更新拉。"""
    monkeypatch.setattr(S.HG, "nav_series", lambda code: pd.Series(dtype=float))
    body, status = S._fund_detail("008163", False)
    assert status == 404
    assert watch.codes() == ["008163"]


def test_seed_backfills_and_keeps_existing(watch):
    """回填只补缺的；已有记录的时间（真实打开时间）不能被 mtime 覆盖。"""
    watch.touch("511220")
    added = watch.seed([{"code": "000001", "last": "2026-11-18 10:04"},
                        {"code": "511220", "last": "2020-01-01"},
                        {"code": "abc", "last": "2026-11-18"}])
    assert added == 1, "只补合法且不在名单里的"
    rows = {r["code"]: r for r in watch.load()}
    assert rows["000001"]["last"] == "2026-11-18 10:04"
    assert rows["511220"]["last"] != "2020-01-01"
    assert list(rows)[0] == "511220", "最近访问在前（今天的那只）"
