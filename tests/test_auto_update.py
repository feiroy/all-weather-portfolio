"""自动更新：整点跑一次，按「有没有拿到该有的净值」定成败（2026-11-26 用户定稿）。

用户的原话：「把这个更新数据方式还按原来的在 h5 网页里，小时级更新，并且没拉到今天的数据，
就不算拉成功，下次拉取接着拉」。

所以这里要守住四件事：

1. 定时归服务自己（`_auto_loop` 守护线程），不依赖任何系统级定时；
2. **每个整点都能跑**，不像原来「一天跑一次就收工」—— 21 点那趟没拿到的，22 点接着拉；
3. 同一个小时不重复跑（否则 60 秒一次会把接口打爆）；
4. 成败**只看缺口**，不看 `_do_update` 有没有报错：`fetch_fund` 拿到昨天的数据也返回
   True，2026-11-25 三只「天天待公布」就是被这个 True 骗过去的。
"""
from __future__ import annotations

import json

import pandas as pd
import pytest


def _server():
    import api.server as S
    return S


@pytest.fixture
def fresh_log(tmp_path, monkeypatch):
    """把状态文件和历史日志都指到临时目录，别污染真实 data/auto_update.json / auto_update.log。

    原来只隔离了 AUTO_LOG，AUTO_HIST 漏了：每跑一次测试就往真实 data/auto_update.log
    追加几条 2026-11-26 的假记录（2026-12-13 全量测试前后比对 data/ mtime 查出）。
    """
    S = _server()
    monkeypatch.setattr(S, "AUTO_LOG", tmp_path / "auto_update.json")
    monkeypatch.setattr(S, "AUTO_HIST", tmp_path / "auto_update.log")
    monkeypatch.setattr(S, "AUTO_HOURS", "0-23")
    monkeypatch.setattr(S, "_nav_gap", lambda now=None: [])     # 默认「净值已齐」
    # 交易日历钉死：只有周末 + 2026-10-01~10-07 国庆休市（不依赖本机 data/trade_cal.csv）
    from allweather import tradecal as TC
    holiday = {pd.Timestamp(f"2026-10-0{i}") for i in range(1, 8)}
    monkeypatch.setattr(TC, "is_trading_day",
                        lambda d: pd.Timestamp(d).normalize() not in holiday and pd.Timestamp(d).weekday() < 5)
    return S, tmp_path / "auto_update.json"


# ---------------------------------------------------------------- 时间点
def test_hours_parsing(fresh_log, monkeypatch):
    S, _ = fresh_log
    assert S._auto_hours() == set(range(24)) and S._hours_label() == "每小时"
    monkeypatch.setattr(S, "AUTO_HOURS", "8,18,19,20,21,22,23")
    assert S._auto_hours() == {8, 18, 19, 20, 21, 22, 23}
    monkeypatch.setattr(S, "AUTO_HOURS", "18-23")
    assert S._auto_hours() == {18, 19, 20, 21, 22, 23}
    monkeypatch.setattr(S, "AUTO_HOURS", "off")
    assert S._auto_hours() == set()


def test_due_every_hour_on_trading_day(fresh_log):
    """交易日 0~23 点每个整点都该跑（2026-11-26：「其他每小时定时拉数据」）。"""
    S, _ = fresh_log
    for h in range(24):
        assert S._auto_due(pd.Timestamp(f"2026-11-26 {h:02d}:00")) is True, f"{h} 点该跑"


def test_not_due_outside_configured_hours(fresh_log, monkeypatch):
    S, _ = fresh_log
    monkeypatch.setattr(S, "AUTO_HOURS", "8,18-23")
    for h in (0, 7, 9, 12, 17):
        assert S._auto_due(pd.Timestamp(f"2026-11-26 {h:02d}:30")) is False, f"{h} 点不该跑"


def test_not_due_on_holiday(fresh_log):
    """法定节假日不开市，一次都不拉（2026-11-26：「除了节假日不拉数据之外」）。"""
    S, _ = fresh_log
    for h in (0, 9, 21, 23):
        assert S._auto_due(pd.Timestamp(f"2026-10-01 {h:02d}:00")) is False, "国庆是周四也不拉"
    assert S._auto_due(pd.Timestamp("2026-10-08 00:00")) is True, "节后第一个交易日照常"


