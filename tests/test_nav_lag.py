"""`fund_lookup.nav_lag`：哪些基金的净值要晚一天公布（QDII / 海外）。

2026-12-13 用户截图 161125（易方达标普500）页面一直提示「净值只到 12/10」，查下来是
东财把 QDII 指数基金的类型写成「指数型-海外股票」，而 nav_lag 原来只认 `startswith("QDII")`
—— 于是这类基金永远被判「落后一天」，每小时白拉一次。

这里锁三件事：QDII 指数基金判 1；境内基金判 0；**名称里带「标普/恒生」不能当依据**
（华宝标普中国A股红利、华夏沪港通恒生ETF联接这些都是境内净值）。
"""
import sys
from pathlib import Path

import pytest

# fund_lookup 在 streamlit_app/ 下（接口进程启动时会把它加进 sys.path）
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "streamlit_app"))

import fund_lookup as FL  # noqa: E402


@pytest.fixture()
def pm(monkeypatch):
    table = {
        "161125": {"type": "指数型-海外股票", "name": "易方达标普500指数人民币A"},
        "513500": {"type": "指数型-海外股票", "name": "标普500ETF博时"},
        "501018": {"type": "QDII-商品", "name": "南方原油A"},
        "160216": {"type": "QDII-商品", "name": "国泰大宗商品(QDII-LOF)A"},
        "020435": {"type": "混合型-偏股", "name": "金信智能中国2025混合C"},
        "005125": {"type": "指数型-股票", "name": "华宝标普中国A股红利机会ETF联接C"},
        "000948": {"type": "指数型-股票", "name": "华夏沪港通恒生ETF联接A"},
        "000217": {"type": "指数型-其他", "name": "华安黄金ETF联接C"},
        # 类型缺失时按名称兜底
        "164906": {"type": "", "name": "交银中证海外中国互联网指数(LOF)A"},
        "999997": {"type": "", "name": "某境内价值混合"},
    }
    monkeypatch.setattr(FL, "_PM", table)
    return table


@pytest.mark.parametrize("code", ["161125", "513500", "501018", "160216", "164906"])
def test_overseas_lags_one(pm, code):
    assert FL.nav_lag(code) == 1


@pytest.mark.parametrize("code", ["020435", "005125", "000948", "000217", "999997"])
def test_domestic_lags_zero(pm, code):
    assert FL.nav_lag(code) == 0


def test_type_beats_name(pm):
    """名称带「标普」但类型是境内：以类型为准，不许误判成晚一天。"""
    assert FL.nav_lag("005125") == 0
