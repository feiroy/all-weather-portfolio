"""调仓计划的买入必须由「卖出到账 + 现金」支付（2026-11-17）。

账户模型是「不留现金」：买入的钱只能来自卖出。原来 `_plan()` 不校验这一点，
于是一个「30 年国债一手买多了、又不足一手卖不掉」的账户会拿到
**卖出 ¥0、现金 ¥0、买入 ¥1,967** 的计划 —— 钱没有出处。

用户原话：「有问题，为啥还需要买1960，昨天买的时候是按推荐比例买的，怎么变了？」
他要的不是再买一笔，而是「为什么还要我出钱」；答案是：那 2,038 元是场内一整手取整
多买的，而这次计划在追它，却既没有卖出也说不清钱从哪来。

所以两条硬约束：
  1. 任何账户：买入总额 ≤ 卖出总额 + 现金；
  2. 没卖出又没现金时，不能有任何买入单 —— 缺口只登记成 `need`，让用户自己决定要不要加钱。
"""
import pytest

from allweather import accounts as AC
from allweather.portfolio import Portfolio

# 账户 id 不写死：取仓库里当前存在的全部账户（main 可被删，以后还会新增）
AIDS = tuple(a["id"] for a in AC.list_accounts())


def _portfolio(aid: str) -> Portfolio:
    import api.server as S

    a = AC.load(aid)
    if not a:
        pytest.skip(f"没有 {aid} 账户")
    w = S.strategy_weights(a.get("strategy"), a)[0]
    P = Portfolio(a, w)
    if any(r["px"] <= 0 for r in P.plan["rows"]):
        pytest.skip("本地缺这几只基金的净值缓存")
    return P


@pytest.mark.parametrize("aid", AIDS)
def test_buy_never_exceeds_sell_plus_cash(aid):
    p = _portfolio(aid).plan
    assert p["buy"] <= p["sell"] + p["cash"] + 0.01, \
        f"{aid}: 买入 {p['buy']:.2f} > 卖出 {p['sell']:.2f} + 现金 {p['cash']:.2f}，钱没有出处"


def _stuck_portfolio() -> Portfolio:
    """合成一个「钱没有出处」的账户：超配的那只不足一手卖不掉，欠配的那只却要买。

    原版拿 main / sim-c01062 两个真实账户测，但只要有卖出就 skip —— 2026-11-23 两个
    账户这一轮都有卖出，这条断言等于完全没跑。合成场景与当日调仓状态无关。

    结构：150 股 511130（一手 100 股）占总资产 100%，目标只留 40%，要卖的部分
    = 90 股 → 按整手取整成 0 → 卖出 0；同时 510300 欠配 60% → 要买，但现金 0。
    """
    hold = {
        "bond_30y": {"on": True, "funds": [{"code": "511130", "name": "30 年国债 ETF",
                                            "unit": "股", "lot": 100,
                                            "min_amount": 1.0, "share": 1.0}]},
        "hs300": {"on": True, "funds": [{"code": "510300", "name": "沪深300ETF",
                                         "unit": "股", "lot": 100,
                                         "min_amount": 1.0, "share": 1.0}]},
    }
    trades = [{"date": "2026-01-05", "side": "买入", "code": "511130", "shares": 150,
               "price": 111.0, "fee": 0, "slot": "bond_30y", "nav": 111.0}]
    import pandas as pd

    return Portfolio({"holdings": hold, "trades": trades},
                     pd.Series({"bond_30y": 0.4, "hs300": 0.6}))


def test_no_buy_orders_when_nothing_to_fund_them():
    P = _stuck_portfolio()
    if any(r["px"] <= 0 for r in P.plan["rows"]):
        pytest.skip("本地缺这几只基金的净值缓存")
    p = P.plan
    assert p["sell"] <= 0.01, "这个场景里超配部分只有 90 股，按 100 股一手本来就卖不掉"
    assert p["cash"] <= 0.01
    assert not [o for o in p["orders"] if o["side"] == "买入"], "没卖出也没现金，却给了买入单"
    assert p["need"] > 0, "钱不够时必须登记缺口，不能悄悄不下单"
    assert P.status()["kind"] == "stuck"
    assert P.status()["need"] == pytest.approx(p["need"], abs=0.01)
    # 缺口要写在行上，用户才知道「不是不用买，是这轮没钱买」
    assert any("没钱买" in (it.get("note") or "") for it in p["rows"])


@pytest.mark.parametrize("aid", AIDS)
def test_rows_note_explains_missing_money(aid):
    """被砍掉/被削减的买入行要写明原因，不能默默把 side 清空让用户以为不用买。

    实现有两种文案（portfolio.py:554/557）：完全买不起「这轮没钱买」（side 清空、qty 0），
    部分买得起「钱只够买这么多」（保留 side=买入、qty 削减）。有缺口时至少要出现一种。
    """
    p = _portfolio(aid).plan
    notes = [(it.get("note") or "") for it in p["rows"]]
    explains = [n for n in notes if "没钱买" in n or "钱只够买这么多" in n]
    if p["need"] <= 0:
        assert not explains, "没有缺口却写了缺钱说明"
        return
    assert explains, "有缺口却没有任何一行说明原因"
    dropped = [it for it in p["rows"] if not it["side"] and "没钱买" in (it.get("note") or "")]
    assert all(it["qty"] == 0 and it["amount"] == 0 for it in dropped)