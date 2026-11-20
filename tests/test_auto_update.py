"""自动更新只在「交易日 + 过点 + 今天还没跑」时触发（2026-11-19）。

用户问「什么时候能刷新更新净值」，答案定了 21:00 后（见 docs/rules/data-flow.md
§净值什么时候才有）。有了自动更新之后，这个时间点就不能只躺在文档里 ——
它变成代码里的一个判断，必须能被验证：

- 周末跑没有意义（没有新净值），还会刷一堆无效请求
- 21:35 之前跑拿到的还是昨天的，等于白跑
- 同一天跑两次 = 对基金公司接口刷两次，且会覆盖用户手动更新的结果

另外 `AW_AUTO_UPDATE_AT=off` 必须真的关掉 —— 否则用户在 CI / 测试环境里没法跳过。
"""
from __future__ import annotations

import pandas as pd
import pytest


def _server():
    import api.server as S
    return S


@pytest.fixture
def fresh_log(tmp_path, monkeypatch):
    """把状态文件指到临时目录，别污染真实 data/auto_update.json。"""
    S = _server()
    monkeypatch.setattr(S, "AUTO_LOG", tmp_path / "auto_update.json")
    monkeypatch.setattr(S, "AUTO_AT", "21:35")
    # 补更新默认关掉：下面正点那批用例用的是固定时间，开着会互相干扰
    monkeypatch.setattr(S, "AUTO_CATCHUP", "off")
    return S, tmp_path / "auto_update.json"


def test_due_on_weekday_after_2135(fresh_log):
    S, _ = fresh_log
    assert S._auto_due(pd.Timestamp("2026-11-19 21:35")) is True


def test_not_due_before_2135(fresh_log):
    S, _ = fresh_log
    assert S._auto_due(pd.Timestamp("2026-11-19 21:34")) is False
    assert S._auto_due(pd.Timestamp("2026-11-19 09:45")) is False


def test_not_due_on_weekend(fresh_log):
    S, _ = fresh_log
    assert S._auto_due(pd.Timestamp("2026-11-21 22:00")) is False   # 周六
    assert S._auto_due(pd.Timestamp("2026-11-22 22:00")) is False   # 周日


def test_not_due_twice_a_day(fresh_log):
    S, path = fresh_log
    now = pd.Timestamp("2026-11-19 21:40")
    assert S._auto_due(now) is True
    S._auto_save({"last": "2026-11-19", "at": "2026-11-19 21:36", "state": "ok"})
    assert path.exists()
    assert S._auto_due(pd.Timestamp("2026-11-19 23:50")) is False, "同一天只跑一次"
    assert S._auto_due(pd.Timestamp("2026-11-20 21:40")) is True, "第二天要照常跑"


def test_can_be_disabled(fresh_log, monkeypatch):
    S, _ = fresh_log
    monkeypatch.setattr(S, "AUTO_AT", "off")
    assert S._auto_due(pd.Timestamp("2026-11-19 22:00")) is False


def test_corrupt_log_falls_back_to_due(fresh_log):
    """状态文件坏了不能把自动更新永久卡死 —— 当成没跑过，今天该跑就跑。"""
    S, path = fresh_log
    path.write_text("{ 这不是 json", encoding="utf-8")
    assert S._auto_load() == {}
    assert S._auto_due(pd.Timestamp("2026-11-19 22:00")) is True


def test_auto_tick_skips_when_user_is_updating(fresh_log):
    """用户刚点了按钮正在更新时，定时器不许插队。"""
    S, path = fresh_log
    S._UPD["running"] = True
    try:
        S._auto_tick()
    finally:
        S._UPD["running"] = False
    assert not path.exists(), "有更新在跑时不该开始新的、也不该写状态"


def test_auto_tick_actually_runs_update(fresh_log, monkeypatch):
    """到点就真的调 `_do_update`，并把结果写进状态文件（不联网：替换掉更新函数）。"""
    S, path = fresh_log
    monkeypatch.setattr(S, "AUTO_AT", "00:00")      # 任何时刻都算「过点」
    ran = []
    monkeypatch.setattr(S, "_do_update", lambda: (ran.append(1), S._UPD.update(errors=[], running=False)))
    S._UPD["running"] = False
    # 必须注入工作日：`_auto_tick()` 不传时间就是「现在」，周末跑这个用例会因为
    # 「周六日没有新净值」直接返回，跟被测逻辑无关（2026-11-21 周六踩到）
    S._auto_tick(pd.Timestamp("2026-11-19 21:40"))
    assert ran == [1], "过点且没人占用时必须真的跑一次"
    rec = __import__("json").loads(path.read_text(encoding="utf-8"))
    assert rec["state"] == "ok" and rec["last"], f"状态要落盘（实际：{rec}）"