def test_not_due_on_weekend(fresh_log):
    S, _ = fresh_log
    assert S._auto_due(pd.Timestamp("2026-11-28 22:00")) is False   # 周六
    assert S._auto_due(pd.Timestamp("2026-11-29 22:00")) is False   # 周日


def test_same_hour_runs_once_next_hour_runs_again(fresh_log):
    """同一个小时只跑一次；下一个小时是新槽位，缺口没补平就接着拉。"""
    S, path = fresh_log
    S._auto_save({"slot": "2026-11-26 21"})
    assert path.exists()
    assert S._auto_due(pd.Timestamp("2026-11-26 21:01")) is False, "21 点跑过了，别每分钟重跑"
    assert S._auto_due(pd.Timestamp("2026-11-26 22:00")) is True, "22 点要接着拉"
    assert S._auto_due(pd.Timestamp("2026-11-27 21:00")) is True, "第二天照常"


def test_can_be_disabled(fresh_log, monkeypatch):
    S, _ = fresh_log
    monkeypatch.setattr(S, "AUTO_HOURS", "off")
    assert S._auto_due(pd.Timestamp("2026-11-26 22:00")) is False


def test_corrupt_log_falls_back_to_due(fresh_log):
    """状态文件坏了不能把自动更新永久卡死 —— 当成没跑过，该跑就跑。"""
    S, path = fresh_log
    path.write_text("{ 这不是 json", encoding="utf-8")
    assert S._auto_load() == {}
    assert S._auto_due(pd.Timestamp("2026-11-26 22:00")) is True


# ---------------------------------------------------------------- 跑起来
def test_tick_skips_when_user_is_updating(fresh_log):
    """用户刚点了按钮正在更新时，定时器不许插队。"""
    S, path = fresh_log
    S._UPD["running"] = True
    try:
        S._auto_tick(pd.Timestamp("2026-11-26 21:00"))
    finally:
        S._UPD["running"] = False
    assert not path.exists(), "有更新在跑时不该开始新的、也不该写状态"


def test_tick_runs_and_records_ok(fresh_log, monkeypatch):
    """到点真的调 `_do_update`；缺口为空 → ok（不联网：替换掉更新函数）。"""
    S, path = fresh_log
    ran = []
    monkeypatch.setattr(S, "_do_update", lambda: (ran.append(1), S._UPD.update(errors=[], running=False)))
    S._UPD["running"] = False
    S._auto_tick(pd.Timestamp("2026-11-26 21:00"))
    assert ran == [1], "到点且没人占用时必须真的跑一次"
    rec = json.loads(path.read_text(encoding="utf-8"))
    assert rec["state"] == "ok" and rec["slot"] == "2026-11-26 21"


def test_no_errors_but_gap_is_incomplete(fresh_log, monkeypatch):
    """`_do_update` 没报错但净值没齐 —— 这不算成功，下个整点还要拉。"""
    S, path = fresh_log
    monkeypatch.setattr(S, "_nav_gap", lambda now=None: ["000090", "010365"])
    monkeypatch.setattr(S, "_do_update", lambda: S._UPD.update(errors=[], running=False))
    S._UPD["running"] = False
    S._auto_tick(pd.Timestamp("2026-11-26 21:00"))
    rec = json.loads(path.read_text(encoding="utf-8"))
    assert rec["state"] == "incomplete", "没拿到今天的净值就不算拉成功"
    assert rec["gap_n"] == 2 and "000090" in rec["gap"]
    assert S._auto_due(pd.Timestamp("2026-11-26 22:00")) is True, "下个整点接着拉"


def test_failed_beats_incomplete(fresh_log, monkeypatch):
    """有硬错误就是 failed（给页面红字），不要被「缺口」盖成 incomplete。"""
    S, path = fresh_log
    monkeypatch.setattr(S, "_nav_gap", lambda now=None: ["000090"])
    monkeypatch.setattr(S, "_do_update", lambda: S._UPD.update(errors=["513500 净值没更新上"], running=False))
    S._UPD["running"] = False
    S._auto_tick(pd.Timestamp("2026-11-26 22:00"))
    rec = json.loads(path.read_text(encoding="utf-8"))
    assert rec["state"] == "failed" and "513500" in rec["errors"][0]


