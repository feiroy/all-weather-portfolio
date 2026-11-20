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