def test_auto_tick_records_failure(fresh_log, monkeypatch):
    """更新里有失败项时状态记 failed，页面上能看出「跑过了但没全成」。"""
    S, path = fresh_log
    monkeypatch.setattr(S, "AUTO_AT", "00:00")
    monkeypatch.setattr(S, "_do_update", lambda: S._UPD.update(errors=["513500 净值没更新上"], running=False))
    S._UPD["running"] = False
    S._auto_tick(pd.Timestamp("2026-11-19 21:40"))   # 同上：不传时间周末必红
    rec = __import__("json").loads(path.read_text(encoding="utf-8"))
    assert rec["state"] == "failed" and "513500" in rec["errors"][0]


# ---------------------------------------------------------------- 0 点后的补更新
# 2026-11-19 用户：「每天过 0 点以后点开不应该还展示昨天的结果，有办法强制定时刷新吗」。
# 补更新解决的正是这种场景：昨晚 21:35 服务没开（或跑失败了），0 点后打开页面全是旧数。

def _catchup_on(S, monkeypatch, at="00:10"):
    monkeypatch.setattr(S, "AUTO_CATCHUP", at)
    monkeypatch.setattr(S, "AUTO_AT", "21:35")


def test_catchup_when_yesterday_missed(fresh_log, monkeypatch):
    S, path = fresh_log
    _catchup_on(S, monkeypatch)
    path.write_text('{"last": "2026-11-18", "at": "2026-11-18 21:36", "state": "ok"}',
                    encoding="utf-8")
    assert S._auto_catchup_due(pd.Timestamp("2026-11-20 00:30")) is True


def test_no_catchup_when_yesterday_succeeded(fresh_log, monkeypatch):
    """昨晚跑成了就别再跑 —— 0 点后重跑一次纯浪费两分钟。"""
    S, path = fresh_log
    _catchup_on(S, monkeypatch)
    path.write_text('{"last": "2026-11-19", "at": "2026-11-19 21:36", "state": "ok"}',
                    encoding="utf-8")
    assert S._auto_catchup_due(pd.Timestamp("2026-11-20 00:30")) is False


def test_catchup_retries_after_failure(fresh_log, monkeypatch):
    S, path = fresh_log
    _catchup_on(S, monkeypatch)
    path.write_text('{"last": "2026-11-19", "at": "2026-11-19 21:36", "state": "failed",'
                    ' "errors": ["行情拉取失败"]}', encoding="utf-8")
    assert S._auto_catchup_due(pd.Timestamp("2026-11-20 00:30")) is True


def test_catchup_before_0010_is_quiet(fresh_log, monkeypatch):
    S, path = fresh_log
    _catchup_on(S, monkeypatch)
    assert S._auto_catchup_due(pd.Timestamp("2026-11-20 00:05")) is False
    assert S._auto_catchup_due(pd.Timestamp("2026-11-20 00:10")) is True


def test_catchup_skips_the_morning_after_weekend(fresh_log, monkeypatch):
    """周一 0 点：昨天是周日，本来就没有要补的更新。"""
    S, path = fresh_log
    _catchup_on(S, monkeypatch)
    assert S._auto_catchup_due(pd.Timestamp("2026-11-23 00:30")) is False   # 周日 → 周一


def test_catchup_runs_once_per_day(fresh_log, monkeypatch):
    S, path = fresh_log
    _catchup_on(S, monkeypatch)
    path.write_text('{"catchup": "2026-11-20", "catchup_state": "ok"}', encoding="utf-8")
    assert S._auto_catchup_due(pd.Timestamp("2026-11-20 01:00")) is False, \
        "今天凌晨补过一次就够，不能每分钟重跑"


def test_catchup_does_not_eat_tonights_update(fresh_log, monkeypatch):
    """补跑最容易踩的坑：把 last 改成今天，于是当晚 21:35 被当成「今天跑过了」而跳过。"""
    S, path = fresh_log
    _catchup_on(S, monkeypatch)
    path.write_text('{"last": "2026-11-18", "at": "2026-11-18 21:36", "state": "ok"}',
                    encoding="utf-8")
    monkeypatch.setattr(S, "_do_update",
                        lambda: S._UPD.update(errors=[], running=False))
    S._UPD["running"] = False
    S._auto_tick(pd.Timestamp("2026-11-20 00:30"))
    import json
    rec = json.loads(path.read_text(encoding="utf-8"))
    assert rec["last"] == "2026-11-18", "补跑不许改写 last"
    assert rec["catchup"] == "2026-11-20" and rec["catchup_state"] == "ok"
    assert S._auto_due(pd.Timestamp("2026-11-20 21:36")) is True, "当晚正点还得跑"