# ---------------------------------------------------------------- 缺口判据
def test_nav_gap_target_is_not_always_today():
    """18 点不该把「今天还没公布」算成缺口；21 点后才按今天算。

    判据用 `expected_nav_date`，不是 `pd.Timestamp.today()` —— 否则 18~20 点那三次永远
    判「不成功」，日志天天红。具体哪几只缺口随真实缓存变化，所以只钉日期口径。
    """
    import fund_lookup as FL
    assert FL.expected_nav_date(pd.Timestamp("2026-11-26 18:00")) == pd.Timestamp("2026-11-25")
    assert FL.expected_nav_date(pd.Timestamp("2026-11-26 20:59")) == pd.Timestamp("2026-11-25")
    assert FL.expected_nav_date(pd.Timestamp("2026-11-26 21:00")) == pd.Timestamp("2026-11-26")


def test_expected_date_skips_holiday(monkeypatch):
    """节后第一天早上，「该有的那天」是节前最后一个交易日，不是国庆里的某一天。"""
    import fund_lookup as FL
    from allweather import tradecal as TC
    holiday = {pd.Timestamp(f"2026-10-0{i}") for i in range(1, 8)}
    monkeypatch.setattr(TC, "is_trading_day",
                        lambda d: pd.Timestamp(d).normalize() not in holiday and pd.Timestamp(d).weekday() < 5)
    assert FL.expected_nav_date(pd.Timestamp("2026-10-08 08:00")) == pd.Timestamp("2026-09-30")
    assert FL.expected_nav_date(pd.Timestamp("2026-10-03 22:00")) == pd.Timestamp("2026-09-30")


# ---------------------------------------------------------------- QDII 晚一天
# 2026-11-26 用户：「原油这种，每次都跨天，岂不是每天都获取不到当天的数据」。
# 501018 南方原油（QDII-商品）T 日净值 T+1 晚上才出；不扣这一天，它天天在缺口里。

def test_qdii_target_is_one_day_earlier(monkeypatch):
    import fund_lookup as FL
    monkeypatch.setattr(FL, "_purchase_map", lambda: {
        "501018": {"type": "QDII-商品"}, "000216": {"type": "指数型-其他"}})
    assert FL.nav_lag("501018") == 1 and FL.nav_lag("000216") == 0
    now = pd.Timestamp("2026-11-26 22:00")            # 周四晚
    assert FL.nav_target("000216", now) == pd.Timestamp("2026-11-26")
    assert FL.nav_target("501018", now) == pd.Timestamp("2026-11-25"), "QDII 只要求到昨天"
    # 跨周末：周一 08:00 → 境内要上周五，QDII 要上周四
    mon = pd.Timestamp("2026-11-30 08:00")
    assert FL.nav_target("000216", mon) == pd.Timestamp("2026-11-27")
    assert FL.nav_target("501018", mon) == pd.Timestamp("2026-11-26")


def test_qdii_with_yesterday_is_not_a_gap(monkeypatch):
    """原油拿到昨天的净值就算齐，不能让整点状态天天「未齐」。"""
    S = _server()
    import fund_lookup as FL
    monkeypatch.setattr(S, "_fund_codes", lambda: ["501018", "000216"])
    monkeypatch.setattr(S.HG, "nav_detail_series", lambda c: None)
    monkeypatch.setattr(FL, "_purchase_map", lambda: {
        "501018": {"type": "QDII-商品"}, "000216": {"type": "指数型-其他"}})
    cache = {"501018": "2026-11-25", "000216": "2026-11-26"}
    monkeypatch.setattr(FL, "load_cached",
                        lambda c: pd.DataFrame({"nav": [1.0]}, index=[pd.Timestamp(cache[c])]))
    assert S._nav_gap(pd.Timestamp("2026-11-26 22:00")) == []
    cache["000216"] = "2026-11-25"
    assert S._nav_gap(pd.Timestamp("2026-11-26 22:00")) == ["000216"], "境内基金缺今天仍算缺"

