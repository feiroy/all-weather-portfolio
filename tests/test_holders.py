"""持有人结构：份额由「总份额 × 比例」算出来，页面只读本地 CSV。

用户 2026-11-21 要的四个数（机构持仓 / 机构比例 / 个人持仓 / 总持仓）都来自同一张表，
所以这里只守两件事：算得对、没文件时页面不炸（不能因为缺数据去联网）。
"""
from __future__ import annotations

import pandas as pd

from allweather import holders as H


def _raw():
    """akshare `fund_hold_structure_em` 的原始列（列名里有「比列」这个错别字，按位置取）。"""
    return pd.DataFrame([
        ["1", "2026-06-30", 25763, 43.22, 56.03, 2.18, "331,742.67"],
        ["2", "2025-12-31", 24417, 43.54, 55.85, 2.00, "321,400.03"],
        ["3", "2025-06-30", 23094, 43.98, 55.59, 1.66, "312,638.40"],
    ], columns=["序号", "截止日期", "基金家数", "机构持有比列", "个人持有比列", "内部持有比列", "总份额"])


def test_norm_computes_shares_and_sorts_ascending():
    out = H._norm(_raw())
    assert list(out["日期"]) == ["2025-06-30", "2025-12-31", "2026-06-30"], "必须按日期升序给曲线"
    last = out.iloc[-1]
    assert last["总份额"] == 331742.67
    # 机构份额 = 总份额 × 机构比例；个人同理，两者不互为补集（内部持有单列）
    assert abs(last["机构份额"] - 331742.67 * 0.4322) < 0.02
    assert abs(last["个人份额"] - 331742.67 * 0.5603) < 0.02
    assert list(out.columns) == H.COLS


def test_norm_drops_duplicate_report_dates():
    """同一报告期抓到两遍只留最后一条，避免曲线出现同一天两个点。"""
    raw = pd.concat([_raw(), _raw().iloc[[0]].assign(总份额="999999.00")], ignore_index=True)
    out = H._norm(raw)
    assert len(out) == 3
    assert out.iloc[-1]["总份额"] == 999999.00


def test_load_market_without_file_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "MARKET_CSV", tmp_path / "nope.csv")
    df = H.load_market()
    assert df.empty and list(df.columns) == H.COLS


def test_update_market_skips_when_fresh(tmp_path, monkeypatch):
    """30 天内不重复抓：按钮点得再勤也不会天天打接口。"""
    p = tmp_path / "market.csv"
    H._norm(_raw()).to_csv(p, index=False, encoding="utf-8-sig")
    monkeypatch.setattr(H, "MARKET_CSV", p)

    def boom(*a, **k):
        raise AssertionError("文件还新，不该联网")
    monkeypatch.setattr(H, "_norm", boom)
    assert H.update_market() == ([], [])


# ------------------------------------------------------------------ 各基金（F10 cyrjg）
F10_HTML = (
    'var apidata={ content:"<table class=\'w782 comm cyrjg\'><thead><tr><th>公告日期</th>'
    '<th>机构持有比例</th><th>个人持有比例</th><th>内部持有比例</th><th>总份额（亿份）</th></tr></thead>'
    '<tbody><tr><td>2026-06-30</td><td class=\'tor\'>12.20%</td><td class=\'tor\'>48.95%</td>'
    '<td class=\'tor\'>38.86%</td><td class=\'tor\'>99.32</td></tr>'
    '<tr><td>2025-12-31</td><td class=\'tor\'>12.74%</td><td class=\'tor\'>43.74%</td>'
    '<td class=\'tor\'>43.52%</td><td class=\'tor\'>98.11</td></tr>'
    '<tr><td>2019-12-17</td><td class=\'tor\'>81.66%</td><td class=\'tor\'>18.34%</td>'
    '<td class=\'tor\'>0.00%</td><td class=\'tor\'>3.11</td></tr></tbody></table>",arryear:[2026,2025]};'
)


def test_parse_f10_keeps_report_dates_only():
    """F10 里「成立 / 上市日」那行不是报告期，混进来会让多只基金的时间轴错位。"""
    out = H._parse_f10(F10_HTML)
    assert list(out["日期"]) == ["2025-12-31", "2026-06-30"]
    last = out.iloc[-1]
    assert last["总份额"] == 99.32
    assert abs(last["机构份额"] - 99.32 * 0.122) < 0.001, "机构份额 = 总份额 × 机构比例"
    assert abs(last["个人份额"] - 99.32 * 0.4895) < 0.001


def test_parse_f10_empty_on_garbage():
    assert H._parse_f10("var apidata={ content:\"\",arryear:[]};").empty


def test_expected_period_waits_for_disclosure():
    """报告期后 100 天才算「该有了」：半年报 60 天、年报 90 天，别在没披露时反复抓。"""
    assert H.expected_period(pd.Timestamp("2026-11-21")) == "2026-06-30"
    assert H.expected_period(pd.Timestamp("2026-08-01")) == "2025-12-31", "7 月还没出半年报"
    assert H.expected_period(pd.Timestamp("2027-04-20")) == "2026-12-31"


def test_update_funds_merges_and_skips_up_to_date(tmp_path, monkeypatch):
    """同一只基金重复抓不产生重复行；已到最新报告期的直接跳过（不联网）。"""
    monkeypatch.setattr(H, "HOLD_DIR", tmp_path)
    monkeypatch.setattr(H, "FUND_CSV", tmp_path / "funds.csv")
    monkeypatch.setattr(H, "expected_period", lambda today=None: "2026-06-30")
    monkeypatch.setattr(H, "_fetch_one", lambda code: H._parse_f10(F10_HTML))
    monkeypatch.setattr(H.time, "sleep", lambda s: None)

    ok, err = H.update_funds([("513500", "标普 500 ETF")])
    assert ok and not err
    df = H.load_funds()
    assert list(df["代码"].unique()) == ["513500"] and len(df) == 2
    assert df["名称"].iloc[0] == "标普 500 ETF"

    def boom(code):
        raise AssertionError("已经抓到 2026-06-30，不该再联网")
    monkeypatch.setattr(H, "_fetch_one", boom)
    assert H.update_funds([("513500", "标普 500 ETF")]) == ([], [])


def test_load_funds_without_file_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "FUND_CSV", tmp_path / "nope.csv")
    df = H.load_funds()
    assert df.empty and list(df.columns) == H.FUND_COLS
